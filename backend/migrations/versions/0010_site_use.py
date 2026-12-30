"""Which sites a user opened and when, and data used in parts of 10 minutes."""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table("site_use",
                    sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("hour", sa.DateTime(timezone=True), primary_key=True),
                    sa.Column("site", sa.String(253), primary_key=True),
                    sa.Column("parts", sa.Integer(), nullable=False))
    op.create_table("usage_parts",
                    sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("at", sa.DateTime(timezone=True), primary_key=True),
                    sa.Column("up_bytes", sa.BigInteger(), nullable=False),
                    sa.Column("down_bytes", sa.BigInteger(), nullable=False))
    op.create_index("ix_usage_parts_at", "usage_parts", ["at"])


def downgrade() -> None:
    op.drop_table("usage_parts")
    op.drop_table("site_use")
