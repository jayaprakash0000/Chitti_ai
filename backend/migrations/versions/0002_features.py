"""calendar, push, connections, password reset"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = ("calendar_events", "push_subscriptions", "connections", "reset_tokens")


def user_id():
    return sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)


def upgrade():
    when = sa.DateTime(timezone=True)
    op.add_column("notes", sa.Column("notified", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table("calendar_events", sa.Column("id", sa.String(32), primary_key=True), user_id(),
                    sa.Column("title", sa.String(200), nullable=False), sa.Column("location", sa.String(200), nullable=False),
                    sa.Column("starts_at", when, nullable=False), sa.Column("ends_at", when, nullable=False),
                    sa.Column("notified", sa.Boolean(), nullable=False))
    op.create_table("push_subscriptions", sa.Column("id", sa.String(32), primary_key=True), user_id(),
                    sa.Column("endpoint", sa.String(1000), nullable=False, unique=True),
                    sa.Column("keys", sa.JSON(), nullable=False))
    op.create_table("connections", sa.Column("id", sa.String(32), primary_key=True), user_id(),
                    sa.Column("service", sa.String(20), nullable=False), sa.Column("secret", sa.Text(), nullable=False))
    op.create_table("reset_tokens", sa.Column("token_hash", sa.String(64), primary_key=True), user_id(),
                    sa.Column("expires_at", when, nullable=False))


def downgrade():
    for table in TABLES:
        op.drop_table(table)
    op.drop_column("notes", "notified")
