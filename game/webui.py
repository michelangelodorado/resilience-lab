#!/usr/bin/env python3
"""Local web version of the game, for the client VM browser.

  python3 webui.py            serves https://servicedesk.f9f.internal/ (port 443) when the client has a certificate
                              (client/setup-https.sh), else http://127.0.0.1:8080, and opens the browser
  game web                    the same thing through the CLI

It uses the same logic, state file, scoring and leaderboard as the `game` CLI, so the two
can be mixed. It listens on 127.0.0.1 only.
"""
import contextlib
import io
import json
import os
import socket
import ssl
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import game as g  # noqa: E402

PAGE = (Path(__file__).resolve().parent / "web" / "index.html")
BRIEF_PDF = (Path(__file__).resolve().parent / "web" / "briefing.pdf")
ARCH = (Path(__file__).resolve().parent / "web" / "architecture.svg")
CAPS = Path(__file__).resolve().parent / "captures"
CAP_FILES = ("s5.json", "s5-working.pcap", "s5-failing-browser.pcap", "s5-failing-legacy.pcap")
lock = threading.Lock()          # one game command at a time
board = {"status": "off", "pending": 0}
job = {"running": False, "output": "", "passed": None, "scenario": None}


def run_cmd(fn, **kw):
    """Run a CLI command function, return (ok, text)."""
    buf = io.StringIO()
    ok = True
    with contextlib.redirect_stdout(buf):
        try:
            fn(SimpleNamespace(**kw))
        except SystemExit as e:
            ok = False
            if e.code not in (None, 0):
                print(e.code)
    return ok, buf.getvalue().strip()


def board_loop():
    """Every few seconds: is the leaderboard reachable? When it is, register the name and send anything pending."""
    while True:
        try:
            if not job["running"] and lock.acquire(blocking=False):
                try:
                    st = g.load_state()
                    board.update(g.sync_board(st))
                finally:
                    lock.release()
        except Exception:
            pass
        time.sleep(10)


def snapshot():
    state = g.load_state()
    active = state.get("active")
    total, scen = 0, []
    for n, sc in g.SCENARIOS.items():
        s = state["scenarios"].get(str(n), {})
        pts = s.get("points", 0)
        total += pts
        item = {"n": n, "title": sc["title"], "status": s.get("status", "new"), "points": pts,
                "hints": s.get("hints", 0), "attempts": s.get("attempts", 0)}
        if s.get("status") == "passed":
            item["debrief"] = sc["debrief"]
        scen.append(item)
    out = {"name": state["name"], "needs_name": (not state.get("named") and not os.environ.get("GAME_NAME")) or bool(state.get("board_conflict")),
           "board": dict(board, conflict=bool(state.get("board_conflict"))),
           "total": total, "active": active, "scenarios": scen,
           "briefed": bool(state.get("briefed")), "complete": g.all_passed(state), "max_points": 100 * len(g.SCENARIOS),
           "leaderboard_url": os.environ.get("GAME_SCORE_URL"),
           "hint_costs": g.HINT_COST,
           "job": dict(job, elapsed=(round(time.time() - job["started"], 1) if job.get("running") and job.get("started") else 0))}
    if active:
        sc = g.SCENARIOS[active]
        used = state["scenarios"].get(str(active), {}).get("hints", 0)
        out.update(alert=sc["alert"], customer=sc["customer"], analysis=sc["analysis"], title=sc["title"], dns=bool(sc.get("dns")),
                   check_time=sc.get("check_time", "about a minute"),
                   hints_used=sc["hints"][:used], hints_total=len(sc["hints"]),
                   next_cost=g.HINT_COST[used] if used < len(sc["hints"]) else None,
                   attempts=state["scenarios"].get(str(active), {}).get("attempts", 0))
    return out


def health():
    out = {}
    for key, url in (("login", g.LOGIN_URL), ("transfer", g.TRANSFER_URL)):
        ok, total = g.probe(url, tries=3)
        out[key] = {"ok": ok, "total": total, "label": g.health_label(ok, total)}
    state = g.load_state()
    active = state.get("active")
    if active and g.SCENARIOS[active].get("dns"):
        try:
            ips, ttl = g.dnsclient.query_a(g.WIDEIP_NAME, g.DNS_SERVER, g.DNS_PORT)
            out["dns"] = {"name": g.WIDEIP_NAME, "answer": ", ".join(ips) if ips else "no answer", "ttl": ttl}
        except Exception:
            out["dns"] = {"name": g.WIDEIP_NAME, "answer": "no response from the DNS device", "ttl": None}
    return out


def start_check():
    def worker():
        ok, text = run_cmd(g.cmd_check)
        state = g.load_state()
        n = job["scenario"]
        passed = state["scenarios"].get(str(n), {}).get("status") == "passed"
        job.update(running=False, output=text, passed=passed)
    job.update(running=True, output="", passed=None, scenario=g.load_state().get("active"), started=time.time())
    threading.Thread(target=worker, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/briefing.pdf" and BRIEF_PDF.is_file():
            return self.send(200, BRIEF_PDF.read_bytes(), "application/pdf")
        if self.path == "/architecture.svg":
            return self.send(200, ARCH.read_bytes(), "image/svg+xml")
        if self.path.startswith("/captures/"):
            name = self.path[len("/captures/"):]
            if name in CAP_FILES and (CAPS / name).is_file():
                kind = "application/json" if name.endswith(".json") else "application/vnd.tcpdump.pcap"
                return self.send(200, (CAPS / name).read_bytes(), kind)
            return self.send(404, {"error": "not found"})
        if self.path == "/api/state":
            return self.send(200, snapshot())
        if self.path == "/api/health":
            if job["running"]:
                return self.send(200, {"paused": True})
            return self.send(200, health())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            body = {}
        action = self.path.rsplit("/", 1)[-1]
        if job["running"]:
            return self.send(409, {"ok": False, "message": "The proof test is still running. Please wait for it to finish."})
        with lock:
            if action in ("start", "skip", "reset"):
                job.update(output="", passed=None)
            if action == "name":
                name = str(body.get("name", "")).strip()[:40]
                if not name:
                    return self.send(400, {"ok": False, "message": "Enter a name."})
                ok, text = run_cmd(g.cmd_name, name=name)
            elif action == "briefed":
                st = g.load_state()
                st["briefed"] = True
                g.save_state(st)
                return self.send(200, {"ok": True, "message": ""})
            elif action == "start":
                ok, text = run_cmd(g.cmd_start, n=int(body.get("n", 0)))
            elif action == "hint":
                ok, text = run_cmd(g.cmd_hint)
            elif action == "skip":
                ok, text = run_cmd(g.cmd_skip)
            elif action == "reset":
                ok, text = run_cmd(g.cmd_reset)
            elif action == "restart":
                job.update(output="", passed=None)
                ok, text = run_cmd(g.cmd_restart)
            elif action == "end":
                job.update(output="", passed=None)
                ok, text = run_cmd(g.cmd_end)
            elif action == "check":
                state = g.load_state()
                if not state.get("active"):
                    return self.send(200, {"ok": False, "message": "No ticket is open. Pick one from your queue."})
                start_check()
                return self.send(200, {"ok": True, "message": "Proof test started."})
            else:
                return self.send(404, {"ok": False, "message": "unknown action"})
        self.send(200, {"ok": ok, "message": text})


def tls_files():
    """(cert, key) when the client has a certificate for the Service Desk name (client/setup-https.sh), else None."""
    d = Path(os.environ.get("GAME_TLS_DIR", "/etc/resilience-lab/tls"))
    cert = Path(os.environ.get("GAME_TLS_CERT", str(d / "servicedesk.crt")))
    key = Path(os.environ.get("GAME_TLS_KEY", str(d / "servicedesk.key")))
    try:
        if cert.is_file() and key.is_file() and os.access(key, os.R_OK):
            return str(cert), str(key)
    except OSError:
        pass
    return None


def page_url(port):
    """Open the friendly name when the lab DNS resolves it to this machine, else the loopback address."""
    name = os.environ.get("GAME_WEB_HOST", "servicedesk.f9f.internal")
    scheme = "https" if tls_files() else "http"
    shown = "" if (scheme, port) in (("https", 443), ("http", 80)) else ":%d" % port
    try:
        if socket.gethostbyname(name) == "127.0.0.1":
            return "%s://%s%s/" % (scheme, name, shown)
    except OSError:
        pass
    return "%s://127.0.0.1%s/" % (scheme, shown)


def serve(port=None, open_browser=True):
    # With a certificate the page is on the standard https port (no :port in the address); that needs the sysctl set by
    # client/setup-https.sh. Without it, or without a certificate, it falls back to 8080.
    port = port or (int(os.environ["GAME_WEB_PORT"]) if os.environ.get("GAME_WEB_PORT") else None)
    candidates = [port] if port else ([443, 8080] if tls_files() else [8080])
    srv = None
    for cand in candidates:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", cand), Handler)
            port = cand
            break
        except PermissionError:
            continue                      # port 443 not allowed for this user: try the next one
        except OSError:
            # Already running (it starts at login): just open the page that is up, instead of failing silently.
            url = page_url(cand)
            print("The game is already running: opening %s" % url, flush=True)
            if open_browser:
                webbrowser.open(url)
                time.sleep(1)
            return
    if srv is None:
        sys.exit("Could not open a port for the game (tried %s)." % ", ".join(str(c) for c in candidates))
    url = page_url(port)
    srv.daemon_threads = True
    tls = tls_files()
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*tls)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)  # handshake happens in the request thread
    threading.Thread(target=board_loop, daemon=True).start()
    print("Resilience lab game: %s  (Ctrl+C to stop)" % url, flush=True)
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    serve(open_browser="--no-open" not in sys.argv)
