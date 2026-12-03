#!/bin/bash
# Facilitator tool: try several dhGroups values on dc1-ltm's bank_pqc_rule and run the TLS probe for each.
# Shows which value keeps the post-quantum client working AND lets TLS 1.2 and TLS 1.3 clients connect.
# Always restores the original value at the end.   Usage: tune_pqc.sh   (needs BIGIP_PASS, OPENSSL)
. "$(dirname "$0")/lib.sh"
: "${OPENSSL:=/opt/ossl35/bin/openssl}"
HOST="${DC1_LOGIN_HOST:-10.1.10.111}"
ORIG="$(curl -sk -u "$BIGIP_USER:$BIGIP_PASS" "$BIGIP_SCHEME://$DC1_LTM/mgmt/tm/ltm/cipher/rule/~Common~bank_pqc_rule" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("dhGroups",""))')"
echo "original dhGroups: $ORIG"
restore() { rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_rule "{\"dhGroups\":\"$ORIG\"}"; echo "restored: $ORIG"; }
trap restore EXIT
for v in "X25519MLKEM768:X25519KYBER768:DEFAULT" "X25519MLKEM768:DEFAULT" "DEFAULT" \
         "X25519MLKEM768:X25519:P256:P384" "X25519:X25519MLKEM768:P256:P384" "X25519MLKEM768:P256:P384"; do
    echo; echo "== dhGroups = $v"
    if ! rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_rule "{\"dhGroups\":\"$v\"}"; then echo "   (BIG-IP rejected this value)"; continue; fi
    sleep 3
    OPENSSL="$OPENSSL" python3 "$SCEN_DIR/pqc_probe.py" --host "$HOST" --rounds 2 --interval 0.5
done
