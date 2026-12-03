#!/bin/bash
# S2 reset: known-good config and every backend member healthy.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":1}'
rest_patch "$DC1_LTM" "ltm/pool/~Common~dc1_transfer_pool/members/~Common~10.1.20.8:8113" '{"session":"user-enabled"}'
chaos_reset
