#!/bin/bash
# Shared helpers for the scenario scripts. Source this file; do not run it.
# Everything is overridable with environment variables (the tests do this).

SCEN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${APP_HOST:=10.1.1.8}"
: "${CHAOS_API:=http://$APP_HOST:9000}"
: "${DC1_LTM:=10.1.1.6}"
: "${BIGIP_SCHEME:=https}"
: "${BIGIP_USER:=admin}"
: "${BIGIP_PASS:=f5@dmin123}"     # the lab password (public repo: lab only)
: "${DC1_LOGIN_URL:=https://10.1.10.111/login}"
: "${DC1_TRANSFER_URL:=https://10.1.10.112/transfer}"
: "${DC1_DNS:=10.1.1.4}"         # DNS device REST host for DC1
: "${DNS_SERVER:=10.1.10.4}"      # where the checks send DNS queries
: "${DNS_PORT:=53}"
: "${WIDEIP_NAME:=login.f9f.com}"
: "${DC1_LOGIN_IP:=10.1.10.111}"   # the DC1 login VIP, what DNS answers when DC1 is healthy
: "${DC2_LOGIN_IP:=10.1.10.121}"   # the DC2 login VIP, the answer expected after failover
: "${GSLB_TTL:=30}"               # known-good pool TTL (seconds)
: "${BROKEN_TTL:=3600}"           # the too-long TTL used by scenario 5
: "${TX_VALUE:=120}"              # fake value of one transaction, for the revenue-lost counter

# chaos <target> <ok|hung|down>   e.g. chaos dc1-login-b hung
chaos() { curl -fsS "$CHAOS_API/chaos/$1/$2" >/dev/null; }

# restore every backend member
chaos_reset() { curl -fsS "$CHAOS_API/reset" >/dev/null; }

# rest_patch <host[:port]> <path under /mgmt/tm/> <json body>
rest_patch() {
    curl -fsSk -u "$BIGIP_USER:$BIGIP_PASS" -X PATCH \
        -H 'Content-Type: application/json' -d "$3" \
        "$BIGIP_SCHEME://$1/mgmt/tm/$2" >/dev/null
}

harness() { python3 "$SCEN_DIR/harness.py" "$@"; }

# wait_dns_serving_dc1: bring DC1 login back and wait until DNS really answers with the DC1 VIP again.
# GTM needs up to about a minute to see a pool come back, so a check that starts right after the
# previous one would otherwise begin with stale "DC1 is down" state and give mixed answers.
wait_dns_serving_dc1() {
    local max="${DNS_READY_MAX:-150}" t0 n=0 ans
    chaos dc1-login ok
    t0=$(date +%s)
    while [ $(( $(date +%s) - t0 )) -lt "$max" ]; do
        ans="$(python3 -c "
import sys
sys.path.insert(0, '$SCEN_DIR')
import dnsclient
try:
    print(dnsclient.query_a('$WIDEIP_NAME', '$DNS_SERVER', int('$DNS_PORT'))[0][0])
except Exception:
    print('')
" 2>/dev/null)"
        if [ "$ans" = "$DC1_LOGIN_IP" ]; then n=$((n + 1)); [ "$n" -ge 3 ] && return 0; else n=0; fi
        sleep 2
    done
    echo "warning: DNS did not return to $DC1_LOGIN_IP within ${max}s; starting the check anyway" >&2
    return 0
}
