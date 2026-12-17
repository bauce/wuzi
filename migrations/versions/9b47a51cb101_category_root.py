"""Give all categories one shared root without changing existing item references."""

from alembic import op
import sqlalchemy as sa

revision = "9b47a51cb101"
down_revision = "12653cc15c83"
branch_labels = None
depends_on = None


def upgrade():
    db = op.get_bind()
    roots = db.execute(
        sa.text("SELECT id, name FROM categories WHERE parent_id IS NULL FOR UPDATE")
    ).all()
    root = next((r.id for r in roots if r.name == "默认分类"), None)
    if (
        not root
        and len(roots) == 1
        and roots[0].name == "宾馆样例"
        and db.scalar(
            sa.text(
                "SELECT id FROM access_log WHERE action='demo.add' AND target='HOTEL' LIMIT 1"
            )
        )
    ):
        root = roots[0].id
        db.execute(
            sa.text("UPDATE categories SET name='默认分类' WHERE id=:id"), {"id": root}
        )
        db.execute(
            sa.text("UPDATE categories SET path=CONCAT('默认分类',SUBSTRING(path,5))")
        )
        return
    if db.scalar(
        sa.text(
            "SELECT COUNT(*) FROM categories WHERE CHAR_LENGTH(path)>593 AND path NOT LIKE '默认分类 / %'"
        )
    ):
        raise ValueError("分类路径超过 600 字符，请缩短后重试")
    if not root:
        root = db.execute(
            sa.text("INSERT INTO categories (name,path) VALUES ('默认分类','默认分类')")
        ).lastrowid
    db.execute(
        sa.text(
            "UPDATE categories SET path=CONCAT('默认分类 / ',path) WHERE id<>:root AND path NOT LIKE '默认分类 / %'"
        ),
        {"root": root},
    )
    db.execute(
        sa.text(
            "UPDATE categories SET parent_id=:root WHERE id<>:root AND parent_id IS NULL"
        ),
        {"root": root},
    )


def downgrade():
    # The previous version accepts any top-level category. Keep the new root
    # and its references, including items created after the upgrade.
    pass
