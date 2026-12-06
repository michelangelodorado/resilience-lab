#!/usr/bin/env python3
"""S5 probe: three kinds of TLS client against the login VIP.

  pqc        openssl s_client offering only X25519MLKEM768 (needs OpenSSL >= 3.5): the mobile app
  browser    openssl s_client sending key shares for X25519MLKEM768 and X25519 (like Chrome): a current browser
  classical  Python ssl, TLS 1.3 only, no PQC groups offered: an older browser
  legacy     Python ssl, TLS 1.2 only: an older client

Pass = every client type completes a handshake in every round, and the pqc and
browser clients really negotiated an ML-KEM group (not a silent classical fallback).
Prints one JSON line. Exit 0 pass, 1 fail.
"""
import argparse, json, os, re, shutil, socket, ssl, subprocess, sys, time


def py_handshake(host, port, version, timeout):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ctx.maximum_version = version
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            with ctx.wrap_socket(s, server_hostname="login.f9f.com") as t:
                return True, t.version()
    except Exception as e:  # handshake failure, reset, timeout
        return False, type(e).__name__


def pqc_handshake(openssl, host, port, timeout, groups="X25519MLKEM768"):
    cmd = [openssl, "s_client", "-connect", f"{host}:{port}", "-tls1_3",
           "-groups", groups, "-servername", "login.f9f.com", "-brief"]
    try:
        p = subprocess.run(cmd, input=b"", capture_output=True, timeout=timeout)
    except Exception as e:
        return False, "", type(e).__name__
    out = (p.stdout + p.stderr).decode("utf-8", "replace")
    m = re.search(r"(?:Negotiated TLS1\.3 group|Server Temp Key|Peer Temp Key):\s*([A-Za-z0-9_\-]+)", out)
    group = m.group(1) if m else ""
    return ("MLKEM" in group.upper()), group, ("" if group else "no_group")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--openssl", default=os.environ.get("OPENSSL", "openssl"))
    a = ap.parse_args()

    if not shutil.which(a.openssl) and not os.path.exists(a.openssl):
        print(json.dumps({"pass": False, "total": 0, "failed": 0, "reason": "openssl 3.5+ not found on this client: set OPENSSL"}))
        return 1

    res = {"pqc": 0, "browser": 0, "classical": 0, "legacy": 0}
    groups, errors = set(), set()
    for i in range(a.rounds):
        ok, g, err = pqc_handshake(a.openssl, a.host, a.port, a.timeout)
        res["pqc"] += ok
        if g: groups.add(g)
        if not ok: errors.add("pqc:" + (err or "no_mlkem"))
        ok, g, err = pqc_handshake(a.openssl, a.host, a.port, a.timeout, "*X25519MLKEM768:*X25519")
        res["browser"] += ok
        if g: groups.add(g)
        if not ok: errors.add("browser:" + (err or ("negotiated_" + g if g else "no_group")))
        ok, v = py_handshake(a.host, a.port, ssl.TLSVersion.TLSv1_3, a.timeout)
        res["classical"] += ok
        if not ok: errors.add("classical:" + v)
        ok, v = py_handshake(a.host, a.port, ssl.TLSVersion.TLSv1_2, a.timeout)
        res["legacy"] += ok
        if not ok: errors.add("legacy:" + v)
        if i < a.rounds - 1:
            time.sleep(a.interval)

    passed = all(n == a.rounds for n in res.values())
    names = {"pqc": "mobile app (post-quantum)", "browser": "current browsers (post-quantum)",
             "classical": "older browsers (TLS 1.3)", "legacy": "older clients (TLS 1.2)"}
    bad = [names[k] for k, n in res.items() if n != a.rounds]
    total = 4 * a.rounds
    out = {"pass": passed, "total": total, "failed": total - sum(res.values()),
           "revenue_lost": 0, "ok": res, "pqc_groups": sorted(groups), "errors": sorted(errors)}
    if not passed:
        out["reason"] = "These customers cannot connect: " + ", ".join(bad) + "."
    print(json.dumps(out))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
