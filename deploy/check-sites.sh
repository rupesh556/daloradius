#!/bin/bash
# Finds out why site control does not block. Run as root on the main server:
#   deploy/check-sites.sh        (then use the phone for 30 seconds)
# Shows usernames and addresses, never passwords or the sites people open.
set -uo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo"; exit 1; }
set -a; . /etc/wifi-manager/env; set +a
ip=${DNS_LISTEN:-}; bad=0
no() { echo "PROBLEM  $1"; echo "         $2"; bad=1; }
sql() { (cd / && runuser -u postgres -- psql -qAt -F ' ' wifi -c "$1"); }
if [[ ${SITE_MODE:-} != dns || -z $ip ]]; then
	no "Site control by name is not installed" "Run: sudo deploy/install.sh sites"; exit 1
fi
echo "Server address for DNS: $ip"
if systemctl is-active -q wifi-gateway; then echo "OK       The site control service is running"
else no "The site control service is not running" "Send these lines:"; journalctl -u wifi-gateway -n 8 --no-pager -o cat; fi
if "/opt/wifi-manager/venv/bin/python" - "$ip" <<'P'
import socket, sys
from dnslib import DNSRecord
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(5)
s.sendto(DNSRecord.question("google.com").pack(), (sys.argv[1], 53))
try:
    sys.exit(0 if DNSRecord.parse(s.recv(4096)).rr else 1)
except OSError:
    sys.exit(1)
P
then echo "OK       It answers a lookup made on this server"
else no "It does not answer a lookup" "Check the DNS address (now ${DNS_UPSTREAM:-not set}): sudo WM_DNS=ADDRESS deploy/install.sh sites"; fi

command -v tcpdump >/dev/null || apt-get install -y -q tcpdump >/dev/null
echo; echo ">>> Now open a few NEW sites on the phone. Listening for ${WAIT:-30} seconds..."
seen=$(timeout "${WAIT:-30}" tcpdump -lni any "dst host $ip and dst port 53 and not src host $ip" 2>/dev/null |
	sed -nE 's/.* IP ([0-9.]+)\.[0-9]+ > .*/\1/p' | sort | uniq -c | sort -rn | head -20)
echo; echo "Lookups that arrived, by address:"; echo "${seen:-      none}"
echo; echo "People connected now, by address:"
rows=$(sql "select username, case when ip='' then '-' else ip end, (select count(*) from site_blocks b where b.user_id=s.user_id) from wifi_sessions s where ended_at is null and user_id is not null order by 1 limit 200")
hit=0
while read -r u a n; do
	[[ -n $u ]] || continue
	if [[ $a == - ]]; then w="the address is not known yet"; elif grep -qwF "$a" <<< "$seen"; then w="lookups arrive"; hit=1; else w="no lookups seen"; fi
	echo "      $u  $a  blocked sites: $n  ($w)"
done <<< "$rows"
[[ -n $rows ]] || echo "      nobody"
echo
if [[ -z $seen ]]; then
	no "No lookups come from the Wi-Fi" "Check the dns rule in the Aruba role (Destination-NAT to $ip, port 53, first in the list), Private DNS off on the phone, and any firewall for port 53."
	ufw status 2>/dev/null | head -1
elif [[ -z $rows ]]; then
	no "The panel does not know who is connected" "Check Accounting on the Aruba network: Use authentication servers."
elif [[ $hit == 0 ]]; then
	no "Lookups arrive, but not from the address of a connected user" "Send this whole output: the lookups may carry the access point's address."
fi
[[ $bad == 1 ]] || echo "OK       Lookups arrive from a known user. If a blocked app still opens, force stop it, turn the phone's Wi-Fi off and on, and try again."
