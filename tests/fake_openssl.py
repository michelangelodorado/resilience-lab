#!/usr/bin/env python3
"""Stand-in for `openssl s_client -groups X25519MLKEM768 ...` (logic tests only).
Asks the mock for the current cipher rule; if it lists MLKEM, prints the line a real
OpenSSL 3.5 client prints, otherwise behaves like a failed handshake. Not real TLS."""
import json, os, sys, urllib.request
rest = os.environ.get("MOCK_REST", "http://127.0.0.1:18444")
try:
    g = json.load(urllib.request.urlopen(rest + "/mgmt/tm/ltm/cipher/rule/~Common~bank_pqc_rule", timeout=3))["dhGroups"]
except Exception:
    sys.exit(1)
if "MLKEM" in g.upper():
    print("CONNECTION ESTABLISHED\nProtocol version: TLSv1.3\nNegotiated TLS1.3 group: X25519MLKEM768")
    sys.exit(0)
print("handshake failure", file=sys.stderr)
sys.exit(1)
