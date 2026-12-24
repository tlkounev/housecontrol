# Firmware for the SLWF-01pro v2.1 (Midea air conditioners)

Own firmware for the SMLIGHT SLWF-01pro v2.1 dongle (ESP8266, ESP-12E). It replaces the factory ESPHome, controls a Midea unit over UART and
needs neither a server nor Home Assistant.

- Web UI (in Czech): control, settings, firmware update and log.
- REST API for your own backend.
- MQTT is optional. It turns on as soon as you fill in the broker address.
- Configurable device name (diacritics allowed) and hostname. The hostname is used for DHCP, mDNS, the AP, the MQTT client ID and the topic.
- OTA updates through the web. Fallback AP with a captive portal.
- Follow Me: the unit can regulate by the temperature of an external sensor, which the firmware sends to it through the IR pad.
- Humidity is shown only when the unit reports it in its autoconf. Consumption is not shown at all.

## Building

You need [PlatformIO](https://platformio.org/install/cli), either the CLI or the VS Code extension.

```bash
cd firmware
pio run
```

The result is `.pio/build/slwf01pro/firmware.bin`. Ready-made files are also in GitHub Releases (a new release is made by changing the version in
`firmware/VERSION`).

The libraries are downloaded automatically:

- MideaUART: the remcom fork, pinned to a commit.
- PubSubClient 2.8.
- ArduinoJson 7.

The platform is `espressif8266` (Arduino core 3.1.x). It is compiled as C++20, which MideaUART requires.

## First upload (from the factory ESPHome)

1. Open the module's web UI (for example `http://10.0.0.202`).
2. At the bottom, in the section **OTA Update**, choose `firmware.bin` and upload it. The module restarts.
3. The firmware tries to take over the Wi-Fi stored in the SDK. ESPHome usually does not store it there, so expect the other case:
   - The AP **`klima-xxxxxx`** appears. The last 3 bytes come from the MAC address. The password is `slwf01pro`.
   - After connecting, the captive portal opens. If it does not, go to `http://192.168.4.1`.
   - In the tab **Settings** fill in the Wi-Fi and choose a hostname, for example `klima-livingroom` or `klima-bedroom`. The displayed name can be
     "Living room". Save, the module restarts.
4. The module is then available at `http://klima-livingroom.local`. It also stays available at its IP address from DHCP: the MAC does not change, so a
   reservation in the router keeps working.

Further updates are done in the tab **Firmware**:

- **Update from GitHub:** the check reads `firmware/manifest.json` from the repository (HTTPS with certificate verification). When there is a newer
  version, the installation downloads it from GitHub Releases, verifies the MD5 from the manifest and only then activates it and restarts the module. Without
  MQTT the module can check once a day by itself, but it only announces the version (in the UI and in the MQTT state `update`) and does not install it. With
  MQTT the backend decides about checks and the module does not restart itself for them.
- **Manual upload** of a `.bin` file (`POST /update`).

**Signed updates.** When the repository contains `firmware/signing/public.pem`, the firmware includes it and accepts only a file signed with the matching private
key (RSA-2048, SHA-256, the format of `signing.py` from the Arduino core: data + signature + signature length). This applies to uploads from the web and to
updates from GitHub. CI signs with the secret `FW_SIGNING_KEY` and verifies the signature with the public key before a release. A signed file can also be
uploaded to older versions and over USB.

The source of updates (the manifest address) can be changed in the settings, for example to your own fork.

**Fallback AP.** The module keeps connecting to Wi-Fi all the time, the AP is only added to it:

- no stored Wi-Fi (first setup, the Wi-Fi from ESPHome does not work for 30 s): AP with the default password `slwf01pro`,
- the stored Wi-Fi is unavailable for 15 minutes (changed password, another router): AP with the **device password**. It is random, made on the first start, and shown
  in the module's settings and in the backend (Administration → Modules → module settings),
- holding the button for 3 s: AP with the default password.

As soon as Wi-Fi works and nobody is connected to the AP, the AP turns itself off after 30 s.

**Access to the web.** The module answers only to its IP address, `hostname` and `hostname.local` (also `.lan`, `.home`, `.localdomain`, `.home.arpa`,
`.internal`) – protection against DNS rebinding. Writes (POST) with an `Origin` header of another page are refused, so a foreign website open in the browser
cannot send them.

## The button on the module

- Held for 3–9 s and released: fallback AP with the default password `slwf01pro`, and until a restart the module also accepts **unsigned** firmware (rescue
  without USB in case the signature breaks).
- Held for 10 s: factory reset. Wi-Fi, name and MQTT are deleted and the module starts as an AP.

## Rescue over USB-C

When a new upload fails and the module does not start:

1. Take the module out of the air conditioner.
2. Hold the button and connect USB-C.
3. Upload the firmware with `esptool.py` or the SMLIGHT web flasher:

```bash
esptool.py --port /dev/ttyUSB0 --baud 460800 write_flash 0x0 .pio/build/slwf01pro/firmware.bin
```

Or `pio run -t upload`. The serial log is on the same port, 115200 Bd.

## REST API

When a web password is set, all calls except `/api/hello` need HTTP Digest authentication with the user `admin`.

| Method | Path | Description |
|---|---|---|
| GET | `/api/hello` | Without a login: `device`, `fw`, `hostname`, `auth` (a password is set). The backend recognizes the module by it before it sends a password. |
| GET | `/api/status` | The complete state (see below) |
| POST | `/api/control` | Command, JSON (see below) |
| POST | `/api/followme` | `{"temp": 21.4}`: temperature for Follow Me |
| GET/POST | `/api/settings` | Settings. The Wi-Fi, MQTT and web passwords are not returned, only a flag `*_set`; the password of the fallback AP (`ap_pass`) and `signed_updates` are. |
| GET | `/api/wifi/scan` | Wi-Fi scan. Returns 202 while the scan is running. |
| GET | `/api/logs?since=N` | Log from the sequence number N |
| POST | `/api/reboot` | Restart |
| POST | `/api/factory-reset` | Factory reset |
| POST | `/api/update/check` | Check GitHub (restart into the update mode, ~20 s) |
| POST | `/api/update/install` | Install the version found by the check; since 0.1.10 optionally with JSON `{"version","url","md5","size"}` from the manifest known to the backend – the module then does not ask GitHub |
| GET | `/api/update/log` | Log of the last update mode (text) |
| POST | `/update` | OTA, multipart with the field `firmware` (with a key only a signed file) |

### Command (`/api/control`, MQTT `…/set`)

Send any combination of the fields:

```json
{"power": true, "mode": "heat", "target": 22.5, "fan": "auto", "swing": "vertical", "preset": "none"}
```

- `power`: `true`/`false`, or `"on"`/`"off"`. Switching on without `mode` restores the last mode.
- `mode`: `off`, `auto`, `cool`, `dry`, `heat`, `fan_only`.
- `target`: rounded to 0.5 °C and cut to the range the unit reports. Without autoconf the range is 17–30 °C.
- `fan`: `auto`, `silent`, `low`, `medium`, `high`, `turbo`.
- `swing`: `off`, `vertical`, `horizontal`, `both`.
- `preset`: `none`, `sleep`, `eco`, `turbo`, `freeze_protection`.
- `display`: `false` = the display stays off (the choice is stored; when the unit lights it after being switched on, the module turns it off again), `true` = lit.
  `display_toggle`: `true` reverses the choice. In the state the choice is `display_off` and the real state of the display is `display`.

When the unit is still processing the previous command, the new one is not lost. It waits in a queue and is merged with further ones.

### State (`/api/status`, MQTT `…/state`)

```json
{"name":"Living room","hostname":"klima-livingroom","fw":"0.1.0","link":true,
 "power":true,"mode":"heat","target":22.5,"indoor":21.0,"outdoor":4.0,
 "fan":"auto","swing":"off","preset":"none","beeper":false,
 "followme":{"enabled":true,"active":true,"temp":21.4,"age":35},
 "wifi":{"connected":true,"ssid":"…","rssi":-58,"ip":"10.0.0.202","ap":false},
 "mqtt":"connected","uptime":12345,
 "caps":{"ok":true,"modes":["auto","cool","heat","dry","fan_only"],"swing":["off","vertical"],
         "presets":["none","sleep","eco","turbo"],"fan":true,"min":17,"max":30}}
```

`link` says whether the unit has answered over UART in the last 15 s. `humidity` appears only with units that report it. MQTT gets the state without `caps`.

## MQTT

The base topic is the hostname. It can be changed in the settings.

| Topic | Direction | Content |
|---|---|---|
| `<base>/state` | module → | JSON of the state. Retained, sent on a change and otherwise every 60 s. |
| `<base>/availability` | module → | `online` / `offline`. Retained, `offline` is the LWT. |
| `<base>/set` | → module | JSON of a command, the same as in REST |
| `<base>/followme` | → module | The temperature as a plain number, for example `21.4` |

Without an available broker the firmware keeps working normally. It tries to connect again, the interval grows from 10 s up to 2 min.

## Follow Me

With Follow Me the unit regulates by the temperature you send to it, not by the sensor in its evaporator.

1. Connect the pad **FOLLOW ME** on the SLWF-01pro v2.1 to the unit's IR receiver according to the SMLIGHT instructions.
2. In the settings turn on sending the temperature to the unit through the IR pad.
3. The backend sends the temperature with `POST /api/followme` or MQTT `<base>/followme`, best on every change of the sensor.

What the firmware does with the temperature:

- It is sent as a whole number from 0 to 37 °C. The unit does not know other values.
- A changed value is sent at once, at most every 5 s.
- The temperature is repeated every 2 minutes, otherwise the unit returns to its own sensor.
- When the backend sends no new value for longer than the set timeout (600 s by default), the repeating stops and the unit returns to its own sensor.

Turn on the inverted output only when the unit does not react with the default setting.

## Structure

```
platformio.ini
src/main.cpp         – Wi-Fi/AP, web, REST, MQTT, control of the unit, Follow Me
src/settings.*       – settings in LittleFS (/config.json)
src/logbuf.*         – ring log for the web + Serial
src/github_update.*  – update from GitHub
src/display_guard.h  – keeps the unit's display off
src/followme_ir.*    – Midea Follow Me IR frame (bit-bang, no carrier)
src/web_ui.h         – web UI
```
