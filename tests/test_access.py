from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, engine
from app.security import create_user


def test_access():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:10]
    a, b = TestClient(app), TestClient(app)
    pw = "testing-" + n
    create_user("root" + n, pw, "admin")

    def post(path, client=a, status=200, **body):
        res = client.post("/api/" + path, json=body)
        assert res.status_code == status, res.text
        return res.json()

    post("login", username="root" + n, password=pw)
    w, v = [post("warehouses", name=i + n) for i in "AB"]
    sh = post("manage/shelves", warehouse_id=w, name="A01")
    post("manage/shelves", warehouse_id=w, name="A02")
    dept = post("manage/departments", name=n)
    sub = post("manage/departments", name="sub" + n, parent_id=dept)
    post("manage/departments", id=dept, name=n, parent_id=sub, status=422)
    cat = post("categories", name=n)
    item = post("items", code=n, name=n, category_id=cat, spec="盒", unit="件")
    op = post(
        "manage/roles", name=n, actions=["balances", "entries", "amount", "openings"]
    )
    ro = post("manage/roles", name="ro" + n, actions=["balances"])
    data = {
        "name": n,
        "department_id": dept,
        "username": n,
        "assignments": [
            {"role_id": op, "warehouse_id": w, "shelf_id": sh},
            {"role_id": ro, "warehouse_id": v},
        ],
    }
    uid = post("manage/people", **data, password=pw)
    post("login", client=b, username=n, password=pw)

    def add(c, warehouse, loc, status=200):
        post(
            "openings",
            client=c,
            status=status,
            item_id=item,
            warehouse_id=warehouse,
            location=loc,
            qty="2",
            cost="3",
            request_id=str(uuid4()),
        )

    add(b, w, "A01")
    add(b, w, "A02", 403)
    add(b, v, "默认库位", 403)
    add(a, w, "A02")
    add(a, v, "默认库位")
    post("manage/shelves", warehouse_id=w, id=sh, name="A01", active=False, status=409)
    post("manage/roles", client=b, name=n, actions=["grant"], status=403)

    def workspace():
        return b.get("/api/workspace").json()

    d = workspace()
    assert len(d["balances"]) == 2 and len(d["entries"]) == 1
    assert "cost" not in d["entries"][0] and "people" not in d
    assert [r.get("amount") for r in d["balances"]] == [None, "6.00"]
    assert len(d["shelves"]) == 2
    post("manage/roles", id=op, name=n, active=False, actions=["balances"])
    assert len(workspace()["balances"]) == 1
    post("manage/people", id=uid, **data, active=False)
    assert b.get("/api/workspace").status_code == 401
    post("login", client=b, username=n, password=pw, status=401)
    assert pw not in a.get("/api/workspace").text


def test_delegation_and_reset():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:12]
    a, b, c = TestClient(app), TestClient(app), TestClient(app)
    pw = "temp-" + n
    create_user("root" + n, pw, "admin")

    def post(client, path, status=200, **payload):
        r = client.post("/api/" + path, json=payload)
        assert r.status_code == status, r.text
        return r.json()

    post(a, "login", username="root" + n, password=pw)

    def role(prefix, actions):
        return post(a, "manage/roles", name=prefix + n, actions=actions)

    basic = role("base", ["balances"])
    delegate = role("people", ["people", "roles", "grant", "reset", "role_edit"])
    high = role("high", ["balances", "amount"])

    def account(login, role_id):
        payload = {
            "name": login,
            "username": login,
            "assignments": [{"role_id": role_id}],
        }
        uid = post(a, "manage/people", password=pw, **payload)
        return dict(id=uid, **payload)

    actor = account("editor" + n, delegate)
    target = account("target" + n, basic)
    post(b, "login", username=actor["username"], password=pw)
    post(c, "login", username=target["username"], password=pw)
    post(b, "manage/people", 403, **dict(target, assignments=[{"role_id": high}]))
    post(b, "manage/people", 403, **target, password="reset" + pw)
    post(
        b,
        "manage/roles",
        403,
        id=basic,
        name="base" + n,
        actions=["balances", "amount"],
    )
    post(b, "manage/people", 403, **actor)
    post(a, "manage/people", **target, password="reset" + pw)
    assert c.get("/api/workspace").status_code == 401
    post(c, "login", 401, username=target["username"], password=pw)
    post(c, "login", username=target["username"], password="reset" + pw)
    assert "reset" + pw not in a.get("/api/workspace").text


def test_short_password_and_qq_email():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    a, b = TestClient(app), TestClient(app)
    create_user("adm_" + n, "1234", "admin")
    assert a.post("/api/login", json={"username": "adm_" + n, "password": "1234"}).status_code == 200

    role_id = a.post("/api/manage/roles", json={"name": "r_" + n, "actions": ["balances"]}).json()
    bad_payload = {
        "name": "测试非QQ",
        "username": "u_bad_" + n,
        "email": "user@163.com",
        "password": "123",
        "assignments": [{"role_id": role_id}],
    }
    assert a.post("/api/manage/people", json=bad_payload).status_code == 422

    ok_payload = {
        **bad_payload,
        "name": "测试QQ",
        "username": "u_ok_" + n,
        "email": f"12345{n}@QQ.COM",
    }
    uid = a.post("/api/manage/people", json=ok_payload).json()
    assert b.post("/api/login", json={"username": "u_ok_" + n, "password": "123"}).status_code == 200
    people = a.get("/api/workspace").json()["people"]
    row = next(p for p in people if p["id"] == uid)
    assert row["email"] == f"12345{n}@qq.com"


def test_manual_pdf_auth_and_headers():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    unauth = TestClient(app)
    assert unauth.get("/api/manual").status_code == 401

    c = TestClient(app)
    create_user("man_" + n, "pw-" + n, "viewer")
    assert c.post("/api/login", json={"username": "man_" + n, "password": "pw-" + n}).status_code == 200
    res = c.get("/api/manual")
    assert res.status_code == 200
    assert "application/pdf" in res.headers.get("content-type", "")
    assert res.content.startswith(b"%PDF-")
    assert "inline" in res.headers.get("content-disposition", "")

    dl = c.get("/api/manual?download=true")
    assert dl.status_code == 200
    assert "attachment" in dl.headers.get("content-disposition", "")


def test_pwa_assets_and_headers():
    c = TestClient(app)
    mf = c.get("/manifest.webmanifest")
    assert mf.status_code == 200
    assert "application/manifest+json" in mf.headers.get("content-type", "")
    assert "no-cache" in mf.headers.get("cache-control", "")
    manifest = mf.json()
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    purposes = {(ic.get("sizes"), ic.get("purpose")) for ic in manifest["icons"]}
    assert ("192x192", "any") in purposes
    assert ("512x512", "any") in purposes
    assert ("512x512", "maskable") in purposes

    sw = c.get("/sw.js")
    assert sw.status_code == 200
    assert "javascript" in sw.headers.get("content-type", "")
    assert "no-cache" in sw.headers.get("cache-control", "")
    assert sw.headers.get("service-worker-allowed") == "/"
    assert "__PWA_CACHE__" not in sw.text
    assert "__PWA_PRECACHE__" not in sw.text
    assert "jq-stock-" in sw.text

    for path in (
        "/offline.html",
        "/icons/icon.svg",
        "/icons/icon-192.png",
        "/icons/icon-512.png",
        "/icons/icon-maskable-512.png",
        "/icons/apple-touch-icon.png",
    ):
        r = c.get(path)
        assert r.status_code == 200, f"missing PWA asset: {path}"
