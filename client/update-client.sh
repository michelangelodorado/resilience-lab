#!/usr/bin/env bash
# Refresh the installed copy of the lab on the client after a `git pull`:
#   sudo ./client/update-client.sh
# Copies game/, scenarios/ and check-lab into /opt/resilience-lab (what the `game` and `check-lab`
# commands run). Does not touch the scoreboard settings or reinstall anything.
set -e
LAB_DIR=/opt/resilience-lab
HERE="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
[ -d "$LAB_DIR" ] || { echo "$LAB_DIR not found: run client/setup-client.sh first"; exit 1; }
rm -rf "$LAB_DIR/game" "$LAB_DIR/scenarios"
cp -r "$HERE/game" "$HERE/scenarios" "$LAB_DIR/"
cp "$HERE/client/check-lab.sh" "$LAB_DIR/check-lab.sh"; chmod +x "$LAB_DIR/check-lab.sh"
ln -sf "$LAB_DIR/check-lab.sh" /usr/local/bin/check-lab
ln -sf "$LAB_DIR/game/game.py" /usr/local/bin/game
# Make the Service Desk launcher start a login shell, so it sees /etc/profile.d/resilience-lab.sh
# (scoreboard URL and token, BIGIP_PASS). Older installs started it without that.
ICON=/usr/share/icons/hicolor/scalable/apps/resilience-lab.svg
install -Dm644 "$HERE/client/icon/resilience-lab.svg" "$ICON"
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -qf /usr/share/icons/hicolor 2>/dev/null || true
for f in /usr/share/applications/resilience-lab.desktop /etc/xdg/autostart/resilience-lab.desktop /home/*/Desktop/resilience-lab.desktop /etc/skel/Desktop/resilience-lab.desktop; do
    [ -f "$f" ] || continue
    sed -i 's|^Exec=/usr/local/bin/game web$|Exec=bash -lc "/usr/local/bin/game web"|' "$f"
    grep -q '^Icon=' "$f" || sed -i "/^Name=/a Icon=$ICON" "$f"
done
echo "updated $LAB_DIR from $HERE ($(cd "$HERE" && git log --oneline 2>/dev/null | head -1))"
