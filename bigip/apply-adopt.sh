#!/bin/bash
# Adapt an existing build to the scenarios without renaming devices, VLANs, self IPs, GTM servers or virtual servers.
# Run as root on the BIG-IP, with bigip/adopt/<role>.tmsh copied to /var/tmp/.
#
#   ./apply-adopt.sh dc1-ltm | dc2-ltm | dc1-dns
#
# LTM: adds the health monitor, the dcN_login_pool / dcN_transfer_pool pools, the PQC cipher rule and
#      client-ssl profile, points the existing virtual servers at the new pools, removes the old pools.
# DNS: adds the GTM pools and the two wide IPs (login.bank.lab, transfer.bank.lab) on the existing GTM servers.
# Override names with: LOGIN_VS, TRANSFER_VS, OLD_POOLS
set -euo pipefail
ROLE="${1:?usage: $0 <dc1-ltm|dc2-ltm|dc1-dns>}"
CONF="/var/tmp/${ROLE}.tmsh"
[ -f "$CONF" ] || { echo "missing $CONF (copy bigip/adopt/${ROLE}.tmsh there)"; exit 1; }
DC="${ROLE%%-*}"
LOGIN_VS="${LOGIN_VS:-vs_onlinebanking_login}"
TRANSFER_VS="${TRANSFER_VS:-vs_onlinebanking_transfer}"
OLD_POOLS="${OLD_POOLS:-pool_ob_login pool_ob_transfer}"

if [[ "$ROLE" == *-ltm ]]; then
    echo "== certificate for login.bank.lab"
    if ! tmsh list sys file ssl-key login.bank.lab.key >/dev/null 2>&1; then
        tmsh delete sys file ssl-cert login.bank.lab.crt >/dev/null 2>&1 || true
        tmsh create sys crypto key login.bank.lab.key gen-certificate common-name login.bank.lab lifetime 365 key-size 2048
    fi
    tmsh list sys file ssl-key login.bank.lab.key >/dev/null || { echo "key login.bank.lab.key was not created"; exit 1; }
    tmsh list sys file ssl-cert login.bank.lab.crt >/dev/null || { echo "cert login.bank.lab.crt was not created"; exit 1; }
    echo "== loading $CONF"
    tmsh load sys config merge file "$CONF"
    echo "== pointing $LOGIN_VS and $TRANSFER_VS at the new pools"
    tmsh modify ltm virtual "$LOGIN_VS" pool "${DC}_login_pool" \
        profiles replace-all-with { tcp { } http { } bank_clientssl { context clientside } }
    tmsh modify ltm virtual "$TRANSFER_VS" pool "${DC}_transfer_pool" \
        profiles replace-all-with { tcp { } http { } }
    for p in $OLD_POOLS; do
        if tmsh list ltm pool "$p" >/dev/null 2>&1; then echo "== removing old pool $p"; tmsh delete ltm pool "$p"; fi
    done
else
    echo "== loading $CONF"
    tmsh load sys config merge file "$CONF"
    echo "== GTM sync"
    tmsh modify gtm global-settings general synchronization yes synchronization-group-name bank_sync || true
fi
tmsh save sys config
echo "== done: $ROLE"
