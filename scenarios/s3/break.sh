#!/bin/bash
# S3 break: the login wide IP loses its DC2 pool, and the DC1 login pool goes down.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_DNS" "gtm/wideip/a/~Common~$WIDEIP_NAME" \
    '{"pools":[{"name":"dc1_login_gpool","partition":"Common","order":0}]}'
chaos dc1-login down
