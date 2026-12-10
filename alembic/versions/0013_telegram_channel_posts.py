"""Store public channel posts delivered by the Telegram bot."""

import sqlalchemy as sa
from alembic import op

revision = "0013_telegram_channel_posts"
down_revision = "0012_vacancy_levels"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telegram_channel_posts",
        sa.Column("channel", sa.String(32), primary_key=True),
        sa.Column("message_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("update_id", sa.BigInteger(), nullable=False),
        sa.Column("links", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("telegram_channel_posts")
