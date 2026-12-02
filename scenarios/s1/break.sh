#!/bin/bash
# S1 break: login pool loses its application health check and one member hangs.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/pool/~Common~dc1_login_pool '{"monitor":"/Common/tcp"}'
chaos dc1-login-b hung
