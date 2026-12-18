"""Load isolated, identifiable hotel examples only into the local development DB."""

import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from .db import (
    assignments,
    audit,
    balances,
    categories,
    deliveries,
    delivery_lines,
    departments,
    engine,
    entries,
    items,
    purchase_lines,
    purchase_settings,
    purchases,
    roles,
    shelves,
    users,
    warehouses,
)
from .security import derive

SAMPLE_SIG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3Tcm"
    "TQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEd"
    "b6fgZpVHEScet3QJbGVRFHHguKVDUHcVw8z4x8zXoYRRBWhdxCsDrRhMhgferoQjA6wUSrYHXb6EMwZVKZTs"
    "YylVxJkDqRDKLve/fQkjjhSUr/5yIUVJdlw87zxzb1PCOwtxx+eqlS+MjdOmxYsq4sh4bKAavR3ZytjhDNMN"
    "JShxl2zOxuVmki41fPQndJevfIStfc1+pFovSoqyR1Hgl1JyrwkhpIQSQQEBAAAAABL5AGMtyn49hSrEAAAAAElFTkSuQmCC"
)


def seed_deliveries_and_emails(db):
    demo_emails = {
        "hotel_store": "10086001@qq.com",
        "hotel_linen": "10086002@qq.com",
        "hotel_chef": "10086003@qq.com",
        "hotel_repair": "10086004@qq.com",
        "hotel_finance": "10086005@qq.com",
        "hotel_front": "10086006@qq.com",
        "hotel_catalog": "10086007@qq.com",
    }
    for uname, mail in demo_emails.items():
        u = db.execute(select(users).where(users.c.username == uname)).first()
        if u and not u.email:
            db.execute(users.update().where(users.c.id == u.id).values(email=mail))

    sup_user = db.execute(
        select(users).where(users.c.username == "hotel_supplier")
    ).first()
    if not sup_user:
        sup_role_id = db.scalar(
            select(roles.c.id).where(roles.c.name == "示例 · 供应商经办人")
        )
        if not sup_role_id:
            sup_role_id = db.execute(
                roles.insert().values(
                    name="示例 · 供应商经办人",
                    actions=["catalog", "deliver"],
                )
            ).lastrowid
        sup_dept_id = db.scalar(
            select(departments.c.id).where(departments.c.name == "示例 · 食品配送")
        )
        pw = secrets.token_urlsafe(15)
        salt = secrets.token_hex(16)
        sup_uid = db.execute(
            users.insert().values(
                name="示例 · 陆远",
                username="hotel_supplier",
                email="10086009@qq.com",
                department_id=sup_dept_id,
                role="member",
                password=salt + ":" + derive(pw, salt),
            )
        ).lastrowid
        db.execute(
            assignments.insert().values(
                user_id=sup_uid,
                role_id=sup_role_id,
                warehouse_id=None,
                shelf_id=None,
            )
        )
        file = Path(".local/宾馆演示账号.txt")
        line = f"陆远（供应商）   hotel_supplier   {pw}"
        if file.exists():
            with file.open("a") as out:
                out.write("\n" + line)
        else:
            with file.open("x") as out:
                file.chmod(0o600)
                out.write("仅限本地试用 · 姓名 / 登录账号 / 密码\n" + line)
        sup_user = db.execute(
            select(users).where(users.c.id == sup_uid)
        ).first()
        print("已新增供应商演示账号 hotel_supplier（密码见 .local/宾馆演示账号.txt）")

    if not db.scalar(select(deliveries.c.id).where(deliveries.c.document == "HOTEL-SH-001")):
        _seed_deliveries_only(db, sup_user)
    seed_purchases(db)


def _seed_deliveries_only(db, sup_user):

    items_by_code = {r.code: r for r in db.execute(select(items))}
    wh_fb = db.scalar(select(warehouses.c.id).where(warehouses.c.name == "示例 · 餐饮仓"))
    chef_id = db.scalar(select(users.c.id).where(users.c.username == "hotel_chef"))
    if not (wh_fb and chef_id and {"HOTEL-015", "HOTEL-017", "HOTEL-018", "HOTEL-019"} <= items_by_code.keys()):
        return

    c01_id = db.scalar(
        select(shelves.c.id).where(
            shelves.c.warehouse_id == wh_fb, shelves.c.name == "C01 早餐食品"
        )
    )
    c02_id = db.scalar(
        select(shelves.c.id).where(
            shelves.c.warehouse_id == wh_fb, shelves.c.name == "C02 酒水饮料"
        )
    )
    now_dt = datetime.now().replace(microsecond=0)
    sup_dept_id = sup_user.department_id

    # 1. 待验收送货单
    d1 = db.execute(
        deliveries.insert().values(
            document="HOTEL-SH-001",
            supplier_dept_id=sup_dept_id,
            supplier_name="示例 · 食品配送",
            supplier_user_id=sup_user.id,
            status="待验收",
            version=1,
            delivered_at=now_dt - timedelta(hours=2),
            note="早餐鲜奶与矿泉水补货，请冷链查收",
        )
    ).lastrowid
    db.execute(
        delivery_lines.insert(),
        [
            {
                "delivery_id": d1,
                "item_id": items_by_code["HOTEL-015"].id,
                "qty": Decimal("120"),
                "accepted_qty": Decimal("120"),
                "cost": Decimal("3.15"),
                "batch": "HOTEL-SUP-MILK",
                "expiry": date.today() + timedelta(days=20),
                "remark": "冷链 4℃ 配送",
            },
            {
                "delivery_id": d1,
                "item_id": items_by_code["HOTEL-018"].id,
                "qty": Decimal("240"),
                "accepted_qty": Decimal("240"),
                "cost": Decimal("1.08"),
                "batch": "HOTEL-SUP-WTR",
                "expiry": date.today() + timedelta(days=240),
                "remark": "",
            },
        ],
    )

    # 2. 待更正送货单
    d2 = db.execute(
        deliveries.insert().values(
            document="HOTEL-SH-002",
            supplier_dept_id=sup_dept_id,
            supplier_name="示例 · 食品配送",
            supplier_user_id=sup_user.id,
            status="待更正",
            version=1,
            delivered_at=now_dt - timedelta(days=1),
            note="1L 橙汁配送",
            reject_reason="实到 46 瓶（2 瓶压损渗漏），请供应商更正为 46 瓶后复验",
            inspector_id=chef_id,
            inspected_at=now_dt - timedelta(hours=18),
        )
    ).lastrowid
    db.execute(
        delivery_lines.insert().values(
            delivery_id=d2,
            item_id=items_by_code["HOTEL-019"].id,
            qty=Decimal("48"),
            accepted_qty=Decimal("46"),
            cost=Decimal("12.20"),
            batch="HOTEL-SUP-JUC",
            expiry=date.today() + timedelta(days=40),
            remark="2 瓶渗漏拒收",
        )
    )

    # 3. 待签字送货单（供方已签字，待库管签字自动入库）
    d3 = db.execute(
        deliveries.insert().values(
            document="HOTEL-SH-003",
            supplier_dept_id=sup_dept_id,
            supplier_name="示例 · 食品配送",
            supplier_user_id=sup_user.id,
            status="待签字",
            version=1,
            delivered_at=now_dt - timedelta(hours=5),
            note="宴会黄油与矿泉水急送",
            inspector_id=chef_id,
            inspected_at=now_dt - timedelta(hours=4),
            supplier_sign_user_id=sup_user.id,
            supplier_sign_name=sup_user.name or sup_user.username,
            supplier_signature=SAMPLE_SIG,
            supplier_signed_at=now_dt - timedelta(hours=3),
            supplier_sign_version=1,
        )
    ).lastrowid
    db.execute(
        delivery_lines.insert(),
        [
            {
                "delivery_id": d3,
                "item_id": items_by_code["HOTEL-017"].id,
                "qty": Decimal("100"),
                "accepted_qty": Decimal("100"),
                "cost": Decimal("0.92"),
                "batch": "HOTEL-SUP-BTR",
                "expiry": date.today() + timedelta(days=12),
                "warehouse_id": wh_fb,
                "shelf_id": c01_id,
                "remark": "验收合格",
            },
            {
                "delivery_id": d3,
                "item_id": items_by_code["HOTEL-018"].id,
                "qty": Decimal("120"),
                "accepted_qty": Decimal("120"),
                "cost": Decimal("1.08"),
                "batch": "HOTEL-SUP-WTR2",
                "expiry": date.today() + timedelta(days=250),
                "warehouse_id": wh_fb,
                "shelf_id": c02_id,
                "remark": "验收合格",
            },
        ],
    )
    print("已补充酒店送货交接测试数据（HOTEL-SH-001 ~ 003）")


def seed_purchases(db):
    if not db.scalar(select(purchase_settings.c.id)):
        db.execute(purchase_settings.insert().values(final_threshold=Decimal("2000.00")))

    role_upgrades = {
        "示例 · 库管员": {"purchase"},
        "示例 · 客房领班": {"purchase", "purchase_approve"},
        "示例 · 部门员工": {"purchase"},
        "示例 · 财务核算": {"catalog", "purchase_final"},
    }
    for rname, extra in role_upgrades.items():
        r = db.execute(select(roles).where(roles.c.name == rname)).first()
        if r and not extra <= set(r.actions or []):
            merged = list(dict.fromkeys([*(r.actions or []), *extra]))
            db.execute(roles.update().where(roles.c.id == r.id).values(actions=merged))

    mgr_role_id = db.scalar(select(roles.c.id).where(roles.c.name == "示例 · 部门主管"))
    if not mgr_role_id:
        mgr_role_id = db.execute(
            roles.insert().values(
                name="示例 · 部门主管",
                actions=["catalog", "warehouse", "balances", "entries", "purchase", "purchase_approve"],
            )
        ).lastrowid

    root_hotel_id = db.scalar(select(departments.c.id).where(departments.c.name == "示例 · 云栖宾馆"))
    mgr_user = db.execute(select(users).where(users.c.username == "hotel_manager")).first()
    if not mgr_user and root_hotel_id:
        pw = secrets.token_urlsafe(15)
        salt = secrets.token_hex(16)
        mgr_uid = db.execute(
            users.insert().values(
                name="示例 · 周主管",
                username="hotel_manager",
                email="10086012@qq.com",
                department_id=root_hotel_id,
                role="member",
                password=salt + ":" + derive(pw, salt),
            )
        ).lastrowid
        db.execute(
            assignments.insert().values(
                user_id=mgr_uid,
                role_id=mgr_role_id,
                warehouse_id=None,
                shelf_id=None,
            )
        )
        file = Path(".local/宾馆演示账号.txt")
        line = f"周主管（部门初审） hotel_manager   {pw}"
        if file.exists():
            with file.open("a") as out:
                out.write("\n" + line)
        else:
            with file.open("x") as out:
                file.chmod(0o600)
                out.write("仅限本地试用 · 姓名 / 登录账号 / 密码\n" + line)
        mgr_user = db.execute(select(users).where(users.c.id == mgr_uid)).first()

    existing_sg1 = db.scalar(select(purchases.c.id).where(purchases.c.document == "HOTEL-SG-001"))
    if existing_sg1:
        db.execute(
            purchase_lines.update()
            .where(
                purchase_lines.c.purchase_id == existing_sg1,
                purchase_lines.c.item_id.is_(None),
                purchase_lines.c.temp_name == "",
            )
            .values(
                temp_name="春节定制烫金迎宾卡",
                temp_spec="15×10cm 铜版纸",
                temp_unit="张",
            )
        )
        return

    items_by_code = {r.code: r for r in db.execute(select(items))}
    chef = db.execute(select(users).where(users.c.username == "hotel_chef")).first()
    linen = db.execute(select(users).where(users.c.username == "hotel_linen")).first()
    front = db.execute(select(users).where(users.c.username == "hotel_front")).first()
    food_dept_id = db.scalar(
        select(departments.c.id).where(departments.c.name == "示例 · 食品配送")
    )
    if not (chef and linen and front and mgr_user and {"HOTEL-010", "HOTEL-013", "HOTEL-015", "HOTEL-018"} <= items_by_code.keys()):
        return

    now_dt = datetime.now().replace(microsecond=0)
    sg1 = db.execute(
        purchases.insert().values(
            document="HOTEL-SG-001",
            requester_id=front.id,
            department_id=front.department_id,
            urgency="常规",
            needed_by=date.today() + timedelta(days=3),
            reason="前厅接待饮水与临时定制迎宾卡采购",
            status="待初审",
            version=1,
            threshold_snapshot=Decimal("2000.00"),
            created=now_dt - timedelta(hours=2),
        )
    ).lastrowid
    db.execute(
        purchase_lines.insert(),
        [
            {
                "purchase_id": sg1,
                "item_id": items_by_code["HOTEL-018"].id,
                "temp_name": "",
                "temp_spec": "",
                "temp_unit": "",
                "stock_decision": "stock",
                "requested_qty": Decimal("100"),
                "est_cost": Decimal("1.10"),
                "remark": "大堂吧备水",
            },
            {
                "purchase_id": sg1,
                "item_id": None,
                "temp_name": "春节定制烫金迎宾卡",
                "temp_spec": "15×10cm 铜版纸",
                "temp_unit": "张",
                "stock_decision": "pending",
                "requested_qty": Decimal("300"),
                "est_cost": Decimal("1.80"),
                "remark": "临时印刷品，待管理员决定是否建档入库",
            },
        ],
    )
    sg2 = db.execute(
        purchases.insert().values(
            document="HOTEL-SG-002",
            requester_id=linen.id,
            department_id=linen.department_id,
            urgency="紧急",
            needed_by=date.today() + timedelta(days=2),
            reason="节前满房预备：补充纯棉床单与浴巾（金额超 2000 元终审阈值）",
            status="待终审",
            version=1,
            threshold_snapshot=Decimal("2000.00"),
            first_approver_id=mgr_user.id,
            first_approved_at=now_dt - timedelta(hours=3),
            first_comment="房态紧张，情况属实，建议尽快终审",
            created=now_dt - timedelta(hours=5),
        )
    ).lastrowid
    db.execute(
        purchase_lines.insert(),
        [
            {
                "purchase_id": sg2,
                "item_id": items_by_code["HOTEL-010"].id,
                "stock_decision": "stock",
                "requested_qty": Decimal("30"),
                "approved_qty": Decimal("30"),
                "est_cost": Decimal("78.00"),
                "remark": "大床房布草补足",
            },
            {
                "purchase_id": sg2,
                "item_id": items_by_code["HOTEL-013"].id,
                "stock_decision": "stock",
                "requested_qty": Decimal("25"),
                "approved_qty": Decimal("25"),
                "est_cost": Decimal("46.80"),
                "remark": "",
            },
        ],
    )
    sg3 = db.execute(
        purchases.insert().values(
            document="HOTEL-SG-003",
            requester_id=chef.id,
            department_id=chef.department_id,
            urgency="常规",
            needed_by=date.today() + timedelta(days=1),
            reason="早餐牛奶补货（已批准并派发供应商，支持转送货或直接入库）",
            status="已批准",
            version=1,
            threshold_snapshot=Decimal("2000.00"),
            first_approver_id=mgr_user.id,
            first_approved_at=now_dt - timedelta(hours=6),
            first_comment="同意采购",
            fulfill_mode="supplier",
            supplier_dept_id=food_dept_id,
            supplier_name="示例 · 食品配送",
            created=now_dt - timedelta(hours=8),
        )
    ).lastrowid
    db.execute(
        purchase_lines.insert().values(
            purchase_id=sg3,
            item_id=items_by_code["HOTEL-015"].id,
            stock_decision="stock",
            requested_qty=Decimal("160"),
            approved_qty=Decimal("160"),
            est_cost=Decimal("3.20"),
            remark="请分批冷链配送",
        )
    )
    print("已补充酒店申购测试数据（HOTEL-SG-001 ~ 003）")


def seed(db):
    if engine.url.database != "jq_stock" or not engine.url.query.get("unix_socket"):
        raise RuntimeError("仅允许在本地开发库执行")
    if db.scalar(select(items.c.id).where(items.c.code == "HOTEL-001")):
        print("酒店样例已存在，检查补充送货与邮箱数据...")
        seed_deliveries_and_emails(db)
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
    seed_deliveries_and_emails(db)


if __name__ == "__main__":
    with engine.begin() as db:
        seed(db)
