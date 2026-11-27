"""
Add the skill category to exercise.

Revision ID: 0821cc3d9168
Revises: e062925203fd
Create Date: 2026-11-27

"""

from alembic import op

revision = "0821cc3d9168"
down_revision = "e062925203fd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("exercise") as batch_op:
        batch_op.drop_constraint("ck_exercise_category_le_3")
        batch_op.create_check_constraint("category_le_4", "category <= 4")


def downgrade() -> None:
    # Browsers that cached the exercises of an affected user would otherwise get a 304 and keep
    # entries the old frontend cannot decode.
    op.execute(
        """
        INSERT INTO data_version (user_id, collection, version)
        SELECT DISTINCT user_id, 'exercises', 1 FROM exercise WHERE category = 4
        ON CONFLICT (user_id, collection) DO UPDATE SET version = version + 1
        """
    )
    op.execute("UPDATE exercise SET category = NULL WHERE category = 4")

    with op.batch_alter_table("exercise") as batch_op:
        batch_op.drop_constraint("ck_exercise_category_le_4")
        batch_op.create_check_constraint("category_le_3", "category <= 3")
