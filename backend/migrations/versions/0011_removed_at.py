"""An Admin can take alerts and Wi-Fi logins off the Activity page; the records stay"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = depends_on = None


def upgrade() -> None:
    for t in ("alerts", "login_events"):
        op.add_column(t, sa.Column("removed_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for t in ("alerts", "login_events"):
        op.drop_column(t, "removed_at")
