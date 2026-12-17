import smtplib
from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, engine
from app.security import create_user


def test_notifications_and_mail_config(monkeypatch):
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    adm = TestClient(app)
    create_user("nadm_" + n, "pw", "admin")
    assert adm.post("/api/login", json={"username": "nadm_" + n, "password": "pw"}).status_code == 200

    wh = adm.post("/api/warehouses", json={"name": "通知仓-" + n}).json()
    cat = adm.post("/api/categories", json={"name": "通知分类-" + n}).json()
    item = adm.post(
        "/api/items",
        json={
            "code": "N-" + n,
            "name": "临期牛奶",
            "spec": "250ml",
            "unit": "盒",
            "category_id": cat,
            "expiry_required": True,
        },
    ).json()

    sup_dept = adm.post("/api/manage/departments", json={"name": "供货商-" + n}).json()
    sup_role = adm.post(
        "/api/manage/roles",
        json={"name": "供货-" + n, "actions": ["catalog", "deliver"]},
    ).json()
    keep_role = adm.post(
        "/api/manage/roles",
        json={"name": "库管-" + n, "actions": ["warehouse", "balances", "entries", "receive"]},
    ).json()
    adm.post(
        "/api/manage/people",
        json={
            "name": "供货员",
            "username": "nsup_" + n,
            "email": f"sup{n}@qq.com",
            "password": "123",
            "department_id": sup_dept,
            "assignments": [{"role_id": sup_role}],
        },
    )
    adm.post(
        "/api/manage/people",
        json={
            "name": "库管员",
            "username": "nkeep_" + n,
            "email": f"keep{n}@qq.com",
            "password": "123",
            "assignments": [{"role_id": keep_role, "warehouse_id": wh}],
        },
    )

    sup = TestClient(app)
    assert sup.post("/api/login", json={"username": "nsup_" + n, "password": "123"}).status_code == 200
    keep = TestClient(app)
    assert keep.post("/api/login", json={"username": "nkeep_" + n, "password": "123"}).status_code == 200

    # Non-admin cannot access mail config
    assert sup.get("/api/manage/mail").status_code == 403
    assert keep.post("/api/manage/mail", json={"enabled": False}).status_code == 403

    # Create a near-expiry opening balance in wh
    near_day = (date.today() + timedelta(days=5)).isoformat()
    assert (
        adm.post(
            "/api/openings",
            json={
                "request_id": str(uuid4()),
                "item_id": item,
                "warehouse_id": wh,
                "location": "默认库位",
                "batch": "B-" + n,
                "expiry": near_day,
                "qty": "10",
                "cost": "3.0",
            },
        ).status_code
        == 200
    )

    # Supplier submits delivery -> keeper sees 待验收 todo
    doc = "SH-N-" + n
    did = sup.post(
        "/api/deliveries",
        json={
            "document": doc,
            "lines": [
                {
                    "item_id": item,
                    "qty": "20",
                    "cost": "3.0",
                    "batch": "B2-" + n,
                    "expiry": "2099-12-31",
                }
            ],
        },
    ).json()["id"]

    keep_todos = keep.get("/api/notifications").json()["items"]
    assert any(t["id"] == f"del-inspect-{did}" and t["target"] == "deliveries" for t in keep_todos)
    assert any(t["id"] == "stock-near" and t["target"] == "balances" for t in keep_todos)
    sup_todos = sup.get("/api/notifications").json()["items"]
    assert all(t["id"] != f"del-inspect-{did}" for t in sup_todos)

    # Keeper rejects -> supplier sees 退回待更正 todo
    d_info = keep.get(f"/api/deliveries/{did}").json()
    keep.post(
        f"/api/deliveries/{did}/reject",
        json={"reason": "数量有误", "lines": [{"line_id": d_info["lines"][0]["id"], "accepted_qty": "18"}]},
    )
    sup_todos = sup.get("/api/notifications").json()["items"]
    assert any(t["id"] == f"del-revise-{did}" for t in sup_todos)

    # Mail config save + preserve auth_code + mock SMTP test
    save_res = adm.post(
        "/api/manage/mail",
        json={
            "enabled": True,
            "smtp_host": "smtp.qq.com",
            "smtp_port": 465,
            "use_ssl": True,
            "sender_name": "JQ测试",
            "sender_email": f"sender{n}@qq.com",
            "auth_code": "secret_auth_1234",
        },
    )
    assert save_res.status_code == 200 and save_res.json()["has_auth_code"] is True

    # Update sender_name without re-sending auth_code -> auth_code preserved and never returned
    adm.post(
        "/api/manage/mail",
        json={
            "enabled": True,
            "smtp_host": "smtp.qq.com",
            "smtp_port": 465,
            "use_ssl": True,
            "sender_name": "JQ测试2",
            "sender_email": f"sender{n}@qq.com",
            "auth_code": "",
        },
    )
    got_mail = adm.get("/api/manage/mail").json()
    assert got_mail["has_auth_code"] is True
    assert "auth_code" not in got_mail

    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=10):
            sent.append(("init", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, user, pw):
            sent.append(("login", user, pw))

        def send_message(self, msg):
            sent.append(("send", msg["To"], msg["Subject"]))

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    test_res = adm.post("/api/manage/mail/test", json={"to_email": f"recv{n}@qq.com"})
    assert test_res.status_code == 200, test_res.text
    assert ("login", f"sender{n}@qq.com", "secret_auth_1234") in sent
    assert ("send", f"recv{n}@qq.com", "[JQ物资] 通知邮箱测试邮件") in sent
