"""Remove deletes alerts and Wi-Fi logins from the database, also those removed before this version"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table("alert_mutes", sa.Column("key_hash", sa.String(64), primary_key=True),
                    sa.Column("at", sa.DateTime(timezone=True), nullable=False))
    op.execute("INSERT INTO alert_mutes SELECT encode(sha256(convert_to(key, 'UTF8')), 'hex'), max(at) FROM alerts "
               "WHERE removed_at IS NOT NULL GROUP BY key")
    for t in ("alerts", "login_events"):
        op.execute(f"DELETE FROM {t} WHERE removed_at IS NOT NULL")
        op.drop_column(t, "removed_at")


def downgrade() -> None:
    for t in ("alerts", "login_events"):
        op.add_column(t, sa.Column("removed_at", sa.DateTime(timezone=True)))
    op.drop_table("alert_mutes")
