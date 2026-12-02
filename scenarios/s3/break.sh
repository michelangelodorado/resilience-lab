#!/bin/bash
# S3 break: PQC-only key exchange on the login VIP (classical clients can no longer connect).
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_rule '{"dhGroups":"X25519MLKEM768"}'
