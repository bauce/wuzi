"""Supplier deliveries, inspection and dual-signature handoff."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a3f91e72c401"
down_revision: Union[str, Sequence[str], None] = "20c5b47d9012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "deliveries",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.String(length=80), nullable=False),
        sa.Column("supplier_dept_id", sa.BigInteger(), nullable=True),
        sa.Column("supplier_name", sa.String(length=80), nullable=False),
        sa.Column("supplier_user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="待验收", nullable=False),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("delivered_at", sa.DateTime(), nullable=False),
        sa.Column("note", sa.String(length=300), server_default="", nullable=False),
        sa.Column(
            "reject_reason", sa.String(length=300), server_default="", nullable=False
        ),
        sa.Column("inspector_id", sa.BigInteger(), nullable=True),
        sa.Column("inspected_at", sa.DateTime(), nullable=True),
        sa.Column("supplier_sign_user_id", sa.BigInteger(), nullable=True),
        sa.Column("supplier_sign_name", sa.String(length=80), nullable=True),
        sa.Column("supplier_signature", sa.Text(), nullable=True),
        sa.Column("supplier_signed_at", sa.DateTime(), nullable=True),
        sa.Column("supplier_sign_version", sa.BigInteger(), nullable=True),
        sa.Column("keeper_sign_user_id", sa.BigInteger(), nullable=True),
        sa.Column("keeper_sign_name", sa.String(length=80), nullable=True),
        sa.Column("keeper_signature", sa.Text(), nullable=True),
        sa.Column("keeper_signed_at", sa.DateTime(), nullable=True),
        sa.Column("keeper_sign_version", sa.BigInteger(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created", sa.DateTime(), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["inspector_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["keeper_sign_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["supplier_dept_id"], ["departments.id"]),
        sa.ForeignKeyConstraint(["supplier_sign_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["supplier_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_deliveries_status", "deliveries", ["status"], unique=False)
    op.create_index("ix_deliveries_time", "deliveries", ["delivered_at"], unique=False)

    op.create_table(
        "delivery_lines",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("delivery_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("accepted_qty", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("cost", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("batch", sa.String(length=80), server_default="", nullable=False),
        sa.Column("expiry", sa.Date(), nullable=True),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=True),
        sa.Column("shelf_id", sa.BigInteger(), nullable=True),
        sa.Column("remark", sa.String(length=200), server_default="", nullable=False),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["deliveries.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.ForeignKeyConstraint(["shelf_id"], ["shelves.id"]),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"]),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("delivery_lines")
    op.drop_index("ix_deliveries_time", table_name="deliveries")
    op.drop_index("ix_deliveries_status", table_name="deliveries")
    op.drop_table("deliveries")
