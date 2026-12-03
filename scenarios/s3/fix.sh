#!/bin/bash
# S3 reference fix (facilitator only): TLS 1.3 rule keeps ML-KEM first with classical groups after it; TLS 1.2 rule offers classical groups only.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519:X25519MLKEM768:P256:P384"}' || exit 1
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls12_rule '{"dhGroups":"X25519:P256:P384"}'
