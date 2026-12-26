"""help desk notes"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = depends_on = None

FIRST = [
    ("Connect an Android phone", """1. Add the user in Users, with the phone's real MAC address.
2. On the phone, open Wi-Fi and choose the office network.
3. EAP method: PEAP. Phase 2: MSCHAPV2.
4. CA certificate: Trust on first use, or the installed certificate.
5. Domain: the name shown at the top of this page.
6. Identity and password: the Wi-Fi username and password from Users. Leave anonymous identity empty.
7. In Advanced, set the MAC address type to Device MAC, not Randomized."""),
    ("CA certificate shows only None or Do not validate", """This is usual on older Android phones. Do not choose None: a fake Wi-Fi could then steal the password.
1. Press Download Wi-Fi certificate on this page and send the file to the phone. It holds no password.
2. On the phone, search Settings for "certificate" and choose Install a certificate, then Wi-Fi certificate. On some phones this is Install from storage.
3. If it asks what it is for, choose Wi-Fi, not VPN and apps.
4. Forget the office Wi-Fi, join again and choose this certificate."""),
    ("Refused: MAC not registered", """The phone's MAC address is not saved for this user.
1. On the phone, set the MAC address type to Device MAC for this Wi-Fi. A random MAC changes and is always refused.
2. Compare the MAC in the alert with the one in Users, Manage.
3. Correct it there, or add the device."""),
    ("Refused: Wrong password", """1. In Users, press the eye to see the current Wi-Fi password.
2. On the phone, forget the Wi-Fi and type the username and password again. Check capital letters.
3. If it still fails, choose Edit user, generate a new password and try that."""),
    ("Refused: other reasons", """MAC belongs to another user: remove the phone from the old user first.
Account blocked or Device blocked: allow it in Users, Manage.
Account expired: press Renew in Users, Manage.
Data limit reached: raise or reset the data limit.
Device limit reached: raise How many devices in Edit user, or remove an old device."""),
    ("Phone does not connect and no refused login is shown", """The request is not reaching the RADIUS server, or is not signed with the right secret.
1. System health: RADIUS server 1 must be Healthy.
2. System health: the Aruba address must be in the access point list.
3. The shared secret must be the same there and in the RADIUS server settings on Aruba.
4. A firewall between them must allow UDP 1812 and 1813 to the server."""),
    ("Disconnect does not work", """1. In Aruba, the RADIUS server entry must have RFC 3576 enabled.
2. System health: the disconnect port must be 3799.
3. A firewall between them must allow UDP 3799 from the server to Aruba."""),
]


def upgrade() -> None:
    t = op.create_table('help_notes',
                        sa.Column('id', sa.Integer(), primary_key=True),
                        sa.Column('title', sa.String(120), nullable=False),
                        sa.Column('body', sa.Text(), nullable=False),
                        sa.Column('updated_by', sa.String(64), nullable=False),
                        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                                  nullable=False))
    op.bulk_insert(t, [{"title": a, "body": b, "updated_by": ""} for a, b in FIRST])


def downgrade() -> None:
    op.drop_table('help_notes')
