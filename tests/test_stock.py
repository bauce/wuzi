from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, engine
from app.security import create_user


def test_stock():
    assert engine.url.database == "jq_stock_test"
    nonce = uuid4().hex[:8]
    c = TestClient(app)
    assert c.get("/api/workspace").status_code == 401

    def login(role):
        name = role + nonce
        create_user(name, "example-" + nonce, role)
        assert (
            c.post(
                "/api/login", json={"username": name, "password": "example-" + nonce}
            ).status_code
            == 200
        )

    login("admin")

    def add(path, **kw):
        r = c.post("/api/" + path, json=kw)
        assert r.status_code == 200, r.text
        return r.json()

    parent = add("categories", name=nonce)
    child = add("categories", name="牛奶", parent_id=parent)
    leaf = add("categories", name="全脂", parent_id=child)
    cats = c.get("/api/workspace").json()["categories"]
    assert [r["name"] for r in cats if r["parent_id"] is None] == ["默认分类"]
    assert (
        next(r["path"] for r in cats if r["id"] == leaf)
        == f"默认分类 / {nonce} / 牛奶 / 全脂"
    )
    item = add(
        "items",
        name="纯牛奶",
        category_id=child,
        code=nonce,
        spec="250ml",
        unit="盒",
        expiry_required=True,
    )
    a, b = [add("warehouses", name=nonce + name) for name in ("总仓", "餐饮仓")]
    data = {
        "item_id": item,
        "warehouse_id": a,
        "qty": "60",
        "cost": "3",
        "request_id": str(uuid4()),
    }

    def send(d):
        return c.post("/api/openings", json=d).status_code

    assert send(data) == 422
    data.update(batch="01", expiry="2001-01-01")
    assert send(data) == 422
    data.update(expiry="2099-12-31")
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(send, [data, data])) == [200, 409]
    assert send(dict(data, request_id=str(uuid4()))) == 409
    assert (
        send(dict(data, warehouse_id=b, request_id=str(uuid4()), qty="40", cost="3.5"))
        == 200
    )
    info = c.get("/api/workspace").json()
    for key in ("balances", "entries"):
        assert sorted(r["amount"] for r in info[key] if r["item_id"] == item) == [
            "140.00",
            "180.00",
        ]
    c.post("/api/logout")
    assert c.get("/api/workspace").status_code == 401
    login("viewer")
    assert send(data) == 403
    info = c.get("/api/workspace").json()
    assert all(
        "amount" not in r and "cost" not in r
        for r in info["entries"] + info["balances"]
    )


def test_category_edit_delete_and_item_recategorize():
    assert engine.url.database == "jq_stock_test"
    nonce = uuid4().hex[:8]
    c = TestClient(app)
    create_user("catadm" + nonce, "pw-" + nonce, "admin")
    assert (
        c.post("/api/login", json={"username": "catadm" + nonce, "password": "pw-" + nonce}).status_code
        == 200
    )

    root_id = next(
        r["id"] for r in c.get("/api/workspace").json()["categories"] if r["parent_id"] is None
    )
    a_id = c.post("/api/categories", json={"name": "一级A-" + nonce, "parent_id": root_id}).json()
    b_id = c.post("/api/categories", json={"name": "一级B-" + nonce, "parent_id": root_id}).json()
    sub_id = c.post("/api/categories", json={"name": "二级子-" + nonce, "parent_id": a_id}).json()
    leaf_id = c.post("/api/categories", json={"name": "三级叶-" + nonce, "parent_id": sub_id}).json()

    item_id = c.post(
        "/api/items",
        json={
            "code": "CAT-" + nonce,
            "name": "分级测试纸巾",
            "spec": "200抽",
            "unit": "盒",
            "category_id": leaf_id,
            "expiry_required": False,
        },
    ).json()

    # Cannot delete root, non-empty child-bearing or item-bearing categories
    assert c.post(f"/api/categories/{root_id}/delete", json={}).status_code == 422
    assert c.post(f"/api/categories/{a_id}/delete", json={}).status_code == 409
    assert c.post(f"/api/categories/{leaf_id}/delete", json={}).status_code == 409

    # Cannot move parent into itself or descendant
    assert (
        c.post(f"/api/categories/{sub_id}", json={"name": "二级子-" + nonce, "parent_id": leaf_id}).status_code
        == 422
    )

    # Move sub_id under b_id and rename -> leaf_id path cascades cleanly
    upd = c.post(f"/api/categories/{sub_id}", json={"name": "改名子-" + nonce, "parent_id": b_id})
    assert upd.status_code == 200, upd.text
    cats = {r["id"]: r for r in c.get("/api/workspace").json()["categories"]}
    assert cats[sub_id]["path"] == f"默认分类 / 一级B-{nonce} / 改名子-{nonce}"
    assert cats[leaf_id]["path"] == f"默认分类 / 一级B-{nonce} / 改名子-{nonce} / 三级叶-{nonce}"

    # Re-categorize item from leaf_id to b_id, then delete empty leaf_id and empty a_id
    det = c.post(
        f"/api/items/{item_id}/details",
        json={"brand": "洁云", "model": "JY-200", "category_id": b_id},
    )
    assert det.status_code == 200, det.text
    assert c.post(f"/api/categories/{leaf_id}/delete", json={}).status_code == 200
    assert c.post(f"/api/categories/{a_id}/delete", json={}).status_code == 200
    item_row = next(r for r in c.get("/api/workspace").json()["items"] if r["id"] == item_id)
    assert item_row["category_id"] == b_id
    assert item_row["brand"] == "洁云"
