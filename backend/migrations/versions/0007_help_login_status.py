"""Help desk note: the application is one line in System health

Revision ID: 0007
Revises: 0006
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD = "System health: RADIUS server 1 must be Healthy."
NEW = "System health: Wi-Fi Manager must be Healthy."


def _change(a: str, b: str) -> None:
    op.execute(f"UPDATE help_notes SET body = replace(body, '{a}', '{b}') WHERE body LIKE '%{a}%'")


def upgrade() -> None:
    _change(OLD, NEW)


def downgrade() -> None:
    _change(NEW, OLD)
