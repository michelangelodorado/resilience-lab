#!/bin/bash
# S4 reset: known-good TTL and every backend member healthy. Exits non-zero, with a message, if a change
# was refused or did not take effect.
. "$(dirname "$0")/../lib.sh"
rc=0
"$(dirname "$0")/fix.sh" || { echo "S4 reset: could not change the pool TTLs" >&2; rc=1; }
for pool in dc1_login_gpool dc2_login_gpool; do
    verify_json "$DC1_DNS" "gtm/pool/a/~Common~$pool" 'd.get("ttl")' "$GSLB_TTL" || rc=1
done
chaos_reset || { echo "S4 reset: could not reset the backend members" >&2; rc=1; }
heal_members || { echo "S4 reset: could not re-enable an object a participant disabled" >&2; rc=1; }
exit $rc
