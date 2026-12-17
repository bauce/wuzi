"""Stock journal, hotel organization and warehouse defaults."""

from alembic import op
import sqlalchemy as sa

revision = "c242450ba731"
down_revision = "9b47a51cb101"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "opening_entries",
        sa.Column("kind", sa.String(16), nullable=False, server_default="期初"),
    )
    op.add_column("opening_entries", sa.Column("document", sa.String(80)))
    op.add_column("opening_entries", sa.Column("recipient", sa.String(180)))
    op.add_column("opening_entries", sa.Column("occurred", sa.DateTime()))
    op.create_index("ix_journal_time", "opening_entries", ["occurred"])
    db = op.get_bind()
    db.execute(
        sa.text("UPDATE opening_entries SET occurred=created WHERE occurred IS NULL")
    )
    # Retain non-demo narrow assignments. The new UI only creates warehouse grants.
    db.execute(
        sa.text("""UPDATE assignments a JOIN users u ON u.id=a.user_id
        SET a.shelf_id=NULL WHERE u.username IN ('hotel_front','hotel_repair')
        AND u.name LIKE '示例 · %' AND EXISTS (SELECT 1 FROM access_log WHERE action='demo.add')""")
    )
    root = db.scalar(
        sa.text(
            "SELECT id FROM departments WHERE name='示例 · 云栖宾馆' AND parent_id IS NULL"
        )
    )
    for name in ("供应商", "物业", "酒店管理"):
        if not db.scalar(
            sa.text("SELECT id FROM departments WHERE name=:n"), {"n": name}
        ):
            db.execute(
                sa.text("INSERT INTO departments(name) VALUES (:n)"), {"n": name}
            )
    if root and db.scalar(
        sa.text("SELECT id FROM access_log WHERE action='demo.add' LIMIT 1")
    ):
        db.execute(
            sa.text("""UPDATE departments d JOIN departments p ON p.name='物业'
             SET d.parent_id=p.id WHERE d.parent_id=:root AND d.name IN ('示例 · 工程部','示例 · 仓储部')"""),
            {"root": root},
        )
        db.execute(
            sa.text("""UPDATE departments d JOIN departments p ON p.name='酒店管理'
             SET d.parent_id=p.id WHERE d.id=:root"""),
            {"root": root},
        )
        for name, parent in [
            ("示例 · 保洁部", "物业"),
            ("示例 · 安保部", "物业"),
            ("示例 · 食品配送", "供应商"),
            ("示例 · 日用品供应", "供应商"),
        ]:
            db.execute(
                sa.text(
                    "INSERT INTO departments(name,parent_id) SELECT :name,id FROM departments WHERE name=:parent AND NOT EXISTS(SELECT 1 FROM departments WHERE name=:name)"
                ),
                dict(name=name, parent=parent),
            )


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM opening_entries WHERE kind<>'期初'")
    ):
        raise RuntimeError("已有业务流水，禁止删除流水字段")
    op.drop_index("ix_journal_time", table_name="opening_entries")
    for name in ("kind", "document", "recipient", "occurred"):
        op.drop_column("opening_entries", name)
