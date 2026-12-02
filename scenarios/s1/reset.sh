#!/bin/bash
# S1 reset: known-good config and every backend member healthy.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_login_pool '{"monitor":"/Common/bank_http_health"}'
chaos_reset
