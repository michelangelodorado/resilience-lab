#!/bin/bash
# S3 break: the login VIP offers post-quantum key exchange only, and the classical TLS 1.2 rule is no longer in the cipher group.
. "$(dirname "$0")/../lib.sh"
rest_patch "$DC1_LTM" ltm/cipher/rule/~Common~bank_pqc_tls13_rule '{"dhGroups":"X25519MLKEM768"}'
rest_patch "$DC1_LTM" ltm/cipher/group/~Common~bank_pqc_group '{"allow":[{"name":"bank_pqc_tls13_rule","partition":"Common"}]}'
refresh_ssl_profile
