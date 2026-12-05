#!/bin/bash
# Chrome ignores the common name: a certificate without a Subject Alternative Name is always "Not secure".
# If the login certificate on this LTM has no SAN for login.f9f.com, this creates a new one (same key) with the SAN and
# points the S3 client-ssl profile (bank_clientssl) at it. The PQC cipher group, the VIP and the pool are not touched.
# Run as root in the BIG-IP shell (bash) on each LTM:   ./fix-login-cert.sh
# Safe to run again (it does nothing if the certificate already has the SAN). Then, on the client: sudo ./client/trust-certs.sh
set -euo pipefail
HOST="${HOST_NAME:-login.f9f.com}"
OLD="${OLD_CERT:-$HOST.crt}"
KEY="${KEY_NAME:-$HOST.key}"
NEW="${NEW_CERT:-$HOST-san.crt}"
PROFILE="${PROFILE:-bank_clientssl}"
# BIG-IP keeps certificate files in its filestore (/config/filestore/files_d/<partition>_d/certificate_d/:Common:<name>_<id>_<rev>)
FILE="${CERT_FILE:-$(ls -t /config/filestore/files_d/Common_d/certificate_d/:Common:"$OLD"_* 2>/dev/null | head -1 || true)}"
[ -n "$FILE" ] || FILE="$(ls -t /config/ssl/ssl.crt/"$OLD" 2>/dev/null | head -1 || true)"
if [ "${FORCE:-}" != 1 ]; then
    [ -n "$FILE" ] && [ -f "$FILE" ] || { echo "Cannot find the file behind $OLD. If you know it has no SAN, run: FORCE=1 $0"; exit 1; }
    if openssl x509 -in "$FILE" -noout -ext subjectAltName 2>/dev/null | grep -q "DNS:$HOST"; then
        echo "$OLD already has the SAN DNS:$HOST. Nothing to do."
        exit 0
    fi
fi
echo "$OLD has no SAN for $HOST: creating $NEW"
tmsh list sys file ssl-cert "$NEW" >/dev/null 2>&1 || \
    tmsh create sys crypto cert "$NEW" common-name "$HOST" subject-alternative-name "DNS:$HOST" key "$KEY" lifetime 365
echo "== $PROFILE now uses $NEW"
tmsh modify ltm profile client-ssl "$PROFILE" cert-key-chain replace-all-with { login { cert "$NEW" key "$KEY" } }
tmsh save sys config >/dev/null
echo "== check"
tmsh list ltm profile client-ssl "$PROFILE" cert-key-chain
echo "Done. On the client run: sudo ./client/trust-certs.sh"
