"""Add Excel workflows, 3-tier purchase approval, issue orders, stocktake, monthly checks, and scraps."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e7a1b2c3d405"
down_revision: Union[str, Sequence[str], None] = "d6f2a38b9c04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # items pricing / dept / status / safety_stock / note
    op.add_column("items", sa.Column("list_price", sa.Numeric(18, 2), server_default="0.00", nullable=False))
    op.add_column("items", sa.Column("discount_rate", sa.Numeric(6, 4), server_default="1.0000", nullable=False))
    op.add_column("items", sa.Column("discount_price", sa.Numeric(18, 2), server_default="0.00", nullable=False))
    op.add_column("items", sa.Column("dept_name", sa.String(80), server_default="", nullable=False))
    op.add_column("items", sa.Column("stock_status", sa.String(16), server_default="正常", nullable=False))
    op.add_column("items", sa.Column("safety_stock", sa.Numeric(18, 4), server_default="0", nullable=False))
    op.add_column("items", sa.Column("note", sa.String(200), server_default="", nullable=False))

    # opening_entries purpose / note
    op.add_column("opening_entries", sa.Column("purpose", sa.String(200), server_default="", nullable=False))
    op.add_column("opening_entries", sa.Column("note", sa.String(200), server_default="", nullable=False))

    # purchase_settings require_vice
    op.add_column("purchase_settings", sa.Column("require_vice", sa.Boolean(), server_default="1", nullable=False))

    # purchases dept_label + vice tier
    op.add_column("purchases", sa.Column("dept_label", sa.String(80), server_default="", nullable=False))
    op.add_column("purchases", sa.Column("vice_approver_id", sa.BigInteger(), nullable=True))
    op.add_column("purchases", sa.Column("vice_approved_at", sa.DateTime(), nullable=True))
    op.add_column("purchases", sa.Column("vice_comment", sa.String(300), server_default="", nullable=False))
    op.create_foreign_key("fk_purchases_vice_approver_id", "purchases", "users", ["vice_approver_id"], ["id"])

    # purchase_lines list_price + in_catalog
    op.add_column("purchase_lines", sa.Column("list_price", sa.Numeric(18, 6), server_default="0", nullable=False))
    op.add_column("purchase_lines", sa.Column("in_catalog", sa.Boolean(), server_default="1", nullable=False))

    # issue_orders & lines
    op.create_table(
        "issue_orders",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.String(80), nullable=False),
        sa.Column("requester_id", sa.BigInteger(), nullable=False),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=False),
        sa.Column("department_id", sa.BigInteger(), nullable=True),
        sa.Column("recipient_id", sa.BigInteger(), nullable=True),
        sa.Column("recipient_name", sa.String(80), server_default="", nullable=False),
        sa.Column("occurred", sa.DateTime(), nullable=False),
        sa.Column("purpose", sa.String(200), server_default="", nullable=False),
        sa.Column("note", sa.String(300), server_default="", nullable=False),
        sa.Column("need_approve", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("status", sa.String(24), server_default="待库管出库", nullable=False),
        sa.Column("reject_reason", sa.String(300), server_default="", nullable=False),
        sa.Column("approver_id", sa.BigInteger(), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("approve_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("keeper_id", sa.BigInteger(), nullable=True),
        sa.Column("issued_at", sa.DateTime(), nullable=True),
        sa.Column("keeper_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("supervisor_id", sa.BigInteger(), nullable=True),
        sa.Column("supervised_at", sa.DateTime(), nullable=True),
        sa.Column("supervise_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("created", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["department_id"], ["departments.id"]),
        sa.ForeignKeyConstraint(["keeper_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["supervisor_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_issue_orders_status", "issue_orders", ["status"])
    op.create_index("ix_issue_orders_created", "issue_orders", ["created"])

    op.create_table(
        "issue_order_lines",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("shelf_id", sa.BigInteger(), nullable=True),
        sa.Column("qty", sa.Numeric(18, 4), nullable=False),
        sa.Column("recipient_name", sa.String(80), server_default="", nullable=False),
        sa.Column("use_time", sa.String(32), server_default="", nullable=False),
        sa.Column("purpose", sa.String(200), server_default="", nullable=False),
        sa.Column("note", sa.String(200), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["issue_orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shelf_id"], ["shelves.id"]),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )

    # stocktakes & lines
    op.create_table(
        "stocktakes",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.String(80), nullable=False),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=False),
        sa.Column("unit_name", sa.String(120), server_default="", nullable=False),
        sa.Column("check_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), server_default="待监盘复核", nullable=False),
        sa.Column("note", sa.String(300), server_default="", nullable=False),
        sa.Column("reject_reason", sa.String(300), server_default="", nullable=False),
        sa.Column("checker_id", sa.BigInteger(), nullable=False),
        sa.Column("checker_name", sa.String(80), server_default="", nullable=False),
        sa.Column("supervisor_id", sa.BigInteger(), nullable=True),
        sa.Column("supervisor_name", sa.String(80), server_default="", nullable=False),
        sa.Column("supervised_at", sa.DateTime(), nullable=True),
        sa.Column("supervise_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("approver_id", sa.BigInteger(), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("approve_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("created", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["checker_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["supervisor_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_stocktakes_status", "stocktakes", ["status"])
    op.create_index("ix_stocktakes_date", "stocktakes", ["check_date"])

    op.create_table(
        "stocktake_lines",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("stocktake_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("shelf_id", sa.BigInteger(), nullable=True),
        sa.Column("dept_name", sa.String(80), server_default="", nullable=False),
        sa.Column("location_label", sa.String(120), server_default="", nullable=False),
        sa.Column("category_name", sa.String(120), server_default="", nullable=False),
        sa.Column("asset_code", sa.String(80), server_default="", nullable=False),
        sa.Column("book_qty", sa.Numeric(18, 4), server_default="0", nullable=False),
        sa.Column("actual_qty", sa.Numeric(18, 4), server_default="0", nullable=False),
        sa.Column("diff_qty", sa.Numeric(18, 4), server_default="0", nullable=False),
        sa.Column("stock_status", sa.String(16), server_default="正常", nullable=False),
        sa.Column("note", sa.String(200), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(["shelf_id"], ["shelves.id"]),
        sa.ForeignKeyConstraint(["stocktake_id"], ["stocktakes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )

    # monthly_checks
    op.create_table(
        "monthly_checks",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("year_month", sa.String(7), nullable=False),
        sa.Column("warehouse_id", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("actual_qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("diff_reason", sa.String(200), server_default="", nullable=False),
        sa.Column("checker", sa.String(80), server_default="", nullable=False),
        sa.Column("supervisor", sa.String(80), server_default="", nullable=False),
        sa.Column("check_date", sa.String(20), server_default="", nullable=False),
        sa.Column("updated_by", sa.BigInteger(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("year_month", "warehouse_id", "item_id", name="uq_monthly_check"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )

    # scraps & lines
    op.create_table(
        "scraps",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.String(80), nullable=False),
        sa.Column("requester_id", sa.BigInteger(), nullable=False),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=False),
        sa.Column("dept_name", sa.String(80), server_default="", nullable=False),
        sa.Column("reason", sa.String(300), server_default="", nullable=False),
        sa.Column("dispose_method", sa.String(120), server_default="", nullable=False),
        sa.Column("dispose_result", sa.String(300), server_default="", nullable=False),
        sa.Column("status", sa.String(24), server_default="待物业核实", nullable=False),
        sa.Column("reject_reason", sa.String(300), server_default="", nullable=False),
        sa.Column("property_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("property_approved_at", sa.DateTime(), nullable=True),
        sa.Column("property_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("verify_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("verify_approved_at", sa.DateTime(), nullable=True),
        sa.Column("verify_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("vice_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("vice_approved_at", sa.DateTime(), nullable=True),
        sa.Column("vice_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("director_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("director_approved_at", sa.DateTime(), nullable=True),
        sa.Column("director_comment", sa.String(300), server_default="", nullable=False),
        sa.Column("disposer_id", sa.BigInteger(), nullable=True),
        sa.Column("disposed_at", sa.DateTime(), nullable=True),
        sa.Column("created", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["director_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["disposer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["property_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["verify_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["vice_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_scraps_status", "scraps", ["status"])

    op.create_table(
        "scrap_lines",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("scrap_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("qty", sa.Numeric(18, 4), nullable=False),
        sa.Column("purchase_date", sa.String(20), server_default="", nullable=False),
        sa.Column("reason", sa.String(200), server_default="", nullable=False),
        sa.Column("note", sa.String(200), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(["scrap_id"], ["scraps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    op.drop_table("scrap_lines")
    op.drop_index("ix_scraps_status", table_name="scraps")
    op.drop_table("scraps")
    op.drop_table("monthly_checks")
    op.drop_table("stocktake_lines")
    op.drop_index("ix_stocktakes_date", table_name="stocktakes")
    op.drop_index("ix_stocktakes_status", table_name="stocktakes")
    op.drop_table("stocktakes")
    op.drop_table("issue_order_lines")
    op.drop_index("ix_issue_orders_created", table_name="issue_orders")
    op.drop_index("ix_issue_orders_status", table_name="issue_orders")
    op.drop_table("issue_orders")
    op.drop_column("purchase_lines", "in_catalog")
    op.drop_column("purchase_lines", "list_price")
    op.drop_constraint("fk_purchases_vice_approver_id", "purchases", type_="foreignkey")
    op.drop_column("purchases", "vice_comment")
    op.drop_column("purchases", "vice_approved_at")
    op.drop_column("purchases", "vice_approver_id")
    op.drop_column("purchases", "dept_label")
    op.drop_column("purchase_settings", "require_vice")
    op.drop_column("opening_entries", "note")
    op.drop_column("opening_entries", "purpose")
    op.drop_column("items", "note")
    op.drop_column("items", "safety_stock")
    op.drop_column("items", "stock_status")
    op.drop_column("items", "dept_name")
    op.drop_column("items", "discount_price")
    op.drop_column("items", "discount_rate")
    op.drop_column("items", "list_price")
