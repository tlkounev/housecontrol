#!/bin/sh
# Pulls new images and restarts changed containers. Run from cron, e.g. every night at 4:00:
#   0 4 * * * /root/housecontrol/update.sh >> /root/housecontrol/update.log 2>&1
cd "$(dirname "$0")" || exit 1
date
docker compose pull -q && docker compose up -d --remove-orphans && docker image prune -f
