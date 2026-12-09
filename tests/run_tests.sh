#!/bin/bash
# Test the S1/S2 scenario scripts against the local backend app and a mock LTM.
# Proves: broken state fails the check, reference fix passes it, reset restores health.
# Timings are shortened with environment overrides; the real defaults live in each check.sh.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

export APP_HOST=127.0.0.1
export CHAOS_API=http://127.0.0.1:9000
export DC1_LTM=127.0.0.1:18444
export DC2_LTM=127.0.0.1:18444   # the mock stands in for both LTMs, so reset's heal step stays local
export BIGIP_SCHEME=http
export DC1_LOGIN_URL=http://127.0.0.1:18443/login
export DC1_TRANSFER_URL=http://127.0.0.1:18080/transfer
export MOCK_MON_TIMEOUT=3
export SETTLE=4 EVENT_AT=3 DURATION=20 CLEAN_AFTER=10
# GSLB scenarios (S3, S4): the mock DNS server, a short TTL so the S4 check fits a short run
export DC1_DNS=127.0.0.1:18444 DNS_SERVER=127.0.0.1 DNS_PORT=15353 DC1_LOGIN_IP=10.1.1.111 DC2_LOGIN_IP=10.1.1.121
export GSLB_TTL=5

python3 app-host/bankapp.py >/tmp/bankapp.log 2>&1 &
APP_PID=$!
python3 tests/mock_ltm.py >/tmp/mock_ltm.log 2>&1 &
MOCK_PID=$!
trap 'kill $APP_PID $MOCK_PID 2>/dev/null' EXIT
sleep 2

fails=0
expect() {  # expect <label> <want-exit> <command...>
    local label="$1" want="$2"; shift 2
    local out rc
    out="$("$@" 2>&1)"; rc=$?
    if [ "$rc" -eq "$want" ]; then
        echo "PASS  $label (exit $rc)  $out"
    else
        echo "FAIL  $label (exit $rc, wanted $want)  $out"; fails=$((fails + 1))
    fi
}

# S3 and S4 use their own timings: S3 has no resolver cache, S4 needs TTL plus detection
run_scenario() {
    local s="$1"
    echo "=== $s ==="
    expect "$s reset"               0 "$ROOT/scenarios/$s/reset.sh"
    expect "$s break"               0 "$ROOT/scenarios/$s/break.sh"
    expect "$s check on broken lab" 1 "$ROOT/scenarios/$s/check.sh"
    expect "$s reference fix"       0 "$ROOT/scenarios/$s/fix.sh"
    expect "$s check after fix"     0 "$ROOT/scenarios/$s/check.sh"
    expect "$s reset again"         0 "$ROOT/scenarios/$s/reset.sh"
}

for s in s1 s2; do
    echo "=== $s ==="
    expect "$s reset"               0 "$ROOT/scenarios/$s/reset.sh"
    expect "$s break"               0 "$ROOT/scenarios/$s/break.sh"
    expect "$s check on broken lab" 1 "$ROOT/scenarios/$s/check.sh"
    expect "$s reference fix"       0 "$ROOT/scenarios/$s/fix.sh"
    expect "$s check after fix"     0 "$ROOT/scenarios/$s/check.sh"
    expect "$s reset again"         0 "$ROOT/scenarios/$s/reset.sh"
done

# S5: needs a TLS 1.3 probe; the real run uses OpenSSL 3.5+, the test uses a stand-in client
export DC1_LOGIN_HOST=127.0.0.1 DC1_LOGIN_PORT=18445 ROUNDS=3 OPENSSL="$ROOT/tests/fake_openssl.py"
run_scenario s5

DURATION=16 CLEAN_AFTER=10 run_scenario s3
DURATION=24 CLEAN_AFTER=14 run_scenario s4

# A participant may disable an object by hand while investigating (docs/answer-key.md predicts exactly
# that for S1), and every reset must put it back. Until scenarios/heal_members.py existed, a disabled
# object survived "Roll back my changes", "Put on hold", End game and `game restart`, all reporting
# success; a disabled DC1 login GSLB member kept dc1_login_gpool offline, so DNS answered with DC2 for
# good and the S3 and S4 checks passed without the ticket being fixed.
echo "=== reset heals objects a participant disabled by hand ==="
mock_patch() { curl -sS -o /dev/null -X PATCH -H 'Content-Type: application/json' -d "$2" "http://$DC1_LTM/mgmt/tm/$1"; }
M_MEMBER='ltm/pool/~Common~dc1_login_pool/members/~Common~10.1.20.8:8102'
M_VIRTUAL='ltm/virtual/~Common~vs_onlinebanking_login'
M_GMEMBER='gtm/pool/a/~Common~dc1_login_gpool/members/~Common~DC1-LTM:~Common~vs_onlinebanking_login'
mock_patch "$M_MEMBER"  '{"session":"user-disabled"}'
mock_patch "$M_VIRTUAL" '{"disabled":true}'
mock_patch "$M_GMEMBER" '{"disabled":true}'
"$ROOT/scenarios/s1/reset.sh" >/dev/null 2>&1

enabled_again() {  # enabled_again <label> <rest path> <python expression on d -> enabled|disabled>
    local got
    got="$(curl -sS "http://$DC1_LTM/mgmt/tm/$2" | python3 -c "import sys,json;d=json.load(sys.stdin);print($3)")"
    if [ "$got" = enabled ]; then
        echo "PASS  reset re-enabled the $1"
    else
        echo "FAIL  the $1 is still disabled after reset"; fails=$((fails + 1))
    fi
}
enabled_again "LTM pool member"   "$M_MEMBER"  '"enabled" if d.get("session") != "user-disabled" else "disabled"'
enabled_again "LTM virtual server" "$M_VIRTUAL" '"enabled" if not d.get("disabled") else "disabled"'
enabled_again "GSLB pool member"  "$M_GMEMBER" '"enabled" if not d.get("disabled") else "disabled"'

echo
if [ "$fails" -eq 0 ]; then echo "ALL TESTS PASSED"; else echo "$fails TEST(S) FAILED"; fi
exit "$fails"
