"""initial"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table('alerts',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('severity', sa.String(length=8), nullable=False),
    sa.Column('key', sa.String(length=200), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('emailed', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_alerts_at'), 'alerts', ['at'], unique=False)
    op.create_index(op.f('ix_alerts_key'), 'alerts', ['key'], unique=False)
    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('actor', sa.String(length=64), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('target', sa.String(length=253), nullable=False),
    sa.Column('ip', sa.String(length=45), nullable=False),
    sa.Column('ok', sa.Boolean(), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_audit_log_at'), 'audit_log', ['at'], unique=False)
    op.create_table('backups',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('file', sa.String(length=200), nullable=False),
    sa.Column('size', sa.BigInteger(), nullable=False),
    sa.Column('ok', sa.Boolean(), nullable=False),
    sa.Column('verified', sa.Boolean(), nullable=False),
    sa.Column('detail', sa.String(length=300), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('nas',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('ip', sa.String(length=45), nullable=False),
    sa.Column('secret_enc', sa.LargeBinary(), nullable=False),
    sa.Column('coa_port', sa.Integer(), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('ip'),
    sa.UniqueConstraint('name')
    )
    op.create_table('plans',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('down_kbps', sa.Integer(), nullable=False),
    sa.Column('up_kbps', sa.Integer(), nullable=False),
    sa.Column('aruba_role', sa.String(length=60), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('service_status',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('detail', sa.String(length=300), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('name')
    )
    op.create_table('staff',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('full_name', sa.String(length=120), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('must_change', sa.Boolean(), nullable=False),
    sa.Column('totp_enc', sa.LargeBinary(), nullable=True),
    sa.Column('totp_on', sa.Boolean(), nullable=False),
    sa.Column('totp_last_step', sa.BigInteger(), nullable=False),
    sa.Column('recovery', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('disabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('username')
    )
    op.create_table('throttles',
    sa.Column('key', sa.String(length=120), nullable=False),
    sa.Column('fails', sa.Integer(), nullable=False),
    sa.Column('first_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('full_name', sa.String(length=120), nullable=False),
    sa.Column('team', sa.String(length=80), nullable=False),
    sa.Column('department', sa.String(length=80), nullable=False),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('password_enc', sa.LargeBinary(), nullable=False),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('quota_mb', sa.Integer(), nullable=False),
    sa.Column('quota_period', sa.String(length=6), nullable=False),
    sa.Column('quota_action', sa.String(length=6), nullable=False),
    sa.Column('quota_credit', sa.BigInteger(), nullable=False),
    sa.Column('quota_credit_from', sa.Date(), nullable=True),
    sa.Column('device_limit', sa.Integer(), nullable=False),
    sa.Column('starts_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('username')
    )
    op.create_index(op.f('ix_users_kind'), 'users', ['kind'], unique=False)
    op.create_index(op.f('ix_users_status'), 'users', ['status'], unique=False)
    op.create_table('devices',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('mac', sa.String(length=17), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('blocked', sa.Boolean(), nullable=False),
    sa.Column('guest', sa.Boolean(), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'mac')
    )
    op.create_index(op.f('ix_devices_mac'), 'devices', ['mac'], unique=False)
    op.create_index(op.f('ix_devices_user_id'), 'devices', ['user_id'], unique=False)
    op.create_index('uq_devices_mac', 'devices', ['mac'], unique=True, postgresql_where=sa.text('NOT guest'))
    op.create_table('login_events',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('mac', sa.String(length=17), nullable=False),
    sa.Column('nas_ip', sa.String(length=45), nullable=False),
    sa.Column('ok', sa.Boolean(), nullable=False),
    sa.Column('reason', sa.String(length=60), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_login_events_at'), 'login_events', ['at'], unique=False)
    op.create_index(op.f('ix_login_events_username'), 'login_events', ['username'], unique=False)
    op.create_table('site_blocks',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('site', sa.String(length=253), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('user_id', 'site')
    )
    op.create_table('site_usage',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('site', sa.String(length=253), nullable=False),
    sa.Column('bytes', sa.BigInteger(), nullable=False),
    sa.Column('active_minutes', sa.Integer(), nullable=False),
    sa.Column('last_minute', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('user_id', 'day', 'site')
    )
    op.create_index(op.f('ix_site_usage_day'), 'site_usage', ['day'], unique=False)
    op.create_table('usage_daily',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('mac', sa.String(length=17), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('up_bytes', sa.BigInteger(), nullable=False),
    sa.Column('down_bytes', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('user_id', 'mac', 'day')
    )
    op.create_index(op.f('ix_usage_daily_day'), 'usage_daily', ['day'], unique=False)
    op.create_table('vouchers',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('valid_minutes', sa.Integer(), nullable=False),
    sa.Column('guest_name', sa.String(length=120), nullable=False),
    sa.Column('sponsor', sa.String(length=120), nullable=False),
    sa.Column('first_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('web_sessions',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('staff_id', sa.Integer(), nullable=True),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('mfa_ok', sa.Boolean(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['staff_id'], ['staff.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('token_hash')
    )
    op.create_index(op.f('ix_web_sessions_staff_id'), 'web_sessions', ['staff_id'], unique=False)
    op.create_index(op.f('ix_web_sessions_user_id'), 'web_sessions', ['user_id'], unique=False)
    op.create_table('wifi_sessions',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('acct_id', sa.String(length=128), nullable=False),
    sa.Column('nas_ip', sa.String(length=45), nullable=False),
    sa.Column('mac', sa.String(length=17), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('ip', sa.String(length=45), nullable=False),
    sa.Column('ap', sa.String(length=80), nullable=False),
    sa.Column('ssid', sa.String(length=64), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('end_reason', sa.String(length=60), nullable=False),
    sa.Column('up_bytes', sa.BigInteger(), nullable=False),
    sa.Column('down_bytes', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('acct_id', 'nas_ip', 'mac')
    )
    op.create_index(op.f('ix_wifi_sessions_ended_at'), 'wifi_sessions', ['ended_at'], unique=False)
    op.create_index(op.f('ix_wifi_sessions_mac'), 'wifi_sessions', ['mac'], unique=False)
    op.create_index(op.f('ix_wifi_sessions_started_at'), 'wifi_sessions', ['started_at'], unique=False)
    op.create_index(op.f('ix_wifi_sessions_user_id'), 'wifi_sessions', ['user_id'], unique=False)

    # The audit log can be added to and read, never changed or emptied.
    op.execute("""CREATE FUNCTION audit_log_keep() RETURNS trigger LANGUAGE plpgsql AS
        $$ BEGIN RAISE EXCEPTION 'audit_log cannot be changed'; END $$""")
    op.execute("CREATE TRIGGER audit_log_keep BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log "
               "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_keep()")
    op.execute("""INSERT INTO plans (name, down_kbps, up_kbps, aruba_role) VALUES
        ('10 Mbps', 10000, 10000, 'wifi-10m'), ('20 Mbps', 20000, 20000, 'wifi-20m'),
        ('50 Mbps', 50000, 50000, 'wifi-50m'), ('Unlimited', 0, 0, '')""")


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_log_keep ON audit_log")
    op.execute("DROP FUNCTION audit_log_keep()")
    op.drop_index(op.f('ix_wifi_sessions_user_id'), table_name='wifi_sessions')
    op.drop_index(op.f('ix_wifi_sessions_started_at'), table_name='wifi_sessions')
    op.drop_index(op.f('ix_wifi_sessions_mac'), table_name='wifi_sessions')
    op.drop_index(op.f('ix_wifi_sessions_ended_at'), table_name='wifi_sessions')
    op.drop_table('wifi_sessions')
    op.drop_index(op.f('ix_web_sessions_user_id'), table_name='web_sessions')
    op.drop_index(op.f('ix_web_sessions_staff_id'), table_name='web_sessions')
    op.drop_table('web_sessions')
    op.drop_table('vouchers')
    op.drop_index(op.f('ix_usage_daily_day'), table_name='usage_daily')
    op.drop_table('usage_daily')
    op.drop_index(op.f('ix_site_usage_day'), table_name='site_usage')
    op.drop_table('site_usage')
    op.drop_table('site_blocks')
    op.drop_index(op.f('ix_login_events_username'), table_name='login_events')
    op.drop_index(op.f('ix_login_events_at'), table_name='login_events')
    op.drop_table('login_events')
    op.drop_index('uq_devices_mac', table_name='devices', postgresql_where=sa.text('NOT guest'))
    op.drop_index(op.f('ix_devices_user_id'), table_name='devices')
    op.drop_index(op.f('ix_devices_mac'), table_name='devices')
    op.drop_table('devices')
    op.drop_index(op.f('ix_users_status'), table_name='users')
    op.drop_index(op.f('ix_users_kind'), table_name='users')
    op.drop_table('users')
    op.drop_table('throttles')
    op.drop_table('staff')
    op.drop_table('service_status')
    op.drop_table('plans')
    op.drop_table('nas')
    op.drop_table('backups')
    op.drop_index(op.f('ix_audit_log_at'), table_name='audit_log')
    op.drop_table('audit_log')
    op.drop_index(op.f('ix_alerts_key'), table_name='alerts')
    op.drop_index(op.f('ix_alerts_at'), table_name='alerts')
    op.drop_table('alerts')
