"""A permission always travels with its assignment's warehouse and shelf."""

from fastapi import HTTPException
from sqlalchemy import select

from .db import assignments, audit, departments, roles, shelves, users, warehouses

GLOBAL = {
    "catalog": "查看物资档案及分类",
    "items": "新增物资及维护品牌型号",
    "categories": "新增分类",
    "warehouse_add": "新增库房",
    "departments": "查看部门",
    "department_edit": "维护部门",
    "people": "查看人员",
    "person_add": "新建人员",
    "person_edit": "编辑人员",
    "status": "启停账号",
    "reset": "重置密码",
    "roles": "查看角色",
    "role_edit": "维护角色",
    "grant": "分配角色与范围",
    "audit": "查看授权日志",
    "deliver": "供应商送货与签字",
    "mail_config": "配置通知邮箱",
    "purchase": "申购：发起与导入申购单",
    "purchase_approve": "申购：内设部门/物业负责人审批",
    "purchase_vice": "申购：中心分管内设部门负责人审核",
    "purchase_final": "申购：中心主要负责人审批",
    "apply": "领用：发起批量领用申请",
    "approve": "领用：领用审批",
    "issue_supervise": "领用：监督员监督确认",
    "count_supervise": "盘库：监盘人复核监督",
    "adjust": "盘库：审批盘盈亏并平账",
    "scrap_apply": "报废：发起处置申请单",
    "scrap_property": "报废：物业负责人核实意见",
    "scrap_verify": "报废：归口部门/财务资产部核验",
    "scrap_vice": "报废：中心分管领导审核",
    "scrap_director": "报废：中心主要领导审批",
    "scrap_dispose": "报废：处置结果记录与核销",
    "export": "数据分析与报表导出",
}
SCOPED = {
    "warehouse": "查看库房与货架",
    "warehouse_edit": "修改库房",
    "shelf_add": "新增货架",
    "shelf_edit": "维护货架",
    "balances": "查看库存",
    "entries": "查看物资流水",
    "amount": "查看金额",
    "cost": "查看单位成本",
    "openings": "录入期初",
    "receive": "入库与货架分配",
    "issue": "领用：库管登记与确认出库",
    "count": "盘库：盘点录入与导入导出",
    "transfer_out": "移库转出",
    "transfer_in": "移库转入",
}
ALL = GLOBAL | SCOPED
# Future workflow gates are separate from currently available operations.
FUTURE = {
    "reverse": "冲销",
}
ALL.update(FUTURE)
DEPENDENCIES = {
    "items": ["catalog"],
    "categories": ["catalog"],
    "department_edit": ["departments"],
    "person_add": ["people"],
    "person_edit": ["people"],
    "reset": ["people"],
    "status": ["people"],
    "grant": ["people", "roles"],
    "role_edit": ["roles"],
    "openings": ["balances"],
    "issue": ["balances"],
    "count": ["balances"],
    "transfer_out": ["balances"],
    "warehouse_edit": ["warehouse"],
    "shelf_add": ["warehouse"],
    "shelf_edit": ["warehouse"],
}


def check(condition, message="无此操作权限", code=403):
    if not condition:
        raise HTTPException(code, message)


def grants(db, user):
    if user["role"] == "admin":
        return [{"actions": list(ALL), "warehouse_id": None, "shelf_id": None}]
    if user["role"] == "viewer":
        return [
            {
                "actions": ["catalog", "warehouse", "balances", "entries"],
                "warehouse_id": None,
                "shelf_id": None,
            }
        ]
    return [
        dict(r)
        for r in db.execute(
            select(roles.c.actions, assignments.c.warehouse_id, assignments.c.shelf_id)
            .join(assignments)
            .where(assignments.c.user_id == user["id"], roles.c.active)
        ).mappings()
    ]


def can(user, action, w=None, s=None):
    return any(
        action in g["actions"]
        and (g["warehouse_id"] is None or g["warehouse_id"] == w)
        and (g["shelf_id"] is None or g["shelf_id"] == s)
        for g in user["grants"]
    )


def need(user, action, w=None, s=None):
    check(can(user, action, w, s))


def log(db, user, action, target, detail):
    db.execute(
        audit.insert().values(
            actor=user["id"], action=action, target=target, detail=detail
        )
    )


def read(db, user):
    def rows(query):
        return [dict(r) for r in db.execute(query).mappings()]

    result = {
        "dependencies": DEPENDENCIES,
        "groups": {
            "全单位操作": GLOBAL,
            "库房与货架": SCOPED,
            "后续业务（功能上线后生效）": FUTURE,
        },
    }
    if can(user, "people") or can(user, "departments"):
        result["departments"] = rows(select(departments))
    if can(user, "roles"):
        result["roles"] = rows(select(roles))
    if can(user, "people"):
        result["people"] = rows(
            select(
                users.c.id,
                users.c.name,
                users.c.username,
                users.c.email,
                users.c.role,
                users.c.department_id,
                users.c.active,
            )
        )
        if can(user, "grant"):
            result["assignments"] = rows(select(assignments))
    if can(user, "audit"):
        result["audit"] = rows(
            select(audit, users.c.username).join(users).order_by(audit.c.id.desc())
        )
    # Grant administrators need the location directory, never the inventory itself.
    directory = can(user, "grant")
    visible = {}
    result["shelves"] = []
    for r in rows(select(shelves)):
        w, s = r["warehouse_id"], r["id"]
        if directory or any(
            g["warehouse_id"] in (None, w)
            and g["shelf_id"] in (None, s)
            and set(g["actions"]) & (SCOPED.keys() | FUTURE.keys())
            for g in user["grants"]
        ):
            result["shelves"].append(r)
            visible[w, r["name"]] = s
    result["warehouses"] = rows(
        select(warehouses).where(warehouses.c.id.in_({k[0] for k in visible}))
    )
    return result, visible
