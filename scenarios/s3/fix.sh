#!/bin/bash
# S3 reference fix (facilitator only): hybrid PQC group first, classical groups kept as fallback.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_rule '{"dhGroups":"X25519:X25519MLKEM768:P256:P384"}'
