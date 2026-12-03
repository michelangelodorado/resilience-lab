#!/bin/bash
# S3 check: the mobile app and current browsers must negotiate post-quantum; older TLS 1.3 and TLS 1.2 clients must still connect.
. "$(dirname "$0")/../lib.sh"
: "${ROUNDS:=5}"
# a cipher group change only applies once the profile reloads it, so reload it before probing
refresh_ssl_profile || true
python3 "$SCEN_DIR/pqc_probe.py" --host "${DC1_LOGIN_HOST:-10.1.10.111}" --port "${DC1_LOGIN_PORT:-443}" --rounds "$ROUNDS"
