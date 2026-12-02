#!/bin/bash
# S3 reset: known-good cipher rule.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_rule '{"dhGroups":"X25519MLKEM768:X25519KYBER768:DEFAULT"}'
