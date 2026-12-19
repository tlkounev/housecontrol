#!/bin/sh
# housecontrol – service on the Docker host. The backend container then needs no Docker socket:
# it writes request files into backend/host/ and a systemd path unit runs this script for them.
#
# Put this file next to docker-compose.yml and run as root:
#   ./hc-host.sh install   systemd units (backend updates from the web UI) + Mosquitto accounts
#                          (anonymous access stays allowed until "lock")
#   ./hc-host.sh lock      Mosquitto: accounts only + ACL (each module may use only its own topics)
#   ./hc-host.sh unlock    back to anonymous access (rescue)
#   ./hc-host.sh status
#   ./hc-host.sh run       called by systemd: backend update, module accounts, heartbeat
#   ./hc-host.sh uninstall removes the systemd units (files and accounts stay)
set -eu

DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
DATA=${HC_DATA:-$DIR/backend}          # bind-mounted to /data of the backend container
H=$DATA/host
MQ=${HC_MOSQUITTO:-$DIR/mosquitto/config}
APP_UID=10001                          # user of the backend container (backend/Dockerfile)
VERSION=1
UNIT=housecontrol-host
SD=${HC_SD:-/etc/systemd/system}

say() { printf '%s\n' "$*"; }
die() { printf 'CHYBA: %s\n' "$*" >&2; exit 1; }
now() { date +%s; }
dc() { docker compose "$@"; }
need_root() { [ "$(id -u)" = 0 ] || die "spusť jako root (sudo $0 $*)"; }
randpw() { tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-24}"; }
mode() { cat "$MQ/hc-mode" 2>/dev/null || echo none; }

heartbeat() {
  mkdir -p "$H"
  mq=false; [ -f "$MQ/passwd.base" ] && mq=true
  printf '{"version":%s,"ts":%s,"mqtt":%s,"mqtt_mode":"%s"}\n' "$VERSION" "$(now)" "$mq" "$(mode)" >"$H/hc-host.json.tmp"
  mv "$H/hc-host.json.tmp" "$H/hc-host.json"
  chmod 644 "$H/hc-host.json"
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
  [ -f "$H/update-request.json" ] || return 0
  mv "$H/update-request.json" "$H/update-request.taken"
  say "$(date '+%F %T') aktualizace backendu" >"$H/update.log"
  rc=0
  rolled=false
  cid=$(dc ps -q backend 2>/dev/null | head -n1)
  ref=$(docker inspect -f '{{.Config.Image}}' "$cid" 2>/dev/null || true)
  old=$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || true)
  { dc pull -q backend && dc up -d --no-deps backend; } >>"$H/update.log" 2>&1 || rc=$?
  if [ "$rc" = 0 ] && ! wait_healthy; then
    rc=90
    say "Nová verze neodpovídá – vracím předchozí image" >>"$H/update.log"
    dc logs --tail 20 backend >>"$H/update.log" 2>&1 || true
    if [ -n "$old" ] && [ -n "$ref" ]; then
      docker tag "$old" "$ref" >>"$H/update.log" 2>&1 && dc up -d --no-deps backend >>"$H/update.log" 2>&1 && rolled=true
    fi
  fi
  ok=true; [ "$rc" = 0 ] || ok=false
  printf '{"ok":%s,"rc":%s,"rolled_back":%s,"ts":%s}\n' "$ok" "$rc" "$rolled" "$(now)" >"$H/update-result.json"
  chmod 644 "$H/update-result.json" "$H/update.log"
  rm -f "$H/update-request.taken"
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
  src=$H/mqtt-modules.passwd
  tmp=$(mktemp)
  cat "$MQ/passwd.base" >"$tmp"
  if [ -f "$src" ]; then
    grep -E '^[A-Za-z0-9_.-]{1,64}:\$7\$[0-9]{1,7}\$[A-Za-z0-9+/=]{1,64}\$[A-Za-z0-9+/=]{1,128}$' "$src" \
      | awk -F: '$1!="housecontrol" && $1!="zigbee2mqtt" && !seen[$1]++' >>"$tmp" || true
  fi
  if ! cmp -s "$tmp" "$MQ/passwd" 2>/dev/null; then
    mq_install_file "$tmp" "$MQ/passwd"
    dc kill -s SIGHUP mosquitto >/dev/null 2>&1 || true
    say "MQTT účty: $(($(wc -l <"$tmp"))) (Mosquitto načetl změnu)"
  fi
  rm -f "$tmp"
  if [ -f "$src" ]; then
    printf '{"sha":"%s","ts":%s}\n' "$(sha256sum "$src" | cut -d' ' -f1)" "$(now)" >"$H/mqtt-synced.json"
    chmod 644 "$H/mqtt-synced.json"
  fi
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
  [ -f "$MQ/passwd.base" ] && { say "MQTT účty už existují ($MQ/passwd.base)"; return 0; }
  [ -n "$(dc ps -q --status running mosquitto 2>/dev/null)" ] || die "Mosquitto neběží (docker compose up -d mosquitto)"
  bpw=$(randpw); zpw=$(randpw); tok=$(randpw 32)
  tmp=$(mktemp)
  mq_hash housecontrol "$bpw" >"$tmp"
  mq_hash zigbee2mqtt "$zpw" >>"$tmp"
  [ "$(grep -c '^[a-z0-9]*:\$7\$' "$tmp")" = 2 ] || { rm -f "$tmp"; die "mosquitto_passwd v kontejneru nevytvořil hesla"; }
  mq_install_file "$tmp" "$MQ/passwd.base"
  rm -f "$tmp"
  set_env HC_MQTT_USER housecontrol
  set_env HC_MQTT_PASSWORD "$bpw"
  set_env HC_Z2M_MQTT_USER zigbee2mqtt
  set_env HC_Z2M_MQTT_PASSWORD "$zpw"
  set_env HC_Z2M_FRONTEND_TOKEN "$tok"
  sync_mqtt
  write_conf open
  dc restart mosquitto >/dev/null
  say "MQTT účty housecontrol a zigbee2mqtt vytvořeny, hesla jsou v $DIR/.env"
}

# --- systemd -----------------------------------------------------------------------------------
install_units() {
  command -v systemctl >/dev/null || die "systemd nenalezen – na tomto hostiteli použij Docker socket (viz README)"
  mkdir -p "$H"
  chown "$APP_UID:$APP_UID" "$H"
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
  dc config --services >/dev/null 2>&1 || die "v $DIR není docker-compose.yml, nebo docker compose nefunguje"
  for s in backend mosquitto; do
    dc config --services | grep -qx "$s" || die "v docker-compose.yml chybí služba $s"
  done
}

cmd=${1:-}
case "$cmd" in
  run)
    mkdir -p "$H"
    exec 9>"$H/.lock"
    flock 9
    do_update
    sync_mqtt
    heartbeat
    ;;
  install)
    need_root install
    check_compose
    chmod 755 "$0"
    mqtt_init
    install_units
    heartbeat
    say ""
    say "Hotovo. Služba: systemctl status $UNIT.path $UNIT.timer"
    say "Další krok: v docker-compose.yml použij proměnné z .env a spusť: docker compose up -d"
    say "Až backend ukáže u všech modulů vlastní MQTT účet: sudo $0 lock"
    ;;
  lock)
    need_root lock
    [ -f "$MQ/passwd.base" ] || die "nejdřív: $0 install"
    if [ "${2:-}" != --force ]; then
      for u in housecontrol zigbee2mqtt; do
        dc logs --since 24h mosquitto 2>&1 | grep -q "u'$u'" \
          || die "účtem $u se zatím nikdo nepřihlásil (proměnné z .env v docker-compose.yml a docker compose up -d?) – přesto: $0 lock --force"
      done
    fi
    sync_mqtt
    write_acl
    write_conf locked
    dc restart mosquitto
    heartbeat
    say "Mosquitto: jen účty + ACL. Zpět: sudo $0 unlock"
    ;;
  unlock)
    need_root unlock
    write_conf open
    dc restart mosquitto
    heartbeat
    say "Mosquitto: anonymní přístup znovu povolen"
    ;;
  status)
    say "Režim Mosquitta: $(mode)"
    [ -f "$MQ/passwd" ] && say "MQTT účty: $(($(wc -l <"$MQ/passwd")))"
    [ -f "$H/hc-host.json" ] && say "Poslední běh: $(cat "$H/hc-host.json")"
    systemctl --no-pager status "$UNIT.path" "$UNIT.timer" 2>/dev/null | grep -E '●|Active:' || true
    ;;
  uninstall)
    need_root uninstall
    systemctl disable --now "$UNIT.path" "$UNIT.timer" >/dev/null 2>&1 || true
    rm -f "$SD/$UNIT.service" "$SD/$UNIT.path" "$SD/$UNIT.timer" "$H/hc-host.json"
    systemctl daemon-reload
    say "Služba odebrána."
    ;;
  *)
    sed -n '2,13p' "$0"
    exit 1
    ;;
esac
