#!/bin/bash
# S2 reset: known-good config and every backend member healthy. Exits non-zero, with a message, if a change
# was refused or did not take effect.
. "$(dirname "$0")/../lib.sh"
rc=0
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":1}' || { echo "S2 reset: could not set min-active-members" >&2; rc=1; }
rest_patch "$DC1_LTM" "ltm/pool/~Common~dc1_transfer_pool/members/~Common~10.1.20.8:8113" '{"session":"user-enabled"}' || { echo "S2 reset: could not enable the standby member" >&2; rc=1; }
verify_json "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool 'd.get("minActiveMembers")' "1" || rc=1
verify_json "$DC1_LTM" "ltm/pool/~Common~dc1_transfer_pool/members/~Common~10.1.20.8:8113" '"disabled" if d.get("session")=="user-disabled" else "enabled"' "enabled" || rc=1
chaos_reset || { echo "S2 reset: could not reset the backend members" >&2; rc=1; }
heal_members || { echo "S2 reset: could not re-enable an object a participant disabled" >&2; rc=1; }
exit $rc
