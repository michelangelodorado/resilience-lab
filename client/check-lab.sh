#!/bin/bash
# check-lab.sh: checks that the whole environment is built correctly. Run it on the client VM.
#
#   check-lab.sh            read-only checks (about 1 minute): reachability, backend, BIG-IP versions,
#                           LTM and DNS configuration, the customer data path, DNS answers, TLS clients
#   check-lab.sh --full     the above, plus every scenario cycle: break, check (must fail), fix,
#                           check (must pass). Changes BIG-IP config for a while (about 20 minutes) and
#                           leaves everything healthy at the end
#   check-lab.sh --only N   the cycle for scenario N only (1 to 5), after the read-only checks
#
# Output: a PASS / WARN / FAIL line per check, then a short report that is also saved to
# /tmp/check-lab-report.txt. The full detail (REST output and so on) goes to /tmp/check-lab.log.
# Paste the report back when something fails.
#
# Settings come from the environment (the same variables as the scenario scripts, see scenarios/lib.sh):
# BIGIP_USER, BIGIP_PASS, APP_HOST, DC1_LTM, DC1_DNS, OPENSSL, GAME_SCORE_URL and so on.

MODE=readonly; ONLY=""
case "$1" in
    --full) MODE=full ;;
    --only) MODE=only; ONLY="$2"; case "$ONLY" in [1-5]) ;; *) echo "usage: check-lab.sh [--full | --only 1..5]"; exit 2 ;; esac ;;
    "") ;;
    *) echo "usage: check-lab.sh [--full | --only 1..5]"; exit 2 ;;
esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for d in "$HERE" "$HERE/.." /opt/resilience-lab; do
    [ -f "$d/scenarios/lib.sh" ] && ROOT="$(cd "$d" && pwd)" && break
done
[ -n "$ROOT" ] || { echo "Cannot find the scenarios folder. Run this from the package or from /opt/resilience-lab."; exit 2; }
. "$ROOT/scenarios/lib.sh"
[ -f /etc/profile.d/resilience-lab.sh ] && . /etc/profile.d/resilience-lab.sh 2>/dev/null
. "$ROOT/scenarios/lib.sh"

: "${DC2_LTM:=10.1.1.7}" "${DC2_DNS:=10.1.1.5}" "${DNS2_SERVER:=10.1.10.5}"
: "${DC2_LOGIN_URL:=https://10.1.10.121/login}" "${DC2_TRANSFER_URL:=http://10.1.10.122/transfer}"
: "${OPENSSL:=/opt/ossl35/bin/openssl}"
: "${MIN_VERSION:=17.5.1}"
LOG=/tmp/check-lab.log; REPORT=/tmp/check-lab-report.txt
: > "$LOG"; : > "$REPORT"
PASSES=0; WARNS=0; FAILS=0
if [ -t 1 ]; then G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; B=$'\e[1m'; N=$'\e[0m'; else G=; Y=; R=; B=; N=; fi

say()  { echo "$*" | tee -a "$REPORT"; }
head_() { echo; echo "${B}== $*${N}"; { echo; echo "== $*"; } >> "$REPORT"; }
pass() { PASSES=$((PASSES+1)); echo "  ${G}PASS${N}  $1"; echo "  PASS  $1" >> "$REPORT"; }
warn() { WARNS=$((WARNS+1));   echo "  ${Y}WARN${N}  $1"; echo "  WARN  $1" >> "$REPORT"; [ -n "$2" ] && { echo "        $2"; echo "        $2" >> "$REPORT"; }; }
fail() { FAILS=$((FAILS+1));   echo "  ${R}FAIL${N}  $1"; echo "  FAIL  $1" >> "$REPORT"; [ -n "$2" ] && { echo "        $2"; echo "        $2" >> "$REPORT"; }; }
log()  { echo "--- $*" >> "$LOG"; }

# rest_get <host> <path under /mgmt/tm/>  -> body on stdout, HTTP status in $CODE
rest_get() {
    local out
    out="$(curl -sk -m 20 -u "$BIGIP_USER:$BIGIP_PASS" -w '\n%{http_code}' "$BIGIP_SCHEME://$1/mgmt/tm/$2" 2>>"$LOG")"
    CODE="${out##*$'\n'}"; BODY="${out%$'\n'*}"
    log "GET $1 $2 -> $CODE"; echo "$BODY" >> "$LOG"
}
# py <python code>: JSON in $BODY is available as variable j
py() { BODY="$BODY" python3 -c "
import json, os, sys
try:
    j = json.loads(os.environ['BODY'])
except Exception:
    j = None
$1
" 2>>"$LOG"; }

tcp_ok() { timeout 4 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; }

echo "${B}Lab check${N} ($MODE) from $(hostname), $(date '+%Y-%m-%d %H:%M')"
{ echo "Lab check ($MODE) from $(hostname), $(date '+%Y-%m-%d %H:%M')"; } >> "$REPORT"

# ---------------------------------------------------------------- 1. reachability
head_ "1. Reachability (management network)"
for dev in "dc1-dns $DC1_DNS" "dc2-dns $DC2_DNS" "dc1-ltm $DC1_LTM" "dc2-ltm $DC2_LTM"; do
    set -- $dev
    if tcp_ok "$2" 443; then pass "$1 ($2) answers on 443"; else fail "$1 ($2) does not answer on 443" "Check the address, that the VE is up, and the management route."; fi
done
if tcp_ok "$APP_HOST" 9000; then pass "app-host control API ($APP_HOST:9000) answers"; else fail "app-host control API ($APP_HOST:9000) does not answer" "On the app-host: docker ps, then ./run-container.sh in app-host/."; fi

# ---------------------------------------------------------------- 2. backend
head_ "2. Backend members"
BODY="$(curl -s -m 10 "$CHAOS_API/status" 2>>"$LOG")"; log "backend status"; echo "$BODY" >> "$LOG"
res="$(py "
if not isinstance(j, list): print('ERR'); sys.exit()
ok = [m for m in j if m.get('mode') == 'ok']
print('%d/%d ok' % (len(ok), len(j)) + ('' if len(ok) == len(j) else ' (not ok: ' + ', '.join(m['id'] + '=' + m['mode'] for m in j if m.get('mode') != 'ok') + ')'))
")"
case "$res" in
    "12/12 ok") pass "all 12 backend members are ok" ;;
    ERR|"") fail "no usable answer from $CHAOS_API/status" ;;
    *) fail "backend members: $res" "Reset with: curl $CHAOS_API/reset" ;;
esac

# ---------------------------------------------------------------- 3. BIG-IP login and version
head_ "3. BIG-IP REST access and version (need $MIN_VERSION or later)"
verok() { python3 -c "
import os, sys
v = [int(x) for x in sys.argv[1].split('.')[:3] if x.isdigit()]
m = [int(x) for x in sys.argv[2].split('.')]
sys.exit(0 if v >= m else 1)" "$1" "$2"; }
for dev in "dc1-dns $DC1_DNS" "dc2-dns $DC2_DNS" "dc1-ltm $DC1_LTM" "dc2-ltm $DC2_LTM"; do
    set -- $dev
    rest_get "$2" "../tm/sys/version"
    if [ "$CODE" = "401" ]; then fail "$1: REST login refused (401)" "Set BIGIP_PASS (see /etc/profile.d/resilience-lab.sh)."; continue; fi
    ver="$(py "
try:
    e = j['entries']['https://localhost/mgmt/tm/sys/version/0']['nestedStats']['entries']
    print(e['Version']['description'])
except Exception:
    print('')
")"
    if [ -z "$ver" ]; then fail "$1: no version from REST (HTTP $CODE)"; continue; fi
    if verok "$ver" "$MIN_VERSION"; then pass "$1: BIG-IP $ver"; else warn "$1: BIG-IP $ver is older than $MIN_VERSION" "Post-quantum (scenario 3) needs $MIN_VERSION or later."; fi
    case "$1" in *-ltm) verok "$ver" "21.0.0" || warn "$1: BIG-IP $ver has bug 2064505 (fixed in 21.0.0)" "With the hybrid group first, TLS 1.2 clients fail with wrong curve, so scenario 3 cannot be fully healthy here. Use BIG-IP 21.0 or later for the LTMs.";; esac
done

# ---------------------------------------------------------------- 4. LTM config
head_ "4. LTM configuration"
for n in 1 2; do
    if [ $n = 1 ]; then H=$DC1_LTM; else H=$DC2_LTM; fi
    for svc in login transfer; do
        rest_get "$H" "ltm/pool/~Common~dc${n}_${svc}_pool?expandSubcollections=true"
        if [ "$CODE" != "200" ]; then fail "dc$n-ltm: pool dc${n}_${svc}_pool not found (HTTP $CODE)" "Re-run bigip/apply.sh dc$n-ltm and check the errors."; continue; fi
        info="$(py "
m = j.get('membersReference', {}).get('items', [])
print('%d|%s|%s|%s' % (len(m), j.get('monitor', ''), j.get('minActiveMembers', ''), ','.join(sorted(x.get('name', '') for x in m))))
")"
        cnt="${info%%|*}"; rest_="${info#*|}"; mon="${rest_%%|*}"; rest_="${rest_#*|}"; minact="${rest_%%|*}"
        if [ "$cnt" = 3 ]; then pass "dc$n-ltm: dc${n}_${svc}_pool has 3 members (monitor: ${mon:-none}, min-active: ${minact:-0})"; else fail "dc$n-ltm: dc${n}_${svc}_pool has ${cnt:-?} members, expected 3"; fi
    done
    rest_get "$H" "ltm/pool/~Common~dc${n}_login_pool/members/stats"
    av="$(py "
e = (j or {}).get('entries', {})
up = sum(1 for v in e.values() if v['nestedStats']['entries'].get('status.availabilityState', {}).get('description') == 'available')
print('%d/%d' % (up, len(e)))
")"
    [ "$av" = "3/3" ] && pass "dc$n-ltm: all 3 login members are available (monitor works)" || warn "dc$n-ltm: login members available: ${av:-?}" "Expected 3/3 on a healthy environment. Check the member addresses (10.1.20.8) and the monitor."
    rest_get "$H" "ltm/virtual?\$select=name,destination,pool,profilesReference&expandSubcollections=true"
    vs="$(py "
for v in (j or {}).get('items', []):
    print(v.get('name'), v.get('destination', '').split('/')[-1], v.get('pool', '').split('/')[-1])
")"
    echo "$vs" | grep -q ":443" && echo "$vs" | grep -q ":80" && pass "dc$n-ltm: virtual servers: $(echo "$vs" | tr '\n' ';')" || fail "dc$n-ltm: expected a :443 and a :80 virtual server" "$(echo "$vs" | tr '\n' ';')"
    for rule in bank_pqc_tls13_rule bank_pqc_tls12_rule; do
        rest_get "$H" "ltm/cipher/rule/~Common~$rule"
        if [ "$CODE" = "200" ]; then
            dh="$(py "print(j.get('dhGroups', 'MISSING'))")"
            if [ "$dh" = "MISSING" ]; then fail "dc$n-ltm: cipher rule $rule has no dhGroups property" "The S3 scripts patch dhGroups. Property names seen: $(py "print(','.join(sorted(j)))")"; else pass "dc$n-ltm: cipher rule $rule dhGroups = $dh"; fi
        else warn "dc$n-ltm: cipher rule $rule not found (HTTP $CODE)" "Needed for scenario 3. Re-apply the BIG-IP config (see the setup guide)."; fi
    done
    rest_get "$H" "ltm/cipher/group/~Common~bank_pqc_group"
    if [ "$CODE" = "200" ]; then
        al="$(py "print(','.join(sorted(a.get('name', '') for a in (j or {}).get('allow', []))))")"
        [ "$al" = "bank_pqc_tls12_rule,bank_pqc_tls13_rule" ] && pass "dc$n-ltm: cipher group bank_pqc_group allows both rules" || warn "dc$n-ltm: cipher group bank_pqc_group allows: ${al:-nothing}" "Healthy state has bank_pqc_tls13_rule and bank_pqc_tls12_rule."
    else warn "dc$n-ltm: cipher group bank_pqc_group not found (HTTP $CODE)"; fi
done

# ---------------------------------------------------------------- 5. DNS config
head_ "5. DNS (GTM) configuration and sync"
for n in 1 2; do
    if [ $n = 1 ]; then H=$DC1_DNS; else H=$DC2_DNS; fi
    rest_get "$H" "gtm/wideip/a?expandSubcollections=true"
    wi="$(py "
for w in (j or {}).get('items', []):
    print(w.get('name') + '=' + '+'.join(p.get('name', '') for p in w.get('poolsReference', {}).get('items', [])) if 'poolsReference' in w else w.get('name') + '=' + '+'.join(p.get('name', '') for p in w.get('pools', [])))
")"
    for name in login.f9f.com transfer.f9f.com; do
        line="$(echo "$wi" | grep "^$name=")"
        if [ -z "$line" ]; then fail "dc$n-dns: wide IP $name missing" "On dc2-dns this usually means the GTM sync group has not synced: run gtm_add on dc2-dns."; else pass "dc$n-dns: wide IP ${line}"; fi
    done
    rest_get "$H" "gtm/server/stats"
    sv="$(py "
e = (j or {}).get('entries', {})
print(','.join('%s:%s' % (k.split('/')[-2].replace('~Common~', ''), v['nestedStats']['entries'].get('status.availabilityState', {}).get('description', '?')) for k, v in sorted(e.items())))
")"
    total="$(echo "$sv" | tr ',' '\n' | grep -c .)"; up="$(echo "$sv" | tr ',' '\n' | grep -c ':available')"
    if [ "$total" -ge 4 ] && [ "$up" = "$total" ]; then pass "dc$n-dns: $up/$total GTM servers available ($sv)"; else fail "dc$n-dns: GTM servers: ${sv:-none}" "Expect 4 servers all available. If unavailable, iQuery trust is missing: bigip_add on the DNS device for each LTM."; fi
    rest_get "$H" "gtm/pool/a"
    ttl="$(py "print(','.join('%s=%s' % (p.get('name'), p.get('ttl')) for p in (j or {}).get('items', [])))")"
    [ -n "$ttl" ] && pass "dc$n-dns: GTM pool TTLs: $ttl" || warn "dc$n-dns: no GTM pools returned"
done

# ---------------------------------------------------------------- 6. data path
head_ "6. Customer data path (through the VIPs)"
vipcheck() {  # name url
    local ok=0 i code
    for i in 1 2 3 4 5 6; do
        code="$(curl -sk -m 8 -o /dev/null -w '%{http_code}' "$2" 2>>"$LOG")"; [ "$code" = 200 ] && ok=$((ok+1))
    done
    if [ $ok = 6 ]; then pass "$1: 6/6 requests succeeded"; elif [ $ok = 0 ]; then fail "$1: 0/6 requests succeeded ($2)" "Check the VIP address, the pool members and SNAT on that LTM."; else warn "$1: $ok/6 requests succeeded ($2)" "Some members may be failing."; fi
}
vipcheck "DC1 login VIP"    "$DC1_LOGIN_URL"
vipcheck "DC1 transfer VIP" "$DC1_TRANSFER_URL"
vipcheck "DC2 login VIP"    "$DC2_LOGIN_URL"
vipcheck "DC2 transfer VIP" "$DC2_TRANSFER_URL"
for n in 1 2; do   # optional HTTPS on the transfer VIPs (bigip/transfer-https.sh); a warning only
    ip=10.1.10.1${n}2
    code="$(curl -sk -m 8 -o /dev/null -w '%{http_code}' "https://$ip/transfer" 2>>"$LOG")"
    [ "$code" = 200 ] && pass "DC$n transfer HTTPS VIP ($ip:443) answers" || warn "DC$n transfer HTTPS VIP ($ip:443): HTTP $code" "Optional (padlock on the transfer page). Run bigip/transfer-https.sh on dc$n-ltm, or ignore."
done

head_ "7. DNS answers from both listeners"
dnsq() {  # server name
    python3 -c "
import os, sys
sys.path.insert(0, '$ROOT/scenarios')
import dnsclient
try:
    ips, ttl = dnsclient.query_a(sys.argv[2], sys.argv[1], int(os.environ.get('DNS_PORT', '53')))
    print(','.join(ips) + ' (TTL %s)' % ttl if ips else 'no answer')
except Exception as e:
    print('error: %s' % type(e).__name__)
" "$1" "$2" 2>>"$LOG"
}
for pair in "$DNS_SERVER dc1-dns" "$DNS2_SERVER dc2-dns"; do
    set -- $pair
    for name in login.f9f.com transfer.f9f.com; do
        a="$(dnsq "$1" "$name")"; log "dns $1 $name -> $a"
        case "$a" in
            *10.1.10.111*|*10.1.10.112*) pass "$2 ($1): $name -> $a" ;;
            "no answer"|error*|"") fail "$2 ($1): $name -> ${a:-no answer}" "Check the listener address, the wide IP, and that the DNS device is licensed for GTM." ;;
            *) warn "$2 ($1): $name -> $a" "Expected the DC1 VIP first (global availability). Check the wide IP pool order." ;;
        esac
    done
done

head_ "8. TLS clients (scenario 3 probe on the healthy environment)"
if [ -x "$OPENSSL" ] && "$OPENSSL" list -kem-algorithms 2>/dev/null | grep -qi mlkem; then
    out="$(OPENSSL="$OPENSSL" ROUNDS=2 python3 "$ROOT/scenarios/pqc_probe.py" --host "${DC1_LOGIN_HOST:-10.1.10.111}" --port "${DC1_LOGIN_PORT:-443}" 2>>"$LOG")"; rc=$?
    log "pqc probe: $out"
    if [ $rc = 0 ]; then pass "mobile app and current browsers get post-quantum; older TLS 1.3 and TLS 1.2 clients connect: $(echo "$out" | head -c 160)"; else fail "TLS probe failed on the healthy environment" "$(echo "$out" | head -c 300)"; fi
else
    warn "OpenSSL 3.5 with ML-KEM not found at $OPENSSL" "Run client/setup-client.sh, or set OPENSSL=/path/to/openssl."
fi

head_ "9. Game, browser and leaderboard"
if command -v google-chrome >/dev/null 2>&1 || command -v chromium-browser >/dev/null 2>&1 || command -v firefox >/dev/null 2>&1; then
    pass "a web browser is installed (participants test scenario 3 in the browser)"
else warn "no web browser found on the client" "Install a current Chrome (131 or later) so participants can see post-quantum key exchange in DevTools."; fi
if command -v game >/dev/null 2>&1 && game list >/dev/null 2>&1; then pass "game CLI works"; else warn "game CLI not available or failed" "Run client/setup-client.sh."; fi
if [ -n "$GAME_SCORE_URL" ]; then
    code="$(curl -s -m 8 -o /dev/null -w '%{http_code}' "$GAME_SCORE_URL/leaderboard.json" 2>>"$LOG")"
    [ "$code" = 200 ] && pass "leaderboard reachable at $GAME_SCORE_URL" || warn "leaderboard not reachable at $GAME_SCORE_URL (HTTP $code)" "Start game/scoreboard.py on the scoreboard host and check GAME_SCORE_URL."
else warn "GAME_SCORE_URL is not set" "Scores will stay local. Set it in /etc/profile.d/resilience-lab.sh."; fi

# ---------------------------------------------------------------- scenario cycles
cycle() {  # n
    local n=$1 d="$ROOT/scenarios/s$1" rc
    echo "  ... S$n: break"; bash "$d/break.sh" >>"$LOG" 2>&1 || { fail "S$n: break.sh failed" "See $LOG. Usually a REST property or object name that differs on this version."; bash "$d/reset.sh" >>"$LOG" 2>&1; return; }
    sleep 3
    echo "  ... S$n: check on the broken environment (takes one to two minutes)"
    out="$(bash "$d/check.sh" 2>>"$LOG")"; rc=$?; log "S$n check (broken): rc=$rc"; echo "$out" >> "$LOG"
    [ $rc -ne 0 ] && pass "S$n: the check fails while it is broken (as it should)" || fail "S$n: the check PASSED on the broken environment" "The break did not take effect, or the check is too weak. $(echo "$out" | tail -2 | tr '\n' ' ')"
    echo "  ... S$n: apply the reference fix"; bash "$d/fix.sh" >>"$LOG" 2>&1 || { fail "S$n: fix.sh failed" "See $LOG."; }
    sleep 3
    echo "  ... S$n: check again"
    out="$(bash "$d/check.sh" 2>>"$LOG")"; rc=$?; log "S$n check (fixed): rc=$rc"; echo "$out" >> "$LOG"
    [ $rc -eq 0 ] && pass "S$n: the check passes after the reference fix" || fail "S$n: the check FAILS after the reference fix" "$(echo "$out" | tail -3 | tr '\n' ' ')"
}
if [ $MODE = full ]; then
    head_ "10. Scenario cycles S1 to S5 (about 20 minutes)"
    for n in 1 2 3 4 5; do cycle $n; done
elif [ $MODE = only ]; then
    head_ "10. Scenario cycle S$ONLY"; cycle "$ONLY"
fi
if [ $MODE != readonly ]; then
    chaos_reset >>"$LOG" 2>&1
    for n in 1 2 3 4 5; do bash "$ROOT/scenarios/s$n/fix.sh" >>"$LOG" 2>&1; done
    echo "  (environment put back to healthy)"
fi

# ---------------------------------------------------------------- summary
echo
{ echo; } >> "$REPORT"
say "${B}Result: $PASSES passed, $WARNS warnings, $FAILS failed${N}"
if [ $FAILS -eq 0 ] && [ $WARNS -eq 0 ]; then say "All good."; elif [ $FAILS -eq 0 ]; then say "No failures. Review the warnings above."; else say "Fix the FAIL lines first; the later ones often follow from the earlier ones."; fi
echo
echo "Report saved to $REPORT (paste this back if anything failed). Full detail: $LOG"
[ $FAILS -eq 0 ]
