"""Immediate receipt, issue and relocation postings. Times are Shanghai wall time."""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from io import BytesIO
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from .access import can, check, need
from .db import balances, engine, entries, items, shelves, users, warehouses


def local_now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None, microsecond=0)


class Line(BaseModel):
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    batch: str = Field(max_length=80)
    expiry: date | None


Qty = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4)]


class Allocation(BaseModel):
    warehouse_id: int
    shelf_id: int
    qty: Qty


class ReceiptLine(Line):
    code: str = Field(min_length=1, max_length=80)
    places: list[Allocation] = Field(min_length=1, max_length=2000)


class Receipt(BaseModel):
    document: str = Field(min_length=1, max_length=80)
    lines: list[ReceiptLine] = Field(min_length=1, max_length=2000)


class Pick(Allocation):
    balance_id: int


class IssueLine(BaseModel):
    item_id: int
    qty: Qty
    places: list[Pick] = Field(min_length=1, max_length=2000)


class Issue(BaseModel):
    request_id: UUID
    occurred: datetime
    recipient_id: int
    lines: list[IssueLine] = Field(min_length=1, max_length=2000)


class Movement(BaseModel):
    request_id: UUID
    balance_id: int
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    recipient_id: int | None = None
    destination_id: int | None = None
    occurred: datetime


HEADERS = ["入库单号", "物资编码", "库房", "货架", "数量", "单位成本", "批号", "到期日"]


def template(user):
    book = Workbook()
    sheet = book.active
    sheet.title = "入库明细"
    sheet.append(HEADERS)
    ref = book.create_sheet("物资对照")
    ref.append(
        ["物资编码", "名称", "品牌", "型号", "规格", "基本单位", "需批号和到期日"]
    )
    slots = book.create_sheet("库房货架对照")
    slots.append(["库房", "货架"])
    with engine.connect() as db:
        for r in db.execute(select(items).order_by(items.c.code)):
            ref.append(
                [
                    r.code,
                    r.name,
                    r.brand,
                    r.model,
                    r.spec,
                    r.unit,
                    "是" if r.expiry_required else "否",
                ]
            )
        for r in db.execute(
            select(shelves, warehouses.c.name.label("room"))
            .join(warehouses)
            .where(shelves.c.active)
        ):
            if can(user, "receive", r.warehouse_id, r.id):
                slots.append([r.room, r.name])
    guide = book.create_sheet("填写说明")
    for text in [
        "填写第一张表，按物资和批次分行，最多 2000 行。库房和货架可留空，上传后分配。",
        "同一份表只填一个唯一入库单号，每行重复填写该单号。",
        "从对照表复制物资编码、库房及货架，数量按基本单位填。",
        "数量最多四位小数，单位成本为元，最多六位小数。",
        "效期物资必填批号和到期日，日期格式 YYYY-MM-DD。",
        "请粘贴值，不要使用公式。预览无误后确认入账。",
    ]:
        guide.append([text])
    for ws in book:
        ws.freeze_panes = "A2"
        for row in ws:
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
        for cell in ws[1]:
            ws.column_dimensions[cell.column_letter].width = 80 if ws is guide else 25
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="106C5F")
    for key in "ABG":
        sheet.column_dimensions[key].number_format = "@"
    sheet.column_dimensions["H"].number_format = "yyyy-mm-dd"
    output = BytesIO()
    book.save(output)
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename=receipt.xlsx",
            "Cache-Control": "no-store",
        },
    )


def parse(raw):
    with ZipFile(BytesIO(raw)) as z:
        check(
            len(z.infolist()) <= 500
            and sum(i.file_size for i in z.infolist()) <= 32 * 1024**2,
            "文件解压后过大",
            422,
        )
    book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    try:
        sheet = book.worksheets[0]
        check(
            (sheet.max_column or 0) <= 32 and (sheet.max_row or 0) <= 2001,
            "最多 2000 行，请按模板填写",
            422,
        )
        rows = sheet.iter_rows(max_col=8, max_row=2001)
        check(
            [c.value for c in next(rows)] == HEADERS,
            "首行字段不匹配，请下载入库模板",
            422,
        )
        result = []
        for i, row in enumerate(rows, 2):
            if all(c.value is None for c in row):
                continue
            check(
                all(c.data_type not in ("f", "e") for c in row),
                f"第 {i} 行包含公式或错误值，请粘贴值",
                422,
            )
            result.append(
                (i, [str(c.value).strip() if c.value is not None else "" for c in row])
            )
        check(result, "未找到入库明细", 422)
        return result
    finally:
        book.close()


def credit(db, item_id, slot, batch, expiry, qty, amount):
    values = {
        "item_id": item_id,
        "warehouse_id": slot.warehouse_id,
        "location": slot.name,
        "batch": batch,
        "quality": "合格",
        "expiry": expiry,
    }
    previous = db.execute(
        select(balances)
        .filter_by(**{k: v for k, v in values.items() if k != "expiry"})
        .with_for_update()
    ).first()
    total_qty = qty + (previous.qty if previous else 0)
    total_amount = amount + (previous.amount if previous else 0)
    check(total_qty < 10**14 and total_amount < 10**16, "入库后数量或金额超出范围", 422)
    if previous:
        check(previous.expiry == expiry, "同一库存批次的到期日不一致", 409)
        db.execute(
            balances.update()
            .where(balances.c.id == previous.id)
            .values(qty=total_qty, amount=total_amount)
        )
    else:
        db.execute(balances.insert().values(**values, qty=qty, amount=amount))
    return values


def receive(raw, user, post, prepare=False):
    try:
        lines = parse(raw)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "无法读取文件，请使用未加密的 .xlsx 模板") from exc
    doc = lines[0][1][0]
    check(0 < len(doc) <= 80, "入库单号必填，最多 80 字", 422)
    with engine.begin() as db:
        catalog, slots = receipt_context(db, user, doc, {v[1] for _, v in lines})
        by_name = {(r.room, r.name): r for r in slots.values()}
        result = []
        old_rows = []
        for i, (number, code, room, rack, qty, cost, batch, expiry) in lines:
            item = catalog.get(code)
            slot = by_name.get((room, rack))
            check(number == doc, f"第 {i} 行单号不同，每次只导入一张单", 422)
            check(item is not None, f"第 {i} 行物资编码未建档", 422)
            try:
                line = Line(
                    qty=qty,
                    cost=cost,
                    batch=batch,
                    expiry=date.fromisoformat(expiry.removesuffix(" 00:00:00"))
                    if expiry
                    else None,
                )
            except (ValidationError, ValueError) as exc:
                raise HTTPException(
                    422, f"第 {i} 行数量、单位成本、批号或日期格式有误"
                ) from exc
            validate_expiry(item, line, i)
            if not prepare:
                check(
                    slot is not None,
                    f"第 {i} 行库房或货架不存在、停用或无入库权限",
                    403,
                )
            room_id = (
                slot.warehouse_id
                if slot
                else next(
                    (r.warehouse_id for r in slots.values() if r.room == room), None
                )
            )
            result.append(
                dict(
                    code=code,
                    **line.model_dump(mode="json"),
                    places=[
                        {
                            "warehouse_id": room_id,
                            "shelf_id": slot.id if slot else None,
                            "qty": str(line.qty),
                        }
                    ],
                    unmatched=" / ".join(filter(None, [room, rack]))
                    if not slot and (rack or not room_id)
                    else "",
                )
            )
            old_rows.append(
                [
                    code,
                    item.name,
                    item.unit,
                    room,
                    rack,
                    str(line.qty),
                    str(line.cost),
                    str(value(line.qty, line.cost)),
                    batch,
                    expiry[:10],
                ]
            )
        if prepare:
            return {"document": doc, "lines": result}
        order = Receipt(document=doc, lines=result)
        put_away(db, user, order, catalog, slots)
        if not post:
            db.rollback()
        return {"document": doc, "rows": old_rows}


def value(qty, cost):
    with localcontext() as ctx:
        ctx.prec = 42
        return (qty * cost).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def validate_expiry(item, line, i):
    check(
        not item.expiry_required or (line.expiry and line.batch.strip()),
        f"第 {i} 行缺少批号或到期日",
        422,
    )
    check(not line.expiry or line.expiry >= local_now().date(), f"第 {i} 行已过期", 422)


def receipt_context(db, user, doc, codes):
    catalog = {
        r.code: r
        for r in db.execute(
            select(items)
            .where(items.c.code.in_(codes))
            .order_by(items.c.id)
            .with_for_update()
        )
    }
    slots = {
        s.id: s
        for s in db.execute(
            select(shelves, warehouses.c.name.label("room"))
            .join(warehouses)
            .where(shelves.c.active)
            .order_by(shelves.c.id)
            .with_for_update()
        )
        if can(user, "receive", s.warehouse_id, s.id)
    }
    check(
        not db.scalar(
            select(entries.c.id)
            .where(entries.c.kind == "入库", entries.c.document == doc)
            .limit(1)
        ),
        "该入库单号已入账，请核对物资流水",
        409,
    )
    return catalog, slots


def validate_totals(form):
    check(
        sum(len(line.places) for line in form.lines) <= 2000,
        "分配位置最多 2000 条",
        422,
    )
    for i, line in enumerate(form.lines, 1):
        check(
            sum(p.qty for p in line.places) == line.qty,
            f"第 {i} 项分配数量与总数不符",
            422,
        )


def put_away(db, user, order, catalog, slots):
    validate_totals(order)
    stamp = local_now()
    for i, line in enumerate(order.lines, 1):
        item = catalog.get(line.code)
        check(item is not None, f"第 {i} 项物资不存在", 422)
        validate_expiry(item, line, i)
        check(
            len({p.shelf_id for p in line.places}) == len(line.places),
            f"第 {i} 项货架重复",
            422,
        )
        allocated = Decimal(0)
        for j, p in enumerate(line.places):
            slot = slots.get(p.shelf_id)
            check(
                slot and slot.warehouse_id == p.warehouse_id,
                f"第 {i} 项库房货架不匹配、停用或无权限",
                403,
            )
            # Round cumulative value to avoid a cent of drift on split receipts.
            amount = value(allocated + p.qty, line.cost) - value(allocated, line.cost)
            allocated += p.qty
            values = credit(
                db, item.id, slot, line.batch.strip(), line.expiry, p.qty, amount
            )
            db.execute(
                entries.insert().values(
                    **values,
                    document=order.document,
                    kind="入库",
                    request_id=str(
                        uuid5(NAMESPACE_URL, f"jq/receipt/{order.document}/{i}/{j}")
                    ),
                    user_id=user["id"],
                    occurred=stamp,
                    qty=p.qty,
                    cost=line.cost,
                    amount=amount,
                )
            )
    return {"document": order.document}


def issue_many(db, user, order):
    validate_totals(order)
    picks = [(line.item_id, p) for line in order.lines for p in line.places]
    check(
        len({p.balance_id for _, p in picks}) == len(picks),
        "同一库存批次请合并填写",
        422,
    )
    # Lock shared items in a consistent order, even when the client reorders lines.
    db.execute(
        select(items.c.id)
        .where(items.c.id.in_({i for i, _ in picks}))
        .order_by(items.c.id)
        .with_for_update()
    ).all()
    doc = "LY-" + order.request_id.hex[:16]
    for n, (item_id, p) in enumerate(
        sorted(picks, key=lambda pair: pair[1].balance_id)
    ):
        source = db.execute(
            select(balances, shelves.c.id.label("shelf_id"))
            .join(shelves)
            .where(balances.c.id == p.balance_id)
            .with_for_update()
        ).first()
        check(
            source
            and (source.item_id, source.warehouse_id, source.shelf_id)
            == (item_id, p.warehouse_id, p.shelf_id),
            "物资、库房、货架与来源库存不匹配",
            422,
        )
        move(
            db,
            user,
            Movement(
                request_id=order.request_id
                if n == 0
                else uuid5(order.request_id, str(n)),
                balance_id=p.balance_id,
                qty=p.qty,
                recipient_id=order.recipient_id,
                occurred=order.occurred,
            ),
            False,
            doc,
        )
    return {"document": doc}


def move(db, u, f, transfer, document=None, purpose="", note=""):
    check(
        f.occurred.tzinfo is None and f.occurred <= local_now(),
        "时间应为北京时间且不能晚于当前时间",
        422,
    )
    src = db.execute(select(balances).where(balances.c.id == f.balance_id)).first()
    check(src is not None, "未找到库存", 404)
    db.execute(
        select(items.c.id).where(items.c.id == src.item_id).with_for_update()
    ).one()
    src = db.execute(
        select(balances).where(balances.c.id == f.balance_id).with_for_update()
    ).one()
    slot = db.execute(
        select(shelves)
        .filter_by(warehouse_id=src.warehouse_id, name=src.location, active=True)
        .with_for_update()
    ).first()
    check(slot is not None)
    need(u, "transfer_out" if transfer else "issue", src.warehouse_id, slot.id)
    need(u, "balances", src.warehouse_id, slot.id)
    check(src.qty >= f.qty, "当前库存不足，请刷新后重试", 409)
    check(
        not src.expiry or src.expiry >= local_now().date(),
        "过期物资不可领用或正常移库",
        422,
    )
    recipient = None
    if transfer:
        dest = db.execute(
            select(shelves)
            .filter_by(id=f.destination_id, active=True)
            .with_for_update()
        ).first()
        check(dest is not None, "目标货架不存在或已停用", 422)
        need(u, "transfer_in", dest.warehouse_id, dest.id)
        check(dest.id != slot.id, "请选择其他货架", 422)
    else:
        person = db.execute(
            select(users).filter_by(id=f.recipient_id, active=True).with_for_update()
        ).first()
        check(person is not None, "请选择在用领用人", 422)
        recipient = f"{person.name or person.username} ({person.username})"
    with localcontext() as ctx:
        ctx.prec = 42
        cost = (src.amount / src.qty).quantize(
            Decimal(".000001"), rounding=ROUND_HALF_UP
        )
        amount = (
            src.amount
            if src.qty == f.qty
            else (src.amount * f.qty / src.qty).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
        )
    check(cost < 10**12, "单位成本超出范围", 422)
    db.execute(
        balances.update()
        .where(balances.c.id == src.id)
        .values(qty=src.qty - f.qty, amount=src.amount - amount)
    )
    common = {
        "user_id": u["id"],
        "cost": cost,
        "occurred": f.occurred,
        "document": document or ("YK-" if transfer else "LY-") + f.request_id.hex[:16],
    }
    db.execute(
        entries.insert().values(
            **common,
            item_id=src.item_id,
            warehouse_id=src.warehouse_id,
            location=src.location,
            quality=src.quality,
            batch=src.batch,
            expiry=src.expiry,
            request_id=str(f.request_id),
            kind="移出" if transfer else "领用",
            recipient=recipient,
            qty=-f.qty,
            amount=-amount,
            purpose=(purpose or "")[:200],
            note=(note or "")[:200],
        )
    )
    if transfer:
        target = credit(db, src.item_id, dest, src.batch, src.expiry, f.qty, amount)
        db.execute(
            entries.insert().values(
                **common,
                **target,
                kind="移入",
                request_id=str(uuid5(f.request_id, "in")),
                qty=f.qty,
                amount=amount,
            )
        )
    return {"document": common["document"]}


def register(app, dep):
    @app.get("/api/receipts/template")
    def download(user: dep):
        check(any("receive" in g["actions"] for g in user["grants"]))
        return template(user)

    @app.post("/api/receipts/{mode}")
    async def upload(mode: str, request: Request, user: dep):
        check(mode in ("preview", "post", "prepare"), "未知操作", 404)
        check(any("receive" in g["actions"] for g in user["grants"]))
        check(
            request.headers.get("content-type") == "application/octet-stream",
            "请上传 Excel 文件",
            422,
        )
        raw = bytearray()
        async for chunk in request.stream():
            check(len(raw) + len(chunk) <= 5 * 1024**2, "文件不能超过 5 MB", 413)
            raw.extend(chunk)
        return await run_in_threadpool(
            receive, raw, user, mode == "post", mode == "prepare"
        )

    @app.post("/api/putaway")
    def allocate(form: Receipt, user: dep):
        check(any("receive" in g["actions"] for g in user["grants"]))
        form.document = form.document.strip()
        check(form.document, "请填写入库单号", 422)
        with engine.begin() as db:
            ctx = receipt_context(db, user, form.document, {r.code for r in form.lines})
            return put_away(db, user, form, *ctx)

    @app.post("/api/issues/batch")
    def batch(form: Issue, user: dep):
        check(any("issue" in g["actions"] for g in user["grants"]))
        with engine.begin() as db:
            return issue_many(db, user, form)

    @app.post("/api/issues")
    def issue(form: Movement, user: dep):
        with engine.begin() as db:
            return move(db, user, form, False)

    @app.post("/api/transfers")
    def transfer(form: Movement, user: dep):
        with engine.begin() as db:
            return move(db, user, form, True)
