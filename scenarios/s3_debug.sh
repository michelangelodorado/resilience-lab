#!/bin/bash
# Facilitator debug tool for S3: after the break, restore the config by REST and watch whether TLS 1.2 recovers,
# then try different ways of making the BIG-IP reload the client SSL profile. Always ends healthy.
#   usage: s3_debug.sh [fixsh]    (needs BIGIP_PASS, OPENSSL). With "fixsh" the restore step is the real s3/fix.sh.
. "$(dirname "$0")/lib.sh"
: "${OPENSSL:=/opt/ossl35/bin/openssl}"
HOST="${DC1_LOGIN_HOST:-10.1.10.111}"
P=ltm/profile/client-ssl/~Common~bank_clientssl
legacy() { if timeout 8 "$OPENSSL" s_client -connect "$HOST:443" -tls1_2 -brief </dev/null 2>&1 | grep -q Ciphersuite; then echo ok; else echo FAIL; fi; }
watch_() {  # label seconds
    local t=0; local out=""
    while [ $t -lt "$2" ]; do out="$out $(legacy)"; sleep 3; t=$((t+3)); done
    echo "  $1: TLS1.2 results every ~3s:$out"
}
echo "healthy before:  $(legacy)"
bash "$SCEN_DIR/s3/break.sh"; sleep 3
echo "after break:     $(legacy)   (expect FAIL)"
if [ "$1" = fixsh ]; then
    echo "== running the real s3/fix.sh (REST changes, then an immediate nudge)"
    bash "$SCEN_DIR/s3/fix.sh"
    watch_ "after fix.sh" 15
else
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519MLKEM768:X25519:P256:P384"}'
rest_patch "$DC1_LTM" ltm/cipher/group/~Common~bank_pqc_group '{"allow":[{"name":"bank_pqc_tls13_rule","partition":"Common"},{"name":"bank_pqc_tls12_rule","partition":"Common"}]}'
echo "== config restored by REST, no nudge"
watch_ "no nudge" 15
fi
echo "== A: re-assign the same cipher group"
rest_patch "$DC1_LTM" $P '{"cipherGroup":"/Common/bank_pqc_group","ciphers":"none"}'; watch_ "A" 9
echo "== B: change the profile description"
rest_patch "$DC1_LTM" $P '{"description":"reload '"$(date +%s)"'"}'; watch_ "B" 9
echo "== C: change the cipher group description"
rest_patch "$DC1_LTM" ltm/cipher/group/~Common~bank_pqc_group '{"description":"reload '"$(date +%s)"'"}'; watch_ "C" 9
echo "== D: re-send the group's allow list"
rest_patch "$DC1_LTM" ltm/cipher/group/~Common~bank_pqc_group '{"allow":[{"name":"bank_pqc_tls13_rule","partition":"Common"},{"name":"bank_pqc_tls12_rule","partition":"Common"}]}'
rest_patch "$DC1_LTM" $P '{"cipherGroup":"/Common/bank_pqc_group","ciphers":"none"}'; watch_ "D" 9
echo "== E: switch the profile to another group and back"
rest_patch "$DC1_LTM" $P '{"cipherGroup":"/Common/f5-default","ciphers":"none"}' 2>/dev/null || echo "  (f5-default group not accepted, skipping)"
rest_patch "$DC1_LTM" $P '{"cipherGroup":"/Common/bank_pqc_group","ciphers":"none"}'; watch_ "E" 9
bash "$SCEN_DIR/s3/reset.sh"
echo "final:           $(legacy)"
