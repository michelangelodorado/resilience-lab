#!/bin/bash
# Adapt an existing build to the scenarios without renaming devices, VLANs, self IPs, GTM servers or virtual servers.
# Run as root on the BIG-IP, with bigip/adopt/<role>.tmsh copied to /var/tmp/.
#
#   ./apply-adopt.sh dc1-ltm | dc2-ltm | dc1-dns
#
# LTM: adds the health monitor, the dcN_login_pool / dcN_transfer_pool pools, the PQC cipher rule and
#      client-ssl profile, creates the virtual servers (or points existing ones at the new pools), removes the old pools.
# DNS: adds the GTM pools and the two wide IPs (login.f9f.com, transfer.f9f.com) on the existing GTM servers.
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
    echo "== certificate for login.f9f.com"
    if ! tmsh list sys file ssl-key login.f9f.com.key >/dev/null 2>&1; then
        tmsh create sys crypto key login.f9f.com.key key-size 2048
    fi
    if ! tmsh list sys file ssl-cert login.f9f.com.crt >/dev/null 2>&1; then
        tmsh create sys crypto cert login.f9f.com.crt common-name login.f9f.com subject-alternative-name DNS:login.f9f.com key login.f9f.com.key lifetime 365
    fi
    tmsh list sys file ssl-key login.f9f.com.key >/dev/null || { echo "key login.f9f.com.key was not created"; exit 1; }
    tmsh list sys file ssl-cert login.f9f.com.crt >/dev/null || { echo "cert login.f9f.com.crt was not created"; exit 1; }
    echo "== loading $CONF"
    tmsh load sys config merge file "$CONF"
    echo "== cipher group: one rule per TLS version"
    tmsh modify ltm cipher group bank_pqc_group allow replace-all-with { bank_pqc_tls12_rule { } bank_pqc_tls13_rule { } }
    if tmsh list ltm cipher rule bank_pqc_rule >/dev/null 2>&1; then tmsh delete ltm cipher rule bank_pqc_rule; fi
    if [ "$DC" = dc1 ]; then LIP=10.1.10.111; TIP=10.1.10.112; else LIP=10.1.10.121; TIP=10.1.10.122; fi
    echo "== virtual servers $LOGIN_VS ($LIP:443) and $TRANSFER_VS ($TIP:80)"
    if tmsh list ltm virtual "$LOGIN_VS" >/dev/null 2>&1; then
        tmsh modify ltm virtual "$LOGIN_VS" pool "${DC}_login_pool" \
            profiles replace-all-with { tcp { } http { } bank_clientssl { context clientside } }
    else
        tmsh create ltm virtual "$LOGIN_VS" destination "$LIP:443" ip-protocol tcp pool "${DC}_login_pool" \
            source-address-translation { type automap } \
            profiles add { tcp { } http { } bank_clientssl { context clientside } }
    fi
    if tmsh list ltm virtual "$TRANSFER_VS" >/dev/null 2>&1; then
        # If bigip/transfer-https.sh already moved this virtual server to 443, keep it that way (and keep its TLS profile).
        if tmsh list ltm virtual "$TRANSFER_VS" destination 2>/dev/null | grep -qE ":(443|https)\b" \
           && tmsh list ltm profile client-ssl bank_transfer_clientssl >/dev/null 2>&1; then
            echo "== $TRANSFER_VS is already on 443 (transfer-https.sh): keeping the destination and bank_transfer_clientssl"
            tmsh modify ltm virtual "$TRANSFER_VS" pool "${DC}_transfer_pool" \
                profiles replace-all-with { tcp { } http { } bank_transfer_clientssl { context clientside } }
        else
            tmsh modify ltm virtual "$TRANSFER_VS" pool "${DC}_transfer_pool" \
                profiles replace-all-with { tcp { } http { } }
        fi
    else
        tmsh create ltm virtual "$TRANSFER_VS" destination "$TIP:80" ip-protocol tcp pool "${DC}_transfer_pool" \
            source-address-translation { type automap } \
            profiles add { tcp { } http { } }
    fi
    for p in $OLD_POOLS; do
        if tmsh list ltm pool "$p" >/dev/null 2>&1; then echo "== removing old pool $p"; tmsh delete ltm pool "$p"; fi
    done
else
    # the GTM servers must list the virtual servers (discovery drops them when the LTM virtuals are deleted)
    ensure_vs() {  # <gtm server> <vs name> <destination>
        if ! tmsh list gtm server "$1" 2>/dev/null | grep -q "$2"; then
            echo "== adding virtual server $2 ($3) to GTM server $1"
            tmsh modify gtm server "$1" virtual-servers add { "$2" { destination "$3" } }
        fi
    }
    ensure_vs "${DC1_GTM_SERVER:-DC1-LTM}" "$LOGIN_VS"    10.1.10.111:https
    ensure_vs "${DC1_GTM_SERVER:-DC1-LTM}" "$TRANSFER_VS" 10.1.10.112:http
    ensure_vs "${DC2_GTM_SERVER:-DC2-LTM}" "$LOGIN_VS"    10.1.10.121:https
    ensure_vs "${DC2_GTM_SERVER:-DC2-LTM}" "$TRANSFER_VS" 10.1.10.122:http
    echo "== loading $CONF"
    tmsh load sys config merge file "$CONF"
    echo "== GTM sync"
    tmsh modify gtm global-settings general synchronization yes synchronization-group-name bank_sync || true
fi
tmsh save sys config
if [[ "$ROLE" == *-ltm ]]; then
    echo "NOTE: the transfer service is on HTTP :80 here. For HTTPS (padlock) run bigip/transfer-https.sh $DC, then on the DNS device: transfer-https.sh dns."
fi
echo "== done: $ROLE"
