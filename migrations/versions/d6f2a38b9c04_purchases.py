"""Add purchases workflow tables and link deliveries to purchase orders."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d6f2a38b9c04"
down_revision: Union[str, Sequence[str], None] = "c5e92a1f8b03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "purchase_settings",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "final_threshold",
            sa.Numeric(precision=18, scale=2),
            server_default="2000.00",
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.execute(
        "INSERT INTO purchase_settings (final_threshold) VALUES (2000.00)"
    )

    op.create_table(
        "purchases",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.String(length=80), nullable=False),
        sa.Column("requester_id", sa.BigInteger(), nullable=False),
        sa.Column("department_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "urgency", sa.String(length=16), server_default="常规", nullable=False
        ),
        sa.Column("needed_by", sa.Date(), nullable=True),
        sa.Column("reason", sa.String(length=300), server_default="", nullable=False),
        sa.Column(
            "status", sa.String(length=24), server_default="待初审", nullable=False
        ),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column(
            "threshold_snapshot",
            sa.Numeric(precision=18, scale=2),
            server_default="2000.00",
            nullable=False,
        ),
        sa.Column(
            "reject_reason", sa.String(length=300), server_default="", nullable=False
        ),
        sa.Column("first_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("first_approved_at", sa.DateTime(), nullable=True),
        sa.Column(
            "first_comment", sa.String(length=300), server_default="", nullable=False
        ),
        sa.Column("final_approver_id", sa.BigInteger(), nullable=True),
        sa.Column("final_approved_at", sa.DateTime(), nullable=True),
        sa.Column(
            "final_comment", sa.String(length=300), server_default="", nullable=False
        ),
        sa.Column(
            "fulfill_mode", sa.String(length=24), server_default="", nullable=False
        ),
        sa.Column("supplier_dept_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "supplier_name", sa.String(length=80), server_default="", nullable=False
        ),
        sa.Column(
            "created", sa.DateTime(), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["department_id"], ["departments.id"]),
        sa.ForeignKeyConstraint(["final_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["first_approver_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["supplier_dept_id"], ["departments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_purchases_status", "purchases", ["status"])
    op.create_index("ix_purchases_created", "purchases", ["created"])

    op.create_table(
        "purchase_lines",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("purchase_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "temp_name", sa.String(length=120), server_default="", nullable=False
        ),
        sa.Column(
            "temp_spec", sa.String(length=120), server_default="", nullable=False
        ),
        sa.Column(
            "temp_unit", sa.String(length=16), server_default="", nullable=False
        ),
        sa.Column(
            "stock_decision",
            sa.String(length=24),
            server_default="stock",
            nullable=False,
        ),
        sa.Column("decision_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "decision_note", sa.String(length=200), server_default="", nullable=False
        ),
        sa.Column("requested_qty", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("approved_qty", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column(
            "est_cost",
            sa.Numeric(precision=18, scale=6),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "received_qty",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column("remark", sa.String(length=200), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["decision_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(
            ["purchase_id"], ["purchases.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )

    op.add_column(
        "deliveries", sa.Column("purchase_id", sa.BigInteger(), nullable=True)
    )
    op.create_foreign_key(
        "fk_deliveries_purchase_id",
        "deliveries",
        "purchases",
        ["purchase_id"],
        ["id"],
    )
    op.add_column(
        "delivery_lines",
        sa.Column("purchase_line_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_delivery_lines_purchase_line_id",
        "delivery_lines",
        "purchase_lines",
        ["purchase_line_id"],
        ["id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "fk_delivery_lines_purchase_line_id", "delivery_lines", type_="foreignkey"
    )
    op.drop_column("delivery_lines", "purchase_line_id")
    op.drop_constraint("fk_deliveries_purchase_id", "deliveries", type_="foreignkey")
    op.drop_column("deliveries", "purchase_id")
    op.drop_table("purchase_lines")
    op.drop_index("ix_purchases_created", table_name="purchases")
    op.drop_index("ix_purchases_status", table_name="purchases")
    op.drop_table("purchases")
    op.drop_table("purchase_settings")
