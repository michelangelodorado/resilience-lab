#!/bin/bash
# S1 check: a login member hangs mid-stream; failures must stop once the monitor notices.
# Defaults assume monitor interval 5 / timeout 16 (detection within about 21 seconds).
. "$(dirname "$0")/../lib.sh"
: "${SETTLE:=10}" "${EVENT_AT:=5}" "${DURATION:=50}" "${CLEAN_AFTER:=27}"
harness --url "$DC1_LOGIN_URL" --chaos-api "$CHAOS_API" --tx-value "$TX_VALUE" \
    --prepare "dc1-login:ok" --settle "$SETTLE" \
    --event "$EVENT_AT:dc1-login-c:hung" \
    --duration "$DURATION" --clean-after "$CLEAN_AFTER"
rc=$?
if [ $rc -eq 0 ]; then chaos dc1-login ok; else chaos dc1-login ok; chaos dc1-login-b hung; fi
exit $rc
