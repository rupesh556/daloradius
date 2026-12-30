"""Help desk note: the Live sessions page is gone"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None

OLD, NEW = "Check that the person is in Live sessions.", "Overview: check that the person is under On Wi-Fi now."


def upgrade() -> None:
    op.execute(f"UPDATE help_notes SET body = replace(body, '{OLD}', '{NEW}')")


def downgrade() -> None:
    op.execute(f"UPDATE help_notes SET body = replace(body, '{NEW}', '{OLD}')")
