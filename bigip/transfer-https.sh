#!/bin/bash
# Adds an HTTPS virtual server for the transfer service (transfer.f9f.com), next to the existing port 80 one.
# It uses the SAME pool (dcN_transfer_pool), so scenario 2 behaves exactly as before; the game, the Service Desk tile
# and check-lab keep using port 80. The client-ssl profile is separate from bank_clientssl (the S3 PQC profile) and
# uses default ciphers, so every browser can connect and S3 is not affected.
# Run as root on each LTM:   ./transfer-https.sh            (DC is taken from the hostname: dc1-ltm / dc2-ltm)
#                            ./transfer-https.sh dc2        to force it
# Safe to run again. Then, on the client: sudo ./client/trust-certs.sh
set -euo pipefail
DC="${1:-$(hostname -s | cut -d- -f1)}"
case "$DC" in
    dc1) TIP="${TIP:-10.1.10.112}" ;;
    dc2) TIP="${TIP:-10.1.10.122}" ;;
    *) echo "Could not tell the data centre from the hostname ($(hostname -s)). Run: $0 dc1|dc2"; exit 1 ;;
esac
HOST="${HOST_NAME:-transfer.f9f.com}"
# Find the existing port 80 transfer virtual server (its name differs between the fresh build, dc1_transfer_vs,
# and the adopted one, vs_onlinebanking_transfer) and reuse its pool and its name.
LINE="$(tmsh list ltm virtual one-line 2>/dev/null | grep -E "destination (/[A-Za-z0-9_.-]+/)?$TIP:80 " | head -1 || true)"
EXIST="$(echo "$LINE" | awk '{print $3}')"
FOUND_POOL="$(echo "$LINE" | sed -n 's/.* pool \(\/[A-Za-z0-9_.-]*\/\)\{0,1\}\([A-Za-z0-9_.-]*\) .*/\2/p')"
POOL="${POOL:-${FOUND_POOL:-${DC}_transfer_pool}}"
VS="${VS:-${EXIST:+${EXIST}_https}}"; VS="${VS:-${DC}_transfer_https_vs}"
echo "existing port 80 virtual server: ${EXIST:-none found}; pool: $POOL; new virtual server: $VS"
PROFILE="${PROFILE:-bank_transfer_clientssl}"

tmsh list ltm pool "$POOL" >/dev/null 2>&1 || { echo "Pool $POOL not found on this device. Is this the $DC LTM with the lab config applied?"; exit 1; }

echo "== certificate for $HOST"
tmsh list sys file ssl-key "$HOST.key" >/dev/null 2>&1 || tmsh create sys crypto key "$HOST.key" key-size 2048
tmsh list sys file ssl-cert "$HOST.crt" >/dev/null 2>&1 || \
    tmsh create sys crypto cert "$HOST.crt" common-name "$HOST" subject-alternative-name "DNS:$HOST" key "$HOST.key" lifetime 365

echo "== client-ssl profile $PROFILE (default ciphers)"
if tmsh list ltm profile client-ssl "$PROFILE" >/dev/null 2>&1; then
    tmsh modify ltm profile client-ssl "$PROFILE" cert-key-chain replace-all-with { transfer { cert "$HOST.crt" key "$HOST.key" } }
else
    tmsh create ltm profile client-ssl "$PROFILE" defaults-from clientssl cert-key-chain add { transfer { cert "$HOST.crt" key "$HOST.key" } }
fi

echo "== virtual server $VS ($TIP:443 -> $POOL)"
if tmsh list ltm virtual "$VS" >/dev/null 2>&1; then
    tmsh modify ltm virtual "$VS" pool "$POOL" profiles replace-all-with { tcp { } http { } "$PROFILE" { context clientside } }
else
    tmsh create ltm virtual "$VS" destination "$TIP:443" ip-protocol tcp pool "$POOL" \
        source-address-translation { type automap } profiles add { tcp { } http { } "$PROFILE" { context clientside } }
fi
tmsh save sys config >/dev/null
echo "== result"
tmsh list ltm virtual "$VS" destination pool profiles
echo
echo "Done. Test from the client:  curl -sk https://$HOST/transfer -o /dev/null -w '%{http_code}\n' --resolve $HOST:443:$TIP"
