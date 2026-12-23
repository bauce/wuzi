"""End-to-end tests for Excel import/export, 6 standard sheets, stocktake, monthly summary, scraps, and analytics."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app, engine
from app.security import create_user

TEMPLATE_XLS = Path(
    "/Users/harv3y/.gemini/antigravity/brain/d2e43042-4ac2-4af3-9506-d28dc8ba4967/.user_uploaded/media_1798021363703_cefa2b5a.xls"
)


def _login(username: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def test_excel_workflows_end_to_end():
    assert engine.url.database == "jq_stock_test"
    n = uuid4().hex[:8]
    create_user("xadm" + n, "pw-" + n, "admin")
    adm = _login("xadm" + n, "pw-" + n)

    def post(path, **kw):
        r = adm.post("/api/" + path, json=kw)
        assert r.status_code == 200, r.text
        return r.json()

    # 1. Category export / import roundtrip
    cat_tpl = adm.get("/api/categories/template")
    assert cat_tpl.status_code == 200
    r_cat_imp = adm.post(
        "/api/categories/import?filename=cats.xlsx",
        content=cat_tpl.content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r_cat_imp.status_code == 200, r_cat_imp.text
    assert adm.get("/api/categories/export").status_code == 200

    # 2. Item template import & batch entry
    it_tpl = adm.get("/api/items/template")
    assert it_tpl.status_code == 200
    r_it_imp = adm.post(
        "/api/items/import?filename=items.xlsx",
        content=it_tpl.content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r_it_imp.status_code == 200, r_it_imp.text
    assert r_it_imp.json()["added"] + r_it_imp.json()["updated"] >= 3

    r_batch = post(
        "items/batch",
        items=[
            {
                "code": f"BT-{n}-1",
                "name": f"测试拖把-{n}",
                "spec": "棉线加厚",
                "unit": "把",
                "list_price": "20.00",
                "dept_name": "客房",
            }
        ],
    )
    assert r_batch["added"] == 1
    it_exp = adm.get("/api/items/export")
    assert it_exp.status_code == 200
    wb_it = load_workbook(BytesIO(it_exp.content))
    assert wb_it.sheetnames[0] == "基础信息表"

    # Also test importing user's uploaded 6-sheet .xls if present
    if TEMPLATE_XLS.is_file():
        xls_res = adm.post(
            "/api/items/import?filename=template.xls",
            content=TEMPLATE_XLS.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert xls_res.status_code == 200, xls_res.text
        data = xls_res.json()
        assert data["added"] + data["updated"] >= 900

    # Setup warehouse + shelf + item + opening stock
    wh = post("warehouses", name="Excel仓-" + n)
    shelf = post("manage/shelves", warehouse_id=wh, name="E01", active=True)
    ws_data = adm.get("/api/workspace").json()
    item_id = next(x["id"] for x in ws_data["items"] if x["code"] == f"BT-{n}-1")
    post(
        "openings",
        request_id=str(uuid4()),
        item_id=item_id,
        warehouse_id=wh,
        location="E01",
        qty="50",
        cost="16.00",
    )

    # 3. Purchase Sheet 1 template / import / export
    pt = adm.get("/api/purchases/template")
    assert pt.status_code == 200
    p_imp = adm.post(
        "/api/purchases/import?filename=purchase.xlsx",
        content=pt.content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert p_imp.status_code == 200, p_imp.text
    assert len(p_imp.json()["lines"]) >= 1

    pur = post(
        "purchases",
        document=f"SG-X-{n}",
        dept_label="客房部",
        reason="月底补货",
        lines=[
            {
                "item_id": item_id,
                "requested_qty": "10",
                "list_price": "20.00",
                "est_cost": "16.00",
                "in_catalog": True,
            }
        ],
    )
    p_exp = adm.get(f"/api/purchases/export?ids={pur['id']}")
    assert p_exp.status_code == 200
    wb_p = load_workbook(BytesIO(p_exp.content))
    assert "低值易耗品申购表" in str(wb_p.active["A1"].value)
    assert wb_p.active["A15"].value.startswith("中心内设部门负责人")

    # 4. Batch Issue Order (Sheet 4) workflow: apply -> approve -> issue -> supervise -> export
    io_res = post(
        "issue-orders",
        warehouse_id=wh,
        recipient_name="张三",
        purpose="客房清洁",
        need_approve=True,
        lines=[{"item_id": item_id, "qty": "5", "purpose": "保洁领用"}],
    )
    io_id = io_res["id"]
    assert io_res["status"] == "待审批"
    assert post(f"issue-orders/{io_id}/approve", comment="同意领用")["status"] == "待库管出库"
    assert post(f"issue-orders/{io_id}/issue", comment="已发放到位")["status"] == "待监督确认"
    assert post(f"issue-orders/{io_id}/supervise", comment="监督核对无误")["status"] == "已完成"

    io_exp = adm.get(f"/api/issue-orders/export?ids={io_id}")
    assert io_exp.status_code == 200
    wb_io = load_workbook(BytesIO(io_exp.content))
    assert "物品领用单" in str(wb_io.active["A1"].value)
    assert "库管：" in str(wb_io.active["A12"].value)

    # 5. Stocktake (Sheet 5) snapshot -> export -> import -> supervise -> approve
    snap = adm.get(f"/api/stocktakes/snapshot?warehouse_id={wh}").json()
    row = next(r for r in snap["rows"] if r["item_id"] == item_id)
    assert Decimal(row["book_qty"]) == Decimal("45")

    inv_exp = adm.get(f"/api/export/inventory-detail?warehouse_id={wh}")
    assert inv_exp.status_code == 200
    wb_inv = load_workbook(BytesIO(inv_exp.content))
    assert wb_inv.active["A1"].value == "低值易耗品库存明细表"
    assert wb_inv.active["A1"].fill.start_color.rgb.endswith("003366")

    # Import back modified Excel
    inv_imp = adm.post(
        f"/api/stocktakes/import?warehouse_id={wh}&filename=inv.xlsx",
        content=inv_exp.content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert inv_imp.status_code == 200, inv_imp.text

    st_res = post(
        "stocktakes",
        warehouse_id=wh,
        check_date=date.today().isoformat(),
        submit=True,
        lines=[
            {
                "item_id": item_id,
                "dept_name": "客房",
                "location_label": "E01",
                "category_name": "客房",
                "asset_code": f"BT-{n}-1",
                "book_qty": "45",
                "actual_qty": "47",
                "stock_status": "正常",
                "note": "盘盈2把",
            }
        ],
    )
    st_id = st_res["id"]
    assert post(f"stocktakes/{st_id}/supervise", comment="监盘无误")["status"] == "待平账审批"
    assert post(f"stocktakes/{st_id}/approve", comment="同意平账")["status"] == "已平账"

    snap2 = adm.get(f"/api/stocktakes/snapshot?warehouse_id={wh}").json()
    row2 = next(r for r in snap2["rows"] if r["item_id"] == item_id)
    assert Decimal(row2["book_qty"]) == Decimal("47")

    # 6. Monthly Summary (Sheet 2 · 42 cols)
    ym = date.today().strftime("%Y-%m")
    ms = adm.get(f"/api/monthly-summary?month={ym}&warehouse_id={wh}&only_tx=true").json()
    m_row = next(r for r in ms["data"] if r["item_id"] == item_id)
    assert m_row["out_qty"] >= 5
    post(
        "monthly-summary/actual",
        year_month=ym,
        warehouse_id=wh,
        checker="盘点员A",
        supervisor="监盘员B",
        check_date=date.today().isoformat(),
        entries=[{"item_id": item_id, "actual_qty": "47", "diff_reason": "账实相符"}],
    )
    ms_exp = adm.get(f"/api/export/monthly-summary?month={ym}&warehouse_id={wh}&only_tx=true")
    assert ms_exp.status_code == 200
    wb_ms = load_workbook(BytesIO(ms_exp.content))
    assert wb_ms.active.max_column >= 42
    assert wb_ms.active["AN3"].value == "结余"
    assert wb_ms.active["AO3"].value == "实盘数量"
    assert wb_ms.active["AP3"].value == "差异原因"

    # 7. Scrap Disposal (Sheet 3 · 4-tier approval + write-off)
    sc = post(
        "scraps",
        warehouse_id=wh,
        dept_name="客房部",
        reason="手柄断裂",
        lines=[{"item_id": item_id, "qty": "2", "purchase_date": "2025-01-01"}],
    )
    sc_id = sc["id"]
    for expected in ("待归口财务核验", "待分管领导审核", "待主要领导审批", "待处置核销", "已完成"):
        assert post(f"scraps/{sc_id}/action", action="approve", comment="同意")["status"] == expected
    sc_exp = adm.get(f"/api/scraps/export?ids={sc_id}")
    assert sc_exp.status_code == 200
    wb_sc = load_workbook(BytesIO(sc_exp.content))
    assert "报废处置申请单" in str(wb_sc.active["A1"].value)

    # 8. Analytics & Exports (by-time / by-item)
    an = adm.get(f"/api/analytics?warehouse_id={wh}&item_ids={item_id}").json()
    assert an["kpi"]["tx_count"] >= 4
    an_time = adm.get(f"/api/export/analytics/by-time?warehouse_id={wh}")
    assert an_time.status_code == 200
    an_item = adm.get(f"/api/export/analytics/by-item?warehouse_id={wh}&item_ids={item_id}")
    assert an_item.status_code == 200
    wb_ai = load_workbook(BytesIO(an_item.content))
    assert wb_ai.sheetnames == ["按品名出入汇总", "所选品名出入明细"]
