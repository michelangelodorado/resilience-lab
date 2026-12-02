#!/bin/bash
# S2 reset: known-good config and every backend member healthy.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":1}'
chaos_reset
