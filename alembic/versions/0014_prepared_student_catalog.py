"""Store a shared prepared student catalog."""

import sqlalchemy as sa
from alembic import op

revision = "0014_prepared_student_catalog"
down_revision = "0013_telegram_channel_posts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "prepared_student_catalog",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, primary_key=True),
        sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("prepared_student_catalog")
