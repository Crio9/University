"""Optional free-text onboarding answers for matching tasks and requirements."""
from alembic import op
import sqlalchemy as sa

revision = "0016_profile_answers"
down_revision = "0015_retire_legacy_features"
branch_labels = None
depends_on = None


def upgrade():
    for field in ("goal", "experience"):
        op.add_column("student_profiles", sa.Column(field, sa.String(500), nullable=True))


def downgrade():
    for field in ("experience", "goal"):
        op.drop_column("student_profiles", field)
