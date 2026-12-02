#!/bin/bash
# S4 check: the DC1 login pool goes down mid-stream; DNS must start answering with the DC2 VIP.
# No client-side caching here, so this isolates "does DNS know about DC2" from the TTL scenario.
# Defaults assume LTM monitor interval 5 / timeout 16 (about 21 seconds to detect).
. "$(dirname "$0")/../lib.sh"
: "${SETTLE:=10}" "${EVENT_AT:=5}" "${DURATION:=42}" "${CLEAN_AFTER:=32}"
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
