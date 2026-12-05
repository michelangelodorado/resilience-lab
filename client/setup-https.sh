#!/bin/bash
# Gives the Service Desk page (servicedesk.f9f.internal) a certificate, so the game serves HTTPS and shows a padlock.
# Creates /etc/resilience-lab/tls/servicedesk.{crt,key} once (it keeps an existing pair, so clones of the golden
# environment share it and the trust added by trust-certs.sh stays valid). The page switches to https by itself
# the next time `game web` starts. Remove the two files to go back to plain http.
#   sudo ./client/setup-https.sh && sudo ./client/trust-certs.sh && pkill -f "game web"
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo."; exit 1; }
D="${GAME_TLS_DIR:-/etc/resilience-lab/tls}"
NAME="${GAME_WEB_HOST:-servicedesk.f9f.internal}"
OPENSSL="${SYS_OPENSSL:-openssl}"
mkdir -p "$D"
if [ -f "$D/servicedesk.crt" ] && [ -f "$D/servicedesk.key" ]; then
    echo "Certificate already there: $D/servicedesk.crt (kept)"
else
    "$OPENSSL" req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$NAME" \
        -addext "subjectAltName=DNS:$NAME,DNS:localhost,IP:127.0.0.1" \
        -keyout "$D/servicedesk.key" -out "$D/servicedesk.crt" 2>/dev/null
    echo "Created $D/servicedesk.crt for $NAME (valid 825 days)"
fi
# The game runs as the participant, so the key must be readable. It only protects a page on 127.0.0.1.
chmod 755 "$D"; chmod 644 "$D/servicedesk.crt" "$D/servicedesk.key"

# Let the game (it runs as the participant) listen on 443, so the address has no port: https://servicedesk.f9f.internal/
# Without this it falls back to port 8080.
echo "net.ipv4.ip_unprivileged_port_start=443" > /etc/sysctl.d/60-resilience-lab-ports.conf
sysctl -q -w net.ipv4.ip_unprivileged_port_start=443 || echo "WARNING: could not set the sysctl; the page will use port 8080"
echo "The page will be at https://$NAME/  (restart it: pkill -f 'game web', then click the Service Desk icon)"
