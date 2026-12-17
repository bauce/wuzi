"""Add user email column for QQ email notifications."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b4c8d19e5f02"
down_revision: Union[str, Sequence[str], None] = "a3f91e72c401"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "users",
        sa.Column("email", sa.String(length=120), server_default="", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("users", "email")
