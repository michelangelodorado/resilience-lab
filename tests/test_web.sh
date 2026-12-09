#!/bin/bash
# End-to-end test of the local web version: drives its HTTP API through S1 (name, start, hint,
# failing check, fix, passing check) against the local backend and the mock LTM.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"; WORK="$(mktemp -d)"
export APP_HOST=127.0.0.1 CHAOS_API=http://127.0.0.1:9000 DC1_LTM=127.0.0.1:18444 BIGIP_SCHEME=http
export DC2_LTM=127.0.0.1:18444   # the mock stands in for both LTMs, so reset's heal step stays local
export DC1_LOGIN_URL=http://127.0.0.1:18443/login DC1_TRANSFER_URL=http://127.0.0.1:18080/transfer
export MOCK_MON_TIMEOUT=3 SETTLE=4 EVENT_AT=3 DURATION=20 CLEAN_AFTER=10
export GAME_STATE="$WORK/state.json" GAME_SCORE_URL=http://127.0.0.1:18900
export SCOREBOARD_TOKEN=lab-secret GAME_SCORE_TOKEN=lab-secret SCOREBOARD_STORE="$WORK/scores.json"
export GAME_WEB_PORT=18950 DC1_DNS=127.0.0.1:18444
# This section talks plain HTTP, so keep webui.py away from a real Service Desk certificate. On a
# provisioned client /etc/resilience-lab/tls holds one (world-readable), webui.py then wraps its
# socket in TLS, and every request here died with RemoteDisconnected before the first assertion.
# The HTTPS section at the end points GAME_TLS_DIR at a certificate of its own.
export GAME_TLS_DIR="$WORK/no-tls"
python3 app-host/bankapp.py >/dev/null 2>&1 & A=$!
python3 tests/mock_ltm.py >/dev/null 2>&1 & M=$!
python3 game/scoreboard.py 18900 >/dev/null 2>&1 & B=$!
python3 game/webui.py --no-open >/dev/null 2>&1 & W=$!
trap 'kill $A $M $B $W 2>/dev/null; rm -rf "$WORK"' EXIT
sleep 2
python3 - <<'PY'
import json, time, urllib.request, subprocess, os
base = "http://127.0.0.1:18950"
fails = 0
def call(path, body=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))
def ok(label, cond, extra=""):
    global fails
    print(("PASS  " if cond else "FAIL  ") + label + ("" if cond else "  " + str(extra)))
    fails += 0 if cond else 1
html = urllib.request.urlopen(base + "/").read().decode()
ok("page is served", "Service Desk" in html and "Network diagram" in html)
import re, shutil, subprocess, tempfile
if not shutil.which("node"):
    # Say so rather than pass quietly: without node this suite cannot catch a syntax error in the
    # page script, and the client VMs do not have node installed.
    print("SKIP  page script syntax check and click-handler check (node is not installed)")
if shutil.which("node"):
    js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    tf = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False); tf.write(js); tf.close()
    chk = subprocess.run(["node", "--check", tf.name], capture_output=True, text=True)
    ok("page script has no syntax errors", chk.returncode == 0, chk.stderr[:300])
    _names = set()
    for h in re.findall(r'on(?:click|input|change)=\\?"([^"]*)', html):
        _names |= set(re.findall(r'\b([A-Za-z_]\w*)\(', h))
    _names -= {"if", "confirm", "return", "stopPropagation"}
    _missing = sorted(n for n in _names if not re.search(r'function\s+' + n + r'\s*\(', js))
    ok("every function used by a click handler exists (%d checked)" % len(_names), not _missing, _missing)
r = urllib.request.urlopen(base + "/architecture.svg"); svg = r.read().decode()
ok("network diagram is served", "svg" in r.headers.get("Content-Type", "") and "<svg" in svg and "dc1-ltm" in svg)
s = call("/api/state"); ok("needs a name first", s["needs_name"] and len(s["scenarios"]) == 5, s)
try:
    call("/api/name", {"name": " "}); code = 200
except urllib.error.HTTPError as e:
    code = e.code
ok("empty name refused", code == 400, code)
r = call("/api/name", {"name": "WebTester"}); ok("name accepted", r["ok"], r)
s = call("/api/state"); ok("name stored, no longer asked", not s["needs_name"] and s["name"] == "WebTester", s)
ok("briefing not yet seen", s["briefed"] is False, s)
r = call("/api/briefed", {}); s = call("/api/state"); ok("briefing stored once", r["ok"] and s["briefed"] is True, s)
pdf = urllib.request.urlopen(base + "/briefing.pdf"); ok("briefing PDF served", pdf.headers.get("Content-Type") == "application/pdf" and pdf.read(4) == b"%PDF")
_lb = json.load(urllib.request.urlopen("http://127.0.0.1:18900/leaderboard.json"))
ok("player shows on the leaderboard as soon as the name is set", any(p["name"] == "WebTester" and p["total"] == 0 for p in _lb), _lb)
_ev = json.load(urllib.request.urlopen("http://127.0.0.1:18900/events.json"))
for _i in range(30):
    _s = call("/api/state")
    if _s.get("board", {}).get("status") == "ok":
        break
    time.sleep(1)
ok("page state reports the leaderboard as connected (within 30 s)", _s.get("board", {}).get("status") == "ok", _s.get("board"))
ok("progress feed says the player joined", any(e["type"] == "joined" and "WebTester" in e["text"] for e in _ev), _ev)
r = call("/api/start", {"n": 1}); ok("start 1", r["ok"] and "ALERT" in r["message"], r)
cj = call("/captures/s5.json"); ok("S5 captures listed (3, one working)", len(cj["captures"]) == 3 and [c["works"] for c in cj["captures"]] == [True, False, False], cj.keys())
ok("S5 failing captures end in a fatal alert", all(any("Handshake Failure" in f["info"] for f in c["frames"]) for c in cj["captures"][1:]))
pc = urllib.request.urlopen(base + "/captures/s5-working.pcap", timeout=10).read(); ok("pcap download is a pcap", pc[:4] == bytes.fromhex("d4c3b2a1"), pc[:4])
bad = []
for u in ("/captures/../game.py", "/captures/other.pcap", "/captures/"):
    try: urllib.request.urlopen(base + u, timeout=10); bad.append(u)
    except urllib.error.HTTPError as e: pass
ok("only the listed capture files are served", not bad, bad)
s = call("/api/state"); ok("alert and hints in state", s["active"] == 1 and "one time in three" in s["alert"] and s["next_cost"] == 10, s)
r = call("/api/hint", {}); ok("hint 1", r["ok"] and "Hint 1" in r["message"], r)
s = call("/api/state"); ok("hint shown in state", len(s["hints_used"]) == 1 and s["next_cost"] == 20, s)
h = call("/api/health"); ok("health reports login degraded", "login" in h and h["login"]["ok"] < h["login"]["total"], h)
call("/api/check", {})
time.sleep(1); s = call("/api/state"); ok("check runs in the background", s["job"]["running"], s["job"])
r = None
try:
    urllib.request.urlopen(urllib.request.Request(base + "/api/hint", data=b"{}", headers={"Content-Type": "application/json"}))
except urllib.error.HTTPError as e:
    r = e.code
ok("other actions refused while checking", r == 409, r)
for _ in range(60):
    s = call("/api/state")
    if not s["job"]["running"]: break
    time.sleep(2)
ok("failed check reports NOT YET", s["job"]["passed"] is False and "NOT YET" in s["job"]["output"], s["job"])
subprocess.run(["bash", "scenarios/s1/fix.sh"], check=True)
call("/api/check", {})
for _ in range(60):
    time.sleep(2); s = call("/api/state")
    if not s["job"]["running"]: break
ok("passing check", s["job"]["passed"] is True and "PASSED" in s["job"]["output"], s["job"])
ok("score is 90 (100 - 10 hint)", s["total"] == 90 and s["active"] is None, s)
lb = json.load(urllib.request.urlopen("http://127.0.0.1:18900/leaderboard.json"))
ok("score reached the leaderboard", "WebTester" in json.dumps(lb), lb)
r = call("/api/start", {"n": 3}); ok("start 3 (GSLB scenario)", r["ok"], r)
h = call("/api/health"); ok("dns answer shown for GSLB scenario", "dns" in h, h)
r = call("/api/skip", {}); ok("skip", r["ok"] and "skipped" in r["message"], r)
r = call("/api/restart", {}); ok("start over", r["ok"] and "Started over" in r["message"], r)
import json as _j
_st = {"name": "Tester", "named": True, "scenarios": {}, "active": None}
_st["scenarios"] = {str(n): {"status": "passed", "points": 100, "hints": 0, "attempts": 0, "revenue_lost": 0} for n in range(1, 6)}
_st["active"] = None
_j.dump(_st, open(os.environ["GAME_STATE"], "w"))
r = call("/api/state"); ok("complete when all five tickets are resolved", r["complete"] is True and r["total"] == 500 and r["max_points"] == 500, r.get("complete"))
_st["scenarios"]["3"]["status"] = "skipped"; _j.dump(_st, open(os.environ["GAME_STATE"], "w"))
r = call("/api/state"); ok("not complete while a ticket is on hold", r["complete"] is False, r.get("complete"))
r = call("/api/restart", {}); ok("start over after completion", r["ok"], r)
s = call("/api/state"); ok("start over clears progress, asks for a name", s["needs_name"] and s["total"] == 0 and s["active"] is None and s["briefed"] is False, s)
lb = json.load(urllib.request.urlopen("http://127.0.0.1:18900/leaderboard.json"))
ok("start over removes the leaderboard entry", "WebTester" not in json.dumps(lb), lb)
r = call("/api/name", {"name": "EndTester"}); call("/api/briefed", {})
_pid = json.load(open(os.environ["GAME_STATE"]))["player_id"]
urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18900/score", data=json.dumps({"name": "EndTester", "player_id": _pid, "scenario": 1, "title": "t", "points": 80, "hints": 1, "attempts": 0, "revenue_lost": 0}).encode(), headers={"Content-Type": "application/json", "X-Game-Token": "lab-secret"}), timeout=5).read()
lb1 = json.load(urllib.request.urlopen("http://127.0.0.1:18900/leaderboard.json")); had = "EndTester" in json.dumps(lb1)
r = call("/api/end", {}); ok("end game succeeds", r["ok"] and "final score stays" in r["message"], r)
s = call("/api/state"); ok("end game clears progress, name and briefing", s["needs_name"] and s["total"] == 0 and s["active"] is None and s["briefed"] is False, s)
lb2 = json.load(urllib.request.urlopen("http://127.0.0.1:18900/leaderboard.json"))
ok("end game keeps the leaderboard entry", had and "EndTester" in json.dumps(lb2), lb2)
r = call("/api/name", {"name": "EndTester"}); ok("same name can be used again after end game", r["ok"], r)
raise SystemExit(fails)
PY
rc=$?
# HTTPS mode: with a certificate the page is served over TLS (verified against that certificate), without one over http
T="$(mktemp -d)"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=servicedesk.f9f.internal \
    -addext subjectAltName=DNS:servicedesk.f9f.internal,IP:127.0.0.1 -keyout "$T/servicedesk.key" -out "$T/servicedesk.crt" 2>/dev/null
GAME_TLS_DIR="$T" GAME_WEB_PORT=18951 python3 game/webui.py --no-open >/dev/null 2>&1 & W2=$!
sleep 2
code="$(curl -s --noproxy '*' --cacert "$T/servicedesk.crt" --resolve servicedesk.f9f.internal:18951:127.0.0.1 -o /dev/null -w '%{http_code}' https://servicedesk.f9f.internal:18951/)"
plain="$(curl -s --noproxy '*' -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18951/ || true)"
kill $W2 2>/dev/null; rm -rf "$T"
if [ "$code" = 200 ]; then echo "PASS  page served over https with the lab certificate"; else echo "FAIL  https page (got $code)"; rc=$((rc+1)); fi
if [ "$plain" != 200 ]; then echo "PASS  plain http refused when https is on"; else echo "FAIL  plain http answered"; rc=$((rc+1)); fi
if [ "$rc" -eq 0 ]; then echo "ALL WEB TESTS PASSED"; else echo "$rc WEB TEST(S) FAILED"; fi
exit "$rc"
