import re
import secrets
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .access import ALL, DEPENDENCIES, GLOBAL, can, check, log, need
from .db import (
    assignments,
    balances,
    departments,
    engine,
    roles,
    sessions,
    shelves,
    users,
    warehouses,
)
from .security import derive


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Text = Annotated[str, Field(min_length=1, max_length=80)]


class Record(Form):
    id: int | None = Field(default=None, gt=0)
    name: Text
    active: bool = True


class Department(Record):
    parent_id: int | None = None


class Role(Record):
    actions: list[str]


class Grant(Form):
    role_id: int
    warehouse_id: int | None = None
    shelf_id: int | None = None


QQ_EMAIL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}@qq\.com$")


class Person(Record):
    username: Text
    email: str = Field(default="", max_length=120)
    department_id: int | None = None
    password: str | None = Field(default=None, min_length=1, max_length=256)
    assignments: list[Grant] | None = None


class Shelf(Record):
    warehouse_id: int


class Rename(Form):
    id: int
    name: Text


def locked(db, t, i):
    row = db.execute(select(t).where(t.c.id == i).with_for_update()).first()
    check(row is not None, "记录不存在", 404)
    return row


def save(db, t, f, values=None):
    values = values if values is not None else f.model_dump(exclude={"id"})
    if f.id:
        db.execute(t.update().where(t.c.id == f.id).values(**values))
        return f.id
    return db.execute(t.insert().values(**values)).lastrowid


def department(db, u, f):
    need(u, "department_edit")
    tree = {r.id: r for r in db.execute(select(departments).with_for_update())}
    check(not f.id or f.id in tree, "部门不存在", 404)
    p = f.parent_id
    while p is not None:
        check(
            p in tree and p != f.id and tree[p].active,
            "上级部门无效、已停用或形成循环",
            422,
        )
        p = tree[p].parent_id
    if f.id and not f.active:
        check(
            not any(r.parent_id == f.id and r.active for r in tree.values())
            and not db.scalar(
                select(users.c.id).where(users.c.department_id == f.id, users.c.active)
            ),
            "请先移走在职人员和启用中的下级部门",
            409,
        )
    return save(db, departments, f)


def authority(u, actions, w=None, s=None):
    check(all(can(u, a, w, s) for a in actions), "不能管理超出本人授权范围的角色或账号")


def role(db, u, f):
    need(u, "role_edit")
    actions = set(f.actions)
    check(actions and actions <= ALL.keys(), "请选择有效权限", 422)
    if f.id:
        old = locked(db, roles, f.id)
        for g in db.execute(select(assignments).where(assignments.c.role_id == f.id)):
            check(g.user_id != u["id"], "不能修改本人持有的角色")
            authority(u, actions | set(old.actions), g.warehouse_id, g.shelf_id)
    # A role carrying global authority must never become a scoped assignment.
    if actions & GLOBAL.keys() and f.id:
        check(
            not db.scalar(
                select(assignments.c.id).where(
                    assignments.c.role_id == f.id,
                    assignments.c.warehouse_id.is_not(None),
                )
            ),
            "已有局部授权，不能加入全单位权限，请复制角色",
            409,
        )
    for a, required in DEPENDENCIES.items():
        if a in actions:
            check(
                set(required) <= actions,
                "请同时选择" + "、".join(ALL[r] for r in required),
                422,
            )
    if f.id and set(f.actions) & {"warehouse_edit", "shelf_add"}:
        check(
            not db.scalar(
                select(assignments.c.id).where(
                    assignments.c.role_id == f.id, assignments.c.shelf_id.is_not(None)
                )
            ),
            "已有货架授权，不能增加整仓操作",
            409,
        )
    return save(db, roles, f)


def person(db, u, f):
    need(u, "people")
    old = locked(db, users, f.id) if f.id else None
    check(not old or old.role != "admin", "内置管理员受保护")
    check(f.id != u["id"], "不能修改本人的权限或账号")
    if old and (f.password or f.assignments is not None or old.active != f.active):
        if old.role == "viewer":
            authority(u, ["catalog", "warehouse", "balances", "entries"])
        for g in db.execute(
            select(assignments, roles.c.actions)
            .join(roles)
            .where(assignments.c.user_id == f.id)
        ):
            authority(u, g.actions, g.warehouse_id, g.shelf_id)
    email = f.email.strip().lower()
    check(
        not email or bool(QQ_EMAIL_RE.match(email)),
        "电子邮箱仅支持 QQ 邮箱（以 @qq.com 结尾）",
        422,
    )
    if not old:
        need(u, "person_add")
        check(f.password, "请设置初始密码", 422)
    else:
        check(old.username == f.username, "登录账号不允许修改", 422)
        if (
            old.name != f.name
            or old.department_id != f.department_id
            or (old.email or "") != email
        ):
            need(u, "person_edit")
        if old.active != f.active:
            need(u, "status")
        if f.password:
            need(u, "reset")
    if f.department_id is not None:
        check(
            locked(db, departments, f.department_id).active or not f.active,
            "部门已停用",
            409,
        )
    values = f.model_dump(exclude={"id", "password", "assignments"})
    values["email"] = email
    if f.password:
        salt = secrets.token_hex(16)
        values["password"] = salt + ":" + derive(f.password, salt)
    if f.assignments is not None:
        need(u, "grant")
        if old and old.role == "viewer" and not f.assignments:
            check(False, "原只读账号请先明确选择替代角色，若需撤权可停用账号", 422)
    if not old or f.assignments is not None:
        values["role"] = "member"
    uid = save(db, users, f, values)
    if f.assignments is not None:
        db.execute(assignments.delete().where(assignments.c.user_id == uid))
        seen = set()
        for g in f.assignments:
            r = locked(db, roles, g.role_id)
            authority(u, r.actions, g.warehouse_id, g.shelf_id)
            check((g.role_id, g.warehouse_id, g.shelf_id) not in seen, "重复授权", 422)
            seen.add((g.role_id, g.warehouse_id, g.shelf_id))
            if g.warehouse_id is not None:
                locked(db, warehouses, g.warehouse_id)
                check(
                    not GLOBAL.keys() & set(r.actions),
                    "含全单位权限的角色只能全局授予",
                    422,
                )
            if g.shelf_id is not None:
                check(
                    locked(db, shelves, g.shelf_id).warehouse_id == g.warehouse_id
                    and not {"warehouse_edit", "shelf_add"} & set(r.actions),
                    "货架与库房或角色范围不匹配",
                    422,
                )
            db.execute(assignments.insert().values(user_id=uid, **g.model_dump()))
    if f.password or not f.active:
        db.execute(sessions.delete().where(sessions.c.user_id == uid))
    return uid


def shelf(db, u, f):
    if f.id:
        need(u, "shelf_edit", f.warehouse_id, f.id)
        r = locked(db, shelves, f.id)
        check(r.warehouse_id == f.warehouse_id)
        if not f.active or r.name != f.name:
            check(
                not db.scalar(
                    select(balances.c.id).where(
                        balances.c.warehouse_id == r.warehouse_id,
                        balances.c.location == r.name,
                    )
                ),
                "货架已有库存，不能改名或停用",
                409,
            )
    else:
        need(u, "shelf_add", f.warehouse_id)
    return save(db, shelves, f)


def rename(db, u, f):
    need(u, "warehouse_edit", f.id)
    locked(db, warehouses, f.id)
    return save(db, warehouses, f)


def register(app, dep):
    def endpoint(path, model, handler):
        @app.post("/api/manage/" + path)
        def update(form: model, user: dep):
            with engine.begin() as db:
                ident = handler(db, user, form)
                details = form.model_dump(exclude={"password"})
                if isinstance(form, Person) and form.password:
                    details["password_changed"] = True
                log(
                    db,
                    user,
                    path + (".edit" if form.id else ".add"),
                    str(ident),
                    details,
                )
                return ident

    for args in [
        ("departments", Department, department),
        ("roles", Role, role),
        ("people", Person, person),
        ("shelves", Shelf, shelf),
        ("warehouses", Rename, rename),
    ]:
        endpoint(*args)
