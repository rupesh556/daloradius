"""Sites blocked for one user."""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table("site_blocks",
                    sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("site", sa.String(253), primary_key=True))


def downgrade() -> None:
    op.drop_table("site_blocks")
