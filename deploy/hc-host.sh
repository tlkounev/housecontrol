#!/bin/sh
# housecontrol – service on the Docker host. The backend container then needs no Docker socket:
# it writes request files into backend/host/ and a systemd path unit runs this script for them.
#
# backend/host/ belongs to the container and is untrusted: this script (root) only reads requests there,
# never follows a symlink there and never writes there. Its own results go to host-status/, which belongs to
# root and is mounted read-only into the container as /host.
#
# Put this file next to docker-compose.yml and run as root:
#   ./hc-host.sh install   systemd units (backend updates from the web UI) + Mosquitto accounts; anonymous
#                          access stays allowed for 30 minutes (modules get their own accounts meanwhile),
#                          then the service locks Mosquitto by itself (N2)
#   ./hc-host.sh lock      Mosquitto: accounts only + ACL (each module may use only its own topics)
#   ./hc-host.sh unlock    back to anonymous access (rescue)
#   ./hc-host.sh status
#   ./hc-host.sh run       called by systemd: backend update, module accounts, heartbeat
#   ./hc-host.sh uninstall removes the systemd units (files and accounts stay)
set -eu

DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
DATA=${HC_DATA:-$DIR/backend}          # bind-mounted to /data of the backend container
H=$DATA/host                           # requests from the backend (owned by the container – untrusted)
OUT=${HC_OUT:-$DIR/host-status}        # results of this script (root only), read-only /host in the container
LOCK=${HC_LOCK:-/run/housecontrol-host.lock}
MQ=${HC_MOSQUITTO:-$DIR/mosquitto/config}
APP_UID=10001                          # user of the backend container (backend/Dockerfile)
VERSION=2                              # 2 = results in host-status/ (1 wrote them into backend/host/)
UNIT=housecontrol-host
SD=${HC_SD:-/etc/systemd/system}

say() { printf '%s\n' "$*"; }
die() { printf 'CHYBA: %s\n' "$*" >&2; exit 1; }
now() { date +%s; }
dc() { docker compose "$@"; }
need_root() { [ "$(id -u)" = 0 ] || die "run as root (sudo $0 $*)"; }
randpw() { tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-24}"; }
mode() { cat "$MQ/hc-mode" 2>/dev/null || echo none; }

# --- files shared with the container -----------------------------------------------------------
# results: written to a temporary file in OUT and renamed, so the backend never reads half a file
prepare_out() {
  [ -L "$OUT" ] && die "$OUT is a symlink"
  mkdir -p "$OUT"
  if [ "$(id -u)" = 0 ]; then chown -h 0:0 "$OUT"; fi
  chmod 755 "$OUT"
}

out_write() {  # NAME < content
  t=$(mktemp "$OUT/.$1.XXXXXX")
  cat >"$t"
  chmod 644 "$t"
  mv -f "$t" "$OUT/$1"
}

# requests: the directory and the file must not be symlinks, the file is read without following one
# (dd iflag=nofollow), at most MAX bytes and with a time limit (a FIFO must not block the service)
req_dir_ok() { [ -d "$H" ] && [ ! -L "$H" ] && [ ! -L "$DATA" ]; }

req_read() {  # NAME MAX > content
  req_dir_ok || return 1
  [ -f "$H/$1" ] && [ ! -L "$H/$1" ] || return 1
  timeout 5 dd if="$H/$1" iflag=nofollow bs="$2" count=1 status=none 2>/dev/null
}

req_take() {  # NAME – removes a request (rm does not follow symlinks); 0 when there was one
  req_dir_ok || return 1
  [ -e "$H/$1" ] || [ -L "$H/$1" ] || return 1
  rm -rf -- "${H:?}/$1"
}

# files that version 1 of this script wrote as root into backend/host/ (rm only removes the name)
clean_legacy() {
  req_dir_ok || return 0
  for f in hc-host.json hc-host.json.tmp update-result.json update.log mqtt-synced.json update-request.taken .lock; do
    rm -f -- "${H:?}/$f" 2>/dev/null || true
  done
}

heartbeat() {
  prepare_out
  mq=false; [ -f "$MQ/passwd.base" ] && mq=true
  printf '{"version":%s,"ts":%s,"mqtt":%s,"mqtt_mode":"%s"}\n' "$VERSION" "$(now)" "$mq" "$(mode)" | out_write hc-host.json
}

# --- backend update ----------------------------------------------------------------------------
# The backend answers its own API inside the container (port 8000 there, whatever the host port is)
backend_ok() {
  dc exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/auth/status',timeout=3)" \
    >/dev/null 2>&1
}

# healthy = 4 answers in a row, 5 s apart, within 2 minutes (a crash shortly after start is noticed too)
wait_healthy() {
  sleep 10
  n=0
  i=0
  while [ "$i" -lt 24 ]; do
    if backend_ok; then n=$((n + 1)); else n=0; fi
    [ "$n" -ge 4 ] && return 0
    i=$((i + 1))
    sleep 5
  done
  return 1
}

do_update() {
  req_take update-request.json || return 0
  log=$(mktemp "$OUT/.update.log.XXXXXX")
  chmod 644 "$log"
  say "$(date '+%F %T') backend update" >"$log"
  rc=0
  rolled=false
  cid=$(dc ps -q backend 2>/dev/null | head -n1)
  ref=$(docker inspect -f '{{.Config.Image}}' "$cid" 2>/dev/null || true)
  old=$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || true)
  { dc pull -q backend && dc up -d --no-deps backend; } >>"$log" 2>&1 || rc=$?
  if [ "$rc" = 0 ] && ! wait_healthy; then
    rc=90
    say "The new version does not answer – going back to the previous image" >>"$log"
    dc logs --tail 20 backend >>"$log" 2>&1 || true
    if [ -n "$old" ] && [ -n "$ref" ]; then
      docker tag "$old" "$ref" >>"$log" 2>&1 && dc up -d --no-deps backend >>"$log" 2>&1 && rolled=true
    fi
  fi
  ok=true; [ "$rc" = 0 ] || ok=false
  mv -f "$log" "$OUT/update.log"
  printf '{"ok":%s,"rc":%s,"rolled_back":%s,"ts":%s}\n' "$ok" "$rc" "$rolled" "$(now)" | out_write update-result.json
  [ "$ok" = true ] && docker image prune -f >/dev/null 2>&1 || true
}

# --- Mosquitto ---------------------------------------------------------------------------------
mq_owner() {
  u=$(dc exec -T mosquitto id -u mosquitto 2>/dev/null) || u=1883
  g=$(dc exec -T mosquitto id -g mosquitto 2>/dev/null) || g=$u
  echo "$u:$g"
}

# one line "user:hash" made by mosquitto_passwd inside the Mosquitto container
mq_hash() {
  dc exec -T mosquitto sh -c 'f=$(mktemp) && mosquitto_passwd -b "$f" "$1" "$2" >/dev/null 2>&1 && cat "$f"; rm -f "$f"' sh "$1" "$2"
}

mq_install_file() {  # src dst – readable only by the Mosquitto user (Mosquitto 2.0.18+ insists on it)
  o=$(mq_owner)
  install -m 600 -o "${o%:*}" -g "${o#*:}" "$1" "$2"
}

# passwd = fixed accounts + module accounts from the backend (only well-formed lines, never the fixed names)
sync_mqtt() {
  [ -f "$MQ/passwd.base" ] || return 0
  raw=$(mktemp)
  have=false
  req_read mqtt-modules.passwd 262144 >"$raw" && have=true
  tmp=$(mktemp)
  cat "$MQ/passwd.base" >"$tmp"
  if [ "$have" = true ]; then
    grep -E '^[A-Za-z0-9_.-]{1,64}:\$7\$[0-9]{1,7}\$[A-Za-z0-9+/=]{1,64}\$[A-Za-z0-9+/=]{1,128}$' "$raw" \
      | awk -F: '$1!="housecontrol" && $1!="zigbee2mqtt" && !seen[$1]++' >>"$tmp" || true
  fi
  if ! cmp -s "$tmp" "$MQ/passwd" 2>/dev/null; then
    mq_install_file "$tmp" "$MQ/passwd"
    dc kill -s SIGHUP mosquitto >/dev/null 2>&1 || true
    say "MQTT accounts: $(($(wc -l <"$tmp"))) (Mosquitto loaded the change)"
  fi
  rm -f "$tmp"
  if [ "$have" = true ]; then  # sha of exactly the bytes that were applied
    printf '{"sha":"%s","ts":%s}\n' "$(sha256sum "$raw" | cut -d' ' -f1)" "$(now)" | out_write mqtt-synced.json
  fi
  rm -f "$raw"
}

write_conf() {  # open | locked
  [ -f "$MQ/mosquitto.conf" ] && [ ! -f "$MQ/mosquitto.conf.pre-hc" ] && cp "$MQ/mosquitto.conf" "$MQ/mosquitto.conf.pre-hc"
  {
    say "# written by hc-host.sh ($1) – change with: ./hc-host.sh lock | unlock"
    say "listener 1883"
    say "persistence true"
    say "persistence_location /mosquitto/data/"
    say "password_file /mosquitto/config/passwd"
    if [ "$1" = locked ]; then
      say "allow_anonymous false"
      say "acl_file /mosquitto/config/acl"
    else
      say "allow_anonymous true"
    fi
  } >"$MQ/mosquitto.conf"
  chmod 644 "$MQ/mosquitto.conf"
  say "$1" >"$MQ/hc-mode"
}

write_acl() {
  tmp=$(mktemp)
  cat >"$tmp" <<'EOF'
# written by hc-host.sh
user housecontrol
topic readwrite #

user zigbee2mqtt
topic readwrite zigbee2mqtt/#

# SLWF modules: the user name is the module's base topic (accounts made by the backend)
pattern write %u/state
pattern write %u/availability
pattern read %u/set
pattern read %u/followme
EOF
  mq_install_file "$tmp" "$MQ/acl"
  rm -f "$tmp"
}

set_env() {  # KEY VALUE in .env (read by docker compose)
  touch .env
  grep -v "^$1=" .env >.env.tmp || true
  say "$1=$2" >>.env.tmp
  mv .env.tmp .env
  chmod 600 .env
}

mqtt_init() {
  [ -f "$MQ/passwd.base" ] && { say "MQTT accounts already exist ($MQ/passwd.base)"; return 0; }
  [ -n "$(dc ps -q --status running mosquitto 2>/dev/null)" ] || die "Mosquitto is not running (docker compose up -d mosquitto)"
  bpw=$(randpw); zpw=$(randpw); tok=$(randpw 32)
  tmp=$(mktemp)
  mq_hash housecontrol "$bpw" >"$tmp"
  mq_hash zigbee2mqtt "$zpw" >>"$tmp"
  [ "$(grep -c '^[a-z0-9]*:\$7\$' "$tmp")" = 2 ] || { rm -f "$tmp"; die "mosquitto_passwd in the container did not make the passwords"; }
  mq_install_file "$tmp" "$MQ/passwd.base"
  rm -f "$tmp"
  set_env HC_MQTT_USER housecontrol
  set_env HC_MQTT_PASSWORD "$bpw"
  set_env HC_Z2M_MQTT_USER zigbee2mqtt
  set_env HC_Z2M_MQTT_PASSWORD "$zpw"
  set_env HC_Z2M_FRONTEND_TOKEN "$tok"
  sync_mqtt
  write_conf open
  echo $(($(now) + 1800)) >"$MQ/hc-lock-at"  # transition window: then "run" locks Mosquitto by itself
  dc restart mosquitto >/dev/null
  say "MQTT accounts housecontrol and zigbee2mqtt created, their passwords are in $DIR/.env"
  say "Anonymous access stays allowed for 30 minutes, then the service locks Mosquitto by itself (sooner: $0 lock)."
}

# both own accounts in use = docker-compose.yml passes the passwords from .env (else locking would cut them off)
accounts_used() {
  for u in housecontrol zigbee2mqtt; do
    dc logs --since 24h mosquitto 2>&1 | grep -q "u'$u'" || return 1
  done
}

do_lock() {
  sync_mqtt
  write_acl
  write_conf locked
  rm -f "$MQ/hc-lock-at"
  dc restart mosquitto
  heartbeat
}

# end of the transition window after install: lock, or wait another 30 min while the backend or Zigbee2MQTT
# do not use their accounts yet
auto_lock() {
  [ -f "$MQ/hc-lock-at" ] && [ "$(mode)" = open ] || return 0
  at=$(cat "$MQ/hc-lock-at" 2>/dev/null || echo 0)
  case "$at" in ''|*[!0-9]*) at=0 ;; esac
  [ "$(now)" -ge "$at" ] || return 0
  if accounts_used; then
    say "End of the transition window: locking Mosquitto"
    do_lock
  else
    echo $(($(now) + 1800)) >"$MQ/hc-lock-at"
    say "Transition window prolonged by 30 min: the backend or Zigbee2MQTT does not use its account yet"
  fi
}

# --- systemd -----------------------------------------------------------------------------------
install_units() {
  command -v systemctl >/dev/null || die "systemd not found – use the Docker socket on this host (see README)"
  if [ -L "$DATA" ] || [ -L "$H" ]; then die "$DATA or $H is a symlink"; fi
  mkdir -p "$H"
  chown -h "$APP_UID:$APP_UID" "$H"
  prepare_out
  clean_legacy
  cat >"$SD/$UNIT.service" <<EOF
[Unit]
Description=housecontrol – host tasks (backend update, MQTT accounts)
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=$DIR/hc-host.sh run
TimeoutStartSec=900
EOF
  cat >"$SD/$UNIT.path" <<EOF
[Unit]
Description=housecontrol – requests from the backend

[Path]
PathExists=$H/update-request.json
PathChanged=$H/mqtt-modules.passwd
Unit=$UNIT.service

[Install]
WantedBy=multi-user.target
EOF
  cat >"$SD/$UNIT.timer" <<EOF
[Unit]
Description=housecontrol – heartbeat for the backend

[Timer]
OnBootSec=1min
OnUnitActiveSec=15min
Unit=$UNIT.service

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now "$UNIT.path" "$UNIT.timer" >/dev/null
}

check_compose() {
  dc config --services >/dev/null 2>&1 || die "no docker-compose.yml in $DIR, or docker compose does not work"
  for s in backend mosquitto; do
    dc config --services | grep -qx "$s" || die "service $s is missing in docker-compose.yml"
  done
}

cmd=${1:-}
case "$cmd" in
  run)
    exec 9>"$LOCK"
    flock 9
    prepare_out
    do_update
    sync_mqtt
    auto_lock
    heartbeat
    ;;
  install)
    need_root install
    check_compose
    chmod 755 "$0"
    prepare_out
    mqtt_init
    install_units
    heartbeat
    say ""
    say "Done. Service: systemctl status $UNIT.path $UNIT.timer"
    say "Next step: use the variables from .env and the mount ./host-status:/host:ro in docker-compose.yml, then: docker compose up -d"
    [ "$(mode)" = locked ] || say "Mosquitto locks itself after the transition window (or right now: sudo $0 lock)"
    ;;
  lock)
    need_root lock
    [ -f "$MQ/passwd.base" ] || die "first: $0 install"
    if [ "${2:-}" != --force ] && ! accounts_used; then
      die "the accounts housecontrol and zigbee2mqtt have not signed in yet (variables from .env in docker-compose.yml and docker compose up -d?) – anyway: $0 lock --force"
    fi
    do_lock
    say "Mosquitto: accounts + ACL only. Back: sudo $0 unlock"
    ;;
  unlock)
    need_root unlock
    rm -f "$MQ/hc-lock-at"  # stays open until "lock" (rescue)
    write_conf open
    dc restart mosquitto
    heartbeat
    say "Mosquitto: anonymous access allowed again"
    ;;
  status)
    say "Mosquitto mode: $(mode)"
    [ -f "$MQ/hc-lock-at" ] && [ "$(mode)" = open ] && say "Automatic lock: $(date -d "@$(cat "$MQ/hc-lock-at")" 2>/dev/null || cat "$MQ/hc-lock-at")"
    [ -f "$MQ/passwd" ] && say "MQTT accounts: $(($(wc -l <"$MQ/passwd")))"
    [ -f "$OUT/hc-host.json" ] && say "Last run: $(cat "$OUT/hc-host.json")"
    systemctl --no-pager status "$UNIT.path" "$UNIT.timer" 2>/dev/null | grep -E '●|Active:' || true
    ;;
  uninstall)
    need_root uninstall
    systemctl disable --now "$UNIT.path" "$UNIT.timer" >/dev/null 2>&1 || true
    rm -f "$SD/$UNIT.service" "$SD/$UNIT.path" "$SD/$UNIT.timer" "$OUT/hc-host.json"
    systemctl daemon-reload
    say "Service removed."
    ;;
  *)
    sed -n '2,16p' "$0"
    exit 1
    ;;
esac
