"""Allow student feedback on ephemeral cards without requiring raw posts."""

from hashlib import sha256

from alembic import op
import sqlalchemy as sa

revision = "0011_feed_feedback"
down_revision = "0010_daily_shortlist"
branch_labels = None
depends_on = None


def upgrade():
    destination = op.create_table(
        "student_feed_feedback",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("raw_id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
    )
    connection = op.get_bind()
    rows = connection.execute(sa.text("""
        SELECT f.user_id, f.kind, f.day, f.reason, r.source_type, r.external_id, r.source_url
        FROM shortlist_feedback AS f JOIN raw_contents AS r ON r.id = f.raw_id
    """)).mappings()
    for row in rows:
        identity = f"{row['source_type']}\0{row['external_id'] or row['source_url'] or ''}"
        digest = sha256(identity.encode()).digest()
        key = (int.from_bytes(digest[:7], "big") >> 3) or 1
        connection.execute(destination.insert().values(
            user_id=row["user_id"], raw_id=key, kind=row["kind"], day=row["day"], reason=row["reason"],
        ))


def downgrade():
    op.drop_table("student_feed_feedback")
