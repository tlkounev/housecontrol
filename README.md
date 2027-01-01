# housecontrol

Self-hosted control of Midea air conditioners and home sensors — no cloud, no Home Assistant, no ESPHome.

**[⬇ Firmware (latest release)](https://github.com/tlkounev/housecontrol/releases?q=fw-v&expanded=true)** · **[⬇ Android app (latest release)](https://github.com/tlkounev/housecontrol/releases?q=app-v&expanded=true)** · [all releases](https://github.com/tlkounev/housecontrol/releases) · **[How to make a plugin](plugins/README.md)**

The web UI and the app are in 20 languages: Arabic, Bengali, Chinese, Czech, English, French, German, Hindi, Indonesian, Italian, Japanese, Korean, Polish, Portuguese, Russian, Slovak, Spanish, Turkish, Ukrainian and Vietnamese. The language is chosen with the flag in Settings or on the sign-in page. The module's web page is in Czech; the documentation names the parts in English.

## Overview

```
Midea AC --UART-- SLWF-01pro (this firmware) --Wi-Fi / MQTT--+
                                                             |
Zigbee sensors -- SLZB-06Mg26U --TCP 6638--> Zigbee2MQTT --> Mosquitto <-- backend (web UI, REST API)
                                                             |
                     Docker host (Orange Pi, NAS or any Linux box)
                                                             |
                     cloudflared --> Cloudflare Tunnel --> https://<your domain>
```

| Part | Status | Location |
|---|---|---|
| Firmware for SMLIGHT SLWF-01pro v2.1 (ESP8266) | 0.1.x | [`firmware/`](firmware/) |
| Backend: rooms, Follow Me, schedules, web UI, REST API | 1.0.x | [`backend/`](backend/) |
| Docker stack: Mosquitto + Zigbee2MQTT + backend | ready | [`deploy/`](deploy/) |
| Android app | 1.0.x | [`android/`](android/) |
| Push relay: wakes phones for notifications, run once by the author of the app | ready | [`relay/`](relay/) |

## Hardware

| Device | Purpose |
|---|---|
| Midea split AC with a UART Wi-Fi port (tested: Midea MA-09NXD0-I) | the AC |
| SMLIGHT SLWF-01pro v2.1 | replaces the original Midea Wi-Fi dongle and runs the firmware from this repo |
| SMLIGHT SLZB-06Mg26U | network Zigbee coordinator (Ethernet, EmberZNet) |
| Xiaomi / Miaomiaoce MHO-C401N thermometer | room sensor, re-flashed to Zigbee with [pvvx/ZigbeeTLc](https://github.com/pvvx/ZigbeeTLc) via TelinkMiFlasher (*Zigbee FW*) |
| Any Linux box with Docker (tested: Orange Pi 4 LTS with Armbian) | runs the stack; the images exist for amd64 and arm64, so a NAS works as well |

## Firmware for SLWF-01pro

- standalone web UI and REST API, works without any server,
- optional MQTT, enabled by entering a broker address,
- configurable hostname and display name (no "Air Conditioner &lt;MAC&gt;" on the network),
- OTA updates from the web UI, fallback access point with a captive portal,
- Midea *Follow Me* over IR: the AC regulates by an external room temperature. **This needs a wire soldered to the module's FOLLOW ME pad** (see the SMLIGHT manual); without it the backend's sensor-based regulation (below) is the way to go.

From 0.1.17 the module's web page and API ask for the login with **HTTP Digest** (user `admin`), so the password never crosses the LAN readable; the backend 0.1.71+ and browsers handle it. A signed image with an **older version** than the running one is refused (protection against installing an old firmware with known bugs); going back works only in the rescue mode (hold the FLH button 3–9 s), which also allows unsigned files. Only releases are signed: test builds from CI do not install into a module with the key.

### First installation (from the factory ESPHome firmware)

1. Download the `.bin` above.
2. Open the module's web page (its IP address) and upload the file in **OTA Update**. The page reports *Update Successful!* and the module reboots.
3. The module usually does **not** rejoin your Wi-Fi, because ESPHome does not store the credentials where this firmware can read them. About 30 s after boot it opens an access point **`klima-xxxxxx`** (last 3 bytes of the MAC), password **`slwf01pro`**.
4. Connect to it. The captive portal opens, otherwise go to `http://192.168.4.1`. In **Settings** enter your Wi-Fi, a hostname (e.g. `klima-living`) and a display name, then save. The module reboots and joins your network.

Later updates: the **Firmware** tab can check GitHub and install a newer release with one click. Because HTTPS needs ~30 kB of RAM, which the ESP8266 does not have free during normal operation, both actions run after a short reboot into a minimal "update mode" (Wi-Fi only) and the module then reboots back; the AC keeps running on its own (the image is verified against the MD5 from [`firmware/manifest.json`](firmware/manifest.json) before it is activated). It optionally checks once a day and only notifies. Manual upload of a `.bin` is available in the same tab, or at `http://<module>/update`. Holding the module's button for 10 s resets all settings. REST API, MQTT topics and recovery over USB-C are described in [`firmware/README.md`](firmware/README.md) (Czech).

## Docker stack

Mosquitto (MQTT broker), Zigbee2MQTT and the backend. Everything is configured through files and volumes next to `docker-compose.yml`; nothing is tied to the host, so the folder can be moved to another machine (e.g. from a single-board computer to a NAS) as is. All images exist for amd64 and arm64.

1. Copy [`deploy/`](deploy/) to the Docker host (e.g. `~/housecontrol`).
2. `mosquitto/config/mosquitto.conf` is made by itself at the first start; to have your own, create it before:

   ```
   listener 1883
   allow_anonymous true
   persistence true
   persistence_location /mosquitto/data/
   ```

3. Create `z2m/configuration.yaml` (SLZB-06Mg26U over the network; give the coordinator a fixed IP):

   ```yaml
   homeassistant:
     enabled: false
   mqtt:
     server: mqtt://mosquitto:1883
     base_topic: zigbee2mqtt
   serial:
     port: tcp://<SLZB IP>:6638
     adapter: ember
     baudrate: 115200
   advanced:
     channel: 25
     network_key: GENERATE
     pan_id: GENERATE
     ext_pan_id: GENERATE
   frontend:
     enabled: true
     port: 8080
   ```

4. `docker compose up -d`
5. In the backend (`http://<host>:8000`) open **Administration → Modules → Search modules**: it scans the LAN, finds the SLWF modules and sets their MQTT broker to the Docker host's IP (learned from the modules themselves, firmware 0.1.6+). With automatic mode on, new modules are configured every 10 minutes. You can also enter the broker manually in each module's settings.
6. Pair sensors from the backend (**Administration → Sensors → + Add sensors**). The Zigbee2MQTT frontend listens only on the host itself (`127.0.0.1:8080`; from another computer: `ssh -L 8080:127.0.0.1:8080 <host>`).
7. On a host with systemd: `sudo ./hc-host.sh install` (next section).

### Host service and MQTT accounts (`hc-host.sh`)

[`deploy/hc-host.sh`](deploy/hc-host.sh) runs on the Docker host as a systemd path unit + timer. The backend container then needs no Docker socket and runs as an unprivileged user; it only writes request files into `backend/host/` (= `/data/host`). That directory belongs to the container, so the root service treats it as untrusted: it only reads requests there (never through a symlink, at most 256 KiB) and never writes there. Its results (`hc-host.json`, `update-result.json`, `update.log`, `mqtt-synced.json`) go to `host-status/` next to `docker-compose.yml`, which belongs to root and is mounted read-only into the backend as `/host` (`HOST_STATUS_DIR`):

| Request from the backend | What the host does |
|---|---|
| `update-request.json` (button **Update**) | `docker compose pull backend && docker compose up -d --no-deps backend`, then waits until the new backend answers 4× in a row (up to 2 min); if it does not, tags the previous image back and starts it again (the backend then shows that the new version did not start); result in `update-result.json` + `update.log` |
| `mqtt-modules.passwd` (hashes of the module accounts) | merges them with the fixed accounts into `mosquitto/config/passwd` and lets Mosquitto reload it (SIGHUP) |
| – every 15 minutes | `hc-host.json` heartbeat (the backend offers the update button only while it is fresh) |

**Upgrading from host service version 1** (results were written into `backend/host/`, which let a compromised container redirect root's writes with a symlink): first update the backend (the button still works – backend 0.1.62+ reads the old location and shows a warning), then on the host take `hc-host.sh` and `docker-compose.yml` from the repository (new line `./host-status:/host:ro`), run `sudo ./hc-host.sh install` (removes the old result files) and `docker compose up -d`.

`install` also creates the Mosquitto accounts `housecontrol` (backend) and `zigbee2mqtt` with random passwords, stores them in `.env` (used by `docker-compose.yml`) and switches Mosquitto to `password_file` with anonymous access still allowed. After `docker compose up -d` the backend gives every SLWF module its own account – the user name is the module's base topic, the password is generated by the backend and set in the module over its web API; only the hash leaves the backend. A module counts as done (lock) only once it reports it is connected to Mosquitto with that account; when it is not (rejected account, e.g. after restoring an old `config.json`), the backend sets the account again and shows an error until it connects. Anonymous access stays allowed only for a 30-minute transition window after `install` (the backend gives the modules their accounts meanwhile); then the service locks Mosquitto by itself – once the backend and Zigbee2MQTT really use their accounts, otherwise it waits another 30 minutes. `sudo ./hc-host.sh lock` does it at once: it turns anonymous access off and adds an ACL: the backend may use everything, Zigbee2MQTT only `zigbee2mqtt/#`, and a module only `<base>/state`, `<base>/availability` (publish) and `<base>/set`, `<base>/followme` (subscribe). `unlock` reverts to anonymous access, `status` shows the state, `uninstall` removes the units.

Until Mosquitto is locked, anyone in the LAN may publish a module's state, including its `wifi.ip`. The backend therefore sends a module's web password and MQTT account only to the address it trusts for that module: the first one it saw (`module_ips` in `config.json`). When a known module reports another address, the module list shows that the address is new with a **Confirm** button and the backend sends nothing there until an administrator confirms it. After `lock` the state can come only from the module's own account, so a new address (DHCP) is taken over automatically.

Hosts without systemd (e.g. some NAS): mount the Docker socket into the backend instead (commented line in the compose file). The button then pulls the image and starts a short-lived helper container from it (`python -m app.updater`) that recreates the backend container with the same settings and restores the old one if the new one does not stay running. The socket gives the container full control of Docker, and the backend keeps running as root in that case.

### Backup and moving to another machine

**Administration → Backup** puts everything into one file encrypted with a password you choose: settings, users, plans, plugins, history, the data of Zigbee2MQTT (its network key, so nothing has to be paired again) and the Mosquitto accounts including the lock.

On a new or reinstalled server:

1. put [`docker-compose.yml`](deploy/docker-compose.yml) into an empty folder and run `docker compose up -d` – no other file is needed,
2. open the backend from the home network and choose *Obnovit ze zálohy* on the first screen.

The backend restarts itself. Mosquitto and Zigbee2MQTT notice their files in `backend/restore`, restart and take them over within a minute. On a machine that already runs, the restore is in **Administration → Backup**; what was there before stays in `backend/before-restore`. When `.env` of the machine has accounts from `hc-host.sh`, they stay and the ones from the backup are not used. A backup from a newer version of the backend is refused.

Outside of the containers, and so not in the file: the host service (`sudo ./hc-host.sh install` again; it keeps the restored accounts), a tunnel and your own changes of `docker-compose.yml`. An older `docker-compose.yml` without `/restore` does not hand the data over to Mosquitto and Zigbee2MQTT. When the address of the server changes, set the MQTT broker of the modules in **Administration → Modules**.

### Updates

CI publishes [`backend/manifest.json`](backend/manifest.json) after every new backend image. The backend checks it every hour (through the GitHub API, so a new release shows up at once, not after the raw-file CDN expires) and shows a banner when a newer version exists; **Update** updates it through the host service (or the Docker socket). The result is stored in `/data/update.json` and shown under **Administration → Updates**. Without either, the banner shows the command to run on the host.

Mosquitto and Zigbee2MQTT are pinned to their major version (`eclipse-mosquitto:2`, `koenkk/zigbee2mqtt:2`); [`deploy/update.sh`](deploy/update.sh) updates the whole stack by hand when you can check the result – it is not meant for a nightly cron.

## Backend

Web UI and REST API on port 8000. Image: `ghcr.io/tlkounev/housecontrol-backend` (tags `latest`, `1.0.x`).

- **Home screen** is just tiles, in an order you choose: one tile per room, an outdoor temperature tile, and tiles that open Plans and Settings.
  - **Room tile:** room temperature, humidity in small print, and – coloured by mode when the AC is running – the mode and target temperature. Tapping it opens a control window with power, a large vertical slider for the desired temperature (16–30 °C), mode icons, a fan-speed slider, louver icons (fixed / swing up-down / left-right / both – the unit reports only which swing is on, not the vane angle, so the selected icon is animated rather than drawn at an angle) and the temperature the AC is currently set to, with what it is doing right now (heating / idle …): from the unit's reported power in W when it supports the power query (firmware 0.1.8+; units without it report 0), otherwise from the backend's thermostat phase or the unit's own temperatures. Back (browser or Android gesture) closes the window. Per room you choose whether the room temperature comes from the Zigbee sensor or from the AC's own indoor sensor (rooms without a sensor always use the AC).
  - **History chart** (button *Graf* in the room's control window and in its settings): room temperature, desired temperature, the target actually set on the AC (when sensor regulation shifts it) and shaded intervals when the AC was running (coloured by mode), with a crosshair tooltip, totals per mode and a list of on/off times; 24 h, 7 or 30 days, browsable back up to a month. The backend samples every room once a minute plus on every power/mode/target change and keeps 35 days in `/data/history.db` (SQLite).
  - Tiles are reordered by long-pressing and dragging them (on the home screen or in Settings → *Tiles*) and can be hidden there (the Settings tile always stays). The number of tiles per row (auto, 2, 3 or 4) is set per device in the same card. The outdoor tile shows the current weather icon instead of a name when the house location is set; the weather icon style (colour, outline, simple, white) is also chosen per device there.
  - **Temperature colour** (tile and room window) compares the room with its desired temperature (the away temperature while nobody is home): within ±1 °C green, colder blue, up to 2 °C warmer orange, more red.
  - **Outdoor tile:** tapping it lets you pick the source – the outdoor unit of any AC, any Zigbee sensor or the weather forecast for the house location (always listed; used by default when there is no AC; when the current-conditions request fails, the current hour of a cached forecast is used) – or several of them, which shows their average; its chart shows the selected sources over time. When the house location is set, the outdoor dialog also shows the current weather of the chosen forecast next to the measured temperature (icon, temperature, humidity, chance of precipitation, chance of thunder where the source provides it – Yr.no; other sources show only thunderstorm weather codes) and the forecast (36 hours hourly, 5 days, the full range by day folded) from a source picked under *Forecast*: ECMWF, ICON (DWD), ALADIN (CHMI, 3 days), GFS (all via Open-Meteo) or Yr.no (MET Norway, /complete). Each is fetched only when shown and cached for 30 minutes, Yr.no for 3 hours as MET Norway's terms require outside the Nordic region.
- **Regulation by the room sensor** (per room, *The air conditioner regulates by*):
  - *room sensor* (default, no hardware change): you set the desired **room** temperature and the backend works as a thermostat on the room sensor (±0.2 °C). While the room needs heat it sets the AC's target 5 °C (+1 °C per missing °C) above the desired temperature, so the AC keeps working although its own sensor under the ceiling reads several degrees warmer; once the room is warm enough it sets the target 3 °C below, so the AC rests. The AC works at least 8 minutes and rests at least 5 minutes between switches (no short cycles). With *Switch the air conditioner off when the room is warm* (per room, on by default, heating only) the AC is switched off instead of resting, because its fan would keep blowing unheated air, and on again when the room is 0.2 °C below the desired temperature; the UI still shows the heating as on. Without a fresh sensor reading it is switched on again and heats by its own sensor. While it waits, the backend is the only one who switches it on: without the backend or MQTT it stays off. Cooling works the same way mirrored; in auto/dry/fan the desired temperature is sent as is. Without a fresh sensor reading the AC is left alone. Targets are kept within what the unit accepts in its mode (e.g. heating 17–30 °C): the firmware reports that range only over HTTP, so the backend reads it from the module's `/api/status` (again after a week) and keeps it in `/data/config.json`; when it cannot read it, a target the unit answers with a higher one (up to 18 °C) is taken as the unit's minimum. Otherwise a target below the minimum would be sent again every 2 minutes.
  - **The AC's own infrared remote** (e.g. used by guests): the unit reports a change that no command of the backend explains (`app/remote.py`). Its temperature becomes the desired room temperature and everything holds until the next plan segment; the away temperature does not apply in that room meanwhile. Without a plan the AC is switched off after 4 hours (per module: module window → *Switch off after using the remote*, 1–24 h or never). A longer manual setting is only interrupted and comes back at the next segment. A change in the module's web page counts the same. Not recognized: a temperature equal to the one the backend has just set on the unit.
  - *Follow Me over IR*: the sensor temperature is sent to the module (`<module>/followme`) every 60 s and the backend switches *Follow Me* on in the module's settings automatically (and off for rooms that don't use it). Only works with the FOLLOW ME pad soldered.
  - *own sensor of the air conditioner*: the AC regulates by itself; the desired temperature is sent as its target.
- **Appearance:** *Liquid Glass* (used until a user chooses), *Simple*, *One UI*, *Material Expressive* and *Aurora*, each with its own shapes and animations, light and dark. Every user chooses his own in Settings. On a television and in a car they have no blur and no endless animations; the reduced motion of the system is respected.
- **Icons of tiles:** rooms, light tiles and vacuum cleaners can have an icon next to their name in Administration; the tile and the window it opens then show the text, the icon, or both. The tiles *Plans* and *Settings* can have another icon too. The same set of icons is offered for areas.
- **Televisions:** Google TV and Android TV through a [Homemote](https://github.com/tlkounev/homemote) server (plugin *Homemote*); the tile opens a remote with typing and input selection.
- **Cars:** a tile with the lock, doors and windows, fuel or battery, range and mileage (plugin *MyŠkoda*, official MyŠkoda Public API, for personal use only; the key is created in the MyŠkoda app and expires, a new one is entered in the car's settings). The car is only read, every 5 minutes. Where it is parked is shown only to administrators.
- **Notifications** in the Android app (0.1.30+): the tile *Notifications*, every user has his own. Ready-made groups (climate, lights, televisions, vacuum cleaner, leaving and coming home, car, unavailable devices, low batteries) and own rules: a room, device or car, a value and a limit or a state, how long it has to last, always or only when somebody / nobody is home, repeating and an own text. Quiet hours deliver without a sound. The text goes straight from the backend to the phone; a [push relay](relay/README.md) and Firebase only wake the phone up. Nothing has to be set up for it. With `PUSH_RELAY=off` the phone asks about every 15 minutes.
- **Lights in plans:** a light tile has segments that begin and end at a time or relative to sunrise / sunset, with brightness and white temperature, always or only when somebody / nobody is home. A manual change holds until the next beginning or end, or for a time chosen in the window of the light, as with heating; then the plan applies again, and without a plan the lights go off.
- **Planned cleaning:** in *Plans* a vacuum cleaner has days and times with suction and mopping; a run can be limited to the time when nobody is home (once a day in a time window), also with its own radius around the house – phones report only whether they are farther (Android app 0.1.29+). A started cleaning is always finished.
- **Motion sensors:** a tile with lights can have a motion sensor and a time. Between sunset and sunrise a motion turns the lights on, they go off that long after the motion ends. What was switched by hand (app, remote, wall switch) is left alone.
- **Switches in the wall** (e.g. SONOFF ZBMINI) are plugs: they can switch a heater, or – with *Ovládá světlo* in their detail – act as a light on a tile. A heater gets the same 60-minute auto-off as with other plugs when the firmware can do it; the log says when it cannot.
- **Televisions** with the app (Google TV) are listed among the user's devices by themselves, with the time of the last use; they never count for the presence. Removing one also signs it out.
- **Wall dimmers and remotes for lights** (Philips Hue dimmer switch): Administration → *Lights* → the tile → *Remote*. The dimmer controls all lights of the tile – power, brightness in 10 % steps or smoothly while held, and the last button of the second generation cycles warm, neutral and cold white. Works without internet; the backend has to run.
- **Heater on a switching plug**: the room sensor switches the plug (±0.2° around the desired temperature). Safety: a plug that can do it gets an auto-off of 60 minutes that the backend keeps renewing; without a fresh room temperature the plug is off. Support for vendors comes from **plugins** ([how to make your own](plugins/README.md)): *Administration → Devices → Add device* installs one from the catalogue, *Administration → Plugins → Upload plugin* one from a file. A plugin runs in a closed engine and reaches only the devices added to it. The plugins of the catalogue also come with the backend, so they install without the internet: *Tapo*, *Zigbee*, whose switching plugs appear by themselves, and *SLWF-01pro air conditioners* (state and control of the air conditioners; searching for the modules, their passwords, MQTT accounts and firmware are still in the backend).
- **Weekly schedules** per room as segments *from–to* with days, mode (or off), temperature and fan. Segments with the same days cover the whole day: adding 06:00–08:00 heating fills the rest of the day with *off* segments, which can be edited too (e.g. 18° at night); deleting a segment extends its neighbour. The active segment is applied once – also when its start was missed (backend restart, MQTT or module down, daylight saving): the backend remembers which segment it applied and applies the current one as soon as it can, so a manual change still lasts until the next segment. A timeline bar shows each day set. Plans with a single time from earlier versions are converted automatically (same behaviour). In the room window a time slider under the temperature (15 min steps up to 6 h, then 30 min up to 24 h, the end = permanently) sets how long a manual change lasts, with a countdown and dots where plan segments start (the next one snaps to "until the next segment"); rooms without a plan switch off when the time runs out. *Resume the schedule* goes back to the plan right away. Fan and louvers are two icon buttons showing their state; tapping opens a picker.
- **Login and users:** on first start the web UI asks you to create the first account (an administrator) – only from the home network, not through the tunnel; administrators add and remove users, reset their passwords and change roles (Administration → *Users*). Every user has his own login; afterwards every API call needs a login session (cookie, or `Authorization: Bearer <token>` returned by `/api/auth/login` for apps). Passwords are stored as scrypt hashes (computed off the event loop, two at a time); every attempt is counted before the check, 5 failed attempts lock the client address and 10 lock the user name for 5 minutes. Forgotten password of the only administrator: delete `/data/auth.json` and `/data/sessions.json` and create the account again. Roles: a *user* controls rooms, plans and manual holds and sets the radius of his own phones; everything about devices and the house – rooms, AC modules, Zigbee sensors, Tapo account, discovery, house location, house-wide presence, users, updates – is for *administrators*. The API description (`/docs`) is switched off. `AUTH=off` disables the login (trusted LAN only).
- **Sensors on tiles:** opened doors and windows, smoke and CO detectors, water leaks, motion, air quality (CO₂, NO₂, CO, PM2.5, VOC). One tile can hold more of them; its window has their state, batteries and history, the air a chart of the last 24 hours. The administrator adds them in Administration → Sensors. An alarm of smoke, CO or leaking water turns the tile red and sends a notification even in quiet hours; it does not replace the siren of the detector.
- **Scenes:** one tap sets lights (on/off, brightness, white), televisions, blinds, switches, fans, underfloor heating and rooms (mode, temperature) the way you prepared them, e.g. *Movie* or *Good night*. Administration → *Scenes*; a device you tick is filled in as it is right now. A scene runs from its tile, from the window of its room, from a widget, a panel, a button of a wall remote, or by itself at a time, sunrise or sunset (*Plans*), if you want only when somebody or nobody is home. What did not answer is named, the rest is set. Gates, locks, the sauna and the oven cannot be in a scene.
- **Tiles for the rest of the house:** Administration → *Device tiles*. Shades, blinds, awnings; underfloor heating, heat pump, water heater, ventilation, fan, air purifier, humidifier; washing machine, dryer, dishwasher, fridge, oven, microwave, hood, coffee maker, a plain switch; lawn mower, irrigation, pool, hot tub, sauna; solar panels, meters of electricity, water and gas, a car charger, a water tank. A tile can be prepared before its device exists – the same goes for windows, doors, gates and locks – and the device is chosen when a plugin adds it; name, icon and place stay. The switch works with every plug already now, the others wait for plugins ([the interface](plugins/README.md#blinds-garden-appliances-heating-and-meters)).
- **Panels:** a display on a wall or a desk – an e-reader (made for a Kindle Paperwhite), an old tablet, anything with a browser. Open `http://<backend>:8000/panel` on it and type the code it shows in *Settings → Panels* (administrators). A panel has its own list of tiles that exist anyway, no area is made for it and nothing is copied. It can do only what is on its tiles; gates and locks only when it is allowed to. The page is black and white, needs no modern browser and redraws only what has changed.
- **Gates, garage doors and locks** on tiles, with a question before opening or unlocking and a history of who did it. Everybody sees the state, but only administrators and users they choose may control them. Zigbee covers and locks work through the Zigbee plugin (not tested with real devices yet).
- **Demo** in the Android app: the button *Try the demo* opens an invented house that can be controlled, without any backend. It is the real web UI, made by [`android/demo`](android/demo/make.py) when the app is built.
- **Widgets** on the home screen of an Android phone (app 1.0.0+, backend 1.0.4+): one device (also a gate, a lock or sensors), several tiles, a TV remote, a car, a car on a map and the weather, any size from 1×1 up. Add them from the list of widgets of the phone and pick what they show. They look like the tiles, including the chosen look and dark mode; buttons act directly, a tap elsewhere opens the window of the tile. The map of a car is only for administrators. A widget is painted again after a tap, when something changes (needs notifications through Firebase; at most every 2 minutes, plain numbers every 15) and every half an hour. What they look like is up to the backend, [`backend/app/widgets.py`](backend/app/widgets.py), the app only paints it.
- **Languages:** every user chooses his own with the flag in Settings (or on the sign-in page); until then it is the language of the browser. Pages, messages, notifications, plugins of the catalogue and the windows of the Android app are translated. The program is written in Czech; [`backend/app/i18n/`](backend/app/i18n/) has a file for every other language. After a change of a page run `cd i18n && npm install && node extract.mjs`; the tests say which translations are missing. The log of the backend and the web page of the SLWF-01pro modules stay in Czech.
- **°C / °F:** Settings → *Temperature units*. Only the display changes (tiles, room window, charts, plans, away temperature); the backend, regulation, history and MQTT always work in °C – Zigbee2MQTT and the AC UART protocol deliver °C. In °F the desired temperature moves in 1 °F steps and is sent to the AC as the nearest 0.5 °C.
- **Settings and administration:** *Settings* has what concerns the app and the user (account, tiles and units, own devices and radius, the Android app); administrators open *Administration* from there. In it: rooms (add / edit / delete, sensor, regulation, heater plug), house location (address suggestions while typing via Photon / OpenStreetMap, fine-tune the pin on an OpenStreetMap map – administrators only – and set your own presence radius as a circle on the same map; the location adds the current weather and forecast from [Open-Meteo](https://open-meteo.com)), Tapo account, backend version and one-click update, account (password change, logout).
- **AC modules:** one table merging the modules known over MQTT with the LAN scan: state, indoor temperature, IP (link to the module UI), firmware version compared with the newest release on GitHub and an **Update** button: the backend downloads the release from GitHub (checked against the MD5 in the manifest, cached in `/data/firmware`) and uploads it to the module's `/update` over the home network, so the module needs no HTTPS of its own (its memory is too tight for that next to normal operation); the module accepts only a file signed with the project key (firmware 0.1.10+). When the backend cannot get the manifest or the file from GitHub, the update fails with a message; it never falls back to the module's own HTTPS download. Module discovery is an HTTP scan of a LAN range with one-click (or automatic) MQTT broker setup; it works from a normal Docker bridge network, no host networking or multicast needed.
- **Module settings without the module's own web UI:** clicking a module opens its settings through the backend – name, hostname, beeper, MQTT, web password (the backend remembers it for that module), Follow Me timing, debug log, daily update check – plus the AC's display (lit / permanently off – remembered by the module, which turns it off again whenever the unit lights it), louvres and preset, the module log, restart and firmware update. *Follow Me on/off* is not offered there because the backend sets it from the room's regulation.
- **Sensors** come from plugins; for Zigbee it is the plugin *Zigbee* (Zigbee2MQTT), which older installations get by themselves on the update. **No need to open Zigbee2MQTT:** **+ Add sensors** opens pairing (`permit_join`) and shows joining devices and their interview result, so a new sensor can be named right away; clicking a sensor opens its dialog: rename (the name changes in Zigbee2MQTT and rooms follow), the device's own settable features (e.g. calibration, display options – whatever the sensor exposes) and the Zigbee2MQTT device options; the trash icon removes it. The last values of every sensor are kept in `/data/sensors.json`, so battery sensors that report only every few minutes show their values right after a backend restart.
- **Firmware download:** `/firmware/slwf01pro-<version>.bin` serves the newest firmware from GitHub (cached) for the first manual upload.
- Configuration is stored in `/data/config.json`.

| Variable | Default | Meaning |
|---|---|---|
| `MQTT_HOST` / `MQTT_PORT` | `mosquitto` / `1883` | MQTT broker |
| `MQTT_USER` / `MQTT_PASSWORD` | – | broker credentials (`HC_MQTT_*` from `.env`, written by `hc-host.sh install`) |
| `Z2M_BASE_TOPIC` | `zigbee2mqtt` | only for upgrades from versions before 0.1.81: base topic handed over to the Zigbee plugin (now a setting of the plugin) |
| `TZ` | `Europe/Prague` | time zone for schedules |
| `TRUSTED_PROXIES` | loopback + the container's default gateway | reverse proxies (cloudflared) whose `CF-Connecting-IP` / `X-Forwarded-For` are believed; a client in the LAN cannot fake its address for the login lock. Add the address of cloudflared if it runs in its own container |
| `HOME_NETS` | the module-search subnet, else /24 around the modules' addresses | the home network: logins from it are never slowed down, the first account can be created only from it, and a phone report from it counts as "home". Other private addresses (VPN, Docker networks) do not count |
| `ALLOW_REMOTE_SETUP` | – | `1` allows creating the first account through the tunnel (by default only from the home network) |
| `AUTH` | `on` | `off` disables the built-in login |
| `API_TOKEN` | – | optional static token for scripts (`Authorization: Bearer …`), accepted in addition to the login |
| `FOLLOWME_INTERVAL` | `60` | seconds between Follow Me re-sends |
| `SENSOR_MAX_AGE` | `3900` | older sensor readings are ignored (regulation, Follow Me, heater, history); battery sensors report a stable temperature only about hourly |
| `PUSH_RELAY` | the relay of the author of the app | address of the [push relay](relay/README.md) that wakes phones when there is a notification; it gets only the push addresses of the phones, never the text. `off` = phones ask every 15 minutes |
| `FIRMWARE_MANIFEST_URL` | this repo's `firmware/manifest.json` | firmware source |
| `DISCOVERY_INTERVAL` | `600` | seconds between automatic module scans |
| `BACKEND_MANIFEST_URL` | GitHub `backend/manifest.json` | where the newest backend version is published |
| `HOST_STATUS_DIR` | `/host` | results of the host service (`host-status/` mounted read-only) |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | Docker API socket for one-click updates on hosts without `hc-host.sh` (optional; the backend then runs as root) |
| `UPDATE_CHECK_INTERVAL` | `3600` | seconds between checks for a new backend version |
| `MODULE_HTTP_PORT` | `80` | HTTP port of the modules |

REST API (JSON): `GET /api/overview`, `GET /api/acs`, `POST /api/acs/{id}/control` (`{"power":true,"mode":"heat","target":22}`), `GET /api/sensors`, `GET|POST /api/rooms`, `PUT|DELETE /api/rooms/{id}`, `PUT /api/rooms/{id}/schedule`, `GET /api/firmware`, `GET|PUT /api/discovery`, `POST /api/discovery/scan`, `POST /api/discovery/configure`, `POST|GET /api/modules/{ip}/firmware-update` (start / job state), `GET /api/modules/{ip}/status`, `GET /api/zigbee`, `POST /api/zigbee/permit_join` (`{"time":254}`), `POST /api/sensors/{name}/rename` (`{"name":"…"}`), `POST /api/sensors/{name}/remove`, `POST /api/rooms/{id}/control` (`{"target":21.5,"power":true,"mode":"heat","heater":true}`), `GET /api/rooms/{id}/history?hours=24&end=<unix time>`, `GET /api/outdoor/history`, `GET|PUT /api/location` (PUT admin), `GET /api/geocode?q=…`, `GET /api/weather/forecast?source=ecmwf|icon|aladin|gfs|yr`, `GET|PUT /api/tapo`, `POST /api/tapo/test`, `GET|PUT /api/modules/{ip}/settings`, `POST /api/modules/{ip}/reboot`, `GET /api/modules/{ip}/logs`, `POST /api/sensors/{name}/set` and `/options`, `GET|PUT /api/presence`, `POST /api/presence/devices`, `DELETE /api/presence/devices/{id}`, `GET /api/presence/config` and `POST /api/presence/report` (phone token), `GET|PUT /api/notify`, `POST /api/notify/test`, `POST /api/notify/devices`, `DELETE /api/notify/devices/{id}`, `POST /api/notify/pull` (phone token), `PUT /api/ui`, `GET /api/auth/status`, `POST /api/auth/setup|login|logout|password`, `GET /api/updates?refresh=1` (backend, firmware and app versions; GitHub asked at most once a minute), `POST /api/backup`, `GET /api/backup/{id}`, `POST /api/backup/restore`, `GET /api/logs` (last backend log lines, admin), `POST /api/rooms/{id}/hold` (`{"hold":"next"|30|"forever"|"resume"}`), `GET /api/backend`, `POST /api/backend/update`, `GET /api/info`. 

## Remote access (Cloudflare Tunnel)

The site is behind CG-NAT, so nothing can connect in. `cloudflared` on the Docker host opens an outbound tunnel and Cloudflare publishes the services as ordinary HTTPS on your own domain: reachable from anywhere, including corporate networks behind a proxy, without any VPN client.

1. Add your domain to Cloudflare (Free plan).
2. **Networking → Tunnels → Create tunnel** and install the connector on the host with the command shown.
3. **Zero Trust → Access controls → Applications**: create a self-hosted application for each hostname with an *Allow* policy for your e-mail (One-time PIN). Do this **before** adding routes, Zigbee2MQTT has no login of its own.
4. In the tunnel, **Routes → Add route → Published application**:
   - `<domain>` (apex, empty subdomain) → `http://localhost:8000` (backend; use the host port you mapped, e.g. 8100 if 8000 is taken)
   - `z2m.<domain>` → `http://localhost:8080`
   - `ssh.<domain>` → `ssh://localhost:22`

SSH clients connect through `cloudflared access ssh`: OpenSSH with `ProxyCommand`, or SecureCRT with *Global Options → Firewall → Proxy Command*.

## Android app

[`android/`](android/) is a small native app (Kotlin, the only third-party library is Firebase Cloud Messaging, Android 8+) that shows the backend's web UI in a WebView, so it always matches the backend version. Nobody types the backend's address into a phone: an administrator sets the public address once (Administration → *Users* → *Public address*, prefilled with the domain used through the tunnel and checked that it leads to this backend) and sends an invitation (*Invite* next to a user: QR code or link). The link opens the page `/pozvanka`, which offers the APK and opens the app with the address filled in (`housecontrol://server?u=…`, the app always asks before using it); the invitation contains no password. Phones already in use take over a changed public address from the backend. Without an invitation the address can be typed in on first start; connecting to a different server forgets the login, the home address and the presence token of the previous one. The address in the home network is not typed in: the backend learns it from logged-in requests that come straight from the home network (Host header; `lan` in `config.json`) and the web UI hands it to the app with a key. When that address answers and proves it knows the key (`/api/lan/proof`, so the login is never sent to a stranger on the same private address in another network), the app uses it, otherwise the public one; it re-checks when the phone changes networks, so routers without NAT loopback / DNS doctoring are no problem. The login is carried over between the two addresses. Cloudflare Access and the backend login keep their cookies, so you sign in once per session lifetime – the Access session duration is set on the Access application. Links to other sites open in the browser. Inside the app, Settings shows an extra card with the app version, a manual update check and the server address. The app checks for a new version every time it is opened or comes back to the foreground (at most once a minute); the web UI also checks backend, app and module firmware versions whenever it is opened or the home page is shown and shows a banner for each available update.

**Google TV / Android TV:** the same APK runs on a TV (install it from a file) and has its own entry on the home screen. The arrows of the remote move between the controls, OK presses them, Back closes a window or returns to the tiles; in the window of a room up and down set the temperature, left and right leave the slider. A TV takes no part in presence.

**Android Auto (Android 15+):** the same tiles on the screen of a parked car; Android Auto closes the app when the car moves. Turn on *Unknown sources* in the developer settings of Android Auto (Android Auto settings → tap *Version* ten times → ⋮ → Developer settings), then *Customize launcher* → Housecontrol. For Android Auto to list it, the app has to say it is a game, so some phones show it among games.

**Presence (nobody home → lower temperature):** after the first login in the Android app the user names the phone, which registers it (rename or remove it in Administration → *Presence*; administrators see every user's phones). Every user sets his own radius around the house (the house location comes from *House location*); the away temperature is shared, and every room can have its own (room settings; empty = the shared one). The app asks for location permission ("Allow all the time" is needed to notice leaving with the app closed), registers a platform proximity alert (no Google services) and reports only "home / away" with the phone's own token. When **all** added phones are away, every room that heats (AC in heat mode or heater plug, whatever its regulation) uses the away temperature if it is lower than its own; when one phone returns, the rooms go back. Cooling is left alone. A phone counts as home when its position is within the radius, otherwise away. The position comes from the platform fused provider when available; both "entering" and "leaving" alerts are confirmed with a fresh position (an unconfirmed "leaving" is trusted, an unconfirmed "entering" is not – coming home is also noticed through the home network), and the 15-minute heartbeat measures a fresh position too. Home/away is sent only right after a fresh position check; network changes and the heartbeat otherwise send only a ping (`POST /api/presence/report` without `home`), which never changes the state or restarts the away delay. In the app, the map in Settings also shows this phone's last position and distance, with a button to check it now. The dialog that names the phone offers sharing its position with the server (administrators see it on the map) already ticked (changeable any time in Settings → *My devices*, only in the app); without it the position stays on the phone, with it each report carries the last position check (about every 15 minutes) and administrators see the phone on the house map with its age and accuracy; other users never get it. Turning it off removes the position from the backend. Reports are sent by a JobScheduler job and retried until they get through; the home address is tried first, then the public one. Every 15 minutes (and on a network change while the app is open) the app sends its state again; a report that reaches the backend straight through the home network (no tunnel headers, private address) counts as "home" for 25 minutes whatever the position says – when only the public address works the app sends `lan: false`. A phone silent for 12 hours is left out, a phone that has never reported counts as home, and "nobody home" must last 3 minutes (Administration → *Presence* → *Lower after*, 0–120 min; kept across restarts) before the rooms are lowered; coming home applies at once.

**Home / away icon:** the app icon shows a small green house badge while the phone is home (inside the radius at its last position check, or on the home network within the last 25 minutes – as the backend sees it) and the plain icon otherwise. The manifest has two launcher entries (activity aliases `.MainActivity` and `.MainActivityHome`) and the app enables exactly one; it switches only while the app is not on screen, because a launcher change can close it. `.MainActivity` is the launcher entry of older versions, so the icon on the home screen stays after the update. The icon opens the app through a small pass-through activity (`LaunchActivity`): Android removes tasks started through a disabled launcher entry from Recents, so the app's own task must not be started by it directly.

Behind Cloudflare Access the invited person must pass Access to see `/pozvanka`, and the check of the public address cannot succeed (save it anyway).

If the public address is behind Cloudflare Access, add a second Access application for the path `/api/presence/` of that hostname with a **Bypass** policy (Everyone), so reports also get through when the app's Access session has expired; the endpoints `/api/presence/config` and `/api/presence/report` accept only a phone token. The same goes for `/api/notify/pull` (notifications). Android's battery optimisation can delay alerts – set the app to *Unrestricted* battery use if reports arrive late.

**Updates:** CI builds a signed APK on every change in `android/`; a new number in `android/VERSION` creates the release `app-v<version>` and updates [`android/manifest.json`](android/manifest.json). The app checks that manifest whenever it is opened or comes back to the foreground (at most once a minute), offers the new version, downloads it from the GitHub release, verifies its SHA-256 and installs it over the current one. The first time, Android asks you to allow the app to install updates; on Android 12+ later updates usually install without another confirmation.

**Signing:** the release key is a PKCS#12 keystore stored only in the repository's Actions secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`. Every version must be signed with the same key, otherwise Android refuses to install it as an update. In a fork, create your own key and secrets (local builds without them are signed with the debug key).

## Versioning and builds

New versions are numbered `1.0.x` (older ones `0.1.x`). GitHub Actions tests the backend and builds its multi-arch image on every push to `main` (`latest` + version from `backend/VERSION`). The firmware is built on every push too; a new version number in `firmware/VERSION` creates a release with `slwf01pro-<version>.bin` and updates `firmware/manifest.json`, which the modules use to find new versions. The Android app works the same way with `android/VERSION`, the `app-v<version>` release and `android/manifest.json`; the backend announces itself through `backend/manifest.json`. To use your own fork as the update source, set the manifest URL in the module's settings.

## Third-party code

Icons of tiles and areas come mostly from [Lucide](https://lucide.dev) (ISC, `backend/app/static/vendor/lucide/LICENSE`). The web UI bundles [Leaflet](https://leafletjs.com) 1.9.4 (BSD-2-Clause, `backend/app/static/vendor/leaflet/LICENSE`) for the house-location map and weather icons from [Meteocons](https://github.com/basmilius/weather-icons) by Bas Milius (MIT, `backend/app/static/vendor/meteocons/LICENSE`; the multi-colour "simple" set is generated from the monochrome icons by `backend/scripts_simple_icons.py`). Map tiles come from OpenStreetMap (© OpenStreetMap contributors), address suggestions from [Photon](https://photon.komoot.io) by komoot, forecasts from [Open-Meteo](https://open-meteo.com) and [MET Norway](https://api.met.no).
