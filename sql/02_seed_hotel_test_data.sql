-- =============================================================================
-- JQ 物资库存管理系统 - 酒店物资管理全类型测试数据集 (MySQL 8.0 / 8.4)
-- 适用前提：已执行 sql/01_init_schema.sql 或 alembic upgrade head
--
-- 覆盖测试类型：
-- 1. 多级组织架构（3 级部门树 + 停用部门）
-- 2. 多种角色权限（全单位/局部库房/单货架/无金额成本/未来权限/停用角色）
-- 3. 11 个多类型账号（viewer 只读、多仓跨权限、单货架、停用账号、未授权账号等）
--    统一测试密码：HotelDemo@2026
-- 4. 5 个酒店库房 + 23 个货架（含默认库位、业务货架、停用空货架）
-- 5. 3 级物资分类树（6 大类 / 18 子类）
-- 6. 36 种酒店全类型物资（品牌/型号组合、效期/非效期、小数单位、高低单价、零库存新品）
-- 7. 全业务流水类型（期初、多行入库单、单行/多行领用单、跨仓/同架移库、清零库存、临期与过期批次）
-- 8. 授权审计日志（departments/roles/people/warehouses/shelves/demo）
-- =============================================================================
SET SESSION sql_mode = 'ONLY_FULL_GROUP_BY,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION';

SET NAMES utf8mb4;
SET TIME_ZONE = '+08:00';

START TRANSACTION;

-- -----------------------------------------------------------------------------
-- 0. 基础校验与前置节点定位（不依赖自增 ID，兼容任意初始化方式）
-- -----------------------------------------------------------------------------
INSERT IGNORE INTO categories (name, parent_id, path)
VALUES ('默认分类', NULL, '默认分类');

INSERT IGNORE INTO departments (name, parent_id, active) VALUES
    ('供应商', NULL, 1),
    ('物业', NULL, 1),
    ('酒店管理', NULL, 1);

INSERT IGNORE INTO users (username, password, role, name, department_id, active)
VALUES (
    'admin',
    '234fb52f870f540f162e5cdc2d8c15d0:e0ac861615d5aeccaf69ba0202d9db38284af2ec157ee1d6991804a1b89fa1efcc36b213885e000045883da33024d4ec151b6037aabdcef9cfa0d8b12f02215d',
    'admin',
    '系统管理员',
    NULL,
    1
);

SET @admin_id = (SELECT id FROM users WHERE role = 'admin' AND active = 1 ORDER BY id LIMIT 1);
SET @cat_root = (SELECT id FROM categories WHERE parent_id IS NULL LIMIT 1);
SET @dept_supplier = (SELECT id FROM departments WHERE name = '供应商' LIMIT 1);
SET @dept_property = (SELECT id FROM departments WHERE name = '物业' LIMIT 1);
SET @dept_hotel_root = (SELECT id FROM departments WHERE name = '酒店管理' LIMIT 1);

-- -----------------------------------------------------------------------------
-- 1. 多级部门结构（包含 3 级部门与停用部门）
-- -----------------------------------------------------------------------------
INSERT INTO departments (name, parent_id, active) VALUES
    ('云栖大酒店', @dept_hotel_root, 1);
SET @dept_hotel = LAST_INSERT_ID();

INSERT INTO departments (name, parent_id, active) VALUES
    ('前厅部', @dept_hotel, 1),
    ('客房部', @dept_hotel, 1),
    ('餐饮部', @dept_hotel, 1),
    ('财务部', @dept_hotel, 1),
    ('采购供应部', @dept_hotel, 1),
    ('筹建临时组（已撤销）', @dept_hotel, 0);

SET @dept_front = (SELECT id FROM departments WHERE name = '前厅部');
SET @dept_room = (SELECT id FROM departments WHERE name = '客房部');
SET @dept_fb = (SELECT id FROM departments WHERE name = '餐饮部');
SET @dept_finance = (SELECT id FROM departments WHERE name = '财务部');
SET @dept_purchase = (SELECT id FROM departments WHERE name = '采购供应部');

-- 三级子部门
INSERT INTO departments (name, parent_id, active) VALUES
    ('楼层房务组', @dept_room, 1),
    ('布草房', @dept_room, 1),
    ('中餐厅', @dept_fb, 1),
    ('西餐早餐厅', @dept_fb, 1),
    ('宴会厅', @dept_fb, 1);

SET @dept_linen = (SELECT id FROM departments WHERE name = '布草房');
SET @dept_chinese_fb = (SELECT id FROM departments WHERE name = '中餐厅');

-- 物业与供应商下属部门
INSERT INTO departments (name, parent_id, active) VALUES
    ('仓储部', @dept_property, 1),
    ('工程维修部', @dept_property, 1),
    ('保洁绿化部', @dept_property, 1),
    ('安保部', @dept_property, 1),
    ('洁雅日化供应', @dept_supplier, 1),
    ('鲜禾食品配送', @dept_supplier, 1),
    ('盛华布草纺织', @dept_supplier, 1),
    ('博特机电五金', @dept_supplier, 1);

SET @dept_storage = (SELECT id FROM departments WHERE name = '仓储部');
SET @dept_repair = (SELECT id FROM departments WHERE name = '工程维修部');
SET @dept_cleaning = (SELECT id FROM departments WHERE name = '保洁绿化部');
SET @dept_security = (SELECT id FROM departments WHERE name = '安保部');
SET @dept_sup_fresh = (SELECT id FROM departments WHERE name = '鲜禾食品配送');

-- -----------------------------------------------------------------------------
-- 2. 角色权限（严格匹配后端 DEPENDENCIES 与 GLOBAL/SCOPED 约束）
-- -----------------------------------------------------------------------------
INSERT INTO roles (name, actions, active) VALUES
    (
        '总仓管理员',
        JSON_ARRAY('warehouse', 'warehouse_edit', 'shelf_add', 'shelf_edit', 'balances', 'entries', 'amount', 'cost', 'openings', 'receive', 'issue', 'transfer_out', 'transfer_in', 'purchase', 'count', 'approve'),
        1
    ),
    (
        '分仓操作员',
        JSON_ARRAY('warehouse', 'shelf_add', 'shelf_edit', 'balances', 'entries', 'openings', 'receive', 'issue', 'transfer_out', 'transfer_in', 'purchase', 'count'),
        1
    ),
    (
        '货架专管员',
        JSON_ARRAY('warehouse', 'balances', 'entries', 'issue', 'transfer_in'),
        1
    ),
    (
        '财务核算员',
        JSON_ARRAY('catalog', 'warehouse', 'balances', 'entries', 'amount', 'cost', 'purchase_final', 'export'),
        1
    ),
    (
        '物资档案管理员',
        JSON_ARRAY('catalog', 'items', 'categories', 'warehouse_add', 'warehouse'),
        1
    ),
    (
        '部门领班',
        JSON_ARRAY('catalog', 'warehouse', 'balances', 'entries', 'purchase', 'purchase_approve', 'apply', 'approve'),
        1
    ),
    (
        '普通员工',
        JSON_ARRAY('catalog', 'balances', 'purchase', 'apply'),
        1
    ),
    (
        '人事与授权专员',
        JSON_ARRAY('departments', 'department_edit', 'people', 'person_add', 'person_edit', 'status', 'reset', 'roles', 'role_edit', 'grant', 'audit'),
        1
    ),
    (
        '旧版临时盘点员',
        JSON_ARRAY('warehouse', 'balances', 'count'),
        0
    ),
    (
        '供应商经办人',
        JSON_ARRAY('catalog', 'deliver'),
        1
    );

SET @role_chief_wh = (SELECT id FROM roles WHERE name = '总仓管理员');
SET @role_sub_wh = (SELECT id FROM roles WHERE name = '分仓操作员');
SET @role_shelf_mgr = (SELECT id FROM roles WHERE name = '货架专管员');
SET @role_finance = (SELECT id FROM roles WHERE name = '财务核算员');
SET @role_catalog = (SELECT id FROM roles WHERE name = '物资档案管理员');
SET @role_leader = (SELECT id FROM roles WHERE name = '部门领班');
SET @role_staff = (SELECT id FROM roles WHERE name = '普通员工');
SET @role_hr = (SELECT id FROM roles WHERE name = '人事与授权专员');
SET @role_supplier = (SELECT id FROM roles WHERE name = '供应商经办人');

-- -----------------------------------------------------------------------------
-- 3. 酒店库房与货架（5 个库房 / 23 个货架，含停用空货架）
-- -----------------------------------------------------------------------------
INSERT INTO warehouses (name) VALUES
    ('中心总仓'),
    ('客房布草仓'),
    ('餐饮冷链与干货仓'),
    ('工程维修仓'),
    ('保洁与洗衣分仓');

SET @wh_main = (SELECT id FROM warehouses WHERE name = '中心总仓');
SET @wh_linen = (SELECT id FROM warehouses WHERE name = '客房布草仓');
SET @wh_fb = (SELECT id FROM warehouses WHERE name = '餐饮冷链与干货仓');
SET @wh_eng = (SELECT id FROM warehouses WHERE name = '工程维修仓');
SET @wh_clean = (SELECT id FROM warehouses WHERE name = '保洁与洗衣分仓');

INSERT INTO shelves (warehouse_id, name, active) VALUES
    (@wh_main, '默认库位', 1),
    (@wh_main, 'A01 洗漱日化区', 1),
    (@wh_main, 'A02 纸品备品区', 1),
    (@wh_main, 'A03 客房备品', 1),
    (@wh_main, 'A04 前厅办公区', 1),
    (@wh_main, 'A99 暂存待检区', 0),
    (@wh_linen, '默认库位', 1),
    (@wh_linen, 'B01 床上布草架', 1),
    (@wh_linen, 'B02 卫浴巾类架', 1),
    (@wh_linen, 'B03 楼层补给区', 1),
    (@wh_fb, '默认库位', 1),
    (@wh_fb, 'C01 冷藏保鲜库', 1),
    (@wh_fb, 'C02 冷冻肉禽库', 1),
    (@wh_fb, 'C03 干货调味区', 1),
    (@wh_fb, 'C04 酒水饮料区', 1),
    (@wh_fb, 'C05 餐厅耗材区', 1),
    (@wh_eng, '默认库位', 1),
    (@wh_eng, 'D01 电工照明架', 1),
    (@wh_eng, 'D02 水暖五金架', 1),
    (@wh_eng, 'D03 暖通配件架', 1),
    (@wh_clean, '默认库位', 1),
    (@wh_clean, 'E01 清洁化料', 1),
    (@wh_clean, 'E02 保洁工具', 1);

SET @sh_main_a03 = (SELECT id FROM shelves WHERE warehouse_id = @wh_main AND name = 'A03 客房备品');
SET @sh_clean_e01 = (SELECT id FROM shelves WHERE warehouse_id = @wh_clean AND name = 'E01 清洁化料');

-- -----------------------------------------------------------------------------
-- 4. 测试人员与授权分配（11 个测试账号，密码均为 HotelDemo@2026）
-- -----------------------------------------------------------------------------
INSERT INTO users (username, password, role, name, email, department_id, active) VALUES
    ('hotel_viewer', '4f1c173f0c7da2f19f8b48ae58674dfd:0a4492c02d42904a39eaab44b7aa4a64b3a79cb08b989fb1bce755186d3256e88eba880e992128f08a7ac1bcd8f0da8e9c379b01a7bf20488d94aabaebc2a4e2', 'viewer', '周见（全库只读）', '10086011@qq.com', @dept_finance, 1),
    ('hotel_store', '31eedb2963f73681a535ce18e886c376:84a9a0e907f0d879c283fa340cee6a32b3f4c4584565a92a8dcc68eb05c6e120449ad66b93755ec0af7895a9079b223363f41073a4e347058c31602e82db9895', 'member', '林晓', '10086001@qq.com', @dept_storage, 1),
    ('hotel_linen', 'f4baf627fa1fe42b8d78fe30f47e38dd:5b28fc563ee62fc718ebf0ade0749fcc55ca19f4d59f854a4ab47e80a9eb723eca442b57fe8eb04854a79ebae41935b3f7cdb98ad7ae606a4eb0c529934a5a7b', 'member', '陈晨', '10086002@qq.com', @dept_linen, 1),
    ('hotel_chef', '5539c0880cf1d32d2854bf26c994f096:b9cbb5de3034f7428f876d67b1bddde1d813f051b31f9ed3eb9b3fc40130c7afa6d3aa200df69921d3aeadeb36883238ba0c14c7f4967fbedd15b13fac49802b', 'member', '方宁', '10086003@qq.com', @dept_chinese_fb, 1),
    ('hotel_repair', '85419f7d49cd8815cd87e371b186b568:8e701ab9fbe908febca73899722deba2e41a52b0087b1b88726c6727b7e6a5690975624dd18746ebc1ae34aeaa9add7a26410c5b70918f03bdca63b4de9deba2', 'member', '周岩', '10086004@qq.com', @dept_repair, 1),
    ('hotel_finance', '7df7c5975e9ffd4bc37052dc93c67a1a:f7c1a2e8c3ea3f7df8fb3ef34ceea4db12e4fce514b3a35eeeaa201a51db0813b671ab0e4df18b1edacb4cd711b9c9880c5c889a3ceeed4f2ed1400c4aded975', 'member', '吴静', '10086005@qq.com', @dept_finance, 1),
    ('hotel_catalog', 'a48d544f2a66304d7f09dedf0ab34580:7cd2c04f25968609dd52280598cab917580536710cf013073de42c147e277d65d2bf2f1ccdcf4db654975b16004f7b652364d3e0769f5f35f8b758ae07516cf2', 'member', '张悦', '10086007@qq.com', @dept_purchase, 1),
    ('hotel_front', 'e5386738b88856020a9a522bbc6a8988:a8a35116849b77a23b1a55ae8d3260800858e0f306a198ffb583fdb14f690ac0006c7ec15d374a1019e4777e34fc94992fdcc1b6a7ff752e8c1e9b5b2bdd26db', 'member', '沈月', '10086006@qq.com', @dept_front, 1),
    ('hotel_hr', '59370b1b72be419cc8834c15d0048442:ab1442bc3cb69c2277f226decdb1d9daeb1ff5cc5847ffb4c26230e5e7a5eba72f74ad7b1f017ea722998c40434b265a895c7c4c207a9d43a8a0362c26929352', 'member', '赵敏', '10086008@qq.com', @dept_hotel, 1),
    ('hotel_inactive', '53044c7353ac71428e0b11fc1b5261d1:40ef6e9b5328ce60ae50109b96a5088a844850f799ba1e8665545a43eeaf7373e2e33f1016cf780f3dc1ee455353c74a9165ee4ddc815e9b2328f3130dc97860', 'member', '李明（已离职）', '', @dept_cleaning, 0),
    ('hotel_unassigned', 'c67676ae5d25b8ee58d528ee89f81bf7:2c52fca9c457fef71a269bc28c398a793d02e46db6642b904cdd7f215fba9b5410ff0b74363a101801a8f5f7cc4904943cf275dd2bdc7810fd8e53987d8d1cc9', 'member', '王强（未授权）', '10086010@qq.com', @dept_security, 1),
    ('hotel_supplier', '3b6dbe55cafed9ebd884f52d74bdc4e4:d8ead4a5d3c2f9544c47d204adaed624febb6d0f08383efaf17209fcd4a2f233b0391c4d73d6265c8b1ef008575ad2d2f2dec7308f884d7b0009c91e0c053138', 'member', '陆远（鲜禾配送）', '10086009@qq.com', @dept_sup_fresh, 1);

SET @u_store = (SELECT id FROM users WHERE username = 'hotel_store');
SET @u_linen = (SELECT id FROM users WHERE username = 'hotel_linen');
SET @u_chef = (SELECT id FROM users WHERE username = 'hotel_chef');
SET @u_repair = (SELECT id FROM users WHERE username = 'hotel_repair');
SET @u_finance = (SELECT id FROM users WHERE username = 'hotel_finance');
SET @u_catalog = (SELECT id FROM users WHERE username = 'hotel_catalog');
SET @u_front = (SELECT id FROM users WHERE username = 'hotel_front');
SET @u_hr = (SELECT id FROM users WHERE username = 'hotel_hr');
SET @u_inactive = (SELECT id FROM users WHERE username = 'hotel_inactive');
SET @u_supplier = (SELECT id FROM users WHERE username = 'hotel_supplier');

INSERT INTO assignments (user_id, role_id, warehouse_id, shelf_id) VALUES
    -- 林晓：总仓有全部+金额权限，布草仓/餐饮仓为分仓操作员（无金额成本），支持跨仓调拨
    (@u_store, @role_chief_wh, @wh_main, NULL),
    (@u_store, @role_sub_wh, @wh_linen, NULL),
    (@u_store, @role_sub_wh, @wh_fb, NULL),
    -- 陈晨：客房布草仓分仓操作员 + 部门领班
    (@u_linen, @role_sub_wh, @wh_linen, NULL),
    (@u_linen, @role_leader, @wh_linen, NULL),
    -- 方宁：餐饮冷链与干货仓分仓操作员
    (@u_chef, @role_sub_wh, @wh_fb, NULL),
    -- 周岩：工程维修仓全仓操作 + 保洁分仓指定单个货架专管
    (@u_repair, @role_sub_wh, @wh_eng, NULL),
    (@u_repair, @role_shelf_mgr, @wh_clean, @sh_clean_e01),
    -- 吴静：全单位财务核算（只读+金额/成本）
    (@u_finance, @role_finance, NULL, NULL),
    -- 张悦：全单位物资档案维护
    (@u_catalog, @role_catalog, NULL, NULL),
    -- 沈月：中心总仓普通员工 + A03 客房备品货架专管
    (@u_front, @role_staff, @wh_main, NULL),
    (@u_front, @role_shelf_mgr, @wh_main, @sh_main_a03),
    -- 赵敏：全单位人事与授权管理
    (@u_hr, @role_hr, NULL, NULL),
    -- 李明（停用账号）：保留历史授权记录用于状态验证
    (@u_inactive, @role_staff, @wh_clean, NULL),
    -- 陆远：鲜禾食品配送供应商经办人（全单位目录查看+送货签字）
    (@u_supplier, @role_supplier, NULL, NULL);

-- -----------------------------------------------------------------------------
-- 5. 三级物资分类树（6 大类 / 18 二级子类）
-- -----------------------------------------------------------------------------
INSERT INTO categories (name, parent_id, path) VALUES
    ('客房客用品', @cat_root, '默认分类 / 客房客用品'),
    ('布草织品', @cat_root, '默认分类 / 布草织品'),
    ('清洁与化料', @cat_root, '默认分类 / 清洁与化料'),
    ('餐饮食品与酒水', @cat_root, '默认分类 / 餐饮食品与酒水'),
    ('工程维修材料', @cat_root, '默认分类 / 工程维修材料'),
    ('办公与前厅耗材', @cat_root, '默认分类 / 办公与前厅耗材');

SET @cat_guest = (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品');
SET @cat_linen = (SELECT id FROM categories WHERE path = '默认分类 / 布草织品');
SET @cat_clean = (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料');
SET @cat_fb = (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水');
SET @cat_eng = (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料');
SET @cat_office = (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材');

INSERT INTO categories (name, parent_id, path) VALUES
    ('洗漱用品', @cat_guest, '默认分类 / 客房客用品 / 洗漱用品'),
    ('客用备品', @cat_guest, '默认分类 / 客房客用品 / 客用备品'),
    ('纸品消耗', @cat_guest, '默认分类 / 客房客用品 / 纸品消耗'),
    ('床上布草', @cat_linen, '默认分类 / 布草织品 / 床上布草'),
    ('卫浴巾类', @cat_linen, '默认分类 / 布草织品 / 卫浴巾类'),
    ('餐饮布草', @cat_linen, '默认分类 / 布草织品 / 餐饮布草'),
    ('客房清洁剂', @cat_clean, '默认分类 / 清洁与化料 / 客房清洁剂'),
    ('洗衣房化料', @cat_clean, '默认分类 / 清洁与化料 / 洗衣房化料'),
    ('清洁工具', @cat_clean, '默认分类 / 清洁与化料 / 清洁工具'),
    ('乳品烘焙', @cat_fb, '默认分类 / 餐饮食品与酒水 / 乳品烘焙'),
    ('生鲜肉禽', @cat_fb, '默认分类 / 餐饮食品与酒水 / 生鲜肉禽'),
    ('酒水饮料', @cat_fb, '默认分类 / 餐饮食品与酒水 / 酒水饮料'),
    ('调味干货', @cat_fb, '默认分类 / 餐饮食品与酒水 / 调味干货'),
    ('餐厅耗材', @cat_fb, '默认分类 / 餐饮食品与酒水 / 餐厅耗材'),
    ('照明电气', @cat_eng, '默认分类 / 工程维修材料 / 照明电气'),
    ('水暖五金', @cat_eng, '默认分类 / 工程维修材料 / 水暖五金'),
    ('暖通空调', @cat_eng, '默认分类 / 工程维修材料 / 暖通空调'),
    ('前厅用品', @cat_office, '默认分类 / 办公与前厅耗材 / 前厅用品'),
    ('行政办公', @cat_office, '默认分类 / 办公与前厅耗材 / 行政办公');

-- -----------------------------------------------------------------------------
-- 6. 36 种酒店全类型物资档案（含品牌/型号/无品牌通用品/效期/零库存新品）
-- -----------------------------------------------------------------------------
INSERT INTO items (code, name, spec, brand, model, unit, category_id, expiry_required) VALUES
    ('HT-001', '一次性牙具（成人软毛）', '竹炭双支装', '洁雅', 'JY-T02', '套', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品'), 0),
    ('HT-002', '植物精油洗发露', '35ml/瓶', '欧舒丹', 'OC-35S', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品'), 1),
    ('HT-003', '植物精油沐浴露', '35ml/瓶', '欧舒丹', 'OC-35B', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品'), 1),
    ('HT-004', '独立包装浴帽', '加厚PE透明', '', '', '个', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品'), 0),
    ('HT-005', '加厚防滑宾馆拖鞋', '均码 6mm鞋底', '舒履', 'SL-06', '双', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 客用备品'), 0),
    ('HT-006', '实木防盗衣架', '44cm 带裤夹', '雅居', '', '个', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 客用备品'), 0),
    ('HT-007', '客房盒装抽纸', '150抽×2层', '维达', 'V4015', '盒', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 纸品消耗'), 0),
    ('HT-008', '卫浴无芯卷纸', '140g/卷', '维达', 'V2140', '卷', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 纸品消耗'), 0),
    ('HT-009', '80支贡缎纯棉床单', '2.4×2.8m 白色', '康乃馨', 'CNX-80S', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草'), 0),
    ('HT-010', '80支纯棉枕套', '48×74cm 白色', '康乃馨', 'CNX-80P', '个', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草'), 0),
    ('HT-011', '95白鹅绒被芯', '2.2×2.4m 1200g', '康乃馨', 'CNX-D95', '床', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草'), 0),
    ('HT-012', '酒店加厚浴巾', '70×140cm 650g', '康乃馨', 'CNX-B650', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 卫浴巾类'), 0),
    ('HT-013', '酒店纯棉面巾', '35×75cm 120g', '康乃馨', 'CNX-F120', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 卫浴巾类'), 0),
    ('HT-014', '宴会提花圆台布', '直径3.2m 香槟金', '盛华', 'SH-TB32', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 餐饮布草'), 0),
    ('HT-015', '中性全能玻璃清洁剂', '5L/桶', '庄臣', 'SCJ-G5', '桶', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 客房清洁剂'), 1),
    ('HT-016', '浓缩强力主洗液', '20L散装原液', '艺康', 'EC-L20', 'L', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 洗衣房化料'), 1),
    ('HT-017', '织物柔顺消毒液', '20L/桶', '艺康', 'EC-S20', '桶', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 洗衣房化料'), 1),
    ('HT-018', '超细纤维保洁抹布', '40×40cm 四色分区', '', '', '条', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 清洁工具'), 0),
    ('HT-019', '静音双桶榨水车', '36L 工程塑料', '白云', 'BY-036', '台', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 清洁工具'), 0),
    ('HT-020', '巴氏杀菌全脂纯牛奶', '250ml/盒', '光明', 'GM-250', '盒', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 乳品烘焙'), 1),
    ('HT-021', '进口无盐黄油块', '250g/块', '安佳', 'ANC-250', '块', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 乳品烘焙'), 1),
    ('HT-022', '澳洲谷饲牛腩块', '散称冷冻修清', '牧场直供', '', 'kg', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 生鲜肉禽'), 1),
    ('HT-023', '饮用天然矿泉水', '550ml/瓶', '农夫山泉', 'NFSQ-550', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料'), 1),
    ('HT-024', '100%冷榨橙汁', '1L/盒', '汇源', 'HY-1000', '盒', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料'), 1),
    ('HT-025', '精品干红葡萄酒', '750ml/瓶', '长城', 'GW-CAB750', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料'), 1),
    ('HT-026', '东北五常长粒香米', '25kg/袋', '福临门', 'FLM-25', '袋', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 调味干货'), 1),
    ('HT-027', '一级压榨花生油', '5L/桶', '鲁花', 'LH-5L', '桶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 调味干货'), 1),
    ('HT-028', '餐厅三折餐巾纸', '100张/包', '清风', 'QF-100', '包', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 餐厅耗材'), 0),
    ('HT-029', '食品级商用保鲜膜', '45cm×300m', '妙洁', 'MJ-45300', '卷', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 餐厅耗材'), 0),
    ('HT-030', '暖白光LED筒灯', '9W 开孔75mm', '飞利浦', 'PH-DL9W', '只', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 照明电气'), 0),
    ('HT-031', '酒店专用五孔插座', '86型 带USB快充', '公牛', 'GN-G18', '个', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 照明电气'), 0),
    ('HT-032', '304不锈钢淋浴软管', '1.5m 防爆编织', '九牧', 'JOM-150', '根', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 水暖五金'), 0),
    ('HT-033', '电子门锁碱性电池', 'AA 5号高能', '南孚', 'NF-AA', '节', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 水暖五金'), 0),
    ('HT-034', '中央空调风机盘管滤网', '600×300mm 铝合金', '格力', 'GL-F63', '片', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 暖通空调'), 0),
    ('HT-035', '定制RFID房卡套', '烫金双卡位', '', '', '张', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 前厅用品'), 0),
    ('HT-036', '智能门锁备用主板', '通用M1协议（新品未入库）', '海康', 'HK-MB02', '块', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 行政办公'), 0);

-- -----------------------------------------------------------------------------
-- 7. 物资流水明细（涵盖：期初 / 入库 / 领用 / 移出 / 移入，使用相对当前日期）
-- -----------------------------------------------------------------------------

-- 7.1 期初建账（包含多仓、小数数量、高单价、临期批次、已过期批次）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 1200.0000, 1440.00, '10000000-0000-4000-8000-000000000001', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_main, 'A01 洗漱日化区', 'LOT-SH-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 365 DAY), 360.0000, 576.00, '10000000-0000-4000-8000-000000000002', @u_store, 1.600000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_linen, 'B03 楼层补给区', 'LOT-SH-2610', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 90.0000, 144.00, '10000000-0000-4000-8000-000000000003', @u_linen, 1.600000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-003'), @wh_main, 'A01 洗漱日化区', 'LOT-BW-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 320 DAY), 480.0000, 744.00, '10000000-0000-4000-8000-000000000004', @u_store, 1.550000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, '默认库位', '', '合格', NULL, 100.0000, 35.00, '10000000-0000-4000-8000-000000000005', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 600.0000, 210.00, '10000000-0000-4000-8000-000000000006', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-005'), @wh_main, 'A03 客房备品', '', '合格', NULL, 760.0000, 1862.00, '10000000-0000-4000-8000-000000000007', @u_store, 2.450000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-006'), @wh_main, 'A03 客房备品', '', '合格', NULL, 90.0000, 801.00, '10000000-0000-4000-8000-000000000008', @u_store, 8.900000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 210.0000, 798.00, '10000000-0000-4000-8000-000000000009', @u_store, 3.800000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-008'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 520.0000, 884.00, '10000000-0000-4000-8000-000000000010', @u_store, 1.700000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-009'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 126.0000, 9828.00, '10000000-0000-4000-8000-000000000011', @u_linen, 78.000000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-010'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 330.0000, 5445.00, '10000000-0000-4000-8000-000000000012', @u_linen, 16.500000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-011'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 24.0000, 16320.00, '10000000-0000-4000-8000-000000000013', @u_linen, 680.000000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-012'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 188.0000, 8798.40, '10000000-0000-4000-8000-000000000014', @u_linen, 46.800000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-013'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 280.0000, 2688.00, '10000000-0000-4000-8000-000000000015', @u_linen, 9.600000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 17 DAY), (SELECT id FROM items WHERE code = 'HT-014'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 30.0000, 3600.00, '10000000-0000-4000-8000-000000000016', @u_linen, 120.000000, DATE_SUB(NOW(), INTERVAL 17 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-015'), @wh_clean, 'E01 清洁化料', 'LOT-CLN-2610', '合格', DATE_ADD(CURDATE(), INTERVAL 270 DAY), 18.0000, 765.00, '10000000-0000-4000-8000-000000000017', @admin_id, 42.500000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-016'), @wh_clean, 'E01 清洁化料', 'LOT-LND-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), 125.5000, 3514.00, '10000000-0000-4000-8000-000000000018', @admin_id, 28.000000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-017'), @wh_clean, 'E01 清洁化料', 'LOT-SOF-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 290 DAY), 12.0000, 2640.00, '10000000-0000-4000-8000-000000000019', @admin_id, 220.000000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-018'), @wh_clean, 'E02 保洁工具', '', '合格', NULL, 240.0000, 840.00, '10000000-0000-4000-8000-000000000020', @admin_id, 3.500000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-019'), @wh_clean, 'E02 保洁工具', '', '合格', NULL, 6.0000, 2880.00, '10000000-0000-4000-8000-000000000021', @admin_id, 480.000000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    -- 临期牛奶批次（5 天后到期）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-020'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-MILK-NEAR', '合格', DATE_ADD(CURDATE(), INTERVAL 5 DAY), 48.0000, 153.60, '10000000-0000-4000-8000-000000000022', @u_chef, 3.200000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    -- 已过期黄油批次（10 天前到期，用于测试过期拦截）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-021'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-EXPIRED-01', '合格', DATE_SUB(CURDATE(), INTERVAL 10 DAY), 8.0000, 148.00, '10000000-0000-4000-8000-000000000023', @u_chef, 18.500000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-021'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-BTR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 90 DAY), 32.0000, 576.00, '10000000-0000-4000-8000-000000000024', @u_chef, 18.000000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-022'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-BEEF-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 150 DAY), 45.0000, 3060.00, '10000000-0000-4000-8000-000000000025', @u_chef, 68.000000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_main, 'A02 纸品备品区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), 960.0000, 1056.00, '10000000-0000-4000-8000-000000000026', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-024'), @wh_fb, 'C04 酒水饮料区', 'LOT-JUC-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 45 DAY), 72.0000, 900.00, '10000000-0000-4000-8000-000000000027', @u_chef, 12.500000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-025'), @wh_fb, 'C04 酒水饮料区', 'LOT-WIN-2024', '合格', DATE_ADD(CURDATE(), INTERVAL 720 DAY), 36.0000, 6048.00, '10000000-0000-4000-8000-000000000028', @u_chef, 168.000000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-027'), @wh_fb, 'C03 干货调味区', 'LOT-OIL-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 360 DAY), 16.0000, 1792.00, '10000000-0000-4000-8000-000000000029', @u_chef, 112.000000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-028'), @wh_fb, 'C05 餐厅耗材区', '', '合格', NULL, 190.0000, 874.00, '10000000-0000-4000-8000-000000000030', @u_chef, 4.600000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 15 DAY), (SELECT id FROM items WHERE code = 'HT-029'), @wh_fb, 'C05 餐厅耗材区', '', '合格', NULL, 26.0000, 514.80, '10000000-0000-4000-8000-000000000031', @u_chef, 19.800000, DATE_SUB(NOW(), INTERVAL 15 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-030'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 65.0000, 884.00, '10000000-0000-4000-8000-000000000032', @u_repair, 13.600000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-031'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 38.0000, 874.00, '10000000-0000-4000-8000-000000000033', @u_repair, 23.000000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-032'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 22.0000, 704.00, '10000000-0000-4000-8000-000000000034', @u_repair, 32.000000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-033'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 160.0000, 400.00, '10000000-0000-4000-8000-000000000035', @u_repair, 2.500000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, '默认库位', '', '合格', NULL, 20.0000, 900.00, '10000000-0000-4000-8000-000000000036', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-035'), @wh_main, 'A04 前厅办公区', '', '合格', NULL, 1500.0000, 1200.00, '10000000-0000-4000-8000-000000000037', @u_store, 0.800000, DATE_SUB(NOW(), INTERVAL 14 DAY));

-- 7.2 领用出库单（含全额领空记录、多行领用单、小数重量领用）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 将中心总仓默认库位的浴帽全部领空（100 -> 0）
    ('领用', 'LY-202612010001', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 12 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, '默认库位', '', '合格', NULL, -100.0000, -35.00, '20000000-0000-4000-8000-000000000001', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 12 DAY)),
    -- 多行合并领用单（布草房领用床单+浴巾）
    ('领用', 'LY-202612050002', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 8 DAY), (SELECT id FROM items WHERE code = 'HT-009'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, -12.0000, -936.00, '20000000-0000-4000-8000-000000000002', @u_linen, 78.000000, DATE_SUB(NOW(), INTERVAL 8 DAY)),
    ('领用', 'LY-202612050002', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 8 DAY), (SELECT id FROM items WHERE code = 'HT-012'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, -20.0000, -936.00, '20000000-0000-4000-8000-000000000003', @u_linen, 46.800000, DATE_SUB(NOW(), INTERVAL 8 DAY)),
    -- 小数数量领用（牛腩领用 6.5 kg）
    ('领用', 'LY-202612100003', '方宁 (hotel_chef)', DATE_SUB(NOW(), INTERVAL 3 DAY), (SELECT id FROM items WHERE code = 'HT-022'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-BEEF-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 150 DAY), -6.5000, -442.00, '20000000-0000-4000-8000-000000000004', @u_chef, 68.000000, DATE_SUB(NOW(), INTERVAL 3 DAY));

-- 7.3 移库 / 移架单（成对移出与移入：跨仓调拨 + 跨仓带效期调拨 + 同仓移架）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 跨仓移库 1：中心总仓 A01 -> 客房布草仓 B03（一次性牙具 300 套）
    ('移出', 'YK-202612030001', NULL, DATE_SUB(NOW(), INTERVAL 10 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, -300.0000, -360.00, '30000000-0000-4000-8000-000000000001', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 10 DAY)),
    ('移入', 'YK-202612030001', NULL, DATE_SUB(NOW(), INTERVAL 10 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_linen, 'B03 楼层补给区', '', '合格', NULL, 300.0000, 360.00, '30000000-0000-4000-8000-000000000002', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 10 DAY)),
    -- 跨仓带效期移库 2：中心总仓 A02 -> 客房布草仓 B03（矿泉水 240 瓶）
    ('移出', 'YK-202612060002', NULL, DATE_SUB(NOW(), INTERVAL 7 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_main, 'A02 纸品备品区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), -240.0000, -264.00, '30000000-0000-4000-8000-000000000003', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 7 DAY)),
    ('移入', 'YK-202612060002', NULL, DATE_SUB(NOW(), INTERVAL 7 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_linen, 'B03 楼层补给区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), 240.0000, 264.00, '30000000-0000-4000-8000-000000000004', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 7 DAY)),
    -- 同仓移架 3：工程维修仓 默认库位 -> D03 暖通配件架（空调滤网 15 片）
    ('移出', 'YK-202612080003', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, '默认库位', '', '合格', NULL, -15.0000, -675.00, '30000000-0000-4000-8000-000000000005', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    ('移入', 'YK-202612080003', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, 'D03 暖通配件架', '', '合格', NULL, 15.0000, 675.00, '30000000-0000-4000-8000-000000000006', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 5 DAY));

-- 7.4 采购入库单（3 张多行入库单）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 入库单 1：中心总仓客用品补货（新单价加权）
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 4 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 400.0000, 460.00, '40000000-0000-4000-8000-000000000001', @u_store, 1.150000, DATE_SUB(NOW(), INTERVAL 4 DAY)),
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 4 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_main, 'A01 洗漱日化区', 'LOT-SH-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 365 DAY), 200.0000, 320.00, '40000000-0000-4000-8000-000000000002', @u_store, 1.600000, DATE_SUB(NOW(), INTERVAL 4 DAY)),
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 4 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 120.0000, 450.00, '40000000-0000-4000-8000-000000000003', @u_store, 3.750000, DATE_SUB(NOW(), INTERVAL 4 DAY)),
    -- 入库单 2：餐饮冷链与干货仓多批次到货
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 2 DAY), (SELECT id FROM items WHERE code = 'HT-020'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-MILK-NEW', '合格', DATE_ADD(CURDATE(), INTERVAL 25 DAY), 240.0000, 744.00, '40000000-0000-4000-8000-000000000004', @u_chef, 3.100000, DATE_SUB(NOW(), INTERVAL 2 DAY)),
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 2 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_fb, 'C04 酒水饮料区', 'LOT-WTR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), 480.0000, 504.00, '40000000-0000-4000-8000-000000000005', @u_chef, 1.050000, DATE_SUB(NOW(), INTERVAL 2 DAY)),
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 2 DAY), (SELECT id FROM items WHERE code = 'HT-026'), @wh_fb, 'C03 干货调味区', 'LOT-RICE-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 20.0000, 2560.00, '40000000-0000-4000-8000-000000000006', @u_chef, 128.000000, DATE_SUB(NOW(), INTERVAL 2 DAY)),
    -- 入库单 3：工程维修仓到货
    ('入库', 'RK-202612-003', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-030'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 50.0000, 675.00, '40000000-0000-4000-8000-000000000007', @u_repair, 13.500000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    ('入库', 'RK-202612-003', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-033'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 200.0000, 480.00, '40000000-0000-4000-8000-000000000008', @u_repair, 2.400000, DATE_SUB(NOW(), INTERVAL 1 DAY));

-- -----------------------------------------------------------------------------
-- 8. 从流水精准汇总生成实时库存余额 balances（保证账实 100% 一致）
-- -----------------------------------------------------------------------------
INSERT INTO balances (item_id, warehouse_id, location, batch, quality, expiry, qty, amount)
SELECT
    e.item_id,
    e.warehouse_id,
    e.location,
    e.batch,
    e.quality,
    MAX(e.expiry) AS expiry,
    SUM(e.qty) AS qty,
    SUM(e.amount) AS amount
FROM opening_entries e
JOIN items i ON i.id = e.item_id
WHERE i.code LIKE 'HT-%'
GROUP BY e.item_id, e.warehouse_id, e.location, e.batch, e.quality;

-- -----------------------------------------------------------------------------
-- 9. 供应商送货单示例（待验收 / 待更正 / 待签字-供方已签）
-- -----------------------------------------------------------------------------
SET @sh_fb_c01 = (SELECT id FROM shelves WHERE warehouse_id = @wh_fb AND name = 'C01 冷藏保鲜库');
SET @sh_fb_c04 = (SELECT id FROM shelves WHERE warehouse_id = @wh_fb AND name = 'C04 酒水饮料区');

-- 9.1 待验收送货单（待方宁/林晓核验分仓）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note)
VALUES ('SH-202612-001', @dept_sup_fresh, '鲜禾食品配送', @u_supplier, '待验收', 1, DATE_SUB(NOW(), INTERVAL 3 HOUR), '早餐鲜奶与饮用水补货，请冷链查收');
SET @del_1 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, remark) VALUES
    (@del_1, (SELECT id FROM items WHERE code = 'HT-020'), 120.0000, 120.0000, 3.150000, 'LOT-SUP-MILK-01', DATE_ADD(CURDATE(), INTERVAL 22 DAY), '冷链车温控 4℃'),
    (@del_1, (SELECT id FROM items WHERE code = 'HT-023'), 240.0000, 240.0000, 1.050000, 'LOT-SUP-WTR-01', DATE_ADD(CURDATE(), INTERVAL 280 DAY), '');

-- 9.2 待更正送货单（库管验出短少退回，待供应商更正重提）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note, reject_reason, inspector_id, inspected_at)
VALUES ('SH-202612-002', @dept_sup_fresh, '鲜禾食品配送', @u_supplier, '待更正', 1, DATE_SUB(NOW(), INTERVAL 1 DAY), '冷榨橙汁送货', '现场清点实到 46 盒（2 盒破损渗漏），请供应商更正为 46 盒后复验', @u_chef, DATE_SUB(NOW(), INTERVAL 20 HOUR));
SET @del_2 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, remark) VALUES
    (@del_2, (SELECT id FROM items WHERE code = 'HT-024'), 48.0000, 46.0000, 12.200000, 'LOT-SUP-JUC-02', DATE_ADD(CURDATE(), INTERVAL 40 DAY), '2 盒外包装破损拒收');

-- 9.3 待签字送货单（核验分仓完毕，供方已手写签字，待库管签字自动入账）
INSERT INTO deliveries (
    document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note,
    inspector_id, inspected_at,
    supplier_sign_user_id, supplier_sign_name, supplier_signature, supplier_signed_at, supplier_sign_version
)
VALUES (
    'SH-202612-003', @dept_sup_fresh, '鲜禾食品配送', @u_supplier, '待签字', 1, DATE_SUB(NOW(), INTERVAL 6 HOUR), '宴会黄油与矿泉水急送',
    @u_chef, DATE_SUB(NOW(), INTERVAL 5 HOUR),
    @u_supplier, '陆远（鲜禾配送）', 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3TcmTQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fgZpVHEScet3QJbGVRFHHguKVDUHcVw8z4x8zXoYRRBWhdxCsDrRhMhgferoQjA6wUSrYHXb6EMwZVKZTsYylVxJkDqRDKLve/fQkjjhSUr/5yIUVJdlw87zxzb1PCOwtxx+eqlS+MjdOmxYsq4sh4bKAavR3ZytjhDNMNJShxl2zOxuVmki41fPQndJevfIStfc1+pFovSoqyR1Hgl1JyrwkhpIQSQQEBAAAAABL5AGMtyn49hSrEAAAAAElFTkSuQmCC', DATE_SUB(NOW(), INTERVAL 4 HOUR), 1
);
SET @del_3 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, warehouse_id, shelf_id, remark) VALUES
    (@del_3, (SELECT id FROM items WHERE code = 'HT-021'), 20.0000, 20.0000, 17.800000, 'LOT-SUP-BTR-03', DATE_ADD(CURDATE(), INTERVAL 85 DAY), @wh_fb, @sh_fb_c01, '复核合格'),
    (@del_3, (SELECT id FROM items WHERE code = 'HT-023'), 120.0000, 120.0000, 1.050000, 'LOT-SUP-WTR-03', DATE_ADD(CURDATE(), INTERVAL 290 DAY), @wh_fb, @sh_fb_c04, '复核合格');

-- -----------------------------------------------------------------------------
-- 10. 物资申购测试单（待初审含临时品名 / 超阈值待终审 / 已批准派发供应商）
-- -----------------------------------------------------------------------------
INSERT INTO purchase_settings (final_threshold)
SELECT 2000.00 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM purchase_settings);

INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, created)
VALUES ('SG-202612-001', @u_front, @dept_front, '常规', DATE_ADD(CURDATE(), INTERVAL 3 DAY), '前厅大堂吧补水与定制春节迎宾卡', '待初审', 1, 2000.00, DATE_SUB(NOW(), INTERVAL 2 HOUR));
SET @sg_1 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, temp_name, temp_spec, temp_unit, stock_decision, requested_qty, est_cost, remark) VALUES
    (@sg_1, (SELECT id FROM items WHERE code = 'HT-023'), '', '', '', 'stock', 120.0000, 1.050000, '前厅饮用水'),
    (@sg_1, NULL, '定制烫金迎宾卡', '15×10cm 铜版纸', '张', 'pending', 300.0000, 1.800000, '临时定制品，待管理员决定是否建档入库');

INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, created)
VALUES ('SG-202612-002', @u_linen, @dept_linen, '紧急', DATE_ADD(CURDATE(), INTERVAL 2 DAY), '节前满房布草补充（超 2000 元终审阈值）', '待终审', 1, 2000.00, @admin_id, DATE_SUB(NOW(), INTERVAL 4 HOUR), '房态紧张，初审通过请财务终审', DATE_SUB(NOW(), INTERVAL 6 HOUR));
SET @sg_2 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, est_cost, remark) VALUES
    (@sg_2, (SELECT id FROM items WHERE code = 'HT-010'), 'stock', 35.0000, 35.0000, 78.000000, '大床房床单补充'),
    (@sg_2, (SELECT id FROM items WHERE code = 'HT-013'), 'stock', 20.0000, 20.0000, 46.800000, '');

INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, fulfill_mode, supplier_dept_id, supplier_name, created)
VALUES ('SG-202612-003', @u_chef, @dept_chinese_fb, '常规', DATE_ADD(CURDATE(), INTERVAL 1 DAY), '早餐牛奶周期补货（已批准并派发供应商）', '已批准', 1, 2000.00, @admin_id, DATE_SUB(NOW(), INTERVAL 8 HOUR), '同意采购', 'supplier', @dept_sup_fresh, '鲜禾食品配送', DATE_SUB(NOW(), INTERVAL 10 HOUR));
SET @sg_3 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, est_cost, remark) VALUES
    (@sg_3, (SELECT id FROM items WHERE code = 'HT-020'), 'stock', 160.0000, 160.0000, 3.150000, '请冷链送货');

-- -----------------------------------------------------------------------------
-- 11. 授权与系统管理审计日志（兼容前端授权日志页面格式）
-- -----------------------------------------------------------------------------
INSERT INTO access_log (actor, action, target, detail, created) VALUES
    (@admin_id, 'departments.add', CAST(@dept_hotel AS CHAR), JSON_OBJECT('name', '云栖大酒店', 'parent_id', @dept_hotel_root, 'active', true), DATE_SUB(NOW(), INTERVAL 20 DAY)),
    (@admin_id, 'warehouses.add', CAST(@wh_main AS CHAR), JSON_OBJECT('name', '中心总仓'), DATE_SUB(NOW(), INTERVAL 20 DAY)),
    (@admin_id, 'warehouses.add', CAST(@wh_linen AS CHAR), JSON_OBJECT('name', '客房布草仓'), DATE_SUB(NOW(), INTERVAL 20 DAY)),
    (@admin_id, 'shelves.add', CAST(@sh_main_a03 AS CHAR), JSON_OBJECT('name', 'A03 客房备品', 'warehouse_id', @wh_main, 'active', true), DATE_SUB(NOW(), INTERVAL 19 DAY)),
    (@admin_id, 'roles.add', CAST(@role_chief_wh AS CHAR), JSON_OBJECT('name', '总仓管理员', 'active', true), DATE_SUB(NOW(), INTERVAL 19 DAY)),
    (@admin_id, 'people.add', CAST(@u_store AS CHAR), JSON_OBJECT('name', '林晓', 'username', 'hotel_store', 'department_id', @dept_storage, 'active', true), DATE_SUB(NOW(), INTERVAL 19 DAY)),
    (@u_hr, 'people.edit', CAST(@u_inactive AS CHAR), JSON_OBJECT('name', '李明（已离职）', 'username', 'hotel_inactive', 'active', false), DATE_SUB(NOW(), INTERVAL 6 DAY)),
    (@admin_id, 'deliveries.add', CAST(@del_1 AS CHAR), JSON_OBJECT('name', 'SH-202612-001', 'supplier', '鲜禾食品配送'), DATE_SUB(NOW(), INTERVAL 3 HOUR)),
    (@admin_id, 'demo.add', 'HOTEL_SEED', JSON_OBJECT('name', '云栖大酒店全类型测试数据初始化'), NOW());

COMMIT;
