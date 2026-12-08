"""Save the levels a student wants to see in the daily feed."""

import sqlalchemy as sa
from alembic import op

revision = "0012_vacancy_levels"
down_revision = "0011_feed_feedback"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("student_profiles", sa.Column("preferred_job_levels", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("student_profiles", "preferred_job_levels")
