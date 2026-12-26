"""MySQL integration tests. Run only against the migrated jq_stock_test database."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app import catalog_io
from app.db import engine, items, purchase_lines
from app.main import app
from app.security import create_user


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def admin():
    assert engine.url.database == "jq_stock_test"
    name = "code_" + uuid4().hex[:10]
    create_user(name, name, "admin")
    with TestClient(app, base_url="https://testserver") as client:
        ok(client.post("/api/login", json={"username": name, "password": name}))
        yield client


def concurrent_posts(admin, requests):
    # Independent clients and real transactions. Widen the gap between choosing
    # the candidate and INSERT without requiring a second writer to get the lock.
    start = Barrier(len(requests), timeout=15)

    def post(request):
        path, kwargs = request
        with TestClient(
            app, base_url="https://testserver", cookies=admin.cookies
        ) as client:
            start.wait()
            return client.post("/api/" + path, **kwargs)

    def pause_insert(conn, clauseelement, multiparams, params, execution_options):
        if getattr(clauseelement, "is_insert", False) and clauseelement.table is items:
            sleep(0.05)

    event.listen(engine, "before_execute", pause_insert)
    try:
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(post, requests))
    finally:
        event.remove(engine, "before_execute", pause_insert)


def preview(client, **params):
    return ok(client.get("/api/items/next-code", params=params))["code"]


def test_same_prefix_parallel_creates_and_manual_conflict(admin):
    tag = uuid4().hex[:10]
    cats = [
        ok(admin.post("/api/categories", json={"name": k + tag}))
        for k in ("办公用品", "办公耗材")
    ]
    item = {"category_id": cats[0], "name": tag, "unit": "个", "spec": "A4"}
    first = preview(admin, category_id=cats[0])
    assert first.startswith("BG-") and preview(admin, category_id=cats[1]) == first
    assert preview(admin, category_id=cats[0], dept_name="工程部").startswith("GC-")
    assert preview(admin, dept_name="其他").startswith("WZ-")

    # A manual numeric code can raise the maximum, including beyond 3 digits.
    high = max(999, int(first.split("-")[1]))
    manual = ("items", {"json": dict(item, code=f"BG-{high:03d}")})
    results = concurrent_posts(admin, [manual, manual])
    assert sorted(r.status_code for r in results) == [200, 409]
    assert preview(admin, category_id=cats[1]) == f"BG-{high + 1}"

    requests = []
    for i in range(6):
        payload = dict(item, name=f"{tag}-{i}", category_id=cats[i % 2])
        if i % 2:
            payload["code"] = ""
        requests.append(("items", {"json": payload}))
    results = concurrent_posts(admin, requests)
    assert [r.status_code for r in results] == [200] * len(requests)
    ids = {r.json() for r in results}
    assert len(ids) == len(requests)
    with engine.connect() as db:
        codes = db.scalars(select(items.c.code).where(items.c.id.in_(ids))).all()
    assert set(codes) == {f"BG-{i}" for i in range(high + 1, high + 7)}


def test_single_batch_import_and_purchase_share_sequence(admin):
    tag = uuid4().hex[:10]
    cat = ok(admin.post("/api/categories", json={"name": "工程部" + tag}))
    item = {"category_id": cat, "name": tag, "spec": "标准", "unit": "件"}
    purchase = ok(
        admin.post(
            "/api/purchases",
            json={
                "document": "SG-" + tag,
                "lines": [{"temp_name": tag, "requested_qty": 1, "est_cost": 1}],
            },
        )
    )
    pid = purchase["id"]
    line_id = ok(admin.get(f"/api/purchases/{pid}"))["lines"][0]["id"]
    csv = f"名称,规格,单位,部门\n{tag}-csv,标准,件,工程部\n".encode("utf-8-sig")
    first = preview(admin, category_id=cat)
    assert first.startswith("GC-")
    n = int(first[3:])
    requests = [
        ("items", {"json": item}),
        (
            "items/batch",
            {
                "json": {
                    "items": [
                        dict(item, name=tag + "-b1", dept_name="工程"),
                        dict(item, name=tag + "-b2", dept_name="工程部"),
                    ]
                }
            },
        ),
        ("items/import?filename=test.csv", {"content": csv}),
        (
            f"purchases/{pid}/lines/{line_id}/decide",
            {"json": dict(item, action="archive", name=tag + "-buy")},
        ),
    ]
    single, batch, uploaded, purchase_result = map(
        ok, concurrent_posts(admin, requests)
    )
    for result, count in [(batch, 2), (uploaded, 1)]:
        assert result["errors"] == [] and result["added"] == count, result
    with engine.connect() as db:
        records = dict(
            db.execute(
                select(items.c.id, items.c.code).where(items.c.name.startswith(tag))
            ).all()
        )
        line = db.execute(
            select(purchase_lines).where(purchase_lines.c.id == line_id)
        ).one()
    assert len(records) == 5 and single in records
    assert set(records.values()) == {f"GC-{i:03d}" for i in range(n, n + 5)}
    assert line.item_id == purchase_result["item_id"]
    assert records[line.item_id] in line.decision_note


def test_empty_prefix_rollback_and_concurrent_first_use(admin, monkeypatch):
    # Use an unused namespace even when a previous run left test data behind.
    prefix = "T" + uuid4().hex[:10].upper()
    monkeypatch.setitem(
        catalog_io.DEPT_MAP, prefix, (prefix, catalog_io.DEPT_MAP["办公"][1])
    )
    cat = ok(admin.post("/api/categories", json={"name": prefix}))
    item = {"category_id": cat, "name": prefix, "spec": "A", "unit": "个"}
    first = f"{prefix}-001"
    assert preview(admin, category_id=cat) == first
    with (
        pytest.raises(RuntimeError, match="rollback"),
        catalog_io.item_write_transaction() as db,
    ):
        code = catalog_io.generate_next_item_code(db, category_id=cat)
        assert code == first
        db.execute(items.insert().values(**item, code=code, expiry_required=False))
        raise RuntimeError("rollback")
    assert preview(admin, category_id=cat) == first

    responses = concurrent_posts(
        admin, [("items", {"json": dict(item, name=prefix + str(i))}) for i in range(3)]
    )
    ids = [ok(response) for response in responses]
    with engine.connect() as db:
        codes = db.scalars(select(items.c.code).where(items.c.id.in_(ids))).all()
    assert sorted(codes) == [f"{prefix}-{i:03d}" for i in range(1, 4)]
