"""Store the daily student shortlist and its feedback."""

from alembic import op
import sqlalchemy as sa

revision = "0010_daily_shortlist"
down_revision = "0009_opportunity_review_origin"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "daily_shortlists",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("run_token", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=True),
        sa.Column("raw_ids", sa.JSON(), nullable=False),
        sa.Column("profile_key", sa.String(255), nullable=True),
        sa.Column("items", sa.JSON(), nullable=True),
    )
    op.create_table(
        "shortlist_feedback",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("raw_id", sa.Integer(), sa.ForeignKey("raw_contents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
    )


def downgrade():
    op.drop_table("shortlist_feedback")
    op.drop_table("daily_shortlists")
