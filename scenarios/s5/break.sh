#!/bin/bash
# S5 break: the post-quantum group was applied to both rules. The TLS 1.3 rule offers ML-KEM only (classical TLS 1.3
# clients fail) and the TLS 1.2 rule offers ML-KEM too (a hybrid group cannot be used with TLS 1.2, so those clients fail).
# Only rule properties are edited: changing a cipher group's membership in place proved unreliable on a real BIG-IP.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519MLKEM768"}' || exit 1
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls12_rule '{"dhGroups":"X25519MLKEM768"}'
