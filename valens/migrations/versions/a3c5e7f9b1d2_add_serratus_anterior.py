"""
Add the serratus anterior to the muscles of exercise_muscle.

Revision ID: a3c5e7f9b1d2
Revises: 0821cc3d9168
Create Date: 2026-12-05

"""

from alembic import op

revision = "a3c5e7f9b1d2"
down_revision = "0821cc3d9168"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    # Browsers that cached the exercises of an affected user would otherwise get a 304 and keep
    # entries the old frontend cannot decode.
    op.execute(
        """
        INSERT INTO data_version (user_id, collection, version)
        SELECT DISTINCT user_id, 'exercises', 1 FROM exercise_muscle WHERE muscle_id = 12
        ON CONFLICT (user_id, collection) DO UPDATE SET version = version + 1
        """
    )
    op.execute("DELETE FROM exercise_muscle WHERE muscle_id = 12")
