from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, engine
from app.security import create_user

SAMPLE_SIG = (
    "data:image/png;base64,"
    + "iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3Tcm"
    + "TQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fg"
)


def test_supplier_delivery_and_dual_signature():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    admin_c = TestClient(app)
    create_user("adm" + n, "pass-" + n + "-1234", "admin")
    assert (
        admin_c.post(
            "/api/login", json={"username": "adm" + n, "password": "pass-" + n + "-1234"}
        ).status_code
        == 200
    )

    def adm_post(path, **kw):
        r = admin_c.post("/api/" + path, json=kw)
        assert r.status_code == 200, r.text
        return r.json()

    wh_a = adm_post("warehouses", name="仓A-" + n)
    wh_b = adm_post("warehouses", name="仓B-" + n)
    cat = adm_post("categories", name="分类-" + n)
    item = adm_post(
        "items",
        code="D-" + n,
        name="送货测试牛奶",
        spec="250ml",
        unit="盒",
        category_id=cat,
        expiry_required=True,
    )

    sup_dept_1 = adm_post("manage/departments", name="供应商甲-" + n, parent_id=None)
    sup_dept_2 = adm_post("manage/departments", name="供应商乙-" + n, parent_id=None)
    sup_role = adm_post(
        "manage/roles", name="供货角色-" + n, actions=["catalog", "deliver"]
    )
    keep_role = adm_post(
        "manage/roles",
        name="验收角色-" + n,
        actions=["warehouse", "balances", "entries", "receive"],
    )

    adm_post(
        "manage/people",
        name="供货甲",
        username="sup1_" + n,
        password="sup-" + n + "-123456",
        department_id=sup_dept_1,
        assignments=[{"role_id": sup_role, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="供货乙",
        username="sup2_" + n,
        password="sup-" + n + "-123456",
        department_id=sup_dept_2,
        assignments=[{"role_id": sup_role, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="库管甲",
        username="keep_" + n,
        password="keep-" + n + "-12345",
        assignments=[
            {"role_id": keep_role, "warehouse_id": wh_a, "shelf_id": None},
            {"role_id": keep_role, "warehouse_id": wh_b, "shelf_id": None},
        ],
    )

    sup1 = TestClient(app)
    assert (
        sup1.post(
            "/api/login",
            json={"username": "sup1_" + n, "password": "sup-" + n + "-123456"},
        ).status_code
        == 200
    )
    sup2 = TestClient(app)
    assert (
        sup2.post(
            "/api/login",
            json={"username": "sup2_" + n, "password": "sup-" + n + "-123456"},
        ).status_code
        == 200
    )
    keep = TestClient(app)
    assert (
        keep.post(
            "/api/login",
            json={"username": "keep_" + n, "password": "keep-" + n + "-12345"},
        ).status_code
        == 200
    )

    # 1. Supplier 1 creates delivery
    doc = "SH-T-" + n
    r = sup1.post(
        "/api/deliveries",
        json={
            "document": doc,
            "note": "首配送货",
            "lines": [
                {
                    "item_id": item,
                    "qty": "100",
                    "cost": "3.2",
                    "batch": "LOT-" + n,
                    "expiry": "2099-12-31",
                }
            ],
        },
    )
    assert r.status_code == 200, r.text
    did = r.json()["id"]

    # Cross-supplier isolation: Supplier 2 cannot view or revise Supplier 1's delivery
    assert sup2.get(f"/api/deliveries/{did}").status_code == 403
    assert all(x["id"] != did for x in sup2.get("/api/deliveries").json())

    # 2. Keeper rejects due to shortage (100 -> 98)
    d_info = keep.get(f"/api/deliveries/{did}").json()
    line_id = d_info["lines"][0]["id"]
    rej = keep.post(
        f"/api/deliveries/{did}/reject",
        json={
            "reason": "实到 98 盒，破损 2 盒",
            "lines": [{"line_id": line_id, "accepted_qty": "98", "remark": "2盒破损"}],
        },
    )
    assert rej.status_code == 200, rej.text
    assert rej.json()["status"] == "待更正"

    # 3. Supplier 1 revises quantity to 98 -> version becomes 2, status becomes 待验收
    rev = sup1.post(
        f"/api/deliveries/{did}/revise",
        json={
            "note": "已按实到更正为98",
            "lines": [
                {
                    "item_id": item,
                    "qty": "98",
                    "cost": "3.2",
                    "batch": "LOT-" + n,
                    "expiry": "2099-12-31",
                }
            ],
        },
    )
    assert rev.status_code == 200, rev.text
    assert rev.json()["version"] == 2 and rev.json()["status"] == "待验收"

    # 4. Keeper inspects and assigns shelf in wh_a
    keep_ws = keep.get("/api/workspace").json()
    shelf_a = next(
        s["id"] for s in keep_ws["shelves"] if s["warehouse_id"] == wh_a and s["active"]
    )
    new_line_id = keep.get(f"/api/deliveries/{did}").json()["lines"][0]["id"]
    ins = keep.post(
        f"/api/deliveries/{did}/inspect",
        json={
            "lines": [
                {
                    "line_id": new_line_id,
                    "accepted_qty": "98",
                    "warehouse_id": wh_a,
                    "shelf_id": shelf_a,
                    "remark": "核验合格",
                }
            ]
        },
    )
    assert ins.status_code == 200, ins.text
    assert ins.json()["status"] == "待签字"

    # Stale version sign rejected with 409; wrong side sign rejected with 403
    assert (
        sup1.post(
            f"/api/deliveries/{did}/sign",
            json={"side": "supplier", "version": 1, "signature": SAMPLE_SIG},
        ).status_code
        == 409
    )
    assert (
        sup1.post(
            f"/api/deliveries/{did}/sign",
            json={"side": "keeper", "version": 2, "signature": SAMPLE_SIG},
        ).status_code
        == 403
    )

    # 5. Supplier signs first -> still 待签字, stock NOT posted yet
    s1 = sup1.post(
        f"/api/deliveries/{did}/sign",
        json={"side": "supplier", "version": 2, "signature": SAMPLE_SIG},
    )
    assert s1.status_code == 200 and s1.json()["posted"] is False
    assert not [
        b for b in keep.get("/api/workspace").json()["balances"] if b["item_id"] == item
    ]

    # 6. Keeper signs second -> atomic posting to balances & opening_entries!
    s2 = keep.post(
        f"/api/deliveries/{did}/sign",
        json={"side": "keeper", "version": 2, "signature": SAMPLE_SIG},
    )
    assert s2.status_code == 200 and s2.json()["posted"] is True
    assert s2.json()["status"] == "已入库"

    ws_after = keep.get("/api/workspace").json()
    bals = [b for b in ws_after["balances"] if b["item_id"] == item]
    ents = [e for e in ws_after["entries"] if e["item_id"] == item]
    assert len(bals) == 1 and bals[0]["qty"] == "98.0000"
    assert len(ents) == 1 and ents[0]["kind"] == "入库" and ents[0]["document"] == doc

    # Cancel flow on a new delivery
    r2 = sup1.post(
        "/api/deliveries",
        json={
            "document": "SH-C-" + n,
            "lines": [
                {
                    "item_id": item,
                    "qty": "10",
                    "cost": "3.2",
                    "batch": "LOT-C-" + n,
                    "expiry": "2099-12-31",
                }
            ],
        },
    )
    did2 = r2.json()["id"]
    assert sup1.post(f"/api/deliveries/{did2}/cancel").json()["status"] == "已取消"
