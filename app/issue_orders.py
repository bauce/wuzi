"""Batch issue orders matching Sheet 4《物品领用单》(审批 / 库管 / 监督 signature lines)."""

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import excel_engine as xe
from . import flows
from .access import can, check, log
from .db import (
    balances,
    departments,
    engine,
    issue_order_lines,
    issue_orders,
    items,
    shelves,
    users,
    warehouses,
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IssueOrderLineIn(Form):
    item_id: int = Field(gt=0)
    shelf_id: int | None = Field(default=None, gt=0)
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    recipient_name: str = Field(default="", max_length=80)
    use_time: str = Field(default="", max_length=32)
    purpose: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=200)


class IssueOrderCreate(Form):
    warehouse_id: int = Field(gt=0)
    recipient_id: int | None = Field(default=None, gt=0)
    recipient_name: str = Field(default="", max_length=80)
    occurred: datetime | None = None
    purpose: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=300)
    need_approve: bool = False
    lines: list[IssueOrderLineIn] = Field(min_length=1, max_length=200)


class IssueActionIn(Form):
    comment: str = Field(default="", max_length=300)


class IssueRejectIn(Form):
    reason: str = Field(min_length=1, max_length=300)


def _is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def _can_issue_wh(user: dict, warehouse_id: int) -> bool:
    return _is_admin(user) or any(
        "issue" in g["actions"] and (g["warehouse_id"] is None or g["warehouse_id"] == warehouse_id)
        for g in user["grants"]
    )


def _gen_doc_no(db) -> str:
    stamp = flows.local_now().strftime("%Y%m%d-%H%M%S")
    suffix = uuid4().hex[:4].upper()
    candidate = f"LY-{stamp}-{suffix}"
    while db.scalar(select(issue_orders.c.id).where(issue_orders.c.document == candidate)):
        candidate = f"LY-{stamp}-{uuid4().hex[:4].upper()}"
    return candidate


def _load_orders(db, user: dict, order_ids: list[int] | None = None) -> list[dict]:
    q = select(issue_orders).order_by(issue_orders.c.id.desc())
    if order_ids is not None:
        q = q.where(issue_orders.c.id.in_(order_ids))
    rows = db.execute(q).all()
    if not rows:
        return []

    visible = [
        r
        for r in rows
        if _is_admin(user)
        or r.requester_id == user["id"]
        or r.recipient_id == user["id"]
        or can(user, "approve")
        or can(user, "issue_supervise")
        or _can_issue_wh(user, r.warehouse_id)
    ]
    if not visible:
        return []

    pids = [r.id for r in visible]
    all_lines = db.execute(
        select(issue_order_lines)
        .where(issue_order_lines.c.order_id.in_(pids))
        .order_by(issue_order_lines.c.id)
    ).all()
    line_map: dict[int, list] = {pid: [] for pid in pids}
    for l in all_lines:
        line_map[l.order_id].append(l)

    item_map = {r.id: r for r in db.execute(select(items))}
    user_map = {r.id: r for r in db.execute(select(users.c.id, users.c.username, users.c.name))}
    wh_map = {r.id: r.name for r in db.execute(select(warehouses.c.id, warehouses.c.name))}
    dept_map = {r.id: r.name for r in db.execute(select(departments.c.id, departments.c.name))}
    shelf_map = {r.id: r.name for r in db.execute(select(shelves.c.id, shelves.c.name))}

    def uname(uid):
        u = user_map.get(uid) if uid else None
        return (u.name or u.username) if u else None

    out = []
    for r in visible:
        lines_out = []
        for l in line_map[r.id]:
            it = item_map.get(l.item_id)
            lines_out.append(
                {
                    "id": l.id,
                    "item_id": l.item_id,
                    "code": it.code if it else "",
                    "name": it.name if it else f"物资#{l.item_id}",
                    "spec": " ".join(x for x in [it.brand, it.model, it.spec] if x).strip() if it else "",
                    "unit": it.unit if it else "",
                    "shelf_id": l.shelf_id,
                    "shelf_name": shelf_map.get(l.shelf_id, "") if l.shelf_id else "",
                    "qty": str(l.qty),
                    "recipient_name": l.recipient_name or r.recipient_name,
                    "use_time": l.use_time or r.occurred.isoformat(timespec="minutes").replace("T", " "),
                    "purpose": l.purpose or r.purpose,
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
                "department_id": r.department_id,
                "department_name": dept_map.get(r.department_id, "") if r.department_id else "",
                "recipient_id": r.recipient_id,
                "recipient_name": r.recipient_name or uname(r.recipient_id) or "",
                "occurred": r.occurred.isoformat(timespec="minutes"),
                "purpose": r.purpose,
                "note": r.note,
                "need_approve": bool(r.need_approve),
                "status": r.status,
                "reject_reason": r.reject_reason,
                "approver_id": r.approver_id,
                "approver_name": uname(r.approver_id),
                "approved_at": r.approved_at.isoformat(timespec="seconds") if r.approved_at else None,
                "approve_comment": r.approve_comment,
                "keeper_id": r.keeper_id,
                "keeper_name": uname(r.keeper_id),
                "issued_at": r.issued_at.isoformat(timespec="seconds") if r.issued_at else None,
                "keeper_comment": r.keeper_comment,
                "supervisor_id": r.supervisor_id,
                "supervisor_name": uname(r.supervisor_id),
                "supervised_at": r.supervised_at.isoformat(timespec="seconds") if r.supervised_at else None,
                "supervise_comment": r.supervise_comment,
                "created": r.created.isoformat(timespec="seconds"),
                "lines": lines_out,
                "can_approve": r.status == "待审批" and (_is_admin(user) or (can(user, "approve") and r.requester_id != user["id"])),
                "can_issue": r.status == "待库管出库" and _can_issue_wh(user, r.warehouse_id),
                "can_supervise": r.status == "待监督确认" and (_is_admin(user) or can(user, "issue_supervise")),
                "can_cancel": r.status in ("待审批", "待库管出库", "已驳回") and (_is_admin(user) or r.requester_id == user["id"]),
            }
        )
    return out


def register(app, dep):
    @app.get("/api/issue-orders")
    def list_issue_orders(user: dep):
        check(
            _is_admin(user)
            or can(user, "apply")
            or can(user, "approve")
            or can(user, "issue_supervise")
            or any("issue" in g["actions"] for g in user["grants"]),
            "无权查看批量领用单",
        )
        with engine.connect() as db:
            return _load_orders(db, user)

    @app.get("/api/issue-orders/export")
    def export_issue_orders(user: dep, ids: str = ""):
        check(
            _is_admin(user)
            or can(user, "apply")
            or can(user, "approve")
            or can(user, "issue_supervise")
            or can(user, "export")
            or any("issue" in g["actions"] for g in user["grants"]),
            "无权导出物品领用单",
        )
        id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()] if ids.strip() else None
        with engine.connect() as db:
            docs = _load_orders(db, user, id_list)
        check(len(docs) > 0, "没有可导出的领用单", 404)
        return xe.xlsx_response(
            xe.export_outbound_sheet(docs),
            f"物品领用单_{flows.local_now().strftime('%Y-%m-%d')}.xlsx",
        )

    @app.get("/api/issue-orders/{order_id}")
    def get_issue_order(order_id: int, user: dep):
        with engine.connect() as db:
            docs = _load_orders(db, user, [order_id])
            check(len(docs) == 1, "领用单不存在或无权查看", 404)
            return docs[0]

    @app.post("/api/issue-orders")
    def create_issue_order(form: IssueOrderCreate, user: dep):
        has_apply = can(user, "apply")
        has_wh_issue = _can_issue_wh(user, form.warehouse_id)
        check(_is_admin(user) or has_apply or has_wh_issue, "无权发起批量领用单")

        occurred = (form.occurred or flows.local_now()).replace(tzinfo=None, microsecond=0)
        with engine.begin() as db:
            wh = db.execute(select(warehouses).where(warehouses.c.id == form.warehouse_id)).first()
            check(wh is not None, "所选库房不存在", 422)

            item_ids = {l.item_id for l in form.lines}
            valid_items = set(
                db.execute(select(items.c.id).where(items.c.id.in_(item_ids))).scalars().all()
            )
            check(valid_items == item_ids, "存在无效的物资记录", 422)

            rec_name = form.recipient_name
            rec_id = form.recipient_id
            if rec_id:
                rec_u = db.execute(select(users).where(users.c.id == rec_id, users.c.active)).first()
                check(rec_u is not None, "所选领用人不存在或已停用", 422)
                if not rec_name:
                    rec_name = rec_u.name or rec_u.username

            need_approve = form.need_approve or (not has_wh_issue and not _is_admin(user))
            status = "待审批" if need_approve else "待库管出库"
            doc_no = _gen_doc_no(db)
            oid = db.execute(
                issue_orders.insert().values(
                    document=doc_no,
                    requester_id=user["id"],
                    warehouse_id=form.warehouse_id,
                    department_id=user.get("department_id"),
                    recipient_id=rec_id,
                    recipient_name=rec_name or user.get("name") or user["username"],
                    occurred=occurred,
                    purpose=form.purpose,
                    note=form.note,
                    need_approve=need_approve,
                    status=status,
                    created=flows.local_now(),
                )
            ).lastrowid
            for l in form.lines:
                db.execute(
                    issue_order_lines.insert().values(
                        order_id=oid,
                        item_id=l.item_id,
                        shelf_id=l.shelf_id,
                        qty=l.qty,
                        recipient_name=l.recipient_name or rec_name or user.get("name") or user["username"],
                        use_time=l.use_time or occurred.isoformat(timespec="minutes").replace("T", " "),
                        purpose=l.purpose or form.purpose,
                        note=l.note,
                    )
                )
            log(db, user, "issue_orders.add", str(oid), {"name": doc_no, "status": status, "lines": len(form.lines)})
        return {"id": oid, "document": doc_no, "status": status}

    @app.post("/api/issue-orders/{order_id}/approve")
    def approve_issue_order(order_id: int, form: IssueActionIn, user: dep):
        with engine.begin() as db:
            row = db.execute(select(issue_orders).where(issue_orders.c.id == order_id).with_for_update()).first()
            check(row is not None, "领用单不存在", 404)
            check(row.status == "待审批", "仅待审批单据可执行审批", 409)
            check(_is_admin(user) or (can(user, "approve") and row.requester_id != user["id"]), "无领用审批权限（且不能自审）")
            db.execute(
                issue_orders.update()
                .where(issue_orders.c.id == order_id)
                .values(
                    status="待库管出库",
                    approver_id=user["id"],
                    approved_at=flows.local_now(),
                    approve_comment=form.comment,
                )
            )
            log(db, user, "issue_orders.approve", str(order_id), {"name": row.document})
        return {"id": order_id, "status": "待库管出库"}

    @app.post("/api/issue-orders/{order_id}/issue")
    def execute_issue_order(order_id: int, form: IssueActionIn, user: dep):
        with engine.begin() as db:
            row = db.execute(select(issue_orders).where(issue_orders.c.id == order_id).with_for_update()).first()
            check(row is not None, "领用单不存在", 404)
            check(row.status == "待库管出库", "仅待库管出库单据可执行出库", 409)
            check(_can_issue_wh(user, row.warehouse_id), "无该库房出库权限")

            lines = db.execute(
                select(issue_order_lines)
                .where(issue_order_lines.c.order_id == order_id)
                .order_by(issue_order_lines.c.id)
                .with_for_update()
            ).all()
            check(len(lines) > 0, "领用单无明细行", 422)

            today = flows.local_now().date()
            rec_id = row.recipient_id or row.requester_id
            occurred_ts = min(row.occurred, flows.local_now())

            # FEFO deduction per line
            for l in lines:
                left = l.qty
                bal_q = (
                    select(balances, shelves.c.id.label("shelf_id"))
                    .join(shelves)
                    .where(
                        balances.c.item_id == l.item_id,
                        balances.c.warehouse_id == row.warehouse_id,
                        balances.c.qty > 0,
                        balances.c.quality == "合格",
                        shelves.c.active,
                    )
                    .order_by(balances.c.expiry.is_(None), balances.c.expiry, balances.c.id)
                    .with_for_update()
                )
                if l.shelf_id:
                    bal_q = bal_q.where(shelves.c.id == l.shelf_id)
                cands = [b for b in db.execute(bal_q).all() if not b.expiry or b.expiry >= today]
                avail = sum((b.qty for b in cands), Decimal("0"))
                if avail < left:
                    it = db.execute(select(items.c.name).where(items.c.id == l.item_id)).scalar()
                    raise HTTPException(409, f"库存不足：{it} 可用 {avail}，需领用 {left}")
                for b in cands:
                    if left <= 0:
                        break
                    take = min(left, b.qty)
                    flows.move(
                        db,
                        user,
                        flows.Movement(
                            request_id=uuid4(),
                            balance_id=b.id,
                            qty=take,
                            recipient_id=rec_id,
                            occurred=occurred_ts,
                        ),
                        transfer=False,
                        document=row.document,
                        purpose=l.purpose or row.purpose,
                        note=l.note or row.note,
                    )
                    left -= take

            db.execute(
                issue_orders.update()
                .where(issue_orders.c.id == order_id)
                .values(
                    status="待监督确认",
                    keeper_id=user["id"],
                    issued_at=flows.local_now(),
                    keeper_comment=form.comment,
                )
            )
            log(db, user, "issue_orders.issue", str(order_id), {"name": row.document})
        return {"id": order_id, "status": "待监督确认"}

    @app.post("/api/issue-orders/{order_id}/supervise")
    def supervise_issue_order(order_id: int, form: IssueActionIn, user: dep):
        with engine.begin() as db:
            row = db.execute(select(issue_orders).where(issue_orders.c.id == order_id).with_for_update()).first()
            check(row is not None, "领用单不存在", 404)
            check(row.status == "待监督确认", "仅已出库待监督单据可确认", 409)
            check(_is_admin(user) or can(user, "issue_supervise"), "无领用监督确认权限")
            db.execute(
                issue_orders.update()
                .where(issue_orders.c.id == order_id)
                .values(
                    status="已完成",
                    supervisor_id=user["id"],
                    supervised_at=flows.local_now(),
                    supervise_comment=form.comment,
                )
            )
            log(db, user, "issue_orders.supervise", str(order_id), {"name": row.document})
        return {"id": order_id, "status": "已完成"}

    @app.post("/api/issue-orders/{order_id}/reject")
    def reject_issue_order(order_id: int, form: IssueRejectIn, user: dep):
        with engine.begin() as db:
            row = db.execute(select(issue_orders).where(issue_orders.c.id == order_id).with_for_update()).first()
            check(row is not None, "领用单不存在", 404)
            check(row.status in ("待审批", "待库管出库"), "已出库或已完结单据不可驳回", 409)
            if row.status == "待审批":
                check(_is_admin(user) or can(user, "approve"), "无权驳回")
            else:
                check(_can_issue_wh(user, row.warehouse_id), "无权驳回")
            db.execute(
                issue_orders.update()
                .where(issue_orders.c.id == order_id)
                .values(status="已驳回", reject_reason=form.reason)
            )
            log(db, user, "issue_orders.reject", str(order_id), {"name": row.document, "reason": form.reason})
        return {"id": order_id, "status": "已驳回"}

    @app.post("/api/issue-orders/{order_id}/cancel")
    def cancel_issue_order(order_id: int, user: dep):
        with engine.begin() as db:
            row = db.execute(select(issue_orders).where(issue_orders.c.id == order_id).with_for_update()).first()
            check(row is not None, "领用单不存在", 404)
            check(row.status in ("待审批", "待库管出库", "已驳回"), "当前状态不可取消", 409)
            check(_is_admin(user) or row.requester_id == user["id"], "仅原申请人或管理员可取消")
            db.execute(issue_orders.update().where(issue_orders.c.id == order_id).values(status="已取消"))
            log(db, user, "issue_orders.cancel", str(order_id), {"name": row.document})
        return {"id": order_id, "status": "已取消"}
