#!/bin/sh
# Updates the whole stack by hand (Mosquitto 2.x, Zigbee2MQTT 2.x, backend) and restarts what changed.
# Not meant for a nightly cron: the backend is updated from its web UI (hc-host.sh), the other images
# are worth updating when you can check that everything still works afterwards.
cd "$(dirname "$0")" || exit 1
date
docker compose pull -q && docker compose up -d --remove-orphans && docker image prune -f
