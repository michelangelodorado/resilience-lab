#!/usr/bin/env python3
"""Generates the sample captures shown on the S3 (PQC) ticket.

It runs real TLS handshakes with OpenSSL 3.5 against a server that only accepts the hybrid group
X25519MLKEM768 (the same policy the broken BIG-IP cipher rules give), records the exact bytes through a
small proxy, and writes them as .pcap files with the lab addresses (client 10.1.10.9, login VIP
10.1.10.111). It also decodes the handshakes into s3.json, which the Service Desk page shows in its capture
viewer. The pcap files open in Wireshark or tshark.

  OPENSSL=/opt/ossl35/bin/openssl python3 make_captures.py        (needs: pip install scapy)

The files are committed, so this only needs re-running if you want to change the captures.
"""
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from scapy.all import Ether, IP, TCP, Raw, wrpcap  # type: ignore

HERE = Path(__file__).resolve().parent
OPENSSL = os.environ.get("OPENSSL", "/opt/ossl35/bin/openssl")
CLIENT_IP, SERVER_IP = "10.1.10.9", "10.1.10.111"
CLIENT_MAC, SERVER_MAC = "00:0c:29:4e:1a:09", "00:0c:29:8b:6f:6f"
BASE_TIME = 1764900000.0
FILTER = "host 10.1.10.111 and tcp port 443"

CAPTURES = [
    dict(id="working", file="s3-working.pcap", label="Phone app: works", sport=51342,
         who="Customer's phone app, to the DC1 login VIP",
         client_args=["-tls1_3", "-groups", "X25519MLKEM768"]),
    dict(id="browser", file="s3-failing-browser.pcap", label="Laptop browser: fails", sport=51377,
         who="Customer's laptop (older browser, TLS 1.3), to the DC1 login VIP",
         client_args=["-tls1_3", "-groups", "X25519:secp256r1:secp384r1"]),
    dict(id="legacy", file="s3-failing-legacy.pcap", label="Older client (TLS 1.2): fails", sport=51390,
         who="Customer's older client (TLS 1.2), to the DC1 login VIP",
         client_args=["-tls1_2", "-groups", "X25519:secp256r1:secp384r1"]),
]

GROUPS = {0x001d: "x25519", 0x0017: "secp256r1", 0x0018: "secp384r1", 0x0019: "secp521r1", 0x001e: "x448",
          0x0100: "ffdhe2048", 0x0101: "ffdhe3072", 0x11eb: "SecP256r1MLKEM768", 0x11ec: "X25519MLKEM768",
          0x11ed: "SecP384r1MLKEM1024", 0x0200: "MLKEM512", 0x0201: "MLKEM768", 0x0202: "MLKEM1024"}
VERSIONS = {0x0304: "TLS 1.3", 0x0303: "TLS 1.2", 0x0302: "TLS 1.1", 0x0301: "TLS 1.0"}
SUITES = {0x1301: "TLS_AES_128_GCM_SHA256", 0x1302: "TLS_AES_256_GCM_SHA384", 0x1303: "TLS_CHACHA20_POLY1305_SHA256",
          0xc02b: "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", 0xc02f: "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"}
ALERTS = {40: "Handshake Failure", 70: "Protocol Version", 80: "Internal Error", 0: "Close Notify", 47: "Illegal Parameter"}


def g(v):
    return "%s (0x%04x)" % (GROUPS.get(v, "unknown"), v)


# ---------------------------------------------------------------- run real handshakes through a recorder
def record(cap, tmp):
    key, cert = tmp / "k.pem", tmp / "c.pem"
    if not cert.exists():
        cnf = tmp / "o.cnf"
        cnf.write_text("[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=v3\n[dn]\nCN=login.f9f.com\n"
                       "[v3]\nsubjectAltName=DNS:login.f9f.com\n")
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-config", str(cnf), "-keyout", str(key), "-out", str(cert), "-days", "30"],
                       check=True, capture_output=True)
    sp = free_port()
    srv = subprocess.Popen([OPENSSL, "s_server", "-accept", "127.0.0.1:%d" % sp, "-cert", str(cert), "-key", str(key),
                            "-groups", "X25519MLKEM768", "-cipher", "ECDHE-ECDSA-AES128-GCM-SHA256",
                            "-ciphersuites", "TLS_AES_256_GCM_SHA384:TLS_AES_128_GCM_SHA256", "-www", "-quiet"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.6)
    events, lock = [], threading.Lock()
    lsock = socket.socket()
    lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    lsock.bind(("127.0.0.1", 0)); lsock.listen(1)
    pp = lsock.getsockname()[1]

    def pump(a, b, d):
        while True:
            try:
                data = a.recv(65536)
            except OSError:
                data = b""
            with lock:
                events.append((time.time(), d, data))
            if not data:
                try: b.shutdown(socket.SHUT_WR)
                except OSError: pass
                return
            try: b.sendall(data)
            except OSError: return

    def proxy():
        c, _ = lsock.accept()
        s = socket.create_connection(("127.0.0.1", sp))
        t1 = threading.Thread(target=pump, args=(c, s, "c"), daemon=True)
        t2 = threading.Thread(target=pump, args=(s, c, "s"), daemon=True)
        t1.start(); t2.start(); t1.join(8); t2.join(8)
        c.close(); s.close()
    th = threading.Thread(target=proxy, daemon=True); th.start()
    cmd = "(printf 'GET /login HTTP/1.0\\r\\n\\r\\n'; sleep 1) | %s s_client -connect 127.0.0.1:%d -servername login.f9f.com %s -quiet" % (
        OPENSSL, pp, " ".join(cap["client_args"]))
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=20)
    th.join(10)
    srv.terminate(); srv.wait()
    lsock.close()
    ok = "HTTP/1.0 200" in r.stdout or "HTTP/1.0 200" in r.stderr
    return events, ok, (r.stdout + r.stderr)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


# ---------------------------------------------------------------- build packets
def build_packets(events, sport):
    pkts, meta = [], []
    t0 = events[0][0]
    isn_c, isn_s = 0x1a2b3c00, 0x5d6e7f00
    ipid = [1000]

    def mk(d, flags, seq, ack, payload=b"", opts=None, t=0.0):
        src, dst = (CLIENT_IP, SERVER_IP) if d == "c" else (SERVER_IP, CLIENT_IP)
        sp_, dp_ = (sport, 443) if d == "c" else (443, sport)
        eth = Ether(src=CLIENT_MAC if d == "c" else SERVER_MAC, dst=SERVER_MAC if d == "c" else CLIENT_MAC)
        ipid[0] += 1
        tcp = TCP(sport=sp_, dport=dp_, flags=flags, seq=seq, ack=ack, window=64240 if d == "c" else 65535, options=opts or [])
        p = eth / IP(src=src, dst=dst, id=ipid[0], flags="DF", ttl=64) / tcp
        if payload:
            p = p / Raw(payload)
        p.time = BASE_TIME + t
        pkts.append(p)
        meta.append(dict(d=d, flags=flags, seq=seq, ack=ack, payload=payload, win=tcp.window, opts=opts or []))

    t = 0.0
    mk("c", "S", isn_c, 0, opts=[("MSS", 1460), ("SAckOK", b""), ("WScale", 7)], t=t); t += 0.0003
    mk("s", "SA", isn_s, isn_c + 1, opts=[("MSS", 1460), ("SAckOK", b""), ("WScale", 7)], t=t); t += 0.0002
    mk("c", "A", isn_c + 1, isn_s + 1, t=t)
    seq = {"c": isn_c + 1, "s": isn_s + 1}
    other = {"c": "s", "s": "c"}
    closed = []
    prev = events[0][0]
    for (ts, d, data) in events:
        t += min(max(ts - prev, 0.0004), 0.03); prev = ts
        if not data:
            mk(d, "FA", seq[d], seq[other[d]], t=t); seq[d] += 1; closed.append(d)
            continue
        chunks = [data[i:i + 1460] for i in range(0, len(data), 1460)]
        for i, ch in enumerate(chunks):
            mk(d, "PA" if i == len(chunks) - 1 else "A", seq[d], seq[other[d]], ch, t=t)
            seq[d] += len(ch); t += 0.00005
    if len(closed) == 2:
        t += 0.0003
        mk(closed[0], "A", seq[closed[0]], seq[closed[1]], t=t)
    return pkts, meta, (isn_c, isn_s)


# ---------------------------------------------------------------- decode TLS for the viewer
def u16(b, o): return struct.unpack(">H", b[o:o + 2])[0]
def u24(b, o): return int.from_bytes(b[o:o + 3], "big")


def node(t, c=None, hl=False):
    d = {"t": t}
    if c: d["c"] = c
    if hl: d["hl"] = True
    return d


def parse_client_hello(body):
    o = 2 + 32
    ver = u16(body, 0)
    sid = body[o]; o += 1 + sid
    cs_len = u16(body, o); suites = [u16(body, o + 2 + i) for i in range(0, cs_len, 2)]; o += 2 + cs_len
    o += 1 + body[o]
    ext_len = u16(body, o); o += 2
    end = o + ext_len
    info = dict(legacy=ver, suites=suites, sni=None, versions=[], groups=[], shares=[], sigalgs=0)
    while o < end:
        et, el = u16(body, o), u16(body, o + 2); ed = body[o + 4:o + 4 + el]; o += 4 + el
        if et == 0 and el > 5: info["sni"] = ed[5:5 + u16(ed, 3)].decode()
        elif et == 10: info["groups"] = [u16(ed, 2 + i) for i in range(0, u16(ed, 0), 2)]
        elif et == 43: info["versions"] = [u16(ed, 1 + i) for i in range(0, ed[0], 2)]
        elif et == 13: info["sigalgs"] = u16(ed, 0) // 2
        elif et == 51:
            p, lim = 2, 2 + u16(ed, 0)
            while p < lim:
                grp, kl = u16(ed, p), u16(ed, p + 2); info["shares"].append((grp, kl)); p += 4 + kl
    return info


def parse_server_hello(body):
    o = 2 + 32
    sid = body[o]; o += 1 + sid
    suite = u16(body, o); o += 3
    ext_len = u16(body, o); o += 2
    end = o + ext_len
    info = dict(suite=suite, version=None, share=None)
    while o < end:
        et, el = u16(body, o), u16(body, o + 2); ed = body[o + 4:o + 4 + el]; o += 4 + el
        if et == 43: info["version"] = u16(ed, 0)
        elif et == 51: info["share"] = (u16(ed, 0), (u16(ed, 2) if len(ed) >= 4 else 0))
    return info


def client_hello_tree(ch):
    kids = [node("Handshake Type: Client Hello (1)"), node("Version: TLS 1.2 (0x0303)"),
            node("Cipher Suites (%d suites)" % len(ch["suites"]))]
    if ch["sni"]: kids.append(node("Extension: server_name  (%s)" % ch["sni"]))
    if ch["versions"]:
        kids.append(node("Extension: supported_versions", [node("Supported Version: %s (0x%04x)" % (VERSIONS.get(v, "?"), v)) for v in ch["versions"] if v in VERSIONS]))
    kids.append(node("Extension: supported_groups  (%d groups)" % len(ch["groups"]), [node("Supported Group: " + g(v)) for v in ch["groups"]], hl=True))
    if ch["sigalgs"]: kids.append(node("Extension: signature_algorithms  (%d algorithms)" % ch["sigalgs"]))
    if ch["shares"]:
        kids.append(node("Extension: key_share", [node("Key Share Entry: Group: %s, Key Exchange length: %d" % (g(a), b)) for a, b in ch["shares"]], hl=True))
    return kids


def decode(pkts_meta, isn):
    """Walk the packets in order, reassembling records per direction, and describe each frame."""
    isn_c, isn_s = isn
    frames, bufs = [], {"c": b"", "s": b""}
    tls13 = False
    t0 = None
    for n, (p, m) in enumerate(pkts_meta, start=1):
        d = m["d"]
        if t0 is None: t0 = float(p.time)
        relseq = (m["seq"] - (isn_c if d == "c" else isn_s))
        relack = (m["ack"] - (isn_s if d == "c" else isn_c)) if m["ack"] else 0
        sport, dport = (51000, 443) if d == "c" else (443, 51000)
        sport, dport = int(p[TCP].sport), int(p[TCP].dport)
        fl = {"S": "SYN", "A": "ACK", "P": "PSH", "F": "FIN"}
        names = []
        flags = m["flags"]
        if "S" in flags: names.append("SYN")
        if "F" in flags: names.append("FIN")
        if "P" in flags: names.append("PSH")
        if "A" in flags: names.append("ACK")
        fs = "[" + ", ".join(names) + "]"
        plen = len(m["payload"])
        extra = ""
        if "S" in flags:
            extra = " MSS=1460 SACK_PERM WS=128"
        tcp = "%d → %d %s Seq=%d%s Win=%d Len=%d%s" % (sport, dport, fs, relseq, (" Ack=%d" % relack) if "A" in flags else "", m["win"], plen, extra)
        fr = dict(n=n, t=round(float(p.time) - t0, 6), src=p[IP].src, dst=p[IP].dst, proto="TCP", len=len(p), info=tcp)
        if plen:
            bufs[d] += m["payload"]
            descr, tree, proto = [], [], None
            while len(bufs[d]) >= 5:
                ln = u16(bufs[d], 3)
                if len(bufs[d]) < 5 + ln: break
                ct, rv, pl = bufs[d][0], u16(bufs[d], 1), bufs[d][5:5 + ln]
                bufs[d] = bufs[d][5 + ln:]
                if ct == 22 and not (tls13 and d == "s" and descr and False):
                    ht, hl_ = pl[0], u24(pl, 1)
                    body = pl[4:4 + hl_]
                    if ht == 1:
                        ch = parse_client_hello(body)
                        offers13 = 0x0304 in ch["versions"]
                        proto = "TLSv1.3" if offers13 else "TLSv1.2"
                        descr.append("Client Hello" + (" (SNI=%s)" % ch["sni"] if ch["sni"] else ""))
                        tree.append(node("%s Record Layer: Handshake Protocol: Client Hello" % ("TLSv1.3" if offers13 else "TLSv1.2"), client_hello_tree(ch)))
                    elif ht == 2:
                        sh = parse_server_hello(body)
                        tls13 = sh["version"] == 0x0304
                        proto = "TLSv1.3" if tls13 else "TLSv1.2"
                        descr.append("Server Hello")
                        kids = [node("Handshake Type: Server Hello (2)"), node("Version: TLS 1.2 (0x0303)"),
                                node("Cipher Suite: %s (0x%04x)" % (SUITES.get(sh["suite"], "?"), sh["suite"]))]
                        if sh["version"]: kids.append(node("Extension: supported_versions", [node("Supported Version: %s (0x%04x)" % (VERSIONS.get(sh["version"], "?"), sh["version"]))]))
                        if sh["share"]: kids.append(node("Extension: key_share", [node("Key Share Entry: Group: %s, Key Exchange length: %d" % (g(sh["share"][0]), sh["share"][1]))], hl=True))
                        tree.append(node("%s Record Layer: Handshake Protocol: Server Hello" % proto, kids))
                    else:
                        descr.append({11: "Certificate", 12: "Server Key Exchange", 14: "Server Hello Done", 16: "Client Key Exchange"}.get(ht, "Handshake"))
                        proto = proto or ("TLSv1.3" if tls13 else "TLSv1.2")
                elif ct == 20:
                    descr.append("Change Cipher Spec"); proto = proto or ("TLSv1.3" if tls13 else "TLSv1.2")
                    tree.append(node("TLS Record Layer: Change Cipher Spec Protocol"))
                elif ct == 21 and len(pl) == 2:
                    ad = "Alert (Level: %s, Description: %s)" % ("Fatal" if pl[0] == 2 else "Warning", ALERTS.get(pl[1], "Alert %d" % pl[1]))
                    descr.append(ad); proto = proto or ("TLSv1.3" if tls13 else "TLSv1.2")
                    tree.append(node("TLS Record Layer: Alert", [node("Alert Message", [node("Level: %s (%d)" % ("Fatal" if pl[0] == 2 else "Warning", pl[0])),
                                                                                      node("Description: %s (%d)" % (ALERTS.get(pl[1], "?"), pl[1]), hl=True)])]))
                elif ct == 23:
                    descr.append("Application Data"); proto = proto or ("TLSv1.3" if tls13 else "TLSv1.2")
                    tree.append(node("TLS Record Layer: Application Data Protocol (encrypted)"))
            if descr:
                fr["proto"], fr["info"] = proto, ", ".join(descr)
                if tree: fr["tree"] = tree
            else:
                fr["info"] = tcp + " [TCP segment of a reassembled PDU]"
        frames.append(fr)
    return frames


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    out.mkdir(parents=True, exist_ok=True)
    data = dict(title="Sample captures from the login VIP", filter=FILTER, captures=[])
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for cap in CAPTURES:
            events, ok, log = record(cap, tmp)
            pkts, meta, isn = build_packets(events, cap["sport"])
            wrpcap(str(out / cap["file"]), pkts)
            frames = decode(list(zip(pkts, meta)), isn)
            data["captures"].append(dict(id=cap["id"], label=cap["label"], who=cap["who"], file=cap["file"],
                                         client=CLIENT_IP, server=SERVER_IP, works=ok, frames=frames))
            print("%-8s works=%s frames=%d" % (cap["id"], ok, len(frames)))
    (out / "s3.json").write_text(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
