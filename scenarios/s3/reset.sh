#!/bin/bash
# S3 reset: known-good cipher rules.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519:X25519MLKEM768:P256:P384"}' || exit 1
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls12_rule '{"dhGroups":"X25519:P256:P384"}'
