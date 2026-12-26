"""help desk notes named by the problem people report"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = depends_on = None

FIRST = [
    ("Not able to connect to Wi-Fi", """Start here. The panel usually knows the reason.
1. Ask the person to try once more, then open Overview and look at Refused logins today.
2. If the name is there, open the note for that reason:
   Wrong password: "Password is not accepted"
   MAC not registered: "Phone is refused: MAC not registered"
   Account blocked, Account expired or Device blocked: "Account or phone is blocked or expired"
   Data limit reached: "Data limit is over"
   Device limit reached or MAC belongs to another user: "User has a new or second phone"
   Username not found: the username is typed wrong, or the user is not added yet.
3. If the name is not there, check the phone settings in "How to connect an Android phone".
4. If nobody can connect, open "Nobody can connect"."""),
    ("How to connect an Android phone", """1. Add the user in Users, with the phone's real MAC address.
2. On the phone, open Wi-Fi and choose the office network.
3. EAP method: PEAP. Phase 2: MSCHAPV2.
4. CA certificate: Trust on first use, or the installed certificate.
5. Domain: the name shown at the top of this page.
6. Identity and password: the Wi-Fi username and password from Users. Leave anonymous identity empty.
7. In Advanced, set the MAC address type to Device MAC, not Randomized."""),
    ("How to connect an iPhone", """1. Add the user in Users. The phone's MAC is in Settings, General, About, Wi-Fi Address.
2. On the iPhone, open Wi-Fi, choose the office network and type the Wi-Fi username and password.
3. When it shows a certificate, check that the name is the domain at the top of this page, then press Trust.
4. Press the i next to the network and turn Private Wi-Fi Address off. Then join again."""),
    ("CA certificate shows only None or Do not validate", """This is usual on older Android phones. Do not choose None: a fake Wi-Fi could then steal the password.
1. Press Download Wi-Fi certificate on this page and send the file to the phone. It holds no password.
2. On the phone, search Settings for "certificate" and choose Install a certificate, then Wi-Fi certificate. On some phones this is Install from storage.
3. If it asks what it is for, choose Wi-Fi, not VPN and apps.
4. Forget the office Wi-Fi, join again and choose this certificate."""),
    ("Password is not accepted", """1. In Users, press the eye to see the current Wi-Fi password.
2. On the phone, forget the Wi-Fi and type the username and password again. Check capital letters.
3. If it still fails, choose Edit user, press Generate password, save and try the new one."""),
    ("User forgot the password", """1. Make sure you are talking to the right person.
2. In Users, press the eye to see the password and tell only that person, or make a new one in Edit user.
3. After a new password, the phone disconnects until the new one is typed in its Wi-Fi settings."""),
    ("Phone is refused: MAC not registered", """The phone's MAC address is not saved for this user.
1. On the phone, set the MAC address type to Device MAC for this Wi-Fi. A random MAC changes and is always refused.
2. Compare the phone's MAC with the one in Users, Manage.
3. Remove the wrong one there and add the right one."""),
    ("User has a new or second phone", """1. Open Users, Manage. For a changed phone, remove the old device.
2. Press Add device and type the new phone's real MAC address.
3. Device limit reached: raise How many devices in Edit user.
4. MAC belongs to another user: remove the phone from the old user first."""),
    ("Account or phone is blocked or expired", """Open Users, Manage.
Account blocked: allow the user again there.
Device blocked: allow that device again under Devices.
Account expired: press Renew and choose a new expiry date.
Account not started yet: change the start date in Edit user."""),
    ("Data limit is over", """1. Open Users, Manage and look at Data limit.
2. Press Reset data limit to give the full amount again, or raise the limit in Edit user.
3. Ask the person to connect again."""),
    ("Connected, but the internet does not work", """The password and MAC are fine, so look at the network.
1. Check that the person is in Live sessions.
2. Turn the phone's Wi-Fi off and on, and try another site.
3. Check whether others on the same Wi-Fi have internet. If nobody has, the office internet line or router is the likely cause.
4. If only one site fails, look at Blocked sites for that user in Site control.
5. If only this phone fails, open its Wi-Fi details. An IP address that starts with 169.254, or none, means it got no address from the network."""),
    ("Wi-Fi is slow", """1. Look at the user's speed plan in Users, Manage.
2. Open Overview, Most data today, to see who is using the most.
3. Ask the person to move closer to an access point and test again.
4. Compare with another phone in the same place. If both are slow, check the office internet line."""),
    ("Wi-Fi disconnects again and again", """1. Note where it happens. If it is one place only, the signal there may be weak.
2. In Users, Manage, look at Last logins for refused logins.
3. On the phone, check that the MAC address type is still Device MAC.
4. Forget the Wi-Fi on the phone and join again."""),
    ("Nobody can connect", """The request is not reaching the RADIUS server, or is not signed with the right secret.
1. System health: RADIUS server 1 must be Healthy.
2. System health: the Aruba address must be in the access point list.
3. The shared secret must be the same there and in the RADIUS server settings on Aruba.
4. A firewall between them must allow UDP 1812 and 1813 to the server."""),
    ("Disconnect button does not work", """The phone may reconnect by itself after a few seconds. That is normal. To keep it off, block the user or the device.
If it is not cut at all:
1. In Aruba, the RADIUS server entry must have RFC 3576 enabled.
2. System health: the disconnect port must be 3799.
3. A firewall between them must allow UDP 3799 from the server to Aruba."""),
]


def upgrade() -> None:
    op.execute("delete from help_notes where updated_by = ''")  # the built-in ones; notes people wrote or changed stay
    t = sa.table('help_notes', sa.column('title', sa.String), sa.column('body', sa.Text),
                 sa.column('updated_by', sa.String))
    op.bulk_insert(t, [{"title": a, "body": b, "updated_by": ""} for a, b in FIRST])


def downgrade() -> None:
    pass
