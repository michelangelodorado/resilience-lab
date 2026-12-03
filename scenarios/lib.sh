#!/bin/bash
# Shared helpers for the scenario scripts. Source this file; do not run it.
# Everything is overridable with environment variables (the tests do this).

SCEN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${APP_HOST:=10.1.1.8}"
: "${CHAOS_API:=http://$APP_HOST:9000}"
: "${DC1_LTM:=10.1.1.6}"
: "${BIGIP_SCHEME:=https}"
: "${BIGIP_USER:=admin}"
: "${BIGIP_PASS:=admin}"          # placeholder: set to the lab password
: "${DC1_LOGIN_URL:=https://10.1.10.111/login}"
: "${DC1_TRANSFER_URL:=http://10.1.10.112/transfer}"
: "${DC1_DNS:=10.1.1.4}"         # DNS device REST host for DC1
: "${DNS_SERVER:=10.1.10.4}"      # where the checks send DNS queries
: "${DNS_PORT:=53}"
: "${WIDEIP_NAME:=login.f9f.com}"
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

# refresh_ssl_profile: a real BIG-IP keeps the old cipher list in a client SSL profile until the profile
# itself is touched, so after changing a cipher rule or group the scripts nudge the profile.
refresh_ssl_profile() {
    rest_patch "$DC1_LTM" ltm/profile/client-ssl/~Common~bank_clientssl '{"cipherGroup":"none","ciphers":"DEFAULT"}' || return 1
    rest_patch "$DC1_LTM" ltm/profile/client-ssl/~Common~bank_clientssl '{"cipherGroup":"/Common/bank_pqc_group","ciphers":"none"}' || return 1
    sleep 2
}

harness() { python3 "$SCEN_DIR/harness.py" "$@"; }
