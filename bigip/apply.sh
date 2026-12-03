#!/bin/bash
# Apply the known-good base config to one BIG-IP.
# Run as root on the BIG-IP, with the matching <role>.tmsh copied to /var/tmp/.
#
#   ./apply.sh dc1-ltm        (roles: dc1-ltm dc2-ltm dc1-dns dc2-dns)
#
# Not yet tested on a real BIG-IP VE: see README "Things to verify".
set -euo pipefail

ROLE="${1:?usage: $0 <dc1-ltm|dc2-ltm|dc1-dns|dc2-dns>}"
FQDN="${ROLE}.bank.lab"
CONF="/var/tmp/${ROLE}.tmsh"

[ -f "$CONF" ] || { echo "missing $CONF"; exit 1; }

echo "== hostname and device name: $FQDN"
tmsh modify sys global-settings hostname "$FQDN"
CUR="$(tmsh list cm device one-line | awk '{print $3}' | head -1)"
if [ -n "$CUR" ] && [ "$CUR" != "$FQDN" ]; then
    tmsh mv cm device "$CUR" "$FQDN"
fi

if [[ "$ROLE" == *-ltm ]]; then
    echo "== self-signed certificate for login.bank.lab"
    if ! tmsh list sys file ssl-key login.bank.lab.key >/dev/null 2>&1; then
        tmsh delete sys file ssl-cert login.bank.lab.crt >/dev/null 2>&1 || true
        tmsh create sys crypto key login.bank.lab.key gen-certificate \
            common-name login.bank.lab lifetime 365 key-size 2048
    fi
fi

echo "== loading $CONF"
tmsh load sys config merge file "$CONF"
tmsh save sys config
echo "== done: $ROLE"
