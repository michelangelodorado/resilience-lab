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


PAGE_HTML = """<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Hall of Uptime</title><style>
:root{--bg:#0b1220;--panel:#121c2e;--line:#22304a;--text:#e9eef7;--mute:#8b9bb4;--dim:#53627c;--teal:#2dd4bf;--green:#34d399;--blue:#60a5fa;--amber:#fbbf24;--gold:#f5c451;--silver:#b8c2d3;--bronze:#d99a6c}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 500px at 15% -10%,#14304a 0,transparent 60%),var(--bg);color:var(--text);font-family:Inter,"Segoe UI",system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
header{display:flex;align-items:center;gap:16px;padding:22px 40px;border-bottom:1px solid var(--line)}
.logo{width:44px;height:44px;border-radius:11px;background:#0f6f78;display:flex;align-items:center;justify-content:center;font:700 26px Georgia,serif;color:#fff;position:relative}
.logo:after{content:"";position:absolute;left:11px;right:11px;bottom:7px;height:3px;border-radius:2px;background:#f08a5d}
h1{margin:0;font-size:22px;font-weight:650;letter-spacing:.2px}.sub{color:var(--mute);font-size:13px;margin-top:2px}
.live{margin-left:auto;display:flex;align-items:center;gap:8px;color:var(--mute);font-size:13px;text-transform:uppercase;letter-spacing:1.2px}
.live i{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 0 #34d39966;animation:ping 1.8s infinite}
@keyframes ping{70%{box-shadow:0 0 0 9px #34d39900}100%{box-shadow:0 0 0 0 #34d39900}}
main{padding:26px 40px 40px;max-width:1600px;margin:0 auto}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:22px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 20px}
.stat b{display:block;font-size:32px;font-weight:650;letter-spacing:-.5px;font-variant-numeric:tabular-nums}.stat span{color:var(--mute);font-size:12px;text-transform:uppercase;letter-spacing:1.1px}
.grid{display:grid;grid-template-columns:minmax(0,3fr) minmax(300px,1.05fr);gap:22px;align-items:start}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.card>h2{margin:0;padding:16px 22px;font-size:12px;font-weight:600;color:var(--mute);text-transform:uppercase;letter-spacing:1.3px;border-bottom:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{padding:12px 10px;font-size:11px;font-weight:600;color:var(--mute);text-transform:uppercase;letter-spacing:1px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}
th small{display:block;font-size:10px;color:var(--dim);letter-spacing:.4px;text-transform:none;font-weight:500;margin-top:2px}
td{padding:14px 10px;border-bottom:1px solid #1a2740;font-size:17px;white-space:nowrap}
tr:last-child td{border-bottom:0}tbody tr:hover td{background:#16233a}
th:first-child,td:first-child{padding-left:22px}th:last-child,td:last-child{padding-right:22px}
.n{text-align:right}.c{text-align:center}
.rank{display:inline-flex;width:30px;height:30px;border-radius:50%;align-items:center;justify-content:center;font-size:14px;font-weight:700;background:#1b2942;color:var(--mute)}
.r1{background:#f5c45126;color:var(--gold);box-shadow:inset 0 0 0 1px #f5c45160}.r2{background:#b8c2d322;color:var(--silver);box-shadow:inset 0 0 0 1px #b8c2d355}.r3{background:#d99a6c22;color:var(--bronze);box-shadow:inset 0 0 0 1px #d99a6c55}
.name{font-weight:600}.bar{height:4px;border-radius:2px;background:#1b2942;margin-top:7px;width:150px;overflow:hidden}.bar i{display:block;height:100%;background:linear-gradient(90deg,#14b8a6,#34d399);border-radius:2px;transition:width .6s}
.pill{display:inline-block;min-width:46px;padding:4px 10px;border-radius:999px;font-size:14px;font-weight:600}
.pass{background:#34d39918;color:var(--green)}.skip{background:#fbbf2416;color:var(--amber);font-size:12px;text-transform:uppercase;letter-spacing:.8px}.none{color:var(--dim)}
.work{background:#60a5fa18;color:var(--blue);font-size:12px;text-transform:uppercase;letter-spacing:.8px}.work:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--blue);margin-right:6px;animation:bl 1.2s infinite}
@keyframes bl{50%{opacity:.25}}
.tot{font-size:20px;font-weight:700}.lead .tot{color:var(--gold)}
.feed{max-height:640px;overflow:hidden}.f{display:flex;gap:12px;align-items:flex-start;padding:13px 22px;border-bottom:1px solid #1a2740;font-size:14.5px;line-height:1.35}
.f:last-child{border-bottom:0}.ic{flex:none;width:24px;height:24px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;margin-top:1px}
.f.passed .ic{background:#34d39922;color:var(--green)}.f.skipped .ic{background:#fbbf2420;color:var(--amber)}.f.started .ic{background:#60a5fa22;color:var(--blue)}
.f .pts{color:var(--green);font-weight:600}.f b{font-weight:600}.f .t{color:var(--mute)}
.empty{color:var(--mute);padding:34px 22px;text-align:center;font-size:15px}
@media(max-width:1100px){.grid{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,1fr)}.card{overflow-x:auto}}
</style></head><body>
<header><div class=logo>9</div><div><h1>Hall of Uptime</h1><div class=sub>Five Nines Financial &middot; Resilience workshop</div></div><div class=live><i></i>Live</div></header>
<main>
<div class=stats><div class=stat><b id=s1>0</b><span>Players</span></div><div class=stat><b id=s2>0</b><span>Fixes by all players</span></div><div class=stat><b id=s3>0</b><span>Working on it now</span></div><div class=stat><b id=s4>0</b><span>Points scored</span></div></div>
<div class=grid>
<div class=card><h2>Leaderboard</h2><table id=t></table></div>
<div class=card><h2>Progress feed</h2><div class=feed id=f></div></div>
</div></main>
<script>
var SHORT=__SHORT__,N=__N__;
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function cell(p,n){var s=p.scenarios[String(n)];
 if(!s)return'<td class="c none">&ndash;</td>';
 if(s.status==="passed")return'<td class=c><span class="pill pass">'+s.points+"</span></td>";
 if(s.status==="working")return'<td class=c><span class="pill work">live</span></td>';
 return'<td class=c><span class="pill skip">skipped</span></td>'}
function feedItem(e){
 var m=/^(.*?) (started|skipped|fixed) (S\\d+ .*?)(?: \\(\\+(\\d+)\\))?$/.exec(e.text),ic=e.type==="passed"?"&#10003;":(e.type==="skipped"?"&#8631;":"&#9654;");
 var body=m?'<b>'+esc(m[1])+'</b> <span class=t>'+m[2]+'</span> '+esc(m[3])+(m[4]?' <span class=pts>+'+m[4]+'</span>':''):esc(e.text);
 return'<div class="f '+e.type+'"><span class=ic>'+ic+'</span><div>'+body+'</div></div>'}
function draw(){
 Promise.all([fetch("/leaderboard.json").then(function(r){return r.json()}),fetch("/events.json").then(function(r){return r.json()})]).then(function(a){
  var ps=a[0],ev=a[1],h='<thead><tr><th>#</th><th>Player</th>',solved=0,live=0,pts=0;
  for(var n=1;n<=N;n++)h+='<th class=c>S'+n+'<small>'+esc(SHORT[n]||"")+'</small></th>';
  h+='<th class=n>Total</th><th class=n>Hints</th></tr></thead><tbody>';
  ps.forEach(function(p,i){var done=0;for(var k in p.scenarios){var s=p.scenarios[k];if(s.status==="passed")done++;else if(s.status==="working")live++}
   solved+=done;pts+=p.total;var rc=(p.total>0&&i<3)?' r'+(i+1):'';
   h+='<tr'+(i===0&&p.total>0?' class=lead':'')+'><td><span class="rank'+rc+'">'+(i+1)+'</span></td><td><div class=name>'+esc(p.name)+'</div><div class=bar><i style="width:'+Math.round(100*done/N)+'%"></i></div></td>';
   for(var n=1;n<=N;n++)h+=cell(p,n);
   h+='<td class="n tot">'+p.total+'</td><td class="n" style="color:var(--mute)">'+p.hints+'</td></tr>'});
  h+='</tbody>';
  if(!ps.length)h='<tbody><tr><td class=empty colspan='+(N+4)+'>Waiting for the first brave engineer...</td></tr></tbody>';
  document.getElementById("t").innerHTML=h;
  document.getElementById("s1").textContent=ps.length;document.getElementById("s2").textContent=solved+" / "+(ps.length*N);document.getElementById("s3").textContent=live;document.getElementById("s4").textContent=pts;
  document.getElementById("f").innerHTML=ev.length?ev.slice(0,12).map(feedItem).join(""):'<div class=empty>Nothing yet. The silence is suspicious.</div>'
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
