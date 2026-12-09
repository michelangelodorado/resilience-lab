#!/bin/bash
# End-to-end test of the `game` CLI: start, status, hints, failing check, fix,
# passing check, scoring, and the leaderboard. Uses the local backend app and the
# mock LTM, with shortened check timings. The mock is not BIG-IP.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
WORK="$(mktemp -d)"

export APP_HOST=127.0.0.1
export CHAOS_API=http://127.0.0.1:9000
export DC1_LTM=127.0.0.1:18444
export DC2_LTM=127.0.0.1:18444   # the mock stands in for both LTMs, so reset's heal step stays local
export BIGIP_SCHEME=http
export DC1_LOGIN_URL=http://127.0.0.1:18443/login
export DC1_TRANSFER_URL=http://127.0.0.1:18080/transfer
export MOCK_MON_TIMEOUT=3
export SETTLE=4 EVENT_AT=3 DURATION=20 CLEAN_AFTER=10
export GAME_STATE="$WORK/state.json" GAME_NAME=Tester
export GAME_SCORE_URL=http://127.0.0.1:18900
export SCOREBOARD_TOKEN=lab-secret GAME_SCORE_TOKEN=lab-secret
export DC1_DNS=127.0.0.1:18444 DNS_SERVER=127.0.0.1 DNS_PORT=15353 DC1_LOGIN_IP=10.1.1.111 DC2_LOGIN_IP=10.1.1.121 GSLB_TTL=5
export SCOREBOARD_STORE="$WORK/scores.json"

python3 app-host/bankapp.py >"$WORK/app.log" 2>&1 & APP_PID=$!
python3 tests/mock_ltm.py >"$WORK/mock.log" 2>&1 & MOCK_PID=$!
python3 game/scoreboard.py 18900 >"$WORK/sb.log" 2>&1 & SB_PID=$!
trap 'kill $APP_PID $MOCK_PID $SB_PID 2>/dev/null; rm -rf "$WORK"' EXIT
sleep 2

G="python3 $ROOT/game/game.py"
fails=0
# has <label> <regex> <command...>: command output must match the regex
has() {
    local label="$1" re="$2"; shift 2
    local out; out="$("$@" 2>&1)"
    if echo "$out" | grep -Eq "$re"; then echo "PASS  $label"; else echo "FAIL  $label"; echo "$out" | sed 's/^/        /'; fails=$((fails + 1)); fi
}

has "name accepted"                  "Hello, Tester"                $G name Tester
has "start 1 shows the alert"        "ALERT): I try to log in"      $G start 1
has "status shows degraded login"    "Login +DEGRADED"              $G status
has "hint 1"                         "Hint 1 of 3 \(costs 10"       $G hint
has "hint 2"                         "Hint 2 of 3 \(costs 20"       $G hint
has "check fails on broken lab"      "NOT YET"                      $G check
bash scenarios/s1/fix.sh
has "s1 check passes: 100 - 30 hints = 70" "Points: 70" $G check
has "score table shows 70 for s1"   "Login fails or hangs every third time I try +passed +70" $G score
has "start 2"                        "ALERT): I tried to pay my landlord"        $G start 2
bash scenarios/s2/fix.sh
has "s2 check passes, no hints"      "Points: 100"                  $G check
has "score table total"              "Total: 170 points"            $G score
has "duplicate name refused (other player)" "already taken"     env GAME_STATE="$WORK/other.json" python3 "$ROOT/game/game.py" name Tester
has "scoreboard rejects a missing token" "bad token"            curl -s -X POST -d '{}' http://127.0.0.1:18900/score
has "start 3 shows the alert"        "ALERT): The login page for my bank"     $G start 3
has "status shows the DNS answer"    "DNS answer for login.f9f.com" $G status
has "skip scores zero"               "skipped \(0 points\)"         $G skip
has "unavailable scenario refused"   "not available yet"            $G start 9
has "leaderboard has the player"     "\"name\": \"Tester\".*\"total\": 170" curl -s http://127.0.0.1:18900/leaderboard.json
has "leaderboard page renders"       "events.json"        curl -s http://127.0.0.1:18900/
has "feed: Tester fixed S1"          "Tester fixed S1 \(\+70\)"  curl -s http://127.0.0.1:18900/events.json
has "feed: Tester started S3"        "Tester started S3\b"    curl -s http://127.0.0.1:18900/events.json
has "feed: Tester skipped S3"        "Tester skipped S3\b"    curl -s http://127.0.0.1:18900/events.json
has "per-scenario: S1 passed, S3 skipped" "\"1\": \{\"status\": \"passed\", \"points\": 70\}.*\"3\": \{\"status\": \"skipped\"" curl -s http://127.0.0.1:18900/leaderboard.json

# game completion: not complete while a ticket is open or on hold, congratulations when all are resolved
python3 - <<PYEOF
import sys, json
sys.path.insert(0, "$ROOT/game")
import io, contextlib
import game as g
st = {"name": "Tester", "scenarios": {str(n): {"status": "passed", "points": 100, "hints": 0} for n in g.SCENARIOS}}
ok = g.all_passed(st)
st["scenarios"]["3"]["status"] = "skipped"
not_ok = not g.all_passed(st)
st["scenarios"]["3"]["status"] = "passed"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    g.print_congratulations(st)
out = buf.getvalue()
good = ok and not_ok and "CONGRATULATIONS, Tester" in out and "500 of 500" in out and "game is complete" in out and "Score breakdown" in out and "INC-0105" in out
print(("PASS" if good else "FAIL") + "  completion: all resolved = congratulations, on hold does not count")
sys.exit(0 if good else 1)
PYEOF
[ $? -eq 0 ] || fails=$((fails + 1))

# leaderboard health check: pending scores and the name are sent again when the board is back
python3 - <<PYEOF
import os, sys, json, urllib.request
sys.path.insert(0, "$ROOT/game")
import game as g
live = os.environ["GAME_SCORE_URL"]
st = {"name": "Retry Tester", "named": True, "player_id": "retry-1", "active": None,
      "scenarios": {"1": {"status": "passed", "points": 90, "hints": 1, "attempts": 0, "revenue_lost": 0}}}
g.STATE_PATH = type(g.STATE_PATH)("$WORK/retry-state.json")
os.environ["GAME_SCORE_URL"] = "http://127.0.0.1:1"
down = g.sync_board(st)
os.environ["GAME_SCORE_URL"] = live
up = g.sync_board(st)
lb = json.load(urllib.request.urlopen(live + "/leaderboard.json"))
mine = [p for p in lb if p["name"] == "Retry Tester"]
os.environ["GAME_SCORE_TOKEN"] = "wrong"
badtok = g.sync_board(dict(st))
good = (down["status"] == "down" and down["pending"] == 1 and up["status"] == "ok" and up["pending"] == 0
        and st["scenarios"]["1"].get("posted") and st.get("registered") and mine and mine[0]["total"] == 90
        and badtok["status"] == "token")
print(("PASS" if good else "FAIL") + "  leaderboard down: pending score and name are sent when it is back; bad token is reported", down, up, badtok)
sys.exit(0 if good else 1)
PYEOF
[ $? -eq 0 ] || fails=$((fails + 1))

# the reset scripts must fail loudly when the BIG-IP does not do what they asked
for n in 1 2 3 4 5; do
    out="$(DC1_LTM=127.0.0.1:1 DC1_DNS=127.0.0.1:1 bash scenarios/s$n/reset.sh 2>&1)"; rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -q "S$n reset\|verify:"; then echo "PASS  S$n reset fails loudly when the BIG-IP is unreachable"; else echo "FAIL  S$n reset fails loudly (exit $rc)"; echo "$out" | sed 's/^/        /'; fails=$((fails + 1)); fi
done
for n in 1 2 3 4 5; do
    out="$(bash scenarios/s$n/reset.sh 2>&1)"; rc=$?
    if [ "$rc" -eq 0 ]; then echo "PASS  S$n reset succeeds and verifies against the mock"; else echo "FAIL  S$n reset (exit $rc)"; echo "$out" | sed 's/^/        /'; fails=$((fails + 1)); fi
done

echo
if [ "$fails" -eq 0 ]; then echo "ALL GAME TESTS PASSED"; else echo "$fails GAME TEST(S) FAILED"; fi
exit "$fails"
