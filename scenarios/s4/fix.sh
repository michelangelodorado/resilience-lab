#!/bin/bash
# S4 reference fix (facilitator only): put the DC2 pool back in the wide IP, after DC1.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_DNS" "gtm/wideip/a/~Common~$WIDEIP_NAME" \
    '{"pools":[{"name":"dc1_login_gpool","partition":"Common","order":0},{"name":"dc2_login_gpool","partition":"Common","order":1}]}'
