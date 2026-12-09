#!/bin/bash
# S3 check: the DC1 login pool goes down mid-stream; DNS must start answering with the DC2 VIP.
# No client-side caching here, so this isolates "does DNS know about DC2" from the TTL scenario.
# On a real BIG-IP pair, DNS takes up to about 55 seconds to notice the DC1 pool is down (LTM monitor
# about 21 s, then GTM polling), so the defaults below leave a generous window.
. "$(dirname "$0")/../lib.sh"
: "${SETTLE:=3}" "${EVENT_AT:=5}" "${DURATION:=90}" "${CLEAN_AFTER:=70}"
# GTM state left over from the previous run must not leak into this one. If DNS will not go back to
# DC1 the test cannot tell "failed over to DC2" from "was on DC2 all along", so abort instead.
wait_dns_serving_dc1 || abort_not_ready "$DNS_NOT_READY_MSG"
harness --dns-name "$WIDEIP_NAME" --dns-server "$DNS_SERVER" --dns-port "$DNS_PORT" \
    --dns-cache off --expect-ip "$DC2_LOGIN_IP" --rate 5 \
    --chaos-api "$CHAOS_API" --tx-value "$TX_VALUE" \
    --prepare "dc1-login:ok" --settle "$SETTLE" \
    --event "$EVENT_AT:dc1-login:down" \
    --duration "$DURATION" --clean-after "$CLEAN_AFTER"
rc=$?
chaos dc1-login ok
if [ $rc -ne 0 ]; then chaos dc1-login down; fi
exit $rc
