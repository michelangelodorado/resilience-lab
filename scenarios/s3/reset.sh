#!/bin/bash
# S3 reset: known-good wide IP and every backend member healthy. Exits non-zero, with a message, if a change
# was refused or did not take effect.
. "$(dirname "$0")/../lib.sh"
rc=0
"$(dirname "$0")/fix.sh" || { echo "S3 reset: could not change the wide IP" >&2; rc=1; }
verify_json "$DC1_DNS" "gtm/wideip/a/~Common~$WIDEIP_NAME?expandSubcollections=true" \
    '",".join(p["name"] for p in sorted(d.get("pools",[]), key=lambda p: p.get("order",0)))' "dc1_login_gpool,dc2_login_gpool" || rc=1
chaos_reset || { echo "S3 reset: could not reset the backend members" >&2; rc=1; }
heal_members || { echo "S3 reset: could not re-enable an object a participant disabled" >&2; rc=1; }
exit $rc
