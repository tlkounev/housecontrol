# Plugins

A plugin adds support for devices of one vendor. It is a single JavaScript file; an administrator installs it from the
catalogue or uploads it in the web UI or the app (Nastavení → Administrace → Zařízení → Přidat zařízení). Kinds of devices: `plug` (a switching
plug for heating), `sensor` and `ac` (an air conditioner).

## What a plugin can and cannot do

It runs in a closed QuickJS engine in its own process on the backend, with no files, network, timers or system calls –
only the object `hc` below. Connections are made by the backend, only

- to the devices the administrator added (fields of type `host`), on the ports in `device_ports`,
- to the hosts in `internet_hosts`, over https on port 443,
- to MQTT topics through the backend's broker: it reads `mqtt_topics` and publishes to `mqtt_publish` (when missing, to the
  same topics); never to the backend's own `housecontrol/…`.

Never to the backend's own machine (loopback). Redirects are not followed. The administrator sees all of this before the
installation and confirms it with their password; an update shows what is new. Memory is limited to 32 MB, and a plugin that
computes for more than 5 s without a break is stopped (and started again by the next call).

## The file

It starts with its description as JSON in a comment:

```js
/* housecontrol-plugin
{
  "api": 1,
  "id": "mujplug",                    // a-z 0-9 -
  "name": "Můj plug",
  "version": "1.0.0",
  "author": "…", "description": "…",
  "kinds": ["plug"],
  "device_ports": [80],
  "internet_hosts": [],
  "settings": [{"key": "password", "label": "Heslo", "type": "secret", "hint": "…", "required": true}],
  "device": [{"key": "host", "label": "IP adresa", "type": "host"}]
}
*/
definePlugin({
  plug: {
    async state(ctx) {
      const r = await hc.http({url: `http://${ctx.device.host}/relay/0`});
      return {on: r.json().ison, auto_off: false, model: "…", name: "…"};
    },
    async set(ctx, on, {auto_off}) {
      await hc.http({url: `http://${ctx.device.host}/relay/0?turn=${on ? "on" : "off"}`});
      return {on, auto_off: false};
    },
  },
});
```

(The real description must be plain JSON, without the comments shown here.) `settings` are filled in once for the plugin,
`device` for every device; types: `text`, `secret` (never shown again), `host`, `number`, `topic`. Values arrive as strings in
`ctx.settings` and `ctx.device`.

`state` and `set` return `{on, auto_off, remain, model, name}`: `auto_off` says whether the plug can switch itself off after
a time. When it can, `set` must arrange it for the given number of minutes (`null` = never) and return the remaining seconds
in `remain`. This is the safety for a heater when the backend stops working. Throw an `Error` with a readable text when
something fails; the administrator sees it.

## hc

- `await hc.http({method, url, headers, body, timeout})` → `{status, headers, body, text(), json()}`; body = string or bytes,
  timeout in ms (20 s at most), the answer up to 1 MB. Cookies are yours to handle (`headers["set-cookie"]`).
- `await hc.mqtt.publish(topic, payload, {retain})`; objects are sent as JSON
- `hc.sensors`, `hc.plugs`, `hc.pairing`, `hc.status` – see below
- `await hc.sleep(ms)`, `hc.log(…)` (backend log)
- bytes are `Uint8Array`: `hc.bytes(text)`, `hc.text(bytes)`, `hc.concat(…)`, `hc.toHex`, `hc.fromHex`, `hc.base64`, `hc.fromBase64`
- `hc.random(n)`, `hc.md5`, `hc.sha1`, `hc.sha256`, `hc.sha512`, `hc.hmacSha1(key, data)`, `hc.hmacSha256(key, data)`,
  `hc.aesCbcEncrypt(key, iv, data)`, `hc.aesCbcDecrypt(key, iv, data)` (PKCS#7 padding)

## MQTT, sensors, pairing

A plugin with `mqtt_topics` runs all the time and gets `mqtt.message(ctx, topic, text)` for every message; after a restart
the broker sends it the retained ones again. `{key}` in a topic is a setting of type `topic`, `mqtt_skip` leaves topics out:

```json
"mqtt_topics": ["{topic}/#"], "mqtt_skip": ["{topic}/bridge/logging"],
"settings": [{"key": "topic", "label": "…", "type": "topic", "default": "zigbee2mqtt"}]
```

- `hc.sensors.replace([{name, uid, model, vendor, description, features, options, option_values}])` – the complete list of
  sensors. `uid` is permanent: the same uid under a new name is a renamed sensor and its rooms follow.
- `hc.sensors.update(name, {temperature, humidity, battery, …})` – new values, temperature in °C
- `features` and `options` are lists of `{property, label, type: "numeric"|"binary"|"enum", value_min, value_max, value_step,
  values, value_on, value_off, unit, description}` the administrator can set; the backend then calls `sensor.set(ctx, name,
  property, value)` or `sensor.option(…)`. Also `sensor.rename(ctx, from, to)` and `sensor.remove(ctx, name, force)`.
- `hc.plugs.replace([{uid, name, model}])` – plugs the plugin finds by itself; `plug.set` gets `ctx.device.uid`
- `"pairing": true` in the description and `pairing.start(ctx, seconds)` (0 = stop); report with `hc.pairing.status({version, until})`
  (until in ms since 1970, 0 = off) and `hc.pairing.event({type, name, uid, status, model, vendor, description})`, where type is
  `device_joined` or `device_interview` and status `successful` or `failed`
- `hc.status(ok, text)` – shown in Administrace → Stav

`zigbee2mqtt.js` is a complete example.

## Air conditioners

- `hc.acs.update(id, state)` – the complete state on every change; `id` is permanent (letters, digits, `_.-`, one `/`).
  Required: `power` (boolean) and `mode` (`heat`, `cool`, `auto`, `dry`, `fan_only`, `off`). Further `target` (°C, 16–30), `indoor`,
  `outdoor`, `fan`, `swing`, `preset`, `name`, `caps: {min, max}` with the range the unit accepts.
- `hc.acs.online(id, true|false)`
- the backend calls `ac.set(ctx, id, command)`, where command has only what is to change (the same fields as the state), and
  `ac.followme(ctx, id, temperature)` with the room temperature for units that regulate by it themselves
- `"setup"` in the description is shown to the administrator after the installation: what to do to make the device appear

`slwf01pro.js` is a complete example.

## Adding a plugin to the catalogue

Put the file here, raise its `version`, run `python3 plugins/make_catalog.py` and commit both. `tapo.js` is a complete example of a plug.
