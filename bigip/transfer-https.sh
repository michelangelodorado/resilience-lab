#!/bin/bash
# Moves the transfer service (transfer.f9f.com) from HTTP port 80 to HTTPS port 443, so the page has a padlock.
# It changes the EXISTING transfer virtual server in place (the name stays, for example vs_onlinebanking_transfer):
# destination :80 -> :443 and a client-ssl profile added. Its pool is not touched, so scenario 2 works as before.
# The client-ssl profile (bank_transfer_clientssl, default ciphers, certificate for transfer.f9f.com) is separate from
# the S5 PQC profile, so S5 is not affected.
#
# Run as root in the BIG-IP shell (bash, not tmsh), in this order:
#   ./transfer-https.sh dc1      on dc1-ltm
#   ./transfer-https.sh dc2      on dc2-ltm
#   ./transfer-https.sh dns      on dc1-dns (and dc2-dns if the GTM config does not sync): the GTM servers list the
#                                transfer virtual servers by address and port, so they must follow to :443
# Safe to run again. Then, on the client: sudo ./client/trust-certs.sh
# To go back to HTTP:  ./transfer-https.sh dc1 http   (and dns http), the same way.
set -euo pipefail
MODE="${1:-}"; BACK="${2:-}"
case "$MODE" in
    dc1) TIP="${TIP:-10.1.10.112}" ;;
    dc2) TIP="${TIP:-10.1.10.122}" ;;
    dns) ;;
    *) echo "usage: $0 dc1|dc2|dns [http]"; exit 1 ;;
esac
if [ "$BACK" = http ]; then NEWP=80; OLDP=443; else NEWP=443; OLDP=80; fi
HOST="${HOST_NAME:-transfer.f9f.com}"
PROFILE="${PROFILE:-bank_transfer_clientssl}"

if [ "$MODE" = dns ]; then
    echo "== GTM servers: transfer virtual servers $OLDP -> $NEWP"
    n=0
    for ip in 10.1.10.112 10.1.10.122; do
        # prints: <gtm server> <virtual server> for the virtual server at $ip:$OLDP (the port may be shown as http/https)
        tmsh list gtm server | awk -v ip="$ip" -v old="$OLDP" '
            $1 == "gtm" && $2 == "server" { srv = $3; invs = 0 }
            $1 == "virtual-servers" { invs = 1; next }
            invs && $2 == "{" && NF == 2 { vs = $1 }
            invs && $1 == "destination" {
                d = $2; sub(/^\/[A-Za-z0-9_.-]+\//, "", d)
                if (d == ip ":" old || (old == 80 && d == ip ":http") || (old == 443 && d == ip ":https")) print srv, vs
            }' | while read -r srv vs; do
            echo "   $srv / $vs: $ip:$OLDP -> $ip:$NEWP"
            tmsh modify gtm server "$srv" virtual-servers modify { "$vs" { destination "$ip:$NEWP" } }
        done
        n=$((n+1))
    done
    tmsh save sys config >/dev/null
    echo "== result"; tmsh show gtm server 2>/dev/null | grep -E "Gtm::Server|Availability|Gtm::Virtual" | head -20 || true
    echo "Done. Check that transfer.f9f.com still resolves and shows available (tmsh show gtm wideip a transfer.f9f.com)."
    exit 0
fi

# ---- LTM ----
# tmsh prints port 80 as "http" and 443 as "https", and may add a partition and a route domain (/Common/10.1.10.112%0:http)
case "$OLDP" in 80) OLDN="80|http" ;; *) OLDN="443|https" ;; esac
LINE="$(tmsh list ltm virtual one-line 2>/dev/null | grep -E "destination (/[A-Za-z0-9_.-]+/)?$TIP(%[0-9]+)?:($OLDN) " | head -1 || true)"
[ -n "$LINE" ] || { case "$NEWP" in 80) NEWN="80|http" ;; *) NEWN="443|https" ;; esac
    LINE="$(tmsh list ltm virtual one-line 2>/dev/null | grep -E "destination (/[A-Za-z0-9_.-]+/)?$TIP(%[0-9]+)?:($NEWN) " | head -1 || true)"; }
VS="${VS:-$(echo "$LINE" | awk '{print $3}')}"
[ -n "$VS" ] || { echo "No virtual server found on $TIP:$OLDP. Is the lab config applied on this device? Find its name with: tmsh list ltm virtual destination   then run: VS=<name> $0 $MODE ${BACK}"; exit 1; }
echo "transfer virtual server: $VS"

if [ "$BACK" = http ]; then
    echo "== $VS back to $TIP:80 without TLS"
    tmsh modify ltm virtual "$VS" destination "$TIP:80" profiles replace-all-with { tcp { } http { } }
else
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
    echo "== $VS: $TIP:80 -> $TIP:443 with $PROFILE"
    tmsh modify ltm virtual "$VS" destination "$TIP:443" profiles replace-all-with { tcp { } http { } "$PROFILE" { context clientside } }
fi
tmsh save sys config >/dev/null
echo "== result"
tmsh list ltm virtual "$VS" destination pool profiles
echo
echo "Done. Next: $0 dns on the DNS device. Test from the client:"
echo "  curl -sk https://$HOST/transfer -o /dev/null -w '%{http_code}\n'"
