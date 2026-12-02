#!/bin/bash
# Build (or rebuild) and start the fake bank as a container on the app-host.
# For the UDF blueprint, run this once while building the image so no pull is needed at boot.
set -e
cd "$(dirname "$0")"
docker build -t resilience-lab/bankapp:latest .
docker rm -f bankapp 2>/dev/null || true
docker run -d --name bankapp --network host --restart unless-stopped resilience-lab/bankapp:latest
echo "bankapp container started. Status board: http://$(hostname -I | awk '{print $1}'):9000/ui"
