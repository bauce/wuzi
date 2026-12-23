from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app, engine
from app.security import create_user

SAMPLE_SIG = (
    "data:image/png;base64,"
    + "iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3Tcm"
    + "TQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fg"
)


def _login(username: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def test_purchase_two_tier_temp_decisions_and_dual_fulfillment():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    create_user("padm" + n, "pass-" + n + "-1234", "admin")
    adm = _login("padm" + n, "pass-" + n + "-1234")

    def adm_post(path, **kw):
        r = adm.post("/api/" + path, json=kw)
        assert r.status_code == 200, r.text
        return r.json()

    wh = adm_post("warehouses", name="采购仓-" + n)
    shelf = adm_post("manage/shelves", warehouse_id=wh, name="P01 货架-" + n, active=True)
    cat = adm_post("categories", name="采购分类-" + n)
    item = adm_post(
        "items",
        code="PUR-" + n,
        name="酒店纯棉毛巾",
        spec="80×40cm",
        unit="条",
        category_id=cat,
        expiry_required=False,
    )

    dept_parent = adm_post("manage/departments", name="运营中心-" + n, parent_id=None)
    dept_sub = adm_post("manage/departments", name="客房部-" + n, parent_id=dept_parent)
    sup_dept = adm_post("manage/departments", name="布草供应商-" + n, parent_id=None)

    r_req = adm_post("manage/roles", name="申购员工-" + n, actions=["catalog", "balances", "purchase"])
    r_mgr = adm_post(
        "manage/roles",
        name="部门主管-" + n,
        actions=["catalog", "balances", "purchase", "purchase_approve"],
    )
    r_vice = adm_post(
        "manage/roles",
        name="分管负责人-" + n,
        actions=["catalog", "balances", "purchase_vice"],
    )
    r_fin = adm_post(
        "manage/roles",
        name="财务终审-" + n,
        actions=["catalog", "balances", "amount", "purchase_final"],
    )
    r_cat = adm_post("manage/roles", name="建档专员-" + n, actions=["catalog", "items"])
    r_keep = adm_post(
        "manage/roles",
        name="仓管-" + n,
        actions=["warehouse", "balances", "entries", "receive"],
    )
    r_sup = adm_post("manage/roles", name="供货商-" + n, actions=["catalog", "deliver"])

    adm_post(
        "manage/people",
        name="申请人",
        username="preq_" + n,
        password="pw1234",
        department_id=dept_sub,
        assignments=[{"role_id": r_req, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="主管",
        username="pmgr_" + n,
        password="pw1234",
        department_id=dept_parent,
        assignments=[{"role_id": r_mgr, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="分管",
        username="pvice_" + n,
        password="pw1234",
        department_id=dept_parent,
        assignments=[{"role_id": r_vice, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="财务",
        username="pfin_" + n,
        password="pw1234",
        department_id=dept_parent,
        assignments=[{"role_id": r_fin, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="档案员",
        username="pcat_" + n,
        password="pw1234",
        department_id=dept_parent,
        assignments=[{"role_id": r_cat, "warehouse_id": None, "shelf_id": None}],
    )
    adm_post(
        "manage/people",
        name="库管",
        username="pkeep_" + n,
        password="pw1234",
        assignments=[{"role_id": r_keep, "warehouse_id": wh, "shelf_id": shelf}],
    )
    adm_post(
        "manage/people",
        name="供应商",
        username="psup_" + n,
        password="pw1234",
        department_id=sup_dept,
        assignments=[{"role_id": r_sup, "warehouse_id": None, "shelf_id": None}],
    )

    req_c = _login("preq_" + n, "pw1234")
    mgr_c = _login("pmgr_" + n, "pw1234")
    vice_c = _login("pvice_" + n, "pw1234")
    fin_c = _login("pfin_" + n, "pw1234")
    cat_c = _login("pcat_" + n, "pw1234")
    keep_c = _login("pkeep_" + n, "pw1234")
    sup_c = _login("psup_" + n, "pw1234")

    # Configure threshold = 500.00 via finance user
    r = fin_c.post("/api/purchases/settings", json={"final_threshold": "500.00"})
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["final_threshold"]) == Decimal("500.00")

    # 1. Under-threshold request (100.00 <= 500.00): direct approve after first_approve -> direct receive
    low = req_c.post(
        "/api/purchases",
        json={
            "document": "SG-LOW-" + n,
            "urgency": "常规",
            "reason": "小额直接入库测试",
            "lines": [
                {"item_id": item, "requested_qty": "10", "est_cost": "10.00"}
            ],
        },
    )
    assert low.status_code == 200, low.text
    low_id = low.json()["id"]

    # Self-approval rejected
    assert req_c.post(f"/api/purchases/{low_id}/first-approve", json={}).status_code == 403

    fa_low = mgr_c.post(
        f"/api/purchases/{low_id}/first-approve",
        json={"comment": "小额直接通过"},
    )
    assert fa_low.status_code == 200, fa_low.text
    assert fa_low.json()["status"] == "已批准"

    # Direct receive in two parts (6 then 4)
    low_detail = keep_c.get(f"/api/purchases/{low_id}").json()
    low_line_id = low_detail["lines"][0]["id"]
    dr1 = keep_c.post(
        f"/api/purchases/{low_id}/direct-receive",
        json={
            "document": "RK-P1-" + n,
            "lines": [
                {
                    "purchase_line_id": low_line_id,
                    "cost": "10.00",
                    "places": [{"warehouse_id": wh, "shelf_id": shelf, "qty": "6"}],
                }
            ],
        },
    )
    assert dr1.status_code == 200, dr1.text
    assert dr1.json()["status"] == "部分入库"

    dr2 = keep_c.post(
        f"/api/purchases/{low_id}/direct-receive",
        json={
            "document": "RK-P2-" + n,
            "lines": [
                {
                    "purchase_line_id": low_line_id,
                    "cost": "10.00",
                    "places": [{"warehouse_id": wh, "shelf_id": shelf, "qty": "4"}],
                }
            ],
        },
    )
    assert dr2.status_code == 200, dr2.text
    assert dr2.json()["status"] == "已完成"

    # 2. Over-threshold request with 2 temp lines (one archived into catalog, one skipped) -> supplier delivery path
    high = req_c.post(
        "/api/purchases",
        json={
            "document": "SG-HIGH-" + n,
            "urgency": "紧急",
            "needed_by": (date.today() + timedelta(days=2)).isoformat(),
            "reason": "超阈值含临时品名采购",
            "lines": [
                {"item_id": item, "requested_qty": "60", "est_cost": "12.00"},
                {
                    "temp_name": "定制香薰礼盒",
                    "temp_spec": "100ml",
                    "temp_unit": "盒",
                    "requested_qty": "20",
                    "est_cost": "15.00",
                },
                {
                    "temp_name": "一次性活动横幅",
                    "temp_spec": "3m",
                    "temp_unit": "条",
                    "requested_qty": "2",
                    "est_cost": "40.00",
                },
            ],
        },
    )
    assert high.status_code == 200, high.text
    high_id = high.json()["id"]

    # Check supervisor notification exists
    mgr_notifs = mgr_c.get("/api/notifications").json()["items"]
    assert any(x["ref_id"] == high_id and x["type"] == "待主管初审" for x in mgr_notifs)

    # First approve moves >500 to 待分管审核 (3-tier Sheet 1 approval)
    fa_high = mgr_c.post(
        f"/api/purchases/{high_id}/first-approve",
        json={"comment": "内设部门/物业负责人同意，转分管负责人审核"},
    )
    assert fa_high.status_code == 200, fa_high.text
    assert fa_high.json()["status"] == "待分管审核"

    # Dept supervisor cannot vice approve while in 待分管审核
    assert mgr_c.post(f"/api/purchases/{high_id}/vice-approve", json={}).status_code == 403

    # Vice leader approves -> 待终审
    va_high = vice_c.post(
        f"/api/purchases/{high_id}/vice-approve",
        json={"comment": "分管负责人审核同意"},
    )
    assert va_high.status_code == 200, va_high.text
    assert va_high.json()["status"] == "待终审"

    # Dept supervisor cannot final approve while in 待终审
    assert mgr_c.post(f"/api/purchases/{high_id}/final-approve", json={}).status_code == 403

    # Finance/Director rejects -> requester revises -> first approve -> vice approve -> final approve
    rej = fin_c.post(f"/api/purchases/{high_id}/reject", json={"reason": "横幅只需1条"})
    assert rej.status_code == 200
    assert rej.json()["status"] == "已驳回"

    rev = req_c.post(
        f"/api/purchases/{high_id}/revise",
        json={
            "urgency": "紧急",
            "reason": "已调减横幅数量",
            "lines": [
                {"item_id": item, "requested_qty": "60", "est_cost": "12.00"},
                {
                    "temp_name": "定制香薰礼盒",
                    "temp_spec": "100ml",
                    "temp_unit": "盒",
                    "requested_qty": "20",
                    "est_cost": "15.00",
                },
                {
                    "temp_name": "一次性活动横幅",
                    "temp_spec": "3m",
                    "temp_unit": "条",
                    "requested_qty": "1",
                    "est_cost": "40.00",
                },
            ],
        },
    )
    assert rev.status_code == 200
    assert rev.json()["version"] == 2

    assert (
        mgr_c.post(f"/api/purchases/{high_id}/first-approve", json={"comment": "同意"}).json()["status"]
        == "待分管审核"
    )
    assert (
        vice_c.post(f"/api/purchases/{high_id}/vice-approve", json={"comment": "分管同意"}).json()["status"]
        == "待终审"
    )
    fin_ok = fin_c.post(
        f"/api/purchases/{high_id}/final-approve",
        json={"comment": "预算批准"},
    )
    assert fin_ok.status_code == 200
    assert fin_ok.json()["status"] == "已批准"

    # Dispatch to supplier
    disp = mgr_c.post(
        f"/api/purchases/{high_id}/dispatch",
        json={"supplier_dept_id": sup_dept, "supplier_name": ""},
    )
    assert disp.status_code == 200, disp.text

    h_detail = cat_c.get(f"/api/purchases/{high_id}").json()
    line_item = h_detail["lines"][0]
    line_arch = h_detail["lines"][1]
    line_skip = h_detail["lines"][2]

    # Pending temp line cannot be converted to delivery until decided
    bad_del = sup_c.post(
        f"/api/purchases/{high_id}/to-delivery",
        json={
            "document": "SH-BAD-" + n,
            "lines": [
                {"purchase_line_id": line_arch["id"], "qty": "20", "cost": "15.00"}
            ],
        },
    )
    assert bad_del.status_code == 422

    # Archive line 2 into official catalog item, mark line 3 as skip
    dec_arch = cat_c.post(
        f"/api/purchases/{high_id}/lines/{line_arch['id']}/decide",
        json={
            "action": "archive",
            "code": "PUR-AROMA-" + n,
            "name": "定制香薰礼盒",
            "spec": "100ml",
            "unit": "盒",
            "category_id": cat,
            "expiry_required": False,
        },
    )
    assert dec_arch.status_code == 200, dec_arch.text
    assert dec_arch.json()["stock_decision"] == "stock"

    dec_skip = mgr_c.post(
        f"/api/purchases/{high_id}/lines/{line_skip['id']}/decide",
        json={"action": "skip", "note": "一次性活动物料不入库"},
    )
    assert dec_skip.status_code == 200, dec_skip.text
    assert dec_skip.json()["stock_decision"] == "skip"

    # Supplier converts remaining stockable lines (60 + 20) to a delivery note
    sup_notifs = sup_c.get("/api/notifications").json()["items"]
    assert any(x["ref_id"] == high_id and x["type"] == "申购待送货" for x in sup_notifs)

    to_del = sup_c.post(
        f"/api/purchases/{high_id}/to-delivery",
        json={
            "document": "SH-PUR-" + n,
            "lines": [
                {"purchase_line_id": line_item["id"], "qty": "60", "cost": "12.00"},
                {"purchase_line_id": line_arch["id"], "qty": "20", "cost": "15.00"},
            ],
        },
    )
    assert to_del.status_code == 200, to_del.text
    did = to_del.json()["delivery_id"]

    # Keeper inspects & allocates to shelf, both sides sign -> posts stock & closes purchase as 已完成!
    del_detail = keep_c.get(f"/api/deliveries/{did}").json()
    insp = keep_c.post(
        f"/api/deliveries/{did}/inspect",
        json={
            "lines": [
                {
                    "line_id": l["id"],
                    "accepted_qty": l["qty"],
                    "warehouse_id": wh,
                    "shelf_id": shelf,
                }
                for l in del_detail["lines"]
            ]
        },
    )
    assert insp.status_code == 200, insp.text
    assert (
        sup_c.post(
            f"/api/deliveries/{did}/sign",
            json={"side": "supplier", "version": 1, "signature": SAMPLE_SIG},
        ).status_code
        == 200
    )
    sign_keep = keep_c.post(
        f"/api/deliveries/{did}/sign",
        json={"side": "keeper", "version": 1, "signature": SAMPLE_SIG},
    )
    assert sign_keep.status_code == 200, sign_keep.text
    assert sign_keep.json()["posted"] is True

    final_state = req_c.get(f"/api/purchases/{high_id}").json()
    assert final_state["status"] == "已完成"
    assert Decimal(final_state["lines"][0]["received_qty"]) == Decimal("60")
    assert Decimal(final_state["lines"][1]["received_qty"]) == Decimal("20")
    assert final_state["lines"][2]["stock_decision"] == "skip"
