#!/bin/bash
# S2 break: the warm standby (transfer member c) was disabled for maintenance and never re-enabled, and both primaries are down.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":1}'
rest_patch "$DC1_LTM" "ltm/pool/~Common~dc1_transfer_pool/members/~Common~10.1.20.8:8113" '{"session":"user-disabled"}'
chaos dc1-transfer-a down
chaos dc1-transfer-b down
