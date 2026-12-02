#!/bin/bash
# S2 break: transfer standby is never activated, and both primaries are down.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":0}'
chaos dc1-transfer-a down
chaos dc1-transfer-b down
