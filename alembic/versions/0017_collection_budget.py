"""Count daily live collection attempts under the existing user lock."""
import sqlalchemy as sa
from alembic import op

revision = "0017_collection_budget"
down_revision = "0016_profile_answers"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("daily_shortlists", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("daily_shortlists", "attempts")
