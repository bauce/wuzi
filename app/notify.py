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
    mail_settings,
    shelves,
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

            # 2. Expiry inventory alerts scoped by user's balance visibility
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
