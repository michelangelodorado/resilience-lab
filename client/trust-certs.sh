#!/bin/bash
# Makes the client trust the self-signed certificates of the login and transfer VIPs of both data centres, and the
# Service Desk page's own certificate, so browsers and curl stop showing certificate warnings. The certificates are read straight from the VIPs, with the lab OpenSSL
# (it offers post-quantum, so this works even while S5 is broken). Trust is added to:
#   the system store (curl, python, openssl with /etc/ssl/certs), Chrome (per-user NSS db), Firefox (policies.json).
# Run as root on the client; rerun if a BIG-IP certificate is replaced.   sudo ./client/trust-certs.sh
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo."; exit 1; }
# sudo drops $OPENSSL, so read the lab OpenSSL (3.5, has post-quantum) from the profile that setup-client.sh writes.
# The system OpenSSL on Ubuntu 20.04 cannot offer PQC, and the DC1 login VIP refuses it while S5 is broken.
if [ -z "${OPENSSL:-}" ] && [ -f /etc/profile.d/resilience-lab.sh ]; then
    OPENSSL="$(. /etc/profile.d/resilience-lab.sh >/dev/null 2>&1; echo "${OPENSSL:-}")"
fi
OPENSSL="${OPENSSL:-$(ls /opt/openssl*/bin/openssl /usr/local/openssl*/bin/openssl 2>/dev/null | head -1)}"
OPENSSL="${OPENSSL:-openssl}"
"$OPENSSL" list -kem-algorithms 2>/dev/null | grep -qi mlkem || \
    echo "NOTE: $OPENSSL has no post-quantum support; the DC1 login VIP may refuse it while S5 is broken. Set OPENSSL=<lab openssl>."
# name:ip:host  (the transfer HTTPS virtual servers come from bigip/transfer-https.sh; skipped if not there yet)
TARGETS="${TARGETS:-login-dc1:10.1.10.111:login.f9f.com login-dc2:10.1.10.121:login.f9f.com transfer-dc1:10.1.10.112:transfer.f9f.com transfer-dc2:10.1.10.122:transfer.f9f.com}"
FF_DIR="${FF_DIR:-/opt/firefox}"
CERT_DIR="${CERT_DIR:-/usr/local/share/ca-certificates}"
mkdir -p "$CERT_DIR"

got=()
for v in $TARGETS; do
    dc="${v%%:*}"; rest="${v#*:}"; ip="${rest%%:*}"; host="${rest#*:}"; out="$CERT_DIR/f9f-$dc.crt"
    if echo | timeout 10 "$OPENSSL" s_client -connect "$ip:443" -servername "$host" 2>/dev/null \
        | sed -n '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/p;/-----END CERTIFICATE-----/q' > "$out.tmp" \
        && grep -q BEGIN "$out.tmp"; then
        mv "$out.tmp" "$out"; got+=("$dc:$out"); echo "$dc ($ip): certificate fetched"
    else
        rm -f "$out.tmp"; echo "WARNING: could not read the certificate from $dc ($ip:443). Is the lab up (transfer: has bigip/transfer-https.sh run on the LTMs)? Skipping."
    fi
done
# The Service Desk page's own certificate (client/setup-https.sh), if there is one
SD_CERT="${SD_CERT:-/etc/resilience-lab/tls/servicedesk.crt}"
if [ -f "$SD_CERT" ]; then
    cp "$SD_CERT" "$CERT_DIR/f9f-servicedesk.crt"; got+=("servicedesk:$CERT_DIR/f9f-servicedesk.crt"); echo "servicedesk: local certificate added"
fi
[ ${#got[@]} -gt 0 ] || { echo "No certificates found, nothing trusted."; exit 1; }

echo "== System store"
update-ca-certificates >/dev/null 2>&1 && echo ok || echo "WARNING: update-ca-certificates failed"

echo "== Chrome (NSS database per user)"
if ! command -v certutil >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libnss3-tools >/dev/null 2>&1 || true
fi
if command -v certutil >/dev/null 2>&1; then
    for h in ${HOMES:-/home/* /etc/skel}; do
        [ -d "$h" ] || continue
        db="$h/.pki/nssdb"
        mkdir -p "$db"
        [ -f "$db/cert9.db" ] || certutil -d "sql:$db" -N --empty-password
        for g in "${got[@]}"; do
            nick="f9f-${g%%:*}"
            certutil -d "sql:$db" -D -n "$nick" >/dev/null 2>&1 || true
            certutil -d "sql:$db" -A -t "CP,," -n "$nick" -i "${g#*:}"
        done
        chown -R --reference="$h" "$h/.pki" 2>/dev/null || true
        echo "$h: ok"
    done
else
    echo "WARNING: certutil is not available, Chrome will still warn."
fi

echo "== Firefox"
if [ -d "$FF_DIR" ]; then
    mkdir -p "$FF_DIR/distribution"
    list=""; for g in "${got[@]}"; do list="$list${list:+, }\"${g#*:}\""; done
    printf '{ "policies": { "Certificates": { "Install": [%s] } } }\n' "$list" > "$FF_DIR/distribution/policies.json"
    echo "ok"
else
    echo "Firefox is not installed, skipped."
fi

echo "== Check (each certificate against its own VIP and name; Chrome trusts each one exactly)"
for g in "${got[@]}"; do
    [ "${g%%:*}" = servicedesk ] && continue
    t=$(for v in $TARGETS; do [ "${v%%:*}" = "${g%%:*}" ] && echo "${v#*:}"; done); ip="${t%%:*}"; host="${t#*:}"
    r=$(echo | timeout 10 "$OPENSSL" s_client -connect "$ip:443" -servername "$host" -verify_hostname "$host" \
        -CAfile "${g#*:}" 2>&1 | grep -m1 "Verify return code")
    echo "${g%%:*}: ${r:-no answer}"
done
echo
echo "Quit Chrome completely (pkill -x chrome; pgrep -x chrome should print nothing), then open it from the desktop."
