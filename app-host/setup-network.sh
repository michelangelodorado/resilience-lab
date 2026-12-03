#!/bin/bash
# Give the app-host its internal address (10.1.20.8/24) on the second network interface, permanently.
# Usage: sudo ./setup-network.sh [interface]    (default: the first interface that has no IPv4 address)
set -e
IFACE="${1:-}"
if [ -z "$IFACE" ]; then
    for i in $(ls /sys/class/net | grep -v -E '^(lo|docker|veth|br-)'); do
        ip -4 -o addr show dev "$i" | grep -q . || { IFACE="$i"; break; }
    done
fi
[ -n "$IFACE" ] || { echo "No unconfigured interface found. Pass the interface name: $0 ens6"; exit 1; }
cat > /etc/netplan/60-internal.yaml <<EOF
network:
  version: 2
  ethernets:
    $IFACE:
      addresses: [10.1.20.8/24]
EOF
chmod 600 /etc/netplan/60-internal.yaml
netplan apply
sleep 2
ip -br a show dev "$IFACE"
echo "Check: ping -c2 10.1.20.6   (dc1-ltm internal self IP)"
