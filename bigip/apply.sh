#!/bin/bash
# Apply the known-good base config to one BIG-IP.
# Run as root on the BIG-IP, with the matching <role>.tmsh copied to /var/tmp/.
#
#   ./apply.sh dc1-ltm        (roles: dc1-ltm dc2-ltm dc1-dns dc2-dns)
#
# Not yet tested on a real BIG-IP VE: see README "Things to verify".
set -euo pipefail

ROLE="${1:?usage: $0 <dc1-ltm|dc2-ltm|dc1-dns|dc2-dns>}"
FQDN="${ROLE}.f9f.com"
CONF="/var/tmp/${ROLE}.tmsh"

[ -f "$CONF" ] || { echo "missing $CONF"; exit 1; }

echo "== hostname and device name: $FQDN"
tmsh modify sys global-settings hostname "$FQDN"
CUR="$(tmsh list cm device one-line | awk '{print $3}' | head -1)"
if [ -n "$CUR" ] && [ "$CUR" != "$FQDN" ]; then
    tmsh mv cm device "$CUR" "$FQDN"
fi

if [[ "$ROLE" == *-ltm ]]; then
    echo "== self-signed certificate for login.f9f.com"
    if ! tmsh list sys file ssl-key login.f9f.com.key >/dev/null 2>&1; then
        tmsh create sys crypto key login.f9f.com.key key-size 2048
    fi
    if ! tmsh list sys file ssl-cert login.f9f.com.crt >/dev/null 2>&1; then
        tmsh create sys crypto cert login.f9f.com.crt common-name login.f9f.com subject-alternative-name DNS:login.f9f.com key login.f9f.com.key lifetime 365
    fi
fi

echo "== loading $CONF"
tmsh load sys config merge file "$CONF"
tmsh save sys config
if [[ "$ROLE" == *-ltm ]]; then
    echo "NOTE: this config puts the transfer service on HTTP :80 (and loading it again resets it). For HTTPS run transfer-https.sh ${ROLE%%-*} afterwards, then 'transfer-https.sh dns' on the DNS device."
fi
echo "== done: $ROLE"
