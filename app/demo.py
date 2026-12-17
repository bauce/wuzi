"""Load isolated, identifiable hotel examples only into the local development DB."""

import secrets
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from .db import (
    assignments,
    audit,
    balances,
    categories,
    departments,
    engine,
    entries,
    items,
    roles,
    shelves,
    users,
    warehouses,
)
from .security import derive


def seed(db):
    if engine.url.database != "jq_stock" or not engine.url.query.get("unix_socket"):
        raise RuntimeError("仅允许在本地开发库执行")
    if db.scalar(select(items.c.id).where(items.c.code == "HOTEL-001")):
        print("酒店样例已存在，未重复导入")
        return

    def add(table, **values):
        return db.execute(table.insert().values(**values)).lastrowid

    actor = db.execute(select(users.c.id).where(users.c.role == "admin")).scalar_one()
    groups_by_name = {r.name: r.id for r in db.execute(select(departments))}
    root = add(
        departments, name="示例 · 云栖宾馆", parent_id=groups_by_name["酒店管理"]
    )
    for n, parent in [
        ("保洁部", "物业"),
        ("安保部", "物业"),
        ("食品配送", "供应商"),
        ("日用品供应", "供应商"),
    ]:
        add(departments, name="示例 · " + n, parent_id=groups_by_name[parent])
    depts = [
        add(
            departments,
            name="示例 · " + n,
            parent_id=groups_by_name["物业"] if n in ("仓储部", "工程部") else root,
        )
        for n in ["仓储部", "客房部", "餐饮部", "工程部", "财务部", "前厅部"]
    ]
    wh = []
    racks = {}
    for i, (name, labels) in enumerate(
        [
            ("中心总仓", ["A01 洗漱用品", "A02 纸品清洁", "A03 客房备品"]),
            ("客房布草仓", ["B01 床上用品", "B02 浴巾毛巾", "B03 客房补给"]),
            ("餐饮仓", ["C01 早餐食品", "C02 酒水饮料", "C03 餐厅耗材"]),
            ("工程仓", ["D01 电工材料", "D02 水暖五金"]),
        ]
    ):
        wid = add(warehouses, name="示例 · " + name)
        wh.append(wid)
        for label in labels:
            racks[label[:3]] = (wid, label, add(shelves, warehouse_id=wid, name=label))
    roleids = [
        add(roles, name="示例 · " + name, actions=actions.split())
        for name, actions in [
            (
                "库管员",
                "warehouse balances entries openings shelf_add shelf_edit receive issue count",
            ),
            ("只读查询", "warehouse balances entries"),
            ("财务核算", "balances entries amount cost"),
            ("档案维护", "catalog items categories"),
            ("客房领班", "warehouse balances apply approve"),
            ("部门员工", "balances apply"),
        ]
    ]
    accounts = []
    for i, (name, login, dep, rules) in enumerate(
        [
            ("林晓", "store", 0, [(0, 0, None), (1, 2, None)]),
            ("陈晨", "linen", 1, [(4, 1, None)]),
            ("方宁", "chef", 2, [(0, 2, None)]),
            ("周岩", "repair", 3, [(1, 3, None)]),
            ("吴静", "finance", 4, [(2, None, None)]),
            ("沈月", "front", 5, [(5, 0, None)]),
            ("张悦", "catalog", 0, [(3, None, None)]),
        ]
    ):
        pw = secrets.token_urlsafe(15)
        salt = secrets.token_hex(16)
        username = "hotel_" + login
        uid = add(
            users,
            name="示例 · " + name,
            username=username,
            department_id=depts[dep],
            role="member",
            password=salt + ":" + derive(pw, salt),
        )
        accounts.append(f"{name}   {username}   {pw}")
        for rid, wid, rack in rules:
            add(
                assignments,
                user_id=uid,
                role_id=roleids[rid],
                warehouse_id=wh[wid] if wid is not None else None,
                shelf_id=racks[rack][2] if rack else None,
            )
    top = db.execute(
        select(categories.c.id).where(categories.c.parent_id.is_(None))
    ).scalar_one()
    groups = {}
    lines = """客房用品/洗漱用品 A01,B03 一次性牙具 成人软毛 套 1200 1.20
客房用品/洗漱用品 A01,B03 洗发露 35ml 瓶 360 1.60
客房用品/洗漱用品 A01 沐浴露 35ml 瓶 480 1.55
客房用品/洗漱用品 A01 浴帽 独立包装 个 600 0.35
清洁用品/纸品 A02,B03 抽纸 150抽 盒 210 3.80
清洁用品/纸品 A02 卷纸 140g 卷 520 1.70
清洁用品/清洁剂 A02 玻璃清洁剂 5L 桶 18 42.50
客房用品/日用备品 A03,B03 防滑拖鞋 均码 双 760 2.45
客房用品/日用备品 A03 衣架 实木 个 90 8.90
布草/床品 B01 纯棉床单 2.4×2.8m 条 126 78
布草/床品 B01 枕套 48×74cm 个 330 16.50
布草/床品 B01 羽绒被芯 1.8m 床 42 258
布草/巾类 B02 浴巾 650g 条 188 46.80
布草/巾类 B02 面巾 120g 条 280 9.60
餐饮/食品 C01 纯牛奶 250ml 盒 216 3.20 21
餐饮/食品 C01 燕麦片 1kg 袋 35 25.80 96
餐饮/食品 C01 黄油 10g 份 320 0.95 6
餐饮/饮料 C02,B03 矿泉水 550ml 瓶 960 1.10 240
餐饮/饮料 C02 橙汁 1L 瓶 72 12.50 45
餐饮/耗材 C03 餐巾纸 100张 包 190 4.60
餐饮/耗材 C03 保鲜膜 45cm 卷 26 19.80
工程维修/电气 D01 LED灯泡 9W 只 65 13.60
工程维修/电气 D01 五孔插座 86型 个 38 23
工程维修/五金 D02 淋浴软管 1.5m 根 22 32
工程维修/五金 D02 门锁电池 AA 节 160 2.50"""
    for i, line in enumerate(lines.splitlines(), 1):
        path, locations, name, spec, unit, num, cost, *days = line.split()
        parent = top
        prefix = "默认分类"
        for part in path.split("/"):
            prefix += " / " + part
            if prefix not in groups:
                groups[prefix] = add(
                    categories, name=part, path=prefix, parent_id=parent
                )
            parent = groups[prefix]
        item = add(
            items,
            code=f"HOTEL-{i:03}",
            category_id=parent,
            name=name,
            spec=spec,
            unit=unit,
            expiry_required=bool(days),
        )
        for j, key in enumerate(locations.split(",")):
            w, location, _ = racks[key]
            qty = int(num) // (4 if j else 1)
            row = {
                "item_id": item,
                "warehouse_id": w,
                "location": location,
                "qty": qty,
                "amount": qty * Decimal(cost),
                "quality": "合格",
                "batch": f"HOTEL-B{i}" if days else "",
                "expiry": date.today() + timedelta(days=int(days[0])) if days else None,
            }
            add(balances, **row)
            add(
                entries,
                **row,
                user_id=actor,
                request_id=str(uuid4()),
                cost=Decimal(cost),
            )
    add(
        audit,
        actor=actor,
        action="demo.add",
        target="HOTEL",
        detail={"name": "云栖宾馆样例初始化"},
    )
    file = Path(".local/宾馆演示账号.txt")
    with file.open("x") as out:
        file.chmod(0o600)
        out.write("仅限本地试用 · 姓名 / 登录账号 / 密码\n" + "\n".join(accounts))


if __name__ == "__main__":
    with engine.begin() as db:
        seed(db)
