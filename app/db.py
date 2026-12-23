import os
import ssl

from dotenv import load_dotenv
from sqlalchemy import (
    JSON,
    URL,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)

load_dotenv()
socket = os.getenv("DB_SOCKET")
url = URL.create(
    "mysql+pymysql",
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "3306")),
    database=os.environ["DB_NAME"],
    query={
        "charset": "utf8mb4",
        **({"unix_socket": os.path.abspath(socket)} if socket else {}),
    },
)
connect_args = {}
db_ssl = os.getenv("DB_SSL", "false").strip().lower()
if db_ssl in ("true", "1", "verify"):
    connect_args["ssl"] = ssl.create_default_context()
elif db_ssl in ("skip-verify", "require"):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    connect_args["ssl"] = ctx
elif db_ssl not in ("", "false", "0"):
    raise ValueError("DB_SSL 仅支持 false / true / verify / skip-verify / require")


connect_args["init_command"] = (
    "SET SESSION sql_mode='ONLY_FULL_GROUP_BY,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'"
)

engine = create_engine(
    url,
    pool_pre_ping=True,
    pool_size=int(os.getenv("DB_POOL_SIZE", "4")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "2")),
    connect_args=connect_args,
    hide_parameters=True,
)
metadata = MetaData()


def table(name, *columns):
    return Table(
        name,
        metadata,
        Column("id", BigInteger, primary_key=True),
        *columns,
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )


def field(name, length=80, **kwargs):
    return Column(name, String(length), nullable=False, **kwargs)


def ref(name, target, nullable=False):
    return Column(name, BigInteger, ForeignKey(target + ".id"), nullable=nullable)


def active():
    return Column("active", Boolean, nullable=False, server_default="1")


departments = table(
    "departments",
    field("name", unique=True),
    ref("parent_id", "departments", True),
    active(),
)
roles = table(
    "roles",
    field("name", unique=True),
    Column("actions", JSON, nullable=False),
    active(),
)
users = table(
    "users",
    field("username", unique=True),
    field("password", 200),
    field("role"),
    Column("name", String(80)),
    Column("email", String(120), nullable=False, server_default=""),
    ref("department_id", "departments", True),
    active(),
)
sessions = table(
    "sessions",
    ref("user_id", "users"),
    field("digest", 64, unique=True),
    Column("expires", DateTime, nullable=False),
)
categories = table(
    "categories",
    field("name"),
    ref("parent_id", "categories", True),
    field("path", 600, unique=True),
)
warehouses = table("warehouses", field("name", unique=True))
shelves = table(
    "shelves",
    ref("warehouse_id", "warehouses"),
    field("name"),
    active(),
    UniqueConstraint("warehouse_id", "name", name="uq_shelf"),
)
assignments = table(
    "assignments",
    ref("user_id", "users"),
    ref("role_id", "roles"),
    ref("warehouse_id", "warehouses", True),
    ref("shelf_id", "shelves", True),
)
audit = table(
    "access_log",
    ref("actor", "users"),
    field("action"),
    field("target", 200),
    Column("detail", JSON),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)
items = table(
    "items",
    field("code", unique=True),
    field("name", index=True),
    field("spec"),
    field("brand", server_default=""),
    field("model", server_default=""),
    field("unit", 16),
    ref("category_id", "categories"),
    Column("expiry_required", Boolean, nullable=False),
    Column("list_price", Numeric(18, 2), nullable=False, server_default="0.00"),
    Column("discount_rate", Numeric(6, 4), nullable=False, server_default="1.0000"),
    Column("discount_price", Numeric(18, 2), nullable=False, server_default="0.00"),
    Column("dept_name", String(80), nullable=False, server_default=""),
    Column("stock_status", String(16), nullable=False, server_default="正常"),
    Column("safety_stock", Numeric(18, 4), nullable=False, server_default="0"),
    Column("note", String(200), nullable=False, server_default=""),
)


def dimensions():
    return [
        ref("item_id", "items"),
        ref("warehouse_id", "warehouses"),
        field("location"),
        ForeignKeyConstraint(
            ["warehouse_id", "location"],
            ["shelves.warehouse_id", "shelves.name"],
            onupdate="CASCADE",
        ),
        field("batch"),
        field("quality"),
        Column("expiry", Date),
        Column("qty", Numeric(18, 4), nullable=False),
        Column("amount", Numeric(18, 2), nullable=False),
    ]


balances = table(
    "balances",
    *dimensions(),
    UniqueConstraint(
        "item_id", "warehouse_id", "location", "batch", "quality", name="uq_stock"
    ),
)
entries = table(
    "opening_entries",
    Column("kind", String(16), nullable=False, server_default="期初"),
    Column("document", String(80)),
    Column("recipient", String(180)),
    Column("occurred", DateTime, index=False),
    *dimensions(),
    field("request_id", 36, unique=True),
    ref("user_id", "users"),
    Column("cost", Numeric(18, 6), nullable=False),
    Column("purpose", String(200), nullable=False, server_default=""),
    Column("note", String(200), nullable=False, server_default=""),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

Index("ix_journal_time", entries.c.occurred)

deliveries = table(
    "deliveries",
    field("document", unique=True),
    ref("supplier_dept_id", "departments", True),
    field("supplier_name"),
    ref("supplier_user_id", "users"),
    ref("purchase_id", "purchases", True),
    Column("status", String(24), nullable=False, server_default="待验收"),
    Column("version", BigInteger, nullable=False, server_default="1"),
    Column("delivered_at", DateTime, nullable=False),
    Column("note", String(300), nullable=False, server_default=""),
    Column("reject_reason", String(300), nullable=False, server_default=""),
    ref("inspector_id", "users", True),
    Column("inspected_at", DateTime),
    ref("supplier_sign_user_id", "users", True),
    Column("supplier_sign_name", String(80)),
    Column("supplier_signature", Text),
    Column("supplier_signed_at", DateTime),
    Column("supplier_sign_version", BigInteger),
    ref("keeper_sign_user_id", "users", True),
    Column("keeper_sign_name", String(80)),
    Column("keeper_signature", Text),
    Column("keeper_signed_at", DateTime),
    Column("keeper_sign_version", BigInteger),
    Column("posted_at", DateTime),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

delivery_lines = table(
    "delivery_lines",
    Column(
        "delivery_id",
        BigInteger,
        ForeignKey("deliveries.id", ondelete="CASCADE"),
        nullable=False,
    ),
    ref("purchase_line_id", "purchase_lines", True),
    ref("item_id", "items"),
    Column("qty", Numeric(18, 4), nullable=False),
    Column("accepted_qty", Numeric(18, 4)),
    Column("cost", Numeric(18, 6), nullable=False),
    Column("batch", String(80), nullable=False, server_default=""),
    Column("expiry", Date),
    ref("warehouse_id", "warehouses", True),
    ref("shelf_id", "shelves", True),
    Column("remark", String(200), nullable=False, server_default=""),
)

Index("ix_deliveries_status", deliveries.c.status)
Index("ix_deliveries_time", deliveries.c.delivered_at)

purchase_settings = table(
    "purchase_settings",
    Column("final_threshold", Numeric(18, 2), nullable=False, server_default="2000.00"),
    Column("require_vice", Boolean, nullable=False, server_default="1"),
    Column("updated_at", DateTime, nullable=False, server_default=func.now()),
    ref("updated_by", "users", True),
)

purchases = table(
    "purchases",
    field("document", unique=True),
    ref("requester_id", "users"),
    ref("department_id", "departments", True),
    Column("dept_label", String(80), nullable=False, server_default=""),
    Column("urgency", String(16), nullable=False, server_default="常规"),
    Column("needed_by", Date),
    Column("reason", String(300), nullable=False, server_default=""),
    Column("status", String(24), nullable=False, server_default="待初审"),
    Column("version", BigInteger, nullable=False, server_default="1"),
    Column("threshold_snapshot", Numeric(18, 2), nullable=False, server_default="2000.00"),
    Column("reject_reason", String(300), nullable=False, server_default=""),
    ref("first_approver_id", "users", True),
    Column("first_approved_at", DateTime),
    Column("first_comment", String(300), nullable=False, server_default=""),
    ref("vice_approver_id", "users", True),
    Column("vice_approved_at", DateTime),
    Column("vice_comment", String(300), nullable=False, server_default=""),
    ref("final_approver_id", "users", True),
    Column("final_approved_at", DateTime),
    Column("final_comment", String(300), nullable=False, server_default=""),
    Column("fulfill_mode", String(24), nullable=False, server_default=""),
    ref("supplier_dept_id", "departments", True),
    Column("supplier_name", String(80), nullable=False, server_default=""),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

purchase_lines = table(
    "purchase_lines",
    Column(
        "purchase_id",
        BigInteger,
        ForeignKey("purchases.id", ondelete="CASCADE"),
        nullable=False,
    ),
    ref("item_id", "items", True),
    Column("temp_name", String(120), nullable=False, server_default=""),
    Column("temp_spec", String(120), nullable=False, server_default=""),
    Column("temp_unit", String(16), nullable=False, server_default=""),
    Column("stock_decision", String(24), nullable=False, server_default="stock"),
    ref("decision_by", "users", True),
    Column("decision_note", String(200), nullable=False, server_default=""),
    Column("requested_qty", Numeric(18, 4), nullable=False),
    Column("approved_qty", Numeric(18, 4)),
    Column("list_price", Numeric(18, 6), nullable=False, server_default="0"),
    Column("est_cost", Numeric(18, 6), nullable=False, server_default="0"),
    Column("in_catalog", Boolean, nullable=False, server_default="1"),
    Column("received_qty", Numeric(18, 4), nullable=False, server_default="0"),
    Column("remark", String(200), nullable=False, server_default=""),
)

Index("ix_purchases_status", purchases.c.status)
Index("ix_purchases_created", purchases.c.created)

mail_settings = table(
    "mail_settings",
    Column("enabled", Boolean, nullable=False, server_default="0"),
    Column("smtp_host", String(120), nullable=False, server_default="smtp.qq.com"),
    Column("smtp_port", BigInteger, nullable=False, server_default="465"),
    Column("use_ssl", Boolean, nullable=False, server_default="1"),
    Column("sender_name", String(80), nullable=False, server_default="JQ 物资管理系统"),
    Column("sender_email", String(120), nullable=False, server_default=""),
    Column("auth_code", String(256), nullable=False, server_default=""),
    Column("updated_at", DateTime, nullable=False, server_default=func.now()),
    ref("updated_by", "users", True),
)

issue_orders = table(
    "issue_orders",
    field("document", unique=True),
    ref("requester_id", "users"),
    ref("warehouse_id", "warehouses"),
    ref("department_id", "departments", True),
    ref("recipient_id", "users", True),
    Column("recipient_name", String(80), nullable=False, server_default=""),
    Column("occurred", DateTime, nullable=False),
    Column("purpose", String(200), nullable=False, server_default=""),
    Column("note", String(300), nullable=False, server_default=""),
    Column("need_approve", Boolean, nullable=False, server_default="0"),
    Column("status", String(24), nullable=False, server_default="待库管出库"),
    Column("reject_reason", String(300), nullable=False, server_default=""),
    ref("approver_id", "users", True),
    Column("approved_at", DateTime),
    Column("approve_comment", String(300), nullable=False, server_default=""),
    ref("keeper_id", "users", True),
    Column("issued_at", DateTime),
    Column("keeper_comment", String(300), nullable=False, server_default=""),
    ref("supervisor_id", "users", True),
    Column("supervised_at", DateTime),
    Column("supervise_comment", String(300), nullable=False, server_default=""),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

issue_order_lines = table(
    "issue_order_lines",
    Column(
        "order_id",
        BigInteger,
        ForeignKey("issue_orders.id", ondelete="CASCADE"),
        nullable=False,
    ),
    ref("item_id", "items"),
    ref("shelf_id", "shelves", True),
    Column("qty", Numeric(18, 4), nullable=False),
    Column("recipient_name", String(80), nullable=False, server_default=""),
    Column("use_time", String(32), nullable=False, server_default=""),
    Column("purpose", String(200), nullable=False, server_default=""),
    Column("note", String(200), nullable=False, server_default=""),
)

Index("ix_issue_orders_status", issue_orders.c.status)
Index("ix_issue_orders_created", issue_orders.c.created)

stocktakes = table(
    "stocktakes",
    field("document", unique=True),
    ref("warehouse_id", "warehouses"),
    Column("unit_name", String(120), nullable=False, server_default=""),
    Column("check_date", Date, nullable=False),
    Column("status", String(24), nullable=False, server_default="待监盘复核"),
    Column("note", String(300), nullable=False, server_default=""),
    Column("reject_reason", String(300), nullable=False, server_default=""),
    ref("checker_id", "users"),
    Column("checker_name", String(80), nullable=False, server_default=""),
    ref("supervisor_id", "users", True),
    Column("supervisor_name", String(80), nullable=False, server_default=""),
    Column("supervised_at", DateTime),
    Column("supervise_comment", String(300), nullable=False, server_default=""),
    ref("approver_id", "users", True),
    Column("approved_at", DateTime),
    Column("approve_comment", String(300), nullable=False, server_default=""),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

stocktake_lines = table(
    "stocktake_lines",
    Column(
        "stocktake_id",
        BigInteger,
        ForeignKey("stocktakes.id", ondelete="CASCADE"),
        nullable=False,
    ),
    ref("item_id", "items"),
    ref("shelf_id", "shelves", True),
    Column("dept_name", String(80), nullable=False, server_default=""),
    Column("location_label", String(120), nullable=False, server_default=""),
    Column("category_name", String(120), nullable=False, server_default=""),
    Column("asset_code", String(80), nullable=False, server_default=""),
    Column("book_qty", Numeric(18, 4), nullable=False, server_default="0"),
    Column("actual_qty", Numeric(18, 4), nullable=False, server_default="0"),
    Column("diff_qty", Numeric(18, 4), nullable=False, server_default="0"),
    Column("stock_status", String(16), nullable=False, server_default="正常"),
    Column("note", String(200), nullable=False, server_default=""),
)

Index("ix_stocktakes_status", stocktakes.c.status)
Index("ix_stocktakes_date", stocktakes.c.check_date)

monthly_checks = table(
    "monthly_checks",
    Column("year_month", String(7), nullable=False),
    Column("warehouse_id", BigInteger, nullable=False, server_default="0"),
    ref("item_id", "items"),
    Column("actual_qty", Numeric(18, 4)),
    Column("diff_reason", String(200), nullable=False, server_default=""),
    Column("checker", String(80), nullable=False, server_default=""),
    Column("supervisor", String(80), nullable=False, server_default=""),
    Column("check_date", String(20), nullable=False, server_default=""),
    ref("updated_by", "users", True),
    Column("updated_at", DateTime, nullable=False, server_default=func.now()),
    UniqueConstraint("year_month", "warehouse_id", "item_id", name="uq_monthly_check"),
)

scraps = table(
    "scraps",
    field("document", unique=True),
    ref("requester_id", "users"),
    ref("warehouse_id", "warehouses"),
    Column("dept_name", String(80), nullable=False, server_default=""),
    Column("reason", String(300), nullable=False, server_default=""),
    Column("dispose_method", String(120), nullable=False, server_default=""),
    Column("dispose_result", String(300), nullable=False, server_default=""),
    Column("status", String(24), nullable=False, server_default="待物业核实"),
    Column("reject_reason", String(300), nullable=False, server_default=""),
    ref("property_approver_id", "users", True),
    Column("property_approved_at", DateTime),
    Column("property_comment", String(300), nullable=False, server_default=""),
    ref("verify_approver_id", "users", True),
    Column("verify_approved_at", DateTime),
    Column("verify_comment", String(300), nullable=False, server_default=""),
    ref("vice_approver_id", "users", True),
    Column("vice_approved_at", DateTime),
    Column("vice_comment", String(300), nullable=False, server_default=""),
    ref("director_approver_id", "users", True),
    Column("director_approved_at", DateTime),
    Column("director_comment", String(300), nullable=False, server_default=""),
    ref("disposer_id", "users", True),
    Column("disposed_at", DateTime),
    Column("created", DateTime, nullable=False, server_default=func.now()),
)

scrap_lines = table(
    "scrap_lines",
    Column(
        "scrap_id",
        BigInteger,
        ForeignKey("scraps.id", ondelete="CASCADE"),
        nullable=False,
    ),
    ref("item_id", "items"),
    Column("qty", Numeric(18, 4), nullable=False),
    Column("purchase_date", String(20), nullable=False, server_default=""),
    Column("reason", String(200), nullable=False, server_default=""),
    Column("note", String(200), nullable=False, server_default=""),
)

Index("ix_scraps_status", scraps.c.status)
