#!/bin/sh
# Makes the server certificate phones see. Usage: make-certs.sh <folder> <server name>
# Use the same three files on both RADIUS servers, so phones see one identity.
#        make-certs.sh <folder> <server name> renew    a new server certificate from the same CA
set -eu
dir=$1; name=$2
renew=${3:-}
[ -n "$renew" ] || [ ! -e "$dir/wifi-server.key" ] || { echo "Certificate already exists in $dir"; exit 0; }
umask 077
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
if [ -n "$renew" ]; then
	[ -e "$dir/wifi-ca.key" ] || { echo "Put wifi-ca.key back in $dir first. It is in the recovery file."; exit 1; }
	cp "$dir/wifi-ca.key" "$t/ca.key"; cp "$dir/wifi-ca.pem" "$t/ca.pem"
else
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 3650 -subj "/CN=$name Wi-Fi CA" \
	-addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign,cRLSign \
	-keyout "$t/ca.key" -out "$t/ca.pem" 2>/dev/null
fi
openssl req -newkey rsa:2048 -nodes -subj "/CN=$name" -keyout "$t/server.key" -out "$t/server.csr" 2>/dev/null
printf 'basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:%s\n' "$name" > "$t/ext"
openssl x509 -req -in "$t/server.csr" -CA "$t/ca.pem" -CAkey "$t/ca.key" -CAcreateserial -days 820 -sha256 \
	-extfile "$t/ext" -out "$t/server.pem" 2>/dev/null
cat "$t/server.key" > "$dir/wifi-server.key"; cp "$t/server.pem" "$dir/wifi-server.pem"
cp "$t/ca.pem" "$dir/wifi-ca.pem"; cp "$t/ca.key" "$dir/wifi-ca.key"
chmod 644 "$dir/wifi-ca.pem" "$dir/wifi-server.pem"
echo "Certificate made in $dir"
