#!/bin/bash
# S4 reference fix (facilitator only): short TTL on the login GSLB pools.
. "$(dirname "$0")/../lib.sh"
for pool in dc1_login_gpool dc2_login_gpool; do
    rest_patch "$DC1_DNS" "gtm/pool/a/~Common~$pool" "{\"ttl\":$GSLB_TTL}"
done
