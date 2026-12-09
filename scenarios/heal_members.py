#!/usr/bin/env python3
"""Clear any administrative "disabled" a participant left behind, on every object they can disable.

Nothing in the five scenarios disables an object except S2's standby transfer member, and break.sh
puts that back itself. But a participant exploring a ticket may well disable a pool member, a virtual
server or a GSLB pool member by hand: docs/answer-key.md even predicts that for S1 ("Disabling or
deleting member b"). Until this script existed nothing put those back, so the object stayed disabled
through "Roll back my changes", "Put on hold", End game and `game restart`, all of which reported
success. A disabled DC1 login GSLB pool member is the worst case: it keeps dc1_login_gpool offline,
so DNS answers with DC2 for good and the S3 and S4 checks pass without the ticket being fixed.

Run from the scenario reset scripts (see lib.sh heal_members). Objects it restores, on each host:
  * LTM pool members   session user-disabled   -> user-enabled
  * LTM virtual servers        disabled        -> enabled
  * GSLB (gtm) pool members    disabled        -> enabled

Hosts come from DC1_LTM, DC2_LTM (LTM objects) and DC1_DNS (GSLB objects).

A host or collection it cannot list is skipped with a note on stderr and is not an error: the local
tests run against a mock BIG-IP that only implements the handful of endpoints the scenarios use.
An object that is found disabled and will not come back IS an error (exit 1), so a reset can never
claim success while leaving the lab broken.
"""
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

SCHEME = os.environ.get("BIGIP_SCHEME", "https")
USER = os.environ.get("BIGIP_USER", "admin")
PASS = os.environ.get("BIGIP_PASS", "f5@dmin123")
# Kept short on purpose: a reset must stay quick even when a host is unreachable, and the first
# failure takes that host out (see unreachable below), so the worst case is one timeout per host.
TIMEOUT = float(os.environ.get("HEAL_TIMEOUT", "5"))

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

changed, failed = [], []
unreachable = set()   # a host whose first listing failed: do not keep paying its timeout


def ref(full_path):
    """/Common/DC1-LTM:/Common/vs_login -> ~Common~DC1-LTM:~Common~vs_login (how REST names objects)."""
    return full_path.replace("/Common/", "~Common~")


def call(host, path, body=None):
    url = "%s://%s/mgmt/tm/%s" % (SCHEME, host, path)
    req = urllib.request.Request(url, method="PATCH" if body else "GET")
    req.add_header("Authorization", "Basic " + base64.b64encode(
        ("%s:%s" % (USER, PASS)).encode()).decode())
    if body is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(body).encode()
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=CTX) as r:
        return json.loads(r.read().decode() or "{}")


def items(host, path):
    """The items of a REST collection, or None when it cannot be listed (host down, mock, no licence)."""
    if host in unreachable:
        return None
    try:
        return call(host, path).get("items", [])
    except Exception as e:
        # A connection-level failure means the host is not answering at all, so give up on it now
        # rather than paying the timeout again for every remaining collection.
        if isinstance(e, (urllib.error.URLError, OSError)) and not isinstance(e, urllib.error.HTTPError):
            unreachable.add(host)
            print("heal: %s is not answering (%s); skipping it" % (host, type(e).__name__), file=sys.stderr)
        else:
            print("heal: skipping %s on %s (%s)" % (path, host, type(e).__name__), file=sys.stderr)
        return None


def enable(host, path, body, label):
    try:
        call(host, path, body)
    except Exception as e:
        failed.append("%s on %s (%s)" % (label, host, e))
        return
    changed.append("%s on %s" % (label, host))


def heal_ltm(host):
    pools = items(host, "ltm/pool")
    if pools is not None:
        for pool in pools:
            members = items(host, "ltm/pool/%s/members" % ref(pool["fullPath"]))
            for m in members or []:
                if m.get("session") == "user-disabled":
                    enable(host, "ltm/pool/%s/members/%s" % (ref(pool["fullPath"]), ref(m["fullPath"])),
                           {"session": "user-enabled"},
                           "pool member %s in %s" % (m.get("name"), pool.get("name")))
    virtuals = items(host, "ltm/virtual")
    for v in virtuals or []:
        if v.get("disabled"):
            enable(host, "ltm/virtual/%s" % ref(v["fullPath"]), {"enabled": True},
                   "virtual server %s" % v.get("name"))


def heal_gtm(host):
    pools = items(host, "gtm/pool/a")
    if pools is None:
        return
    for pool in pools:
        members = items(host, "gtm/pool/a/%s/members" % ref(pool["fullPath"]))
        for m in members or []:
            if m.get("disabled"):
                enable(host, "gtm/pool/a/%s/members/%s" % (ref(pool["fullPath"]), ref(m["fullPath"])),
                       {"enabled": True},
                       "GSLB member %s in %s" % (m.get("name"), pool.get("name")))


def main():
    hosts = [os.environ.get(v) for v in ("DC1_LTM", "DC2_LTM", "DC1_DNS")]
    if not any(hosts):
        # Nothing to talk to: say so rather than exit 0 and look like a clean lab.
        sys.exit("heal: no BIG-IP hosts in the environment (DC1_LTM / DC2_LTM / DC1_DNS); nothing checked")
    for var in ("DC1_LTM", "DC2_LTM"):
        if os.environ.get(var):
            heal_ltm(os.environ[var])
    if os.environ.get("DC1_DNS"):
        heal_gtm(os.environ["DC1_DNS"])
    for line in changed:
        print("heal: re-enabled %s" % line)
    if failed:
        for line in failed:
            print("heal: COULD NOT re-enable %s" % line, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
