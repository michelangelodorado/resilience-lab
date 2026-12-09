#!/bin/bash
# S5 reset: known-good cipher rules. Exits non-zero, with a message, if a change was refused or did not take effect.
. "$(dirname "$0")/../lib.sh"
rc=0
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519MLKEM768:X25519:P256:P384"}' || { echo "S5 reset: could not change the TLS 1.3 cipher rule" >&2; rc=1; }
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls12_rule '{"dhGroups":"X25519:P256:P384"}' || { echo "S5 reset: could not change the TLS 1.2 cipher rule" >&2; rc=1; }
verify_json "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule 'd.get("dhGroups")' "X25519MLKEM768:X25519:P256:P384" || rc=1
verify_json "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls12_rule 'd.get("dhGroups")' "X25519:P256:P384" || rc=1
heal_members || { echo "S5 reset: could not re-enable an object a participant disabled" >&2; rc=1; }
exit $rc
