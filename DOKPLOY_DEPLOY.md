# JQ 物资库存管理系统 · Dokploy 部署手册（外部 MySQL 版）

本手册指导你在 **Dokploy** 平台上通过根目录 [Dockerfile](Dockerfile) 构建并部署 **JQ 物资库存管理系统**（前后端一体镜像，连接外部 MySQL 8.0 / 8.4 数据库）。

---

## 1. 部署架构与前提条件

| 组件 | 要求 | 说明 |
| :--- | :--- | :--- |
| 应用容器 | 镜像内含 Vue 3 静态前端 + FastAPI 后端 | 监听容器端口 `8000`（可通过 `PORT` 修改） |
| 外部数据库 | **MySQL 8.0 或 8.4** | 字符集 `utf8mb4`，排序规则 `utf8mb4_0900_ai_ci` |
| 网络互通 | Dokploy 宿主机 / 容器网络可访问外部 MySQL | 确保安全组/防火墙放行外部 MySQL 端口（默认 `3306`） |
| 域名与 HTTPS | 推荐通过 Dokploy (Traefik) 绑定域名并开启 HTTPS | 若临时仅用 HTTP 访问，需将 `COOKIE_SECURE` 设为 `false` |

> **时区说明**：容器镜像已内置 `tzdata` 并默认设置 `TZ=Asia/Shanghai`，业务时间、效期校验及流水记录均按北京时间处理。

---

## 2. 外部数据库准备与初始化（二选一）

先在你的外部 MySQL 实例上创建独立数据库与业务账号：

```sql
CREATE DATABASE IF NOT EXISTS jq_stock
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'jq_app'@'%' IDENTIFIED BY '请替换为强密码';
GRANT ALL PRIVILEGES ON jq_stock.* TO 'jq_app'@'%';
FLUSH PRIVILEGES;
```

### 方式 A：手动执行初始化 SQL（推荐，可同时灌入酒店测试数据）

1. **初始化表结构与基础数据**（必选）：
   ```bash
   mysql -h <外部MySQL地址> -P 3306 -u jq_app -p jq_stock < sql/01_init_schema.sql
   ```
   - 会创建全部 14 张业务表及 `alembic_version`（版本标记为 `b4c8d19e5f02`）。
   - 自动初始化：`默认分类` 根节点、`供应商`/`物业`/`酒店管理` 顶层部门、默认管理员 `admin`（初始密码 `Admin@2026!JQ`）。

2. **导入酒店物资管理全类型测试数据**（可选，仅用于测试环境）：
   ```bash
   mysql -h <外部MySQL地址> -P 3306 -u jq_app -p jq_stock < sql/02_seed_hotel_test_data.sql
   ```
   - 包含 3 级部门、9 种角色、11 个不同权限测试账号、5 个酒店库房、23 个货架、3 级分类树、36 种酒店物资、期初/入库/领用/移出/移入全类型流水及授权审计日志。

### 方式 B：空库自动迁移（适合直接上线全新生产空库）

不手动执行 SQL，直接保持 `jq_stock` 为空库，并在 Dokploy 环境变量中设置：
- `AUTO_MIGRATE=true`
- `ADMIN_USERNAME=admin`（或自定义用户名）
- `ADMIN_PASSWORD=<建议设置强密码>`

容器首次启动时会自动执行 `alembic upgrade head` 建表并创建初始管理员账号。

---

## 3. 环境变量配置说明

### 3.1 参数明细表

| 变量名 | 是否必填 | 默认值 | 说明与填写建议 |
| :--- | :---: | :--- | :--- |
| `DB_HOST` | **必填** | `127.0.0.1` | 外部 MySQL 主机名或 IP（如 `mysql.example.com` 或内网 IP） |
| `DB_PORT` | 选填 | `3306` | 外部 MySQL 端口号 |
| `DB_USER` | **必填** | — | 数据库用户名（如 `jq_app`） |
| `DB_PASSWORD` | **必填** | — | 数据库密码 |
| `DB_NAME` | **必填** | — | 数据库名（如 `jq_stock`） |
| `DB_SOCKET` | 选填 | 空 | **外部数据库必须留空**（不填或设为空值） |
| `DB_SSL` | 选填 | `false` | 云数据库 TLS 开关：`false`（明文）、`true`/`verify`（校验证书）、`skip-verify`/`require`（加密但跳过自签证书校验） |
| `DB_POOL_SIZE` | 选填 | `4` | 每个 Uvicorn worker 的常驻连接池大小 |
| `DB_MAX_OVERFLOW` | 选填 | `2` | 每个 worker 的最大溢出连接数（总连接上限 ≈ `WORKERS × (DB_POOL_SIZE + DB_MAX_OVERFLOW)`） |
| `COOKIE_SECURE` | **建议必填** | `true` | **HTTPS 域名填 `true`；临时纯 HTTP 访问（如 `http://IP:8000`）务必填 `false`**，否则浏览器拒收会话 Cookie 导致无法登录 |
| `AUTO_MIGRATE` | 选填 | `true` | 容器启动时是否自动运行 `alembic upgrade head`（导入过 `01_init_schema.sql` 时也会安全跳过） |
| `ADMIN_USERNAME` | 选填 | — | 空库自动初始化管理员用户名；若已存在同名账号或已导入 `01_init_schema.sql` 则自动跳过 |
| `ADMIN_PASSWORD` | 选填 | — | 初始管理员密码；建议首次部署完成后删除或留空 |
| `PORT` | 选填 | `8000` | 容器内应用监听端口（需与 Dokploy 端口映射一致） |
| `WORKERS` | 选填 | `2` | Uvicorn 工作进程数（一般 `2`~`4` 即可） |
| `TZ` | 选填 | `Asia/Shanghai` | 时区设置（Dockerfile 已默认设为上海时间） |

### 3.2 Dokploy 环境变量一键复制模板

可直接粘贴到 Dokploy **Environment**（Raw / `.env` 模式）并按实际值修改：

```dotenv
DB_HOST=your-external-mysql-host
DB_PORT=3306
DB_USER=jq_app
DB_PASSWORD=replace-with-strong-db-password
DB_NAME=jq_stock
DB_SOCKET=
DB_SSL=false
DB_POOL_SIZE=4
DB_MAX_OVERFLOW=2

COOKIE_SECURE=true
AUTO_MIGRATE=true
ADMIN_USERNAME=admin
ADMIN_PASSWORD=ReplaceWithStrongAdminPass123

PORT=8000
WORKERS=2
```

---

## 4. Dokploy 控制台部署步骤

1. **创建项目与服务**
   - 登录 Dokploy → 进入目标 Project → 点击 **Create Service** → 选择 **Application**。
   - 命名服务（例如 `jq-stock`）。

2. **配置源码与构建方式（Build Type）**
   - **Provider**：选择 Git 仓库（GitHub / GitLab / Gitea 等），指定分支与仓库根目录 `/`（或上传压缩包/本地 Git）。
   - **Build Type**：选择 **Dockerfile**。
   - **Docker File**：`Dockerfile`（默认根目录），**Docker Context Path**：`.`。
   - *(注：镜像采用两阶段构建，Stage 1 使用 Node 22 自动执行 `npm ci && npm run build` 编译前端，Stage 2 使用 Python 3.12-slim 运行后端并提供静态资源。)*

3. **填写环境变量（Environment）**
   - 切换到 **Environment** 标签页，填入第 3.2 节的环境变量模板并保存。
   - 如已提前导入 `sql/01_init_schema.sql`，`ADMIN_USERNAME` 与 `ADMIN_PASSWORD` 可留空；或保留用于幂等确保管理员存在。

4. **配置域名与端口（Domains）**
   - 进入 **Domains** 标签页 → **Add Domain**。
   - **Host**：填写你的访问域名（如 `stock.your-hotel.com`）。
   - **Container Port**：填写 **`8000`**（需与 `PORT` 变量一致）。
   - **HTTPS**：建议开启 **Let's Encrypt** 自动证书（此时 `COOKIE_SECURE=true`）。
   - *(若暂未配置域名、先用 `http://服务器IP:端口` 验证，请在 **Advanced → Ports** 映射 `8000`，并将环境变量 `COOKIE_SECURE` 临时改为 `false`。)*

5. **配置健康检查（可选，推荐）**
   - Dockerfile 已内置 `HEALTHCHECK`，若在 Dokploy / Traefik 中配置健康检查路径，请填：
     - **Path**：`/api/health`
     - **Port**：`8000`
     - 正常返回 HTTP `200` 及 `{"status": "ok"}`（数据库不通时返回 `503`）。

6. **部署与启动核验**
   - 点击 **Deploy**，等待镜像构建与容器启动完成。
   - 查看 **Logs**，确认出现如下日志且无数据库报错：
     ```text
     [entrypoint] Running database migrations (alembic upgrade head)...
     [entrypoint] Starting uvicorn on 0.0.0.0:8000 (workers=2)...
     ```
   - 浏览器访问 `https://你的域名/api/health` 验证返回 `{"status":"ok"}`，再访问首页登录系统。

---

## 5. 测试数据账号与功能验证清单

若导入了 `sql/02_seed_hotel_test_data.sql`，除管理员 `admin`（密码 `Admin@2026!JQ`）外，可使用以下 **11 个全类型测试账号**（统一密码：**`HotelDemo@2026`**）验证各项权限与业务场景：

| 登录账号 | 姓名 | 账号类型 / 授权范围 | 重点验证场景 |
| :--- | :--- | :--- | :--- |
| `admin` | 系统管理员 | 内置 `admin`（密码 `Admin@2026!JQ`） | 全局所有操作、部门/人员/角色/日志管理 |
| `hotel_viewer` | 周见（全库只读） | 内置 `viewer` 全库只读 | 可查全库余额/流水/档案，**不可见金额与成本**，无任何写入按钮 |
| `hotel_store` | 林晓 | 多仓叠加授权：<br>• 中心总仓（总仓管理员，含金额成本）<br>• 客房布草仓（分仓操作员，无金额成本）<br>• 餐饮冷链与干货仓（分仓操作员，无金额成本） | 测试**跨仓移库**、多行入库模板导入、**同人不同仓的金额成本可见性隔离** |
| `hotel_linen` | 陈晨 | 客房布草仓（分仓操作员 + 部门领班） | 布草出库领用、查同单明细 `LY-202612050002`、无金额成本列 |
| `hotel_chef` | 方宁 | 餐饮冷链与干货仓（分仓操作员） | 查看**临期牛奶**（5天后到期）与**过期黄油**（验证过期批次领用/移库被拦截）、小数重量 `kg` 流水 |
| `hotel_repair` | 周岩 | 工程维修仓（分仓操作员）+ 保洁分仓 `E01 清洁化料`（货架专管员） | 测试**整仓权限 + 单货架权限**组合、同仓移架 `YK-202612080003` |
| `hotel_finance` | 吴静 | 全单位（财务核算员） | 全局查看各仓数量、**单位成本与金额汇总**，无出入库写权限 |
| `hotel_catalog` | 张悦 | 全单位（物资档案管理员） | 新增分类树节点、维护物资档案品牌/型号（包括零库存新品 `HT-036`）、新增库房 |
| `hotel_front` | 沈月 | 中心总仓（普通员工）+ `A03 客房备品`（货架专管员） | 单货架领用与权限边界检查 |
| `hotel_hr` | 赵敏 | 全单位（人事与授权专员） | 部门启停、人员新建/启停/重置密码、角色复制、授权日志审计 |
| `hotel_inactive` | 李明（已离职） | `active=0` 停用账号 | 登录应直接拒绝（提示账号或密码错误） |
| `hotel_unassigned` | 王强（未授权） | 在职但无任何授权 | 登录后仅看到空工作台、无库房数据 |
| `hotel_supplier` | 陆远（鲜禾配送） | 鲜禾食品配送（供应商经办人） | 进入「送货交接」发起送货单、修改待更正单据 `SH-202612-002`、对 `SH-202612-003` 查看或供方手写签字 |

> **典型数据验证点**：
> - **清零库存**：`HT-004 独立包装浴帽` 在 `中心总仓 / 默认库位` 已被领空（`qty = 0`），「库存总览」中自动隐藏该 0 库存行，但在「出入库管理 → 物资流水」中仍可追溯 `期初 +100` 与 `领用 -100`。
> - **停用节点**：部门中的 `筹建临时组（已撤销）`、角色中的 `旧版临时盘点员`、货架中的 `A99 暂存待检区` 均为停用状态，不会出现在新建业务的可用选项中。

---

## 6. 正式上线前清理与常见问题排查

### 上线前安全检查
1. 若正式环境误导入过测试数据，**请勿直接手工删表清理**，建议重建空库 `jq_stock` 并仅导入 `sql/01_init_schema.sql`（或用 `AUTO_MIGRATE=true` 初始化）。
2. 修改或重置默认 `admin` 的初始密码 `Admin@2026!JQ`。
3. 如使用 `ADMIN_USERNAME`/`ADMIN_PASSWORD` 初始化完管理员，建议在 Dokploy 环境变量中清空 `ADMIN_PASSWORD`。

### 常见问题排查（FAQ）
- **Q1：输入正确账号密码后点击登录没有反应，或刷新后退回登录页？**
  - 检查访问协议是否为 HTTPS。若当前通过 `http://IP:端口` 访问，必须设置 `COOKIE_SECURE=false`；开启 HTTPS 域名后改回 `COOKIE_SECURE=true`。
- **Q2：启动报错 `Can't connect to MySQL server` 或 `Plugin caching_sha2_password` / TLS 错误？**
  - 确认 `DB_SOCKET=` 为空。
  - 确认外部 MySQL 允许 Dokploy 宿主机 IP 连接（用户 host 建议为 `%` 或精确网段）。
  - 若外部云数据库强制要求 TLS 但无公网 CA 证书，设置 `DB_SSL=skip-verify`。
- **Q3：容器日志报 `ZoneInfoNotFoundError: 'No time zone found with key Asia/Shanghai'`？**
  - 请使用本仓库最新的 [Dockerfile](Dockerfile) 重新构建镜像，其中已安装 `tzdata`。
- **Q4：容器重启后报 `alembic` 表已存在错误？**
  - 请确认使用 `sql/01_init_schema.sql` 初始化（它会自动写入 `alembic_version` 记录）；若是自建表结构但缺少 `alembic_version`，需核对当前版本并执行 `alembic stamp b4c8d19e5f02`。
