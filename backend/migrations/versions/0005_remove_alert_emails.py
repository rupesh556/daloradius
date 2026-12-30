"""Alert emails removed: alerts show in the panel only."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = depends_on = None


def upgrade() -> None:
    op.drop_column("alerts", "emailed")


def downgrade() -> None:
    op.add_column("alerts", sa.Column("emailed", sa.Boolean(), nullable=False, server_default=sa.false()))
