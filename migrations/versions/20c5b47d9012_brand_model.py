"""Keep specification, brand and model independent."""

from alembic import op
import sqlalchemy as sa

revision = "20c5b47d9012"
down_revision = "c242450ba731"
branch_labels = None
depends_on = None


def upgrade():
    for key in ("brand", "model"):
        op.add_column(
            "items", sa.Column(key, sa.String(80), nullable=False, server_default="")
        )


def downgrade():
    for key in ("model", "brand"):
        op.drop_column("items", key)
