"""Purchase requisitions, two-tier approval, temp-item stocking decisions, and dual fulfillment paths."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from . import flows
from .access import can, check, log
from .db import (
    balances,
    categories,
    deliveries,
    delivery_lines,
    departments,
    engine,
    entries,
    items,
    purchase_lines,
    purchase_settings,
    purchases,
    shelves,
    users,
    warehouses,
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PurchaseLineIn(Form):
    item_id: int | None = Field(default=None, gt=0)
    temp_name: str = Field(default="", max_length=120)
    temp_spec: str = Field(default="", max_length=120)
    temp_unit: str = Field(default="", max_length=16)
    requested_qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    est_cost: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=6
    )
    remark: str = Field(default="", max_length=200)


class PurchaseCreate(Form):
    document: str = Field(min_length=1, max_length=80)
    urgency: Literal["常规", "紧急"] = "常规"
    needed_by: date | None = None
    reason: str = Field(default="", max_length=300)
    supplier_dept_id: int | None = Field(default=None, gt=0)
    supplier_name: str = Field(default="", max_length=80)
    lines: list[PurchaseLineIn] = Field(min_length=1, max_length=200)


class PurchaseRevise(Form):
    urgency: Literal["常规", "紧急"] = "常规"
    needed_by: date | None = None
    reason: str = Field(default="", max_length=300)
    supplier_dept_id: int | None = Field(default=None, gt=0)
    supplier_name: str = Field(default="", max_length=80)
    lines: list[PurchaseLineIn] = Field(min_length=1, max_length=200)


class ApproveLineAdjust(Form):
    line_id: int = Field(gt=0)
    approved_qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class PurchaseApproveIn(Form):
    comment: str = Field(default="", max_length=300)
    lines: list[ApproveLineAdjust] = Field(default_factory=list, max_length=200)


class PurchaseRejectIn(Form):
    reason: str = Field(min_length=1, max_length=300)


class TempDecisionIn(Form):
    action: Literal["archive", "skip"]
    existing_item_id: int | None = Field(default=None, gt=0)
    code: str = Field(default="", max_length=80)
    name: str = Field(default="", max_length=80)
    spec: str = Field(default="", max_length=80)
    brand: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=80)
    unit: str = Field(default="", max_length=16)
    category_id: int | None = Field(default=None, gt=0)
    expiry_required: bool = False
    note: str = Field(default="", max_length=200)


class DispatchIn(Form):
    supplier_dept_id: int | None = Field(default=None, gt=0)
    supplier_name: str = Field(default="", max_length=80)


class ToDeliveryLineIn(Form):
    purchase_line_id: int = Field(gt=0)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    batch: str = Field(default="", max_length=80)
    expiry: date | None = None
    remark: str = Field(default="", max_length=200)


class ToDeliveryIn(Form):
    document: str = Field(min_length=1, max_length=80)
    delivered_at: datetime | None = None
    note: str = Field(default="", max_length=300)
    lines: list[ToDeliveryLineIn] = Field(min_length=1, max_length=200)


class DirectReceivePlaceIn(Form):
    warehouse_id: int = Field(gt=0)
    shelf_id: int = Field(gt=0)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class DirectReceiveLineIn(Form):
    purchase_line_id: int = Field(gt=0)
    cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    batch: str = Field(default="", max_length=80)
    expiry: date | None = None
    places: list[DirectReceivePlaceIn] = Field(min_length=1, max_length=100)


class DirectReceiveIn(Form):
    document: str = Field(min_length=1, max_length=80)
    lines: list[DirectReceiveLineIn] = Field(min_length=1, max_length=200)


class PurchaseSettingsIn(Form):
    final_threshold: Decimal = Field(ge=0, max_digits=18, decimal_places=2)


def is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def has_receive(user: dict) -> bool:
    return any("receive" in g["actions"] for g in user["grants"])


def has_deliver(user: dict) -> bool:
    return can(user, "deliver")


def dept_subtree_ids(db, root_dept_id: int | None) -> set[int]:
    if root_dept_id is None:
        return set()
    rows = db.execute(select(departments.c.id, departments.c.parent_id)).all()
    children: dict[int | None, list[int]] = {}
    for r in rows:
        children.setdefault(r.parent_id, []).append(r.id)
    out = {root_dept_id}
    stack = [root_dept_id]
    while stack:
        cur = stack.pop()
        for ch in children.get(cur, []):
            if ch not in out:
                out.add(ch)
                stack.append(ch)
    return out


def can_first_approve(db, user: dict, row) -> bool:
    if is_admin(user):
        return True
    if not can(user, "purchase_approve") or row.requester_id == user["id"]:
        return False
    approver_dept = user.get("department_id")
    if approver_dept is None or row.department_id is None:
        return True
    return row.department_id in dept_subtree_ids(db, approver_dept)


def can_final_approve(user: dict, row) -> bool:
    if is_admin(user):
        return True
    return can(user, "purchase_final") and row.requester_id != user["id"]


def can_decide_temp(user: dict, action: str) -> bool:
    if is_admin(user):
        return True
    if action == "archive":
        return can(user, "items")
    return any(
        can(user, a) for a in ("items", "purchase_approve", "purchase_final")
    )


def current_threshold(db) -> Decimal:
    val = db.scalar(
        select(purchase_settings.c.final_threshold)
        .order_by(purchase_settings.c.id)
        .limit(1)
    )
    return val if val is not None else Decimal("2000.00")


def resolve_supplier(db, dept_id: int | None, raw_name: str) -> tuple[int | None, str]:
    if dept_id is not None:
        dept = db.execute(
            select(departments).where(departments.c.id == dept_id, departments.c.active)
        ).first()
        check(dept is not None, "所选供应商部门不存在或已停用", 422)
        return dept.id, raw_name or dept.name
    return None, raw_name


def validate_purchase_lines(db, lines: list[PurchaseLineIn]) -> list[dict]:
    item_ids = {l.item_id for l in lines if l.item_id is not None}
    catalog = (
        {
            r.id: r
            for r in db.execute(select(items).where(items.c.id.in_(item_ids)))
        }
        if item_ids
        else {}
    )
    cleaned = []
    for i, l in enumerate(lines, 1):
        if l.item_id is not None:
            check(l.item_id in catalog, f"第 {i} 行物资档案不存在", 422)
            cleaned.append(
                {
                    "item_id": l.item_id,
                    "temp_name": "",
                    "temp_spec": "",
                    "temp_unit": "",
                    "stock_decision": "stock",
                    "requested_qty": l.requested_qty,
                    "est_cost": l.est_cost,
                    "remark": l.remark,
                }
            )
        else:
            check(bool(l.temp_name.strip()), f"第 {i} 行请选择物资或填写临时品名", 422)
            cleaned.append(
                {
                    "item_id": None,
                    "temp_name": l.temp_name.strip(),
                    "temp_spec": l.temp_spec.strip(),
                    "temp_unit": l.temp_unit.strip() or "件",
                    "stock_decision": "pending",
                    "requested_qty": l.requested_qty,
                    "est_cost": l.est_cost,
                    "remark": l.remark,
                }
            )
        check(
            flows.value(l.requested_qty, l.est_cost) < 10**16,
            f"第 {i} 行金额超出范围",
            422,
        )
    return cleaned


def recompute_purchase_status(db, purchase_id: int) -> str | None:
    row = db.execute(
        select(purchases).where(purchases.c.id == purchase_id).with_for_update()
    ).first()
    if not row or row.status not in ("已批准", "部分入库", "已完成"):
        return row.status if row else None
    lines = db.execute(
        select(purchase_lines).where(purchase_lines.c.purchase_id == purchase_id)
    ).all()
    if not lines:
        return row.status
    has_pending = any(l.stock_decision == "pending" for l in lines)
    stock_lines = [l for l in lines if l.stock_decision == "stock"]
    any_received = any(l.received_qty > 0 for l in lines)
    if has_pending:
        next_status = "部分入库" if any_received else "已批准"
    elif not stock_lines:
        next_status = "已完成"
    elif all(l.received_qty >= (l.approved_qty if l.approved_qty is not None else l.requested_qty) for l in stock_lines):
        next_status = "已完成"
    elif any_received:
        next_status = "部分入库"
    else:
        next_status = "已批准"
    if next_status != row.status:
        db.execute(
            purchases.update()
            .where(purchases.c.id == purchase_id)
            .values(status=next_status)
        )
    return next_status


def in_transit_map(db, purchase_line_ids: list[int]) -> dict[int, Decimal]:
    if not purchase_line_ids:
        return {}
    rows = db.execute(
        select(
            delivery_lines.c.purchase_line_id,
            func.sum(delivery_lines.c.qty).label("qty"),
        )
        .select_from(delivery_lines.join(deliveries))
        .where(
            delivery_lines.c.purchase_line_id.in_(purchase_line_ids),
            deliveries.c.status.notin_(["已入库", "已取消"]),
        )
        .group_by(delivery_lines.c.purchase_line_id)
    ).all()
    return {r.purchase_line_id: r.qty for r in rows if r.purchase_line_id is not None}


def user_can_see_purchase(db, user: dict, row, lines: list) -> bool:
    if is_admin(user):
        return True
    if row.requester_id == user["id"]:
        return True
    if can(user, "purchase_final"):
        return True
    if can_first_approve(db, user, row):
        return True
    if can(user, "items") and any(l.item_id is None or l.temp_name for l in lines):
        return True
    if has_receive(user) and row.status in ("已批准", "部分入库", "已完成"):
        return True
    if (
        has_deliver(user)
        and row.supplier_dept_id is not None
        and user.get("department_id") == row.supplier_dept_id
        and row.status in ("已批准", "部分入库", "已完成")
    ):
        return True
    return False


def serialize_purchase(
    db,
    row,
    lines: list,
    user: dict,
    user_map: dict,
    dept_map: dict,
    stock_map: dict,
    transit: dict,
    linked_deliveries: list,
) -> dict:
    total_est = Decimal("0.00")
    out_lines = []
    has_pending = False
    has_stock_remaining = False
    for l in lines:
        eff_qty = l.approved_qty if l.approved_qty is not None else l.requested_qty
        amt = flows.value(eff_qty, l.est_cost)
        total_est += amt
        if l.stock_decision == "pending":
            has_pending = True
        in_transit = transit.get(l.id, Decimal("0"))
        remaining = max(Decimal("0"), eff_qty - l.received_qty - in_transit)
        if l.stock_decision == "stock" and l.item_id is not None and remaining > 0:
            has_stock_remaining = True
        dec_user = user_map.get(l.decision_by) if l.decision_by else None
        out_lines.append(
            {
                "id": l.id,
                "item_id": l.item_id,
                "temp_name": l.temp_name,
                "temp_spec": l.temp_spec,
                "temp_unit": l.temp_unit,
                "stock_decision": l.stock_decision,
                "decision_by": l.decision_by,
                "decision_name": (dec_user.name or dec_user.username) if dec_user else None,
                "decision_note": l.decision_note,
                "requested_qty": str(l.requested_qty),
                "approved_qty": str(l.approved_qty) if l.approved_qty is not None else None,
                "effective_qty": str(eff_qty),
                "est_cost": str(l.est_cost),
                "amount": str(amt),
                "received_qty": str(l.received_qty),
                "in_transit_qty": str(in_transit),
                "remaining_qty": str(remaining),
                "current_stock": str(stock_map.get(l.item_id, Decimal("0")))
                if l.item_id is not None
                else None,
                "remark": l.remark,
            }
        )

    req_user = user_map.get(row.requester_id)
    first_user = user_map.get(row.first_approver_id) if row.first_approver_id else None
    final_user = user_map.get(row.final_approver_id) if row.final_approver_id else None
    can_edit = (row.requester_id == user["id"] or is_admin(user)) and row.status in (
        "待初审",
        "已驳回",
    )
    can_cancel = (
        (row.requester_id == user["id"] or is_admin(user))
        and row.status in ("待初审", "待终审", "已驳回", "已批准")
        and all(l.received_qty == 0 for l in lines)
        and not any(d["status"] != "已取消" for d in linked_deliveries)
    )
    can_sup_convert = (
        row.status in ("已批准", "部分入库")
        and has_stock_remaining
        and (
            is_admin(user)
            or (
                has_deliver(user)
                and row.supplier_dept_id is not None
                and user.get("department_id") == row.supplier_dept_id
            )
        )
    )
    can_dir_recv = (
        row.status in ("已批准", "部分入库")
        and has_stock_remaining
        and (is_admin(user) or has_receive(user))
    )
    can_dispatch = (
        row.status in ("已批准", "部分入库")
        and (
            is_admin(user)
            or can(user, "purchase_approve")
            or can(user, "purchase_final")
            or has_receive(user)
        )
    )
    return {
        "id": row.id,
        "document": row.document,
        "requester_id": row.requester_id,
        "requester_name": (req_user.name or req_user.username) if req_user else "",
        "department_id": row.department_id,
        "department_name": dept_map.get(row.department_id, ""),
        "urgency": row.urgency,
        "needed_by": row.needed_by.isoformat() if row.needed_by else None,
        "reason": row.reason,
        "status": row.status,
        "version": row.version,
        "threshold_snapshot": str(row.threshold_snapshot),
        "needs_final": total_est > row.threshold_snapshot,
        "total_amount": str(total_est),
        "reject_reason": row.reject_reason,
        "first_approver_id": row.first_approver_id,
        "first_approver_name": (first_user.name or first_user.username)
        if first_user
        else None,
        "first_approved_at": row.first_approved_at.isoformat(timespec="seconds")
        if row.first_approved_at
        else None,
        "first_comment": row.first_comment,
        "final_approver_id": row.final_approver_id,
        "final_approver_name": (final_user.name or final_user.username)
        if final_user
        else None,
        "final_approved_at": row.final_approved_at.isoformat(timespec="seconds")
        if row.final_approved_at
        else None,
        "final_comment": row.final_comment,
        "fulfill_mode": row.fulfill_mode,
        "supplier_dept_id": row.supplier_dept_id,
        "supplier_name": row.supplier_name,
        "created": row.created.isoformat(timespec="seconds"),
        "has_pending_temp": has_pending,
        "has_stock_remaining": has_stock_remaining,
        "lines": out_lines,
        "linked_deliveries": linked_deliveries,
        "can_edit": can_edit,
        "can_cancel": can_cancel,
        "can_first_approve": row.status == "待初审" and can_first_approve(db, user, row),
        "can_final_approve": row.status == "待终审" and can_final_approve(user, row),
        "can_archive_temp": can_decide_temp(user, "archive"),
        "can_skip_temp": can_decide_temp(user, "skip"),
        "can_dispatch": can_dispatch,
        "can_to_delivery": can_sup_convert,
        "can_direct_receive": can_dir_recv,
    }


def _load_bundle(db, user: dict, purchase_ids: list[int] | None = None) -> list[dict]:
    q = select(purchases).order_by(purchases.c.id.desc())
    if purchase_ids is not None:
        q = q.where(purchases.c.id.in_(purchase_ids))
    p_rows = db.execute(q).all()
    if not p_rows:
        return []
    pids = [r.id for r in p_rows]
    all_lines = db.execute(
        select(purchase_lines)
        .where(purchase_lines.c.purchase_id.in_(pids))
        .order_by(purchase_lines.c.id)
    ).all()
    line_map: dict[int, list] = {pid: [] for pid in pids}
    for l in all_lines:
        line_map[l.purchase_id].append(l)

    visible_rows = [r for r in p_rows if user_can_see_purchase(db, user, r, line_map[r.id])]
    if not visible_rows:
        return []

    vis_pids = [r.id for r in visible_rows]
    vis_line_ids = [l.id for r in visible_rows for l in line_map[r.id]]
    user_map = {r.id: r for r in db.execute(select(users.c.id, users.c.username, users.c.name))}
    dept_map = {r.id: r.name for r in db.execute(select(departments.c.id, departments.c.name))}

    visible_shelf_ids = [
        s.id
        for s in db.execute(select(shelves))
        if can(user, "balances", s.warehouse_id, s.id)
    ]
    stock_map: dict[int, Decimal] = {}
    item_ids = {l.item_id for r in visible_rows for l in line_map[r.id] if l.item_id is not None}
    if item_ids and visible_shelf_ids:
        for sr in db.execute(
            select(balances.c.item_id, func.sum(balances.c.qty).label("qty"))
            .select_from(balances.join(shelves))
            .where(
                balances.c.item_id.in_(item_ids),
                shelves.c.id.in_(visible_shelf_ids),
                balances.c.qty > 0,
            )
            .group_by(balances.c.item_id)
        ):
            stock_map[sr.item_id] = sr.qty

    transit = in_transit_map(db, vis_line_ids)
    del_rows = db.execute(
        select(
            deliveries.c.id,
            deliveries.c.purchase_id,
            deliveries.c.document,
            deliveries.c.status,
            deliveries.c.supplier_name,
            deliveries.c.delivered_at,
        )
        .where(deliveries.c.purchase_id.in_(vis_pids))
        .order_by(deliveries.c.id.desc())
    ).all()
    del_map: dict[int, list] = {pid: [] for pid in vis_pids}
    for d in del_rows:
        del_map[d.purchase_id].append(
            {
                "id": d.id,
                "document": d.document,
                "status": d.status,
                "supplier_name": d.supplier_name,
                "delivered_at": d.delivered_at.isoformat(timespec="seconds"),
            }
        )

    return [
        serialize_purchase(
            db,
            r,
            line_map[r.id],
            user,
            user_map,
            dept_map,
            stock_map,
            transit,
            del_map[r.id],
        )
        for r in visible_rows
    ]


def register(app, dep):
    @app.get("/api/purchases/settings")
    def get_purchase_settings(user: dep):
        check(
            any(
                can(user, a)
                for a in ("purchase", "purchase_approve", "purchase_final")
            )
            or has_receive(user)
            or has_deliver(user),
            "无权查看申购配置",
        )
        with engine.connect() as db:
            row = db.execute(
                select(purchase_settings).order_by(purchase_settings.c.id).limit(1)
            ).first()
            return {
                "final_threshold": str(row.final_threshold if row else Decimal("2000.00")),
                "updated_at": row.updated_at.isoformat(timespec="seconds")
                if row and row.updated_at
                else None,
            }

    @app.post("/api/purchases/settings")
    def save_purchase_settings(form: PurchaseSettingsIn, user: dep):
        check(is_admin(user) or can(user, "purchase_final"), "仅财务/总经理终审或管理员可修改终审阈值")
        with engine.begin() as db:
            now_stamp = flows.local_now()
            old = db.execute(
                select(purchase_settings)
                .order_by(purchase_settings.c.id)
                .limit(1)
                .with_for_update()
            ).first()
            if old:
                db.execute(
                    purchase_settings.update()
                    .where(purchase_settings.c.id == old.id)
                    .values(
                        final_threshold=form.final_threshold,
                        updated_at=now_stamp,
                        updated_by=user["id"],
                    )
                )
                sid = old.id
            else:
                sid = db.execute(
                    purchase_settings.insert().values(
                        final_threshold=form.final_threshold,
                        updated_at=now_stamp,
                        updated_by=user["id"],
                    )
                ).lastrowid
            log(
                db,
                user,
                "purchases.settings",
                str(sid),
                {"name": f"终审阈值 ¥ {form.final_threshold}", "final_threshold": str(form.final_threshold)},
            )
        return {"final_threshold": str(form.final_threshold)}

    @app.get("/api/purchases")
    def list_purchases(user: dep):
        check(
            any(
                can(user, a)
                for a in ("purchase", "purchase_approve", "purchase_final", "items")
            )
            or has_receive(user)
            or has_deliver(user),
            "无权查看物资申购",
        )
        with engine.connect() as db:
            return _load_bundle(db, user)

    @app.get("/api/purchases/{purchase_id}")
    def get_purchase(purchase_id: int, user: dep):
        with engine.connect() as db:
            bundle = _load_bundle(db, user, [purchase_id])
            check(len(bundle) == 1, "申购单不存在或无权查看", 404)
            return bundle[0]

    @app.post("/api/purchases")
    def create_purchase(form: PurchaseCreate, user: dep):
        check(can(user, "purchase"), "无权发起申购单")
        with engine.begin() as db:
            check(
                not db.scalar(
                    select(purchases.c.id).where(purchases.c.document == form.document)
                ),
                "申购单号已存在，请更换",
                409,
            )
            cleaned = validate_purchase_lines(db, form.lines)
            sup_dept_id, sup_name = resolve_supplier(
                db, form.supplier_dept_id, form.supplier_name
            )
            threshold = current_threshold(db)
            pid = db.execute(
                purchases.insert().values(
                    document=form.document,
                    requester_id=user["id"],
                    department_id=user.get("department_id"),
                    urgency=form.urgency,
                    needed_by=form.needed_by,
                    reason=form.reason,
                    status="待初审",
                    version=1,
                    threshold_snapshot=threshold,
                    supplier_dept_id=sup_dept_id,
                    supplier_name=sup_name,
                    created=flows.local_now(),
                )
            ).lastrowid
            for row_data in cleaned:
                db.execute(
                    purchase_lines.insert().values(purchase_id=pid, **row_data)
                )
            log(
                db,
                user,
                "purchases.add",
                str(pid),
                {"name": form.document, "lines": len(cleaned)},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(pid, "created")
        return {"id": pid, "document": form.document, "status": "待初审"}

    @app.post("/api/purchases/{purchase_id}/revise")
    def revise_purchase(purchase_id: int, form: PurchaseRevise, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.requester_id == user["id"] or is_admin(user),
                "仅原申请人或管理员可修改申购单",
            )
            check(
                row.status in ("待初审", "已驳回"),
                "当前状态不允许修改重提",
                409,
            )
            cleaned = validate_purchase_lines(db, form.lines)
            sup_dept_id, sup_name = resolve_supplier(
                db, form.supplier_dept_id, form.supplier_name
            )
            new_ver = row.version + 1
            threshold = current_threshold(db)
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(
                    urgency=form.urgency,
                    needed_by=form.needed_by,
                    reason=form.reason,
                    status="待初审",
                    version=new_ver,
                    threshold_snapshot=threshold,
                    reject_reason="",
                    first_approver_id=None,
                    first_approved_at=None,
                    first_comment="",
                    final_approver_id=None,
                    final_approved_at=None,
                    final_comment="",
                    supplier_dept_id=sup_dept_id,
                    supplier_name=sup_name,
                )
            )
            db.execute(
                purchase_lines.delete().where(purchase_lines.c.purchase_id == row.id)
            )
            for row_data in cleaned:
                db.execute(
                    purchase_lines.insert().values(purchase_id=row.id, **row_data)
                )
            log(
                db,
                user,
                "purchases.revise",
                str(row.id),
                {"name": row.document, "version": new_ver},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "revised")
        return {"id": purchase_id, "status": "待初审", "version": new_ver}

    def _apply_line_adjustments(db, purchase_id: int, lines: list, adjusts: list[ApproveLineAdjust]):
        adj_map = {a.line_id: a.approved_qty for a in adjusts}
        total = Decimal("0.00")
        for l in lines:
            qty = adj_map.get(l.id, l.approved_qty if l.approved_qty is not None else l.requested_qty)
            db.execute(
                purchase_lines.update()
                .where(purchase_lines.c.id == l.id)
                .values(approved_qty=qty)
            )
            total += flows.value(qty, l.est_cost)
        return total

    @app.post("/api/purchases/{purchase_id}/first-approve")
    def first_approve(purchase_id: int, form: PurchaseApproveIn, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(row.status == "待初审", "仅待初审单据可执行初审", 409)
            check(can_first_approve(db, user, row), "无权对该部门申购单执行初审（且不能自审）")
            lines = db.execute(
                select(purchase_lines)
                .where(purchase_lines.c.purchase_id == row.id)
                .order_by(purchase_lines.c.id)
                .with_for_update()
            ).all()
            total = _apply_line_adjustments(db, row.id, lines, form.lines)
            needs_final = total > row.threshold_snapshot
            next_status = "待终审" if needs_final else "已批准"
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(
                    status=next_status,
                    first_approver_id=user["id"],
                    first_approved_at=flows.local_now(),
                    first_comment=form.comment,
                )
            )
            log(
                db,
                user,
                "purchases.first_approve",
                str(row.id),
                {"name": row.document, "status": next_status, "total": str(total)},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "need_final" if needs_final else "approved")
        return {"id": purchase_id, "status": next_status, "needs_final": needs_final}

    @app.post("/api/purchases/{purchase_id}/final-approve")
    def final_approve(purchase_id: int, form: PurchaseApproveIn, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(row.status == "待终审", "仅待终审单据可执行终审", 409)
            check(can_final_approve(user, row), "无财务/总经理终审权限（且不能自审）")
            lines = db.execute(
                select(purchase_lines)
                .where(purchase_lines.c.purchase_id == row.id)
                .order_by(purchase_lines.c.id)
                .with_for_update()
            ).all()
            total = _apply_line_adjustments(db, row.id, lines, form.lines)
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(
                    status="已批准",
                    final_approver_id=user["id"],
                    final_approved_at=flows.local_now(),
                    final_comment=form.comment,
                )
            )
            log(
                db,
                user,
                "purchases.final_approve",
                str(row.id),
                {"name": row.document, "total": str(total)},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "approved")
        return {"id": purchase_id, "status": "已批准"}

    @app.post("/api/purchases/{purchase_id}/reject")
    def reject_purchase(purchase_id: int, form: PurchaseRejectIn, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(row.status in ("待初审", "待终审"), "当前状态不可驳回", 409)
            if row.status == "待初审":
                check(can_first_approve(db, user, row), "无权驳回该部门初审单据")
            else:
                check(can_final_approve(user, row), "无财务/总经理终审驳回权限")
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(status="已驳回", reject_reason=form.reason)
            )
            log(
                db,
                user,
                "purchases.reject",
                str(row.id),
                {"name": row.document, "reason": form.reason},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "rejected")
        return {"id": purchase_id, "status": "已驳回"}

    @app.post("/api/purchases/{purchase_id}/cancel")
    def cancel_purchase(purchase_id: int, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.requester_id == user["id"] or is_admin(user),
                "仅原申请人或管理员可取消申购单",
            )
            check(
                row.status in ("待初审", "待终审", "已驳回", "已批准"),
                "已完成、部分入库或已取消单据不可取消",
                409,
            )
            has_recv = db.scalar(
                select(purchase_lines.c.id)
                .where(
                    purchase_lines.c.purchase_id == row.id,
                    purchase_lines.c.received_qty > 0,
                )
                .limit(1)
            )
            check(not has_recv, "已有入库记录，不可取消", 409)
            has_del = db.scalar(
                select(deliveries.c.id)
                .where(
                    deliveries.c.purchase_id == row.id,
                    deliveries.c.status != "已取消",
                )
                .limit(1)
            )
            check(not has_del, "存在未取消的关联送货单，请先取消送货单", 409)
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(status="已取消")
            )
            log(db, user, "purchases.cancel", str(row.id), {"name": row.document})
        return {"id": purchase_id, "status": "已取消"}

    @app.post("/api/purchases/{purchase_id}/lines/{line_id}/decide")
    def decide_temp_line(
        purchase_id: int, line_id: int, form: TempDecisionIn, user: dep
    ):
        check(can_decide_temp(user, form.action), "无权对该临时品名做入库决策")
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.status not in ("已完成", "已取消"),
                "已完成或已取消单据不可变更入库决策",
                409,
            )
            line = db.execute(
                select(purchase_lines)
                .where(
                    purchase_lines.c.id == line_id,
                    purchase_lines.c.purchase_id == purchase_id,
                )
                .with_for_update()
            ).first()
            check(line is not None, "申购明细行不存在", 404)
            check(line.received_qty == 0, "该行已有入库记录，不可变更决策", 409)

            if form.action == "skip":
                db.execute(
                    purchase_lines.update()
                    .where(purchase_lines.c.id == line.id)
                    .values(
                        stock_decision="skip",
                        decision_by=user["id"],
                        decision_note=form.note or "管理人员决定不入库",
                    )
                )
                next_status = recompute_purchase_status(db, purchase_id)
                log(
                    db,
                    user,
                    "purchases.decide",
                    str(line.id),
                    {"name": row.document, "decision": "skip", "temp": line.temp_name},
                )
                return {
                    "line_id": line.id,
                    "stock_decision": "skip",
                    "status": next_status,
                }

            # action == "archive": bind existing item or create new catalog item
            if form.existing_item_id is not None:
                target_item = db.execute(
                    select(items).where(items.c.id == form.existing_item_id)
                ).first()
                check(target_item is not None, "所选档案物资不存在", 422)
                target_item_id = target_item.id
                note = form.note or f"已关联正式档案：{target_item.code} {target_item.name}"
            else:
                check(bool(form.code.strip()), "请填写正式物资编码", 422)
                check(bool(form.name.strip()), "请填写物资名称", 422)
                check(bool(form.spec.strip()), "请填写物资规格", 422)
                check(bool(form.unit.strip()), "请填写基本单位", 422)
                cat_id = form.category_id
                if cat_id is None:
                    cat_id = db.scalar(
                        select(categories.c.id).where(categories.c.parent_id.is_(None))
                    )
                check(
                    db.scalar(select(categories.c.id).where(categories.c.id == cat_id))
                    is not None,
                    "所属分类不存在",
                    422,
                )
                check(
                    not db.scalar(
                        select(items.c.id).where(items.c.code == form.code.strip())
                    ),
                    "物资编码已存在",
                    409,
                )
                target_item_id = db.execute(
                    items.insert().values(
                        code=form.code.strip(),
                        name=form.name.strip(),
                        spec=form.spec.strip(),
                        brand=form.brand.strip(),
                        model=form.model.strip(),
                        unit=form.unit.strip(),
                        category_id=cat_id,
                        expiry_required=form.expiry_required,
                    )
                ).lastrowid
                note = form.note or f"已正式建档并入库：{form.code.strip()}"

            db.execute(
                purchase_lines.update()
                .where(purchase_lines.c.id == line.id)
                .values(
                    item_id=target_item_id,
                    stock_decision="stock",
                    decision_by=user["id"],
                    decision_note=note,
                )
            )
            next_status = recompute_purchase_status(db, purchase_id)
            log(
                db,
                user,
                "purchases.decide",
                str(line.id),
                {
                    "name": row.document,
                    "decision": "stock",
                    "item_id": target_item_id,
                },
            )
            return {
                "line_id": line.id,
                "item_id": target_item_id,
                "stock_decision": "stock",
                "status": next_status,
            }

    @app.post("/api/purchases/{purchase_id}/dispatch")
    def dispatch_supplier(purchase_id: int, form: DispatchIn, user: dep):
        check(
            is_admin(user)
            or can(user, "purchase_approve")
            or can(user, "purchase_final")
            or has_receive(user),
            "无权派发供应商",
        )
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.status in ("已批准", "部分入库"),
                "仅已批准或部分入库申购单可派发供应商",
                409,
            )
            check(form.supplier_dept_id is not None, "请选择要派发的供应商部门", 422)
            sup_dept_id, sup_name = resolve_supplier(
                db, form.supplier_dept_id, form.supplier_name
            )
            db.execute(
                purchases.update()
                .where(purchases.c.id == row.id)
                .values(
                    fulfill_mode="supplier",
                    supplier_dept_id=sup_dept_id,
                    supplier_name=sup_name,
                )
            )
            log(
                db,
                user,
                "purchases.dispatch",
                str(row.id),
                {"name": row.document, "supplier": sup_name},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "dispatched")
        return {"id": purchase_id, "supplier_dept_id": sup_dept_id, "supplier_name": sup_name}

    @app.post("/api/purchases/{purchase_id}/to-delivery")
    def purchase_to_delivery(purchase_id: int, form: ToDeliveryIn, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.status in ("已批准", "部分入库"),
                "仅已批准或部分入库申购单可转送货交接",
                409,
            )
            check(
                is_admin(user)
                or (
                    has_deliver(user)
                    and row.supplier_dept_id is not None
                    and user.get("department_id") == row.supplier_dept_id
                ),
                "仅已派发的供应商经办人或管理员可转为送货单",
            )
            check(
                row.supplier_dept_id is not None or bool(row.supplier_name),
                "请先派发供应商后再转送货单",
                422,
            )
            check(
                not db.scalar(
                    select(deliveries.c.id).where(deliveries.c.document == form.document)
                ),
                "送货单号已存在，请更换单号",
                409,
            )
            p_lines = {
                l.id: l
                for l in db.execute(
                    select(purchase_lines)
                    .where(purchase_lines.c.purchase_id == row.id)
                    .with_for_update()
                )
            }
            transit = in_transit_map(db, list(p_lines.keys()))
            today = flows.local_now().date()
            item_ids = {
                p_lines[l.purchase_line_id].item_id
                for l in form.lines
                if l.purchase_line_id in p_lines and p_lines[l.purchase_line_id].item_id
            }
            catalog = (
                {r.id: r for r in db.execute(select(items).where(items.c.id.in_(item_ids)))}
                if item_ids
                else {}
            )

            seen_pl = set()
            prepared_lines = []
            for idx, dl in enumerate(form.lines, 1):
                pl = p_lines.get(dl.purchase_line_id)
                check(pl is not None, f"第 {idx} 行申购明细不存在", 422)
                check(dl.purchase_line_id not in seen_pl, "同一申购明细请合并填写", 422)
                seen_pl.add(dl.purchase_line_id)
                check(
                    pl.stock_decision == "stock" and pl.item_id is not None,
                    f"第 {idx} 行尚未建档确定入库，不能发起送货入库",
                    422,
                )
                eff_qty = pl.approved_qty if pl.approved_qty is not None else pl.requested_qty
                remaining = eff_qty - pl.received_qty - transit.get(pl.id, Decimal("0"))
                check(
                    dl.qty <= remaining,
                    f"第 {idx} 行送货数量超出剩余待交货数量（{remaining}）",
                    422,
                )
                it = catalog.get(pl.item_id)
                check(it is not None, f"第 {idx} 行物资档案不存在", 422)
                check(
                    not it.expiry_required or (dl.batch.strip() and dl.expiry),
                    f"第 {idx} 行效期物资必须填写批号和到期日",
                    422,
                )
                check(
                    not dl.expiry or dl.expiry >= today,
                    f"第 {idx} 行物资已过期，不能送货",
                    422,
                )
                prepared_lines.append(
                    {
                        "purchase_line_id": pl.id,
                        "item_id": pl.item_id,
                        "qty": dl.qty,
                        "cost": dl.cost,
                        "batch": dl.batch.strip(),
                        "expiry": dl.expiry,
                        "remark": dl.remark,
                    }
                )

            did = db.execute(
                deliveries.insert().values(
                    document=form.document,
                    supplier_dept_id=row.supplier_dept_id,
                    supplier_name=row.supplier_name,
                    supplier_user_id=user["id"],
                    purchase_id=row.id,
                    status="待验收",
                    version=1,
                    delivered_at=form.delivered_at or flows.local_now(),
                    note=form.note or f"关联申购单：{row.document}",
                )
            ).lastrowid
            for line_data in prepared_lines:
                db.execute(
                    delivery_lines.insert().values(delivery_id=did, **line_data)
                )
            if not row.fulfill_mode:
                db.execute(
                    purchases.update()
                    .where(purchases.c.id == row.id)
                    .values(fulfill_mode="supplier")
                )
            log(
                db,
                user,
                "purchases.to_delivery",
                str(row.id),
                {"name": row.document, "delivery": form.document},
            )
        from .notify import notify_delivery_event

        notify_delivery_event(did, "created")
        return {"delivery_id": did, "document": form.document, "status": "待验收"}

    @app.post("/api/purchases/{purchase_id}/direct-receive")
    def purchase_direct_receive(purchase_id: int, form: DirectReceiveIn, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(purchases)
                .where(purchases.c.id == purchase_id)
                .with_for_update()
            ).first()
            check(row is not None, "申购单不存在", 404)
            check(
                row.status in ("已批准", "部分入库"),
                "仅已批准或部分入库申购单可直接入库",
                409,
            )
            check(
                not db.scalar(
                    select(entries.c.id)
                    .where(entries.c.kind == "入库", entries.c.document == form.document)
                    .limit(1)
                ),
                "该入库单号已入账，请更换单号",
                409,
            )
            p_lines = {
                l.id: l
                for l in db.execute(
                    select(purchase_lines)
                    .where(purchase_lines.c.purchase_id == row.id)
                    .with_for_update()
                )
            }
            transit = in_transit_map(db, list(p_lines.keys()))
            today = flows.local_now().date()
            stamp = flows.local_now()

            item_ids = {
                p_lines[l.purchase_line_id].item_id
                for l in form.lines
                if l.purchase_line_id in p_lines and p_lines[l.purchase_line_id].item_id
            }
            catalog = (
                {
                    r.id: r
                    for r in db.execute(
                        select(items)
                        .where(items.c.id.in_(item_ids))
                        .order_by(items.c.id)
                        .with_for_update()
                    )
                }
                if item_ids
                else {}
            )
            shelf_ids = {p.shelf_id for l in form.lines for p in l.places}
            slots = {
                s.id: s
                for s in db.execute(
                    select(shelves, warehouses.c.name.label("room"))
                    .join(warehouses)
                    .where(shelves.c.id.in_(shelf_ids), shelves.c.active)
                    .order_by(shelves.c.id)
                    .with_for_update()
                )
                if can(user, "receive", s.warehouse_id, s.id)
            }

            seen_pl = set()
            for i, line in enumerate(form.lines, 1):
                pl = p_lines.get(line.purchase_line_id)
                check(pl is not None, f"第 {i} 行申购明细不存在", 422)
                check(line.purchase_line_id not in seen_pl, "同一申购明细请合并分配", 422)
                seen_pl.add(line.purchase_line_id)
                check(
                    pl.stock_decision == "stock" and pl.item_id is not None,
                    f"第 {i} 行尚未确定正式档案入库，请先建档或决策不入库",
                    422,
                )
                it = catalog.get(pl.item_id)
                check(it is not None, f"第 {i} 行物资档案不存在", 422)
                check(
                    not it.expiry_required or (line.batch.strip() and line.expiry),
                    f"第 {i} 行效期物资必须填写批号和到期日",
                    422,
                )
                check(
                    not line.expiry or line.expiry >= today,
                    f"第 {i} 行物资已过期，不能入库",
                    422,
                )
                check(
                    len({p.shelf_id for p in line.places}) == len(line.places),
                    f"第 {i} 行货架重复",
                    422,
                )
                total_line_qty = sum((p.qty for p in line.places), Decimal("0"))
                eff_qty = pl.approved_qty if pl.approved_qty is not None else pl.requested_qty
                remaining = eff_qty - pl.received_qty - transit.get(pl.id, Decimal("0"))
                check(
                    total_line_qty <= remaining,
                    f"第 {i} 行入库总数超出剩余待入库数量（{remaining}）",
                    422,
                )

                allocated = Decimal(0)
                for j, p in enumerate(line.places):
                    slot = slots.get(p.shelf_id)
                    check(
                        slot and slot.warehouse_id == p.warehouse_id,
                        f"第 {i} 行库房货架不匹配、停用或无入库权限",
                        403,
                    )
                    amount = flows.value(allocated + p.qty, line.cost) - flows.value(
                        allocated, line.cost
                    )
                    allocated += p.qty
                    values = flows.credit(
                        db, it.id, slot, line.batch.strip(), line.expiry, p.qty, amount
                    )
                    db.execute(
                        entries.insert().values(
                            **values,
                            document=form.document,
                            kind="入库",
                            request_id=str(
                                uuid5(
                                    NAMESPACE_URL,
                                    f"jq/purchase-recv/{row.id}/{form.document}/{i}/{j}",
                                )
                            ),
                            user_id=user["id"],
                            occurred=stamp,
                            qty=p.qty,
                            cost=line.cost,
                            amount=amount,
                        )
                    )
                db.execute(
                    purchase_lines.update()
                    .where(purchase_lines.c.id == pl.id)
                    .values(received_qty=pl.received_qty + total_line_qty)
                )

            if not row.fulfill_mode:
                db.execute(
                    purchases.update()
                    .where(purchases.c.id == row.id)
                    .values(fulfill_mode="direct")
                )
            next_status = recompute_purchase_status(db, row.id)
            log(
                db,
                user,
                "purchases.direct_receive",
                str(row.id),
                {"name": row.document, "receipt": form.document, "status": next_status},
            )
        from .notify import notify_purchase_event

        notify_purchase_event(purchase_id, "received")
        return {"id": purchase_id, "document": form.document, "status": next_status}
