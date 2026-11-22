"""Record whether an opportunity was edited by staff."""
from alembic import op
import sqlalchemy as sa

revision = "0009_opportunity_review_origin"
down_revision = "0008_opportunities"
branch_labels = depends_on = None


def upgrade():
    # Existing reviews have unknown provenance.
    op.add_column("raw_contents", sa.Column("opportunity_edited", sa.Boolean()))


def downgrade():
    op.drop_column("raw_contents", "opportunity_edited")
