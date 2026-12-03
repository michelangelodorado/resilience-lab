#!/bin/bash
# Diagnose S4/S5 timing on a real pair: put the lab in the S4 "fixed" state, take DC1 login down and
# record, every 2 seconds, what DNS answers and what GTM and the DC1 LTM report. Takes about 4 minutes.
#   export BIGIP_PASS=...; ./scenarios/diag_s4.sh | tee /tmp/diag-s4.txt
. "$(dirname "$0")/lib.sh"
: "${DC1_LTM_REST:=$DC1_LTM}"
echo "# lib.sh has the wait step: $(grep -c wait_dns_serving_dc1 "$SCEN_DIR/lib.sh") (0 = old copy, run sudo ./client/update-client.sh or run from the clone)"
state() {  # <host> <rest path> <label>: availability of an object
    curl -sk -m 5 -u "$BIGIP_USER:$BIGIP_PASS" "$BIGIP_SCHEME://$1/mgmt/tm/$2" | python3 -c "
import sys, json
try:
    e = json.load(sys.stdin)['entries']
    for k, v in e.items():
        n = v['nestedStats']['entries']
        g = lambda x: n.get(x, {}).get('description', '?')
        print('%s=%s/%s' % ('$3', g('status.availabilityState'), g('status.enabledState')), end=' ')
except Exception as ex:
    print('$3=err', end=' ')
"
}
snap() {
    local t="$1" ans
    ans="$(python3 -c "
import sys
sys.path.insert(0, '$SCEN_DIR')
import dnsclient
try:
    ips, ttl = dnsclient.query_a('$WIDEIP_NAME', '$DNS_SERVER', int('$DNS_PORT'))
    print(','.join(ips) or 'EMPTY', 'ttl=%s' % ttl)
except Exception as e:
    print('ERR', type(e).__name__)
")"
    printf '%5ss  dns=%-26s ' "$t" "$ans"
    state "$DC1_DNS" "gtm/pool/a/~Common~dc1_login_gpool/stats" dc1gpool
    state "$DC1_DNS" "gtm/pool/a/~Common~dc2_login_gpool/stats" dc2gpool
    state "$DC1_LTM" "ltm/virtual/~Common~${LOGIN_VS:-vs_onlinebanking_login}/stats" dc1vs
    echo
}
echo "# reset and S4 break/fix"
bash "$SCEN_DIR/s4/reset.sh"; bash "$SCEN_DIR/s4/break.sh"; bash "$SCEN_DIR/s4/fix.sh"
chaos dc1-login ok
echo "# phase 1: DC1 healthy again, waiting for DNS to come back to $DC1_LOGIN_IP (max 150 s)"
t0=$(date +%s)
while [ $(( $(date +%s) - t0 )) -lt 150 ]; do snap $(( $(date +%s) - t0 )); sleep 2; done
echo "# phase 2: DC1 login goes DOWN now"
chaos dc1-login down
t1=$(date +%s)
while [ $(( $(date +%s) - t1 )) -lt 120 ]; do snap $(( $(date +%s) - t1 )); sleep 2; done
chaos dc1-login ok
bash "$SCEN_DIR/s4/reset.sh"
echo "# done"
