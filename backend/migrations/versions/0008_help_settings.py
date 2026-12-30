"""Help desk notes: System health moved into Settings"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade() -> None:
    op.execute("UPDATE help_notes SET body = replace(body, '. System health: ', '. Settings: ')")


def downgrade() -> None:
    op.execute("UPDATE help_notes SET body = replace(body, '. Settings: ', '. System health: ')")
