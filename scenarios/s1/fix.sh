#!/bin/bash
# S1 reference fix (facilitator only): put the HTTP /health monitor back on the pool.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_login_pool '{"monitor":"/Common/bank_http_health"}'
