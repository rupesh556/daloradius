"""site control, speed plans and data limits are gone"""
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = depends_on = None

# Only the built-in help notes change; notes people wrote or edited stay as they are.
CUT = [
    ("Not able to connect to Wi-Fi", '   Data limit reached: "Data limit is over"\n', ''),
    ("Connected, but the internet does not work",
     "4. If only one site fails, look at Blocked sites for that user in Site control.\n5. If only", "4. If only"),
    ("Wi-Fi is slow", "1. Look at the user's speed plan in Users, Manage.\n2. Open", "1. Open"),
    ("Wi-Fi is slow", "\n3. Ask", "\n2. Ask"),
    ("Wi-Fi is slow", "\n4. Compare", "\n3. Compare"),
]


def upgrade() -> None:
    op.drop_table('site_blocks')
    op.drop_table('site_usage')
    for c in ('plan_id', 'quota_mb', 'quota_period', 'quota_action', 'quota_credit', 'quota_credit_from'):
        op.drop_column('users', c)
    op.drop_table('plans')
    op.execute("delete from service_status where name = 'Site control'")
    op.execute("delete from help_notes where updated_by = '' and title = 'Data limit is over'")
    q = lambda s: "'" + s.replace("'", "''") + "'"
    for title, old, new in CUT:
        op.execute(f"update help_notes set body = replace(body, {q(old)}, {q(new)}) "
                   f"where updated_by = '' and title = {q(title)}")


def downgrade() -> None:
    raise NotImplementedError("The removed data is only in a backup made before this change")
