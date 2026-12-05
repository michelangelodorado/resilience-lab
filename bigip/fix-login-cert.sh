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
FILE="${CERT_FILE:-/config/ssl/ssl.crt/$OLD}"

[ -f "$FILE" ] || { echo "Cannot find $FILE (the file behind $OLD)."; exit 1; }
if openssl x509 -in "$FILE" -noout -ext subjectAltName 2>/dev/null | grep -q "DNS:$HOST"; then
    echo "$OLD already has the SAN DNS:$HOST. Nothing to do."
    exit 0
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
