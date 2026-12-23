"""In-app todo notifications and SMTP email configuration/delivery alerts."""

import re
import smtplib
import sys
import threading
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import flows
from .access import can, check, grants, log, need
from .db import (
    balances,
    deliveries,
    delivery_lines,
    engine,
    issue_orders,
    mail_settings,
    purchase_lines,
    purchases,
    scraps,
    shelves,
    stocktakes,
    users,
)
from .deliveries import has_receive, keeper_can_sign, owns_delivery

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MailConfigIn(Form):
    enabled: bool = False
    smtp_host: str = Field(default="smtp.qq.com", min_length=1, max_length=120)
    smtp_port: int = Field(default=465, ge=1, le=65535)
    use_ssl: bool = True
    sender_name: str = Field(default="JQ 物资管理系统", max_length=80)
    sender_email: str = Field(default="", max_length=120)
    auth_code: str = Field(default="", max_length=256)


class MailTestIn(Form):
    to_email: str = Field(min_length=3, max_length=120)


def _default_mail_dict():
    return {
        "enabled": False,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "use_ssl": True,
        "sender_name": "JQ 物资管理系统",
        "sender_email": "",
        "has_auth_code": False,
        "updated_at": None,
    }


def _send_smtp(cfg: dict, recipients: list[str], subject: str, body: str):
    clean = sorted({r.strip().lower() for r in recipients if r and EMAIL_RE.match(r.strip())})
    if not clean:
        return 0
    msg = EmailMessage()
    msg["Subject"] = subject
    sender_name = cfg.get("sender_name") or "JQ 物资管理系统"
    sender_email = cfg["sender_email"].strip()
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = ", ".join(clean)
    msg.set_content(body, subtype="plain", charset="utf-8")

    host = cfg["smtp_host"].strip()
    port = int(cfg["smtp_port"])
    if cfg.get("use_ssl"):
        with smtplib.SMTP_SSL(host, port, timeout=10) as client:
            client.login(sender_email, cfg["auth_code"])
            client.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=10) as client:
            client.ehlo()
            if port in (587, 25):
                try:
                    client.starttls()
                    client.ehlo()
                except smtplib.SMTPException:
                    pass
            client.login(sender_email, cfg["auth_code"])
            client.send_message(msg)
    return len(clean)


def send_mail_async(recipients: list[str], subject: str, body: str):
    clean = sorted({r.strip().lower() for r in recipients if r and EMAIL_RE.match(r.strip())})
    if not clean:
        return
    with engine.connect() as db:
        row = db.execute(select(mail_settings).order_by(mail_settings.c.id).limit(1)).mappings().first()
    if not row or not row["enabled"] or not row["sender_email"] or not row["auth_code"]:
        return
    cfg = dict(row)

    def _worker():
        try:
            _send_smtp(cfg, clean, subject, body)
        except Exception as exc:
            print(f"[mail] Failed sending '{subject}' to {clean}: {exc}", file=sys.stderr)

    threading.Thread(target=_worker, daemon=True).start()


def _user_grants_map(db):
    active_users = db.execute(
        select(
            users.c.id,
            users.c.username,
            users.c.role,
            users.c.name,
            users.c.department_id,
            users.c.email,
        ).where(users.c.active)
    ).mappings().all()
    out = []
    for u in active_users:
        if not u["email"] or not EMAIL_RE.match(u["email"]):
            continue
        udict = dict(u)
        udict["grants"] = grants(db, udict)
        out.append(udict)
    return out


def notify_delivery_event(delivery_id: int, event: str):
    try:
        with engine.connect() as db:
            row = db.execute(
                select(deliveries).where(deliveries.c.id == delivery_id)
            ).first()
            if not row:
                return
            lines = db.execute(
                select(delivery_lines).where(delivery_lines.c.delivery_id == delivery_id)
            ).all()
            mail_users = _user_grants_map(db)
    except Exception as exc:
        print(f"[mail] Failed loading delivery {delivery_id} for notify: {exc}", file=sys.stderr)
        return

    sup_emails = [
        u["email"]
        for u in mail_users
        if u["id"] == row.supplier_user_id
        or (
            row.supplier_dept_id is not None
            and u["department_id"] == row.supplier_dept_id
            and can(u, "deliver")
        )
    ]
    assigned = [l for l in lines if l.warehouse_id is not None and l.shelf_id is not None]
    keeper_emails = [
        u["email"]
        for u in mail_users
        if u["role"] != "admin"
        and (
            all(can(u, "receive", l.warehouse_id, l.shelf_id) for l in assigned)
            if assigned
            else has_receive(u)
        )
    ]
    if not keeper_emails:
        keeper_emails = [u["email"] for u in mail_users if u["role"] == "admin"]

    doc = row.document
    sup_name = row.supplier_name
    if event == "created":
        send_mail_async(
            keeper_emails,
            f"[JQ物资] 新送货单待验收：{doc}",
            f"供应商「{sup_name}」提交了新的送货单 {doc}（共 {len(lines)} 项明细），请登录系统核验分仓。",
        )
    elif event == "revised":
        send_mail_async(
            keeper_emails,
            f"[JQ物资] 供应商已更正送货单：{doc} (v{row.version})",
            f"供应商「{sup_name}」已更正送货单 {doc} 至版本 v{row.version}，请登录系统复验。",
        )
    elif event == "rejected":
        send_mail_async(
            sup_emails,
            f"[JQ物资] 送货单被退回更正：{doc}",
            f"您的送货单 {doc} 已被库房退回。\n退回原因：{row.reject_reason}\n请登录系统更正后重新提交。",
        )
    elif event == "inspected":
        send_mail_async(
            sup_emails + keeper_emails,
            f"[JQ物资] 送货单已核验分仓，请双方签字：{doc}",
            f"送货单 {doc}（供应商：{sup_name}）已完成到货核验与库位分配，请供收双方经办人尽快登录系统完成手写签字交接。",
        )
    elif event == "signed_supplier":
        send_mail_async(
            keeper_emails,
            f"[JQ物资] 供方已签字，请库管签字确认：{doc}",
            f"送货单 {doc} 供方已完成手写签字，请库房管理员登录系统签字确认以完成入库过账。",
        )
    elif event == "signed_keeper":
        send_mail_async(
            sup_emails,
            f"[JQ物资] 库管已签字，请供方签字确认：{doc}",
            f"送货单 {doc} 库房管理员已完成手写签字，请供应商经办人登录系统签字确认以完成入库过账。",
        )
    elif event == "posted":
        send_mail_async(
            sup_emails + keeper_emails,
            f"[JQ物资] 送货单双方签字完成并已入库：{doc}",
            f"送货单 {doc}（供应商：{sup_name}）已完成供收双方签字并自动过账入库，可登录系统打印签收回执。",
        )


def notify_purchase_event(purchase_id: int, event: str):
    from .purchases import can_final_approve, can_first_approve

    try:
        with engine.connect() as db:
            row = db.execute(
                select(purchases).where(purchases.c.id == purchase_id)
            ).first()
            if not row:
                return
            lines = db.execute(
                select(purchase_lines).where(purchase_lines.c.purchase_id == purchase_id)
            ).all()
            mail_users = _user_grants_map(db)
            req_emails = [u["email"] for u in mail_users if u["id"] == row.requester_id]
            first_emails = [
                u["email"]
                for u in mail_users
                if u["role"] != "admin" and can_first_approve(db, u, row)
            ]
            if not first_emails:
                first_emails = [u["email"] for u in mail_users if u["role"] == "admin"]
            final_emails = [
                u["email"]
                for u in mail_users
                if u["role"] != "admin" and can_final_approve(u, row)
            ]
            if not final_emails:
                final_emails = [u["email"] for u in mail_users if u["role"] == "admin"]
            sup_emails = [
                u["email"]
                for u in mail_users
                if row.supplier_dept_id is not None
                and u["department_id"] == row.supplier_dept_id
                and can(u, "deliver")
            ]
            keeper_emails = [
                u["email"]
                for u in mail_users
                if u["role"] != "admin" and has_receive(u)
            ]
    except Exception as exc:
        print(f"[mail] Failed loading purchase {purchase_id} for notify: {exc}", file=sys.stderr)
        return

    doc = row.document
    if event in ("created", "revised"):
        send_mail_async(
            first_emails,
            f"[JQ物资] 新申购单待初审：{doc}",
            f"申购单 {doc}（共 {len(lines)} 项明细）已提交，请部门主管登录系统进行初审。",
        )
    elif event == "need_final":
        send_mail_async(
            final_emails,
            f"[JQ物资] 申购单金额超阈值待终审：{doc}",
            f"申购单 {doc} 已通过部门初审，因总额超过终审阈值，请财务/总经理登录系统终审。",
        )
    elif event == "approved":
        targets = req_emails + keeper_emails + sup_emails
        send_mail_async(
            targets,
            f"[JQ物资] 申购单已批准可执行采购：{doc}",
            f"申购单 {doc} 已审批通过，可派发供应商转送货交接或由库房直接办理入库。",
        )
    elif event == "rejected":
        send_mail_async(
            req_emails,
            f"[JQ物资] 申购单已驳回：{doc}",
            f"您的申购单 {doc} 已被审批人驳回。\n驳回原因：{row.reject_reason}\n请登录系统修改后重新提交。",
        )
    elif event == "dispatched":
        send_mail_async(
            sup_emails,
            f"[JQ物资] 收到新采购派发单：{doc}",
            f"单位已将申购单 {doc} 派发至「{row.supplier_name}」，请登录系统转为送货单并安排送货。",
        )
    elif event == "received":
        send_mail_async(
            req_emails,
            f"[JQ物资] 申购单物资已到货入库：{doc}",
            f"您的申购单 {doc} 已办理入库记账（当前状态：{row.status}）。",
        )


def register(app, dep):
    @app.get("/api/notifications")
    def list_notifications(user: dep):
        items_out = []
        with engine.connect() as db:
            # 1. Delivery todos scoped by user's supplier ownership or receive grants
            if can(user, "deliver") or has_receive(user):
                d_rows = db.execute(
                    select(deliveries)
                    .where(deliveries.c.status.in_(["待验收", "待更正", "待签字"]))
                    .order_by(deliveries.c.id.desc())
                ).all()
                line_map: dict[int, list] = {r.id: [] for r in d_rows}
                if d_rows:
                    for l in db.execute(
                        select(delivery_lines)
                        .where(delivery_lines.c.delivery_id.in_(line_map.keys()))
                        .order_by(delivery_lines.c.id)
                    ):
                        line_map[l.delivery_id].append(l)

                for d in d_rows:
                    lines = line_map[d.id]
                    if d.status == "待验收" and has_receive(user):
                        items_out.append(
                            {
                                "id": f"del-inspect-{d.id}",
                                "type": "待验收送货",
                                "level": "info",
                                "title": f"待核验送货单 · {d.document}",
                                "detail": f"供应商：{d.supplier_name}（{len(lines)} 项明细）",
                                "time": d.delivered_at.isoformat(timespec="seconds"),
                                "target": "deliveries",
                                "ref_id": d.id,
                            }
                        )
                    elif d.status == "待更正" and owns_delivery(user, d):
                        items_out.append(
                            {
                                "id": f"del-revise-{d.id}",
                                "type": "退回待更正",
                                "level": "warn",
                                "title": f"送货单待更正 · {d.document}",
                                "detail": d.reject_reason or "库管退回差异，请更正后重新提交",
                                "time": (d.inspected_at or d.delivered_at).isoformat(
                                    timespec="seconds"
                                ),
                                "target": "deliveries",
                                "ref_id": d.id,
                            }
                        )
                    elif d.status == "待签字":
                        sup_signed = (
                            d.supplier_sign_version == d.version
                            and bool(d.supplier_signature)
                        )
                        keep_signed = (
                            d.keeper_sign_version == d.version
                            and bool(d.keeper_signature)
                        )
                        if not sup_signed and owns_delivery(user, d):
                            items_out.append(
                                {
                                    "id": f"del-sign-sup-{d.id}",
                                    "type": "待供方签字",
                                    "level": "urgent",
                                    "title": f"待供方手写签字 · {d.document}",
                                    "detail": f"{d.supplier_name} · 核验通过，请完成供方签字",
                                    "time": (
                                        d.inspected_at or d.delivered_at
                                    ).isoformat(timespec="seconds"),
                                    "target": "deliveries",
                                    "ref_id": d.id,
                                }
                            )
                        if not keep_signed and keeper_can_sign(user, lines):
                            items_out.append(
                                {
                                    "id": f"del-sign-keep-{d.id}",
                                    "type": "待收方签字",
                                    "level": "urgent",
                                    "title": f"待库管手写签字 · {d.document}",
                                    "detail": f"供应商：{d.supplier_name} · 请完成收方签字以入库",
                                    "time": (
                                        d.inspected_at or d.delivered_at
                                    ).isoformat(timespec="seconds"),
                                    "target": "deliveries",
                                    "ref_id": d.id,
                                }
                            )

            # 2. Purchase requisition todos
            if (
                any(
                    can(user, a)
                    for a in ("purchase", "purchase_approve", "purchase_vice", "purchase_final", "items")
                )
                or has_receive(user)
                or can(user, "deliver")
            ):
                from .purchases import can_decide_temp, can_final_approve, can_first_approve, can_vice_approve

                p_rows = db.execute(
                    select(purchases)
                    .where(
                        purchases.c.status.in_(
                            ["待初审", "待分管审核", "待终审", "已驳回", "已批准", "部分入库"]
                        )
                    )
                    .order_by(purchases.c.id.desc())
                ).all()
                p_map: dict[int, list] = {r.id: [] for r in p_rows}
                if p_rows:
                    for pl in db.execute(
                        select(purchase_lines)
                        .where(purchase_lines.c.purchase_id.in_(p_map.keys()))
                        .order_by(purchase_lines.c.id)
                    ):
                        p_map[pl.purchase_id].append(pl)
                for p in p_rows:
                    plines = p_map[p.id]
                    if p.status == "待初审" and can_first_approve(db, user, p):
                        items_out.append(
                            {
                                "id": f"pur-first-{p.id}",
                                "type": "待主管初审",
                                "level": "info",
                                "title": f"申购待初审 · {p.document}",
                                "detail": f"共 {len(plines)} 项明细 · 紧急度：{p.urgency}",
                                "time": p.created.isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    elif p.status == "待分管审核" and can_vice_approve(user, p):
                        items_out.append(
                            {
                                "id": f"pur-vice-{p.id}",
                                "type": "待分管审核",
                                "level": "urgent",
                                "title": f"申购待分管负责人审核 · {p.document}",
                                "detail": "已通过内设部门/物业负责人审批，请分管负责人审核",
                                "time": (p.first_approved_at or p.created).isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    elif p.status == "待终审" and can_final_approve(user, p):
                        items_out.append(
                            {
                                "id": f"pur-final-{p.id}",
                                "type": "待终审",
                                "level": "urgent",
                                "title": f"超阈值申购待终审 · {p.document}",
                                "detail": f"已通过初审，请财务/总经理终审",
                                "time": (p.first_approved_at or p.created).isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    elif p.status == "已驳回" and p.requester_id == user["id"]:
                        items_out.append(
                            {
                                "id": f"pur-rej-{p.id}",
                                "type": "申购被驳回",
                                "level": "warn",
                                "title": f"申购单已驳回 · {p.document}",
                                "detail": p.reject_reason or "请修改后重新提交",
                                "time": p.created.isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    if (
                        p.status in ("待初审", "待终审", "已批准", "部分入库")
                        and any(l.stock_decision == "pending" for l in plines)
                        and can_decide_temp(user, "skip")
                    ):
                        items_out.append(
                            {
                                "id": f"pur-temp-{p.id}",
                                "type": "临时品名待决策",
                                "level": "warn",
                                "title": f"临时品名待决定是否入库 · {p.document}",
                                "detail": "请建档入库或标记为不入库",
                                "time": p.created.isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    has_rem = any(
                        l.stock_decision == "stock"
                        and l.item_id is not None
                        and (l.approved_qty if l.approved_qty is not None else l.requested_qty) > l.received_qty
                        for l in plines
                    )
                    if (
                        p.status in ("已批准", "部分入库")
                        and has_rem
                        and can(user, "deliver")
                        and p.supplier_dept_id is not None
                        and user.get("department_id") == p.supplier_dept_id
                    ):
                        items_out.append(
                            {
                                "id": f"pur-sup-{p.id}",
                                "type": "申购待送货",
                                "level": "info",
                                "title": f"待转为送货单 · {p.document}",
                                "detail": f"单位已派发「{p.supplier_name}」，可一键生成送货单",
                                "time": (p.final_approved_at or p.first_approved_at or p.created).isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )
                    elif (
                        p.status in ("已批准", "部分入库")
                        and has_rem
                        and has_receive(user)
                        and p.fulfill_mode != "supplier"
                    ):
                        items_out.append(
                            {
                                "id": f"pur-recv-{p.id}",
                                "type": "申购待入库",
                                "level": "info",
                                "title": f"已批申购待采购入库 · {p.document}",
                                "detail": "可派发供应商送货或直接转入库登记",
                                "time": (p.final_approved_at or p.first_approved_at or p.created).isoformat(timespec="seconds"),
                                "target": "purchases",
                                "ref_id": p.id,
                            }
                        )

            # 2b. Batch issue order todos
            if (
                user["role"] == "admin"
                or can(user, "approve")
                or can(user, "issue_supervise")
                or any("issue" in g["actions"] for g in user["grants"])
            ):
                for io in db.execute(
                    select(issue_orders)
                    .where(issue_orders.c.status.in_(["待审批", "待库管出库", "待监督确认"]))
                    .order_by(issue_orders.c.id.desc())
                ).all():
                    if io.status == "待审批" and (user["role"] == "admin" or (can(user, "approve") and io.requester_id != user["id"])):
                        items_out.append(
                            {
                                "id": f"io-app-{io.id}",
                                "type": "领用待审批",
                                "level": "info",
                                "title": f"批量领用待审批 · {io.document}",
                                "detail": io.purpose or "请审批批量领用申请",
                                "time": io.created.isoformat(timespec="seconds"),
                                "target": "flows",
                                "ref_id": io.id,
                            }
                        )
                    elif io.status == "待库管出库" and (
                        user["role"] == "admin"
                        or any("issue" in g["actions"] and (g["warehouse_id"] is None or g["warehouse_id"] == io.warehouse_id) for g in user["grants"])
                    ):
                        items_out.append(
                            {
                                "id": f"io-out-{io.id}",
                                "type": "领用待出库",
                                "level": "info",
                                "title": f"领用单待库管出库 · {io.document}",
                                "detail": f"领用人：{io.recipient_name}",
                                "time": io.created.isoformat(timespec="seconds"),
                                "target": "flows",
                                "ref_id": io.id,
                            }
                        )
                    elif io.status == "待监督确认" and (user["role"] == "admin" or can(user, "issue_supervise")):
                        items_out.append(
                            {
                                "id": f"io-sup-{io.id}",
                                "type": "领用待监督",
                                "level": "warn",
                                "title": f"领用已出库待监督确认 · {io.document}",
                                "detail": f"领用人：{io.recipient_name}",
                                "time": (io.issued_at or io.created).isoformat(timespec="seconds"),
                                "target": "flows",
                                "ref_id": io.id,
                            }
                        )

            # 2c. Stocktake & Scrap todos
            if user["role"] == "admin" or can(user, "count_supervise") or can(user, "adjust"):
                for st in db.execute(
                    select(stocktakes)
                    .where(stocktakes.c.status.in_(["待监盘复核", "待平账审批"]))
                    .order_by(stocktakes.c.id.desc())
                ).all():
                    if st.status == "待监盘复核" and (user["role"] == "admin" or can(user, "count_supervise")):
                        items_out.append(
                            {
                                "id": f"st-sup-{st.id}",
                                "type": "盘库待监盘",
                                "level": "info",
                                "title": f"盘库单待监盘复核 · {st.document}",
                                "detail": f"盘点人：{st.checker_name}",
                                "time": st.created.isoformat(timespec="seconds"),
                                "target": "stocktake",
                                "ref_id": st.id,
                            }
                        )
                    elif st.status == "待平账审批" and (user["role"] == "admin" or can(user, "adjust")):
                        items_out.append(
                            {
                                "id": f"st-app-{st.id}",
                                "type": "盘库待平账",
                                "level": "urgent",
                                "title": f"盘库单待审批平账 · {st.document}",
                                "detail": f"盘点日期：{st.check_date}",
                                "time": st.created.isoformat(timespec="seconds"),
                                "target": "stocktake",
                                "ref_id": st.id,
                            }
                        )

            scrap_map = {
                "待物业核实": "scrap_property",
                "待归口财务核验": "scrap_verify",
                "待分管领导审核": "scrap_vice",
                "待主要领导审批": "scrap_director",
                "待处置核销": "scrap_dispose",
            }
            if user["role"] == "admin" or any(can(user, p) for p in scrap_map.values()):
                for sc in db.execute(
                    select(scraps)
                    .where(scraps.c.status.in_(list(scrap_map.keys())))
                    .order_by(scraps.c.id.desc())
                ).all():
                    need_p = scrap_map[sc.status]
                    if user["role"] == "admin" or (can(user, need_p) and (sc.status == "待处置核销" or sc.requester_id != user["id"])):
                        items_out.append(
                            {
                                "id": f"sc-{sc.id}",
                                "type": f"报废{sc.status}",
                                "level": "warn",
                                "title": f"报废处置{sc.status} · {sc.document}",
                                "detail": sc.reason or "请登录系统处理处置申请单",
                                "time": sc.created.isoformat(timespec="seconds"),
                                "target": "stocktake",
                                "ref_id": sc.id,
                            }
                        )

            # 3. Expiry inventory alerts scoped by user's balance visibility
            visible_shelves = [
                s.id
                for s in db.execute(select(shelves))
                if can(user, "balances", s.warehouse_id, s.id)
            ]
            if visible_shelves:
                today = flows.local_now().date()
                cutoff = today + timedelta(days=30)
                exp_rows = db.execute(
                    select(balances.c.expiry)
                    .select_from(balances.join(shelves))
                    .where(
                        shelves.c.id.in_(visible_shelves),
                        balances.c.qty > 0,
                        balances.c.expiry.is_not(None),
                        balances.c.expiry <= cutoff,
                    )
                ).all()
                expired_cnt = sum(1 for r in exp_rows if r.expiry < today)
                near_cnt = sum(1 for r in exp_rows if today <= r.expiry <= cutoff)
                if expired_cnt:
                    items_out.append(
                        {
                            "id": "stock-expired",
                            "type": "效期预警",
                            "level": "urgent",
                            "title": f"{expired_cnt} 批库存已过期",
                            "detail": "过期批次不可正常领用或移库，请前往库存总览核查",
                            "time": today.isoformat(),
                            "target": "balances",
                            "ref_id": None,
                        }
                    )
                if near_cnt:
                    items_out.append(
                        {
                            "id": "stock-near",
                            "type": "效期预警",
                            "level": "warn",
                            "title": f"{near_cnt} 批库存 30 天内临期",
                            "detail": "领用出库时建议按到期日优先分配",
                            "time": today.isoformat(),
                            "target": "balances",
                            "ref_id": None,
                        }
                    )
        return {"count": len(items_out), "items": items_out}

    @app.get("/api/manage/mail")
    def get_mail_config(user: dep):
        need(user, "mail_config")
        with engine.connect() as db:
            row = (
                db.execute(
                    select(mail_settings).order_by(mail_settings.c.id).limit(1)
                )
                .mappings()
                .first()
            )
            if not row:
                return _default_mail_dict()
            return {
                "enabled": bool(row["enabled"]),
                "smtp_host": row["smtp_host"],
                "smtp_port": int(row["smtp_port"]),
                "use_ssl": bool(row["use_ssl"]),
                "sender_name": row["sender_name"],
                "sender_email": row["sender_email"],
                "has_auth_code": bool(row["auth_code"]),
                "updated_at": row["updated_at"].isoformat(timespec="seconds")
                if row["updated_at"]
                else None,
            }

    @app.post("/api/manage/mail")
    def save_mail_config(form: MailConfigIn, user: dep):
        need(user, "mail_config")
        sender_email = form.sender_email.strip().lower()
        check(
            not sender_email or bool(EMAIL_RE.match(sender_email)),
            "发件人邮箱格式无效",
            422,
        )
        with engine.begin() as db:
            old = db.execute(
                select(mail_settings).order_by(mail_settings.c.id).limit(1).with_for_update()
            ).first()
            effective_auth = form.auth_code.strip() or (old.auth_code if old else "")
            if form.enabled:
                check(bool(form.smtp_host.strip()), "请填写 SMTP 服务器地址", 422)
                check(bool(sender_email), "启用推送时请填写发件人邮箱", 422)
                check(bool(effective_auth), "启用推送时请填写 SMTP 授权码", 422)
            values = {
                "enabled": form.enabled,
                "smtp_host": form.smtp_host.strip(),
                "smtp_port": form.smtp_port,
                "use_ssl": form.use_ssl,
                "sender_name": form.sender_name.strip() or "JQ 物资管理系统",
                "sender_email": sender_email,
                "auth_code": effective_auth,
                "updated_at": flows.local_now(),
                "updated_by": user["id"],
            }
            if old:
                db.execute(
                    mail_settings.update()
                    .where(mail_settings.c.id == old.id)
                    .values(**values)
                )
                mid = old.id
            else:
                mid = db.execute(mail_settings.insert().values(**values)).lastrowid
            log(
                db,
                user,
                "mail.edit",
                str(mid),
                {
                    "name": sender_email or form.smtp_host.strip(),
                    "enabled": form.enabled,
                    "smtp_host": form.smtp_host.strip(),
                    "smtp_port": form.smtp_port,
                },
            )
            return {"ok": True, "has_auth_code": bool(effective_auth)}

    @app.post("/api/manage/mail/test")
    def test_mail_config(form: MailTestIn, user: dep):
        need(user, "mail_config")
        to_email = form.to_email.strip().lower()
        check(bool(EMAIL_RE.match(to_email)), "测试收件邮箱格式无效", 422)
        with engine.connect() as db:
            row = (
                db.execute(select(mail_settings).order_by(mail_settings.c.id).limit(1))
                .mappings()
                .first()
            )
        check(
            row is not None and bool(row["sender_email"]) and bool(row["auth_code"]),
            "请先保存发件邮箱与 SMTP 授权码",
            422,
        )
        try:
            _send_smtp(
                dict(row),
                [to_email],
                "[JQ物资] 通知邮箱测试邮件",
                "您好，这是一封来自 JQ 物资库存管理系统的 SMTP 通知测试邮件。\n收到此邮件说明送货邮箱配置已正常工作。",
            )
        except Exception as exc:
            raise HTTPException(422, f"邮件发送失败：{exc}") from exc
        return {"ok": True, "message": f"测试邮件已发送至 {to_email}"}
