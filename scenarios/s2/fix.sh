#!/bin/bash
# S2 reference fix (facilitator only): enable the standby member so it takes traffic when no primary is up.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" "ltm/pool/~Common~dc1_transfer_pool/members/~Common~10.1.20.8:8113" '{"session":"user-enabled"}'
