#!/bin/bash
# Creates the f9f.internal zone on a BIG-IP DNS device: the master zone in ZoneRunner (BIND), plus a
# DNS Express zone that pulls it from the local BIND, because the lab listener profile (dns_lab_fwd) has
# use-local-bind off and answers from DNS Express, not from BIND directly.
#
# Run as root on BOTH dns devices (dc1-dns and dc2-dns) so either listener gives the same answer:
#   ./f9f-internal.sh
# Safe to re-run: it rewrites the zone file with a new serial and reloads BIND.
#
# Records (management addresses):
#   servicedesk  127.0.0.1   (the Service Desk page runs on each client, on loopback)
#   dc1-dns 10.1.1.4   dc2-dns 10.1.1.5   dc1-ltm 10.1.1.6   dc2-ltm 10.1.1.7
#
# It copies the existing f9f.com zone clause in named.conf (same view and options; the new clause is put
# right after it) and the zone file naming and ownership.
# A backup of named.conf is kept in /var/tmp before any change.
#
# Overrides: ZONE, REF_ZONE, NAMED_CONF, NAMED_ROOT, NAMEDB_DIR, NO_RELOAD=1, NO_DNSEXPRESS=1, SKIP_CONFCHECK=1
set -euo pipefail

ZONE="${ZONE:-f9f.internal}"
REF_ZONE="${REF_ZONE:-f9f.com}"
NAMED_CONF="${NAMED_CONF:-/var/named/config/named.conf}"
NAMED_ROOT="${NAMED_ROOT:-/var/named}"       # /config/namedb inside named is /var/named/config/namedb on disk
DNS1="${DNS1:-10.1.1.4}"; DNS2="${DNS2:-10.1.1.5}"; LTM1="${LTM1:-10.1.1.6}"; LTM2="${LTM2:-10.1.1.7}"
PLAN="$(mktemp)"; NEWCONF="$(mktemp)"

[ "$(id -u)" -eq 0 ] || { echo "Run as root."; exit 1; }
[ -f "$NAMED_CONF" ] || { echo "$NAMED_CONF not found. Is ZoneRunner/BIND in use on this device?"; exit 1; }

echo "== Reading the reference zone \"$REF_ZONE\" from $NAMED_CONF"
python3 - "$NAMED_CONF" "$ZONE" "$REF_ZONE" "$NEWCONF" > "$PLAN" <<'PY'
import re, sys
conf, zone, ref, newconf = sys.argv[1:5]
text = open(conf).read()
m = re.search(r'^[ \t]*zone\s+"(%s\.?)"[^{]*\{' % re.escape(ref), text, re.M)
if not m:
    sys.exit("ERR: no zone clause for %s in %s. Set REF_ZONE=<an existing zone> or create one in ZoneRunner first." % (ref, conf))
refname = m.group(1)                                   # e.g. f9f.com. (ZoneRunner writes a trailing dot)
newname = zone + ("." if refname.endswith(".") else "")
depth, i = 0, m.end() - 1
while True:                                            # closing brace of the clause
    if text[i] == "{": depth += 1
    elif text[i] == "}":
        depth -= 1
        if depth == 0: break
    i += 1
end = text.index(";", i) + 1
clause = text[m.start():end]
fm = re.search(r'file\s+"([^"]+)"', clause)
if not fm:
    sys.exit("ERR: the %s clause has no file entry." % refname)
reffile = fm.group(1)
newfile = reffile.replace(refname.rstrip("."), zone)
if newfile == reffile:
    sys.exit("ERR: cannot derive a file name for %s from %s." % (zone, reffile))
newclause = clause.replace('"%s"' % refname, '"%s"' % newname).replace('"%s"' % reffile, '"%s"' % newfile)
exists = re.search(r'^[ \t]*zone\s+"%s\.?"' % re.escape(zone), text, re.M) is not None
dm = re.search(r'^[ \t]*directory\s+"([^"]+)"', text, re.M)
print("REFFILE='%s'\nNEWFILE='%s'\nEXISTS=%s\nCONFDIR='%s'" % (reffile, newfile, "1" if exists else "0", dm.group(1) if dm else ""))
if not exists:
    open(newconf, "w").write(text[:end] + "\n\n" + newclause + text[end:])
PY
# shellcheck disable=SC1090
. "$PLAN"

# Where do the zone files live on disk? A relative file name is relative to named's directory option.
real() { case "$1" in /*) if [ -e "$1" ]; then echo "$1"; else echo "$NAMED_ROOT$1"; fi;; *) echo "$2/$1";; esac; }
if [ -n "${NAMEDB_DIR:-}" ]; then DIR="$NAMEDB_DIR"
elif [ -n "$CONFDIR" ]; then DIR="$(real "$CONFDIR" "$NAMED_ROOT")"
else DIR="$NAMED_ROOT/config/namedb"; fi
REF_PATH="$(real "$REFFILE" "$DIR")"; NEW_PATH="$(real "$NEWFILE" "$DIR")"
echo "Reference zone file: $REF_PATH$([ -e "$REF_PATH" ] || echo ' (not found)')"
echo "New zone file:       $NEW_PATH"

SERIAL="$(date +%Y%m%d%H)"
echo "== Writing the zone file"
mkdir -p "$(dirname "$NEW_PATH")"
cat > "$NEW_PATH.tmp" <<ZONEFILE
\$TTL 300
@        IN SOA dc1-dns.$ZONE. hostmaster.$ZONE. ( $SERIAL 3600 600 86400 300 )
         IN NS  dc1-dns.$ZONE.
         IN NS  dc2-dns.$ZONE.
dc1-dns  IN A   $DNS1
dc2-dns  IN A   $DNS2
dc1-ltm  IN A   $LTM1
dc2-ltm  IN A   $LTM2
servicedesk IN A 127.0.0.1
ZONEFILE
if [ -e "$REF_PATH" ]; then
    chown --reference="$REF_PATH" "$NEW_PATH.tmp" 2>/dev/null || true
    chmod --reference="$REF_PATH" "$NEW_PATH.tmp" 2>/dev/null || true
fi
if command -v named-checkzone >/dev/null 2>&1; then
    named-checkzone "$ZONE" "$NEW_PATH.tmp" || { rm -f "$NEW_PATH.tmp"; echo "Zone file check failed, nothing changed."; exit 1; }
else
    echo "NOTE: named-checkzone not found, zone file not syntax-checked."
fi
mv "$NEW_PATH.tmp" "$NEW_PATH"

if [ "$EXISTS" = 0 ]; then
    echo "== Adding the zone to $NAMED_CONF"
    BAK="/var/tmp/named.conf.bak.$(date +%Y%m%d%H%M%S)"
    cp -p "$NAMED_CONF" "$BAK"; echo "Backup: $BAK"
    cp "$NEWCONF" "$NAMED_CONF.new"
    chown --reference="$NAMED_CONF" "$NAMED_CONF.new" 2>/dev/null || true
    chmod --reference="$NAMED_CONF" "$NAMED_CONF.new" 2>/dev/null || true
    mv "$NAMED_CONF.new" "$NAMED_CONF"
    # named.conf refers to paths inside named's own root (/config/namedb is /var/named/config/namedb on disk),
    # so check it with that root, like named itself does. SKIP_CONFCHECK=1 skips the check.
    confcheck() {
        # 1) with named's own root, like named itself; 2) on a copy whose directory option points at the real
        # folder (for roots where the chroot check cannot resolve it).
        case "$NAMED_CONF" in
            "$NAMED_ROOT"/*) named-checkconf -t "$NAMED_ROOT" "${NAMED_CONF#"$NAMED_ROOT"}" 2>/dev/null && return 0;;
        esac
        local tmp; tmp="$(mktemp)"
        sed -E "s#^([[:space:]]*directory[[:space:]]+)\"[^\"]*\"#\1\"$DIR\"#" "$NAMED_CONF" > "$tmp"
        named-checkconf "$tmp"; local rc=$?
        rm -f "$tmp"; return $rc
    }
    if [ "${SKIP_CONFCHECK:-0}" != 1 ] && command -v named-checkconf >/dev/null 2>&1 && ! confcheck 2>"$PLAN.err"; then
        cp -p "$BAK" "$NAMED_CONF"; echo "named.conf check failed, restored the backup:"; cat "$PLAN.err"; exit 1
    fi
else
    echo "Zone $ZONE is already in named.conf; only the zone file was refreshed."
fi

if [ "${NO_RELOAD:-0}" = 1 ]; then
    echo "NO_RELOAD=1: not reloading BIND."
else
    echo "== Reloading BIND"
    if command -v rndc >/dev/null 2>&1 && rndc reload >/dev/null 2>&1; then
        echo "rndc reload done."
    else
        echo "rndc reload not available, restarting named."
        tmsh restart sys service named
    fi
    sleep 2
fi

# The lab listener profile answers from DNS Express (use-local-bind no), so DNS Express must hold the zone.
# DNS Express pulls it from the local BIND (127.0.0.1:53) by zone transfer: a nameserver object that points at
# the local BIND, and a DNS zone that uses it as dns-express-server.
if [ "${NO_DNSEXPRESS:-0}" = 1 ] || ! command -v tmsh >/dev/null 2>&1; then
    echo "DNS Express step skipped."
elif tmsh list ltm dns zone "$ZONE" >/dev/null 2>&1; then
    echo "DNS Express zone $ZONE already exists."
else
    echo "== DNS Express: pull $ZONE from the local BIND"
    NS="$(tmsh list ltm dns nameserver one-line 2>/dev/null | awk '/address 127\.0\.0\.1/ {print $4; exit}')"
    if [ -z "$NS" ]; then
        NS=local_bind
        tmsh create ltm dns nameserver "$NS" address 127.0.0.1 port 53
        echo "Created nameserver object $NS (127.0.0.1:53)."
    else
        echo "Using existing nameserver object $NS (127.0.0.1)."
    fi
    if tmsh create ltm dns zone "$ZONE" dns-express-server "$NS" dns-express-enabled yes \
            dns-express-allow-notify add { 127.0.0.1 } dns-express-notify-tsig-verify no; then
        tmsh save sys config >/dev/null
        echo "DNS Express zone created; waiting for the first zone transfer."
        sleep 5
        grep -i "$ZONE" /var/log/ltm 2>/dev/null | grep -iE "zxfrd|transfer" | tail -3 || true
    else
        echo "WARNING: could not create the DNS Express zone. In the GUI: DNS > Delivery > Zones > Zones > Create,"
        echo "         name $ZONE, DNS Express server = a nameserver object for 127.0.0.1 port 53."
    fi
fi

echo "== Check: the local BIND on this device"
if command -v dig >/dev/null 2>&1; then
    for n in dc1-dns dc2-dns dc1-ltm dc2-ltm servicedesk; do
        printf '%-12s %s\n' "$n" "$(dig +short +time=2 +tries=1 "$n.$ZONE" @127.0.0.1)"
    done
fi
echo "The DNS listener itself cannot be queried from this shell (the BIG-IP does not reach its own listener address)."
echo "Test it from the client:  dig +short dc1-ltm.$ZONE @10.1.10.4   and   @10.1.10.5"
echo "Done. Run this script on the other DNS device too."
