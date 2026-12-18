# housecontrol

Self-hosted control of Midea air conditioners and home sensors — no cloud, no Home Assistant, no ESPHome.

**[⬇ Download firmware 0.1.5 (slwf01pro-0.1.5.bin)](https://github.com/tlkounev/housecontrol/releases/download/fw-v0.1.5/slwf01pro-0.1.5.bin)** · [all releases](https://github.com/tlkounev/housecontrol/releases)

## Overview

```
Midea AC --UART-- SLWF-01pro (this firmware) --Wi-Fi / MQTT--+
                                                             |
Zigbee sensors -- SLZB-06Mg26U --TCP 6638--> Zigbee2MQTT --> Mosquitto <-- backend (planned)
                                                             |
                     Docker host (Orange Pi, NAS or any Linux box)
                                                             |
                     cloudflared --> Cloudflare Tunnel --> https://<your domain>
```

| Part | Status | Location |
|---|---|---|
| Firmware for SMLIGHT SLWF-01pro v2.1 (ESP8266) | 0.1.x | [`firmware/`](firmware/) |
| Docker stack: Mosquitto + Zigbee2MQTT | running | described below |
| Backend: automation, Follow Me, web UI, REST API | planned | `backend/` |
| Android app | planned | `android/` |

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
- Midea *Follow Me* over the IR pad: the AC regulates by an external room temperature.

### First installation (from the factory ESPHome firmware)

1. Download the `.bin` above.
2. Open the module's web page (its IP address) and upload the file in **OTA Update**. The page reports *Update Successful!* and the module reboots.
3. The module usually does **not** rejoin your Wi-Fi, because ESPHome does not store the credentials where this firmware can read them. About 30 s after boot it opens an access point **`klima-xxxxxx`** (last 3 bytes of the MAC), password **`slwf01pro`**.
4. Connect to it. The captive portal opens, otherwise go to `http://192.168.4.1`. In **Settings** enter your Wi-Fi, a hostname (e.g. `klima-living`) and a display name, then save. The module reboots and joins your network.

Later updates: the **Firmware** tab can check GitHub and install a newer release with one click. Because HTTPS needs ~30 kB of RAM, which the ESP8266 does not have free during normal operation, both actions run after a short reboot into a minimal "update mode" (Wi-Fi only) and the module then reboots back; the AC keeps running on its own (the image is verified against the MD5 from [`firmware/manifest.json`](firmware/manifest.json) before it is activated). It optionally checks once a day and only notifies. Manual upload of a `.bin` is available in the same tab, or at `http://<module>/update`. Holding the module's button for 10 s resets all settings. REST API, MQTT topics and recovery over USB-C are described in [`firmware/README.md`](firmware/README.md) (Czech).

## Docker stack

Mosquitto (MQTT broker) and Zigbee2MQTT. All configuration lives in files and volumes next to `docker-compose.yml`, nothing is tied to the host, so the folder can be moved to another machine as is.

`docker-compose.yml`:

```yaml
services:
  mosquitto:
    image: eclipse-mosquitto:2
    restart: unless-stopped
    ports: ["1883:1883"]
    volumes:
      - ./mosquitto/config:/mosquitto/config
      - ./mosquitto/data:/mosquitto/data

  zigbee2mqtt:
    image: koenkk/zigbee2mqtt:latest
    restart: unless-stopped
    depends_on: [mosquitto]
    ports: ["8080:8080"]
    environment: [TZ=Europe/Prague]
    volumes:
      - ./z2m:/app/data
```

`mosquitto/config/mosquitto.conf`:

```
listener 1883
allow_anonymous true
persistence true
persistence_location /mosquitto/data/
```

`z2m/configuration.yaml` for the SLZB-06Mg26U over the network:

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

Give the coordinator a fixed IP (DHCP reservation) and start everything with `docker compose up -d`.

## Remote access (Cloudflare Tunnel)

The site is behind CG-NAT, so nothing can connect in. `cloudflared` on the Docker host opens an outbound tunnel and Cloudflare publishes the services as ordinary HTTPS on your own domain: reachable from anywhere, including corporate networks behind a proxy, without any VPN client.

1. Add your domain to Cloudflare (Free plan).
2. **Networking → Tunnels → Create tunnel** and install the connector on the host with the command shown.
3. **Zero Trust → Access controls → Applications**: create a self-hosted application for each hostname with an *Allow* policy for your e-mail (One-time PIN). Do this **before** adding routes, Zigbee2MQTT has no login of its own.
4. In the tunnel, **Routes → Add route → Published application**:
   - `z2m.<domain>` → `http://localhost:8080`
   - `ssh.<domain>` → `ssh://localhost:22`

SSH clients connect through `cloudflared access ssh`: OpenSSH with `ProxyCommand`, or SecureCRT with *Global Options → Firewall → Proxy Command*.

## Versioning and builds

Everything is versioned `0.1.x`. GitHub Actions builds the firmware on every push; a new version number in `firmware/VERSION` creates a release with `slwf01pro-<version>.bin` and updates `firmware/manifest.json`, which the modules use to find new versions. To use your own fork as the update source, set the manifest URL in the module's settings.
