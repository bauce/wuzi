-- =============================================================================
-- JQ 物资库存管理系统 - 酒店物资管理全类型测试数据集 (MySQL 8.0 / 8.4)
-- 适用前提：已执行 sql/01_init_schema.sql 或 alembic upgrade head
-- 如导入到自定义库名，请先修改下方 USE jq_stock; 或注释该行。
--
-- 覆盖测试类型：
-- 1. 多级组织架构（4 级部门树 + 停用部门，涵盖酒店/物业/4 家供应商）
-- 2. 12 种角色权限（含部门主管初审、总经理终审、多仓/单货架/停用角色/供应商）
-- 3. 18 个多类型账号（含 4 家独立供应商、部门主管、总经理、只读、停用、未授权）
--    统一测试密码：HotelDemo@2026（全部配置 @qq.com 测试邮箱）
-- 4. 6 个酒店库房 + 28 个货架（含默认库位、业务货架、2 个停用空货架）
-- 5. 4 级物资分类树（7 大类 / 20 二级子类 / 4 三级细分，含直属父分类物资）
-- 6. 60 种酒店全类型物资（HT-001 ~ HT-060，含品牌/型号/无品牌/效期/小数/零库存新品）
-- 7. ~98 条全业务流水（期初、多行入库、送货过账入库、领用清零、跨仓/同仓移库、
--    已过期 3 批 + 紧急临期 3 批 + 一般临期 4 批）
-- 8. 8 张全状态申购单（待初审含临时品名 / 待终审 / 已批准派发 / 部分入库 /
--    已完成含 skip 与已建档临时品名 / 已批准未派发 / 已驳回 / 已取消）
-- 9. 7 张全状态供应商送货单（待验收 / 待更正 / 待签字-供方已签 / 待签字-收方已签 /
--    已入库双签关联申购 / 待验收关联申购 / 已取消）
-- 10. 20 条授权与业务审计日志
-- =============================================================================
USE jq_stock;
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
-- 1. 多级部门结构（4 级部门树 + 停用部门）
-- -----------------------------------------------------------------------------
INSERT INTO departments (name, parent_id, active) VALUES
    ('云栖大酒店', @dept_hotel_root, 1);
SET @dept_hotel = LAST_INSERT_ID();

INSERT INTO departments (name, parent_id, active) VALUES
    ('前厅部', @dept_hotel, 1),
    ('客房部', @dept_hotel, 1),
    ('餐饮部', @dept_hotel, 1),
    ('康体SPA部', @dept_hotel, 1),
    ('财务部', @dept_hotel, 1),
    ('采购供应部', @dept_hotel, 1),
    ('筹建临时组（已撤销）', @dept_hotel, 0);

SET @dept_front = (SELECT id FROM departments WHERE name = '前厅部');
SET @dept_room = (SELECT id FROM departments WHERE name = '客房部');
SET @dept_fb = (SELECT id FROM departments WHERE name = '餐饮部');
SET @dept_spa = (SELECT id FROM departments WHERE name = '康体SPA部');
SET @dept_finance = (SELECT id FROM departments WHERE name = '财务部');
SET @dept_purchase = (SELECT id FROM departments WHERE name = '采购供应部');

-- 三级子部门
INSERT INTO departments (name, parent_id, active) VALUES
    ('礼宾接待组', @dept_front, 1),
    ('行政酒廊', @dept_front, 1),
    ('楼层房务组', @dept_room, 1),
    ('布草房', @dept_room, 1),
    ('洗衣房', @dept_room, 1),
    ('中餐厅', @dept_fb, 1),
    ('西餐早餐厅', @dept_fb, 1),
    ('宴会厅', @dept_fb, 1);

SET @dept_linen = (SELECT id FROM departments WHERE name = '布草房');
SET @dept_chinese_fb = (SELECT id FROM departments WHERE name = '中餐厅');

-- 物业下属部门（含 4 级工程班组）与 4 家供应商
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
SET @dept_sup_clean = (SELECT id FROM departments WHERE name = '洁雅日化供应');
SET @dept_sup_fresh = (SELECT id FROM departments WHERE name = '鲜禾食品配送');
SET @dept_sup_linen = (SELECT id FROM departments WHERE name = '盛华布草纺织');
SET @dept_sup_eng = (SELECT id FROM departments WHERE name = '博特机电五金');

INSERT INTO departments (name, parent_id, active) VALUES
    ('强电维修班', @dept_repair, 1),
    ('给排水暖通班', @dept_repair, 1);

-- -----------------------------------------------------------------------------
-- 2. 角色权限（12 个角色，严格匹配 app/access.py DEPENDENCIES 约束）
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
        '部门主管',
        JSON_ARRAY('catalog', 'warehouse', 'balances', 'entries', 'purchase', 'purchase_approve', 'apply', 'approve'),
        1
    ),
    (
        '总经理（终审）',
        JSON_ARRAY('catalog', 'warehouse', 'balances', 'entries', 'amount', 'cost', 'purchase_approve', 'purchase_final', 'audit'),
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
SET @role_manager = (SELECT id FROM roles WHERE name = '部门主管');
SET @role_gm = (SELECT id FROM roles WHERE name = '总经理（终审）');
SET @role_staff = (SELECT id FROM roles WHERE name = '普通员工');
SET @role_hr = (SELECT id FROM roles WHERE name = '人事与授权专员');
SET @role_supplier = (SELECT id FROM roles WHERE name = '供应商经办人');

-- -----------------------------------------------------------------------------
-- 3. 酒店库房与货架（6 个库房 / 28 个货架，含 2 个停用空货架）
-- -----------------------------------------------------------------------------
INSERT INTO warehouses (name) VALUES
    ('中心总仓'),
    ('客房布草仓'),
    ('餐饮冷链与干货仓'),
    ('工程维修仓'),
    ('保洁与洗衣分仓'),
    ('康体与前厅备品仓');

SET @wh_main = (SELECT id FROM warehouses WHERE name = '中心总仓');
SET @wh_linen = (SELECT id FROM warehouses WHERE name = '客房布草仓');
SET @wh_fb = (SELECT id FROM warehouses WHERE name = '餐饮冷链与干货仓');
SET @wh_eng = (SELECT id FROM warehouses WHERE name = '工程维修仓');
SET @wh_clean = (SELECT id FROM warehouses WHERE name = '保洁与洗衣分仓');
SET @wh_spa = (SELECT id FROM warehouses WHERE name = '康体与前厅备品仓');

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
    (@wh_eng, 'D99 报废待检架', 0),
    (@wh_clean, '默认库位', 1),
    (@wh_clean, 'E01 清洁化料', 1),
    (@wh_clean, 'E02 保洁工具', 1),
    (@wh_spa, '默认库位', 1),
    (@wh_spa, 'F01 SPA香薰柜', 1),
    (@wh_spa, 'F02 前厅礼宾备品架', 1),
    (@wh_spa, 'F03 行政酒廊茶歇架', 1);

SET @sh_main_a03 = (SELECT id FROM shelves WHERE warehouse_id = @wh_main AND name = 'A03 客房备品');
SET @sh_clean_e01 = (SELECT id FROM shelves WHERE warehouse_id = @wh_clean AND name = 'E01 清洁化料');
SET @sh_fb_c01 = (SELECT id FROM shelves WHERE warehouse_id = @wh_fb AND name = 'C01 冷藏保鲜库');
SET @sh_fb_c04 = (SELECT id FROM shelves WHERE warehouse_id = @wh_fb AND name = 'C04 酒水饮料区');
SET @sh_linen_b01 = (SELECT id FROM shelves WHERE warehouse_id = @wh_linen AND name = 'B01 床上布草架');

-- -----------------------------------------------------------------------------
-- 4. 测试人员与授权分配（18 个测试账号，密码均为 HotelDemo@2026）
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
    ('hotel_manager', '6163ea8eb5388afa7062dfa139403841:93c551b6056825722be5cdaeffe8c58f54a4a9a43cc116b8ec4bc4761787338397070fe9fba41c33f2dd73e93df3e349f6eddabb1cff78e4f0e59ca0dcbbf37c', 'member', '徐娜（部门主管）', '10086012@qq.com', @dept_hotel, 1),
    ('hotel_gm', '4b07cb7246a53b559700245bbfb51717:b8c46ce5ab54afdb9c4e57c3f49a1bdf7efb9a78dce58f14a8038069d1af3e52b6853b69988cf1bf3593e5aef0c8b3f23dbf3ff0b64919d5509730dcd967388a', 'member', '顾总（总经理）', '10086013@qq.com', @dept_hotel, 1),
    ('hotel_spa', '39502101bfc782344aa682d5d92d73b1:c44c617a93215b338daa5169e0530ea74c7ce68bef2b85351828f1d65f32da2013300f034db54e63407044fa13fbb183b89f8cf8d132167000c74c63d7312b2f', 'member', '许晴（康体SPA）', '10086014@qq.com', @dept_spa, 1),
    ('hotel_inactive', '53044c7353ac71428e0b11fc1b5261d1:40ef6e9b5328ce60ae50109b96a5088a844850f799ba1e8665545a43eeaf7373e2e33f1016cf780f3dc1ee455353c74a9165ee4ddc815e9b2328f3130dc97860', 'member', '李明（已离职）', '', @dept_cleaning, 0),
    ('hotel_unassigned', 'c67676ae5d25b8ee58d528ee89f81bf7:2c52fca9c457fef71a269bc28c398a793d02e46db6642b904cdd7f215fba9b5410ff0b74363a101801a8f5f7cc4904943cf275dd2bdc7810fd8e53987d8d1cc9', 'member', '王强（未授权）', '10086010@qq.com', @dept_security, 1),
    ('hotel_supplier', '3b6dbe55cafed9ebd884f52d74bdc4e4:d8ead4a5d3c2f9544c47d204adaed624febb6d0f08383efaf17209fcd4a2f233b0391c4d73d6265c8b1ef008575ad2d2f2dec7308f884d7b0009c91e0c053138', 'member', '陆远（鲜禾配送）', '10086009@qq.com', @dept_sup_fresh, 1),
    ('hotel_sup_linen', '26ece930f5a595b6ee2c7db62c9c5388:22ecb583c6aab569dc6d5bbddf3a26d67916ec61a84a026a9e7cc699dd21e631ab43807d3bd0a35e5137ab2dd3cf8a2c1dfeaa7bf6dd2807bc1f013b94e78b0f', 'member', '宋涛（盛华布草）', '10086015@qq.com', @dept_sup_linen, 1),
    ('hotel_sup_clean', '953e50da942d176f82bf6cdbfcbaafc7:e8839ee33cf6c101bbdd871168ce384ae114f5d42380ece04dfb89f5bfeab5455be2dfa00591ecaefa91077c58bce5b7acc1969fe31634642444a21d31d10dc6', 'member', '郑杰（洁雅日化）', '10086016@qq.com', @dept_sup_clean, 1),
    ('hotel_sup_eng', '994ecc09d904fa82b38ca0db8439892e:34b0302438c36418e7e46565b58eaea05aac2a6a7e8923032a22ecb76f9f82987f6b4e85f76b475bb91a0add1a09d82c0ef0fb05613709049b23d1f3a03cd632', 'member', '何川（博特机电）', '10086017@qq.com', @dept_sup_eng, 1);

SET @u_store = (SELECT id FROM users WHERE username = 'hotel_store');
SET @u_linen = (SELECT id FROM users WHERE username = 'hotel_linen');
SET @u_chef = (SELECT id FROM users WHERE username = 'hotel_chef');
SET @u_repair = (SELECT id FROM users WHERE username = 'hotel_repair');
SET @u_finance = (SELECT id FROM users WHERE username = 'hotel_finance');
SET @u_catalog = (SELECT id FROM users WHERE username = 'hotel_catalog');
SET @u_front = (SELECT id FROM users WHERE username = 'hotel_front');
SET @u_hr = (SELECT id FROM users WHERE username = 'hotel_hr');
SET @u_manager = (SELECT id FROM users WHERE username = 'hotel_manager');
SET @u_gm = (SELECT id FROM users WHERE username = 'hotel_gm');
SET @u_spa = (SELECT id FROM users WHERE username = 'hotel_spa');
SET @u_inactive = (SELECT id FROM users WHERE username = 'hotel_inactive');
SET @u_supplier = (SELECT id FROM users WHERE username = 'hotel_supplier');
SET @u_sup_linen = (SELECT id FROM users WHERE username = 'hotel_sup_linen');
SET @u_sup_clean = (SELECT id FROM users WHERE username = 'hotel_sup_clean');
SET @u_sup_eng = (SELECT id FROM users WHERE username = 'hotel_sup_eng');

INSERT INTO assignments (user_id, role_id, warehouse_id, shelf_id) VALUES
    -- 林晓：总仓有全部+金额权限，布草仓/餐饮仓/保洁仓/康体仓为分仓操作员（支持跨仓调拨）
    (@u_store, @role_chief_wh, @wh_main, NULL),
    (@u_store, @role_sub_wh, @wh_linen, NULL),
    (@u_store, @role_sub_wh, @wh_fb, NULL),
    (@u_store, @role_sub_wh, @wh_clean, NULL),
    (@u_store, @role_sub_wh, @wh_spa, NULL),
    -- 陈晨：客房布草仓分仓操作员 + 部门领班
    (@u_linen, @role_sub_wh, @wh_linen, NULL),
    (@u_linen, @role_leader, @wh_linen, NULL),
    -- 方宁：餐饮冷链与干货仓分仓操作员
    (@u_chef, @role_sub_wh, @wh_fb, NULL),
    -- 周岩：工程维修仓全仓操作 + 保洁分仓指定单个货架专管
    (@u_repair, @role_sub_wh, @wh_eng, NULL),
    (@u_repair, @role_shelf_mgr, @wh_clean, @sh_clean_e01),
    -- 吴静：全单位财务核算（只读+金额/成本+终审）
    (@u_finance, @role_finance, NULL, NULL),
    -- 张悦：全单位物资档案维护
    (@u_catalog, @role_catalog, NULL, NULL),
    -- 沈月：中心总仓普通员工 + A03 客房备品货架专管 + 康体与前厅仓普通员工
    (@u_front, @role_staff, @wh_main, NULL),
    (@u_front, @role_shelf_mgr, @wh_main, @sh_main_a03),
    (@u_front, @role_staff, @wh_spa, NULL),
    -- 赵敏：全单位人事与授权管理
    (@u_hr, @role_hr, NULL, NULL),
    -- 徐娜：全单位部门主管（负责云栖大酒店所有下属部门申购初审）
    (@u_manager, @role_manager, NULL, NULL),
    -- 顾总：总经理（初审+终审+金额/审计查看）
    (@u_gm, @role_gm, NULL, NULL),
    -- 许晴：康体与前厅备品仓普通员工（可发起申购）
    (@u_spa, @role_staff, @wh_spa, NULL),
    -- 李明（停用账号）：保留历史授权记录用于状态验证
    (@u_inactive, @role_staff, @wh_clean, NULL),
    -- 4 家独立供应商经办人（演示多供应商数据隔离与协同送货）
    (@u_supplier, @role_supplier, NULL, NULL),
    (@u_sup_linen, @role_supplier, NULL, NULL),
    (@u_sup_clean, @role_supplier, NULL, NULL),
    (@u_sup_eng, @role_supplier, NULL, NULL);

-- -----------------------------------------------------------------------------
-- 5. 四级物资分类树（7 大类 / 20 二级子类 / 4 三级细分，展示多层树与「包含下级分类」联动）
-- -----------------------------------------------------------------------------
INSERT INTO categories (name, parent_id, path) VALUES
    ('客房客用品', @cat_root, '默认分类 / 客房客用品'),
    ('布草织品', @cat_root, '默认分类 / 布草织品'),
    ('清洁与化料', @cat_root, '默认分类 / 清洁与化料'),
    ('餐饮食品与酒水', @cat_root, '默认分类 / 餐饮食品与酒水'),
    ('工程维修材料', @cat_root, '默认分类 / 工程维修材料'),
    ('办公与前厅耗材', @cat_root, '默认分类 / 办公与前厅耗材'),
    ('康体SPA用品', @cat_root, '默认分类 / 康体SPA用品');

SET @cat_guest = (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品');
SET @cat_linen = (SELECT id FROM categories WHERE path = '默认分类 / 布草织品');
SET @cat_clean = (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料');
SET @cat_fb = (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水');
SET @cat_eng = (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料');
SET @cat_office = (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材');
SET @cat_spa = (SELECT id FROM categories WHERE path = '默认分类 / 康体SPA用品');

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
    ('行政办公', @cat_office, '默认分类 / 办公与前厅耗材 / 行政办公'),
    ('香薰精油', @cat_spa, '默认分类 / 康体SPA用品 / 香薰精油'),
    ('一次性康体用品', @cat_spa, '默认分类 / 康体SPA用品 / 一次性康体用品');

SET @cat_wash = (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品');
SET @cat_bed = (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草');
SET @cat_drink = (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料');
SET @cat_light = (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 照明电气');

-- 第四级精细分类
INSERT INTO categories (name, parent_id, path) VALUES
    ('高端套房系列', @cat_wash, '默认分类 / 客房客用品 / 洗漱用品 / 高端套房系列'),
    ('豪华套房贡缎', @cat_bed, '默认分类 / 布草织品 / 床上布草 / 豪华套房贡缎'),
    ('宴会红酒与洋酒', @cat_drink, '默认分类 / 餐饮食品与酒水 / 酒水饮料 / 宴会红酒与洋酒'),
    ('LED节能光源', @cat_light, '默认分类 / 工程维修材料 / 照明电气 / LED节能光源');

-- -----------------------------------------------------------------------------
-- 6. 60 种酒店全类型物资档案（HT-001 ~ HT-060）
--    故意保留部分物资直接挂在 2 级父分类下，方便演示「仅本层级」vs「包含下级分类」
-- -----------------------------------------------------------------------------
INSERT INTO items (code, name, spec, brand, model, unit, category_id, expiry_required) VALUES
    ('HT-001', '一次性牙具（成人软毛）', '竹炭双支装', '洁雅', 'JY-T02', '套', @cat_wash, 0),
    ('HT-002', '植物精油洗发露', '35ml/瓶', '欧舒丹', 'OC-35S', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品 / 高端套房系列'), 1),
    ('HT-003', '植物精油沐浴露', '35ml/瓶', '欧舒丹', 'OC-35B', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品 / 高端套房系列'), 1),
    ('HT-004', '独立包装浴帽', '加厚PE透明', '', '', '个', @cat_wash, 0),
    ('HT-005', '加厚防滑宾馆拖鞋', '均码 6mm鞋底', '舒履', 'SL-06', '双', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 客用备品'), 0),
    ('HT-006', '实木防盗衣架', '44cm 带裤夹', '雅居', '', '个', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 客用备品'), 0),
    ('HT-007', '客房盒装抽纸', '150抽×2层', '维达', 'V4015', '盒', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 纸品消耗'), 0),
    ('HT-008', '卫浴无芯卷纸', '140g/卷', '维达', 'V2140', '卷', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 纸品消耗'), 0),
    ('HT-009', '80支贡缎纯棉床单', '2.4×2.8m 白色', '康乃馨', 'CNX-80S', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草 / 豪华套房贡缎'), 0),
    ('HT-010', '80支纯棉枕套', '48×74cm 白色', '康乃馨', 'CNX-80P', '个', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草 / 豪华套房贡缎'), 0),
    ('HT-011', '95白鹅绒被芯', '2.2×2.4m 1200g', '康乃馨', 'CNX-D95', '床', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 床上布草 / 豪华套房贡缎'), 0),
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
    ('HT-023', '饮用天然矿泉水', '550ml/瓶', '农夫山泉', 'NFSQ-550', '瓶', @cat_drink, 1),
    ('HT-024', '100%冷榨橙汁', '1L/盒', '汇源', 'HY-1000', '盒', @cat_drink, 1),
    ('HT-025', '精品干红葡萄酒', '750ml/瓶', '长城', 'GW-CAB750', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料 / 宴会红酒与洋酒'), 1),
    ('HT-026', '东北五常长粒香米', '25kg/袋', '福临门', 'FLM-25', '袋', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 调味干货'), 1),
    ('HT-027', '一级压榨花生油', '5L/桶', '鲁花', 'LH-5L', '桶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 调味干货'), 1),
    ('HT-028', '餐厅三折餐巾纸', '100张/包', '清风', 'QF-100', '包', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 餐厅耗材'), 0),
    ('HT-029', '食品级商用保鲜膜', '45cm×300m', '妙洁', 'MJ-45300', '卷', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 餐厅耗材'), 0),
    ('HT-030', '暖白光LED筒灯', '9W 开孔75mm', '飞利浦', 'PH-DL9W', '只', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 照明电气 / LED节能光源'), 0),
    ('HT-031', '酒店专用五孔插座', '86型 带USB快充', '公牛', 'GN-G18', '个', @cat_light, 0),
    ('HT-032', '304不锈钢淋浴软管', '1.5m 防爆编织', '九牧', 'JOM-150', '根', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 水暖五金'), 0),
    ('HT-033', '电子门锁碱性电池', 'AA 5号高能', '南孚', 'NF-AA', '节', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 水暖五金'), 0),
    ('HT-034', '中央空调风机盘管滤网', '600×300mm 铝合金', '格力', 'GL-F63', '片', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 暖通空调'), 0),
    ('HT-035', '定制RFID房卡套', '烫金双卡位', '', '', '张', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 前厅用品'), 0),
    ('HT-036', '智能门锁备用主板', '通用M1协议（新品未入库）', '海康', 'HK-MB02', '块', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 行政办公'), 0),
    -- 新增直属 2 级父分类的通用物资（演示「仅本层级」与「包含下级分类」）
    ('HT-037', '客房欢迎果盘托', '哑光胡桃木 30cm', '雅居', 'YJ-FP30', '个', @cat_guest, 0),
    ('HT-038', '套房定制护发素', '35ml/瓶', '欧舒丹', 'OC-35C', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 客房客用品 / 洗漱用品 / 高端套房系列'), 1),
    ('HT-039', '华夫格纯棉浴袍', '均码 白色 480g', '盛华', 'SH-BP01', '件', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 卫浴巾类'), 0),
    ('HT-040', '加厚防滑地巾', '50×80cm 320g', '康乃馨', 'CNX-M320', '条', (SELECT id FROM categories WHERE path = '默认分类 / 布草织品 / 卫浴巾类'), 0),
    ('HT-041', '客房重型黑色垃圾袋', '45×55cm 100只/卷', '', '', '卷', (SELECT id FROM categories WHERE path = '默认分类 / 清洁与化料 / 客房清洁剂'), 0),
    ('HT-042', '法式现烤牛角面包胚', '60g/个 冷藏半成品', '鲜禾', 'XH-CR60', '个', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 乳品烘焙'), 1),
    ('HT-043', '无糖希腊发酵酸奶', '100g/杯', '光明', 'GM-YG100', '杯', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 乳品烘焙'), 1),
    ('HT-044', '黑虎虾仁（冷链）', '21/25头 去虾线', '鲜禾', '', 'kg', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 生鲜肉禽'), 1),
    ('HT-045', '进口单一麦芽威士忌', '700ml/瓶 12年', '格兰菲迪', 'GF-12Y', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 酒水饮料 / 宴会红酒与洋酒'), 0),
    ('HT-046', '意式深度烘焙咖啡豆', '1kg/袋 阿拉比卡', '拉瓦萨', 'LV-ES1K', 'kg', @cat_fb, 1),
    ('HT-047', '行政酒廊红茶礼盒', '2g×25袋/盒', '川宁', 'TW-EB25', '盒', @cat_fb, 1),
    ('HT-048', '动物淡奶油', '1L/盒 35%乳脂', '铁塔', 'ET-CR1L', '盒', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 乳品烘焙'), 1),
    ('HT-049', '挪威冰鲜三文鱼柳', '中段去皮刺', '鲜禾', 'XH-SM01', 'kg', (SELECT id FROM categories WHERE path = '默认分类 / 餐饮食品与酒水 / 生鲜肉禽'), 1),
    ('HT-050', 'NFC苹果清汁', '1L/盒', '汇源', 'HY-AP1000', '盒', @cat_drink, 1),
    ('HT-051', '暖光LED灯带', '5m/卷 24V无频闪', '飞利浦', 'PH-ST5M', 'm', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 照明电气 / LED节能光源'), 0),
    ('HT-052', '智能门锁磁卡感应器', '通用型原厂配件', '海康', 'HK-RS05', '个', @cat_eng, 0),
    ('HT-053', '恒温花洒陶瓷阀芯', '35mm 通用型', '九牧', 'JOM-V35', '只', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 水暖五金'), 0),
    ('HT-054', 'SPA白茶按摩精油', '500ml/瓶', '芳疗集', 'FL-WT500', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 康体SPA用品 / 香薰精油'), 1),
    ('HT-055', 'SPA一次性无纺布浴服', '均码 加厚独立装', '舒履', 'SL-SPA1', '套', (SELECT id FROM categories WHERE path = '默认分类 / 康体SPA用品 / 一次性康体用品'), 0),
    ('HT-056', '薰衣草助眠喷雾', '50ml/瓶', '芳疗集', 'FL-LV50', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 康体SPA用品 / 香薰精油'), 1),
    ('HT-057', 'A4高白复印纸', '70g 500张/包', '得力', 'DL-A470', '包', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 行政办公'), 0),
    ('HT-058', '行政酒廊香薰补充液', '200ml/瓶 桂花乌龙', '芳疗集', 'FL-DF200', '瓶', (SELECT id FROM categories WHERE path = '默认分类 / 康体SPA用品 / 香薰精油'), 1),
    ('HT-059', '酒店大堂迎宾伞架', '不锈钢 18孔（新品未入库）', '雅居', 'YJ-UM18', '个', (SELECT id FROM categories WHERE path = '默认分类 / 办公与前厅耗材 / 前厅用品'), 0),
    ('HT-060', '商用空气净化器滤芯', 'H13级 HEPA（新品未入库）', '格力', 'GL-HP13', '片', (SELECT id FROM categories WHERE path = '默认分类 / 工程维修材料 / 暖通空调'), 0);

-- -----------------------------------------------------------------------------
-- 7. 全类型物资流水明细（~98 条，覆盖最近 35 天至今）
--    含：期初 / 多行入库 / 送货双签过账入库 / 申购转入库 / 领用（含清零与小数） / 移库
-- -----------------------------------------------------------------------------

-- 7.1 期初建账（覆盖 6 大库房、3 档效期预警：已过期 3 批 / 紧急临期 3 批 / 一般临期 4 批）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 1200.0000, 1440.00, '10000000-0000-4000-8000-000000000001', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_main, 'A01 洗漱日化区', 'LOT-SH-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 365 DAY), 360.0000, 576.00, '10000000-0000-4000-8000-000000000002', @u_store, 1.600000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_linen, 'B03 楼层补给区', 'LOT-SH-2610', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 90.0000, 144.00, '10000000-0000-4000-8000-000000000003', @u_linen, 1.600000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-003'), @wh_main, 'A01 洗漱日化区', 'LOT-BW-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 320 DAY), 480.0000, 744.00, '10000000-0000-4000-8000-000000000004', @u_store, 1.550000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, '默认库位', '', '合格', NULL, 100.0000, 35.00, '10000000-0000-4000-8000-000000000005', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 600.0000, 210.00, '10000000-0000-4000-8000-000000000006', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-005'), @wh_main, 'A03 客房备品', '', '合格', NULL, 760.0000, 1862.00, '10000000-0000-4000-8000-000000000007', @u_store, 2.450000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-006'), @wh_main, 'A03 客房备品', '', '合格', NULL, 90.0000, 801.00, '10000000-0000-4000-8000-000000000008', @u_store, 8.900000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 210.0000, 798.00, '10000000-0000-4000-8000-000000000009', @u_store, 3.800000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 35 DAY), (SELECT id FROM items WHERE code = 'HT-008'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 520.0000, 884.00, '10000000-0000-4000-8000-000000000010', @u_store, 1.700000, DATE_SUB(NOW(), INTERVAL 35 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-009'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 126.0000, 9828.00, '10000000-0000-4000-8000-000000000011', @u_linen, 78.000000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-010'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 330.0000, 5445.00, '10000000-0000-4000-8000-000000000012', @u_linen, 16.500000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-011'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 24.0000, 16320.00, '10000000-0000-4000-8000-000000000013', @u_linen, 680.000000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-012'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 188.0000, 8798.40, '10000000-0000-4000-8000-000000000014', @u_linen, 46.800000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-013'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 280.0000, 2688.00, '10000000-0000-4000-8000-000000000015', @u_linen, 9.600000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 33 DAY), (SELECT id FROM items WHERE code = 'HT-014'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 30.0000, 3600.00, '10000000-0000-4000-8000-000000000016', @u_linen, 120.000000, DATE_SUB(NOW(), INTERVAL 33 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 32 DAY), (SELECT id FROM items WHERE code = 'HT-015'), @wh_clean, 'E01 清洁化料', 'LOT-CLN-2610', '合格', DATE_ADD(CURDATE(), INTERVAL 270 DAY), 18.0000, 765.00, '10000000-0000-4000-8000-000000000017', @admin_id, 42.500000, DATE_SUB(NOW(), INTERVAL 32 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 32 DAY), (SELECT id FROM items WHERE code = 'HT-016'), @wh_clean, 'E01 清洁化料', 'LOT-LND-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), 125.5000, 3514.00, '10000000-0000-4000-8000-000000000018', @admin_id, 28.000000, DATE_SUB(NOW(), INTERVAL 32 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 32 DAY), (SELECT id FROM items WHERE code = 'HT-017'), @wh_clean, 'E01 清洁化料', 'LOT-SOF-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 290 DAY), 12.0000, 2640.00, '10000000-0000-4000-8000-000000000019', @admin_id, 220.000000, DATE_SUB(NOW(), INTERVAL 32 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 32 DAY), (SELECT id FROM items WHERE code = 'HT-018'), @wh_clean, 'E02 保洁工具', '', '合格', NULL, 240.0000, 840.00, '10000000-0000-4000-8000-000000000020', @admin_id, 3.500000, DATE_SUB(NOW(), INTERVAL 32 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 32 DAY), (SELECT id FROM items WHERE code = 'HT-019'), @wh_clean, 'E02 保洁工具', '', '合格', NULL, 6.0000, 2880.00, '10000000-0000-4000-8000-000000000021', @admin_id, 480.000000, DATE_SUB(NOW(), INTERVAL 32 DAY)),
    -- 紧急临期牛奶批次（+5 天到期）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-020'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-MILK-NEAR', '合格', DATE_ADD(CURDATE(), INTERVAL 5 DAY), 48.0000, 153.60, '10000000-0000-4000-8000-000000000022', @u_chef, 3.200000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    -- 已过期黄油批次（-10 天到期）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-021'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-EXPIRED-01', '合格', DATE_SUB(CURDATE(), INTERVAL 10 DAY), 8.0000, 148.00, '10000000-0000-4000-8000-000000000023', @u_chef, 18.500000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-021'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-BTR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 90 DAY), 32.0000, 576.00, '10000000-0000-4000-8000-000000000024', @u_chef, 18.000000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-022'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-BEEF-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 150 DAY), 45.0000, 3060.00, '10000000-0000-4000-8000-000000000025', @u_chef, 68.000000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_main, 'A02 纸品备品区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), 960.0000, 1056.00, '10000000-0000-4000-8000-000000000026', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-024'), @wh_fb, 'C04 酒水饮料区', 'LOT-JUC-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 45 DAY), 72.0000, 900.00, '10000000-0000-4000-8000-000000000027', @u_chef, 12.500000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-025'), @wh_fb, 'C04 酒水饮料区', 'LOT-WIN-2024', '合格', DATE_ADD(CURDATE(), INTERVAL 720 DAY), 36.0000, 6048.00, '10000000-0000-4000-8000-000000000028', @u_chef, 168.000000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-027'), @wh_fb, 'C03 干货调味区', 'LOT-OIL-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 360 DAY), 16.0000, 1792.00, '10000000-0000-4000-8000-000000000029', @u_chef, 112.000000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-028'), @wh_fb, 'C05 餐厅耗材区', '', '合格', NULL, 190.0000, 874.00, '10000000-0000-4000-8000-000000000030', @u_chef, 4.600000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 30 DAY), (SELECT id FROM items WHERE code = 'HT-029'), @wh_fb, 'C05 餐厅耗材区', '', '合格', NULL, 26.0000, 514.80, '10000000-0000-4000-8000-000000000031', @u_chef, 19.800000, DATE_SUB(NOW(), INTERVAL 30 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-030'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 65.0000, 884.00, '10000000-0000-4000-8000-000000000032', @u_repair, 13.600000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-031'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 38.0000, 874.00, '10000000-0000-4000-8000-000000000033', @u_repair, 23.000000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-032'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 22.0000, 704.00, '10000000-0000-4000-8000-000000000034', @u_repair, 32.000000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-033'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 160.0000, 400.00, '10000000-0000-4000-8000-000000000035', @u_repair, 2.500000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, '默认库位', '', '合格', NULL, 20.0000, 900.00, '10000000-0000-4000-8000-000000000036', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 28 DAY), (SELECT id FROM items WHERE code = 'HT-035'), @wh_main, 'A04 前厅办公区', '', '合格', NULL, 1500.0000, 1200.00, '10000000-0000-4000-8000-000000000037', @u_store, 0.800000, DATE_SUB(NOW(), INTERVAL 28 DAY)),
    -- 新增物资期初（覆盖新库房、4级分类、直属父分类与多档效期预警）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 25 DAY), (SELECT id FROM items WHERE code = 'HT-037'), @wh_main, 'A03 客房备品', '', '合格', NULL, 40.0000, 1480.00, '10000000-0000-4000-8000-000000000038', @u_store, 37.000000, DATE_SUB(NOW(), INTERVAL 25 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 25 DAY), (SELECT id FROM items WHERE code = 'HT-038'), @wh_main, 'A01 洗漱日化区', 'LOT-CD-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 350 DAY), 300.0000, 495.00, '10000000-0000-4000-8000-000000000039', @u_store, 1.650000, DATE_SUB(NOW(), INTERVAL 25 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 25 DAY), (SELECT id FROM items WHERE code = 'HT-039'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 65.0000, 5980.00, '10000000-0000-4000-8000-000000000040', @u_linen, 92.000000, DATE_SUB(NOW(), INTERVAL 25 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 25 DAY), (SELECT id FROM items WHERE code = 'HT-040'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, 110.0000, 1980.00, '10000000-0000-4000-8000-000000000041', @u_linen, 18.000000, DATE_SUB(NOW(), INTERVAL 25 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 25 DAY), (SELECT id FROM items WHERE code = 'HT-041'), @wh_clean, 'E02 保洁工具', '', '合格', NULL, 80.0000, 1080.00, '10000000-0000-4000-8000-000000000042', @u_store, 13.500000, DATE_SUB(NOW(), INTERVAL 25 DAY)),
    -- 紧急临期面包胚（+3 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 24 DAY), (SELECT id FROM items WHERE code = 'HT-042'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-BRD-3D', '合格', DATE_ADD(CURDATE(), INTERVAL 3 DAY), 30.0000, 96.00, '10000000-0000-4000-8000-000000000043', @u_chef, 3.200000, DATE_SUB(NOW(), INTERVAL 24 DAY)),
    -- 已过期希腊酸奶（-4 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 24 DAY), (SELECT id FROM items WHERE code = 'HT-043'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-YOG-EXP', '合格', DATE_SUB(CURDATE(), INTERVAL 4 DAY), 18.0000, 104.40, '10000000-0000-4000-8000-000000000044', @u_chef, 5.800000, DATE_SUB(NOW(), INTERVAL 24 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 24 DAY), (SELECT id FROM items WHERE code = 'HT-044'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-SHR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 120 DAY), 18.0000, 2124.00, '10000000-0000-4000-8000-000000000045', @u_chef, 118.000000, DATE_SUB(NOW(), INTERVAL 24 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 24 DAY), (SELECT id FROM items WHERE code = 'HT-045'), @wh_fb, 'C04 酒水饮料区', 'LOT-WHK-12Y', '合格', NULL, 12.0000, 4200.00, '10000000-0000-4000-8000-000000000046', @u_chef, 350.000000, DATE_SUB(NOW(), INTERVAL 24 DAY)),
    -- 一般临期咖啡豆（+28 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 23 DAY), (SELECT id FROM items WHERE code = 'HT-046'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-COFFEE-28D', '合格', DATE_ADD(CURDATE(), INTERVAL 28 DAY), 15.0000, 2175.00, '10000000-0000-4000-8000-000000000047', @u_store, 145.000000, DATE_SUB(NOW(), INTERVAL 23 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 23 DAY), (SELECT id FROM items WHERE code = 'HT-047'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-TEA-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 360 DAY), 28.0000, 1288.00, '10000000-0000-4000-8000-000000000048', @u_store, 46.000000, DATE_SUB(NOW(), INTERVAL 23 DAY)),
    -- 已过期淡奶油（-2 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 23 DAY), (SELECT id FROM items WHERE code = 'HT-048'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-CRM-EXP', '合格', DATE_SUB(CURDATE(), INTERVAL 2 DAY), 6.0000, 228.00, '10000000-0000-4000-8000-000000000049', @u_chef, 38.000000, DATE_SUB(NOW(), INTERVAL 23 DAY)),
    -- 紧急临期三文鱼（+11 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 22 DAY), (SELECT id FROM items WHERE code = 'HT-049'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-SALM-11D', '合格', DATE_ADD(CURDATE(), INTERVAL 11 DAY), 8.5000, 1258.00, '10000000-0000-4000-8000-000000000050', @u_chef, 148.000000, DATE_SUB(NOW(), INTERVAL 22 DAY)),
    -- 一般临期苹果汁（+18 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 22 DAY), (SELECT id FROM items WHERE code = 'HT-050'), @wh_fb, 'C04 酒水饮料区', 'LOT-JUC-18D', '合格', DATE_ADD(CURDATE(), INTERVAL 18 DAY), 40.0000, 520.00, '10000000-0000-4000-8000-000000000051', @u_chef, 13.000000, DATE_SUB(NOW(), INTERVAL 22 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 22 DAY), (SELECT id FROM items WHERE code = 'HT-051'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 45.0000, 765.00, '10000000-0000-4000-8000-000000000052', @u_repair, 17.000000, DATE_SUB(NOW(), INTERVAL 22 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 22 DAY), (SELECT id FROM items WHERE code = 'HT-052'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 10.0000, 850.00, '10000000-0000-4000-8000-000000000053', @u_repair, 85.000000, DATE_SUB(NOW(), INTERVAL 22 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 22 DAY), (SELECT id FROM items WHERE code = 'HT-053'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 18.0000, 1116.00, '10000000-0000-4000-8000-000000000054', @u_repair, 62.000000, DATE_SUB(NOW(), INTERVAL 22 DAY)),
    -- 康体SPA与前厅备品仓（HT-054 用于清零演示）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 20 DAY), (SELECT id FROM items WHERE code = 'HT-054'), @wh_spa, 'F01 SPA香薰柜', 'LOT-SPA-OLD', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 12.0000, 1560.00, '10000000-0000-4000-8000-000000000055', @u_store, 130.000000, DATE_SUB(NOW(), INTERVAL 20 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 20 DAY), (SELECT id FROM items WHERE code = 'HT-054'), @wh_spa, 'F01 SPA香薰柜', 'LOT-SPA-NEW', '合格', DATE_ADD(CURDATE(), INTERVAL 360 DAY), 16.0000, 2112.00, '10000000-0000-4000-8000-000000000056', @u_store, 132.000000, DATE_SUB(NOW(), INTERVAL 20 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 20 DAY), (SELECT id FROM items WHERE code = 'HT-055'), @wh_spa, 'F01 SPA香薰柜', '', '合格', NULL, 150.0000, 975.00, '10000000-0000-4000-8000-000000000057', @u_store, 6.500000, DATE_SUB(NOW(), INTERVAL 20 DAY)),
    -- 一般临期薰衣草喷雾（+24 天）
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 20 DAY), (SELECT id FROM items WHERE code = 'HT-056'), @wh_spa, 'F02 前厅礼宾备品架', 'LOT-OIL-24D', '合格', DATE_ADD(CURDATE(), INTERVAL 24 DAY), 24.0000, 672.00, '10000000-0000-4000-8000-000000000058', @u_store, 28.000000, DATE_SUB(NOW(), INTERVAL 20 DAY)),
    ('期初', NULL, NULL, DATE_SUB(NOW(), INTERVAL 20 DAY), (SELECT id FROM items WHERE code = 'HT-057'), @wh_main, 'A04 前厅办公区', '', '合格', NULL, 60.0000, 1260.00, '10000000-0000-4000-8000-000000000059', @u_store, 21.000000, DATE_SUB(NOW(), INTERVAL 20 DAY));

-- 7.2 领用出库单（14 条：含 2 笔整批清零、多行合并领用、小数重量领用、今日动态）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 清零 1：中心总仓默认库位的浴帽全部领空（100 -> 0）
    ('领用', 'LY-202612010001', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 18 DAY), (SELECT id FROM items WHERE code = 'HT-004'), @wh_main, '默认库位', '', '合格', NULL, -100.0000, -35.00, '20000000-0000-4000-8000-000000000001', @u_store, 0.350000, DATE_SUB(NOW(), INTERVAL 18 DAY)),
    -- 多行合并领用单（布草房领用床单+浴巾）
    ('领用', 'LY-202612050002', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-009'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, -12.0000, -936.00, '20000000-0000-4000-8000-000000000002', @u_linen, 78.000000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    ('领用', 'LY-202612050002', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 14 DAY), (SELECT id FROM items WHERE code = 'HT-012'), @wh_linen, 'B02 卫浴巾类架', '', '合格', NULL, -20.0000, -936.00, '20000000-0000-4000-8000-000000000003', @u_linen, 46.800000, DATE_SUB(NOW(), INTERVAL 14 DAY)),
    -- 小数数量领用（牛腩 6.5 kg）
    ('领用', 'LY-202612100003', '方宁 (hotel_chef)', DATE_SUB(NOW(), INTERVAL 11 DAY), (SELECT id FROM items WHERE code = 'HT-022'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-BEEF-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 150 DAY), -6.5000, -442.00, '20000000-0000-4000-8000-000000000004', @u_chef, 68.000000, DATE_SUB(NOW(), INTERVAL 11 DAY)),
    -- 清零 2：SPA 旧批次精油全部领空（12 -> 0）
    ('领用', 'LY-202612110004', '许晴 (hotel_spa)', DATE_SUB(NOW(), INTERVAL 9 DAY), (SELECT id FROM items WHERE code = 'HT-054'), @wh_spa, 'F01 SPA香薰柜', 'LOT-SPA-OLD', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), -12.0000, -1560.00, '20000000-0000-4000-8000-000000000005', @u_store, 130.000000, DATE_SUB(NOW(), INTERVAL 9 DAY)),
    -- 客房日消耗多行领用
    ('领用', 'LY-202612120005', '陈晨 (hotel_linen)', DATE_SUB(NOW(), INTERVAL 7 DAY), (SELECT id FROM items WHERE code = 'HT-005'), @wh_main, 'A03 客房备品', '', '合格', NULL, -120.0000, -294.00, '20000000-0000-4000-8000-000000000006', @u_store, 2.450000, DATE_SUB(NOW(), INTERVAL 7 DAY)),
    ('领用', 'LY-202612120005', '陈晨 (hotel_linen)', DATE_SUB(NOW(), INTERVAL 7 DAY), (SELECT id FROM items WHERE code = 'HT-008'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, -90.0000, -153.00, '20000000-0000-4000-8000-000000000007', @u_store, 1.700000, DATE_SUB(NOW(), INTERVAL 7 DAY)),
    -- 工程维修领用
    ('领用', 'LY-202612140006', '周岩 (hotel_repair)', DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-031'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, -8.0000, -184.00, '20000000-0000-4000-8000-000000000008', @u_repair, 23.000000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    ('领用', 'LY-202612140006', '周岩 (hotel_repair)', DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-053'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, -4.0000, -248.00, '20000000-0000-4000-8000-000000000009', @u_repair, 62.000000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    -- 餐饮小数领用（虾仁 3.5 kg + 咖啡豆 2.5 kg）
    ('领用', 'LY-202612160007', '方宁 (hotel_chef)', DATE_SUB(NOW(), INTERVAL 3 DAY), (SELECT id FROM items WHERE code = 'HT-044'), @wh_fb, 'C02 冷冻肉禽库', 'LOT-SHR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 120 DAY), -3.5000, -413.00, '20000000-0000-4000-8000-000000000010', @u_chef, 118.000000, DATE_SUB(NOW(), INTERVAL 3 DAY)),
    ('领用', 'LY-202612170008', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 2 DAY), (SELECT id FROM items WHERE code = 'HT-046'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-COFFEE-28D', '合格', DATE_ADD(CURDATE(), INTERVAL 28 DAY), -2.5000, -362.50, '20000000-0000-4000-8000-000000000011', @u_store, 145.000000, DATE_SUB(NOW(), INTERVAL 2 DAY)),
    -- 洗衣房小数领用（主洗液 15.5 L）
    ('领用', 'LY-202612180009', '陈晨 (hotel_linen)', DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-016'), @wh_clean, 'E01 清洁化料', 'LOT-LND-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), -15.5000, -434.00, '20000000-0000-4000-8000-000000000012', @u_store, 28.000000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    -- 今日最新出库动态（大屏实时流）
    ('领用', 'LY-202612200010', '许晴 (hotel_spa)', DATE_SUB(NOW(), INTERVAL 45 MINUTE), (SELECT id FROM items WHERE code = 'HT-055'), @wh_spa, 'F01 SPA香薰柜', '', '合格', NULL, -20.0000, -130.00, '20000000-0000-4000-8000-000000000013', @u_store, 6.500000, DATE_SUB(NOW(), INTERVAL 45 MINUTE)),
    ('领用', 'LY-202612200011', '沈月 (hotel_front)', DATE_SUB(NOW(), INTERVAL 15 MINUTE), (SELECT id FROM items WHERE code = 'HT-035'), @wh_main, 'A04 前厅办公区', '', '合格', NULL, -80.0000, -64.00, '20000000-0000-4000-8000-000000000014', @u_store, 0.800000, DATE_SUB(NOW(), INTERVAL 15 MINUTE));

-- 7.3 移库 / 移架单（6 组共 12 条：跨仓调拨 + 带效期跨仓 + 同仓移架）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 跨仓移库 1：中心总仓 A01 -> 客房布草仓 B03（一次性牙具 300 套）
    ('移出', 'YK-202612030001', NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, -300.0000, -360.00, '30000000-0000-4000-8000-000000000001', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    ('移入', 'YK-202612030001', NULL, DATE_SUB(NOW(), INTERVAL 16 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_linen, 'B03 楼层补给区', '', '合格', NULL, 300.0000, 360.00, '30000000-0000-4000-8000-000000000002', @u_store, 1.200000, DATE_SUB(NOW(), INTERVAL 16 DAY)),
    -- 跨仓带效期移库 2：中心总仓 A02 -> 客房布草仓 B03（矿泉水 240 瓶）
    ('移出', 'YK-202612060002', NULL, DATE_SUB(NOW(), INTERVAL 12 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_main, 'A02 纸品备品区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), -240.0000, -264.00, '30000000-0000-4000-8000-000000000003', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 12 DAY)),
    ('移入', 'YK-202612060002', NULL, DATE_SUB(NOW(), INTERVAL 12 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_linen, 'B03 楼层补给区', 'LOT-WTR-2611', '合格', DATE_ADD(CURDATE(), INTERVAL 240 DAY), 240.0000, 264.00, '30000000-0000-4000-8000-000000000004', @u_store, 1.100000, DATE_SUB(NOW(), INTERVAL 12 DAY)),
    -- 同仓移架 3：工程维修仓 默认库位 -> D03 暖通配件架（空调滤网 15 片）
    ('移出', 'YK-202612080003', NULL, DATE_SUB(NOW(), INTERVAL 8 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, '默认库位', '', '合格', NULL, -15.0000, -675.00, '30000000-0000-4000-8000-000000000005', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 8 DAY)),
    ('移入', 'YK-202612080003', NULL, DATE_SUB(NOW(), INTERVAL 8 DAY), (SELECT id FROM items WHERE code = 'HT-034'), @wh_eng, 'D03 暖通配件架', '', '合格', NULL, 15.0000, 675.00, '30000000-0000-4000-8000-000000000006', @u_repair, 45.000000, DATE_SUB(NOW(), INTERVAL 8 DAY)),
    -- 跨仓移库 4：中心总仓 A02 -> 康体与前厅仓 F02（盒装抽纸 40 盒）
    ('移出', 'YK-202612130004', NULL, DATE_SUB(NOW(), INTERVAL 6 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, -40.0000, -152.00, '30000000-0000-4000-8000-000000000007', @u_store, 3.800000, DATE_SUB(NOW(), INTERVAL 6 DAY)),
    ('移入', 'YK-202612130004', NULL, DATE_SUB(NOW(), INTERVAL 6 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_spa, 'F02 前厅礼宾备品架', '', '合格', NULL, 40.0000, 152.00, '30000000-0000-4000-8000-000000000008', @u_store, 3.800000, DATE_SUB(NOW(), INTERVAL 6 DAY)),
    -- 跨仓移库 5：餐饮仓 C04 -> 康体与前厅仓 F03（精品干红 6 瓶）
    ('移出', 'YK-202612150005', NULL, DATE_SUB(NOW(), INTERVAL 4 DAY), (SELECT id FROM items WHERE code = 'HT-025'), @wh_fb, 'C04 酒水饮料区', 'LOT-WIN-2024', '合格', DATE_ADD(CURDATE(), INTERVAL 720 DAY), -6.0000, -1008.00, '30000000-0000-4000-8000-000000000009', @u_store, 168.000000, DATE_SUB(NOW(), INTERVAL 4 DAY)),
    ('移入', 'YK-202612150005', NULL, DATE_SUB(NOW(), INTERVAL 4 DAY), (SELECT id FROM items WHERE code = 'HT-025'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-WIN-2024', '合格', DATE_ADD(CURDATE(), INTERVAL 720 DAY), 6.0000, 1008.00, '30000000-0000-4000-8000-000000000010', @u_store, 168.000000, DATE_SUB(NOW(), INTERVAL 4 DAY)),
    -- 跨仓移库 6：中心总仓 A04 -> 康体与前厅仓 F02（定制房卡套 200 张）
    ('移出', 'YK-202612190006', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-035'), @wh_main, 'A04 前厅办公区', '', '合格', NULL, -200.0000, -160.00, '30000000-0000-4000-8000-000000000011', @u_store, 0.800000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    ('移入', 'YK-202612190006', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-035'), @wh_spa, 'F02 前厅礼宾备品架', '', '合格', NULL, 200.0000, 160.00, '30000000-0000-4000-8000-000000000012', @u_store, 0.800000, DATE_SUB(NOW(), INTERVAL 1 DAY));

-- 7.4 采购入库单（14 条：4 张多行入库 + 送货单 SH-202612-005 双签过账 + 申购建档入库 RK-SG-202612-005 + 部分入库 SH-202612-004P）
INSERT INTO opening_entries
    (kind, document, recipient, occurred, item_id, warehouse_id, location, batch, quality, expiry, qty, amount, request_id, user_id, cost, created)
VALUES
    -- 入库单 1：中心总仓客用品补货
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 10 DAY), (SELECT id FROM items WHERE code = 'HT-001'), @wh_main, 'A01 洗漱日化区', '', '合格', NULL, 400.0000, 460.00, '40000000-0000-4000-8000-000000000001', @u_store, 1.150000, DATE_SUB(NOW(), INTERVAL 10 DAY)),
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 10 DAY), (SELECT id FROM items WHERE code = 'HT-002'), @wh_main, 'A01 洗漱日化区', 'LOT-SH-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 365 DAY), 200.0000, 320.00, '40000000-0000-4000-8000-000000000002', @u_store, 1.600000, DATE_SUB(NOW(), INTERVAL 10 DAY)),
    ('入库', 'RK-202612-001', NULL, DATE_SUB(NOW(), INTERVAL 10 DAY), (SELECT id FROM items WHERE code = 'HT-007'), @wh_main, 'A02 纸品备品区', '', '合格', NULL, 120.0000, 450.00, '40000000-0000-4000-8000-000000000003', @u_store, 3.750000, DATE_SUB(NOW(), INTERVAL 10 DAY)),
    -- 入库单 2：餐饮冷链与干货仓多批次到货（含一般临期牛奶 +25d）
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-020'), @wh_fb, 'C01 冷藏保鲜库', 'LOT-MILK-NEW', '合格', DATE_ADD(CURDATE(), INTERVAL 25 DAY), 240.0000, 744.00, '40000000-0000-4000-8000-000000000004', @u_chef, 3.100000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-023'), @wh_fb, 'C04 酒水饮料区', 'LOT-WTR-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), 480.0000, 504.00, '40000000-0000-4000-8000-000000000005', @u_chef, 1.050000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    ('入库', 'RK-202612-002', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY), (SELECT id FROM items WHERE code = 'HT-026'), @wh_fb, 'C03 干货调味区', 'LOT-RICE-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 180 DAY), 20.0000, 2560.00, '40000000-0000-4000-8000-000000000006', @u_chef, 128.000000, DATE_SUB(NOW(), INTERVAL 5 DAY)),
    -- 入库单 3：工程维修仓到货
    ('入库', 'RK-202612-003', NULL, DATE_SUB(NOW(), INTERVAL 3 DAY), (SELECT id FROM items WHERE code = 'HT-030'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 50.0000, 675.00, '40000000-0000-4000-8000-000000000007', @u_repair, 13.500000, DATE_SUB(NOW(), INTERVAL 3 DAY)),
    ('入库', 'RK-202612-003', NULL, DATE_SUB(NOW(), INTERVAL 3 DAY), (SELECT id FROM items WHERE code = 'HT-033'), @wh_eng, 'D02 水暖五金架', '', '合格', NULL, 200.0000, 480.00, '40000000-0000-4000-8000-000000000008', @u_repair, 2.400000, DATE_SUB(NOW(), INTERVAL 3 DAY)),
    -- 入库单 4：对应申购 SG-202612-004 首批已收 15 条贡缎床单
    ('入库', 'RK-202612-004', NULL, DATE_SUB(NOW(), INTERVAL 2 DAY), (SELECT id FROM items WHERE code = 'HT-009'), @wh_linen, 'B01 床上布草架', '', '合格', NULL, 15.0000, 1170.00, '40000000-0000-4000-8000-000000000009', @u_linen, 78.000000, DATE_SUB(NOW(), INTERVAL 2 DAY)),
    -- 送货单 SH-202612-005 双签完成自动过账入库（关联申购 SG-202612-005）
    ('入库', 'SH-202612-005', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-015'), @wh_clean, 'E01 清洁化料', 'LOT-JY-CLN-05', '合格', DATE_ADD(CURDATE(), INTERVAL 300 DAY), 10.0000, 415.00, '40000000-0000-4000-8000-000000000010', @u_store, 41.500000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    ('入库', 'SH-202612-005', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-016'), @wh_clean, 'E01 清洁化料', 'LOT-JY-LND-05', '合格', DATE_ADD(CURDATE(), INTERVAL 320 DAY), 40.0000, 1100.00, '40000000-0000-4000-8000-000000000011', @u_store, 27.500000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    -- 申购单 SG-202612-005 临时品名已决策正式建档并入库（HT-058）
    ('入库', 'RK-SG-202612-005', NULL, DATE_SUB(NOW(), INTERVAL 1 DAY), (SELECT id FROM items WHERE code = 'HT-058'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-DF-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 365 DAY), 12.0000, 1056.00, '40000000-0000-4000-8000-000000000012', @u_store, 88.000000, DATE_SUB(NOW(), INTERVAL 1 DAY)),
    -- 今日最新入库动态（大屏实时流）
    ('入库', 'RK-202612-006', NULL, DATE_SUB(NOW(), INTERVAL 25 MINUTE), (SELECT id FROM items WHERE code = 'HT-051'), @wh_eng, 'D01 电工照明架', '', '合格', NULL, 25.0000, 412.50, '40000000-0000-4000-8000-000000000013', @u_repair, 16.500000, DATE_SUB(NOW(), INTERVAL 25 MINUTE)),
    ('入库', 'RK-202612-006', NULL, DATE_SUB(NOW(), INTERVAL 8 MINUTE), (SELECT id FROM items WHERE code = 'HT-047'), @wh_spa, 'F03 行政酒廊茶歇架', 'LOT-TEA-2612', '合格', DATE_ADD(CURDATE(), INTERVAL 360 DAY), 12.0000, 540.00, '40000000-0000-4000-8000-000000000014', @u_store, 45.000000, DATE_SUB(NOW(), INTERVAL 8 MINUTE));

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
-- 9. 物资申购测试单（8 张覆盖全部 7 种状态与临时品名 3 种决策）
--    放在 deliveries 之前插入，以便送货单通过 purchase_id / purchase_line_id 关联
-- -----------------------------------------------------------------------------
INSERT INTO purchase_settings (final_threshold)
SELECT 2000.00 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM purchase_settings);

-- 9.1 待初审（常规 <= 2000，含 1 个档案物资 + 1 个 pending 临时品名待管理员决策）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, created)
VALUES ('SG-202612-001', @u_front, @dept_front, '常规', DATE_ADD(CURDATE(), INTERVAL 3 DAY), '前厅大堂吧补水与定制春节迎宾卡', '待初审', 1, 2000.00, DATE_SUB(NOW(), INTERVAL 2 HOUR));
SET @sg_1 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, temp_name, temp_spec, temp_unit, stock_decision, requested_qty, est_cost, remark) VALUES
    (@sg_1, (SELECT id FROM items WHERE code = 'HT-023'), '', '', '', 'stock', 120.0000, 1.050000, '前厅饮用水'),
    (@sg_1, NULL, '定制烫金迎宾卡', '15×10cm 铜版纸', '张', 'pending', 300.0000, 1.800000, '临时定制品，待管理员决定是否建档入库');

-- 9.2 待终审（紧急 > 2000，部门主管徐娜已初审通过，待财务/总经理终审）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, created)
VALUES ('SG-202612-002', @u_linen, @dept_linen, '紧急', DATE_ADD(CURDATE(), INTERVAL 2 DAY), '节前满房布草补充（超 2000 元终审阈值）', '待终审', 1, 2000.00, @u_manager, DATE_SUB(NOW(), INTERVAL 4 HOUR), '房态紧张，初审通过请财务/总经理终审', DATE_SUB(NOW(), INTERVAL 6 HOUR));
SET @sg_2 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, est_cost, remark) VALUES
    (@sg_2, (SELECT id FROM items WHERE code = 'HT-009'), 'stock', 35.0000, 35.0000, 78.000000, '80支贡缎纯棉床单'),
    (@sg_2, (SELECT id FROM items WHERE code = 'HT-012'), 'stock', 20.0000, 20.0000, 46.800000, '酒店加厚浴巾');

-- 9.3 已批准·已派发供应商（路径①：鲜禾食品可直接一键转送货单）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, fulfill_mode, supplier_dept_id, supplier_name, created)
VALUES ('SG-202612-003', @u_chef, @dept_chinese_fb, '常规', DATE_ADD(CURDATE(), INTERVAL 1 DAY), '早餐牛奶与酸奶周期补货（已派发供应商）', '已批准', 1, 2000.00, @u_manager, DATE_SUB(NOW(), INTERVAL 8 HOUR), '同意采购并派发鲜禾食品', 'supplier', @dept_sup_fresh, '鲜禾食品配送', DATE_SUB(NOW(), INTERVAL 10 HOUR));
SET @sg_3 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, est_cost, remark) VALUES
    (@sg_3, (SELECT id FROM items WHERE code = 'HT-020'), 'stock', 160.0000, 160.0000, 3.150000, '请冷链送货'),
    (@sg_3, (SELECT id FROM items WHERE code = 'HT-043'), 'stock', 60.0000, 60.0000, 5.800000, '要求剩余保质期 20 天以上');

-- 9.4 部分入库（已派发盛华布草，第 1 行已收 15/40 且有在途送货单 SH-202612-006）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, final_approver_id, final_approved_at, final_comment, fulfill_mode, supplier_dept_id, supplier_name, created)
VALUES ('SG-202612-004', @u_linen, @dept_linen, '紧急', DATE_ADD(CURDATE(), INTERVAL 1 DAY), '豪华套房布草与浴袍分批到货补库', '部分入库', 1, 2000.00, @u_manager, DATE_SUB(NOW(), INTERVAL 4 DAY), '初审通过', @u_finance, DATE_SUB(NOW(), INTERVAL 3 DAY), '预算核准，准予分批入库', 'supplier', @dept_sup_linen, '盛华布草纺织', DATE_SUB(NOW(), INTERVAL 5 DAY));
SET @sg_4 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, received_qty, est_cost, remark) VALUES
    (@sg_4, (SELECT id FROM items WHERE code = 'HT-009'), 'stock', 40.0000, 40.0000, 15.0000, 78.000000, '首批 15 条已入库，余下 25 条在途'),
    (@sg_4, (SELECT id FROM items WHERE code = 'HT-039'), 'stock', 20.0000, 20.0000, 0.0000, 92.000000, '第二批待发货');
SET @sg_4_l1 = (SELECT id FROM purchase_lines WHERE purchase_id = @sg_4 AND item_id = (SELECT id FROM items WHERE code = 'HT-009') LIMIT 1);

-- 9.5 已完成（关联已双签过账送货单 SH-202612-005 + 1 条已决策 skip 不入库 + 1 条已决策建档 stock）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, final_approver_id, final_approved_at, final_comment, fulfill_mode, supplier_dept_id, supplier_name, created)
VALUES ('SG-202612-005', @u_store, @dept_storage, '常规', CURDATE(), '保洁化料补库与大堂节日香薰/花艺采买', '已完成', 1, 2000.00, @u_manager, DATE_SUB(NOW(), INTERVAL 3 DAY), '同意采购', @u_gm, DATE_SUB(NOW(), INTERVAL 2 DAY), '同意，花艺按一次性费用直接报销', 'supplier', @dept_sup_clean, '洁雅日化供应', DATE_SUB(NOW(), INTERVAL 4 DAY));
SET @sg_5 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, temp_name, temp_spec, temp_unit, stock_decision, decision_by, decision_note, requested_qty, approved_qty, received_qty, est_cost, remark) VALUES
    (@sg_5, (SELECT id FROM items WHERE code = 'HT-015'), '', '', '', 'stock', NULL, '', 10.0000, 10.0000, 10.0000, 41.500000, '已随 SH-202612-005 双签入库'),
    (@sg_5, (SELECT id FROM items WHERE code = 'HT-016'), '', '', '', 'stock', NULL, '', 40.0000, 40.0000, 40.0000, 27.500000, '已随 SH-202612-005 双签入库'),
    (@sg_5, NULL, '大堂圣诞氛围花艺布置', '套餐1组含灯光', '项', 'skip', @admin_id, '一次性节日装饰费用，直接报销不入库', 1.0000, 1.0000, 0.0000, 680.000000, '行政直接验收报销'),
    (@sg_5, (SELECT id FROM items WHERE code = 'HT-058'), '行政酒廊香薰补充液', '200ml/瓶 桂花乌龙', '瓶', 'stock', @admin_id, '已正式建档为 HT-058 并完成入库', 12.0000, 12.0000, 12.0000, 88.000000, '临时品转正式档案示例');
SET @sg_5_l1 = (SELECT id FROM purchase_lines WHERE purchase_id = @sg_5 AND item_id = (SELECT id FROM items WHERE code = 'HT-015') LIMIT 1);
SET @sg_5_l2 = (SELECT id FROM purchase_lines WHERE purchase_id = @sg_5 AND item_id = (SELECT id FROM items WHERE code = 'HT-016') LIMIT 1);

-- 9.6 已批准·未派发供应商（路径②：适合演示库管直接分仓「直转入库」）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, first_approver_id, first_approved_at, first_comment, fulfill_mode, created)
VALUES ('SG-202612-006', @u_repair, @dept_repair, '常规', DATE_ADD(CURDATE(), INTERVAL 4 DAY), '客房LED筒灯与门锁感应器备件补货（可直转入库）', '已批准', 1, 2000.00, @u_manager, DATE_SUB(NOW(), INTERVAL 12 HOUR), '金额未超阈值，同意直接采购入库', '', DATE_SUB(NOW(), INTERVAL 1 DAY));
SET @sg_6 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, approved_qty, est_cost, remark) VALUES
    (@sg_6, (SELECT id FROM items WHERE code = 'HT-030'), 'stock', 40.0000, 40.0000, 13.500000, '工程维修仓 D01'),
    (@sg_6, (SELECT id FROM items WHERE code = 'HT-052'), 'stock', 12.0000, 12.0000, 85.000000, '备用门锁感应配件');

-- 9.7 已驳回（带驳回原因，申请人可修改后重新提交）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, reject_reason, created)
VALUES ('SG-202612-007', @u_spa, @dept_spa, '常规', DATE_ADD(CURDATE(), INTERVAL 7 DAY), '康体SPA一次性浴服批量采购', '已驳回', 1, 2000.00, '当前库房尚有 130 套库存，建议下周再按实际排期申购 100 套以内', DATE_SUB(NOW(), INTERVAL 2 DAY));
SET @sg_7 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, est_cost, remark) VALUES
    (@sg_7, (SELECT id FROM items WHERE code = 'HT-055'), 'stock', 200.0000, 6.500000, '原计划备货2个月');

-- 9.8 已取消（申请人发起后自行撤销）
INSERT INTO purchases (document, requester_id, department_id, urgency, needed_by, reason, status, version, threshold_snapshot, created)
VALUES ('SG-202612-008', @u_linen, @dept_linen, '常规', DATE_ADD(CURDATE(), INTERVAL 10 DAY), '宴会厅香槟金圆台布补充（活动改期取消）', '已取消', 1, 2000.00, DATE_SUB(NOW(), INTERVAL 3 DAY));
SET @sg_8 = LAST_INSERT_ID();
INSERT INTO purchase_lines (purchase_id, item_id, stock_decision, requested_qty, est_cost, remark) VALUES
    (@sg_8, (SELECT id FROM items WHERE code = 'HT-014'), 'stock', 10.0000, 120.000000, '活动取消，撤单');

-- -----------------------------------------------------------------------------
-- 10. 供应商送货单示例（7 张覆盖全部 5 种状态 + 4 家供应商 + 申购关联）
-- -----------------------------------------------------------------------------

-- 10.1 待验收（鲜禾食品，独立送货，待方宁/林晓核验分仓）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note)
VALUES ('SH-202612-001', @dept_sup_fresh, '鲜禾食品配送', @u_supplier, '待验收', 1, DATE_SUB(NOW(), INTERVAL 3 HOUR), '早餐鲜奶与饮用水补货，请冷链查收');
SET @del_1 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, remark) VALUES
    (@del_1, (SELECT id FROM items WHERE code = 'HT-020'), 120.0000, 120.0000, 3.150000, 'LOT-SUP-MILK-01', DATE_ADD(CURDATE(), INTERVAL 22 DAY), '冷链车温控 4℃'),
    (@del_1, (SELECT id FROM items WHERE code = 'HT-023'), 240.0000, 240.0000, 1.050000, 'LOT-SUP-WTR-01', DATE_ADD(CURDATE(), INTERVAL 280 DAY), '');

-- 10.2 待更正（鲜禾食品，库管验出短少退回，待供应商更正重提）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note, reject_reason, inspector_id, inspected_at)
VALUES ('SH-202612-002', @dept_sup_fresh, '鲜禾食品配送', @u_supplier, '待更正', 1, DATE_SUB(NOW(), INTERVAL 1 DAY), '冷榨橙汁送货', '现场清点实到 46 盒（2 盒破损渗漏），请供应商更正为 46 盒后复验', @u_chef, DATE_SUB(NOW(), INTERVAL 20 HOUR));
SET @del_2 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, remark) VALUES
    (@del_2, (SELECT id FROM items WHERE code = 'HT-024'), 48.0000, 46.0000, 12.200000, 'LOT-SUP-JUC-02', DATE_ADD(CURDATE(), INTERVAL 40 DAY), '2 盒外包装破损拒收');

-- 10.3 待签字·供方已签（鲜禾食品，等库管签字即可一键过账入库）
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

-- 10.4 待签字·收方已签（洁雅日化，等供应商签字完成过账）
INSERT INTO deliveries (
    document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note,
    inspector_id, inspected_at,
    keeper_sign_user_id, keeper_sign_name, keeper_signature, keeper_signed_at, keeper_sign_version
)
VALUES (
    'SH-202612-004', @dept_sup_clean, '洁雅日化供应', @u_sup_clean, '待签字', 1, DATE_SUB(NOW(), INTERVAL 5 HOUR), '洗衣房柔顺消毒液补充',
    @u_store, DATE_SUB(NOW(), INTERVAL 4 HOUR),
    @u_store, '林晓', 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3TcmTQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fgZpVHEScet3QJbGVRFHHguKVDUHcVw8z4x8zXoYRRBWhdxCsDrRhMhgferoQjA6wUSrYHXb6EMwZVKZTsYylVxJkDqRDKLve/fQkjjhSUr/5yIUVJdlw87zxzb1PCOwtxx+eqlS+MjdOmxYsq4sh4bKAavR3ZytjhDNMNJShxl2zOxuVmki41fPQndJevfIStfc1+pFovSoqyR1Hgl1JyrwkhpIQSQQEBAAAAABL5AGMtyn49hSrEAAAAAElFTkSuQmCC', DATE_SUB(NOW(), INTERVAL 3 HOUR), 1
);
SET @del_4 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, warehouse_id, shelf_id, remark) VALUES
    (@del_4, (SELECT id FROM items WHERE code = 'HT-017'), 6.0000, 6.0000, 218.000000, 'LOT-JY-SOF-04', DATE_ADD(CURDATE(), INTERVAL 280 DAY), @wh_clean, @sh_clean_e01, '外桶完好无渗漏');

-- 10.5 已入库（洁雅日化，关联申购单 SG-202612-005，双签完成且已写入 opening_entries）
INSERT INTO deliveries (
    document, supplier_dept_id, supplier_name, supplier_user_id, purchase_id, status, version, delivered_at, note,
    inspector_id, inspected_at,
    supplier_sign_user_id, supplier_sign_name, supplier_signature, supplier_signed_at, supplier_sign_version,
    keeper_sign_user_id, keeper_sign_name, keeper_signature, keeper_signed_at, keeper_sign_version,
    posted_at
)
VALUES (
    'SH-202612-005', @dept_sup_clean, '洁雅日化供应', @u_sup_clean, @sg_5, '已入库', 1, DATE_SUB(NOW(), INTERVAL 1 DAY), '按申购单 SG-202612-005 配送清洁化料',
    @u_store, DATE_SUB(NOW(), INTERVAL 1 DAY),
    @u_sup_clean, '郑杰（洁雅日化）', 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3TcmTQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fgZpVHEScet3QJbGVRFHHguKVDUHcVw8z4x8zXoYRRBWhdxCsDrRhMhgferoQjA6wUSrYHXb6EMwZVKZTsYylVxJkDqRDKLve/fQkjjhSUr/5yIUVJdlw87zxzb1PCOwtxx+eqlS+MjdOmxYsq4sh4bKAavR3ZytjhDNMNJShxl2zOxuVmki41fPQndJevfIStfc1+pFovSoqyR1Hgl1JyrwkhpIQSQQEBAAAAABL5AGMtyn49hSrEAAAAAElFTkSuQmCC', DATE_SUB(NOW(), INTERVAL 1 DAY), 1,
    @u_store, '林晓', 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAYAAACWqXFuAAABC0lEQVR42u3bQQ6DIBAFUG/QS3XZ+1+n3TcmTQWcYea9xL18vwQwHgcAAAAAAABQ1eP1fH9fUiGsfApIaPkUkPACKuHvfGS2OFyZjF1admHT0THA2cVTxoEdb6fgZpVHEScet3QJbGVRFHHguKVDUHcVw8z4x8zXoYRRBWhdxCsDrRhMhgferoQjA6wUSrYHXb6EMwZVKZTsYylVxJkDqRDKLve/fQkjjhSUr/5yIUVJdlw87zxzb1PCOwtxx+eqlS+MjdOmxYsq4sh4bKAavR3ZytjhDNMNJShxl2zOxuVmki41fPQndJevfIStfc1+pFovSoqyR1Hgl1JyrwkhpIQSQQEBAAAAABL5AGMtyn49hSrEAAAAAElFTkSuQmCC', DATE_SUB(NOW(), INTERVAL 1 DAY), 1,
    DATE_SUB(NOW(), INTERVAL 1 DAY)
);
SET @del_5 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, purchase_line_id, item_id, qty, accepted_qty, cost, batch, expiry, warehouse_id, shelf_id, remark) VALUES
    (@del_5, @sg_5_l1, (SELECT id FROM items WHERE code = 'HT-015'), 10.0000, 10.0000, 41.500000, 'LOT-JY-CLN-05', DATE_ADD(CURDATE(), INTERVAL 300 DAY), @wh_clean, @sh_clean_e01, '双签入库完成'),
    (@del_5, @sg_5_l2, (SELECT id FROM items WHERE code = 'HT-016'), 40.0000, 40.0000, 27.500000, 'LOT-JY-LND-05', DATE_ADD(CURDATE(), INTERVAL 320 DAY), @wh_clean, @sh_clean_e01, '双签入库完成');

-- 10.6 待验收·关联申购在途（盛华布草，对应 SG-202612-004 剩余 25 条贡缎床单）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, purchase_id, status, version, delivered_at, note)
VALUES ('SH-202612-006', @dept_sup_linen, '盛华布草纺织', @u_sup_linen, @sg_4, '待验收', 1, DATE_SUB(NOW(), INTERVAL 2 HOUR), '按申购单 SG-202612-004 补发第二批 25 条贡缎床单');
SET @del_6 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, purchase_line_id, item_id, qty, accepted_qty, cost, batch, expiry, warehouse_id, shelf_id, remark) VALUES
    (@del_6, @sg_4_l1, (SELECT id FROM items WHERE code = 'HT-009'), 25.0000, 25.0000, 78.000000, '', NULL, @wh_linen, @sh_linen_b01, '织厂直发');

-- 10.7 已取消（博特机电五金，演示多供应商与取消状态）
INSERT INTO deliveries (document, supplier_dept_id, supplier_name, supplier_user_id, status, version, delivered_at, note, reject_reason)
VALUES ('SH-202612-007', @dept_sup_eng, '博特机电五金', @u_sup_eng, '已取消', 1, DATE_SUB(NOW(), INTERVAL 3 DAY), '原计划配送LED灯管（型号拍错主动取消）', '规格误填为 T8 1200mm，供应商已撤回重发');
SET @del_7 = LAST_INSERT_ID();
INSERT INTO delivery_lines (delivery_id, item_id, qty, accepted_qty, cost, batch, expiry, remark) VALUES
    (@del_7, (SELECT id FROM items WHERE code = 'HT-030'), 30.0000, NULL, 13.500000, '', NULL, '已作废');

-- -----------------------------------------------------------------------------
-- 11. 授权与系统业务审计日志（20 条，兼容前端授权日志页面格式）
-- -----------------------------------------------------------------------------
INSERT INTO access_log (actor, action, target, detail, created) VALUES
    (@admin_id, 'departments.add', CAST(@dept_hotel AS CHAR), JSON_OBJECT('name', '云栖大酒店', 'parent_id', @dept_hotel_root, 'active', true), DATE_SUB(NOW(), INTERVAL 35 DAY)),
    (@admin_id, 'warehouses.add', CAST(@wh_main AS CHAR), JSON_OBJECT('name', '中心总仓'), DATE_SUB(NOW(), INTERVAL 35 DAY)),
    (@admin_id, 'warehouses.add', CAST(@wh_linen AS CHAR), JSON_OBJECT('name', '客房布草仓'), DATE_SUB(NOW(), INTERVAL 35 DAY)),
    (@admin_id, 'warehouses.add', CAST(@wh_spa AS CHAR), JSON_OBJECT('name', '康体与前厅备品仓'), DATE_SUB(NOW(), INTERVAL 26 DAY)),
    (@admin_id, 'shelves.add', CAST(@sh_main_a03 AS CHAR), JSON_OBJECT('name', 'A03 客房备品', 'warehouse_id', @wh_main, 'active', true), DATE_SUB(NOW(), INTERVAL 34 DAY)),
    (@admin_id, 'categories.add', CAST(@cat_spa AS CHAR), JSON_OBJECT('name', '康体SPA用品', 'path', '默认分类 / 康体SPA用品'), DATE_SUB(NOW(), INTERVAL 26 DAY)),
    (@admin_id, 'roles.add', CAST(@role_chief_wh AS CHAR), JSON_OBJECT('name', '总仓管理员', 'active', true), DATE_SUB(NOW(), INTERVAL 34 DAY)),
    (@admin_id, 'roles.add', CAST(@role_manager AS CHAR), JSON_OBJECT('name', '部门主管', 'active', true), DATE_SUB(NOW(), INTERVAL 26 DAY)),
    (@admin_id, 'people.add', CAST(@u_store AS CHAR), JSON_OBJECT('name', '林晓', 'username', 'hotel_store', 'department_id', @dept_storage, 'active', true), DATE_SUB(NOW(), INTERVAL 34 DAY)),
    (@u_hr, 'people.add', CAST(@u_manager AS CHAR), JSON_OBJECT('name', '徐娜（部门主管）', 'username', 'hotel_manager', 'department_id', @dept_hotel, 'active', true), DATE_SUB(NOW(), INTERVAL 20 DAY)),
    (@u_hr, 'people.edit', CAST(@u_inactive AS CHAR), JSON_OBJECT('name', '李明（已离职）', 'username', 'hotel_inactive', 'active', false), DATE_SUB(NOW(), INTERVAL 6 DAY)),
    (@u_front, 'purchases.add', CAST(@sg_1 AS CHAR), JSON_OBJECT('document', 'SG-202612-001', 'status', '待初审'), DATE_SUB(NOW(), INTERVAL 2 HOUR)),
    (@u_manager, 'purchases.first_approve', CAST(@sg_2 AS CHAR), JSON_OBJECT('document', 'SG-202612-002', 'status', '待终审'), DATE_SUB(NOW(), INTERVAL 4 HOUR)),
    (@u_finance, 'purchases.final_approve', CAST(@sg_4 AS CHAR), JSON_OBJECT('document', 'SG-202612-004', 'status', '已批准'), DATE_SUB(NOW(), INTERVAL 3 DAY)),
    (@admin_id, 'purchases.decide', CAST(@sg_5 AS CHAR), JSON_OBJECT('document', 'SG-202612-005', 'decision', 'skip', 'temp_name', '大堂圣诞氛围花艺布置'), DATE_SUB(NOW(), INTERVAL 2 DAY)),
    (@u_supplier, 'deliveries.add', CAST(@del_1 AS CHAR), JSON_OBJECT('name', 'SH-202612-001', 'supplier', '鲜禾食品配送'), DATE_SUB(NOW(), INTERVAL 3 HOUR)),
    (@u_chef, 'deliveries.inspect', CAST(@del_2 AS CHAR), JSON_OBJECT('name', 'SH-202612-002', 'status', '待更正'), DATE_SUB(NOW(), INTERVAL 20 HOUR)),
    (@u_store, 'deliveries.sign', CAST(@del_4 AS CHAR), JSON_OBJECT('name', 'SH-202612-004', 'side', 'keeper'), DATE_SUB(NOW(), INTERVAL 3 HOUR)),
    (@u_store, 'deliveries.post', CAST(@del_5 AS CHAR), JSON_OBJECT('name', 'SH-202612-005', 'status', '已入库'), DATE_SUB(NOW(), INTERVAL 1 DAY)),
    (@admin_id, 'demo.add', 'HOTEL_SEED', JSON_OBJECT('name', '云栖大酒店扩充版全类型测试数据初始化（60物资/18账号/8申购/7送货）'), NOW());

COMMIT;
