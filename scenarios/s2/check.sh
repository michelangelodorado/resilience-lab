#!/bin/bash
# S2 check: both primaries go down mid-stream; traffic must continue through standby member c.
. "$(dirname "$0")/../lib.sh"
: "${SETTLE:=10}" "${EVENT_AT:=5}" "${DURATION:=50}" "${CLEAN_AFTER:=27}"
harness --url "$DC1_TRANSFER_URL" --chaos-api "$CHAOS_API" --tx-value "$TX_VALUE" \
    --prepare "dc1-transfer:ok" --settle "$SETTLE" \
    --event "$EVENT_AT:dc1-transfer-a:down" --event "$EVENT_AT:dc1-transfer-b:down" \
    --duration "$DURATION" --clean-after "$CLEAN_AFTER" --expect-member c
rc=$?
chaos dc1-transfer ok
if [ $rc -ne 0 ]; then chaos dc1-transfer-a down; chaos dc1-transfer-b down; fi
exit $rc
