#!/bin/bash
# S4 break: the login GSLB pools hand out answers with a very long TTL, and DC1 login is down.
. "$(dirname "$0")/../lib.sh"
for pool in dc1_login_gpool dc2_login_gpool; do
    rest_patch "$DC1_DNS" "gtm/pool/a/~Common~$pool" "{\"ttl\":$BROKEN_TTL}"
done
chaos dc1-login down
