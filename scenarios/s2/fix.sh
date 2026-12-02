#!/bin/bash
# S2 reference fix (facilitator only): activate the standby priority group when no primary is up.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_transfer_pool '{"minActiveMembers":1}'
