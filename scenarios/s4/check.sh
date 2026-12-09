#!/bin/bash
# S4 check: a customer's resolver caches the DC1 answer; DC1 login then goes down.
# The resolver keeps the answer for its TTL, so a long TTL keeps customers on the dead site.
# Pass needs: DNS detection (up to about 55s on a real pair) + TTL (30s) + margin before the answer is DC2.
. "$(dirname "$0")/../lib.sh"
: "${SETTLE:=3}" "${EVENT_AT:=5}" "${DURATION:=130}" "${CLEAN_AFTER:=110}"
# GTM state left over from the previous run must not leak into this one. If DNS will not go back to
# DC1 the test cannot tell "failed over to DC2" from "was on DC2 all along", so abort instead.
wait_dns_serving_dc1 || abort_not_ready "$DNS_NOT_READY_MSG"
harness --dns-name "$WIDEIP_NAME" --dns-server "$DNS_SERVER" --dns-port "$DNS_PORT" \
    --dns-cache on --expect-ip "$DC2_LOGIN_IP" --rate 5 \
    --chaos-api "$CHAOS_API" --tx-value "$TX_VALUE" \
    --prepare "dc1-login:ok" --settle "$SETTLE" \
    --event "$EVENT_AT:dc1-login:down" \
    --duration "$DURATION" --clean-after "$CLEAN_AFTER"
rc=$?
chaos dc1-login ok
if [ $rc -ne 0 ]; then chaos dc1-login down; fi
exit $rc
