-- =============================================================================
-- JQ 物资库存管理系统 - 生产初始化建表与基础数据脚本 (MySQL 8.0 / 8.4)
-- 对应 Alembic 迁移版本：c5e92a1f8b03 (head)
--
-- 使用方式：
-- 1. 如需新建数据库与账号，可先由管理员执行下方注释语句（按需修改密码）：
--    CREATE DATABASE IF NOT EXISTS jq_stock
--      DEFAULT CHARACTER SET utf8mb4
--      DEFAULT COLLATE utf8mb4_0900_ai_ci;
--    CREATE USER IF NOT EXISTS 'jq_app'@'%' IDENTIFIED BY '请替换为强密码';
--    GRANT ALL PRIVILEGES ON jq_stock.* TO 'jq_app'@'%';
--    FLUSH PRIVILEGES;
-- 2. 连接目标库后执行本脚本：
--    mysql -h <host> -P 3306 -u <user> -p <db_name> < sql/01_init_schema.sql
-- =============================================================================


CREATE DATABASE IF NOT EXISTS jq_stock
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS 'jq_app'@'%' IDENTIFIED BY 'HHOZF1Pz%utoze*8f';
GRANT ALL PRIVILEGES ON jq_stock.* TO 'jq_app'@'%';
FLUSH PRIVILEGES;


SET NAMES utf8mb4;
SET TIME_ZONE = '+08:00';
SET FOREIGN_KEY_CHECKS = 0;

-- 1. Alembic 迁移版本记录表（确保容器启动时自动跳过已完成的迁移）
CREATE TABLE IF NOT EXISTS alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 2. 部门表（支持多级树形组织）
CREATE TABLE IF NOT EXISTS departments (
    id BIGINT NOT NULL AUTO_INCREMENT,
    name VARCHAR(80) NOT NULL,
    parent_id BIGINT NULL,
    active TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY name (name),
    KEY parent_id (parent_id),
    CONSTRAINT departments_ibfk_1 FOREIGN KEY (parent_id) REFERENCES departments (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 3. 角色权限表
CREATE TABLE IF NOT EXISTS roles (
    id BIGINT NOT NULL AUTO_INCREMENT,
    name VARCHAR(80) NOT NULL,
    actions JSON NOT NULL,
    active TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 4. 人员与登录账号表
CREATE TABLE IF NOT EXISTS users (
    id BIGINT NOT NULL AUTO_INCREMENT,
    username VARCHAR(80) NOT NULL,
    password VARCHAR(200) NOT NULL,
    role VARCHAR(80) NOT NULL,
    name VARCHAR(80) NULL,
    email VARCHAR(120) NOT NULL DEFAULT '',
    department_id BIGINT NULL,
    active TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY username (username),
    KEY fk_access_users (department_id),
    CONSTRAINT fk_access_users FOREIGN KEY (department_id) REFERENCES departments (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 5. 登录会话表
CREATE TABLE IF NOT EXISTS sessions (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NOT NULL,
    digest VARCHAR(64) NOT NULL,
    expires DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY digest (digest),
    KEY user_id (user_id),
    CONSTRAINT sessions_ibfk_1 FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 6. 物资分类表（默认分类为共享根节点）
CREATE TABLE IF NOT EXISTS categories (
    id BIGINT NOT NULL AUTO_INCREMENT,
    name VARCHAR(80) NOT NULL,
    parent_id BIGINT NULL,
    path VARCHAR(600) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY path (path),
    KEY parent_id (parent_id),
    CONSTRAINT categories_ibfk_1 FOREIGN KEY (parent_id) REFERENCES categories (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 7. 库房表
CREATE TABLE IF NOT EXISTS warehouses (
    id BIGINT NOT NULL AUTO_INCREMENT,
    name VARCHAR(80) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 8. 货架 / 库位表
CREATE TABLE IF NOT EXISTS shelves (
    id BIGINT NOT NULL AUTO_INCREMENT,
    warehouse_id BIGINT NOT NULL,
    name VARCHAR(80) NOT NULL,
    active TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY uq_shelf (warehouse_id, name),
    CONSTRAINT shelves_ibfk_1 FOREIGN KEY (warehouse_id) REFERENCES warehouses (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 9. 人员授权范围表
CREATE TABLE IF NOT EXISTS assignments (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    warehouse_id BIGINT NULL,
    shelf_id BIGINT NULL,
    PRIMARY KEY (id),
    KEY role_id (role_id),
    KEY shelf_id (shelf_id),
    KEY user_id (user_id),
    KEY warehouse_id (warehouse_id),
    CONSTRAINT assignments_ibfk_1 FOREIGN KEY (role_id) REFERENCES roles (id),
    CONSTRAINT assignments_ibfk_2 FOREIGN KEY (shelf_id) REFERENCES shelves (id),
    CONSTRAINT assignments_ibfk_3 FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT assignments_ibfk_4 FOREIGN KEY (warehouse_id) REFERENCES warehouses (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 10. 授权与系统管理审计日志表
CREATE TABLE IF NOT EXISTS access_log (
    id BIGINT NOT NULL AUTO_INCREMENT,
    actor BIGINT NOT NULL,
    action VARCHAR(80) NOT NULL,
    target VARCHAR(200) NOT NULL,
    detail JSON NULL,
    created DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY actor (actor),
    CONSTRAINT access_log_ibfk_1 FOREIGN KEY (actor) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 11. 物资档案表
CREATE TABLE IF NOT EXISTS items (
    id BIGINT NOT NULL AUTO_INCREMENT,
    code VARCHAR(80) NOT NULL,
    name VARCHAR(80) NOT NULL,
    spec VARCHAR(80) NOT NULL,
    brand VARCHAR(80) NOT NULL DEFAULT '',
    model VARCHAR(80) NOT NULL DEFAULT '',
    unit VARCHAR(16) NOT NULL,
    category_id BIGINT NOT NULL,
    expiry_required TINYINT(1) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY code (code),
    KEY ix_items_name (name),
    KEY category_id (category_id),
    CONSTRAINT items_ibfk_1 FOREIGN KEY (category_id) REFERENCES categories (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 12. 实时库存余额表
CREATE TABLE IF NOT EXISTS balances (
    id BIGINT NOT NULL AUTO_INCREMENT,
    item_id BIGINT NOT NULL,
    warehouse_id BIGINT NOT NULL,
    location VARCHAR(80) NOT NULL,
    batch VARCHAR(80) NOT NULL,
    quality VARCHAR(80) NOT NULL,
    expiry DATE NULL,
    qty DECIMAL(18, 4) NOT NULL,
    amount DECIMAL(18, 2) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_stock (item_id, warehouse_id, location, batch, quality),
    KEY fk_access_balances (warehouse_id, location),
    CONSTRAINT balances_ibfk_1 FOREIGN KEY (item_id) REFERENCES items (id),
    CONSTRAINT balances_ibfk_2 FOREIGN KEY (warehouse_id) REFERENCES warehouses (id),
    CONSTRAINT fk_access_balances FOREIGN KEY (warehouse_id, location)
        REFERENCES shelves (warehouse_id, name) ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 13. 物资流水明细表（含期初、入库、领用、移出、移入）
CREATE TABLE IF NOT EXISTS opening_entries (
    id BIGINT NOT NULL AUTO_INCREMENT,
    kind VARCHAR(16) NOT NULL DEFAULT '期初',
    document VARCHAR(80) NULL,
    recipient VARCHAR(180) NULL,
    occurred DATETIME NULL,
    item_id BIGINT NOT NULL,
    warehouse_id BIGINT NOT NULL,
    location VARCHAR(80) NOT NULL,
    batch VARCHAR(80) NOT NULL,
    quality VARCHAR(80) NOT NULL,
    expiry DATE NULL,
    qty DECIMAL(18, 4) NOT NULL,
    amount DECIMAL(18, 2) NOT NULL,
    request_id VARCHAR(36) NOT NULL,
    user_id BIGINT NOT NULL,
    cost DECIMAL(18, 6) NOT NULL,
    created DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY request_id (request_id),
    KEY ix_journal_time (occurred),
    KEY item_id (item_id),
    KEY user_id (user_id),
    KEY fk_access_opening_entries (warehouse_id, location),
    CONSTRAINT opening_entries_ibfk_1 FOREIGN KEY (item_id) REFERENCES items (id),
    CONSTRAINT opening_entries_ibfk_2 FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT opening_entries_ibfk_3 FOREIGN KEY (warehouse_id) REFERENCES warehouses (id),
    CONSTRAINT fk_access_opening_entries FOREIGN KEY (warehouse_id, location)
        REFERENCES shelves (warehouse_id, name) ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 14. 申购终审阈值设置、申购单及明细表（放在 deliveries 之前以满足外键依赖）
CREATE TABLE IF NOT EXISTS purchase_settings (
    id BIGINT NOT NULL AUTO_INCREMENT,
    final_threshold DECIMAL(18, 2) NOT NULL DEFAULT 2000.00,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by BIGINT NULL,
    PRIMARY KEY (id),
    KEY updated_by (updated_by),
    CONSTRAINT purchase_settings_ibfk_1 FOREIGN KEY (updated_by) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS purchases (
    id BIGINT NOT NULL AUTO_INCREMENT,
    document VARCHAR(80) NOT NULL,
    requester_id BIGINT NOT NULL,
    department_id BIGINT NULL,
    urgency VARCHAR(16) NOT NULL DEFAULT '常规',
    needed_by DATE NULL,
    reason VARCHAR(300) NOT NULL DEFAULT '',
    status VARCHAR(24) NOT NULL DEFAULT '待初审',
    version BIGINT NOT NULL DEFAULT 1,
    threshold_snapshot DECIMAL(18, 2) NOT NULL DEFAULT 2000.00,
    reject_reason VARCHAR(300) NOT NULL DEFAULT '',
    first_approver_id BIGINT NULL,
    first_approved_at DATETIME NULL,
    first_comment VARCHAR(300) NOT NULL DEFAULT '',
    final_approver_id BIGINT NULL,
    final_approved_at DATETIME NULL,
    final_comment VARCHAR(300) NOT NULL DEFAULT '',
    fulfill_mode VARCHAR(24) NOT NULL DEFAULT '',
    supplier_dept_id BIGINT NULL,
    supplier_name VARCHAR(80) NOT NULL DEFAULT '',
    created DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY document (document),
    KEY ix_purchases_status (status),
    KEY ix_purchases_created (created),
    KEY requester_id (requester_id),
    KEY department_id (department_id),
    KEY first_approver_id (first_approver_id),
    KEY final_approver_id (final_approver_id),
    KEY supplier_dept_id (supplier_dept_id),
    CONSTRAINT purchases_ibfk_1 FOREIGN KEY (department_id) REFERENCES departments (id),
    CONSTRAINT purchases_ibfk_2 FOREIGN KEY (final_approver_id) REFERENCES users (id),
    CONSTRAINT purchases_ibfk_3 FOREIGN KEY (first_approver_id) REFERENCES users (id),
    CONSTRAINT purchases_ibfk_4 FOREIGN KEY (requester_id) REFERENCES users (id),
    CONSTRAINT purchases_ibfk_5 FOREIGN KEY (supplier_dept_id) REFERENCES departments (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS purchase_lines (
    id BIGINT NOT NULL AUTO_INCREMENT,
    purchase_id BIGINT NOT NULL,
    item_id BIGINT NULL,
    temp_name VARCHAR(120) NOT NULL DEFAULT '',
    temp_spec VARCHAR(120) NOT NULL DEFAULT '',
    temp_unit VARCHAR(16) NOT NULL DEFAULT '',
    stock_decision VARCHAR(24) NOT NULL DEFAULT 'stock',
    decision_by BIGINT NULL,
    decision_note VARCHAR(200) NOT NULL DEFAULT '',
    requested_qty DECIMAL(18, 4) NOT NULL,
    approved_qty DECIMAL(18, 4) NULL,
    est_cost DECIMAL(18, 6) NOT NULL DEFAULT 0,
    received_qty DECIMAL(18, 4) NOT NULL DEFAULT 0,
    remark VARCHAR(200) NOT NULL DEFAULT '',
    PRIMARY KEY (id),
    KEY purchase_id (purchase_id),
    KEY item_id (item_id),
    KEY decision_by (decision_by),
    CONSTRAINT purchase_lines_ibfk_1 FOREIGN KEY (decision_by) REFERENCES users (id),
    CONSTRAINT purchase_lines_ibfk_2 FOREIGN KEY (item_id) REFERENCES items (id),
    CONSTRAINT purchase_lines_ibfk_3 FOREIGN KEY (purchase_id) REFERENCES purchases (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 15. 供应商送货单表（支持送货、核验、退回更正与双方手写签字）
CREATE TABLE IF NOT EXISTS deliveries (
    id BIGINT NOT NULL AUTO_INCREMENT,
    document VARCHAR(80) NOT NULL,
    supplier_dept_id BIGINT NULL,
    supplier_name VARCHAR(80) NOT NULL,
    supplier_user_id BIGINT NOT NULL,
    purchase_id BIGINT NULL,
    status VARCHAR(24) NOT NULL DEFAULT '待验收',
    version BIGINT NOT NULL DEFAULT 1,
    delivered_at DATETIME NOT NULL,
    note VARCHAR(300) NOT NULL DEFAULT '',
    reject_reason VARCHAR(300) NOT NULL DEFAULT '',
    inspector_id BIGINT NULL,
    inspected_at DATETIME NULL,
    supplier_sign_user_id BIGINT NULL,
    supplier_sign_name VARCHAR(80) NULL,
    supplier_signature TEXT NULL,
    supplier_signed_at DATETIME NULL,
    supplier_sign_version BIGINT NULL,
    keeper_sign_user_id BIGINT NULL,
    keeper_sign_name VARCHAR(80) NULL,
    keeper_signature TEXT NULL,
    keeper_signed_at DATETIME NULL,
    keeper_sign_version BIGINT NULL,
    posted_at DATETIME NULL,
    created DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY document (document),
    KEY ix_deliveries_status (status),
    KEY ix_deliveries_time (delivered_at),
    KEY supplier_dept_id (supplier_dept_id),
    KEY supplier_user_id (supplier_user_id),
    KEY purchase_id (purchase_id),
    KEY inspector_id (inspector_id),
    KEY supplier_sign_user_id (supplier_sign_user_id),
    KEY keeper_sign_user_id (keeper_sign_user_id),
    CONSTRAINT deliveries_ibfk_1 FOREIGN KEY (inspector_id) REFERENCES users (id),
    CONSTRAINT deliveries_ibfk_2 FOREIGN KEY (keeper_sign_user_id) REFERENCES users (id),
    CONSTRAINT deliveries_ibfk_3 FOREIGN KEY (supplier_dept_id) REFERENCES departments (id),
    CONSTRAINT deliveries_ibfk_4 FOREIGN KEY (supplier_sign_user_id) REFERENCES users (id),
    CONSTRAINT deliveries_ibfk_5 FOREIGN KEY (supplier_user_id) REFERENCES users (id),
    CONSTRAINT fk_deliveries_purchase_id FOREIGN KEY (purchase_id) REFERENCES purchases (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 16. 供应商送货明细行表
CREATE TABLE IF NOT EXISTS delivery_lines (
    id BIGINT NOT NULL AUTO_INCREMENT,
    delivery_id BIGINT NOT NULL,
    purchase_line_id BIGINT NULL,
    item_id BIGINT NOT NULL,
    qty DECIMAL(18, 4) NOT NULL,
    accepted_qty DECIMAL(18, 4) NULL,
    cost DECIMAL(18, 6) NOT NULL,
    batch VARCHAR(80) NOT NULL DEFAULT '',
    expiry DATE NULL,
    warehouse_id BIGINT NULL,
    shelf_id BIGINT NULL,
    remark VARCHAR(200) NOT NULL DEFAULT '',
    PRIMARY KEY (id),
    KEY delivery_id (delivery_id),
    KEY purchase_line_id (purchase_line_id),
    KEY item_id (item_id),
    KEY warehouse_id (warehouse_id),
    KEY shelf_id (shelf_id),
    CONSTRAINT delivery_lines_ibfk_1 FOREIGN KEY (delivery_id) REFERENCES deliveries (id) ON DELETE CASCADE,
    CONSTRAINT delivery_lines_ibfk_2 FOREIGN KEY (item_id) REFERENCES items (id),
    CONSTRAINT delivery_lines_ibfk_3 FOREIGN KEY (shelf_id) REFERENCES shelves (id),
    CONSTRAINT delivery_lines_ibfk_4 FOREIGN KEY (warehouse_id) REFERENCES warehouses (id),
    CONSTRAINT fk_delivery_lines_purchase_line_id FOREIGN KEY (purchase_line_id) REFERENCES purchase_lines (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 17. 通知邮箱配置表（用于送货交接等消息提醒）
CREATE TABLE IF NOT EXISTS mail_settings (
    id BIGINT NOT NULL AUTO_INCREMENT,
    enabled TINYINT(1) NOT NULL DEFAULT 0,
    smtp_host VARCHAR(120) NOT NULL DEFAULT 'smtp.qq.com',
    smtp_port BIGINT NOT NULL DEFAULT 465,
    use_ssl TINYINT(1) NOT NULL DEFAULT 1,
    sender_name VARCHAR(80) NOT NULL DEFAULT 'JQ 物资管理系统',
    sender_email VARCHAR(120) NOT NULL DEFAULT '',
    auth_code VARCHAR(256) NOT NULL DEFAULT '',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by BIGINT NULL,
    PRIMARY KEY (id),
    KEY updated_by (updated_by),
    CONSTRAINT mail_settings_ibfk_1 FOREIGN KEY (updated_by) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- =============================================================================
-- 基础必选数据（幂等写入）
-- =============================================================================

-- 标记当前迁移版本为 head
INSERT IGNORE INTO alembic_version (version_num) VALUES ('d6f2a38b9c04');

-- 默认申购终审阈值（2000 元）
INSERT INTO purchase_settings (final_threshold)
SELECT 2000.00 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM purchase_settings);

-- 物资分类唯一共享根节点
INSERT IGNORE INTO categories (name, parent_id, path)
VALUES ('默认分类', NULL, '默认分类');

-- 系统默认顶层组织分组
INSERT IGNORE INTO departments (name, parent_id, active) VALUES
    ('供应商', NULL, 1),
    ('物业', NULL, 1),
    ('酒店管理', NULL, 1);

-- 初始内置管理员账号
-- 用户名：admin
-- 初始密码：Admin@2026!JQ
-- 【安全提示】上线后请立即通过系统修改或重置此密码，或使用 ADMIN_USERNAME/ADMIN_PASSWORD 初始化自定义管理员。
INSERT IGNORE INTO users (username, password, role, name, department_id, active)
VALUES (
    'admin',
    '234fb52f870f540f162e5cdc2d8c15d0:e0ac861615d5aeccaf69ba0202d9db38284af2ec157ee1d6991804a1b89fa1efcc36b213885e000045883da33024d4ec151b6037aabdcef9cfa0d8b12f02215d',
    'admin',
    '系统管理员',
    NULL,
    1
);

SET FOREIGN_KEY_CHECKS = 1;
