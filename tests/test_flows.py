from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app, engine
from app.security import create_user


def test_flows():
    assert engine.url.database == "jq_stock_test"
    client = TestClient(app)
    n = uuid4().hex[:10]
    create_user(n, "test" + n, "admin")

    def post(path, **body):
        r = client.post("/api/" + path, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    post("login", username=n, password="test" + n)

    def state():
        return client.get("/api/workspace").json()

    a, b = [post("warehouses", name=n + x) for x in "AB"]
    rack = post("manage/shelves", name="A01", warehouse_id=a)
    cat = post("categories", name=n)
    item = post("items", code=n, name=n, category_id=cat, spec="包", unit="包")
    book = load_workbook(BytesIO(client.get("/api/receipts/template").content))

    def upload(mode, status):
        stream = BytesIO()
        book.save(stream)
        r = client.post(
            "/api/receipts/" + mode,
            content=stream.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r.status_code == status, r.text
        return r.json()

    def stock():
        return [r for r in state()["balances"] if r["item_id"] == item]

    book.active.append([n, n, n + "A", "默认库位", 10, "2.50"])
    book.active.append([n, n, n + "B", "错误货架", 2, 3])
    upload("post", 403)
    assert not stock()
    book.active["D3"] = "默认库位"
    assert len(upload("preview", 200)["rows"]) == 2 and not stock()
    upload("post", 200)
    upload("post", 409)
    source = next(r["id"] for r in stock() if r["warehouse_id"] == a)
    dest = next(r["shelf_id"] for r in stock() if r["warehouse_id"] == b)
    base = {"balance_id": source, "qty": 2, "occurred": "2026-01-02T10:42"}
    for target in [rack, dest]:
        post("transfers", **base, destination_id=target, request_id=str(uuid4()))
    assert sorted(r["amount"] for r in stock()) == ["11.00", "15.00", "5.00"]
    user = state()["user"]["id"]

    def issue(_):
        return client.post(
            "/api/issues",
            json=dict(base, qty=5, recipient_id=user, request_id=str(uuid4())),
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(issue, range(2))) == [200, 409]
    logs = [r for r in state()["entries"] if r["item_id"] == item]
    assert len(logs) == 7
    assert n in logs[0]["recipient"] and logs[0]["qty"] == "-5.0000"
    assert sum(float(r["amount"]) for r in logs) == 18.5
    assert sum(float(r["amount"]) for r in stock()) == 18.5
    create_user("v" + n, "test" + n, "viewer")
    post("login", username="v" + n, password="test" + n)
    upload("preview", 403)
    assert (
        client.post(
            "/api/transfers",
            json=dict(base, destination_id=rack, request_id=str(uuid4())),
        ).status_code
        == 403
    )
    assert "recipients" not in state()


def test_split_inventory():
    assert engine.url.database == "jq_stock_test"
    c = TestClient(app)
    n = uuid4().hex[:10]
    create_user(n, "test" + n, "admin")

    def post(path, **kwargs):
        response = c.post("/api/" + path, json=kwargs)
        assert response.status_code == 200, response.text
        return response.json()

    def state():
        return c.get("/api/workspace").json()

    post("login", username=n, password="test" + n)
    a, b = [post("warehouses", name=n + x) for x in "AB"]
    racks = [
        post("manage/shelves", warehouse_id=w, name=r)
        for w, r in [(a, "01"), (a, "02"), (b, "01")]
    ]
    cat = post("categories", name=n)
    item = post(
        "items",
        code=n,
        name=n,
        category_id=cat,
        spec="500ml",
        brand="甲",
        model="C",
        unit="瓶",
    )
    post(f"items/{item}/details", brand="乙", model="H5")
    saved = next(r for r in state()["items"] if r["id"] == item)
    assert (saved["brand"], saved["model"], saved["spec"]) == ("乙", "H5", "500ml")
    book = load_workbook(BytesIO(c.get("/api/receipts/template").content))
    book.active.append([n, n, None, None, 3, 1.005])
    stream = BytesIO()
    book.save(stream)
    data = c.post(
        "/api/receipts/prepare",
        content=stream.getvalue(),
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    line = data["lines"][0]
    assert not line["places"][0]["shelf_id"]

    def stocks():
        return [r for r in state()["balances"] if r["item_id"] == item]

    places = [
        {"warehouse_id": w, "shelf_id": s, "qty": "1"}
        for w, s in zip([a, a, b], racks, strict=True)
    ]
    line["places"] = places
    places[-1]["warehouse_id"] = a
    assert c.post("/api/putaway", json=data).status_code == 403
    assert not stocks()
    places[-1]["warehouse_id"] = b
    post("putaway", **data)
    assert len(stocks()) == 3
    assert sorted(r["amount"] for r in stocks()) == ["1.00", "1.01", "1.01"]
    for p in places:
        p["balance_id"] = next(
            r["id"] for r in stocks() if r["shelf_id"] == p["shelf_id"]
        )
    order = {
        "recipient_id": state()["user"]["id"],
        "request_id": str(uuid4()),
        "occurred": "2026-01-02T10:42",
        "lines": [{"item_id": item, "qty": 3, "places": places}],
    }
    places[-1]["qty"] = 2
    assert c.post("/api/issues/batch", json=order).status_code == 422
    order["lines"][0]["qty"] = 4
    assert c.post("/api/issues/batch", json=order).status_code == 409
    assert len(stocks()) == 3
    order["lines"][0]["qty"] = 3
    places[-1]["qty"] = 1
    result = post("issues/batch", **order)
    assert not stocks()
    assert (
        len([r for r in state()["entries"] if r["document"] == result["document"]]) == 3
    )
