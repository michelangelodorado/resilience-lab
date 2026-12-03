#!/usr/bin/env python3
"""Stand-in for `openssl s_client -groups <list> ...` (logic tests only).
Asks the mock for the TLS 1.3 cipher rule and the cipher group. The server picks the first group of
its own list that the client offered (as the real BIG-IP does) and the line a real OpenSSL 3.5 client
prints is shown; otherwise it behaves like a failed handshake. Not real TLS."""
import json, os, sys, urllib.request
rest = os.environ.get("MOCK_REST", "http://127.0.0.1:18444")
args = sys.argv[1:]
offered = args[args.index("-groups") + 1].split(":") if "-groups" in args else ["X25519"]
try:
    base = rest + "/mgmt/tm/ltm/cipher/"
    g = json.load(urllib.request.urlopen(base + "rule/~Common~bank_pqc_tls13_rule", timeout=3))["dhGroups"]
    allow = [a["name"] for a in json.load(urllib.request.urlopen(base + "group/~Common~bank_pqc_group", timeout=3))["allow"]]
except Exception:
    sys.exit(1)
if "bank_pqc_tls13_rule" in allow:
    for grp in g.split(":"):
        if grp in offered:
            print("CONNECTION ESTABLISHED\nProtocol version: TLSv1.3\nNegotiated TLS1.3 group: " + grp)
            sys.exit(0)
print("handshake failure", file=sys.stderr)
sys.exit(1)
