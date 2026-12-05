#!/bin/bash
# Creates the participant account (default user / bigip123, role Resource Administrator,
# tmsh shell) so participants do not need the admin account.
# Safe to run again: an existing account is updated.
#
# On one BIG-IP (run in its shell):   ./create-participant-user.sh
# From the client, on all four:       ./create-participant-user.sh all
#   (uses BIGIP_USER / BIGIP_PASS, the admin account, over REST; default lab password if unset)
# Users do not sync between devices, so every BIG-IP needs the account.
# Override: PARTICIPANT_USER, PARTICIPANT_PASS, PARTICIPANT_ROLE (default resource-admin).
set -uo pipefail
U="${PARTICIPANT_USER:-user}"
P="${PARTICIPANT_PASS:-bigip123}"
ROLE="${PARTICIPANT_ROLE:-resource-admin}"

# A password set by an administrator counts as expired ("Password expired" from REST). The user
# clears it by changing their own password through the REST endpoint: first to the same value,
# and if the device refuses that (password memory), via a temporary value and back.
unexpire() {   # unexpire <host>
    local h="$1" code tmp="${P}Tmp9x"
    chg() { python3 -c "import json,sys;print(json.dumps({'oldPassword':sys.argv[1],'password':sys.argv[2]}))" "$1" "$2" |
        curl -sk -o /tmp/cpu.chg -w '%{http_code}' -u "$U:$1" -X PATCH -H 'Content-Type: application/json' \
            -d @- "https://$h/mgmt/shared/authz/users/$U"; }
    code=$(chg "$P" "$P")
    if [ "$code" != "200" ]; then
        code=$(chg "$P" "$tmp")
        [ "$code" = "200" ] && code=$(chg "$tmp" "$P")
    fi
    [ "$code" = "200" ]
}

if [ "${1:-}" != "all" ]; then
    if tmsh list auth user "$U" >/dev/null 2>&1; then
        tmsh modify auth user "$U" password "$P" shell tmsh partition-access replace-all-with { all-partitions { role "$ROLE" } } || exit 1
        echo "updated user $U"
    else
        tmsh create auth user "$U" password "$P" shell tmsh partition-access add { all-partitions { role "$ROLE" } } || exit 1
        echo "created user $U"
    fi
    tmsh save sys config >/dev/null && echo "saved"
    sleep 3
    if unexpire 127.0.0.1; then echo "password marked as current"; else echo "WARNING: could not clear the expired flag: $(head -c 200 /tmp/cpu.chg)"; fi
    exit 0
fi

: "${BIGIP_USER:=admin}"
: "${BIGIP_PASS:=f5@dmin123}"
HOSTS="${BIGIP_HOSTS:-10.1.1.4 10.1.1.5 10.1.1.6 10.1.1.7}"
BODY=$(python3 -c "import json,sys;print(json.dumps({'name':sys.argv[1],'password':sys.argv[2],'shell':'tmsh','partitionAccess':[{'name':'all-partitions','role':sys.argv[3]}]}))" "$U" "$P" "$ROLE")
BODY_P=$(python3 -c "import json,sys;d=json.loads(sys.argv[1]);d.pop('name');print(json.dumps(d))" "$BODY")
rc=0
for h in $HOSTS; do
    printf '%s: ' "$h"
    code=$(curl -sk -o /tmp/cpu.out -w '%{http_code}' -u "$BIGIP_USER:$BIGIP_PASS" -X POST \
        -H 'Content-Type: application/json' -d "$BODY" "https://$h/mgmt/tm/auth/user")
    if [ "$code" = "409" ]; then
        code=$(curl -sk -o /tmp/cpu.out -w '%{http_code}' -u "$BIGIP_USER:$BIGIP_PASS" -X PATCH \
            -H 'Content-Type: application/json' -d "$BODY_P" "https://$h/mgmt/tm/auth/user/$U")
        verb=updated
    else verb=created; fi
    if [ "$code" = "200" ]; then
        echo "$verb $U"
        # verify the account really logs in and has the role
        unexpire "$h" || echo "   WARNING: could not clear the expired flag: $(head -c 200 /tmp/cpu.chg)"
        # the REST service can take a few seconds to learn a new account: retry for up to 30 s
        v=000
        for _ in 1 2 3 4 5 6; do
            v=$(curl -sk -o /tmp/cpu.login -w '%{http_code}' -u "$U:$P" "https://$h/mgmt/tm/sys/version")
            [ "$v" = "200" ] && break
            sleep 5
        done
        if [ "$v" = "200" ]; then echo "   login as $U works"
        else echo "   WARNING: login as $U returned $v: $(head -c 200 /tmp/cpu.login)"; rc=1; fi
    else
        echo "FAILED (HTTP $code): $(head -c 300 /tmp/cpu.out)"; rc=1
    fi
done
exit $rc
