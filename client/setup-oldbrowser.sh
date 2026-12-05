#!/bin/bash
# Installs Firefox and two desktop launchers that behave like OLD clients, for the S3 (post-quantum) scenario:
#   "Old Browser (no PQC)"  Firefox with post-quantum key exchange off: TLS 1.3, classical groups only
#   "Old Client (TLS 1.2)"  the same, capped at TLS 1.2
# Both use their own throw-away profile (~/.old-browser-*), so the normal browser is untouched.
# Run on the client as root:  sudo ./client/setup-oldbrowser.sh      Skip the download: SKIP_DOWNLOAD=1
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo."; exit 1; }
HERE="$(cd "$(dirname "$0")/.." && pwd)"
FF_DIR="${FF_DIR:-/opt/firefox}"
START_URL="${START_URL:-https://login.f9f.com/}"
BIN_DIR="${BIN_DIR:-/usr/local/bin}"
APPS_DIR="${APPS_DIR:-/usr/share/applications}"

if [ ! -x "$FF_DIR/firefox" ] && [ -z "${SKIP_DOWNLOAD:-}" ]; then
    echo "== Installing Firefox into $FF_DIR (Mozilla tarball; the Ubuntu package is a snap and does not suit the lab)"
    export DEBIAN_FRONTEND=noninteractive
    apt-get install -y -qq curl bzip2 xz-utils libgtk-3-0 libdbus-glib-1-2 libx11-xcb1 libxt6 >/dev/null
    apt-get install -y -qq libasound2 >/dev/null 2>&1 || apt-get install -y -qq libasound2t64 >/dev/null 2>&1 || true
    t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
    curl -fsSL -o "$t/ff.tar" "https://download.mozilla.org/?product=firefox-latest-ssl&os=linux64&lang=en-US"
    mkdir -p "$FF_DIR.new"
    tar -xf "$t/ff.tar" -C "$FF_DIR.new" --strip-components=1
    rm -rf "$FF_DIR"; mv "$FF_DIR.new" "$FF_DIR"
fi
[ -x "$FF_DIR/firefox" ] || [ -n "${SKIP_DOWNLOAD:-}" ] || { echo "Firefox is not at $FF_DIR/firefox"; exit 1; }

# One wrapper per client type. It rewrites user.js on every start, so the settings cannot drift.
mk_wrapper() {  # name, profile dir name, max tls (3 = TLS 1.2, 4 = TLS 1.3)
    cat > "$BIN_DIR/$1" <<WRAP
#!/bin/bash
P="\$HOME/$2"
mkdir -p "\$P"
cat > "\$P/user.js" <<'PREFS'
user_pref("security.tls.enable_kyber", false);
user_pref("security.tls.enable_mlkem", false);
user_pref("network.http.http3.enable", false);
user_pref("network.http.http3.enable_kyber", false);
user_pref("security.tls.version.max", $3);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.startup.homepage", "$START_URL");
user_pref("browser.startup.page", 1);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);
user_pref("browser.tabs.warnOnClose", false);
user_pref("network.dns.disableIPv6", true);
PREFS
exec "$FF_DIR/firefox" --no-remote --profile "\$P" "\${1:-$START_URL}"
WRAP
    chmod 755 "$BIN_DIR/$1"
}
mk_wrapper old-browser .old-browser-tls13 4
mk_wrapper old-client .old-browser-tls12 3

ICON="$FF_DIR/browser/chrome/icons/default/default128.png"
[ -f "$ICON" ] || ICON=web-browser
mk_desktop() {  # file, name, comment, exec
    cat > "$APPS_DIR/$1.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=$2
Comment=$3
Exec=$4
Icon=$ICON
Terminal=false
Categories=Network;
DESK
}
mk_desktop old-browser "Old Browser (no PQC)" "Firefox without post-quantum key exchange" old-browser
mk_desktop old-client "Old Client (TLS 1.2)" "Firefox limited to TLS 1.2" old-client

# Desktop icons must be executable, or XFCE asks "Untrusted application launcher". HOMES can be overridden for testing.
for h in ${HOMES:-/home/* /etc/skel}; do
    [ -d "$h" ] || continue
    install -d "$h/Desktop"
    for f in old-browser old-client; do
        install -m 755 "$APPS_DIR/$f.desktop" "$h/Desktop/$f.desktop"
        chown --reference="$h" "$h/Desktop" "$h/Desktop/$f.desktop" 2>/dev/null || true
    done
done
echo "Done. Desktop icons: 'Old Browser (no PQC)' and 'Old Client (TLS 1.2)'. Both open $START_URL"
