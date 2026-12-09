#!/usr/bin/env python3
"""Big-screen leaderboard for the workshop. Run on any host the lab clients can reach.

  python3 scoreboard.py [port]          default port 8088

  POST /score                 from `game check` (JSON: name, player_id, scenario, points,
                              hints, attempts, revenue_lost)
  GET  /health                200 {"ok":true,"token_ok":bool}; the client uses it to see the board is up
  GET  /check-name?name=&player_id=   200 if the name is free or already yours, 409 if taken.
                              A new name is reserved and the player shows on the board at once (no points yet)
  POST /event                 from `game start` and `game skip` (JSON: name, player_id, scenario,
                              type = started | skipped), for the progress feed
  GET  /                      live leaderboard page for the projector: per-scenario columns and a
                              progress feed and a workshop countdown (player times are not tracked)
  GET  /leaderboard.json      players, ranked, with per-scenario status
  GET  /events.json           the progress feed, newest first
  GET  /timer.json            the workshop countdown: status (idle|running|paused|done), left, total
  POST /forget                a player starting over (token, JSON: player_id): removes only that player's
                              scores, feed entries and claimed names
  POST /reset                 facilitator (token): clears all scores, the progress feed and claimed names;
                              the timer is left alone. The admin page has a "Clear scores" button.
  POST /timer                 facilitator control (token): {"action": start|pause|resume|reset|add,
                              "minutes": N}. Or open /admin for buttons: the browser asks for a login (any user name, password = SCOREBOARD_ADMIN_PASS, default the token).
                              The countdown is only a clock for the room: it never affects scores.

Environment:
  SCOREBOARD_TOKEN   if set, POST /score and /check-name need the header X-Game-Token with this value
  SCOREBOARD_ADMIN_PASS  password for the /admin page (HTTP Basic, any user name); defaults to SCOREBOARD_TOKEN
  SCOREBOARD_STORE   where scores are kept (default: scores.json next to this file)

The latest result for each (player, scenario) wins, so a re-run replaces the earlier one.
A name belongs to the first player_id that used it; other players get 409.
"""
import base64
import hmac
import html
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STORE = Path(os.environ.get("SCOREBOARD_STORE", str(Path(__file__).resolve().parent / "scores.json")))
TOKEN = os.environ.get("SCOREBOARD_TOKEN")
ADMIN_PASS = os.environ.get("SCOREBOARD_ADMIN_PASS") or TOKEN
lock = threading.Lock()
scores = json.loads(STORE.read_text()) if STORE.exists() else {}   # "name|scenario" -> record
EVENTS_STORE = STORE.with_name(STORE.name + ".events")
events = json.loads(EVENTS_STORE.read_text()) if EVENTS_STORE.exists() else []   # oldest first
# Topic names are deliberately not shown: the board is visible to all players and would hint at the root cause.
SHORT = {}
N_SCEN = 5
CLAIMED_STORE = STORE.with_name(STORE.name + ".players")
claimed = json.loads(CLAIMED_STORE.read_text()) if CLAIMED_STORE.exists() else {}   # name -> player_id (signed in)
for _rec in scores.values():
    claimed.setdefault(_rec["name"], _rec.get("player_id"))


def save_claimed():
    CLAIMED_STORE.write_text(json.dumps(claimed))


TIMER_STORE = STORE.with_name(STORE.name + ".timer")
timer = json.loads(TIMER_STORE.read_text()) if TIMER_STORE.exists() else {"status": "idle", "total": 0, "end": None, "left": 0}


def timer_view():
    t = dict(timer)
    if t["status"] == "running":
        left = max(0, int(round(t["end"] - time.time())))
        if left == 0:
            t["status"] = "done"
        t["left"] = left
    return {"status": t["status"], "left": int(t.get("left") or 0), "total": int(t.get("total") or 0)}


def timer_apply(action, minutes):
    global timer
    cur = timer_view()
    if action == "start":
        secs = int(float(minutes) * 60)
        if secs <= 0:
            raise ValueError("minutes must be positive")
        timer = {"status": "running", "total": secs, "end": time.time() + secs, "left": secs}
    elif action == "pause" and cur["status"] == "running":
        timer = {"status": "paused", "total": cur["total"], "end": None, "left": cur["left"]}
    elif action == "resume" and cur["status"] == "paused":
        timer = {"status": "running", "total": cur["total"], "end": time.time() + cur["left"], "left": cur["left"]}
    elif action == "add" and cur["status"] in ("running", "paused", "done"):
        left = max(0, cur["left"] + int(float(minutes) * 60))
        total = max(cur["total"], left)
        timer = ({"status": "running", "total": total, "end": time.time() + left, "left": left} if cur["status"] != "paused"
                 else {"status": "paused", "total": total, "end": None, "left": left})
        if left == 0:
            timer = {"status": "done", "total": total, "end": None, "left": 0}
    elif action == "reset":
        timer = {"status": "idle", "total": 0, "end": None, "left": 0}
    TIMER_STORE.write_text(json.dumps(timer))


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
    for name in claimed:                                # signed in, even before the first ticket
        player(name)
    for rec in scores.values():
        p = player(rec["name"])
        p["total"] += rec["points"]
        p["solved"] += 1
        p["hints"] += rec.get("hints", 0)
        p["attempts"] += rec.get("attempts") or 0
        p["revenue_lost"] += rec.get("revenue_lost") or 0
        p["scenarios"][str(rec["scenario"])] = {"status": "passed", "points": rec["points"]}
    for ev in events:                                   # oldest first, so the last event wins
        if ev["type"] == "joined":
            continue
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
        if ev["type"] == "joined":
            out.append({"seq": ev["seq"], "type": "joined", "text": "%s joined" % ev["name"]})
            continue
        verb = {"started": "started", "skipped": "skipped", "passed": "fixed"}.get(ev["type"], ev["type"])
        text = "%s %s S%d" % (ev["name"], verb, ev["scenario"])
        if ev["type"] == "passed" and ev.get("points") is not None:
            text += " (+%d)" % ev["points"]
        out.append({"seq": ev["seq"], "type": ev["type"], "text": text})
    return out


PAGE_HTML = """<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Hall of Uptime</title><style>
:root{--bg:#000;--panel:#000;--line:#3a3a3a;--text:#fff;--mute:#e6e6e6;--dim:#7d7d7d;--green:#b2dfc4;--blue:#b8c6e5;--amber:#f9c286;--rose:#f8b2bf}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,"Segoe UI",system-ui,-apple-system,Arial,sans-serif;-webkit-font-smoothing:antialiased}
header{display:flex;align-items:flex-end;gap:16px;padding:36px 56px 24px}
.eyebrow{color:#e4002b;font-weight:600;font-size:16px;letter-spacing:3px;text-transform:uppercase}
h1{margin:6px 0 0;font-size:56px;font-weight:800;letter-spacing:-1px;line-height:1}.sub{color:var(--mute);font-size:16px;margin-top:10px}
.live{margin-left:auto;display:flex;align-items:center;gap:8px;color:var(--mute);font-size:14px;text-transform:uppercase;letter-spacing:2px}
.live i{width:10px;height:10px;border-radius:50%;background:var(--green);animation:bl 1.6s infinite}
main{padding:8px 56px 48px;max-width:1900px;margin:0 auto}
.stats{display:grid;grid-template-columns:1.5fr 1.5fr 1fr 1fr;gap:24px;margin-bottom:28px}
.stat{border-top:2px solid #fff;padding:12px 0 0}
.stat b{display:block;font-size:44px;font-weight:800;letter-spacing:-.5px;font-variant-numeric:tabular-nums;margin:4px 0 2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.stat span{color:var(--mute);font-size:16px}
.stat em{font-style:normal;color:var(--mute);font-size:15px}
.timer b{font-size:56px;letter-spacing:1px}.timer.warn b{color:var(--amber)}.timer.crit b{color:var(--rose);animation:bl 1s infinite}.timer.done b{color:var(--rose)}.timer.run b{color:var(--green)}
.leadname{color:var(--amber)}
.admin{display:flex;gap:8px;align-items:center;margin:-8px 0 20px;color:var(--mute);font-size:14px}.admin input{width:64px;background:#000;border:1px solid #fff;color:#fff;padding:8px 10px}.admin button{background:#000;border:1px solid #fff;color:#fff;padding:8px 14px;cursor:pointer;font:inherit;font-weight:600}.admin button:hover{background:#222}
.grid{display:grid;grid-template-columns:minmax(0,3fr) minmax(320px,1.05fr);gap:48px;align-items:start}
.card{background:var(--panel)}
.card>h2{margin:0 0 8px;font-size:28px;font-weight:800}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{padding:12px 12px;font-size:16px;font-weight:600;color:var(--mute);text-align:center;border-bottom:2px solid #fff;white-space:nowrap}
th:nth-child(2){text-align:left}
th small{display:block;font-size:13px;color:var(--mute);font-weight:400;margin-top:2px}
td{padding:0 12px;height:68px;border-bottom:1px solid var(--line);font-size:22px;white-space:nowrap}
tr:last-child td{border-bottom:0}tbody tr:hover td{background:#111}
.n{text-align:right}.c{text-align:center}
.rank{display:inline-flex;width:34px;height:34px;border-radius:50%;align-items:center;justify-content:center;font-size:16px;font-weight:800;background:#222;color:var(--mute)}
.r1{background:var(--amber);color:#000}.r2{background:var(--blue);color:#000}.r3{background:var(--green);color:#000}
.name{font-weight:600}.bar{height:5px;background:#222;margin-top:8px;width:170px;overflow:hidden}.bar i{display:block;height:100%;background:var(--green);transition:width .6s}
.pill{display:inline-block;min-width:46px;font-size:22px;font-weight:600}
.pass{color:var(--green)}.skip{color:var(--mute);font-size:15px;text-transform:uppercase;letter-spacing:1px;font-style:italic}.none{color:var(--dim)}
.work{color:var(--amber);font-size:15px;text-transform:uppercase;letter-spacing:1px}.work:before{content:"";display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--amber);margin-right:8px;animation:bl 1.2s infinite}
@keyframes bl{50%{opacity:.25}}
.tot{font-size:26px;font-weight:800}.lead .tot{color:var(--amber)}
.feed{max-height:760px;overflow:hidden}.f{display:flex;gap:12px;align-items:flex-start;padding:14px 0;border-bottom:1px solid var(--line);font-size:20px;line-height:1.35}
.f:last-child{border-bottom:0}.ic{flex:none;width:28px;height:28px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:14px;font-weight:800;margin-top:1px;color:#000}
.f.passed .ic{background:var(--green)}.f.skipped .ic{background:var(--amber)}.f.started .ic{background:var(--blue)}.f.joined .ic{background:var(--dim)}
.f .pts{color:var(--green);font-weight:600}.f b{font-weight:600}.f .t{color:var(--mute)}
.empty{color:var(--mute);padding:34px 22px;text-align:center;font-size:20px}
@media(max-width:1100px){.grid{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,1fr)}.card{overflow-x:auto}header{padding:24px}main{padding:8px 24px 32px}}
</style></head><body>
<header><div><div class=eyebrow>Five Nines Financial</div><h1>Hall of Uptime</h1><div class=sub>Resilience workshop &middot; live standings</div></div><div class=live><i></i>Live</div></header>
<main>
<div class=stats>
<div class="stat timer" id=tm><span>Time remaining</span><b id=clock>--:--</b><em id=tsub>Not started</em></div>
<div class=stat><span>Current leader</span><b id=lead class=leadname>&ndash;</b><em id=leadsub>No points yet</em></div>
<div class=stat><span>Players</span><b id=s1>0</b><em>in the room</em></div>
<div class=stat><span>Working on it now</span><b id=s3>0</b><em>scenarios in progress</em></div></div>
<div class=admin id=adm style="display:none"><span>Timer</span><input id=mins type=number min=1 value=90> min
<button onclick="tc('start')">Start</button><button onclick="tc('pause')">Pause</button><button onclick="tc('resume')">Resume</button><button onclick="tc('add',5)">+5</button><button onclick="tc('add',-5)">&minus;5</button><button onclick="tc('reset')">Reset</button><span style="flex:1"></span><button onclick="clr()">Clear scores</button></div>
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
 if(e.type==="joined")return'<div class="f joined"><span class=ic>+</span><div><b>'+esc(e.text.replace(/ joined$/,""))+'</b> <span class=t>joined</span></div></div>';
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
  document.getElementById("s1").textContent=ps.length;document.getElementById("s3").textContent=live;
  var top=ps.filter(function(p){return p.total>0&&p.total===ps[0].total}),L=document.getElementById("lead"),LS=document.getElementById("leadsub");
  if(top.length){L.textContent=top.length>2?top[0].name+" +"+(top.length-1):top.map(function(p){return p.name}).join(" & ");L.title=L.textContent;LS.textContent=top[0].total+" points"+(top.length>1?" (tied)":"")}else{L.innerHTML="&ndash;";LS.textContent="No points yet"}
  document.getElementById("f").innerHTML=ev.length?ev.slice(0,12).map(feedItem).join(""):'<div class=empty>Nothing yet. The silence is suspicious.</div>'
 }).catch(function(){})}
var TM={status:"idle",left:0,total:0,at:0},ADM=__ADMIN__,BASE="__BASE__";
if(ADM)document.getElementById("adm").style.display="flex";
function fmt(sec){var h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),s=sec%60,p=function(x){return(x<10?"0":"")+x};return(h?h+":"+p(m):p(m))+":"+p(s)}
function tick(){var el=document.getElementById("tm"),c=document.getElementById("clock"),sub=document.getElementById("tsub"),left=TM.left;
 if(TM.status==="running")left=Math.max(0,TM.left-Math.floor((Date.now()-TM.at)/1000));
 var st=TM.status==="running"&&left===0?"done":TM.status;
 el.className="stat timer"+(st==="running"?(left<=120?" crit":(left<=600?" warn":" run")):(st==="done"?" done":""));
 if(st==="idle"){c.textContent="--:--";sub.textContent="Not started"}
 else if(st==="done"){c.textContent="00:00";sub.textContent="Time is up. Pens down, please."}
 else{c.textContent=fmt(left);sub.textContent=st==="paused"?"Paused":(left<=120?"Final minutes":"of "+Math.round(TM.total/60)+" minutes")}}
function loadTimer(){fetch("/timer.json").then(function(r){return r.json()}).then(function(t){TM=t;TM.at=Date.now();tick()}).catch(function(){})}
function tc(a,m){var b={action:a,minutes:m===undefined?document.getElementById("mins").value:m};
 fetch(BASE+"/timer",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}).then(function(r){return r.json()}).then(function(t){if(t.status){TM=t;TM.at=Date.now();tick()}else alert("Timer: not authorised or bad request")})}
function clr(){if(!confirm("Clear ALL scores, the progress feed and player names?"))return;
 fetch(BASE+"/reset",{method:"POST"}).then(function(r){if(r.ok)draw();else alert("Reset: not authorised")})}
draw();setInterval(draw,3000);loadTimer();setInterval(loadTimer,5000);setInterval(tick,500);
</script></body></html>"""


def page(admin=False):
    return (PAGE_HTML.replace("__SHORT__", json.dumps({str(k): v for k, v in SHORT.items()}))
            .replace("__N__", str(N_SCEN))
            .replace("__ADMIN__", "true" if admin else "false")
            .replace("__BASE__", "/admin" if admin else "")).encode()


def name_taken(name, player_id):
    owner = claimed.get(name)
    return owner is not None and owner != player_id


def adopt_name(name, pid):
    """Give `name` to `pid`, moving across anything the player already has under an older name.

    Scores are keyed by "name|scenario", so without this a rename left the old rows in place and the
    player appeared on the board twice, with full points on both: `game name` clears each ticket's
    "posted" flag, so every passed ticket is sent again under the new name while the old entry stays.
    Fixing a typo after the first pass was enough to do it. Call this with the lock held.
    """
    moved = False
    for old in [n for n, owner in claimed.items() if owner == pid and pid and n != name]:
        for key in [k for k, r in scores.items() if r["name"] == old]:
            rec = scores.pop(key)
            rec["name"] = name
            scores["%s|%d" % (name, rec["scenario"])] = rec
            moved = True
        for e in events:
            if e["name"] == old:
                e["name"] = name
                moved = True
        claimed.pop(old, None)
        moved = True
    # Renaming can carry a second "joined" across; the player only joined once.
    seen, kept = False, []
    for e in events:
        if e["type"] == "joined" and e["name"] == name:
            if seen:
                moved = True
                continue
            seen = True
        kept.append(e)
    events[:] = kept
    claimed[name] = pid
    save_claimed()
    if moved:
        STORE.write_text(json.dumps(scores, indent=2))
        EVENTS_STORE.write_text(json.dumps(events))
    return seen          # True when the feed already shows this player joining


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

    def admin_ok(self):
        """HTTP Basic: any user name, the password is SCOREBOARD_ADMIN_PASS (default: the token)."""
        if ADMIN_PASS is None:
            return True
        try:
            kind, _, b64 = self.headers.get("Authorization", "").partition(" ")
            if kind.lower() != "basic":
                return False
            pw = base64.b64decode(b64).decode("utf-8", "replace").partition(":")[2]
            return hmac.compare_digest(pw.encode(), ADMIN_PASS.encode())
        except Exception:
            return False

    def admin_challenge(self):
        body = b"Admin login required"
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Hall of Uptime admin", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        with lock:
            if url.path == "/health":
                tok = self.headers.get("X-Game-Token")
                return self.send(200, json.dumps({"ok": True, "token_ok": (not TOKEN) or tok == TOKEN}).encode())
            if url.path == "/check-name":
                if not self.authorised():
                    return self.send(403, b'{"error":"bad token"}')
                q = urllib.parse.parse_qs(url.query)
                name, pid = q.get("name", [""])[0][:40], q.get("player_id", [""])[0]
                if not name:
                    return self.send(400, b'{"error":"name required"}')
                if name_taken(name, pid):
                    return self.send(409, b'{"error":"name taken"}')
                if name not in claimed:
                    if not adopt_name(name, pid):
                        add_event(name, 0, "joined")
                return self.send(200, b'{"ok":true}')
            if url.path == "/leaderboard.json":
                return self.send(200, json.dumps(leaderboard()).encode())
            if url.path == "/timer.json":
                return self.send(200, json.dumps(timer_view()).encode())
            if url.path == "/events.json":
                return self.send(200, json.dumps(feed()).encode())
            if url.path in ("/admin", "/admin/"):
                if not self.admin_ok():
                    return self.admin_challenge()
                return self.send(200, page(admin=True), "text/html; charset=utf-8")
            return self.send(200, page(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path in ("/admin/timer", "/admin/reset"):
            if not self.admin_ok():
                return self.admin_challenge()
            self.path = self.path[len("/admin"):]
            self.admin_passed = True
        if self.path == "/reset":
            if not (getattr(self, "admin_passed", False) or self.authorised()):
                return self.send(403, b'{"error":"bad token"}')
            with lock:
                scores.clear()
                events.clear()
                claimed.clear()
                save_claimed()
                STORE.write_text(json.dumps(scores))
                EVENTS_STORE.write_text(json.dumps(events))
            return self.send(200, b'{"ok":true}')
        if self.path == "/forget":
            # a player starting over: drop only that player's scores, feed entries and names
            if not self.authorised():
                return self.send(403, b'{"error":"bad token"}')
            try:
                pid = str(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))["player_id"])
                if not pid:
                    raise ValueError("no player")
            except Exception:
                return self.send(400, b'{"error":"bad request"}')
            with lock:
                names = {n for n, owner in claimed.items() if owner == pid}
                names |= {r["name"] for r in scores.values() if r.get("player_id") == pid}
                for k in [k for k, r in scores.items() if r["name"] in names]:
                    del scores[k]
                events[:] = [e for e in events if e["name"] not in names]
                for n in names:
                    claimed.pop(n, None)
                save_claimed()
                STORE.write_text(json.dumps(scores, indent=2))
                EVENTS_STORE.write_text(json.dumps(events))
            return self.send(200, b'{"ok":true}')
        if self.path == "/timer":
            if not (getattr(self, "admin_passed", False) or self.authorised()):
                return self.send(403, b'{"error":"bad token"}')
            try:
                raw = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                action = str(raw["action"])
                if action not in ("start", "pause", "resume", "reset", "add"):
                    raise ValueError("bad action")
                with lock:
                    timer_apply(action, raw.get("minutes", 0))
                    return self.send(200, json.dumps(timer_view()).encode())
            except Exception:
                return self.send(400, b'{"error":"bad request"}')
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
            if name not in claimed:
                # Same migration as /check-name: a score posted under a new name must not leave the
                # player's old entry behind on the board.
                adopt_name(name, pid)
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
