#!/bin/bash
# Client VM setup (Ubuntu 20.04): OpenSSL 3.5 into /opt/ossl35, the game CLI, and its settings.
# Run once as root while building the UDF image:
#   sudo ./setup-client.sh        (SCORE_TOKEN defaults to the lab token, or the one saved by an earlier run; SCORE_URL defaults to our scoreboard; override it with SCORE_URL=http://host:8088)
# Also installs Google Chrome (needs https://dl.google.com) and makes it the default browser, and sets the
# external address and split DNS (f9f.com -> the F5 DNS listeners 10.1.10.4 / 10.1.10.5; SKIP_DNS=1 to skip).
# The system OpenSSL 1.1.1 is left alone (static build into /opt, nothing replaces system libraries).
set -euo pipefail

OSSL_VERSION="${OSSL_VERSION:-3.5.0}"
OSSL_SHA256="${OSSL_SHA256:-344d0a79f1a9b08029b0744e2cc401a43f9c90acd1044d09a530b4885a8e9fc0}"  # pinned for 3.5.0
PREFIX=/opt/ossl35
LAB_DIR=/opt/resilience-lab
HERE="$(cd "$(dirname "$0")/.." && pwd)"

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
: "${SCORE_URL:=https://leaderboard.f5-hackathon.com}"
# On a re-run, reuse the settings already saved by an earlier run (the environment still wins if you set it).
PROFILE=/etc/profile.d/resilience-lab.sh
if [ -f "$PROFILE" ]; then
    saved() { grep -E "^export $1=" "$PROFILE" | tail -1 | cut -d= -f2- | sed "s/^'//; s/'\$//"; }
    [ -n "${SCORE_TOKEN:-}" ] || SCORE_TOKEN="$(saved GAME_SCORE_TOKEN)"
    [ -n "${BIGIP_PASS:-}" ] || BIGIP_PASS="$(saved BIGIP_PASS)"
fi
: "${SCORE_TOKEN:=f5@dmin123}"      # lab default; set SCORE_TOKEN=... if the scoreboard uses another token

echo "== Packages"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential perl curl ca-certificates python3 tcpdump tshark

if [ -x "$PREFIX/bin/openssl" ] && "$PREFIX/bin/openssl" version | grep -q "OpenSSL $OSSL_VERSION"; then
    echo "== OpenSSL $OSSL_VERSION already installed"
else
    echo "== Building OpenSSL $OSSL_VERSION (takes a few minutes)"
    work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
    curl -fsSL -o "$work/openssl.tar.gz" \
        "https://github.com/openssl/openssl/releases/download/openssl-$OSSL_VERSION/openssl-$OSSL_VERSION.tar.gz"
    echo "$OSSL_SHA256  $work/openssl.tar.gz" | sha256sum -c - || {
        echo "Checksum mismatch. If you changed OSSL_VERSION, also set OSSL_SHA256 from the OpenSSL release page."; exit 1; }
    tar -xzf "$work/openssl.tar.gz" -C "$work"
    ( cd "$work/openssl-$OSSL_VERSION"
      ./Configure --prefix="$PREFIX" --openssldir="$PREFIX/ssl" --libdir=lib no-docs no-tests no-shared
      make -j"$(nproc)"
      make install_sw install_ssldirs )
fi
OPENSSL_BIN="$PREFIX/bin/openssl"

echo "== Self-test: hybrid ML-KEM handshake over loopback"
"$OPENSSL_BIN" list -kem-algorithms | grep -qi mlkem || { echo "This build has no ML-KEM support."; exit 1; }
t="$(mktemp -d)"
"$OPENSSL_BIN" req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=selftest -keyout "$t/k" -out "$t/c" 2>/dev/null
"$OPENSSL_BIN" s_server -accept 14443 -cert "$t/c" -key "$t/k" -tls1_3 -groups X25519MLKEM768 -www >/dev/null 2>&1 &
srv=$!; sleep 1
out="$(echo | "$OPENSSL_BIN" s_client -connect 127.0.0.1:14443 -tls1_3 -groups X25519MLKEM768 -brief 2>&1 || true)"
kill "$srv" 2>/dev/null || true; rm -rf "$t"
echo "$out" | grep -i "group" || true
echo "$out" | grep -qi "X25519MLKEM768" || { echo "Self-test failed: no ML-KEM group negotiated."; echo "$out"; exit 1; }
echo "Self-test passed."

echo "== Google Chrome (131 or later, needed for the post-quantum browser test in S5)"
chrome_major() { google-chrome --version 2>/dev/null | sed -n 's/.* \([0-9]\+\)\..*/\1/p'; }
if [ "$(chrome_major || true)" -ge 131 ] 2>/dev/null; then
    echo "Chrome $(google-chrome --version) already installed"
else
    deb="$(mktemp -d)/google-chrome.deb"
    curl -fsSL -o "$deb" https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$deb"
    rm -f "$deb"
fi
# Make it the default browser for every user, so "Failed to execute default web browser" cannot happen.
update-alternatives --set x-www-browser /usr/bin/google-chrome-stable 2>/dev/null || true
update-alternatives --set gnome-www-browser /usr/bin/google-chrome-stable 2>/dev/null || true
if [ -n "${SUDO_USER:-}" ]; then
    sudo -u "$SUDO_USER" xdg-settings set default-web-browser google-chrome.desktop 2>/dev/null || true
fi
echo "Chrome: $(google-chrome --version)"

echo "== Game CLI"
mkdir -p "$LAB_DIR"
cp -r "$HERE/game" "$HERE/scenarios" "$LAB_DIR/"
cp "$HERE/client/check-lab.sh" "$LAB_DIR/check-lab.sh"; chmod +x "$LAB_DIR/check-lab.sh"; ln -sf "$LAB_DIR/check-lab.sh" /usr/local/bin/check-lab
chmod +x "$LAB_DIR"/game/game.py "$LAB_DIR"/scenarios/*/*.sh "$LAB_DIR"/scenarios/*.py
ln -sf "$LAB_DIR/game/game.py" /usr/local/bin/game

# Web version of the game: opens in the browser when the desktop session starts, plus a desktop launcher.
ICON=/usr/share/icons/hicolor/scalable/apps/resilience-lab.svg
install -Dm644 "$HERE/client/icon/resilience-lab.svg" "$ICON"
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -qf /usr/share/icons/hicolor 2>/dev/null || true
cat > /usr/share/applications/resilience-lab.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Service Desk
Icon=$ICON
Comment=Five Nines Financial incident queue
Exec=bash -lc "/usr/local/bin/game web"
Terminal=false
Categories=Education;
DESK
install -d /etc/xdg/autostart
cp /usr/share/applications/resilience-lab.desktop /etc/xdg/autostart/resilience-lab.desktop

# Desktop icon for every user (and for users created later, via /etc/skel). It must be executable, or XFCE asks
# "Untrusted application launcher" every time. HOMES can be overridden for testing.
for h in ${HOMES:-/home/* /etc/skel}; do
    [ -d "$h" ] || continue
    install -d "$h/Desktop"
    install -m 755 /usr/share/applications/resilience-lab.desktop "$h/Desktop/resilience-lab.desktop"
    chown --reference="$h" "$h/Desktop" "$h/Desktop/resilience-lab.desktop" 2>/dev/null || true
done

# Firefox as an "old browser" (no post-quantum key exchange) for the S5 scenario. Skip with SKIP_FIREFOX=1.
if [ -z "${SKIP_FIREFOX:-}" ]; then
    echo "== Old browser for S5 (Firefox without post-quantum)"
    "$(cd "$(dirname "$0")" && pwd)/setup-oldbrowser.sh" || echo "WARNING: old browser setup failed; rerun: sudo ./client/setup-oldbrowser.sh"
fi

# HTTPS for the Service Desk page (servicedesk.f9f.internal). Skip with SKIP_HTTPS=1. Must run before the trust step.
if [ -z "${SKIP_HTTPS:-}" ]; then
    echo "== Certificate for the Service Desk page"
    "$(cd "$(dirname "$0")" && pwd)/setup-https.sh" || echo "WARNING: HTTPS for the page failed; rerun: sudo ./client/setup-https.sh"
fi

# Trust the BIG-IPs' self-signed login and transfer certificates and the Service Desk one (no browser warnings). Needs the lab up. Skip with SKIP_TRUST=1.
if [ -z "${SKIP_TRUST:-}" ]; then
    echo "== Trusting the login VIP certificates"
    OPENSSL="$OPENSSL_BIN" "$(cd "$(dirname "$0")" && pwd)/trust-certs.sh" || echo "WARNING: could not trust the certificates; rerun: sudo ./client/trust-certs.sh"
fi

# The launcher above starts a login shell (bash -l), so the game gets these variables, BIGIP_PASS included.
cat > /etc/profile.d/resilience-lab.sh <<ENV
export OPENSSL=$OPENSSL_BIN
export GAME_SCORE_URL=$SCORE_URL
export GAME_SCORE_TOKEN='$SCORE_TOKEN'
export BIGIP_PASS='${BIGIP_PASS:-f5@dmin123}'
ENV
chmod 644 /etc/profile.d/resilience-lab.sh

echo "== DNS: f9f.com goes to the F5 DNS listeners"
# Split DNS: only f9f.com (login/transfer.f9f.com) and f9f.internal (lab hostnames, servicedesk) are sent to the
# DNS listeners on dc1-dns and dc2-dns.
# Everything else (Chrome and package downloads, GitHub, the scoreboard) keeps using the normal resolver.
# The ~ makes each of them a routing domain on the external interface. Skip with SKIP_DNS=1.
EXT_IF="${EXT_IF:-ens6}"
EXT_IP="${EXT_IP:-10.1.10.9}"
DNS_LISTENERS="${DNS_LISTENERS:-10.1.10.4,10.1.10.5}"
NETPLAN_FILE="${NETPLAN_FILE:-/etc/netplan/60-external.yaml}"
if [ "${SKIP_DNS:-0}" = 1 ]; then
    echo "SKIP_DNS=1: DNS settings left alone."
elif ! ip link show "$EXT_IF" >/dev/null 2>&1; then
    echo "WARNING: interface $EXT_IF not found, so the external network and DNS were not configured."
    echo "         Re-run with EXT_IF=<name> (see 'ip -br a'), or follow the manual step in docs/setup-guide.md."
else
    new="$(mktemp)"
    cat > "$new" <<NETPLAN
# Managed by resilience-lab client/setup-client.sh: external network address and split DNS for f9f.com.
network:
  version: 2
  renderer: networkd
  ethernets:
    $EXT_IF:
      addresses: [$EXT_IP/24]
      nameservers:
        addresses: [${DNS_LISTENERS//,/, }]
        search: [~f9f.com, ~f9f.internal]
NETPLAN
    if [ -f "$NETPLAN_FILE" ] && cmp -s "$new" "$NETPLAN_FILE"; then
        echo "$NETPLAN_FILE already up to date."
    else
        [ -f "$NETPLAN_FILE" ] && ! grep -q "Managed by resilience-lab" "$NETPLAN_FILE" && cp -p "$NETPLAN_FILE" "$NETPLAN_FILE.bak" \
            && echo "Existing $NETPLAN_FILE saved as $NETPLAN_FILE.bak"
        install -m 600 "$new" "$NETPLAN_FILE"
        netplan apply || echo "WARNING: netplan apply failed; check 'netplan try' and $NETPLAN_FILE."
        sleep 3
    fi
    rm -f "$new"
    RESOLVECTL="$(command -v resolvectl || command -v systemd-resolve || true)"
    if [ -n "$RESOLVECTL" ]; then
        "$RESOLVECTL" status "$EXT_IF" 2>/dev/null | grep -E "DNS Servers|DNS Domain" || true
        if "$RESOLVECTL" query login.f9f.com >/dev/null 2>&1; then
            echo "login.f9f.com resolves through the F5 listeners."
        else
            echo "NOTE: login.f9f.com did not resolve yet (the BIG-IPs may not be up while the image is built). Check later: resolvectl query login.f9f.com"
        fi
    fi
fi

echo
echo "Done. The web game starts at login (or run: game web). For the terminal version: game list"
echo "Edit /etc/profile.d/resilience-lab.sh if the BIG-IP password (default f5@dmin123) or addresses differ from the defaults"
echo "(BIGIP_PASS, APP_HOST, DC1_LTM, ... are read from the environment; see scenarios/lib.sh)."
