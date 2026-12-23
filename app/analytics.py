"""Analytics queries and Excel exports (by time range / by item name)."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select

from . import excel_engine as xe
from . import flows
from .access import can, check
from .db import balances, categories, engine, entries, items, shelves, users, warehouses


def _is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def _compute_analytics(
    db,
    user: dict,
    start_date: str = "",
    end_date: str = "",
    warehouse_id: int = 0,
    category_id: int = 0,
    direction: str = "ALL",
    kind: str = "ALL",
    item_kw: str = "",
    item_ids_raw: str = "",
) -> dict:
    all_shelves = db.execute(select(shelves)).all()
    vis_pairs = {
        (s.warehouse_id, s.name)
        for s in all_shelves
        if _is_admin(user) or can(user, "entries", s.warehouse_id, s.id) or can(user, "balances", s.warehouse_id, s.id)
    }
    vis_wh_ids = {p[0] for p in vis_pairs}
    if warehouse_id:
        vis_wh_ids = vis_wh_ids & {warehouse_id}

    amt_pairs = {
        (s.warehouse_id, s.name)
        for s in all_shelves
        if _is_admin(user) or can(user, "amount", s.warehouse_id, s.id)
    }
    cost_pairs = {
        (s.warehouse_id, s.name)
        for s in all_shelves
        if _is_admin(user) or can(user, "cost", s.warehouse_id, s.id)
    }

    wh_map = {w.id: w.name for w in db.execute(select(warehouses)).all()}
    cat_rows = db.execute(select(categories)).all()
    cat_by_id = {c.id: c for c in cat_rows}
    cat_filter: set[int] | None = None
    if category_id and category_id in cat_by_id:
        children: dict[int | None, list[int]] = {}
        for c in cat_rows:
            children.setdefault(c.parent_id, []).append(c.id)
        cat_filter = set()
        stack = [category_id]
        while stack:
            cur = stack.pop()
            if cur not in cat_filter:
                cat_filter.add(cur)
                stack.extend(children.get(cur, []))

    item_map = {r.id: r for r in db.execute(select(items)).all()}
    user_map = {r.id: (r.name or r.username) for r in db.execute(select(users.c.id, users.c.username, users.c.name)).all()}

    # Current stock map in visible scope
    cur_stock: dict[int, Decimal] = {}
    if vis_wh_ids:
        for b in db.execute(select(balances).where(balances.c.warehouse_id.in_(vis_wh_ids), balances.c.qty > 0)).all():
            if (b.warehouse_id, b.location) in vis_pairs:
                cur_stock[b.item_id] = cur_stock.get(b.item_id, Decimal("0")) + b.qty

    q = select(entries).order_by(entries.c.occurred.desc(), entries.c.id.desc())
    if not vis_wh_ids:
        rows = []
    else:
        q = q.where(entries.c.warehouse_id.in_(vis_wh_ids))
        if start_date:
            try:
                sd = datetime.strptime(start_date[:10], "%Y-%m-%d")
                q = q.where(entries.c.occurred >= sd)
            except ValueError:
                pass
        if end_date:
            try:
                ed = datetime.strptime(end_date[:10], "%Y-%m-%d").replace(hour=23, minute=59, second=59)
                q = q.where(entries.c.occurred <= ed)
            except ValueError:
                pass
        if direction == "IN":
            q = q.where(entries.c.qty > 0)
        elif direction == "OUT":
            q = q.where(entries.c.qty < 0)
        if kind and kind != "ALL":
            q = q.where(entries.c.kind == kind)
        rows = db.execute(q).all()

    selected_ids = {int(x) for x in item_ids_raw.split(",") if x.strip().isdigit()} if item_ids_raw.strip() else set()
    kw_low = item_kw.strip().lower()

    details = []
    trend_map: dict[str, dict] = {}
    cat_stat_map: dict[str, dict] = {}
    wh_stat_map: dict[str, dict] = {}
    item_stat_map: dict[int, dict] = {}

    total_in_qty = Decimal("0")
    total_out_qty = Decimal("0")
    total_in_amt = Decimal("0")
    total_out_amt = Decimal("0")

    for r in rows:
        pair = (r.warehouse_id, r.location)
        if pair not in vis_pairs:
            continue
        it = item_map.get(r.item_id)
        if not it:
            continue
        if cat_filter is not None and it.category_id not in cat_filter:
            continue
        if selected_ids and it.id not in selected_ids:
            continue
        spec_full = " ".join(x for x in [it.brand, it.model, it.spec] if x).strip()
        if kw_low and kw_low not in f"{it.code} {it.name} {spec_full} {it.dept_name}".lower():
            continue

        show_amt = pair in amt_pairs
        show_cost = pair in cost_pairs
        qty = r.qty
        abs_amt = abs(r.amount) if show_amt else Decimal("0")
        cost_val = r.cost if show_cost else Decimal("0")
        c_obj = cat_by_id.get(it.category_id)
        cat_name = it.dept_name or (c_obj.name if c_obj else "未分类")
        wh_name = wh_map.get(r.warehouse_id, "")
        ts = r.occurred or r.created
        ts_str = ts.isoformat(timespec="seconds").replace("T", " ")
        day_key = ts_str[:10]

        details.append(
            {
                "id": r.id,
                "time": ts_str,
                "document": r.document or f"QC-{r.id}",
                "kind": r.kind,
                "warehouse_id": r.warehouse_id,
                "warehouse_name": wh_name,
                "location": r.location,
                "item_id": it.id,
                "code": it.code,
                "name": it.name,
                "spec": spec_full,
                "unit": it.unit,
                "dept_name": it.dept_name,
                "category_name": cat_name,
                "qty": float(qty),
                "cost": float(cost_val),
                "amount": float(r.amount if show_amt else Decimal("0")),
                "abs_amount": float(abs_amt),
                "recipient": r.recipient or "",
                "operator": user_map.get(r.user_id, ""),
                "purpose": getattr(r, "purpose", "") or "",
                "note": getattr(r, "note", "") or "",
            }
        )

        tr = trend_map.setdefault(day_key, {"date": day_key, "in_qty": 0.0, "out_qty": 0.0, "in_amt": 0.0, "out_amt": 0.0})
        cs = cat_stat_map.setdefault(cat_name, {"name": cat_name, "in_qty": 0.0, "out_qty": 0.0, "out_amt": 0.0})
        ws = wh_stat_map.setdefault(wh_name, {"name": wh_name, "in_qty": 0.0, "out_qty": 0.0, "out_amt": 0.0})
        ist = item_stat_map.setdefault(
            it.id,
            {
                "item_id": it.id,
                "code": it.code,
                "name": it.name,
                "spec": spec_full,
                "unit": it.unit,
                "dept_name": it.dept_name,
                "category_name": cat_name,
                "price": float(it.discount_price or cost_val or 0),
                "in_qty": 0.0,
                "in_amount": 0.0,
                "out_qty": 0.0,
                "out_amount": 0.0,
                "net_qty": 0.0,
                "current_stock": float(cur_stock.get(it.id, Decimal("0"))),
                "tx_count": 0,
            },
        )
        ist["tx_count"] += 1
        if qty >= 0:
            total_in_qty += qty
            total_in_amt += abs_amt
            tr["in_qty"] += float(qty)
            tr["in_amt"] += float(abs_amt)
            cs["in_qty"] += float(qty)
            ws["in_qty"] += float(qty)
            ist["in_qty"] += float(qty)
            ist["in_amount"] += float(abs_amt)
        else:
            aq = abs(qty)
            total_out_qty += aq
            total_out_amt += abs_amt
            tr["out_qty"] += float(aq)
            tr["out_amt"] += float(abs_amt)
            cs["out_qty"] += float(aq)
            cs["out_amt"] += float(abs_amt)
            ws["out_qty"] += float(aq)
            ws["out_amt"] += float(abs_amt)
            ist["out_qty"] += float(aq)
            ist["out_amount"] += float(abs_amt)
        ist["net_qty"] += float(qty)

    item_summary = sorted(
        item_stat_map.values(),
        key=lambda x: (-x["out_amount"], -x["out_qty"], -x["tx_count"]),
    )
    for x in item_summary:
        for k in ("in_qty", "in_amount", "out_qty", "out_amount", "net_qty"):
            x[k] = round(x[k], 4 if "qty" in k else 2)

    trend = sorted(trend_map.values(), key=lambda x: x["date"])
    for t in trend:
        t["in_qty"] = round(t["in_qty"], 4)
        t["out_qty"] = round(t["out_qty"], 4)
        t["in_amt"] = round(t["in_amt"], 2)
        t["out_amt"] = round(t["out_amt"], 2)

    category_stats = sorted(cat_stat_map.values(), key=lambda x: (-x["out_amt"], -x["out_qty"]))
    warehouse_stats = sorted(wh_stat_map.values(), key=lambda x: (-x["out_amt"], -x["out_qty"]))

    fparts = []
    if start_date or end_date:
        fparts.append(f"时间：{start_date or '不限'} 至 {end_date or '不限'}")
    if warehouse_id:
        fparts.append(f"库房：{wh_map.get(warehouse_id, warehouse_id)}")
    if category_id and category_id in cat_by_id:
        fparts.append(f"分类：{cat_by_id[category_id].name}")
    if direction != "ALL":
        fparts.append("方向：" + ("仅入库" if direction == "IN" else "仅出库"))
    if kind != "ALL":
        fparts.append(f"类型：{kind}")
    if item_kw:
        fparts.append(f"品名关键词：{item_kw}")
    if selected_ids:
        fparts.append(f"指定品名 {len(selected_ids)} 种")

    return {
        "kpi": {
            "tx_count": len(details),
            "item_count": len(item_summary),
            "in_qty": float(total_in_qty),
            "out_qty": float(total_out_qty),
            "in_amount": float(total_in_amt),
            "out_amount": float(total_out_amt),
            "net_qty": float(total_in_qty - total_out_qty),
        },
        "trend": trend,
        "category_stats": category_stats,
        "warehouse_stats": warehouse_stats,
        "item_summary": item_summary,
        "details": details,
        "has_amount": bool(amt_pairs),
        "filter_desc": "；".join(fparts) if fparts else "全部数据",
    }


def register(app, dep):
    def _guard(user: dict):
        check(
            _is_admin(user)
            or can(user, "export")
            or any(set(g["actions"]) & {"entries", "balances"} for g in user["grants"]),
            "无数据分析查看权限",
        )

    @app.get("/api/analytics")
    def get_analytics(
        user: dep,
        start_date: str = "",
        end_date: str = "",
        warehouse_id: int = 0,
        category_id: int = 0,
        direction: str = "ALL",
        kind: str = "ALL",
        item_kw: str = "",
        item_ids: str = "",
    ):
        _guard(user)
        with engine.connect() as db:
            return _compute_analytics(
                db, user, start_date, end_date, warehouse_id, category_id, direction, kind, item_kw, item_ids
            )

    @app.get("/api/export/analytics/by-time")
    def export_analytics_time(
        user: dep,
        start_date: str = "",
        end_date: str = "",
        warehouse_id: int = 0,
        category_id: int = 0,
        direction: str = "ALL",
        kind: str = "ALL",
        item_kw: str = "",
        item_ids: str = "",
    ):
        _guard(user)
        with engine.connect() as db:
            res = _compute_analytics(
                db, user, start_date, end_date, warehouse_id, category_id, direction, kind, item_kw, item_ids
            )
        return xe.xlsx_response(
            xe.export_analytics_by_time(res["filter_desc"], res["details"]),
            f"出入库分析_按时间_{flows.local_now().strftime('%Y-%m-%d')}.xlsx",
        )

    @app.get("/api/export/analytics/by-item")
    def export_analytics_item(
        user: dep,
        start_date: str = "",
        end_date: str = "",
        warehouse_id: int = 0,
        category_id: int = 0,
        direction: str = "ALL",
        kind: str = "ALL",
        item_kw: str = "",
        item_ids: str = "",
    ):
        _guard(user)
        with engine.connect() as db:
            res = _compute_analytics(
                db, user, start_date, end_date, warehouse_id, category_id, direction, kind, item_kw, item_ids
            )
        return xe.xlsx_response(
            xe.export_analytics_by_item(res["filter_desc"], res["item_summary"], res["details"]),
            f"出入库分析_按品名_{flows.local_now().strftime('%Y-%m-%d')}.xlsx",
        )
