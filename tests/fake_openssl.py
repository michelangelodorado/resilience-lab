#!/usr/bin/env python3
"""Stand-in for `openssl s_client -groups <list> ...` (logic tests only).
Asks the mock for the TLS 1.3 cipher rule and the cipher group. The server picks the client's most
preferred group that it also has (as the real BIG-IP does) and the line a real OpenSSL 3.5 client
prints is shown; otherwise it behaves like a failed handshake. Not real TLS."""
import json, os, sys, urllib.request
rest = os.environ.get("MOCK_REST", "http://127.0.0.1:18444")
args = sys.argv[1:]
offered = args[args.index("-groups") + 1].split(":") if "-groups" in args else ["X25519"]
try:
    base = rest + "/mgmt/tm/ltm/cipher/"
    g = json.load(urllib.request.urlopen(base + "rule/~Common~bank_pqc_tls13_rule", timeout=3))["dhGroups"]
except Exception:
    sys.exit(1)
if True:
    server = g.split(":")
    for grp in offered:   # the real BIG-IP honours the client's preferred group (measured on 17.5.1.3)
        if grp in server:
            print("CONNECTION ESTABLISHED\nProtocol version: TLSv1.3\nNegotiated TLS1.3 group: " + grp)
            sys.exit(0)
print("handshake failure", file=sys.stderr)
sys.exit(1)
