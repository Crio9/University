"""Remove retired publications, schedules and appeals."""

from alembic import op

revision = "0015_retire_legacy_features"
down_revision = "0014_prepared_student_catalog"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("user_saved_posts")
    op.drop_table("post_tags")
    op.drop_table("posts")
    op.drop_table("staff_schedule_groups")
    op.drop_table("schedule_entries")
    op.drop_table("appeals")


def downgrade():
    raise RuntimeError("Restore the pre-upgrade backup to recover the retired tables and data.")
