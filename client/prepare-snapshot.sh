#!/bin/bash
# Run on the client of the golden environment just before you snapshot it.
# Puts the lab in its healthy starting state and removes everything that must not be copied to
# other participants (above all the player id in ~/.game/state.json: clones that share it would
# look like one player to the scoreboard and could not be told apart on name clashes).
#   export BIGIP_PASS='<lab password>'; sudo -E ./client/prepare-snapshot.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
LAB="${LAB_DIR:-/opt/resilience-lab}"
[ -d "$LAB/scenarios" ] || LAB="$HERE"
: "${BIGIP_PASS:?export BIGIP_PASS first (sudo -E keeps it)}"

echo "== Stopping the game page if it is running (it would write ~/.game again)"
pkill -f "game web" 2>/dev/null && echo stopped || echo "not running"

echo "== Backend members back to ok"
curl -fsS "http://${APP_HOST:-10.1.1.8}:9000/reset" >/dev/null && echo ok || echo "WARNING: backend reset failed"

echo "== Every scenario back to its healthy state"
for n in 1 2 3 4 5; do
    printf 'S%s: ' "$n"
    if "$LAB/scenarios/s$n/reset.sh" >/tmp/prep-s$n.log 2>&1; then echo ok; else echo "FAILED (see /tmp/prep-s$n.log)"; fi
done

echo "== Removing per-player and test leftovers"
for h in /root /home/*; do
    [ -d "$h" ] || continue
    rm -rf "$h/.game"
    : > "$h/.bash_history" 2>/dev/null || true
done
rm -f /tmp/check-lab-report.txt /tmp/check-lab.log /tmp/prep-s*.log.bak
rm -f /etc/profile.d/resilience-lab.sh.bak

echo
echo "Done. Next: run 'check-lab' (read-only) once to confirm the healthy state, then snapshot WITHOUT"
echo "starting the game again. A new participant picks their own name at first launch."
echo "Do not take the snapshot from a client where 'game' was used: its ~/.game/state.json carries a player id."
