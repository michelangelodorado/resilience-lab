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

echo
if [ "$fails" -eq 0 ]; then echo "ALL TESTS PASSED"; else echo "$fails TEST(S) FAILED"; fi
exit "$fails"
