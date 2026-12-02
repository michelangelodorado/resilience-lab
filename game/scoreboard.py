#!/usr/bin/env python3
"""Big-screen leaderboard for the workshop. Run on any host the lab clients can reach.

  python3 scoreboard.py [port]          default port 8088

  POST /score                 from `game check` (JSON: name, player_id, scenario, points,
                              hints, attempts, revenue_lost)
  GET  /check-name?name=&player_id=   200 if the name is free or already yours, 409 if taken
  POST /event                 from `game start` and `game skip` (JSON: name, player_id, scenario,
                              type = started | skipped), for the progress feed
  GET  /                      live leaderboard page for the projector: per-scenario columns and a
                              progress feed (no times are shown or tracked)
  GET  /leaderboard.json      players, ranked, with per-scenario status
  GET  /events.json           the progress feed, newest first

Environment:
  SCOREBOARD_TOKEN   if set, POST /score and /check-name need the header X-Game-Token with this value
  SCOREBOARD_STORE   where scores are kept (default: scores.json next to this file)

The latest result for each (player, scenario) wins, so a re-run replaces the earlier one.
A name belongs to the first player_id that used it; other players get 409.
"""
import html
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STORE = Path(os.environ.get("SCOREBOARD_STORE", str(Path(__file__).resolve().parent / "scores.json")))
TOKEN = os.environ.get("SCOREBOARD_TOKEN")
lock = threading.Lock()
scores = json.loads(STORE.read_text()) if STORE.exists() else {}   # "name|scenario" -> record
EVENTS_STORE = STORE.with_name(STORE.name + ".events")
events = json.loads(EVENTS_STORE.read_text()) if EVENTS_STORE.exists() else []   # oldest first
SHORT = {1: "Login", 2: "Transfer", 3: "PQC", 4: "Wide IP", 5: "TTL"}
N_SCEN = 5
claimed = {}                                                       # name -> player_id (from /check-name)
for _rec in scores.values():
    claimed.setdefault(_rec["name"], _rec.get("player_id"))


def add_event(name, scenario, kind, points=None):
    events.append({"seq": (events[-1]["seq"] + 1) if events else 1, "name": name,
                   "scenario": scenario, "type": kind, "points": points})
    del events[:-300]
    EVENTS_STORE.write_text(json.dumps(events))


def leaderboard():
    players = {}

    def player(name):
        return players.setdefault(name, {"name": name, "total": 0, "solved": 0, "hints": 0, "attempts": 0,
                                         "revenue_lost": 0, "scenarios": {}, "current": None})
    for rec in scores.values():
        p = player(rec["name"])
        p["total"] += rec["points"]
        p["solved"] += 1
        p["hints"] += rec.get("hints", 0)
        p["attempts"] += rec.get("attempts") or 0
        p["revenue_lost"] += rec.get("revenue_lost") or 0
        p["scenarios"][str(rec["scenario"])] = {"status": "passed", "points": rec["points"]}
    for ev in events:                                   # oldest first, so the last event wins
        p = player(ev["name"])
        key = str(ev["scenario"])
        if ev["type"] == "started":
            p["current"] = ev["scenario"]
            if key not in p["scenarios"]:
                p["scenarios"][key] = {"status": "working", "points": 0}
        elif ev["type"] == "skipped":
            if p["current"] == ev["scenario"]:
                p["current"] = None
            if p["scenarios"].get(key, {}).get("status") != "passed":
                p["scenarios"][key] = {"status": "skipped", "points": 0}
        elif ev["type"] == "passed" and p["current"] == ev["scenario"]:
            p["current"] = None
    return sorted(players.values(), key=lambda p: (-p["total"], p["hints"], p["attempts"], p["name"]))


def feed(limit=14):
    out = []
    for ev in reversed(events[-limit:]):
        label = SHORT.get(ev["scenario"], "S%d" % ev["scenario"])
        verb = {"started": "started", "skipped": "skipped", "passed": "fixed"}.get(ev["type"], ev["type"])
        text = "%s %s S%d %s" % (ev["name"], verb, ev["scenario"], label)
        if ev["type"] == "passed" and ev.get("points") is not None:
            text += " (+%d)" % ev["points"]
        out.append({"seq": ev["seq"], "type": ev["type"], "text": text})
    return out


PAGE_HTML = """<!DOCTYPE html><html><head><meta charset=utf-8><title>Hall of Uptime</title><style>
body{font-family:system-ui,sans-serif;margin:0;background:#10151c;color:#e8edf3}
.top{padding:1.2rem 2.5rem;border-bottom:1px solid #2a3340}h1{font-weight:500;margin:0;font-size:2rem}
.grid{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,1.1fr);gap:2rem;padding:1.5rem 2.5rem}
table{width:100%;border-collapse:collapse;font-size:1.45rem}
th,td{padding:.55rem .8rem;text-align:left;border-bottom:1px solid #2a3340;white-space:nowrap}
th{color:#8fa1b5;font-weight:500;font-size:1.05rem}th small{display:block;font-size:.8rem;color:#5f7287}
.n{text-align:right}.c{text-align:center}tr.lead td{color:#ffd166}
.pass{color:#6ee7a0}.work{color:#6cb6ff}.skip{color:#e0b341}.none{color:#44515f}
.dot{display:inline-block;width:.7rem;height:.7rem;border-radius:50%;background:#6cb6ff;animation:p 1.2s infinite}
@keyframes p{50%{opacity:.25}}
h2{font-weight:500;font-size:1.2rem;color:#8fa1b5;margin:0 0 .8rem}
.f{font-size:1.2rem;padding:.55rem .2rem;border-bottom:1px solid #2a3340}.f.passed{color:#6ee7a0}.f.skipped{color:#e0b341}.f.started{color:#9fb3c8}
.empty{color:#5f7287;font-size:1.1rem}
</style></head><body>
<div class=top><h1>Hall of Uptime: Five Nines Financial</h1></div>
<div class=grid><div><table id=t></table></div><div><h2>Progress</h2><div id=f></div></div></div>
<script>
var SHORT=__SHORT__,N=__N__;
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function cell(p,n){var s=p.scenarios[String(n)];
 if(!s)return'<td class="c none">-</td>';
 if(s.status==="passed")return'<td class="c pass">'+s.points+"</td>";
 if(s.status==="working")return'<td class="c work"><span class=dot></span></td>';
 return'<td class="c skip">skip</td>'}
function draw(){
 Promise.all([fetch("/leaderboard.json").then(function(r){return r.json()}),fetch("/events.json").then(function(r){return r.json()})]).then(function(a){
  var ps=a[0],ev=a[1],h='<tr><th>#</th><th>Player</th>';
  for(var n=1;n<=N;n++)h+='<th class=c>S'+n+'<small>'+esc(SHORT[n]||"")+'</small></th>';
  h+='<th class=n>Total</th><th class=n>Hints</th></tr>';
  ps.forEach(function(p,i){h+='<tr'+(i===0&&p.total>0?' class=lead':'')+'><td>'+(i+1)+'</td><td>'+esc(p.name)+'</td>';
   for(var n=1;n<=N;n++)h+=cell(p,n);
   h+='<td class=n>'+p.total+'</td><td class=n>'+p.hints+'</td></tr>'});
  if(!ps.length)h+='<tr><td colspan='+(N+4)+' class=empty>Waiting for the first brave engineer...</td></tr>';
  document.getElementById("t").innerHTML=h;
  document.getElementById("f").innerHTML=ev.length?ev.map(function(e){return'<div class="f '+e.type+'">'+esc(e.text)+'</div>'}).join(""):'<div class=empty>Nothing yet. The silence is suspicious.</div>'
 }).catch(function(){})}
draw();setInterval(draw,3000);
</script></body></html>"""


def page():
    return (PAGE_HTML.replace("__SHORT__", json.dumps({str(k): v for k, v in SHORT.items()}))
            .replace("__N__", str(N_SCEN))).encode()


def name_taken(name, player_id):
    owner = claimed.get(name)
    return owner is not None and owner != player_id


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorised(self):
        return TOKEN is None or self.headers.get("X-Game-Token") == TOKEN

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        with lock:
            if url.path == "/check-name":
                if not self.authorised():
                    return self.send(403, b'{"error":"bad token"}')
                q = urllib.parse.parse_qs(url.query)
                name, pid = q.get("name", [""])[0][:40], q.get("player_id", [""])[0]
                if not name:
                    return self.send(400, b'{"error":"name required"}')
                if name_taken(name, pid):
                    return self.send(409, b'{"error":"name taken"}')
                claimed.setdefault(name, pid)
                return self.send(200, b'{"ok":true}')
            if url.path == "/leaderboard.json":
                return self.send(200, json.dumps(leaderboard()).encode())
            if url.path == "/events.json":
                return self.send(200, json.dumps(feed()).encode())
            return self.send(200, page(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path not in ("/score", "/event"):
            return self.send(404, b"{}")
        if not self.authorised():
            return self.send(403, b'{"error":"bad token"}')
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = json.loads(self.rfile.read(length))
            name, pid = str(raw["name"])[:40], str(raw.get("player_id", ""))
            scenario = int(raw["scenario"])
            if self.path == "/score":
                rec = {"name": name, "player_id": pid, "scenario": scenario, "points": int(raw["points"]),
                       "hints": int(raw.get("hints", 0)), "attempts": int(raw.get("attempts") or 0),
                       "revenue_lost": raw.get("revenue_lost")}
            else:
                kind = str(raw["type"])
                if kind not in ("started", "skipped"):
                    raise ValueError("bad type")
        except Exception:
            return self.send(400, b'{"error":"bad request"}')
        with lock:
            if name_taken(name, pid):
                return self.send(409, b'{"error":"name taken"}')
            claimed.setdefault(name, pid)
            if self.path == "/score":
                scores["%s|%d" % (name, scenario)] = rec
                STORE.write_text(json.dumps(scores, indent=2))
                add_event(name, scenario, "passed", rec["points"])
            else:
                add_event(name, scenario, kind)
        self.send(200, b'{"ok":true}')


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8088
    print("scoreboard on :%d%s" % (port, " (token required)" if TOKEN else ""), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
