#!/usr/bin/env python3
"""Traffic generator and pass/fail judge for the scenario checks.

It prepares the backend, runs a steady stream of either HTTP requests (--url) or
DNS lookups (--dns-name), fires scheduled chaos events while it runs, then judges
the result from real behaviour (what customers would have seen), not config text.

HTTP example:
  harness.py --url https://10.1.10.111/login --prepare dc1-login:ok --settle 10 \
      --event 5:dc1-login-c:hung --duration 50 --clean-after 27

DNS example (models a customer's resolver, which keeps answers for their TTL):
  harness.py --dns-name login.bank.lab --dns-server 10.1.10.4 --expect-ip 10.1.10.121 \
      --dns-cache on --rate 5 --prepare dc1-login:ok --settle 10 \
      --event 5:dc1-login:down --duration 80 --clean-after 62

Pass rule: after --clean-after seconds there must be no failures, at least one success,
and (HTTP) every success from --expect-member if given, or (DNS) every answer equal to
--expect-ip. Exit code 0 = pass, 1 = fail. Prints one JSON line.
"""
import argparse
import json
import os
import ssl
import sys
import threading
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dnsclient  # noqa: E402


def chaos(api, target, mode):
    urllib.request.urlopen("%s/chaos/%s/%s" % (api, target, mode), timeout=5).read()


def one_request(url, ctx, timeout):
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=ctx) as resp:
            body = json.loads(resp.read().decode() or "{}")
            return resp.status == 200, body.get("member")
    except Exception:
        return False, None


def paced(start, total, rate):
    for i in range(total):
        wait = start + i / rate - time.time()
        if wait > 0:
            time.sleep(wait)
        yield i


def run_http(args, start):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    results, lock = [], threading.Lock()

    def job(t_sent):
        ok, member = one_request(args.url, ctx, args.timeout)
        with lock:
            results.append((t_sent, ok, member))

    pool = ThreadPoolExecutor(max_workers=64)
    for _ in paced(start, int(args.duration * args.rate), args.rate):
        pool.submit(job, time.time() - start)
    pool.shutdown(wait=True)
    return results


def run_dns(args, start):
    """Each record is (t, ok, answer). ok = the answer equals --expect-ip."""
    results, cache = [], None
    for _ in paced(start, int(args.duration * args.rate), args.rate):
        now = time.time()
        if args.dns_cache == "on" and cache and now < cache[1]:
            ips = cache[0]
        else:
            try:
                ips, ttl = dnsclient.query_a(args.dns_name, args.dns_server, args.dns_port, args.timeout)
            except Exception:
                ips, ttl = [], 0
            if args.dns_cache == "on" and ips and ttl > 0:
                cache = (ips, now + ttl)
        answer = ips[0] if ips else None
        results.append((now - start, answer == args.expect_ip, answer))
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--dns-name")
    ap.add_argument("--dns-server")
    ap.add_argument("--dns-port", type=int, default=53)
    ap.add_argument("--dns-cache", choices=("on", "off"), default="off")
    ap.add_argument("--expect-ip")
    ap.add_argument("--duration", type=float, default=50)
    ap.add_argument("--rate", type=float, default=10, help="requests or lookups per second")
    ap.add_argument("--timeout", type=float, default=2)
    ap.add_argument("--chaos-api", default="http://10.1.1.8:9000")
    ap.add_argument("--prepare", default="", help="target:mode,target:mode set before traffic")
    ap.add_argument("--settle", type=float, default=0, help="seconds to wait after prepare")
    ap.add_argument("--event", action="append", default=[], help="seconds:target:mode")
    ap.add_argument("--clean-after", type=float, default=None)
    ap.add_argument("--expect-member", default=None)
    ap.add_argument("--tx-value", type=float, default=120)
    args = ap.parse_args()
    if bool(args.url) == bool(args.dns_name):
        sys.exit("give exactly one of --url or --dns-name")
    if args.dns_name and not (args.dns_server and args.expect_ip):
        sys.exit("--dns-name needs --dns-server and --expect-ip")

    for item in filter(None, args.prepare.split(",")):
        target, mode = item.rsplit(":", 1)
        chaos(args.chaos_api, target, mode)
    time.sleep(args.settle)

    start = time.time()
    first_event = min([float(e.split(":", 2)[0]) for e in args.event] or [0.0])
    for ev in args.event:
        delay, target, mode = ev.split(":", 2)
        threading.Timer(float(delay), chaos, (args.chaos_api, target, mode)).start()

    results = run_dns(args, start) if args.dns_name else run_http(args, start)

    if args.dns_name:
        # a lookup that returns anything but the expected live address after the failure is a lost customer
        failed = [t for t, ok, _ in results if not ok and t >= first_event]
        correct = [t for t, ok, _ in results if ok and t >= first_event]
        out = {"total": len(results), "failed": len(failed),
               "first_correct_at": round(min(correct), 1) if correct else None}
    else:
        failed = [t for t, ok, _ in results if not ok]
        out = {"total": len(results), "failed": len(failed)}
    out["last_failure_at"] = round(max(failed), 1) if failed else None
    out["revenue_lost"] = round(len(failed) * args.tx_value, 2)

    passed, reason = True, "ok"
    if args.clean_after is not None:
        late = [(ok, extra) for t, ok, extra in results if t >= args.clean_after]
        late_failed = sum(1 for ok, _ in late if not ok)
        late_seen = Counter(x for ok, x in late if ok)
        out["failed_after_clean_after"] = late_failed
        out["seen_after_clean_after"] = dict(late_seen)
        if late_failed:
            passed, reason = False, "still failing after %.0fs" % args.clean_after
        elif not late_seen:
            passed, reason = False, "no successful answers after %.0fs" % args.clean_after
        elif args.expect_member and set(late_seen) != {args.expect_member}:
            passed, reason = False, "traffic not served by member %s" % args.expect_member
    out["pass"] = passed
    out["reason"] = reason
    print(json.dumps(out))
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
