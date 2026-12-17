"""Add mail_settings table for SMTP notification configuration."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c5e92a1f8b03"
down_revision: Union[str, Sequence[str], None] = "b4c8d19e5f02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "mail_settings",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="0", nullable=False),
        sa.Column(
            "smtp_host",
            sa.String(length=120),
            server_default="smtp.qq.com",
            nullable=False,
        ),
        sa.Column("smtp_port", sa.BigInteger(), server_default="465", nullable=False),
        sa.Column("use_ssl", sa.Boolean(), server_default="1", nullable=False),
        sa.Column(
            "sender_name",
            sa.String(length=80),
            server_default="JQ 物资管理系统",
            nullable=False,
        ),
        sa.Column(
            "sender_email", sa.String(length=120), server_default="", nullable=False
        ),
        sa.Column("auth_code", sa.String(length=256), server_default="", nullable=False),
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


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("mail_settings")
