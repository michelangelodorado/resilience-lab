#!/usr/bin/env python3
"""Minimal DNS A-record client (standard library only), so the checks do not depend on `dig`.

query_a(name, server, port) -> (list of IPv4 strings, ttl of the answer)
"""
import random
import socket
import struct


def build_query(name):
    qid = random.randrange(0, 65536)
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.strip(".").split("."))
    return qid, header + labels + b"\x00" + struct.pack(">HH", 1, 1)


def _skip_name(buf, off):
    while True:
        length = buf[off]
        if length == 0:
            return off + 1
        if length & 0xC0 == 0xC0:
            return off + 2
        off += 1 + length


def query_a(name, server, port=53, timeout=2.0):
    qid, packet = build_query(name)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(packet, (server, port))
        data, _ = sock.recvfrom(4096)
    finally:
        sock.close()
    rid, flags, qdcount, ancount, _, _ = struct.unpack(">HHHHHH", data[:12])
    if rid != qid:
        raise ValueError("DNS id mismatch")
    if flags & 0x000F:                      # non-zero rcode (SERVFAIL, NXDOMAIN, ...)
        return [], 0
    off = 12
    for _ in range(qdcount):
        off = _skip_name(data, off) + 4
    ips, ttl = [], None
    for _ in range(ancount):
        off = _skip_name(data, off)
        rtype, _, rttl, rdlen = struct.unpack(">HHIH", data[off:off + 10])
        off += 10
        if rtype == 1 and rdlen == 4:
            ips.append(socket.inet_ntoa(data[off:off + 4]))
            ttl = rttl if ttl is None else min(ttl, rttl)
        off += rdlen
    return ips, (ttl or 0)
