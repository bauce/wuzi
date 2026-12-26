import hashlib
import os
import secrets
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from . import (
    analytics as analytics_api,
    catalog_io,
    deliveries as deliveries_api,
    flows,
    issue_orders as issue_orders_api,
    notify as notify_api,
    purchases as purchases_api,
    stocktake as stocktake_api,
)
from .access import can, check, grants, log, need, read
from .db import (
    balances,
    categories,
    departments,
    engine,
    entries,
    items,
    purchase_settings,
    sessions,
    shelves,
    users,
    warehouses,
)
from .manage import register
from .security import derive

app = FastAPI(title="JQ 物资管理", docs_url=None, redoc_url=None, openapi_url=None)
Text = Annotated[str, Field(min_length=1, max_length=80)]


class Form(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Login(BaseModel):
    username: Text
    password: str = Field(max_length=256)


class Named(Form):
    name: Text


class Category(Named):
    parent_id: int | None = None


class ProductDetails(Form):
    brand: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=80)
    category_id: int | None = Field(default=None, gt=0)
    spec: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=16)
    list_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    discount_rate: Decimal | None = Field(default=None, gt=0, le=2)
    discount_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    dept_name: str | None = Field(default=None, max_length=80)
    safety_stock: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    stock_status: str | None = Field(default=None, max_length=16)
    note: str | None = Field(default=None, max_length=200)


class Item(Named, ProductDetails):
    code: str = Field(default="", max_length=80)
    category_id: int
    spec: Text
    unit: str = Field(min_length=1, max_length=16)
    expiry_required: bool = False
    list_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    discount_rate: Decimal = Field(default=Decimal("1"), gt=0, le=2)
    discount_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    dept_name: str = Field(default="", max_length=80)
    safety_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    stock_status: str = Field(default="正常", max_length=16)
    note: str = Field(default="", max_length=200)


class Opening(Form):
    request_id: UUID
    item_id: int
    warehouse_id: int
    location: Text = "默认库位"
    batch: str = Field(default="", max_length=80)
    expiry: date | None = None
    qty: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    cost: Decimal = Field(ge=0, max_digits=18, decimal_places=6)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def current(req: Request):
    with engine.connect() as db:
        row = (
            db.execute(
                select(
                    users.c.id,
                    users.c.username,
                    users.c.role,
                    users.c.name,
                    users.c.department_id,
                )
                .join(sessions)
                .where(
                    sessions.c.digest == digest(req.cookies.get("jq", "")),
                    sessions.c.expires > now(),
                    users.c.active,
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(401, "请重新登录")
        return {**row, "grants": grants(db, row)}


register(app, Annotated[dict, Depends(current)])
flows.register(app, Annotated[dict, Depends(current)])
catalog_io.register(app, Annotated[dict, Depends(current)])
deliveries_api.register(app, Annotated[dict, Depends(current)])
purchases_api.register(app, Annotated[dict, Depends(current)])
issue_orders_api.register(app, Annotated[dict, Depends(current)])
stocktake_api.register(app, Annotated[dict, Depends(current)])
analytics_api.register(app, Annotated[dict, Depends(current)])
notify_api.register(app, Annotated[dict, Depends(current)])


@app.exception_handler(IntegrityError)
async def conflict(req, exc):
    return JSONResponse({"detail": "记录重复或关联数据不存在，请刷新核对"}, 409)


@app.post("/api/login")
def login(form: Login, res: Response):
    with engine.begin() as db:
        user = db.execute(
            select(users).where(users.c.username == form.username)
        ).first()
        salt, key = user.password.split(":") if user else ("00" * 16, "")
        if (
            not secrets.compare_digest(derive(form.password, salt), key)
            or not user
            or not user.active
        ):
            raise HTTPException(401, "账号或密码错误")
        token = secrets.token_urlsafe(32)
        db.execute(sessions.delete().where(sessions.c.expires <= now()))
        db.execute(
            sessions.insert().values(
                user_id=user.id,
                digest=digest(token),
                expires=now() + timedelta(hours=8),
            )
        )
    res.set_cookie(
        "jq",
        token,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "true") == "true",
        samesite="strict",
        max_age=28800,
    )
    return {"ok": True}


@app.post("/api/logout")
def logout(req: Request, res: Response):
    with engine.begin() as db:
        db.execute(
            sessions.delete().where(
                sessions.c.digest == digest(req.cookies.get("jq", ""))
            )
        )
    res.delete_cookie("jq")
    return {"ok": True}


@app.post("/api/categories")
def category(form: Category, user: Annotated[dict, Depends(current)]):
    need(user, "categories")
    with engine.begin() as db:
        if "/" in form.name:
            raise HTTPException(422, "分类名称不能含 /")
        if form.parent_id is None:
            form.parent_id = db.execute(
                select(categories.c.id).where(categories.c.parent_id.is_(None))
            ).scalar_one()
        parent = db.scalar(
            select(categories.c.path).where(categories.c.id == form.parent_id)
        )
        if not parent:
            raise HTTPException(422, "上级分类不存在")
        path = parent + " / " + form.name
        if len(path) > 600:
            raise HTTPException(422, "分类路径过长")
        cid = db.execute(
            categories.insert().values(**form.model_dump(), path=path)
        ).lastrowid
        log(db, user, "categories.add", str(cid), {"name": form.name, "path": path})
        return cid


@app.post("/api/categories/{cat_id}")
def update_category(cat_id: int, form: Category, user: Annotated[dict, Depends(current)]):
    need(user, "categories")
    if "/" in form.name:
        raise HTTPException(422, "分类名称不能含 /")
    with engine.begin() as db:
        all_cats = {
            r.id: r
            for r in db.execute(select(categories).order_by(categories.c.id).with_for_update())
        }
        target = all_cats.get(cat_id)
        check(target is not None, "分类不存在", 404)
        check(target.parent_id is not None, "根分类不可修改或移动", 422)

        parent_id = form.parent_id
        if parent_id is None:
            parent_id = next(
                (c.id for c in all_cats.values() if c.parent_id is None), None
            )
        parent = all_cats.get(parent_id)
        check(parent is not None, "上级分类不存在", 422)

        # Collect subtree to guard against cycles and update all descendant paths
        children_map: dict[int | None, list] = {}
        for c in all_cats.values():
            children_map.setdefault(c.parent_id, []).append(c)
        subtree = []
        stack = [target]
        subtree_ids = set()
        while stack:
            cur = stack.pop()
            if cur.id in subtree_ids:
                continue
            subtree_ids.add(cur.id)
            subtree.append(cur)
            stack.extend(children_map.get(cur.id, []))

        check(parent_id not in subtree_ids, "不能将分类移入自身或下级分类中", 422)

        old_prefix = target.path
        new_prefix = parent.path + " / " + form.name
        check(len(new_prefix) <= 600, "分类路径过长", 422)
        conflict = any(
            c.path == new_prefix and c.id != target.id for c in all_cats.values()
        )
        check(not conflict, "同级下已存在同名分类", 409)

        db.execute(
            categories.update()
            .where(categories.c.id == target.id)
            .values(name=form.name, parent_id=parent_id, path=new_prefix)
        )
        for node in subtree:
            if node.id == target.id:
                continue
            suffix = node.path[len(old_prefix) :]
            updated_path = new_prefix + suffix
            check(len(updated_path) <= 600, "下级分类路径超出长度限制", 422)
            db.execute(
                categories.update()
                .where(categories.c.id == node.id)
                .values(path=updated_path)
            )
        log(
            db,
            user,
            "categories.edit",
            str(target.id),
            {"name": form.name, "path": new_prefix},
        )
        return {"id": target.id, "path": new_prefix}


@app.post("/api/categories/{cat_id}/delete")
def delete_category(cat_id: int, user: Annotated[dict, Depends(current)]):
    need(user, "categories")
    with engine.begin() as db:
        target = db.execute(
            select(categories).where(categories.c.id == cat_id).with_for_update()
        ).first()
        check(target is not None, "分类不存在", 404)
        check(target.parent_id is not None, "根分类不可删除", 422)
        has_child = db.scalar(
            select(categories.c.id)
            .where(categories.c.parent_id == cat_id)
            .limit(1)
        )
        check(not has_child, "该分类下仍有子分类，请先移除子分类", 409)
        has_item = db.scalar(
            select(items.c.id).where(items.c.category_id == cat_id).limit(1)
        )
        check(not has_item, "该分类下仍有关联物资，请先调整物资所属分类", 409)
        db.execute(categories.delete().where(categories.c.id == cat_id))
        log(db, user, "categories.delete", str(cat_id), {"name": target.name, "path": target.path})
        return {"ok": True}


@app.post("/api/warehouses")
def warehouse(form: Named, user: Annotated[dict, Depends(current)]):
    need(user, "warehouse_add")
    with engine.begin() as db:
        wid = db.execute(warehouses.insert().values(**form.model_dump())).lastrowid
        db.execute(shelves.insert().values(warehouse_id=wid, name="默认库位"))
        log(db, user, "warehouses.add", str(wid), form.model_dump())
        return wid


@app.post("/api/items")
def item(form: Item, user: Annotated[dict, Depends(current)]):
    need(user, "items")
    with catalog_io.item_write_transaction() as db:
        vals = form.model_dump()
        if not vals["code"]:
            vals["code"] = catalog_io.generate_next_item_code(
                db, category_id=form.category_id, dept_name=form.dept_name
            )
        return db.execute(items.insert().values(**vals)).lastrowid


@app.post("/api/items/{item_id}/details")
def update_details(
    item_id: int, form: ProductDetails, user: Annotated[dict, Depends(current)]
):
    need(user, "items")
    with engine.begin() as db:
        target = db.execute(
            select(items).where(items.c.id == item_id).with_for_update()
        ).first()
        check(target is not None, "物资不存在", 404)
        vals: dict = {"brand": form.brand, "model": form.model}
        if form.category_id is not None:
            cat_ok = db.scalar(
                select(categories.c.id).where(categories.c.id == form.category_id)
            )
            check(cat_ok is not None, "所属分类不存在", 422)
            vals["category_id"] = form.category_id
        for opt_k in ("spec", "unit", "list_price", "discount_rate", "discount_price", "dept_name", "safety_stock", "stock_status", "note"):
            v = getattr(form, opt_k, None)
            if v is not None:
                if opt_k == "stock_status" and v not in ("正常", "闲置", "损毁", "报废"):
                    continue
                vals[opt_k] = v
        db.execute(items.update().where(items.c.id == item_id).values(**vals))
        return {"id": item_id}


@app.post("/api/openings")
def opening(form: Opening, user: Annotated[dict, Depends(current)]):
    with engine.begin() as db:
        slot = db.execute(
            select(shelves)
            .where(
                shelves.c.warehouse_id == form.warehouse_id,
                shelves.c.name == form.location,
            )
            .with_for_update()
        ).first()
        check(slot is not None and slot.active, "无权使用该货架或货架已停用")
        need(user, "openings", form.warehouse_id, slot.id)
        form.location = slot.name
        # Serialize opening postings for this item, including competing first inserts.
        item = db.execute(
            select(items).where(items.c.id == form.item_id).with_for_update()
        ).first()
        if not item:
            raise HTTPException(422, "物资不存在")
        if item.expiry_required and not (form.batch and form.expiry):
            raise HTTPException(422, "该物资必须填写批号和到期日")
        if form.expiry and form.expiry < datetime.now(ZoneInfo("Asia/Shanghai")).date():
            raise HTTPException(422, "过期物资不能作为合格库存入账")
        amount = (form.qty * form.cost).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if amount >= 10**16:
            raise HTTPException(422, "金额超出范围")
        data = form.model_dump(exclude={"cost", "request_id"})
        data.update(quality="合格", amount=amount)
        result = db.execute(
            entries.insert().values(
                **data,
                occurred=flows.local_now(),
                cost=form.cost,
                request_id=str(form.request_id),
                user_id=user["id"],
            )
        )
        db.execute(balances.insert().values(**data))
        return {
            "id": result.lastrowid,
            **(
                {"amount": str(amount)}
                if can(user, "amount", form.warehouse_id, slot.id)
                else {}
            ),
        }


@app.get("/api/workspace")
def workspace(user: Annotated[dict, Depends(current)]):
    with engine.connect() as db:

        def rows(query):
            return [dict(r) for r in db.execute(query).mappings()]

        result, visible = read(db, user)
        result.update(user=user, items=[], categories=[])
        if any(
            set(g["actions"]) & {"issue", "apply", "approve", "issue_supervise"}
            for g in user["grants"]
        ):
            result["recipients"] = rows(
                select(users.c.id, users.c.name, users.c.username).where(users.c.active)
            )
        item_ids = set()
        for name, t in [("balances", balances), ("entries", entries)]:
            allowed = [
                sid for (wid, _), sid in visible.items() if can(user, name, wid, sid)
            ]
            query = (
                select(t, shelves.c.id.label("shelf_id"))
                .select_from(t.join(shelves))
                .where(shelves.c.id.in_(allowed))
            )
            if t is entries:
                query = query.add_columns(
                    users.c.username, users.c.name.label("operator")
                ).join_from(t, users)
            else:
                query = query.where(t.c.qty > 0)
            result[name] = rows(query.order_by(t.c.id.desc()))
            for r in result[name]:
                item_ids.add(r["item_id"])
                for k in ("request_id", "user_id"):
                    r.pop(k, None)
                for k in ("cost", "amount"):
                    if not can(user, k, r["warehouse_id"], r["shelf_id"]):
                        r.pop(k, None)
                for k in ("qty", "cost", "amount"):
                    if k in r:
                        r[k] = str(r[k])
        if can(user, "catalog") or any(
            set(g["actions"])
            & {
                "openings",
                "receive",
                "deliver",
                "purchase",
                "purchase_approve",
                "purchase_vice",
                "purchase_final",
                "apply",
                "approve",
                "issue_supervise",
                "count",
                "count_supervise",
                "adjust",
                "scrap_apply",
                "scrap_property",
                "scrap_verify",
                "scrap_vice",
                "scrap_director",
                "scrap_dispose",
                "export",
            }
            for g in user["grants"]
        ):
            result["items"] = rows(select(items).order_by(items.c.id.desc()))
            result["categories"] = rows(select(categories).order_by(categories.c.path))
        elif item_ids:
            result["items"] = rows(select(items).where(items.c.id.in_(item_ids)))
        for r in result["items"]:
            for k in ("list_price", "discount_rate", "discount_price", "safety_stock"):
                if k in r and r[k] is not None:
                    r[k] = str(r[k])
        if (
            can(user, "deliver")
            or any(
                set(g["actions"])
                & {"receive", "purchase", "purchase_approve", "purchase_vice", "purchase_final"}
                for g in user["grants"]
            )
        ):
            all_depts = rows(select(departments).where(departments.c.active))
            sup_root = next((d for d in all_depts if d["name"] == "供应商" and d["parent_id"] is None), None)
            if sup_root:
                sup_ids = {sup_root["id"]}
                changed = True
                while changed:
                    changed = False
                    for dep in all_depts:
                        if dep["parent_id"] in sup_ids and dep["id"] not in sup_ids:
                            sup_ids.add(dep["id"])
                            changed = True
                result["supplier_depts"] = [
                    d for d in all_depts if d["id"] in sup_ids and d["id"] != sup_root["id"]
                ]
            else:
                result["supplier_depts"] = []
        p_cfg = (
            db.execute(
                select(purchase_settings.c.final_threshold, purchase_settings.c.require_vice)
                .order_by(purchase_settings.c.id)
                .limit(1)
            )
            .first()
        )
        result["purchase_threshold"] = str(
            p_cfg.final_threshold if p_cfg is not None else Decimal("2000.00")
        )
        result["purchase_require_vice"] = (
            bool(p_cfg.require_vice) if p_cfg is not None else True
        )
        return result


MANUAL_PDF = Path(__file__).resolve().parent.parent / "docs" / "USER_MANUAL.pdf"


@app.get("/api/manual")
def get_manual(user: Annotated[dict, Depends(current)], download: bool = False):
    """Serve the PDF user manual to authenticated users."""
    if not MANUAL_PDF.is_file():
        raise HTTPException(404, "用户手册暂未生成")
    disposition = "attachment" if download else "inline"
    encoded = "JQ%E7%89%A9%E8%B5%84%E5%BA%93%E5%AD%98%E7%AE%A1%E7%90%86%E7%B3%BB%E7%BB%9F-%E7%94%A8%E6%88%B7%E4%BD%BF%E7%94%A8%E6%89%8B%E5%86%8C.pdf"
    return FileResponse(
        MANUAL_PDF,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'{disposition}; filename="JQ-User-Manual.pdf"; filename*=UTF-8\'\'{encoded}'
            ),
            "Cache-Control": "private, max-age=3600",
        },
    )


@app.get("/api/health")
def health():
    """Lightweight health check verifying database connectivity."""
    try:
        with engine.connect() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        return JSONResponse({"status": "error"}, 503)


DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@app.get("/sw.js")
def service_worker():
    sw = DIST_DIR / "sw.js"
    if not sw.is_file():
        raise HTTPException(404, "sw.js not found")
    return FileResponse(
        sw,
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Service-Worker-Allowed": "/",
        },
    )


@app.get("/manifest.webmanifest")
def web_manifest():
    mf = DIST_DIR / "manifest.webmanifest"
    if not mf.is_file():
        raise HTTPException(404, "manifest.webmanifest not found")
    return FileResponse(
        mf,
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


if os.path.isdir("frontend/dist"):
    app.mount("/", StaticFiles(directory="frontend/dist", html=True))
