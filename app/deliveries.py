"""Supplier deliveries, warehouse inspection, revision and dual-signature handoff."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import flows
from .access import can, check, log
from .db import (
    deliveries,
    delivery_lines,
    departments,
    engine,
    entries,
    items,
    purchase_lines,
    shelves,
    users,
    warehouses,
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DeliveryLineIn(Form):
    item_id: int = Field(gt=0)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    batch: str = Field(default="", max_length=80)
    expiry: date | None = None
    remark: str = Field(default="", max_length=200)


class DeliveryCreate(Form):
    document: str = Field(min_length=1, max_length=80)
    supplier_dept_id: int | None = Field(default=None, gt=0)
    supplier_name: str = Field(default="", max_length=80)
    delivered_at: datetime | None = None
    note: str = Field(default="", max_length=300)
    lines: list[DeliveryLineIn] = Field(min_length=1, max_length=200)


class DeliveryRevise(Form):
    note: str = Field(default="", max_length=300)
    delivered_at: datetime | None = None
    lines: list[DeliveryLineIn] = Field(min_length=1, max_length=200)


class InspectLineIn(Form):
    line_id: int = Field(gt=0)
    accepted_qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    warehouse_id: int = Field(gt=0)
    shelf_id: int = Field(gt=0)
    remark: str = Field(default="", max_length=200)


class DeliveryInspect(Form):
    lines: list[InspectLineIn] = Field(min_length=1, max_length=200)


class RejectLineIn(Form):
    line_id: int = Field(gt=0)
    accepted_qty: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4
    )
    remark: str = Field(default="", max_length=200)


class DeliveryReject(Form):
    reason: str = Field(min_length=1, max_length=300)
    lines: list[RejectLineIn] = Field(default_factory=list, max_length=200)


class DeliverySign(Form):
    side: Literal["supplier", "keeper"]
    version: int = Field(ge=1)
    signature: str = Field(min_length=100, max_length=60000)


def is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def has_deliver(user: dict) -> bool:
    return can(user, "deliver")


def has_receive(user: dict) -> bool:
    return any("receive" in g["actions"] for g in user["grants"])


def owns_delivery(user: dict, row) -> bool:
    if is_admin(user):
        return True
    if not has_deliver(user):
        return False
    if user.get("department_id") is not None:
        return row.supplier_dept_id == user["department_id"]
    return row.supplier_user_id == user["id"]


def keeper_can_see(user: dict, row, lines: list) -> bool:
    if is_admin(user):
        return True
    if not has_receive(user):
        return False
    if row.status in ("待验收", "待更正"):
        return True
    assigned = [l for l in lines if l.warehouse_id is not None and l.shelf_id is not None]
    if not assigned:
        return True
    return any(can(user, "receive", l.warehouse_id, l.shelf_id) for l in assigned)


def keeper_can_sign(user: dict, lines: list) -> bool:
    if is_admin(user):
        return True
    if not lines or any(l.warehouse_id is None or l.shelf_id is None for l in lines):
        return False
    return all(can(user, "receive", l.warehouse_id, l.shelf_id) for l in lines)


def display_name(user: dict) -> str:
    return user.get("name") or user["username"]


def validate_lines(db, lines: list[DeliveryLineIn]):
    item_ids = {l.item_id for l in lines}
    catalog = {
        r.id: r
        for r in db.execute(select(items).where(items.c.id.in_(item_ids)))
    }
    today = flows.local_now().date()
    for i, line in enumerate(lines, 1):
        it = catalog.get(line.item_id)
        check(it is not None, f"第 {i} 行物资不存在", 422)
        check(
            not it.expiry_required or (line.batch.strip() and line.expiry),
            f"第 {i} 行效期物资必须填写批号和到期日",
            422,
        )
        check(
            not line.expiry or line.expiry >= today,
            f"第 {i} 行物资已过期，不能送货",
            422,
        )
        check(
            flows.value(line.qty, line.cost) < 10**16,
            f"第 {i} 行金额超出范围",
            422,
        )


def serialize_delivery(row, lines: list, user: dict, include_sig: bool = False) -> dict:
    sup_signed = (
        row.supplier_sign_version == row.version and bool(row.supplier_signature)
    )
    keep_signed = (
        row.keeper_sign_version == row.version and bool(row.keeper_signature)
    )
    out_lines = []
    total_amount = Decimal("0.00")
    for l in lines:
        eff_qty = l.accepted_qty if l.accepted_qty is not None else l.qty
        amt = flows.value(eff_qty, l.cost)
        total_amount += amt
        out_lines.append(
            {
                "id": l.id,
                "item_id": l.item_id,
                "qty": str(l.qty),
                "accepted_qty": str(l.accepted_qty) if l.accepted_qty is not None else None,
                "cost": str(l.cost),
                "amount": str(amt),
                "batch": l.batch,
                "expiry": l.expiry.isoformat() if l.expiry else None,
                "warehouse_id": l.warehouse_id,
                "shelf_id": l.shelf_id,
                "remark": l.remark,
            }
        )
    data = {
        "id": row.id,
        "document": row.document,
        "supplier_dept_id": row.supplier_dept_id,
        "supplier_name": row.supplier_name,
        "supplier_user_id": row.supplier_user_id,
        "purchase_id": row.purchase_id,
        "status": row.status,
        "version": row.version,
        "delivered_at": row.delivered_at.isoformat(timespec="seconds"),
        "note": row.note,
        "reject_reason": row.reject_reason,
        "inspector_id": row.inspector_id,
        "inspected_at": row.inspected_at.isoformat(timespec="seconds")
        if row.inspected_at
        else None,
        "supplier_signed": sup_signed,
        "supplier_sign_name": row.supplier_sign_name if sup_signed else None,
        "supplier_signed_at": row.supplier_signed_at.isoformat(timespec="seconds")
        if sup_signed and row.supplier_signed_at
        else None,
        "keeper_signed": keep_signed,
        "keeper_sign_name": row.keeper_sign_name if keep_signed else None,
        "keeper_signed_at": row.keeper_signed_at.isoformat(timespec="seconds")
        if keep_signed and row.keeper_signed_at
        else None,
        "posted_at": row.posted_at.isoformat(timespec="seconds")
        if row.posted_at
        else None,
        "created": row.created.isoformat(timespec="seconds"),
        "total_amount": str(total_amount),
        "lines": out_lines,
        "can_supplier": owns_delivery(user, row),
        "can_keeper": keeper_can_see(user, row, lines),
        "can_keeper_sign": keeper_can_sign(user, lines),
    }
    if include_sig:
        data["supplier_signature"] = row.supplier_signature if sup_signed else None
        data["keeper_signature"] = row.keeper_signature if keep_signed else None
    return data


def register(app, dep):
    @app.get("/api/deliveries")
    def list_deliveries(user: dep):
        check(has_deliver(user) or has_receive(user), "无权查看送货交接")
        with engine.connect() as db:
            rows = db.execute(
                select(deliveries).order_by(deliveries.c.id.desc())
            ).all()
            if not rows:
                return []
            line_map: dict[int, list] = {r.id: [] for r in rows}
            for l in db.execute(
                select(delivery_lines)
                .where(delivery_lines.c.delivery_id.in_(line_map.keys()))
                .order_by(delivery_lines.c.id)
            ):
                line_map[l.delivery_id].append(l)
            result = []
            for r in rows:
                lines = line_map[r.id]
                if (
                    is_admin(user)
                    or owns_delivery(user, r)
                    or keeper_can_see(user, r, lines)
                ):
                    result.append(serialize_delivery(r, lines, user, include_sig=False))
            return result

    @app.get("/api/deliveries/{delivery_id}")
    def get_delivery(delivery_id: int, user: dep):
        check(has_deliver(user) or has_receive(user), "无权查看送货交接")
        with engine.connect() as db:
            row = db.execute(
                select(deliveries).where(deliveries.c.id == delivery_id)
            ).first()
            check(row is not None, "送货单不存在", 404)
            lines = db.execute(
                select(delivery_lines)
                .where(delivery_lines.c.delivery_id == row.id)
                .order_by(delivery_lines.c.id)
            ).all()
            check(
                is_admin(user)
                or owns_delivery(user, row)
                or keeper_can_see(user, row, lines),
                "无权查看该送货单",
            )
            return serialize_delivery(row, lines, user, include_sig=True)

    @app.post("/api/deliveries")
    def create_delivery(form: DeliveryCreate, user: dep):
        check(has_deliver(user), "无权发起送货单")
        with engine.begin() as db:
            check(
                not db.scalar(
                    select(deliveries.c.id).where(deliveries.c.document == form.document)
                ),
                "送货单号已存在，请更换单号",
                409,
            )
            check(
                not db.scalar(
                    select(entries.c.id)
                    .where(entries.c.kind == "入库", entries.c.document == form.document)
                    .limit(1)
                ),
                "该单号已在物资流水中入账，请更换单号",
                409,
            )
            validate_lines(db, form.lines)
            if is_admin(user) and form.supplier_dept_id is not None:
                dept = db.execute(
                    select(departments).where(
                        departments.c.id == form.supplier_dept_id,
                        departments.c.active,
                    )
                ).first()
                check(dept is not None, "所选供应商部门不存在或已停用", 422)
                dept_id = dept.id
                sup_name = form.supplier_name or dept.name
            else:
                dept_id = user.get("department_id")
                dept_name = (
                    db.scalar(
                        select(departments.c.name).where(departments.c.id == dept_id)
                    )
                    if dept_id is not None
                    else None
                )
                sup_name = dept_name or form.supplier_name or display_name(user)
            now_stamp = flows.local_now()
            delivered_at = form.delivered_at or now_stamp
            check(
                delivered_at.tzinfo is None,
                "送货时间应为北京时间",
                422,
            )
            did = db.execute(
                deliveries.insert().values(
                    document=form.document,
                    supplier_dept_id=dept_id,
                    supplier_name=sup_name[:80],
                    supplier_user_id=user["id"],
                    status="待验收",
                    version=1,
                    delivered_at=delivered_at.replace(microsecond=0),
                    note=form.note,
                    reject_reason="",
                )
            ).lastrowid
            for l in form.lines:
                db.execute(
                    delivery_lines.insert().values(
                        delivery_id=did,
                        item_id=l.item_id,
                        qty=l.qty,
                        accepted_qty=l.qty,
                        cost=l.cost,
                        batch=l.batch.strip(),
                        expiry=l.expiry,
                        remark=l.remark,
                    )
                )
            log(
                db,
                user,
                "deliveries.add",
                str(did),
                {"name": form.document, "supplier": sup_name},
            )
        from .notify import notify_delivery_event

        notify_delivery_event(did, "created")
        return {"id": did, "document": form.document}

    @app.post("/api/deliveries/{delivery_id}/revise")
    def revise_delivery(delivery_id: int, form: DeliveryRevise, user: dep):
        check(has_deliver(user), "无权更正送货单")
        with engine.begin() as db:
            row = db.execute(
                select(deliveries)
                .where(deliveries.c.id == delivery_id)
                .with_for_update()
            ).first()
            check(row is not None, "送货单不存在", 404)
            check(owns_delivery(user, row), "仅原供应商或管理员可更正此送货单")
            check(
                row.status in ("待验收", "待更正"),
                "当前状态不允许更正送货明细",
                409,
            )
            validate_lines(db, form.lines)
            db.execute(
                delivery_lines.delete().where(delivery_lines.c.delivery_id == row.id)
            )
            for l in form.lines:
                db.execute(
                    delivery_lines.insert().values(
                        delivery_id=row.id,
                        item_id=l.item_id,
                        qty=l.qty,
                        accepted_qty=l.qty,
                        cost=l.cost,
                        batch=l.batch.strip(),
                        expiry=l.expiry,
                        remark=l.remark,
                    )
                )
            next_version = row.version + 1
            delivered_at = form.delivered_at or row.delivered_at
            check(delivered_at.tzinfo is None, "送货时间应为北京时间", 422)
            db.execute(
                deliveries.update()
                .where(deliveries.c.id == row.id)
                .values(
                    status="待验收",
                    version=next_version,
                    delivered_at=delivered_at.replace(microsecond=0),
                    note=form.note,
                    reject_reason="",
                    inspector_id=None,
                    inspected_at=None,
                    supplier_sign_user_id=None,
                    supplier_sign_name=None,
                    supplier_signature=None,
                    supplier_signed_at=None,
                    supplier_sign_version=None,
                    keeper_sign_user_id=None,
                    keeper_sign_name=None,
                    keeper_signature=None,
                    keeper_signed_at=None,
                    keeper_sign_version=None,
                )
            )
            log(
                db,
                user,
                "deliveries.revise",
                str(row.id),
                {"name": row.document, "version": next_version},
            )
        from .notify import notify_delivery_event

        notify_delivery_event(delivery_id, "revised")
        return {"id": delivery_id, "version": next_version, "status": "待验收"}

    @app.post("/api/deliveries/{delivery_id}/reject")
    def reject_delivery(delivery_id: int, form: DeliveryReject, user: dep):
        check(has_receive(user), "无权退回送货单")
        with engine.begin() as db:
            row = db.execute(
                select(deliveries)
                .where(deliveries.c.id == delivery_id)
                .with_for_update()
            ).first()
            check(row is not None, "送货单不存在", 404)
            check(
                row.status in ("待验收", "待签字"),
                "当前状态不允许退回更正",
                409,
            )
            lines = {
                l.id: l
                for l in db.execute(
                    select(delivery_lines)
                    .where(delivery_lines.c.delivery_id == row.id)
                    .with_for_update()
                )
            }
            for item_line in form.lines:
                old = lines.get(item_line.line_id)
                check(old is not None, "明细行不存在", 422)
                vals = {"remark": item_line.remark}
                if item_line.accepted_qty is not None:
                    check(
                        item_line.accepted_qty <= old.qty,
                        "实收合格数量不能大于送货数量",
                        422,
                    )
                    vals["accepted_qty"] = item_line.accepted_qty
                db.execute(
                    delivery_lines.update()
                    .where(delivery_lines.c.id == old.id)
                    .values(**vals)
                )
            db.execute(
                deliveries.update()
                .where(deliveries.c.id == row.id)
                .values(
                    status="待更正",
                    reject_reason=form.reason,
                    inspector_id=user["id"],
                    inspected_at=flows.local_now(),
                    supplier_sign_user_id=None,
                    supplier_sign_name=None,
                    supplier_signature=None,
                    supplier_signed_at=None,
                    supplier_sign_version=None,
                    keeper_sign_user_id=None,
                    keeper_sign_name=None,
                    keeper_signature=None,
                    keeper_signed_at=None,
                    keeper_sign_version=None,
                )
            )
            log(
                db,
                user,
                "deliveries.reject",
                str(row.id),
                {"name": row.document, "reason": form.reason},
            )
        from .notify import notify_delivery_event

        notify_delivery_event(delivery_id, "rejected")
        return {"id": delivery_id, "status": "待更正"}

    @app.post("/api/deliveries/{delivery_id}/inspect")
    def inspect_delivery(delivery_id: int, form: DeliveryInspect, user: dep):
        check(has_receive(user), "无权进行到货核验")
        with engine.begin() as db:
            row = db.execute(
                select(deliveries)
                .where(deliveries.c.id == delivery_id)
                .with_for_update()
            ).first()
            check(row is not None, "送货单不存在", 404)
            check(
                row.status in ("待验收", "待签字"),
                "当前状态不允许核验分仓",
                409,
            )
            existing = {
                l.id: l
                for l in db.execute(
                    select(delivery_lines)
                    .where(delivery_lines.c.delivery_id == row.id)
                    .order_by(delivery_lines.c.id)
                    .with_for_update()
                )
            }
            check(
                len(form.lines) == len(existing)
                and {l.line_id for l in form.lines} == set(existing.keys()),
                "请完整核验所有送货明细行",
                422,
            )
            shelf_ids = {l.shelf_id for l in form.lines}
            slots = {
                s.id: s
                for s in db.execute(
                    select(shelves)
                    .where(shelves.c.id.in_(shelf_ids), shelves.c.active)
                    .with_for_update()
                )
            }
            today = flows.local_now().date()
            for i, line_in in enumerate(form.lines, 1):
                old = existing[line_in.line_id]
                check(
                    line_in.accepted_qty <= old.qty,
                    f"第 {i} 行实收合格数不能超过送货数",
                    422,
                )
                check(
                    not old.expiry or old.expiry >= today,
                    f"第 {i} 行批次已过期，请退回供应商更正",
                    422,
                )
                slot = slots.get(line_in.shelf_id)
                check(
                    slot is not None and slot.warehouse_id == line_in.warehouse_id,
                    f"第 {i} 行库房与货架不匹配或已停用",
                    422,
                )
                check(
                    can(user, "receive", line_in.warehouse_id, line_in.shelf_id),
                    f"第 {i} 行目标库房/货架无入库权限",
                )
                db.execute(
                    delivery_lines.update()
                    .where(delivery_lines.c.id == old.id)
                    .values(
                        accepted_qty=line_in.accepted_qty,
                        warehouse_id=line_in.warehouse_id,
                        shelf_id=line_in.shelf_id,
                        remark=line_in.remark,
                    )
                )
            # Re-inspection clears prior signatures so both parties sign the verified allocation.
            db.execute(
                deliveries.update()
                .where(deliveries.c.id == row.id)
                .values(
                    status="待签字",
                    reject_reason="",
                    inspector_id=user["id"],
                    inspected_at=flows.local_now(),
                    supplier_sign_user_id=None,
                    supplier_sign_name=None,
                    supplier_signature=None,
                    supplier_signed_at=None,
                    supplier_sign_version=None,
                    keeper_sign_user_id=None,
                    keeper_sign_name=None,
                    keeper_signature=None,
                    keeper_signed_at=None,
                    keeper_sign_version=None,
                )
            )
            log(
                db,
                user,
                "deliveries.inspect",
                str(row.id),
                {"name": row.document, "version": row.version},
            )
        from .notify import notify_delivery_event

        notify_delivery_event(delivery_id, "inspected")
        return {"id": delivery_id, "status": "待签字"}

    @app.post("/api/deliveries/{delivery_id}/sign")
    def sign_delivery(delivery_id: int, form: DeliverySign, user: dep):
        if not form.signature.startswith("data:image/png;base64,"):
            raise HTTPException(422, "请提供有效的手写签名图片")
        with engine.begin() as db:
            row = db.execute(
                select(deliveries)
                .where(deliveries.c.id == delivery_id)
                .with_for_update()
            ).first()
            check(row is not None, "送货单不存在", 404)
            check(row.status == "待签字", "当前单据未处于待签字状态", 409)
            check(
                form.version == row.version,
                "单据版本已变更，请刷新核对后重新签字",
                409,
            )
            lines = db.execute(
                select(delivery_lines)
                .where(delivery_lines.c.delivery_id == row.id)
                .order_by(delivery_lines.c.id)
                .with_for_update()
            ).all()
            check(
                lines
                and all(
                    l.warehouse_id is not None
                    and l.shelf_id is not None
                    and l.accepted_qty is not None
                    and l.accepted_qty > 0
                    for l in lines
                ),
                "送货单尚未完成核验分仓",
                409,
            )
            now_stamp = flows.local_now()
            signer_name = display_name(user)

            if form.side == "supplier":
                check(owns_delivery(user, row), "无权代表供方签字")
                check(
                    not (
                        row.supplier_sign_version == row.version
                        and row.supplier_signature
                    ),
                    "供方已完成当前版本签字",
                    409,
                )
                if (
                    not is_admin(user)
                    and row.keeper_sign_version == row.version
                    and row.keeper_sign_user_id == user["id"]
                ):
                    raise HTTPException(403, "同一经办人不能同时签署供收双方")
                updates = {
                    "supplier_sign_user_id": user["id"],
                    "supplier_sign_name": signer_name,
                    "supplier_signature": form.signature,
                    "supplier_signed_at": now_stamp,
                    "supplier_sign_version": row.version,
                }
                sup_done = True
                keep_done = (
                    row.keeper_sign_version == row.version
                    and bool(row.keeper_signature)
                )
                keeper_uid = row.keeper_sign_user_id
            else:
                check(keeper_can_sign(user, lines), "无目标库房货架的收货签字权限")
                check(
                    not (
                        row.keeper_sign_version == row.version
                        and row.keeper_signature
                    ),
                    "收方已完成当前版本签字",
                    409,
                )
                if (
                    not is_admin(user)
                    and row.supplier_sign_version == row.version
                    and row.supplier_sign_user_id == user["id"]
                ):
                    raise HTTPException(403, "同一经办人不能同时签署供收双方")
                updates = {
                    "keeper_sign_user_id": user["id"],
                    "keeper_sign_name": signer_name,
                    "keeper_signature": form.signature,
                    "keeper_signed_at": now_stamp,
                    "keeper_sign_version": row.version,
                }
                sup_done = (
                    row.supplier_sign_version == row.version
                    and bool(row.supplier_signature)
                )
                keep_done = True
                keeper_uid = user["id"]

            if sup_done and keep_done:
                check(
                    not db.scalar(
                        select(entries.c.id)
                        .where(
                            entries.c.kind == "入库",
                            entries.c.document == row.document,
                        )
                        .limit(1)
                    ),
                    "该单号已在物资流水中入账，请核对流水记录",
                    409,
                )
                db.execute(
                    select(items.c.id)
                    .where(items.c.id.in_({l.item_id for l in lines}))
                    .order_by(items.c.id)
                    .with_for_update()
                ).all()
                slots = {
                    s.id: s
                    for s in db.execute(
                        select(shelves, warehouses.c.name.label("room"))
                        .join(warehouses)
                        .where(
                            shelves.c.id.in_({l.shelf_id for l in lines}),
                            shelves.c.active,
                        )
                        .order_by(shelves.c.id)
                        .with_for_update()
                    )
                }
                today = now_stamp.date()
                for idx, l in enumerate(lines, 1):
                    slot = slots.get(l.shelf_id)
                    check(
                        slot is not None and slot.warehouse_id == l.warehouse_id,
                        "目标库房或货架已停用，请重新核验分仓",
                        409,
                    )
                    check(
                        not l.expiry or l.expiry >= today,
                        "单据中包含已过期批次，不能入库",
                        422,
                    )
                    amount = flows.value(l.accepted_qty, l.cost)
                    values = flows.credit(
                        db,
                        l.item_id,
                        slot,
                        l.batch.strip(),
                        l.expiry,
                        l.accepted_qty,
                        amount,
                    )
                    db.execute(
                        entries.insert().values(
                            **values,
                            document=row.document,
                            kind="入库",
                            request_id=str(
                                uuid5(
                                    NAMESPACE_URL,
                                    f"jq/delivery/{row.id}/v{row.version}/{idx}",
                                )
                            ),
                            user_id=keeper_uid,
                            occurred=now_stamp,
                            qty=l.accepted_qty,
                            cost=l.cost,
                            amount=amount,
                        )
                    )
                updates["status"] = "已入库"
                updates["posted_at"] = now_stamp
                if row.purchase_id is not None:
                    from .purchases import recompute_purchase_status

                    pl_rows = {
                        p["id"]: dict(p)
                        for p in db.execute(
                            select(purchase_lines)
                            .where(purchase_lines.c.purchase_id == row.purchase_id)
                            .order_by(purchase_lines.c.id)
                            .with_for_update()
                        ).mappings()
                    }
                    for l in lines:
                        target_pl = (
                            pl_rows.get(l.purchase_line_id)
                            if l.purchase_line_id is not None
                            else None
                        )
                        if target_pl is None:
                            target_pl = next(
                                (
                                    p
                                    for p in pl_rows.values()
                                    if p["item_id"] == l.item_id and p["stock_decision"] == "stock"
                                ),
                                None,
                            )
                        if target_pl is not None:
                            new_recv = target_pl["received_qty"] + l.accepted_qty
                            db.execute(
                                purchase_lines.update()
                                .where(purchase_lines.c.id == target_pl["id"])
                                .values(received_qty=new_recv)
                            )
                            target_pl["received_qty"] = new_recv
                    recompute_purchase_status(db, row.purchase_id)

            db.execute(
                deliveries.update().where(deliveries.c.id == row.id).values(**updates)
            )
            log(
                db,
                user,
                "deliveries.post" if sup_done and keep_done else f"deliveries.sign_{form.side}",
                str(row.id),
                {"name": row.document, "version": row.version},
            )
            posted = sup_done and keep_done
        from .notify import notify_delivery_event

        notify_delivery_event(
            delivery_id,
            "posted" if posted else f"signed_{form.side}",
        )
        return {
            "id": delivery_id,
            "status": "已入库" if posted else "待签字",
            "posted": posted,
        }

    @app.post("/api/deliveries/{delivery_id}/cancel")
    def cancel_delivery(delivery_id: int, user: dep):
        with engine.begin() as db:
            row = db.execute(
                select(deliveries)
                .where(deliveries.c.id == delivery_id)
                .with_for_update()
            ).first()
            check(row is not None, "送货单不存在", 404)
            check(owns_delivery(user, row), "仅原供应商或管理员可取消此送货单")
            check(row.status != "已入库", "已入库单据不可取消", 409)
            check(row.status != "已取消", "送货单已取消", 409)
            db.execute(
                deliveries.update()
                .where(deliveries.c.id == row.id)
                .values(status="已取消")
            )
            log(
                db,
                user,
                "deliveries.cancel",
                str(row.id),
                {"name": row.document},
            )
            return {"id": row.id, "status": "已取消"}
