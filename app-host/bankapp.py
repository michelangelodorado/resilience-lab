#!/usr/bin/env python3
"""Fake "bank" backend for the resilience lab.

One process serves all 12 pool members (2 DCs x 2 services x 3 members),
each on its own port, plus a control API on port 9000 used by the game
scripts to break and restore individual members.

Member ids look like: dc1-login-a, dc2-transfer-c
Ports:
    dc1 login    8101 8102 8103     dc1 transfer 8111 8112 8113
    dc2 login    8201 8202 8203     dc2 transfer 8211 8212 8213

Member modes:
    ok    healthy
    hung  port open, /health returns 500, everything else returns 503
          (the "gray failure": a TCP monitor still sees it as up)
    down  nothing listening (connection refused)

Browsers (Accept: text/html) get a fictional bank page (Five Nines Financial) from each member instead of
JSON: a sign-in form and account summary on the login service, a transfer form and confirmation on
the transfer service, with a small lab strip showing which DC and member served the request.
curl and the game scripts still get JSON.

Control API (GET or POST):
    /ui                          facilitator status board (HTML, auto refresh), read only
    /status                      JSON of every member and its mode
    /chaos/<target>/<mode>       set mode; <target> is a port number or an
                                 id prefix: dc1, dc1-login, dc1-login-a
    /reset                       everything back to ok
"""
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIND = "0.0.0.0"
CONTROL_PORT = 9000
DC_BASE = {"dc1": 8100, "dc2": 8200}
SERVICE_OFFSET = {"login": 0, "transfer": 10}
MEMBER_NAMES = "abc"
MODES = ("ok", "hung", "down")

members = {}  # port -> member dict
lock = threading.Lock()


def send_json(handler, code, body):
    data = json.dumps(body).encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(data)


STYLE = ("body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#eef3f3;margin:0;color:#14323a;line-height:1.5}"
         "header{background:#fff;border-bottom:3px solid #0f6b73;padding:12px 28px;display:flex;align-items:center;gap:12px}"
         "header .sub a{color:#0f6b73;font-weight:600;text-decoration:none}header .sub a:hover{text-decoration:underline}"
         "header .brand{font-size:22px;font-weight:700;color:#0f4c5c;letter-spacing:.02em}header .sub{margin-left:auto;color:#5d7a80;font-size:14px}"
         "main{max-width:760px;margin:28px auto;padding:0 16px}"
         ".card{background:#fff;border-radius:12px;padding:22px 26px;box-shadow:0 1px 5px #0b3b4222;margin-bottom:18px}"
         "h1{font-size:22px;margin:0 0 6px;color:#0f4c5c}h2{font-size:16px;margin:0 0 12px;color:#0f4c5c}p{margin:6px 0}"
         "label{display:block;font-size:13px;color:#5d7a80;margin:12px 0 4px}"
         "input,select{box-sizing:border-box;width:100%;padding:10px 12px;border:1px solid #b9cdd0;border-radius:8px;font:inherit;background:#fff}"
         "button{margin-top:18px;background:#ff6b4a;color:#fff;border:0;border-radius:8px;padding:11px 26px;font:inherit;font-weight:600;cursor:pointer}"
         "button:hover{background:#e85a3a}"
         ".acct{display:flex;justify-content:space-between;align-items:baseline;padding:12px 0;border-bottom:1px solid #e3ecec}"
         ".acct:last-child{border-bottom:0}.acct b{font-size:20px}.acct small{display:block;color:#5d7a80}"
         ".tx{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid #eef3f3;font-size:14px}.neg{color:#b42318}.pos{color:#1a7f4b}"
         ".ok{border-left:5px solid #1a7f4b}.err{border-left:5px solid #b42318}.err h1{color:#b42318}"
         ".lab{max-width:760px;margin:0 auto 28px;padding:0 16px;font-size:12px;color:#6b8388}"
         ".tag{display:inline-block;padding:2px 9px;border-radius:10px;color:#fff;font-size:12px;margin-right:6px}"
         ".qa{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:18px}"
         ".qa a{display:flex;flex-direction:column;align-items:center;gap:8px;padding:16px 8px;background:#fff;border-radius:12px;"
         "box-shadow:0 1px 5px #0b3b4222;color:#0f4c5c;text-decoration:none;font-size:14px;font-weight:600;border:2px solid transparent}"
         ".qa a:hover{border-color:#0f6b73}.qa a.main{background:#0f6b73;color:#fff}.qa svg{width:28px;height:28px}"
         ".qa a.main:hover{background:#0c5a61}.links{margin-top:14px;font-size:14px}.links a{color:#0f6b73;font-weight:600;margin-right:18px}"
         "@media(max-width:560px){.qa{grid-template-columns:repeat(2,1fr)}}"
         ".dc1{background:#1f6feb}.dc2{background:#8250df}small{color:#5d7a80}")

LOGO = ('<svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="9" fill="#0f6b73"/>'
        '<text x="18" y="25" text-anchor="middle" font-family="Georgia,serif" font-size="24" font-weight="700" fill="#fff">9</text>'
        '<rect x="9" y="29" width="18" height="3" rx="1.5" fill="#ff6b4a"/></svg>')
BANK = "Five Nines Financial"
# Where the account page sends the customer to move money (the transfer service has its own name and VIP).
TRANSFER_LINK = os.environ.get("TRANSFER_LINK", "https://transfer.f9f.com/transfer")
LOGIN_LINK = os.environ.get("LOGIN_LINK", "https://login.f9f.com/")
# "Back to accounts" from the transfer pages: the app keeps no session (and the two services are different hosts),
# so this link asks the login service for the account page directly instead of showing the sign-in form again.
ACCOUNTS_LINK = os.environ.get("ACCOUNTS_LINK", LOGIN_LINK.rstrip("/") + "/login?accounts=1")


def icon(path):
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true">%s</svg>' % path)


SIGNED_IN = 'Signed in as alex.tan &nbsp;|&nbsp; <a href="%s">Sign out</a>' % LOGIN_LINK
QUICK = ('<div class=qa>'
         '<a class=main href="%s">' + icon('<path d="M4 8h14l-3-3M20 16H6l3 3"/>') + 'Transfer money</a>'
         '<a href="#" onclick="return false">' + icon('<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>') + 'Pay bills</a>'
         '<a href="#" onclick="return false">' + icon('<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10h18"/>') + 'Cards</a>'
         '<a href="#" onclick="return false">' + icon('<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>') + 'Statements</a>'
         '</div>')


def html_page(title, body, refresh=0, sub="Banking that's up 99.999% of the time*", footer=""):
    meta = '<meta http-equiv="refresh" content="%d">' % refresh if refresh else ""
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>%s | %s</title>%s<style>%s</style><header>%s<span class=brand>%s</span><span class=sub>%s</span></header>"
            "<main>%s</main>%s" % (title, BANK, meta, STYLE, LOGO, BANK, sub, body, footer)).encode()


def send_html(handler, code, data):
    handler.send_response(code)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(data)


def lab_footer(member):
    return ('<div class=lab><span class="tag %s">%s</span>Lab info: served by member <b>%s</b>, port %d. '
            '*When it is up. Five Nines Financial is a fictional bank made for this workshop.</div>'
            % (member["dc"], member["dc"].upper(), member["name"], member["port"]))


def money(v):
    return "S$%s" % format(v, ",.2f")


def esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def member_page(member, method, ok, form):
    """The customer-facing page for one request: sign-in / accounts, or transfer / confirmation."""
    foot = lab_footer(member)
    if member["service"] == "login":
        if not ok:
            body = ('<div class="card err"><h1>We can\'t sign you in right now</h1>'
                    '<p>Our five nines have briefly become four. We are having a quiet word with them. Please try again in a few minutes.</p></div>')
            return html_page("Sign in", body, footer=foot)
        if method == "GET":
            body = ('<div class=card><h1>Welcome back</h1><p>Sign in to see your money. It has been missing you.</p>'
                    '<form method=post action=/login><label>User ID</label><input name=user value=alex.tan>'
                    '<label>Password</label><input name=pw type=password value=demo-password>'
                    '<button type=submit>Sign in</button></form></div>')
            return html_page("Sign in", body, footer=foot)
        body = (QUICK % TRANSFER_LINK + '<div class=card><h1>Good day, Alex</h1><p>Here is your account summary. The balances are as accurate as this workshop needs them to be.</p>'
                '<div class=acct><span>Everyday Account<small>****4821</small></span><b>%s</b></div>'
                '<div class=acct><span>Savings Plus<small>****7730</small></span><b>%s</b></div></div>'
                '<div class=card><h2>Recent activity</h2>'
                '<div class=tx><span>Salary, Northgate Pte Ltd</span><span class=pos>+S$5,400.00</span></div>'
                '<div class=tx><span>Kopi and kaya toast</span><span class=neg>-S$6.40</span></div>'
                '<div class=tx><span>Chicken rice, extra chicken</span><span class=neg>-S$7.50</span></div>'
                '<div class=tx><span>Transfer to J. Lim (the durian)</span><span class=neg>-S$250.00</span></div></div>'
                % (money(12480.55), money(48200.00)))
        return html_page("Your accounts", body, footer=foot, sub=SIGNED_IN)
    # transfer service
    if not ok:
        body = ('<div class="card err"><h1>We couldn\'t complete your transfer</h1>'
                '<p>Your money is safe. It is just standing very still. It has not left your account, so please try again.</p></div>')
        return html_page("Transfer", body, footer=foot)
    if method == "GET":
        body = ('<div class=card><h1>Transfer money</h1><form method=post action=/transfer>'
                '<label>From</label><select name=from><option>Everyday Account ****4821</option><option>Savings Plus ****7730</option></select>'
                '<label>To</label><select name=to><option>J. Lim ****3302</option><option>Tan Property Mgmt ****9915</option></select>'
                '<label>Amount (SGD)</label><input name=amount value=250.00>'
                '<button type=submit>Send money</button></form>'
                '<div class=links><a href="%s">Back to accounts</a></div></div>' % ACCOUNTS_LINK)
        return html_page("Transfer", body, footer=foot, sub=SIGNED_IN)
    try:
        amount = float(form.get("amount", ["0"])[0])
    except ValueError:
        amount = 0.0
    ref = "HB%08d" % (abs(hash((member["port"], amount, id(form)))) % 100000000)
    body = ('<div class="card ok"><h1>Transfer complete</h1><p>%s is on its way to %s, and it is feeling brave.</p>'
            '<p><small>Reference %s</small></p>'
            '<div class=links><a href="%s">Make another transfer</a><a href="%s">Back to accounts</a></div></div>'
            % (money(amount), esc(form.get("to", ["your payee"])[0]), ref, TRANSFER_LINK, ACCOUNTS_LINK))
    return html_page("Transfer", body, footer=foot, sub=SIGNED_IN)


def make_member_handler(member):
    class MemberHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def serve_request(self, method):
            path, _, query = self.path.partition("?")
            form = {}
            if method == "GET" and "accounts=1" in query.split("&"):
                method = "POST"      # same page as after signing in
            if method == "POST":
                length = int(self.headers.get("Content-Length", 0) or 0)
                raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
                form = urllib.parse.parse_qs(raw)
            info = {
                "dc": member["dc"],
                "service": member["service"],
                "member": member["name"],
                "port": member["port"],
            }
            if "text/html" in self.headers.get("Accept", "") and path != "/health":
                good = member["mode"] != "hung"
                return send_html(self, 200 if good else 503, member_page(member, method, good, form))
            if member["mode"] == "hung":
                if path == "/health":
                    return send_json(self, 500, dict(info, status="hung"))
                return send_json(self, 503, dict(info, error="service unavailable"))
            if path == "/health":
                return send_json(self, 200, dict(info, status="ok"))
            return send_json(self, 200, dict(info, result="ok", path=path))

        def do_GET(self):
            self.serve_request("GET")

        def do_POST(self):
            self.serve_request("POST")

    return MemberHandler


def start_member(member):
    server = ThreadingHTTPServer((BIND, member["port"]), make_member_handler(member))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    member["server"] = server


def stop_member(member):
    server = member.get("server")
    if server is not None:
        server.shutdown()
        server.server_close()
        member["server"] = None


def set_mode(member, mode):
    with lock:
        if mode == "down":
            stop_member(member)
        elif member.get("server") is None:
            start_member(member)
        member["mode"] = mode


def select(target):
    if target.isdigit():
        return [m for p, m in members.items() if p == int(target)]
    return [m for m in members.values() if m["id"] == target or m["id"].startswith(target + "-")]


def status_board():
    colour = {"ok": "#2da44e", "hung": "#d29922", "down": "#cf222e"}
    out = ""
    for dc in DC_BASE:
        out += "<div class=card style='margin-bottom:16px'><span class='tag %s'>%s</span><table width=100%%>" % (dc, dc.upper())
        for service in SERVICE_OFFSET:
            out += "<tr><td width=90><b>%s</b></td><td>" % service
            for m in sorted(members.values(), key=lambda x: x["port"]):
                if m["dc"] == dc and m["service"] == service:
                    out += ("<span class=tag style='background:%s;margin-right:8px'>%s %s</span>"
                            % (colour[m["mode"]], m["name"], m["mode"]))
            out += "</td></tr>"
        out += "</table></div>"
    out += "<small>Facilitator view: shows the injected faults, so do not share it with players.</small>"
    return html_page("Backend status board", out, refresh=2, sub="Facilitator view: the secrets")


class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_any(self):
        parts = [p for p in self.path.split("?")[0].split("/") if p]
        if parts in ([], ["ui"]):
            return send_html(self, 200, status_board())
        if parts == ["status"]:
            rows = [
                {"id": m["id"], "port": m["port"], "mode": m["mode"]}
                for m in sorted(members.values(), key=lambda x: x["port"])
            ]
            return send_json(self, 200, rows)
        if parts == ["reset"]:
            for m in members.values():
                set_mode(m, "ok")
            return send_json(self, 200, {"result": "all members ok"})
        if len(parts) == 3 and parts[0] == "chaos":
            target, mode = parts[1], parts[2]
            if mode not in MODES:
                return send_json(self, 400, {"error": "mode must be one of %s" % (MODES,)})
            chosen = select(target)
            if not chosen:
                return send_json(self, 404, {"error": "no member matches %s" % target})
            for m in chosen:
                set_mode(m, mode)
            return send_json(self, 200, {"changed": [m["id"] for m in chosen], "mode": mode})
        return send_json(self, 404, {"error": "unknown path"})

    do_GET = handle_any
    do_POST = handle_any


def main():
    for dc, base in DC_BASE.items():
        for service, offset in SERVICE_OFFSET.items():
            for i, name in enumerate(MEMBER_NAMES, start=1):
                port = base + offset + i
                member = {
                    "id": "%s-%s-%s" % (dc, service, name),
                    "dc": dc,
                    "service": service,
                    "name": name,
                    "port": port,
                    "mode": "ok",
                    "server": None,
                }
                members[port] = member
                start_member(member)
    control = ThreadingHTTPServer((BIND, CONTROL_PORT), ControlHandler)
    print("bankapp: %d members up, control API on :%d" % (len(members), CONTROL_PORT), flush=True)
    try:
        control.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
