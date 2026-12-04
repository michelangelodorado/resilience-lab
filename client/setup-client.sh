#!/bin/bash
# Client VM setup (Ubuntu 20.04): OpenSSL 3.5 into /opt/ossl35, the game CLI, and its settings.
# Run once as root while building the UDF image:
#   sudo SCORE_TOKEN=<token> ./setup-client.sh        (SCORE_URL defaults to our scoreboard; override it with SCORE_URL=http://host:8088)
# Also installs Google Chrome (needs https://dl.google.com) and makes it the default browser.
# The system OpenSSL 1.1.1 is left alone (static build into /opt, nothing replaces system libraries).
set -euo pipefail

OSSL_VERSION="${OSSL_VERSION:-3.5.0}"
OSSL_SHA256="${OSSL_SHA256:-344d0a79f1a9b08029b0744e2cc401a43f9c90acd1044d09a530b4885a8e9fc0}"  # pinned for 3.5.0
PREFIX=/opt/ossl35
LAB_DIR=/opt/resilience-lab
HERE="$(cd "$(dirname "$0")/.." && pwd)"

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
: "${SCORE_URL:=https://leaderboard.f5aseanlab.com}"
: "${SCORE_TOKEN:?set SCORE_TOKEN to the scoreboard token}"

echo "== Packages"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential perl curl ca-certificates python3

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

echo "== Google Chrome (131 or later, needed for the post-quantum browser test in S3)"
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
cat > /usr/share/applications/resilience-lab.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Service Desk
Comment=Five Nines Financial incident queue
Exec=bash -lc "/usr/local/bin/game web"
Terminal=false
Categories=Education;
DESK
install -d /etc/xdg/autostart
cp /usr/share/applications/resilience-lab.desktop /etc/xdg/autostart/resilience-lab.desktop

# The launcher above starts a login shell (bash -l), so the game gets these variables, BIGIP_PASS included.
cat > /etc/profile.d/resilience-lab.sh <<ENV
export OPENSSL=$OPENSSL_BIN
export GAME_SCORE_URL=$SCORE_URL
export GAME_SCORE_TOKEN=$SCORE_TOKEN
export BIGIP_PASS=${BIGIP_PASS:-f5@dmin123}
ENV
chmod 644 /etc/profile.d/resilience-lab.sh

echo
echo "Done. The web game starts at login (or run: game web). For the terminal version: game list"
echo "Edit /etc/profile.d/resilience-lab.sh if the BIG-IP password (default f5@dmin123) or addresses differ from the defaults"
echo "(BIGIP_PASS, APP_HOST, DC1_LTM, ... are read from the environment; see scenarios/lib.sh)."
