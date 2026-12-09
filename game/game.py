#!/usr/bin/env python3
"""game: the participant CLI for the resilience workshop lab.

  game name "Alice"   set your display name for the leaderboard
  game list           show the scenarios
  game start N        start scenario N (puts the lab into its broken state)
  game status         the alert, your hints used, and live service health
  game hint           next hint (costs points)
  game check          run the proof test (takes one to two minutes)
  game reset          put the lab back to how the scenario began
  game skip           give up on the scenario (0 points) and move on
  game score          your results
  game web            open the web version of the game (same lab, same score)

Scoring per scenario: 100 points minus the cost of each hint taken (10, 20, 30).
A passed scenario is worth at least 10 points. Time is not tracked or scored.
"""
import argparse
import json
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCEN_DIR = ROOT / "scenarios"
sys.path.insert(0, str(SCEN_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dnsclient  # noqa: E402
STATE_PATH = Path(os.environ.get("GAME_STATE", str(Path.home() / ".game" / "state.json")))

BASE_POINTS = 100
HINT_COST = [10, 20, 30]
MIN_POINTS = 10

LOGIN_URL = os.environ.get("DC1_LOGIN_URL", "https://10.1.10.111/login")
TRANSFER_URL = os.environ.get("DC1_TRANSFER_URL", "https://10.1.10.112/transfer")
DNS_SERVER = os.environ.get("DNS_SERVER", "10.1.10.4")
DNS_PORT = int(os.environ.get("DNS_PORT", "53"))
WIDEIP_NAME = os.environ.get("WIDEIP_NAME", "login.f9f.com")

SCENARIOS = {
    1: {
        "dir": "s1",
        "check_time": "about a minute",
        "passed_line": "PASSED! The hung member is taken out of rotation automatically, with no customer impact. The nines live to see another day.",
        "title": "Login fails or hangs every third time I try",
        "customer": 'I try to log in to my online banking account and about one time in three I get an error page instead of my accounts. Press the button again and it works. Is your bank broken, or is it me?',
        "analysis": 'Customer Care sees the same thing across many customers, yet every monitoring light is green. Find out why, and make sure it is fixed for good, without anyone having to step in. Test account if you want to sign in: user alex.tan, password demo-password. This is the URL: https://login.f9f.com',
        "debrief": {"wrong": "The pool health check only tested that the port was open (TCP). One member's application was hung but its port stayed open, so it stayed green and took one request in three.", "fix": 'An HTTP monitor on /health that expects a 200 took the hung member out of rotation.', "why": 'A health check must test the application, not the port. Green lights that do not mean the service works hide real outages.'},
        "hints": [
            "Aiyo, the pool says every member is up, but customers are still failing. Green only means the stall is open, not that the uncle is inside cooking. What exactly is this pool checking, leh?",
            "Walao, must I spell everything out? Look at the monitor on the DC1 login pool, then curl each member's /health directly (app host, ports 8101 to 8103) and compare with what the monitor sees. One of them says \"can, can\" in every meeting, but never delivers.",
            "Sian. Swap the TCP-only monitor for an HTTP monitor that requests /health and expects a 200, and assign it to the pool. The lab already has one ready, no need to create new. Stop checking whether the stall door is open, check whether the chicken rice is really served.",
        ],
    },
    2: {
        "dir": "s2",
        "check_time": "about a minute",
        "passed_line": "PASSED! The standby member takes over on its own when the primaries fail. The nines live to see another day.",
        "title": "My payment only worked on the third try",
        "customer": 'I tried to pay my landlord and it only went through on the third try. The app also said the bank is running on its backup site. Should I be worried?',
        "analysis": 'Operations confirms transfers at DC1 are failing completely. Two of the three DC1 transfer servers are down, but the third is healthy, well rested and completely ignored. DNS is sending customers to DC2 for now, which hides the problem from most of them, but the bank is one failure away from a real outage. Make sure DC1 serves transfers on its own, automatically. To test DC1 directly, open https://10.1.10.112/transfer. Test account for the bank pages if you want it: user alex.tan, password demo-password.',
        "debrief": {"wrong": 'The standby member was disabled, so when the two primary members failed there was nothing left to serve transfers.', "fix": 'Enabling the standby member let priority group activation bring it in automatically.', "why": 'Available means enabled and healthy. Standby capacity that never activates is not capacity: check it as part of DR sizing. Failover to the other data centre had hidden the fault, so test each site on its own.'},
        "hints": [
            "Aiyo, the standby member is healthy but never gets any traffic. Like the colleague who chope the seat with a tissue packet, then go on holiday. Is it healthy, or is it also allowed to work?",
            "Open the DC1 transfer pool and read the state of each member, not only the health. A green circle means fit for work, not that he is on the roster. One member got \"on leave\" sign hanging already, how come nobody notice?",
            "Enable the standby member (10.1.20.8:8113). Priority group activation will call him in by himself once no primary member is up. Just cancel his leave, can? Alamak, so simple also must use hint, hehe.",
        ],
    },
    5: {
        "dir": "s5",
        "check_time": "under a minute",
        "passed_line": "PASSED! Post-quantum clients and older clients can all connect. The nines live to see another day.",
        "title": "Login works on my phone app but not on my laptop",
        "customer": 'Since the security upgrade this week my phone app logs in fine, but on my laptop browser and my old tablet I only get a connection error.',
        "analysis": "Information Security recently made the bank's login safe against quantum computers by implementing PQC in BIG-IP LTM. The mobile app still works after the change, but some browsers fail. Test account if you want to sign in: user alex.tan, password demo-password. This is the URL: https://login.f9f.com. Chrome on this machine is current and will still work, so use the Old Browser (no PQC) and Old Client (TLS 1.2) icons on the desktop (both are Firefox) to see what the affected customers see. The network team attached sample packet captures from the login VIP (see Attachments): one from the working phone app, two from clients that fail. They flagged the fields they would look at.",
        "debrief": {"wrong": 'Both cipher rules offered only the hybrid post-quantum group. TLS 1.2 clients can never use a hybrid group, and older TLS 1.3 clients do not offer it.', "fix": 'ML-KEM stays first in the TLS 1.3 rule with classical groups after it; the TLS 1.2 rule offers classical groups only.', "why": 'A post-quantum rollout must keep older clients working. Hybrid key exchange exists only in TLS 1.3, so plan it in phases, with crypto agility.'},
        "hints": [
            "Aiyo, look at who cannot connect: older browsers on TLS 1.3 and older clients on TLS 1.2, while the mobile app and current browsers are fine. This server very choosy, like the fussy customer at the buffet. Different TLS versions can need different settings.",
            "Open the client SSL profile on the DC1 login VIP and follow it to its cipher group. Two cipher rules inside, one per TLS version. Look at the key exchange (DH) groups each rule offers: that is the guest list at the door, and this bouncer very strict, you know.",
            "TLS 1.3 rule: keep X25519MLKEM768 first and add classical groups after it (X25519MLKEM768:X25519:P256:P384). TLS 1.2 rule: classical groups only (X25519:P256:P384), because a hybrid post-quantum group cannot be used with TLS 1.2. Let the quantum-ready in, and let the old uncles in also. Everybody must be able to enter, lah.",
        ],
        "static": True,
        "intro": "calling customers on the mobile app, a current browser, an older browser and an older client and asking them to retry.",
    },
    3: {
        "dir": "s3",
        "check_time": "two to four minutes",
        "passed_line": "PASSED! DNS now sends customers to the healthy data centre automatically. The nines live to see another day.",
        "title": "I cannot reach online banking at all, is the bank closed?",
        "customer": 'The login page for my bank will not load. It has not loaded all morning.',
        "analysis": 'DC1 login is in planned maintenance mode, so it is down on purpose. Please do not try to bring it back. DC2 is healthy and has been waiting by the phone, and it was supposed to take over automatically, but customers who use login.f9f.com are still sent to DC1, or get no answer at all. Find out why DNS does not send them to DC2 and fix it, so customers are sent to the healthy site automatically. Verify fix runs its own failover test, so you do not need to touch DC1. The DNS servers are 10.1.10.4 and 10.1.10.5. Test account if you want to sign in: user alex.tan, password demo-password. This is the URL: https://login.f9f.com',
        "debrief": {"wrong": 'The login wide IP held only the DC1 pool, so DNS had nowhere else to send customers when DC1 failed.', "fix": 'Adding the DC2 pool after DC1 gave DNS a healthy answer to fail over to.', "why": 'Failover between data centres is configuration, not magic. Pools and their order decide active/active versus active/standby.'},
        "hints": [
            "Wah, DC2 is healthy and waiting by the phone, but as far as this name is concerned, DNS has never heard of it. Nobody calls because nobody got its number. What does DNS know about DC2?",
            "On the DNS device, open the wide IP login.f9f.com and look at which pools it contains and in what order. Then compare with transfer.f9f.com, the good child of the family. Why the sibling can, this one cannot?",
            "Add the DC2 login pool to the wide IP, after the DC1 pool, so DC2 is used when DC1 is unavailable. Order matters ah: even the backup plan must queue properly, no cutting queue.",
        ],
        "dns": True,
    },
    4: {
        "dir": "s4",
        "check_time": "two to five minutes",
        "passed_line": "PASSED! Customers move to the healthy data centre within seconds of the switch. The nines live to see another day.",
        "title": "The bank was down for ages before it came back",
        "customer": 'Your online banking login page was down for over an hour yesterday, and it kept failing even after your status page said you had switched to the other healthy site.',
        "analysis": 'Both LTM virtual servers (DC1 and DC2) are in the login wide IP. When the DC1 virtual server goes down, BIG-IP DNS should switch its answer to DC2. But customers keep going to the failed DC1 for up to an hour. Management wants this to last no more than about 30 seconds after the switch.\nFind out why customers stay on the failed data centre for so long, and fix it.\n\nDetails:\n• DNS servers: 10.1.10.4 and 10.1.10.5\n• URL: https://login.f9f.com\n• Test account: alex.tan / demo-password',
        "debrief": {"wrong": 'Both login GSLB pools had a 3600 second TTL, so resolvers kept the old DC1 answer for up to an hour after DNS had switched.', "fix": 'Lowering the TTL to 30 seconds or less made resolvers pick up the new answer quickly.', "why": "Your real failover time is detection time plus TTL. TTL trades failover speed for DNS load, and the resolver is not under the bank's control."},
        "hints": [
            "Walao, DNS already switch to DC2 just fine. So why customers still go to DC1? Somebody out there has very good memory and zero urgency. Who remembers the old answer, and for how long?",
            "Query the wide IP and read the TTL in the answer. Then find where it is set (the GSLB pools). That number tells everybody how long they may keep the old answer before asking again. One hour! Longer than the queue at a new bubble tea shop opening.",
            "Lower the TTL on the login GSLB pools to 30 seconds or less. Do both pools ah, otherwise one side still hoarding the old answer, like keeping every plastic bag \"just in case\". Teach the resolvers to forget faster.",
        ],
        "dns": True,
    },
}

SCENARIOS = dict(sorted(SCENARIOS.items()))
for _sc in SCENARIOS.values():
    _sc["alert"] = _sc["customer"] + " " + _sc["analysis"]
COMING_SOON = {}


# ------------------------------------------------------------------ state
def load_state():
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text())
    else:
        state = {"name": os.environ.get("GAME_NAME") or os.environ.get("USER", "player"),
                 "active": None, "scenarios": {}}
    state.setdefault("player_id", uuid.uuid4().hex)
    return state


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))


def sc_state(state, n):
    return state["scenarios"].setdefault(str(n), {
        "status": "new", "hints": 0, "attempts": 0,
        "points": 0, "revenue_lost": None})


def all_passed(state):
    """True when every ticket is resolved (a ticket on hold does not count)."""
    return all(state["scenarios"].get(str(n), {}).get("status") == "passed" for n in SCENARIOS)


TITLE_W = 44          # ticket titles run to 57 characters, so the tables trim them to this


def fit(text, width=TITLE_W):
    """Trim a ticket title to a column width, with an ellipsis rather than a cut-off word."""
    text = str(text)
    return text if len(text) <= width else text[:width - 3].rstrip() + "..."


def print_congratulations(state):
    total = sum(state["scenarios"].get(str(n), {}).get("points", 0) for n in SCENARIOS)
    hints = sum(state["scenarios"].get(str(n), {}).get("hints", 0) for n in SCENARIOS)
    best = 100 * len(SCENARIOS)
    print()
    print("=" * 62)
    print("  CONGRATULATIONS, %s!" % state.get("name", "engineer"))
    print("  You resolved all %d tickets. The game is complete." % len(SCENARIOS))
    print("  Five Nines Financial stayed online, and so did your reputation.")
    print("  Final score: %d of %d points   Hints used: %d" % (total, best, hints))
    print("=" * 62)
    print("\nScore breakdown (100 points per ticket, minus the cost of hints):")
    print("  %-8s %-*s %5s %7s" % ("Ticket", TITLE_W, "Title", "Hints", "Points"))
    for n, sc in SCENARIOS.items():
        s = state["scenarios"].get(str(n), {})
        print("  %-8s %-*s %5d %7d" % ("INC-0%d" % (100 + n), TITLE_W, fit(sc["title"]),
                                       s.get("hints", 0), s.get("points", 0)))
    print("  %-8s %-*s %5d %7d" % ("Total", TITLE_W, "", hints, total))


# ------------------------------------------------------------------ helpers
def run_script(n, script, capture=False):
    path = SCEN_DIR / SCENARIOS[n]["dir"] / script
    return subprocess.run([str(path)], capture_output=capture, text=True)


def compute_points(hints):
    penalty = sum(HINT_COST[:hints])
    return max(MIN_POINTS, BASE_POINTS - penalty)


def probe(url, tries=5):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ok = 0
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=2, context=ctx) as r:
                ok += 1 if r.status == 200 else 0
        except Exception:
            pass
    return ok, tries


def health_label(ok, total):
    if ok == total:
        return "OK"
    if ok == 0:
        return "DOWN"
    return "DEGRADED (%d of %d requests succeeded)" % (ok, total)


def score_request(path, data=None):
    url = os.environ["GAME_SCORE_URL"].rstrip("/") + path
    headers = {"Content-Type": "application/json"}
    if os.environ.get("GAME_SCORE_TOKEN"):
        headers["X-Game-Token"] = os.environ["GAME_SCORE_TOKEN"]
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=3)


def post_event(state, n, kind):
    """Tell the leaderboard about a start or skip, for its progress feed. Silent if unavailable."""
    if not os.environ.get("GAME_SCORE_URL"):
        return
    body = json.dumps({"name": state["name"], "player_id": state["player_id"],
                       "scenario": n, "type": kind}).encode()
    try:
        score_request("/event", body).read()
    except Exception:
        pass


def post_score(state, n, record, quiet=False):
    """Send a passed ticket's score. Returns True when the board accepted it (and remembers that)."""
    if not os.environ.get("GAME_SCORE_URL"):
        return False
    body = json.dumps({
        "name": state["name"], "player_id": state["player_id"], "scenario": n,
        "title": SCENARIOS[n]["title"], "points": record["points"], "hints": record["hints"],
        "attempts": record["attempts"], "revenue_lost": record["revenue_lost"],
    }).encode()
    say = (lambda *a: None) if quiet else print
    try:
        score_request("/score", body).read()
        record["posted"] = True
        state["registered"] = True
        save_state(state)
        say("Score sent to the leaderboard.")
        return True
    except urllib.error.HTTPError as e:
        if e.code == 409:
            state["board_conflict"] = True
            save_state(state)
            say("The name '%s' is already taken on the leaderboard by another player." % state["name"])
            say("Choose another with: game name \"<new name>\"   (your score is saved locally)")
        elif e.code == 403:
            say("(The leaderboard refused the score: bad token. Ask the facilitator. Saved locally, it will be sent again.)")
        else:
            say("(The leaderboard returned an error; your score is saved locally and will be sent again.)")
    except Exception:
        say("(Could not reach the leaderboard; your score is saved locally and will be sent again.)")
    return False


def board_health():
    """'ok', 'down' (unreachable) or 'token' (the board refused this client's token)."""
    try:
        r = json.loads(score_request("/health").read().decode())
    except Exception:
        return "down"
    return "ok" if r.get("token_ok", True) else "token"


def sync_board(state):
    """Health check of the leaderboard. When it is reachable, register the name and send any scores
    that did not get through. Returns {"status": off|ok|down|token|name_taken, "pending": n}."""
    if not os.environ.get("GAME_SCORE_URL"):
        return {"status": "off", "pending": 0}
    def pending():
        return [n for n, sc in SCENARIOS.items()
                if state["scenarios"].get(str(n), {}).get("status") == "passed"
                and not state["scenarios"][str(n)].get("posted")]
    st = board_health()
    if st != "ok":
        return {"status": st, "pending": len(pending())}
    if state.get("board_conflict"):
        return {"status": "name_taken", "pending": len(pending())}
    if (state.get("named") or os.environ.get("GAME_NAME")) and not state.get("registered"):
        query = urllib.parse.urlencode({"name": state["name"], "player_id": state["player_id"]})
        try:
            score_request("/check-name?" + query).read()
            state["registered"] = True
            save_state(state)
        except urllib.error.HTTPError as e:
            if e.code == 409:
                state["board_conflict"] = True
                save_state(state)
                return {"status": "name_taken", "pending": len(pending())}
            return {"status": "down", "pending": len(pending())}
        except Exception:
            return {"status": "down", "pending": len(pending())}
    for n in pending():
        if not post_score(state, n, state["scenarios"][str(n)], quiet=True):
            if state.get("board_conflict"):
                return {"status": "name_taken", "pending": len(pending())}
            return {"status": "down", "pending": len(pending())}
    return {"status": "ok", "pending": 0}


def active_or_exit(state):
    n = state.get("active")
    if not n:
        sys.exit("No scenario is running. Start one with: game start N")
    return n


# ------------------------------------------------------------------ commands
def cmd_name(args):
    # The web page refuses a blank name; the CLI used to accept one and greet "Hello, .", then fail
    # every leaderboard post from then on (the board rejects an empty name with 400).
    args.name = str(args.name).strip()[:40]
    if not args.name:
        sys.exit('Please give a name, for example: game name "Alice"')
    state = load_state()
    registered = False
    if os.environ.get("GAME_SCORE_URL"):
        query = urllib.parse.urlencode({"name": args.name, "player_id": state["player_id"]})
        try:
            score_request("/check-name?" + query).read()
            registered = True
        except urllib.error.HTTPError as e:
            if e.code == 409:
                sys.exit("The name '%s' is already taken. Please choose another." % args.name)
            print("(The leaderboard did not accept the name yet; the game will keep trying in the background.)")
        except Exception:
            print("(Could not reach the leaderboard to register the name; the game will keep trying.)")
    if state.get("name") != args.name:
        for sc in state["scenarios"].values():
            sc.pop("posted", None)                  # scores must be sent again under the new name
    state["name"] = args.name
    state["named"] = True
    state["registered"] = registered
    state.pop("board_conflict", None)
    save_state(state)
    print("Hello, %s." % args.name)


def cmd_list(args):
    state = load_state()
    for n, sc in SCENARIOS.items():
        st = state["scenarios"].get(str(n), {}).get("status", "new")
        print("  %d  %-36s %s" % (n, sc["title"], st))
    for n, title in COMING_SOON.items():
        print("  %d  %-36s coming soon" % (n, title))


def cmd_start(args):
    n = args.n
    if n not in SCENARIOS:
        sys.exit("Scenario %d is not available yet. Try: game list" % n)
    state = load_state()
    if state.get("active") and state["active"] != n:
        prev = state["active"]
        print("Putting away scenario %d first..." % prev)
        run_script(prev, "reset.sh")
        # Its lab is healed and it is back in the queue, so it is no longer in progress. Without
        # this it stayed "active" for ever (only a pass or a skip ever cleared that), so the queue
        # showed several tickets in progress at once and the leaderboard kept a "live" dot on every
        # one of them. On hold is the honest state: reopening it still scores the full 100 minus
        # whatever hints were taken.
        prev_sc = sc_state(state, prev)
        if prev_sc["status"] == "active":
            prev_sc.update(status="skipped", points=0)
            post_event(state, prev, "skipped")
    s = sc_state(state, n)
    if s["status"] == "passed":
        sys.exit("You already passed scenario %d." % n)
    run_script(n, "reset.sh")
    res = run_script(n, "break.sh", capture=True)
    if res.returncode != 0:
        sys.exit("Could not set up the scenario:\n" + (res.stderr or res.stdout))
    s["status"] = "active"
    state["active"] = n
    save_state(state)
    post_event(state, n, "started")
    print("\n=== Scenario %d: %s ===\n" % (n, SCENARIOS[n]["title"]))
    print("CUSTOMER (ALERT): " + SCENARIOS[n]["customer"] + "\nL1 SUPPORT INITIAL ANALYSIS: " + SCENARIOS[n]["analysis"])
    print("\nUse 'game status', 'game hint' and 'game check'.")
    print("Stuck? Take a hint (costs points) or 'game skip' and come back to it later. The pager will wait.")


def cmd_status(args):
    state = load_state()
    n = active_or_exit(state)
    s = sc_state(state, n)
    print("Scenario %d: %s" % (n, SCENARIOS[n]["title"]))
    print("Hints used: %d   Failed checks: %d" % (s["hints"], s["attempts"]))
    print("\nCUSTOMER (ALERT): " + SCENARIOS[n]["customer"] + "\nL1 SUPPORT INITIAL ANALYSIS: " + SCENARIOS[n]["analysis"])
    if os.environ.get("GAME_SCORE_URL"):
        b = sync_board(load_state())
        print("\nLeaderboard: %s" % {"ok": "connected", "down": "unreachable (scores are kept and sent when it is back)",
                                      "token": "refused this client (bad token, ask the facilitator)",
                                      "name_taken": "your name was taken by another player, choose another with: game name \"<new name>\""}.get(b["status"], b["status"]))
    print("\nLive service health (DC1):")
    print("  Login     %s" % health_label(*probe(LOGIN_URL)))
    print("  Transfer  %s" % health_label(*probe(TRANSFER_URL)))
    if SCENARIOS[n].get("dns"):
        try:
            ips, ttl = dnsclient.query_a(WIDEIP_NAME, DNS_SERVER, DNS_PORT)
            answer = ("%s (TTL %ds)" % (", ".join(ips), ttl)) if ips else "no answer"
        except Exception:
            answer = "no response from the DNS device"
        print("\nDNS answer for %s: %s" % (WIDEIP_NAME, answer))


def cmd_hint(args):
    state = load_state()
    n = active_or_exit(state)
    s = sc_state(state, n)
    hints = SCENARIOS[n]["hints"]
    if s["hints"] >= len(hints):
        sys.exit("No more hints for this scenario.")
    level = s["hints"]
    s["hints"] += 1
    save_state(state)
    print("Hint %d of %d (costs %d points):\n" % (level + 1, len(hints), HINT_COST[level]))
    print("  " + hints[level])


def cmd_check(args):
    state = load_state()
    n = active_or_exit(state)
    s = sc_state(state, n)
    print("Running the proof test: " + SCENARIOS[n].get(
        "intro", "calling the customer and asking them to retry, to see if the issue is resolved."))
    print("This takes %s. Please wait...\n" % SCENARIOS[n].get("check_time", "about a minute"))
    res = run_script(n, "check.sh", capture=True)
    lines = [ln for ln in (res.stdout or "").splitlines() if ln.startswith("{")]
    if not lines:
        sys.exit("The check could not run:\n" + (res.stderr or res.stdout or "no output"))
    result = json.loads(lines[-1])
    revenue = result.get("revenue_lost", 0)
    if res.returncode == 0 and result.get("pass"):
        points = compute_points(s["hints"])
        s.update(status="passed", points=points, revenue_lost=revenue)
        state["active"] = None
        save_state(state)
        print(SCENARIOS[n].get("passed_line",
              "PASSED! The service now recovers on its own. The nines live to see another day."))
        print("  Hints: %d   Failed checks: %d   Revenue lost during the test: $%s" %
              (s["hints"], s["attempts"], format(revenue, ",.0f")))
        print("  Points: %d" % points)
        post_score(state, n, s)
        if all_passed(state):
            print_congratulations(state)
    else:
        # The reason comes from the check script, so tidy it into a sentence rather than splicing a
        # bare fragment between two of ours ("NOT YET. still failing after 27s The customers...").
        reason = result.get("reason") or "The service still fails for customers."
        reason = reason[0].upper() + reason[1:]
        if not reason.endswith((".", "!", "?")):
            reason += "."
        if result.get("lab_error"):
            # The lab could not support the test. That is not a wrong answer, so it does not count
            # as a failed check and the customers are left out of it.
            print("COULD NOT TEST. " + reason)
            return
        s["attempts"] += 1
        save_state(state)
        print("NOT YET. " + reason + " The customers are not impressed.")
        print("  Failed requests: %d of %d   Revenue lost during the test: $%s" %
              (result.get("failed", 0), result.get("total", 0), format(revenue, ",.0f")))
        if SCENARIOS[n].get("static"):
            print("\nYour configuration is unchanged. Keep investigating, or try 'game hint'.")
        else:
            print("\nThe lab is back in its symptom state. Keep investigating, or try 'game hint'.")


def cmd_reset(args):
    state = load_state()
    n = active_or_exit(state)
    run_script(n, "reset.sh")
    res = run_script(n, "break.sh", capture=True)
    if res.returncode != 0:
        sys.exit("Reset failed:\n" + (res.stderr or res.stdout))
    print("The lab is back to how scenario %d began." % n)


def cmd_restart(args, keep_score=False):
    """Start over: healthy lab, no saved progress, and no entry left on the leaderboard.
    With keep_score (End game) the final score stays on the leaderboard."""
    state = load_state()
    if os.environ.get("GAME_SCORE_URL") and not keep_score:
        try:
            score_request("/forget", json.dumps({"player_id": state["player_id"]}).encode()).read()
            print("Your leaderboard entry was removed.")
        except Exception:
            print("(Could not reach the leaderboard; your old entry may still show there.)")
    failed = []
    try:
        urllib.request.urlopen("http://%s:9000/reset" % os.environ.get("APP_HOST", "10.1.1.8"), timeout=10).read()
    except Exception:
        failed.append("backend")
    for n in SCENARIOS:
        if run_script(n, "reset.sh", capture=True).returncode != 0:
            failed.append("scenario %d" % n)
    if failed:
        sys.exit("Could not fully reset (%s). Your progress was kept. Try again, or ask the facilitator." % ", ".join(failed))
    if STATE_PATH.exists():
        STATE_PATH.unlink()
    if keep_score:
        # Keep the player id so the same name can be used again and a replay updates the same leaderboard entry.
        save_state({"name": os.environ.get("GAME_NAME") or os.environ.get("USER", "player"),
                    "active": None, "scenarios": {}, "player_id": state["player_id"]})
        print("Game ended. The lab is healthy and everything on this client is cleared. Your final score stays on the leaderboard.")
    else:
        STATE_PATH.exists() and STATE_PATH.unlink()
        print("Started over. The lab is healthy and your progress is cleared.")


def cmd_end(args):
    """End game: same clean-up as restart, but the final score stays on the leaderboard."""
    cmd_restart(args, keep_score=True)


def cmd_skip(args):
    state = load_state()
    n = active_or_exit(state)
    s = sc_state(state, n)
    run_script(n, "reset.sh")
    s.update(status="skipped", points=0)
    state["active"] = None
    save_state(state)
    post_event(state, n, "skipped")
    print("Scenario %d skipped (0 points). The lab is healthy again." % n)
    print("You can come back to it any time with: game start %d. The incident will still be here." % n)


def cmd_score(args):
    state = load_state()
    total = 0
    print("Player: %s\n" % state["name"])
    # No "Time" column: time is not tracked or scored. It used to be in the header with nothing to
    # put under it, so every hint count was printed one column to the left of where it belonged.
    print("  %-3s %-*s %-8s %6s %6s" % ("#", TITLE_W, "Ticket", "Status", "Points", "Hints"))
    for n, sc in SCENARIOS.items():
        s = state["scenarios"].get(str(n), {})
        pts = s.get("points", 0)
        total += pts
        print("  %-3d %-*s %-8s %6d %6d" % (n, TITLE_W, fit(sc["title"]),
                                            s.get("status", "new"), pts, s.get("hints", 0)))
    print("\n  Total: %d points" % total)


def cmd_web(args):
    import webui
    webui.serve(port=args.port, open_browser=not args.no_open)


def main():
    ap = argparse.ArgumentParser(prog="game", description="Resilience workshop lab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("name"); p.add_argument("name"); p.set_defaults(fn=cmd_name)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    p = sub.add_parser("start"); p.add_argument("n", type=int); p.set_defaults(fn=cmd_start)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("hint").set_defaults(fn=cmd_hint)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("reset").set_defaults(fn=cmd_reset)
    sub.add_parser("skip").set_defaults(fn=cmd_skip)
    sub.add_parser("restart").set_defaults(fn=cmd_restart)
    sub.add_parser("end").set_defaults(fn=cmd_end)
    sub.add_parser("score").set_defaults(fn=cmd_score)
    p = sub.add_parser("web"); p.add_argument("--port", type=int, default=None)
    p.add_argument("--no-open", action="store_true"); p.set_defaults(fn=cmd_web)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
