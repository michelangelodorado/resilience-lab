#!/bin/bash
# S3 check: PQC client, classical TLS 1.3 client and TLS 1.2 client must all connect.
. "$(dirname "$0")/../lib.sh"
: "${ROUNDS:=5}"
python3 "$SCEN_DIR/pqc_probe.py" --host "${DC1_LOGIN_HOST:-10.1.10.111}" --port "${DC1_LOGIN_PORT:-443}" --rounds "$ROUNDS"
