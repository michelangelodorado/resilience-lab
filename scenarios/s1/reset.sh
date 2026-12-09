#!/bin/bash
# S1 reset: known-good config and every backend member healthy. Exits non-zero, with a message, if a change
# was refused or did not take effect (it used to report success whatever the BIG-IP said).
. "$(dirname "$0")/../lib.sh"
rc=0
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_login_pool '{"monitor":"/Common/bank_http_health"}' || { echo "S1 reset: could not change the pool monitor" >&2; rc=1; }
verify_json "$DC1_LTM" ltm/pool/~Common~dc1_login_pool 'd.get("monitor","").strip()' "/Common/bank_http_health" || rc=1
chaos_reset || { echo "S1 reset: could not reset the backend members" >&2; rc=1; }
heal_members || { echo "S1 reset: could not re-enable an object a participant disabled" >&2; rc=1; }
exit $rc
