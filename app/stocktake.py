"""Stocktake (Sheet 5), Monthly In/Out Summary (Sheet 2), and Scrap Disposal (Sheet 3)."""

import re
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from . import excel_engine as xe
from . import flows
from .access import can, check, log
from .db import (
    balances,
    categories,
    engine,
    entries,
    items,
    monthly_checks,
    scrap_lines,
    scraps,
    shelves,
    stocktake_lines,
    stocktakes,
    users,
    warehouses,
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StocktakeLineIn(Form):
    item_id: int = Field(gt=0)
    shelf_id: int | None = Field(default=None, gt=0)
    dept_name: str = Field(default="", max_length=80)
    location_label: str = Field(default="", max_length=120)
    category_name: str = Field(default="", max_length=120)
    asset_code: str = Field(default="", max_length=80)
    book_qty: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    actual_qty: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    stock_status: str = Field(default="正常", max_length=16)
    note: str = Field(default="", max_length=200)


class StocktakeCreate(Form):
    warehouse_id: int = Field(gt=0)
    unit_name: str = Field(default="", max_length=120)
    check_date: date | None = None
    note: str = Field(default="", max_length=300)
    submit: bool = True
    lines: list[StocktakeLineIn] = Field(min_length=1, max_length=1000)


class ActionIn(Form):
    comment: str = Field(default="", max_length=300)


class RejectIn(Form):
    reason: str = Field(min_length=1, max_length=300)


class MonthlyActualItem(Form):
    item_id: int = Field(gt=0)
    actual_qty: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    diff_reason: str = Field(default="", max_length=200)


class MonthlyActualSave(Form):
    year_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    warehouse_id: int = Field(default=0, ge=0)
    checker: str = Field(default="", max_length=80)
    supervisor: str = Field(default="", max_length=80)
    check_date: str = Field(default="", max_length=20)
    entries: list[MonthlyActualItem] = Field(min_length=1, max_length=1000)


class ScrapLineIn(Form):
    item_id: int = Field(gt=0)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    purchase_date: str = Field(default="", max_length=20)
    reason: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=200)


class ScrapCreate(Form):
    warehouse_id: int = Field(gt=0)
    dept_name: str = Field(default="", max_length=80)
    reason: str = Field(default="", max_length=300)
    dispose_method: str = Field(default="有回收价值物资统一回收", max_length=120)
    lines: list[ScrapLineIn] = Field(min_length=1, max_length=200)


class ScrapActionIn(Form):
    action: str = Field(pattern=r"^(approve|reject)$")
    comment: str = Field(default="", max_length=300)


def _is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def _can_count_wh(user: dict, warehouse_id: int) -> bool:
    return _is_admin(user) or any(
        "count" in g["actions"] and (g["warehouse_id"] is None or g["warehouse_id"] == warehouse_id)
        for g in user["grants"]
    )


def _visible_shelves(db, user: dict, warehouse_id: int | None = None) -> list:
    q = select(shelves).where(shelves.c.active)
    if warehouse_id:
        q = q.where(shelves.c.warehouse_id == warehouse_id)
    return [
        s
        for s in db.execute(q).all()
        if _is_admin(user)
        or can(user, "balances", s.warehouse_id, s.id)
        or can(user, "count", s.warehouse_id, s.id)
        or can(user, "entries", s.warehouse_id, s.id)
        or can(user, "count_supervise")
        or can(user, "adjust")
        or can(user, "export")
    ]


def _gen_doc(db, tbl, prefix: str) -> str:
    stamp = flows.local_now().strftime("%Y%m%d-%H%M%S")
    cand = f"{prefix}-{stamp}-{uuid4().hex[:4].upper()}"
    while db.scalar(select(tbl.c.id).where(tbl.c.document == cand)):
        cand = f"{prefix}-{stamp}-{uuid4().hex[:4].upper()}"
    return cand


def _deduct_fefo(db, user: dict, warehouse_id: int, item_id: int, qty: Decimal, kind: str, doc: str, note: str = ""):
    left = qty
    cands = db.execute(
        select(balances, shelves.c.id.label("shelf_id"))
        .join(shelves)
        .where(
            balances.c.item_id == item_id,
            balances.c.warehouse_id == warehouse_id,
            balances.c.qty > 0,
            shelves.c.active,
        )
        .order_by(balances.c.expiry.is_(None), balances.c.expiry, balances.c.id)
        .with_for_update()
    ).all()
    avail = sum((b.qty for b in cands), Decimal("0"))
    if avail < left:
        # Cap at available if stocktake shortfall
        if kind == "报废":
            it_name = db.scalar(select(items.c.name).where(items.c.id == item_id)) or f"#{item_id}"
            raise HTTPException(409, f"库存不足：{it_name} 现存 {avail}，需报废核销 {left}")
        left = avail
    stamp = flows.local_now()
    for b in cands:
        if left <= 0:
            break
        take = min(left, b.qty)
        cost = (b.amount / b.qty).quantize(Decimal(".000001")) if b.qty > 0 else Decimal("0")
        amount = b.amount if take == b.qty else (b.amount * take / b.qty).quantize(Decimal(".01"))
        db.execute(
            balances.update()
            .where(balances.c.id == b.id)
            .values(qty=b.qty - take, amount=b.amount - amount)
        )
        db.execute(
            entries.insert().values(
                kind=kind,
                document=doc,
                occurred=stamp,
                item_id=b.item_id,
                warehouse_id=b.warehouse_id,
                location=b.location,
                batch=b.batch,
                quality=b.quality,
                expiry=b.expiry,
                qty=-take,
                amount=-amount,
                cost=cost,
                request_id=str(uuid4()),
                user_id=user["id"],
                purpose="盘点差异平账" if kind == "盘亏" else "报废处置核销",
                note=note[:200],
            )
        )
        left -= take


def _load_stocktakes(db, user: dict, ids: list[int] | None = None) -> list[dict]:
    q = select(stocktakes).order_by(stocktakes.c.id.desc())
    if ids is not None:
        q = q.where(stocktakes.c.id.in_(ids))
    rows = db.execute(q).all()
    visible = [
        r
        for r in rows
        if _is_admin(user)
        or r.checker_id == user["id"]
        or can(user, "count_supervise")
        or can(user, "adjust")
        or _can_count_wh(user, r.warehouse_id)
    ]
    if not visible:
        return []
    pids = [r.id for r in visible]
    l_rows = db.execute(
        select(stocktake_lines)
        .where(stocktake_lines.c.stocktake_id.in_(pids))
        .order_by(stocktake_lines.c.id)
    ).all()
    line_map: dict[int, list] = {pid: [] for pid in pids}
    for l in l_rows:
        line_map[l.stocktake_id].append(l)

    item_map = {r.id: r for r in db.execute(select(items))}
    wh_map = {r.id: r.name for r in db.execute(select(warehouses.c.id, warehouses.c.name))}
    out = []
    for r in visible:
        lines_out = []
        diff_count = 0
        for l in line_map[r.id]:
            it = item_map.get(l.item_id)
            if l.diff_qty != 0:
                diff_count += 1
            lines_out.append(
                {
                    "id": l.id,
                    "item_id": l.item_id,
                    "code": it.code if it else l.asset_code,
                    "asset_code": l.asset_code or (it.code if it else ""),
                    "name": it.name if it else f"物资#{l.item_id}",
                    "spec": " ".join(x for x in [it.brand, it.model, it.spec] if x).strip() if it else "",
                    "unit": it.unit if it else "",
                    "dept_name": l.dept_name,
                    "location_label": l.location_label,
                    "category_name": l.category_name,
                    "book_qty": str(l.book_qty),
                    "actual_qty": str(l.actual_qty),
                    "diff_qty": str(l.diff_qty),
                    "stock_status": l.stock_status,
                    "note": l.note,
                }
            )
        out.append(
            {
                "id": r.id,
                "document": r.document,
                "warehouse_id": r.warehouse_id,
                "warehouse_name": wh_map.get(r.warehouse_id, ""),
                "unit_name": r.unit_name,
                "check_date": r.check_date.isoformat() if r.check_date else "",
                "status": r.status,
                "note": r.note,
                "reject_reason": r.reject_reason,
                "checker_id": r.checker_id,
                "checker_name": r.checker_name,
                "supervisor_id": r.supervisor_id,
                "supervisor_name": r.supervisor_name,
                "supervised_at": r.supervised_at.isoformat(timespec="seconds") if r.supervised_at else None,
                "supervise_comment": r.supervise_comment,
                "approver_id": r.approver_id,
                "approved_at": r.approved_at.isoformat(timespec="seconds") if r.approved_at else None,
                "approve_comment": r.approve_comment,
                "created": r.created.isoformat(timespec="seconds"),
                "item_count": len(lines_out),
                "diff_count": diff_count,
                "lines": lines_out,
                "can_supervise": r.status == "待监盘复核" and (_is_admin(user) or can(user, "count_supervise")),
                "can_approve": r.status == "待平账审批" and (_is_admin(user) or can(user, "adjust")),
                "can_reject": r.status in ("待监盘复核", "待平账审批")
                and (
                    _is_admin(user)
                    or (r.status == "待监盘复核" and can(user, "count_supervise"))
                    or (r.status == "待平账审批" and can(user, "adjust"))
                ),
            }
        )
    return out


def compute_monthly_summary(
    db,
    user: dict,
    year_month: str,
    warehouse_id: int = 0,
    category_id: int = 0,
    kw: str = "",
    only_tx: bool = False,
) -> tuple[list[dict], dict]:
    if not re.match(r"^\d{4}-\d{2}$", year_month or ""):
        year_month = flows.local_now().strftime("%Y-%m")
    y, mo = int(year_month[:4]), int(year_month[5:7])
    m_start = datetime(y, mo, 1, 0, 0, 0)
    m_end = datetime(y + 1, 1, 1, 0, 0, 0) if mo == 12 else datetime(y, mo + 1, 1, 0, 0, 0)

    vis_slots = _visible_shelves(db, user, warehouse_id or None)
    slot_pairs = {(s.warehouse_id, s.name) for s in vis_slots}
    wh_ids = {s.warehouse_id for s in vis_slots}

    all_cats = db.execute(select(categories)).all()
    cat_by_id = {c.id: c for c in all_cats}
    cat_filter: set[int] | None = None
    if category_id and category_id in cat_by_id:
        children: dict[int | None, list[int]] = {}
        for c in all_cats:
            children.setdefault(c.parent_id, []).append(c.id)
        cat_filter = set()
        stack = [category_id]
        while stack:
            cur = stack.pop()
            if cur not in cat_filter:
                cat_filter.add(cur)
                stack.extend(children.get(cur, []))

    it_q = select(items).order_by(items.c.id)
    if cat_filter is not None:
        it_q = it_q.where(items.c.category_id.in_(cat_filter))
    mat_rows = db.execute(it_q).all()
    kw_low = kw.strip().lower()
    if kw_low:
        mat_rows = [
            m
            for m in mat_rows
            if kw_low in f"{m.code} {m.name} {m.brand} {m.model} {m.spec} {m.dept_name}".lower()
        ]

    # Current stock in visible scope
    cur_stock_map: dict[int, Decimal] = {}
    if wh_ids:
        for b in db.execute(select(balances).where(balances.c.warehouse_id.in_(wh_ids))).all():
            if (b.warehouse_id, b.location) in slot_pairs:
                cur_stock_map[b.item_id] = cur_stock_map.get(b.item_id, Decimal("0")) + b.qty

    # Movements in visible scope
    in_map: dict[int, Decimal] = {}
    daily_map: dict[int, list[Decimal]] = {}
    prev_net_map: dict[int, Decimal] = {}
    post_map: dict[int, Decimal] = {}
    has_tx: set[int] = set()
    latest_cost: dict[int, Decimal] = {}

    if wh_ids:
        mv_q = select(entries).where(entries.c.warehouse_id.in_(wh_ids)).order_by(entries.c.id)
        for mv in db.execute(mv_q).all():
            if (mv.warehouse_id, mv.location) not in slot_pairs:
                continue
            mid = mv.item_id
            ts = mv.occurred or mv.created
            q_val = mv.qty
            if mv.cost and mv.cost > 0:
                latest_cost[mid] = mv.cost
            if ts >= m_end:
                post_map[mid] = post_map.get(mid, Decimal("0")) + q_val
            elif ts < m_start:
                prev_net_map[mid] = prev_net_map.get(mid, Decimal("0")) + q_val
            else:
                has_tx.add(mid)
                if q_val > 0:
                    in_map[mid] = in_map.get(mid, Decimal("0")) + q_val
                elif q_val < 0:
                    day_idx = max(1, min(31, ts.day)) - 1
                    arr = daily_map.setdefault(mid, [Decimal("0")] * 31)
                    arr[day_idx] += abs(q_val)

    # Saved manual actual check entries
    ck_rows = db.execute(
        select(monthly_checks).where(
            monthly_checks.c.year_month == year_month,
            monthly_checks.c.warehouse_id == (warehouse_id or 0),
        )
    ).all()
    ck_map = {c.item_id: c for c in ck_rows}
    meta = {"checker": "", "supervisor": "", "check_date": ""}
    for c in ck_rows:
        if c.checker:
            meta["checker"] = c.checker
        if c.supervisor:
            meta["supervisor"] = c.supervisor
        if c.check_date:
            meta["check_date"] = c.check_date

    result = []
    for m in mat_rows:
        mid = m.id
        if only_tx and mid not in has_tx:
            continue
        in_q = in_map.get(mid, Decimal("0"))
        days = daily_map.get(mid, [Decimal("0")] * 31)
        out_q = sum(days, Decimal("0"))
        end_bal = cur_stock_map.get(mid, Decimal("0")) - post_map.get(mid, Decimal("0"))
        prev_bal = end_bal - in_q + out_q
        if prev_bal < 0:
            prev_bal = max(Decimal("0"), prev_net_map.get(mid, Decimal("0")))
            end_bal = prev_bal + in_q - out_q
        tot_q = prev_bal + in_q
        price_val = m.discount_price or latest_cost.get(mid, Decimal("0"))
        ck = ck_map.get(mid)
        c_obj = cat_by_id.get(m.category_id)
        result.append(
            {
                "item_id": mid,
                "code": m.code,
                "name": m.name,
                "spec": " ".join(x for x in [m.brand, m.model, m.spec] if x).strip(),
                "unit": m.unit,
                "price": float(price_val or 0),
                "dept_name": m.dept_name or (c_obj.name if c_obj else ""),
                "in_qty": float(in_q),
                "prev_balance": float(prev_bal),
                "total_qty": float(tot_q),
                "daily_out": [float(d) for d in days],
                "out_qty": float(out_q),
                "balance": float(end_bal),
                "actual_qty": float(ck.actual_qty) if (ck and ck.actual_qty is not None) else "",
                "diff_reason": ck.diff_reason if ck else "",
                "has_tx": mid in has_tx,
            }
        )
    return result, meta


def _load_scraps(db, user: dict, ids: list[int] | None = None) -> list[dict]:
    q = select(scraps).order_by(scraps.c.id.desc())
    if ids is not None:
        q = q.where(scraps.c.id.in_(ids))
    rows = db.execute(q).all()
    if not rows:
        return []
    pids = [r.id for r in rows]
    l_rows = db.execute(
        select(scrap_lines).where(scrap_lines.c.scrap_id.in_(pids)).order_by(scrap_lines.c.id)
    ).all()
    lmap: dict[int, list] = {pid: [] for pid in pids}
    for l in l_rows:
        lmap[l.scrap_id].append(l)

    item_map = {r.id: r for r in db.execute(select(items))}
    user_map = {r.id: r for r in db.execute(select(users.c.id, users.c.username, users.c.name))}
    wh_map = {r.id: r.name for r in db.execute(select(warehouses.c.id, warehouses.c.name))}

    def uname(uid):
        u = user_map.get(uid) if uid else None
        return (u.name or u.username) if u else None

    stage_perm = {
        "待物业核实": "scrap_property",
        "待归口财务核验": "scrap_verify",
        "待分管领导审核": "scrap_vice",
        "待主要领导审批": "scrap_director",
        "待处置核销": "scrap_dispose",
    }

    out = []
    for r in rows:
        req_p = stage_perm.get(r.status)
        can_act = bool(
            req_p
            and (
                _is_admin(user)
                or (can(user, req_p) and (r.status == "待处置核销" or r.requester_id != user["id"]))
            )
        )
        lines_out = []
        for l in lmap[r.id]:
            it = item_map.get(l.item_id)
            lines_out.append(
                {
                    "id": l.id,
                    "item_id": l.item_id,
                    "code": it.code if it else "",
                    "name": it.name if it else f"物资#{l.item_id}",
                    "spec": " ".join(x for x in [it.brand, it.model, it.spec] if x).strip() if it else "",
                    "unit": it.unit if it else "",
                    "qty": str(l.qty),
                    "purchase_date": l.purchase_date,
                    "reason": l.reason,
                    "note": l.note,
                }
            )
        out.append(
            {
                "id": r.id,
                "document": r.document,
                "requester_id": r.requester_id,
                "requester_name": uname(r.requester_id) or "",
                "warehouse_id": r.warehouse_id,
                "warehouse_name": wh_map.get(r.warehouse_id, ""),
                "dept_name": r.dept_name,
                "reason": r.reason,
                "dispose_method": r.dispose_method,
                "dispose_result": r.dispose_result,
                "status": r.status,
                "reject_reason": r.reject_reason,
                "property_approver_name": uname(r.property_approver_id),
                "property_approved_at": r.property_approved_at.isoformat(timespec="seconds") if r.property_approved_at else None,
                "property_comment": r.property_comment,
                "verify_approver_name": uname(r.verify_approver_id),
                "verify_approved_at": r.verify_approved_at.isoformat(timespec="seconds") if r.verify_approved_at else None,
                "verify_comment": r.verify_comment,
                "vice_approver_name": uname(r.vice_approver_id),
                "vice_approved_at": r.vice_approved_at.isoformat(timespec="seconds") if r.vice_approved_at else None,
                "vice_comment": r.vice_comment,
                "director_approver_name": uname(r.director_approver_id),
                "director_approved_at": r.director_approved_at.isoformat(timespec="seconds") if r.director_approved_at else None,
                "director_comment": r.director_comment,
                "disposer_name": uname(r.disposer_id),
                "disposed_at": r.disposed_at.isoformat(timespec="seconds") if r.disposed_at else None,
                "created": r.created.isoformat(timespec="seconds"),
                "lines": lines_out,
                "can_operate": can_act,
            }
        )
    return out


def register(app, dep):
    # ---- Stocktake (Sheet 5) ----
    @app.get("/api/stocktakes/snapshot")
    def stocktake_snapshot(user: dep, warehouse_id: int):
        check(
            _can_count_wh(user, warehouse_id)
            or _is_admin(user)
            or any(can(user, "balances", warehouse_id, s.id) for s in []),
            "无权读取该库房盘点快照",
        )
        with engine.connect() as db:
            wh = db.execute(select(warehouses).where(warehouses.c.id == warehouse_id)).first()
            check(wh is not None, "库房不存在", 404)
            cat_map = {c.id: c.name for c in db.execute(select(categories)).all()}
            bal_rows = db.execute(
                select(
                    balances.c.item_id,
                    func.sum(balances.c.qty).label("qty"),
                    func.max(balances.c.location).label("loc"),
                )
                .where(balances.c.warehouse_id == warehouse_id, balances.c.qty > 0)
                .group_by(balances.c.item_id)
            ).all()
            bal_map = {r.item_id: (r.qty, r.loc) for r in bal_rows}
            out = []
            for it in db.execute(select(items).order_by(items.c.id)).all():
                qty_val, loc_val = bal_map.get(it.id, (Decimal("0"), ""))
                out.append(
                    {
                        "item_id": it.id,
                        "code": it.code,
                        "asset_code": it.code,
                        "name": it.name,
                        "spec": " ".join(x for x in [it.brand, it.model, it.spec] if x).strip(),
                        "unit": it.unit,
                        "dept_name": it.dept_name or cat_map.get(it.category_id, ""),
                        "location_label": loc_val or wh.name,
                        "category_name": cat_map.get(it.category_id, ""),
                        "book_qty": str(qty_val),
                        "actual_qty": str(qty_val),
                        "diff_qty": "0",
                        "stock_status": it.stock_status or "正常",
                        "note": it.note or "",
                    }
                )
            return {"warehouse_id": warehouse_id, "warehouse_name": wh.name, "rows": out}

    @app.get("/api/stocktakes")
    def list_stocktakes(user: dep):
        check(
            _is_admin(user)
            or can(user, "count_supervise")
            or can(user, "adjust")
            or any("count" in g["actions"] for g in user["grants"]),
            "无权查看盘库记录",
        )
        with engine.connect() as db:
            return _load_stocktakes(db, user)

    @app.get("/api/stocktakes/{stocktake_id}")
    def get_stocktake(stocktake_id: int, user: dep):
        with engine.connect() as db:
            docs = _load_stocktakes(db, user, [stocktake_id])
            check(len(docs) == 1, "盘库单不存在或无权查看", 404)
            return docs[0]

    @app.post("/api/stocktakes")
    def create_stocktake(form: StocktakeCreate, user: dep):
        check(_can_count_wh(user, form.warehouse_id), "无该库房盘点录入权限")
        with engine.begin() as db:
            wh = db.execute(select(warehouses).where(warehouses.c.id == form.warehouse_id)).first()
            check(wh is not None, "库房不存在", 422)
            doc_no = _gen_doc(db, stocktakes, "PD")
            status = "待监盘复核" if form.submit else "草稿"
            sid = db.execute(
                stocktakes.insert().values(
                    document=doc_no,
                    warehouse_id=form.warehouse_id,
                    unit_name=form.unit_name or wh.name,
                    check_date=form.check_date or flows.local_now().date(),
                    status=status,
                    note=form.note,
                    checker_id=user["id"],
                    checker_name=user.get("name") or user["username"],
                    created=flows.local_now(),
                )
            ).lastrowid
            for l in form.lines:
                diff = l.actual_qty - l.book_qty
                st_val = l.stock_status if l.stock_status in ("正常", "闲置", "损毁", "报废") else "正常"
                db.execute(
                    stocktake_lines.insert().values(
                        stocktake_id=sid,
                        item_id=l.item_id,
                        shelf_id=l.shelf_id,
                        dept_name=l.dept_name,
                        location_label=l.location_label or wh.name,
                        category_name=l.category_name,
                        asset_code=l.asset_code,
                        book_qty=l.book_qty,
                        actual_qty=l.actual_qty,
                        diff_qty=diff,
                        stock_status=st_val,
                        note=l.note,
                    )
                )
            log(db, user, "stocktakes.add", str(sid), {"name": doc_no, "lines": len(form.lines)})
        return {"id": sid, "document": doc_no, "status": status}

    @app.post("/api/stocktakes/import")
    async def import_stocktake_sheet(request: Request, user: dep, warehouse_id: int, filename: str = "inventory.xlsx"):
        check(_can_count_wh(user, warehouse_id), "无该库房盘点导入权限")
        raw = bytearray()
        async for chunk in request.stream():
            check(len(raw) + len(chunk) <= 10 * 1024**2, "文件不能超过 10 MB", 413)
            raw.extend(chunk)

        def _parse():
            try:
                parsed = xe.read_spreadsheet(bytes(raw), filename=filename, sheet_name="盘点表")
            except Exception as exc:
                raise HTTPException(422, f"盘点表解析失败：{exc}") from exc
            alias = {
                "序号": "seq",
                "归口部门": "dept_name",
                "库房/存放地点": "location_label",
                "存放地点": "location_label",
                "库房": "location_label",
                "资产类别": "category_name",
                "资产/物资编号": "code",
                "物资编号": "code",
                "物资编码": "code",
                "编号": "code",
                "物资名称": "name",
                "名称": "name",
                "品名": "name",
                "规格型号": "spec",
                "规格": "spec",
                "计量单位": "unit",
                "单位": "unit",
                "库存数量": "actual_qty",
                "实盘数量": "actual_qty",
                "实盘数": "actual_qty",
                "库存状态": "stock_status",
                "状态": "stock_status",
                "备注": "note",
            }
            rows = parsed["active"]
            hdr_i = -1
            col: dict[str, int] = {}
            for ri in range(min(8, len(rows))):
                ct = xe.parse_header_index(rows[ri], alias)
                if ("name" in ct or "code" in ct) and "actual_qty" in ct:
                    hdr_i = ri
                    col = ct
                    break
            if hdr_i < 0:
                raise HTTPException(422, "未识别到盘点表表头（需包含“物资名称”和“库存数量/实盘数量”列）")

            with engine.connect() as db:
                all_items = db.execute(select(items)).all()
                by_code = {r.code: r for r in all_items}
                by_name = {r.name: r for r in all_items}
                cat_map = {c.id: c.name for c in db.execute(select(categories)).all()}
                bal_map = {
                    r.item_id: r.qty
                    for r in db.execute(
                        select(balances.c.item_id, func.sum(balances.c.qty).label("qty"))
                        .where(balances.c.warehouse_id == warehouse_id, balances.c.qty > 0)
                        .group_by(balances.c.item_id)
                    ).all()
                }
                wh_name = db.scalar(select(warehouses.c.name).where(warehouses.c.id == warehouse_id)) or ""

            matched = []
            for ri in range(hdr_i + 1, len(rows)):
                row = rows[ri]

                def gv(k: str) -> str:
                    idx = col.get(k)
                    return str(row[idx]).strip() if (idx is not None and idx < len(row) and row[idx] is not None) else ""

                code = gv("code")
                name = gv("name")
                if not name and not code:
                    continue
                mat = by_code.get(code) if code else None
                if not mat and name:
                    mat = by_name.get(name)
                if not mat:
                    continue
                book_q = bal_map.get(mat.id, Decimal("0"))
                act_q = Decimal(str(max(0.0, xe.safe_float(gv("actual_qty"), float(book_q)))))
                st_raw = gv("stock_status") or "正常"
                st_val = st_raw if st_raw in ("正常", "闲置", "损毁", "报废") else "正常"
                matched.append(
                    {
                        "item_id": mat.id,
                        "code": mat.code,
                        "asset_code": code or mat.code,
                        "name": mat.name,
                        "spec": gv("spec") or mat.spec,
                        "unit": gv("unit") or mat.unit,
                        "dept_name": gv("dept_name") or mat.dept_name,
                        "location_label": gv("location_label") or wh_name,
                        "category_name": gv("category_name") or cat_map.get(mat.category_id, ""),
                        "book_qty": str(book_q),
                        "actual_qty": str(act_q),
                        "diff_qty": str(act_q - book_q),
                        "stock_status": st_val,
                        "note": gv("note"),
                    }
                )
            if not matched:
                raise HTTPException(422, "未匹配到系统中的物资记录，请核对物资编号或名称")
            return {"lines": matched}

        return await run_in_threadpool(_parse)

    @app.post("/api/stocktakes/{stocktake_id}/supervise")
    def supervise_stocktake(stocktake_id: int, form: ActionIn, user: dep):
        check(_is_admin(user) or can(user, "count_supervise"), "无监盘复核权限")
        with engine.begin() as db:
            row = db.execute(select(stocktakes).where(stocktakes.c.id == stocktake_id).with_for_update()).first()
            check(row is not None, "盘库单不存在", 404)
            check(row.status == "待监盘复核", "仅待监盘复核单据可执行此操作", 409)
            db.execute(
                stocktakes.update()
                .where(stocktakes.c.id == stocktake_id)
                .values(
                    status="待平账审批",
                    supervisor_id=user["id"],
                    supervisor_name=user.get("name") or user["username"],
                    supervised_at=flows.local_now(),
                    supervise_comment=form.comment,
                )
            )
            log(db, user, "stocktakes.supervise", str(stocktake_id), {"name": row.document})
        return {"id": stocktake_id, "status": "待平账审批"}

    @app.post("/api/stocktakes/{stocktake_id}/approve")
    def approve_stocktake(stocktake_id: int, form: ActionIn, user: dep):
        check(_is_admin(user) or can(user, "adjust"), "无审批盘盈亏并平账权限")
        with engine.begin() as db:
            row = db.execute(select(stocktakes).where(stocktakes.c.id == stocktake_id).with_for_update()).first()
            check(row is not None, "盘库单不存在", 404)
            check(row.status == "待平账审批", "仅待平账审批单据可平账", 409)
            lines = db.execute(
                select(stocktake_lines).where(stocktake_lines.c.stocktake_id == stocktake_id)
            ).all()
            default_slot = db.execute(
                select(shelves).where(shelves.c.warehouse_id == row.warehouse_id, shelves.c.active).order_by(shelves.c.id).limit(1)
            ).first()
            check(default_slot is not None, "该库房无启用货架，无法平账", 422)
            stamp = flows.local_now()

            for l in lines:
                diff = l.actual_qty - l.book_qty
                if diff > 0:
                    it = db.execute(select(items).where(items.c.id == l.item_id)).first()
                    unit_cost = (it.discount_price or it.list_price or Decimal("0")) if it else Decimal("0")
                    amt = flows.value(diff, unit_cost)
                    slot = (
                        db.execute(select(shelves).where(shelves.c.id == l.shelf_id, shelves.c.active)).first()
                        if l.shelf_id
                        else default_slot
                    ) or default_slot
                    vals = flows.credit(db, l.item_id, slot, "", None, diff, amt)
                    db.execute(
                        entries.insert().values(
                            **vals,
                            document=row.document,
                            kind="盘盈",
                            request_id=str(uuid4()),
                            user_id=user["id"],
                            occurred=stamp,
                            qty=diff,
                            cost=unit_cost,
                            amount=amt,
                            purpose="盘点差异平账",
                            note=l.note[:200],
                        )
                    )
                elif diff < 0:
                    _deduct_fefo(db, user, row.warehouse_id, l.item_id, abs(diff), "盘亏", row.document, l.note)

                if l.stock_status in ("正常", "闲置", "损毁", "报废"):
                    db.execute(
                        items.update().where(items.c.id == l.item_id).values(stock_status=l.stock_status)
                    )

            db.execute(
                stocktakes.update()
                .where(stocktakes.c.id == stocktake_id)
                .values(
                    status="已平账",
                    approver_id=user["id"],
                    approved_at=stamp,
                    approve_comment=form.comment,
                )
            )
            log(db, user, "stocktakes.approve", str(stocktake_id), {"name": row.document})
        return {"id": stocktake_id, "status": "已平账"}

    @app.post("/api/stocktakes/{stocktake_id}/reject")
    def reject_stocktake(stocktake_id: int, form: RejectIn, user: dep):
        with engine.begin() as db:
            row = db.execute(select(stocktakes).where(stocktakes.c.id == stocktake_id).with_for_update()).first()
            check(row is not None, "盘库单不存在", 404)
            check(row.status in ("待监盘复核", "待平账审批"), "当前状态不可驳回", 409)
            if row.status == "待监盘复核":
                check(_is_admin(user) or can(user, "count_supervise"), "无监盘复核权限")
            else:
                check(_is_admin(user) or can(user, "adjust"), "无平账审批权限")
            db.execute(
                stocktakes.update()
                .where(stocktakes.c.id == stocktake_id)
                .values(status="已驳回", reject_reason=form.reason)
            )
            log(db, user, "stocktakes.reject", str(stocktake_id), {"name": row.document, "reason": form.reason})
        return {"id": stocktake_id, "status": "已驳回"}

    @app.get("/api/export/inventory-detail")
    def export_inventory_detail_route(user: dep, warehouse_id: int = 0, stocktake_id: int = 0):
        check(
            _is_admin(user)
            or can(user, "export")
            or can(user, "count_supervise")
            or can(user, "adjust")
            or any(set(g["actions"]) & {"balances", "count"} for g in user["grants"]),
            "无权导出盘点表",
        )
        with engine.connect() as db:
            if stocktake_id:
                docs = _load_stocktakes(db, user, [stocktake_id])
                check(len(docs) == 1, "盘库单不存在", 404)
                d = docs[0]
                return xe.xlsx_response(
                    xe.export_inventory_detail(d["unit_name"] or d["warehouse_name"], d["check_date"], d["lines"]),
                    f"盘点表_{d['document']}.xlsx",
                )
            vis_slots = _visible_shelves(db, user, warehouse_id or None)
            wh_ids = {s.warehouse_id for s in vis_slots}
            slot_pairs = {(s.warehouse_id, s.name) for s in vis_slots}
            wh_map = {w.id: w.name for w in db.execute(select(warehouses)).all()}
            cat_map = {c.id: c.name for c in db.execute(select(categories)).all()}
            stock_map: dict[int, Decimal] = {}
            loc_map: dict[int, str] = {}
            if wh_ids:
                for b in db.execute(select(balances).where(balances.c.warehouse_id.in_(wh_ids), balances.c.qty > 0)):
                    if (b.warehouse_id, b.location) in slot_pairs:
                        stock_map[b.item_id] = stock_map.get(b.item_id, Decimal("0")) + b.qty
                        loc_map.setdefault(b.item_id, f"{wh_map.get(b.warehouse_id, '')} / {b.location}")
            rows = []
            for it in db.execute(select(items).order_by(items.c.id)):
                rows.append(
                    {
                        "dept_name": it.dept_name or cat_map.get(it.category_id, ""),
                        "location_label": loc_map.get(it.id, wh_map.get(warehouse_id, "全部库房")),
                        "category_name": cat_map.get(it.category_id, ""),
                        "asset_code": it.code,
                        "name": it.name,
                        "spec": " ".join(x for x in [it.brand, it.model, it.spec] if x).strip(),
                        "unit": it.unit,
                        "qty": float(stock_map.get(it.id, Decimal("0"))),
                        "stock_status": it.stock_status or "正常",
                        "note": it.note or "",
                    }
                )
            unit_name = wh_map.get(warehouse_id, "全部库房") if warehouse_id else "全部库房"
        return xe.xlsx_response(
            xe.export_inventory_detail(unit_name, flows.local_now().strftime("%Y-%m-%d"), rows),
            f"低值易耗品库存明细表_{flows.local_now().strftime('%Y-%m-%d')}.xlsx",
        )

    # ---- Monthly Summary (Sheet 2) ----
    @app.get("/api/monthly-summary")
    def get_monthly_summary(
        user: dep,
        month: str = "",
        warehouse_id: int = 0,
        category_id: int = 0,
        kw: str = "",
        only_tx: bool = False,
    ):
        check(
            _is_admin(user)
            or any(set(g["actions"]) & {"balances", "entries", "count", "count_supervise", "adjust", "export"} for g in user["grants"]),
            "无权查看月末出入汇总",
        )
        ym = month or flows.local_now().strftime("%Y-%m")
        with engine.connect() as db:
            rows, meta = compute_monthly_summary(db, user, ym, warehouse_id, category_id, kw, only_tx)
        return {"month": ym, "meta": meta, "data": rows}

    @app.post("/api/monthly-summary/actual")
    def save_monthly_actual(form: MonthlyActualSave, user: dep):
        check(
            _is_admin(user)
            or can(user, "count_supervise")
            or can(user, "adjust")
            or any("count" in g["actions"] for g in user["grants"]),
            "无月末实盘填报权限",
        )
        with engine.begin() as db:
            stamp = flows.local_now()
            for e in form.entries:
                existing = db.execute(
                    select(monthly_checks.c.id).where(
                        monthly_checks.c.year_month == form.year_month,
                        monthly_checks.c.warehouse_id == form.warehouse_id,
                        monthly_checks.c.item_id == e.item_id,
                    )
                ).scalar()
                vals = {
                    "actual_qty": e.actual_qty,
                    "diff_reason": e.diff_reason,
                    "checker": form.checker or user.get("name") or user["username"],
                    "supervisor": form.supervisor,
                    "check_date": form.check_date or stamp.strftime("%Y-%m-%d"),
                    "updated_by": user["id"],
                    "updated_at": stamp,
                }
                if existing:
                    db.execute(monthly_checks.update().where(monthly_checks.c.id == existing).values(**vals))
                else:
                    db.execute(
                        monthly_checks.insert().values(
                            year_month=form.year_month,
                            warehouse_id=form.warehouse_id,
                            item_id=e.item_id,
                            **vals,
                        )
                    )
            log(db, user, "monthly.actual", form.year_month, {"saved": len(form.entries)})
        return {"saved": len(form.entries)}

    @app.get("/api/export/monthly-summary")
    def export_monthly_summary_route(
        user: dep,
        month: str = "",
        warehouse_id: int = 0,
        category_id: int = 0,
        kw: str = "",
        only_tx: bool = False,
        check_date: str = "",
        checker: str = "",
        supervisor: str = "",
    ):
        check(
            _is_admin(user)
            or any(set(g["actions"]) & {"balances", "entries", "count", "count_supervise", "adjust", "export"} for g in user["grants"]),
            "无权导出月度出入库汇总表",
        )
        ym = month or flows.local_now().strftime("%Y-%m")
        with engine.connect() as db:
            rows, meta = compute_monthly_summary(db, user, ym, warehouse_id, category_id, kw, only_tx)
            dept_label = (
                db.scalar(select(warehouses.c.name).where(warehouses.c.id == warehouse_id)) or "全部部门"
                if warehouse_id
                else "全部部门"
            )
        return xe.xlsx_response(
            xe.export_monthly_summary(
                ym,
                dept_label,
                check_date or meta.get("check_date") or flows.local_now().strftime("%Y-%m-%d"),
                checker or meta.get("checker") or user.get("name") or user["username"],
                supervisor or meta.get("supervisor") or "",
                rows,
            ),
            f"月度出入库汇总表_{dept_label}_{ym}.xlsx",
        )

    # ---- Scrap Disposal (Sheet 3) ----
    @app.get("/api/scraps")
    def list_scraps(user: dep):
        check(
            _is_admin(user)
            or any(
                can(user, a)
                for a in ("scrap_apply", "scrap_property", "scrap_verify", "scrap_vice", "scrap_director", "scrap_dispose")
            ),
            "无权查看报废处置单",
        )
        with engine.connect() as db:
            return _load_scraps(db, user)

    @app.post("/api/scraps")
    def create_scrap(form: ScrapCreate, user: dep):
        check(_is_admin(user) or can(user, "scrap_apply"), "无发起报废处置申请权限")
        with engine.begin() as db:
            wh = db.execute(select(warehouses).where(warehouses.c.id == form.warehouse_id)).first()
            check(wh is not None, "库房不存在", 422)
            doc_no = _gen_doc(db, scraps, "BF")
            sid = db.execute(
                scraps.insert().values(
                    document=doc_no,
                    requester_id=user["id"],
                    warehouse_id=form.warehouse_id,
                    dept_name=form.dept_name or wh.name,
                    reason=form.reason,
                    dispose_method=form.dispose_method,
                    status="待物业核实",
                    created=flows.local_now(),
                )
            ).lastrowid
            for l in form.lines:
                db.execute(
                    scrap_lines.insert().values(
                        scrap_id=sid,
                        item_id=l.item_id,
                        qty=l.qty,
                        purchase_date=l.purchase_date,
                        reason=l.reason or form.reason,
                        note=l.note,
                    )
                )
            log(db, user, "scraps.add", str(sid), {"name": doc_no, "lines": len(form.lines)})
        return {"id": sid, "document": doc_no, "status": "待物业核实"}

    @app.post("/api/scraps/{scrap_id}/action")
    def scrap_action(scrap_id: int, form: ScrapActionIn, user: dep):
        transitions = {
            "待物业核实": ("scrap_property", "待归口财务核验", "property_approver_id", "property_approved_at", "property_comment"),
            "待归口财务核验": ("scrap_verify", "待分管领导审核", "verify_approver_id", "verify_approved_at", "verify_comment"),
            "待分管领导审核": ("scrap_vice", "待主要领导审批", "vice_approver_id", "vice_approved_at", "vice_comment"),
            "待主要领导审批": ("scrap_director", "待处置核销", "director_approver_id", "director_approved_at", "director_comment"),
            "待处置核销": ("scrap_dispose", "已完成", "disposer_id", "disposed_at", "dispose_result"),
        }
        with engine.begin() as db:
            row = db.execute(select(scraps).where(scraps.c.id == scrap_id).with_for_update()).first()
            check(row is not None, "报废单不存在", 404)
            spec = transitions.get(row.status)
            check(spec is not None, "当前状态不可操作", 409)
            perm, next_status, uid_col, at_col, cmt_col = spec
            check(
                _is_admin(user) or (can(user, perm) and (row.status == "待处置核销" or row.requester_id != user["id"])),
                "无当前环节操作权限（且不能自审）",
            )
            stamp = flows.local_now()
            if form.action == "reject":
                db.execute(
                    scraps.update()
                    .where(scraps.c.id == scrap_id)
                    .values(status="已驳回", reject_reason=form.comment or "审批驳回")
                )
                log(db, user, "scraps.reject", str(scrap_id), {"name": row.document})
                return {"id": scrap_id, "status": "已驳回"}

            if row.status == "待处置核销":
                s_lines = db.execute(select(scrap_lines).where(scrap_lines.c.scrap_id == scrap_id)).all()
                for l in s_lines:
                    _deduct_fefo(db, user, row.warehouse_id, l.item_id, l.qty, "报废", row.document, form.comment or l.note)
                    db.execute(items.update().where(items.c.id == l.item_id).values(stock_status="报废"))
                db.execute(
                    scraps.update()
                    .where(scraps.c.id == scrap_id)
                    .values(
                        status=next_status,
                        disposer_id=user["id"],
                        disposed_at=stamp,
                        dispose_result=form.comment or "已按规定处置并核销台账",
                    )
                )
            else:
                db.execute(
                    scraps.update()
                    .where(scraps.c.id == scrap_id)
                    .values(**{"status": next_status, uid_col: user["id"], at_col: stamp, cmt_col: form.comment})
                )
            log(db, user, "scraps.approve", str(scrap_id), {"name": row.document, "status": next_status})
        return {"id": scrap_id, "status": next_status}

    @app.get("/api/scraps/export")
    def export_scraps(user: dep, ids: str = ""):
        check(
            _is_admin(user)
            or any(
                can(user, a)
                for a in ("scrap_apply", "scrap_property", "scrap_verify", "scrap_vice", "scrap_director", "scrap_dispose", "export")
            ),
            "无权导出报废处置申请单",
        )
        id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()] if ids.strip() else None
        with engine.connect() as db:
            docs = _load_scraps(db, user, id_list)
        check(len(docs) > 0, "没有可导出的报废处置单", 404)
        return xe.xlsx_response(
            xe.export_scrap_sheet(docs),
            f"报废处置申请单_{flows.local_now().strftime('%Y-%m-%d')}.xlsx",
        )
