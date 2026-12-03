#!/bin/bash
# S3 reset: known-good cipher rules and group.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519MLKEM768:X25519:P256:P384"}'
rest_patch "$DC1_LTM" ltm/cipher/group/~Common~bank_pqc_group '{"allow":[{"name":"bank_pqc_tls13_rule","partition":"Common"},{"name":"bank_pqc_tls12_rule","partition":"Common"}]}'
refresh_ssl_profile
