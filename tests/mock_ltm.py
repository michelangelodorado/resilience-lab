#!/usr/bin/env python3
"""A tiny stand-in for the BIG-IPs, used ONLY to test the scenario scripts. It is not BIG-IP.

It models just enough to prove the scripts and checks work:
  * iControl REST for LTM pools:   /mgmt/tm/ltm/pool/~Common~<pool>        (monitor, minActiveMembers)
  * iControl REST for GSLB:        /mgmt/tm/gtm/pool/a/~Common~<gpool>      (ttl)
                                   /mgmt/tm/gtm/wideip/a/~Common~<wideip>   (pools with order)
  * an LTM monitor per pool, "tcp" (port open) or "bank_http_health" (/health returns 200);
    a member goes down after MOCK_MON_TIMEOUT seconds of continuous failure
  * priority groups with minActiveMembers (0 = only the highest group is ever used)
  * two DC1 VIPs that proxy to healthy members, round robin
  * a UDP DNS server answering the wide IP with global availability: the first pool in
    order whose LTM pool has a healthy member, with that GSLB pool's TTL

Ports (all on 127.0.0.1): REST 18444, login VIP 18443, transfer VIP 18080, DNS 15353.
Backends are bankapp.py members.
"""
import itertools
import json
import os
import socket
import ssl
import subprocess
import tempfile
import struct
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = "127.0.0.1"
REST_PORT, LOGIN_VIP, TRANSFER_VIP, DNS_PORT = 18444, 18443, 18080, 15353
TLS_VIP = 18445  # S5: TLS listener whose key exchange follows the cipher rule
MON_TIMEOUT = float(os.environ.get("MOCK_MON_TIMEOUT", "3"))

pools = {
    "dc1_login_pool": {"monitor": "/Common/bank_http_health", "minActiveMembers": 0,
                       "members": [(8101, 0), (8102, 0), (8103, 0)]},
    "dc1_transfer_pool": {"monitor": "/Common/bank_http_health", "minActiveMembers": 1,
                          "members": [(8111, 10), (8112, 10), (8113, 5)]},
    "dc2_login_pool": {"monitor": "/Common/bank_http_health", "minActiveMembers": 0,
                       "members": [(8201, 0), (8202, 0), (8203, 0)]},
}
gpools = {
    "dc1_login_gpool": {"ttl": 30, "ltm_pool": "dc1_login_pool", "ip": "10.1.1.111"},
    "dc2_login_gpool": {"ttl": 30, "ltm_pool": "dc2_login_pool", "ip": "10.1.1.121"},
}
wideips = {
    "login.f9f.com": [{"name": "dc1_login_gpool", "order": 0}, {"name": "dc2_login_gpool", "order": 1}],
}
ciphers = {"bank_pqc_tls13_rule": {"dhGroups": "X25519MLKEM768:X25519:P256:P384"},
           "bank_pqc_tls12_rule": {"dhGroups": "X25519:P256:P384"}}
cgroups = {"bank_pqc_group": {"allow": ["bank_pqc_tls12_rule", "bank_pqc_tls13_rule"]}}
# Objects a participant can disable by hand. Nothing in the scenarios touches these except S2's
# standby member; they exist so the tests can prove reset.sh puts back a disable left behind
# (scenarios/heal_members.py).
virtuals = {"vs_onlinebanking_login": {"disabled": False},
            "vs_onlinebanking_transfer": {"disabled": False}}
gmembers = {"dc1_login_gpool": {"DC1-LTM:~Common~vs_onlinebanking_login": {"disabled": False}},
            "dc2_login_gpool": {"DC2-LTM:~Common~vs_onlinebanking_login": {"disabled": False}}}
MEMBER_IP = "10.1.20.8"

up, fail_since = {}, {}
disabled = set()   # members set to session user-disabled (ports)
rr = {name: itertools.count() for name in pools}
for p in pools.values():
    for port, _ in p["members"]:
        up[port] = True
        fail_since[port] = None


def probe(port, monitor):
    try:
        if monitor.endswith("/tcp"):
            socket.create_connection((APP, port), timeout=1).close()
            return True
        with urllib.request.urlopen("http://%s:%d/health" % (APP, port), timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def monitor_loop():
    while True:
        for pool in pools.values():
            for port, _ in pool["members"]:
                if probe(port, pool["monitor"]):
                    up[port] = True
                    fail_since[port] = None
                else:
                    now = time.time()
                    if fail_since[port] is None:
                        fail_since[port] = now
                    if now - fail_since[port] >= MON_TIMEOUT:
                        up[port] = False
        time.sleep(0.5)


def choose(name):
    pool = pools[name]
    groups = {}
    for port, prio in pool["members"]:
        groups.setdefault(prio, []).append(port)
    candidates, minimum = [], pool["minActiveMembers"]
    for prio in sorted(groups, reverse=True):
        candidates += [p for p in groups[prio] if up[p] and p not in disabled]
        if minimum == 0 or len(candidates) >= minimum:
            break
    if not candidates:
        return None
    return candidates[next(rr[name]) % len(candidates)]


def gslb_answer(name):
    """(ip, ttl) of the first available pool in order, or None."""
    for entry in sorted(wideips.get(name.lower(), []), key=lambda e: e["order"]):
        gp = gpools.get(entry["name"])
        if gp and any(up[p] for p, _ in pools[gp["ltm_pool"]]["members"]):
            return gp["ip"], gp["ttl"]
    return None


def vip_handler(pool_name):
    class VipHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            port = choose(pool_name)
            if port is None:
                code, body = 503, b'{"error":"no members available"}'
            else:
                try:
                    with urllib.request.urlopen("http://%s:%d%s" % (APP, port, self.path), timeout=2) as r:
                        code, body = r.status, r.read()
                except urllib.error.HTTPError as e:
                    code, body = e.code, e.read()
                except Exception:
                    code, body = 502, b'{"error":"bad gateway"}'
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

    return VipHandler


def _enabled(body):
    """BIG-IP accepts either {"enabled": true} or {"disabled": true} on these objects."""
    if "enabled" in body:
        return bool(body["enabled"])
    return not bool(body.get("disabled"))


class RestHandler(BaseHTTPRequestHandler):
    PREFIXES = {
        "/mgmt/tm/ltm/pool/~Common~": ("ltm", pools),
        "/mgmt/tm/ltm/cipher/rule/~Common~": ("cipher", ciphers),
        "/mgmt/tm/ltm/cipher/group/~Common~": ("cgroup", cgroups),
        "/mgmt/tm/ltm/profile/client-ssl/~Common~": ("sslprofile", {"bank_clientssl": {}}),
        "/mgmt/tm/gtm/pool/a/~Common~": ("gpool", gpools),
        "/mgmt/tm/gtm/wideip/a/~Common~": ("wideip", wideips),
    }

    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def collection(self):
        """The REST collections heal_members.py lists. Returns the items, or None if not a collection."""
        path = self.path.split("?")[0].rstrip("/")
        if path == "/mgmt/tm/ltm/pool":
            return [{"name": n, "fullPath": "/Common/" + n} for n in pools]
        if path == "/mgmt/tm/ltm/virtual":
            return [{"name": n, "fullPath": "/Common/" + n, "disabled": v["disabled"],
                     "enabled": not v["disabled"]} for n, v in virtuals.items()]
        if path == "/mgmt/tm/gtm/pool/a":
            return [{"name": n, "fullPath": "/Common/" + n} for n in gpools]
        base = "/mgmt/tm/ltm/pool/~Common~"
        if path.startswith(base) and path.endswith("/members"):
            pool = path[len(base):-len("/members")]
            if pool in pools:
                return [{"name": "%s:%d" % (MEMBER_IP, port),
                         "fullPath": "/Common/%s:%d" % (MEMBER_IP, port),
                         "session": "user-disabled" if port in disabled else "monitor-enabled"}
                        for port, _ in pools[pool]["members"]]
        gbase = "/mgmt/tm/gtm/pool/a/~Common~"
        if path.startswith(gbase) and path.endswith("/members"):
            gpool = path[len(gbase):-len("/members")]
            if gpool in gmembers:
                return [{"name": k.split(":~Common~")[-1], "fullPath": "/Common/" + k.replace("~Common~", "/Common/"),
                         "disabled": v["disabled"], "enabled": not v["disabled"]}
                        for k, v in gmembers[gpool].items()]
        return None

    def target(self):
        base = "/mgmt/tm/ltm/pool/~Common~"
        if self.path.startswith(base) and "/members/~Common~" in self.path:
            pool, member = self.path[len(base):].split("/members/~Common~", 1)
            if pool in pools:
                return "member", member.split("?")[0]
        gbase = "/mgmt/tm/gtm/pool/a/~Common~"
        if self.path.startswith(gbase) and "/members/~Common~" in self.path:
            gpool, member = self.path[len(gbase):].split("/members/~Common~", 1)
            if gpool in gmembers and member.split("?")[0] in gmembers[gpool]:
                return "gmember", (gpool, member.split("?")[0])
        vbase = "/mgmt/tm/ltm/virtual/~Common~"
        if self.path.startswith(vbase):
            name = self.path[len(vbase):].split("?")[0]
            if name in virtuals:
                return "virtual", name
        for prefix, (kind, store) in self.PREFIXES.items():
            if self.path.startswith(prefix):
                name = self.path[len(prefix):].split("?")[0]
                if name in store:
                    return kind, name
        return None, None

    def do_GET(self):
        listed = self.collection()
        if listed is not None:
            return self.reply(200, {"items": listed})
        kind, name = self.target()
        if not kind:
            return self.reply(404, {"message": "not found"})
        if kind == "gmember":
            gpool, member = name
            v = gmembers[gpool][member]
            return self.reply(200, {"name": member, "disabled": v["disabled"], "enabled": not v["disabled"]})
        if kind == "virtual":
            v = virtuals[name]
            return self.reply(200, {"name": name, "disabled": v["disabled"], "enabled": not v["disabled"]})
        if kind == "sslprofile":
            return self.reply(200, {"name": name})
        if kind == "member":
            port = int(name.rsplit(":", 1)[1])
            return self.reply(200, {"name": name, "session": "user-disabled" if port in disabled else "monitor-enabled"})
        if kind == "ltm":
            p = pools[name]
            return self.reply(200, {"name": name, "monitor": p["monitor"], "minActiveMembers": p["minActiveMembers"]})
        if kind == "cipher":
            return self.reply(200, {"name": name, "dhGroups": ciphers[name]["dhGroups"]})
        if kind == "cgroup":
            return self.reply(200, {"name": name, "allow": [{"name": n, "partition": "Common"} for n in cgroups[name]["allow"]]})
        if kind == "gpool":
            return self.reply(200, {"name": name, "ttl": gpools[name]["ttl"]})
        return self.reply(200, {"name": name, "pools": wideips[name]})

    def do_PATCH(self):
        kind, name = self.target()
        if not kind:
            return self.reply(404, {"message": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if kind == "gmember":
            gpool, member = name
            gmembers[gpool][member]["disabled"] = not _enabled(body)
            return self.reply(200, {"name": member})
        if kind == "virtual":
            virtuals[name]["disabled"] = not _enabled(body)
            return self.reply(200, {"name": name})
        if kind == "sslprofile":
            return self.reply(200, {"name": name})
        if kind == "member":
            port = int(name.rsplit(":", 1)[1])
            (disabled.add if body.get("session") == "user-disabled" else disabled.discard)(port)
            return self.reply(200, {"name": name, "session": body.get("session", "monitor-enabled")})
        if kind == "ltm":
            for key in ("monitor", "minActiveMembers"):
                if key in body:
                    pools[name][key] = body[key]
        elif kind == "cipher" and "dhGroups" in body:
            ciphers[name]["dhGroups"] = body["dhGroups"]
        elif kind == "cgroup" and "allow" in body:
            cgroups[name]["allow"] = [a["name"] for a in body["allow"]]
        elif kind == "gpool" and "ttl" in body:
            gpools[name]["ttl"] = int(body["ttl"])
        elif kind == "wideip" and "pools" in body:
            wideips[name] = [{"name": p["name"], "order": int(p.get("order", 0))} for p in body["pools"]]
        self.do_GET()


def dns_loop(sock):
    while True:
        data, addr = sock.recvfrom(512)
        try:
            qid = data[:2]
            off = 12
            labels = []
            while data[off]:
                labels.append(data[off + 1:off + 1 + data[off]].decode())
                off += 1 + data[off]
            question = data[12:off + 5]
            ans = gslb_answer(".".join(labels))
            if ans:
                ip, ttl = ans
                header = qid + struct.pack(">HHHHH", 0x8180, 1, 1, 0, 0)
                record = struct.pack(">HHHIH", 0xC00C, 1, 1, ttl, 4) + socket.inet_aton(ip)
                sock.sendto(header + question + record, addr)
            else:
                sock.sendto(qid + struct.pack(">HHHHH", 0x8180, 1, 0, 0, 0) + question, addr)
        except Exception:
            pass


def tls_listener():
    """Models the DC1 login VIP: a TLS 1.2 client needs a classical first group in the TLS 1.2 rule, a TLS 1.3
    client without ML-KEM needs a classical group in the TLS 1.3 rule. The client's TLS version is read from
    its ClientHello. Logic stand-in, not real TLS group negotiation."""
    d = tempfile.mkdtemp()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=login.f9f.com", "-keyout", d + "/k", "-out", d + "/c"],
                   check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d + "/c", d + "/k")
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", TLS_VIP))
    srv.listen(32)

    def handle(conn):
        try:
            conn.settimeout(5)
            hello = conn.recv(4096, socket.MSG_PEEK)
            tls13 = b"\x00\x2b" in hello and b"\x03\x04" in hello  # supported_versions offers TLS 1.3
            def classical_first(rule):
                return not ciphers[rule]["dhGroups"].split(":")[0].upper().startswith("X25519MLKEM")
            if tls13:   # a classical TLS 1.3 client needs a classical group in the TLS 1.3 rule
                ok = any(not g.upper().startswith("X25519MLKEM") for g in ciphers["bank_pqc_tls13_rule"]["dhGroups"].split(":"))
            else:       # models BIG-IP 21.x (17.5.1.x has bug 2064505: TLS 1.2 also fails when the TLS 1.3 rule starts with a hybrid group)
                ok = classical_first("bank_pqc_tls12_rule")
            if not ok:
                conn.close()
                return
            ctx.wrap_socket(conn, server_side=True).close()
        except Exception:
            pass

    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


def serve(port, handler):
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()


if __name__ == "__main__":
    threading.Thread(target=monitor_loop, daemon=True).start()
    serve(REST_PORT, RestHandler)
    serve(LOGIN_VIP, vip_handler("dc1_login_pool"))
    serve(TRANSFER_VIP, vip_handler("dc1_transfer_pool"))
    threading.Thread(target=tls_listener, daemon=True).start()
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", DNS_PORT))
    threading.Thread(target=dns_loop, args=(udp,), daemon=True).start()
    print("mock up", flush=True)
    while True:
        time.sleep(3600)
