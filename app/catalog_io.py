"""Category & base material (Sheet 6) batch entry, Excel import, and export routes."""

import re
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import excel_engine as xe
from .access import can, check, log, need
from .db import categories, engine, items

DEPT_MAP = {
    "办公用品": ("BG", Decimal("0.90")),
    "办公": ("BG", Decimal("0.90")),
    "工程": ("GC", Decimal("0.85")),
    "工程部": ("GC", Decimal("0.85")),
    "餐厅": ("CT", Decimal("0.80")),
    "餐饮": ("CT", Decimal("0.80")),
    "厨房": ("CF", Decimal("0.80")),
    "客房": ("KF", Decimal("0.80")),
    "客服": ("KEFU", Decimal("0.80")),
    "绿化": ("LH", Decimal("0.80")),
    "理发室": ("LF", Decimal("0.80")),
    "医疗": ("YL", Decimal("0.80")),
}


def resolve_dept_prefix_rate(dept_raw: str) -> tuple[str, Decimal, str]:
    d = str(dept_raw or "").strip()
    primary = d.split("/")[0].strip() if d else ""
    if primary in DEPT_MAP:
        prefix, rate = DEPT_MAP[primary]
        return prefix, rate, primary
    for k, (prefix, rate) in DEPT_MAP.items():
        if k in d:
            return prefix, rate, k
    return "WZ", Decimal("0.80"), primary or "综合耗材"


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BatchItemIn(Form):
    code: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    spec: str = Field(default="", max_length=80)
    brand: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=80)
    unit: str = Field(default="个", max_length=16)
    list_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    discount_rate: Decimal | None = Field(default=None, gt=0, le=2)
    discount_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    dept_name: str = Field(default="", max_length=80)
    category_id: int | None = Field(default=None, gt=0)
    safety_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    stock_status: str = Field(default="正常", max_length=16)
    expiry_required: bool = False
    note: str = Field(default="", max_length=200)


class BatchItemsBody(Form):
    items: list[BatchItemIn] = Field(min_length=1, max_length=500)


def _load_cats(db):
    all_cats = db.execute(select(categories).order_by(categories.c.id)).all()
    root = next((c for c in all_cats if c.parent_id is None), None)
    by_path = {c.path: c.id for c in all_cats}
    by_id = {c.id: c for c in all_cats}
    return root, by_path, by_id


def _ensure_cat_path(db, raw_path: str, root_id: int, root_path: str, by_path: dict[str, int]) -> tuple[int, int]:
    """Ensure every segment of raw_path exists under root_path. Returns (cat_id, created_count)."""
    parts = [p.strip() for p in re.split(r"[/／>]+", str(raw_path or "")) if p.strip()]
    if not parts:
        return root_id, 0
    if parts[0] == root_path:
        parts = parts[1:]
    if not parts:
        return root_id, 0
    cur_path = root_path
    cur_id = root_id
    created = 0
    for seg in parts:
        seg = seg[:80]
        if "/" in seg:
            seg = seg.replace("/", "-")
        next_path = f"{cur_path} / {seg}"
        if len(next_path) > 600:
            break
        existing = by_path.get(next_path)
        if existing is not None:
            cur_id = existing
        else:
            cur_id = db.execute(
                categories.insert().values(name=seg, parent_id=cur_id, path=next_path)
            ).lastrowid
            by_path[next_path] = cur_id
            created += 1
        cur_path = next_path
    return cur_id, created


@contextmanager
def item_write_transaction():
    """Serialize code selection and insertion across all catalog writers."""
    with engine.begin() as db:
        # The shared root exists even before the first item. Different categories
        # and department aliases can resolve to the same code prefix. Lock before
        # any consistent read so InnoDB REPEATABLE READ cannot reuse an old snapshot.
        root_id = db.scalar(
            select(categories.c.id)
            .where(categories.c.parent_id.is_(None))
            .order_by(categories.c.id)
            .limit(1)
            .with_for_update()
        )
        check(root_id is not None, "系统缺少根分类", 500)
        yield db  # Commit or rollback releases the lock together with the writes.


def _next_code(db, prefix: str, used_codes: set[str], seq_cache: dict[str, int]) -> str:
    if prefix not in seq_cache:
        rows = db.execute(select(items.c.code).where(items.c.code.like(f"{prefix}-%"))).scalars().all()
        max_n = 0
        for code in rows:
            m = re.search(r"-(\d+)$", code or "")
            if m:
                max_n = max(max_n, int(m.group(1)))
        seq_cache[prefix] = max_n
    seq = seq_cache[prefix] + 1
    while f"{prefix}-{seq:03d}" in used_codes:
        seq += 1
    seq_cache[prefix] = seq
    candidate = f"{prefix}-{seq:03d}"
    used_codes.add(candidate)
    return candidate


def generate_next_item_code(db, category_id: int | None = None, dept_name: str = "") -> str:
    """Return a preview. For insertion, call inside item_write_transaction()."""
    dept_hint = str(dept_name or "").strip()
    if not dept_hint and category_id:
        cat = db.execute(
            select(categories.c.path, categories.c.name).where(categories.c.id == category_id)
        ).first()
        if cat:
            dept_hint = cat.path or cat.name or ""
    prefix, _, _ = resolve_dept_prefix_rate(dept_hint)
    return _next_code(db, prefix, set(), {})


async def _read_upload_bytes(request: Request, max_mb: int = 10) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        check(len(raw) + len(chunk) <= max_mb * 1024**2, f"文件不能超过 {max_mb} MB", 413)
        raw.extend(chunk)
    return bytes(raw)


def _import_categories_sync(raw: bytes, filename: str, user: dict) -> dict:
    try:
        parsed = xe.read_spreadsheet(raw, filename=filename, sheet_name="物资分类表")
    except Exception as exc:
        raise HTTPException(422, f"分类表格解析失败：{exc}") from exc

    rows = parsed["active"]
    alias = {
        "序号": "seq",
        "完整路径": "full_path",
        "分类路径": "full_path",
        "路径": "full_path",
        "上级分类路径": "parent_path",
        "上级分类": "parent_path",
        "父分类": "parent_path",
        "分类名称": "name",
        "名称": "name",
        "部门": "name",
    }
    hdr_idx = -1
    col: dict[str, int] = {}
    for ri in range(min(6, len(rows))):
        ct = xe.parse_header_index(rows[ri], alias)
        if "full_path" in ct or "name" in ct:
            hdr_idx = ri
            col = ct
            break
    if hdr_idx < 0:
        raise HTTPException(422, "未识别到有效分类表头（需包含“完整路径”或“分类名称”列）")

    created = 0
    skipped = 0
    with engine.begin() as db:
        root, by_path, _ = _load_cats(db)
        check(root is not None, "系统缺少根分类", 500)
        for ri in range(hdr_idx + 1, len(rows)):
            row = rows[ri]

            def cv(k: str) -> str:
                idx = col.get(k)
                return str(row[idx]).strip() if (idx is not None and idx < len(row) and row[idx] is not None) else ""

            full_p = cv("full_path")
            name = cv("name")
            parent_p = cv("parent_path")
            if name.startswith("说明") or full_p.startswith("说明"):
                continue
            target_path = full_p or (f"{parent_p} / {name}" if parent_p and name else name)
            if not target_path:
                continue
            _, cnt = _ensure_cat_path(db, target_path, root.id, root.path, by_path)
            if cnt > 0:
                created += cnt
            else:
                skipped += 1
        log(db, user, "categories.import", str(created), {"created": created, "skipped": skipped, "file": filename})
    return {"created": created, "skipped": skipped}


def _import_items_sync(raw: bytes, filename: str, user: dict) -> dict:
    try:
        parsed = xe.read_spreadsheet(raw, filename=filename, sheet_name="基础信息表")
    except Exception as exc:
        raise HTTPException(422, f"基础信息表格解析失败：{exc}") from exc

    rows = parsed["active"]
    alias = {
        "序号": "seq_no",
        "物资编码": "code",
        "资产/物资编号": "code",
        "编码": "code",
        "编号": "code",
        "物资名称": "name",
        "品名": "name",
        "名称": "name",
        "品牌规格": "spec",
        "规格型号": "spec",
        "规格": "spec",
        "品牌": "brand",
        "型号": "model",
        "单位": "unit",
        "计量单位": "unit",
        "折前定价": "list_price",
        "折前价格": "list_price",
        "报价": "list_price",
        "定价": "list_price",
        "折扣率": "discount_rate",
        "折后价格": "discount_price",
        "折后单价": "discount_price",
        "单价": "discount_price",
        "参考单价": "discount_price",
        "部门": "dept_name",
        "归口部门": "dept_name",
        "分类路径": "category_path",
        "所属分类": "category_path",
        "资产类别": "category_path",
        "类别": "category_path",
        "安全库存": "safety_stock",
        "库存状态": "stock_status",
        "效期管理": "expiry_required",
        "备注": "note",
    }
    hdr_idx = -1
    col: dict[str, int] = {}
    for ri in range(min(6, len(rows))):
        ct = xe.parse_header_index(rows[ri], alias)
        if "name" in ct and len(ct) >= 3:
            hdr_idx = ri
            col = ct
            break
    if hdr_idx < 0:
        raise HTTPException(422, "未识别到有效表头（需包含“名称/物资名称”等列），请下载基础信息表模板填写")

    added = 0
    updated = 0
    cats_created = 0
    errors: list[str] = []

    with item_write_transaction() as db:
        root, by_path, _ = _load_cats(db)
        check(root is not None, "系统缺少根分类", 500)
        existing_rows = db.execute(select(items)).all()
        by_code = {r.code: r for r in existing_rows}
        by_name_spec = {(r.name, r.spec): r for r in existing_rows}
        used_codes = set(by_code.keys())
        seq_cache: dict[str, int] = {}

        for ri in range(hdr_idx + 1, len(rows)):
            row = rows[ri]

            def cv(k: str):
                idx = col.get(k)
                return row[idx] if (idx is not None and idx < len(row)) else ""

            name = str(cv("name") or "").replace("\n", "").strip()
            if not name or name.startswith("填写说明") or name.startswith("说明："):
                continue
            name = name[:80]
            spec = str(cv("spec") or "").replace("\n", " ").strip()[:80]
            if spec == "#N/A":
                spec = ""
            brand = str(cv("brand") or "").strip()[:80]
            model = str(cv("model") or "").strip()[:80]
            unit = str(cv("unit") or "").strip()[:16]
            if not unit or unit == "#N/A":
                unit = "个"
            dept_raw = str(cv("dept_name") or "").replace("\n", "").strip()[:80]
            cat_raw = str(cv("category_path") or "").replace("\n", "").strip()
            prefix, rate_def, primary_dept = resolve_dept_prefix_rate(dept_raw or cat_raw)

            rate_in = cv("discount_rate")
            rate_val = xe.safe_float(rate_in, float(rate_def)) if rate_in not in (None, "") else float(rate_def)
            if rate_val <= 0 or rate_val > 2:
                rate_val = float(rate_def)

            list_p = max(0.0, xe.safe_float(cv("list_price"), 0.0))
            disc_in = cv("discount_price")
            if disc_in not in (None, ""):
                disc_p = max(0.0, xe.safe_float(disc_in, round(list_p * rate_val, 2)))
                if list_p == 0 and disc_p > 0 and rate_val > 0:
                    list_p = round(disc_p / rate_val, 2)
                elif list_p > 0 and disc_p > 0 and rate_in in (None, ""):
                    inferred = round(disc_p / list_p, 4)
                    if 0 < inferred <= 2:
                        rate_val = inferred
            else:
                disc_p = round(list_p * rate_val, 2)

            safety = max(0.0, xe.safe_float(cv("safety_stock"), 0.0))
            st_raw = str(cv("stock_status") or "正常").strip()
            st_val = st_raw if st_raw in ("正常", "闲置", "损毁", "报废") else "正常"
            exp_raw = str(cv("expiry_required") or "").strip()
            exp_req = exp_raw in ("是", "1", "true", "TRUE", "True")
            note = str(cv("note") or "").strip()[:200]
            code_in = str(cv("code") or "").strip()[:80]

            target_cat_path = cat_raw or primary_dept
            try:
                cat_id, c_new = _ensure_cat_path(db, target_cat_path, root.id, root.path, by_path)
                cats_created += c_new

                existing = by_code.get(code_in) if code_in else by_name_spec.get((name, spec))
                if existing:
                    db.execute(
                        items.update()
                        .where(items.c.id == existing.id)
                        .values(
                            name=name,
                            spec=spec or existing.spec,
                            brand=brand or existing.brand,
                            model=model or existing.model,
                            unit=unit,
                            category_id=cat_id,
                            list_price=Decimal(f"{list_p:.2f}"),
                            discount_rate=Decimal(f"{rate_val:.4f}"),
                            discount_price=Decimal(f"{disc_p:.2f}"),
                            dept_name=dept_raw or existing.dept_name,
                            safety_stock=Decimal(f"{safety:.4f}"),
                            stock_status=st_val,
                            note=note or existing.note,
                        )
                    )
                    updated += 1
                else:
                    code = code_in if (code_in and code_in not in used_codes) else _next_code(db, prefix, used_codes, seq_cache)
                    used_codes.add(code)
                    new_id = db.execute(
                        items.insert().values(
                            code=code,
                            name=name,
                            spec=spec or "默认规格",
                            brand=brand,
                            model=model,
                            unit=unit,
                            category_id=cat_id,
                            expiry_required=exp_req,
                            list_price=Decimal(f"{list_p:.2f}"),
                            discount_rate=Decimal(f"{rate_val:.4f}"),
                            discount_price=Decimal(f"{disc_p:.2f}"),
                            dept_name=dept_raw or primary_dept,
                            safety_stock=Decimal(f"{safety:.4f}"),
                            stock_status=st_val,
                            note=note,
                        )
                    ).lastrowid
                    rec = db.execute(select(items).where(items.c.id == new_id)).first()
                    by_code[code] = rec
                    by_name_spec[(name, spec or "默认规格")] = rec
                    added += 1
            except Exception as exc:
                errors.append(f"第{ri + 1}行({name})：{exc}")

        log(
            db,
            user,
            "items.import",
            str(added + updated),
            {"added": added, "updated": updated, "categories_created": cats_created, "file": filename},
        )
    return {"added": added, "updated": updated, "categories_created": cats_created, "errors": errors[:50]}


def register(app, dep):
    @app.get("/api/categories/template")
    def categories_template(user: dep):
        need(user, "catalog")
        return xe.xlsx_response(xe.export_categories_sheet([], is_template=True), "物资分类导入模板.xlsx")

    @app.get("/api/categories/export")
    def categories_export(user: dep):
        need(user, "catalog")
        with engine.connect() as db:
            all_cats = db.execute(select(categories).order_by(categories.c.path)).all()
            path_by_id = {c.id: c.path for c in all_cats}
            rows = [
                {
                    "name": c.name,
                    "parent_path": path_by_id.get(c.parent_id, "") if c.parent_id else "",
                    "path": c.path,
                }
                for c in all_cats
            ]
        return xe.xlsx_response(
            xe.export_categories_sheet(rows),
            f"物资分类表_{datetime.now().strftime('%Y-%m-%d')}.xlsx",
        )

    @app.post("/api/categories/import")
    async def categories_import(request: Request, user: dep, filename: str = "categories.xlsx"):
        need(user, "categories")
        raw = await _read_upload_bytes(request)
        return await run_in_threadpool(_import_categories_sync, raw, filename, user)

    @app.get("/api/items/next-code")
    def items_next_code(user: dep, category_id: int | None = None, dept_name: str = ""):
        check(
            can(user, "items")
            or can(user, "purchase_approve")
            or can(user, "purchase_vice")
            or can(user, "purchase_final"),
            "无权生成物资编码",
        )
        with engine.connect() as db:
            return {"code": generate_next_item_code(db, category_id=category_id, dept_name=dept_name)}

    @app.get("/api/items/template")
    def items_template(user: dep):
        need(user, "catalog")
        return xe.xlsx_response(xe.export_base_materials([], is_template=True), "基础信息表导入模板.xlsx")

    @app.get("/api/items/export")
    def items_export(user: dep, category_id: int | None = None, include_sub: bool = True):
        need(user, "catalog")
        with engine.connect() as db:
            all_cats = db.execute(select(categories)).all()
            cat_by_id = {c.id: c for c in all_cats}
            cat_ids: set[int] | None = None
            if category_id and category_id in cat_by_id:
                if include_sub:
                    children: dict[int | None, list[int]] = {}
                    for c in all_cats:
                        children.setdefault(c.parent_id, []).append(c.id)
                    cat_ids = set()
                    stack = [category_id]
                    while stack:
                        cur = stack.pop()
                        if cur not in cat_ids:
                            cat_ids.add(cur)
                            stack.extend(children.get(cur, []))
                else:
                    cat_ids = {category_id}

            q = select(items).order_by(items.c.id)
            if cat_ids is not None:
                q = q.where(items.c.category_id.in_(cat_ids))
            rows = []
            for r in db.execute(q):
                c = cat_by_id.get(r.category_id)
                rows.append(
                    {
                        "code": r.code,
                        "name": r.name,
                        "brand": r.brand,
                        "model": r.model,
                        "spec": r.spec,
                        "unit": r.unit,
                        "list_price": r.list_price,
                        "discount_rate": r.discount_rate,
                        "discount_price": r.discount_price,
                        "dept_name": r.dept_name or (c.name if c else ""),
                        "category_name": c.name if c else "",
                    }
                )
        return xe.xlsx_response(
            xe.export_base_materials(rows),
            f"基础信息表_{datetime.now().strftime('%Y-%m-%d')}.xlsx",
        )

    @app.post("/api/items/import")
    async def items_import(request: Request, user: dep, filename: str = "items.xlsx"):
        need(user, "items")
        raw = await _read_upload_bytes(request)
        return await run_in_threadpool(_import_items_sync, raw, filename, user)

    @app.post("/api/items/batch")
    def items_batch_save(body: BatchItemsBody, user: dep):
        need(user, "items")
        added = 0
        updated = 0
        cats_created = 0
        errors: list[str] = []
        with item_write_transaction() as db:
            root, by_path, _ = _load_cats(db)
            check(root is not None, "系统缺少根分类", 500)
            existing_rows = db.execute(select(items)).all()
            by_code = {r.code: r for r in existing_rows}
            used_codes = set(by_code.keys())
            seq_cache: dict[str, int] = {}

            for idx, it in enumerate(body.items, 1):
                try:
                    prefix, rate_def, primary_dept = resolve_dept_prefix_rate(it.dept_name)
                    rate = it.discount_rate if it.discount_rate is not None else rate_def
                    list_p = it.list_price
                    disc_p = (
                        it.discount_price
                        if it.discount_price is not None
                        else (list_p * rate).quantize(Decimal("0.01"))
                    )
                    cat_id = it.category_id
                    if cat_id is None:
                        cat_id, cn = _ensure_cat_path(db, primary_dept, root.id, root.path, by_path)
                        cats_created += cn
                    st_val = it.stock_status if it.stock_status in ("正常", "闲置", "损毁", "报废") else "正常"

                    if it.code and it.code in by_code:
                        ex = by_code[it.code]
                        db.execute(
                            items.update()
                            .where(items.c.id == ex.id)
                            .values(
                                name=it.name,
                                spec=it.spec or ex.spec,
                                brand=it.brand or ex.brand,
                                model=it.model or ex.model,
                                unit=it.unit or ex.unit,
                                category_id=cat_id,
                                list_price=list_p,
                                discount_rate=rate,
                                discount_price=disc_p,
                                dept_name=it.dept_name or primary_dept,
                                safety_stock=it.safety_stock,
                                stock_status=st_val,
                                expiry_required=it.expiry_required,
                                note=it.note,
                            )
                        )
                        updated += 1
                    else:
                        code = it.code if it.code else _next_code(db, prefix, used_codes, seq_cache)
                        used_codes.add(code)
                        new_id = db.execute(
                            items.insert().values(
                                code=code,
                                name=it.name,
                                spec=it.spec or "默认规格",
                                brand=it.brand,
                                model=it.model,
                                unit=it.unit or "个",
                                category_id=cat_id,
                                list_price=list_p,
                                discount_rate=rate,
                                discount_price=disc_p,
                                dept_name=it.dept_name or primary_dept,
                                safety_stock=it.safety_stock,
                                stock_status=st_val,
                                expiry_required=it.expiry_required,
                                note=it.note,
                            )
                        ).lastrowid
                        by_code[code] = db.execute(select(items).where(items.c.id == new_id)).first()
                        added += 1
                except Exception as exc:
                    errors.append(f"第{idx}行({it.name})：{exc}")
            log(db, user, "items.batch", str(added + updated), {"added": added, "updated": updated})
        return {"added": added, "updated": updated, "categories_created": cats_created, "errors": errors}
