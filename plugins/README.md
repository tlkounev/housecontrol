# How to make a plugin

A plugin teaches Housecontrol to work with devices of another vendor. It is a single JavaScript file: no build, no
libraries, nothing to install. You write it in any text editor, upload it in the web UI or the app and it runs.

The interface of Housecontrol is available in more languages; this guide names its parts in English.

- [Is a plugin possible for my device?](#is-a-plugin-possible-for-my-device)
- [Your first plugin](#your-first-plugin)
- [Upload it and try it](#upload-it-and-try-it)
- [When it does not work](#when-it-does-not-work)
- [A tile of your own](#a-tile-of-your-own)
- [Complete examples](#complete-examples)
- [What a plugin can and cannot do](#what-a-plugin-can-and-cannot-do)
- [The description](#the-description)
- [Reference: plugs](#plugs) · [hc](#hc) · [MQTT, sensors, pairing](#mqtt-sensors-pairing) · [air conditioners](#air-conditioners) ·
  [vacuum cleaners](#vacuum-cleaners) · [televisions](#televisions) · [cars](#cars) · [signing in](#signing-in-to-the-vendors-account)
- [Share your plugin](#share-your-plugin)

## Is a plugin possible for my device?

| Device (`kinds`) | What it does in Housecontrol | How the plugin can reach it |
|---|---|---|
| `plug` | switches a heater by the room temperature, or is a switch on its own tile | HTTP(S) in the home network, the vendor's cloud over HTTPS, or MQTT |
| `light` | on/off, brightness and white temperature on its own tile | MQTT |
| `remote` | a wall switch or dimmer that controls the lights of a tile | MQTT |
| `sensor` | measures a room; watches opened doors and windows, smoke, CO, water leaks, motion or the air on its own tile | MQTT |
| `gate` | a gate or a garage door on its own tile | MQTT |
| `lock` | a door lock on its own tile | MQTT |
| `ac` | an air conditioner | MQTT |
| `vacuum` | a robotic vacuum cleaner on its own tile | HTTP(S) or TCP in the home network, the vendor's cloud over HTTPS |
| `tv` | a television on its own tile with a remote | HTTP(S) or TCP in the home network |
| `car` | the state of a car on its own tile | the maker's cloud over HTTPS |
| `cover`, `mower`, `irrigation`, `speaker`, `washer`, `solar` … | [blinds, garden, appliances, heating and meters](#blinds-garden-appliances-heating-and-meters) on their own tiles | MQTT, or HTTP(S) and TCP in the home network |
| anything else | [a tile you describe yourself](#a-tile-of-your-own): what it knows, what it can do and how it looks | as above |

Only a plugin with MQTT topics runs all the time. Others run when Housecontrol asks for something, which is enough for a plug but not
for a sensor or an air conditioner that has to report by itself. Vacuum cleaners are asked for their state every
10–30 s, televisions every 10 s, cars every 5 minutes, the other devices on tiles every 30 s or as you say. Bluetooth, UDP and WebSocket are not available.

You need to know how the device is controlled: look for "local API", "HTTP API" or "MQTT" in its documentation. Try it first without
Housecontrol, for example `curl "http://192.168.1.50/relay/0?turn=on"`. When that works, the plugin is easy.

## Your first plugin

A plug that is switched by opening an address. Save this as `myplug.js`:

```js
/* housecontrol-plugin
{
  "api": 1,
  "id": "myplug",
  "name": "My plug",
  "version": "1.0.0",
  "author": "Your name",
  "description": "Plugs with a simple HTTP API.",
  "kinds": ["plug"],
  "device_ports": [80],
  "device": [
    {"key": "host", "label": "IP address of the plug", "type": "host"}
  ]
}
*/
definePlugin({
  plug: {
    // the state of the plug
    async state(ctx) {
      const r = await hc.http({url: `http://${ctx.device.host}/relay/0`});
      return {on: r.json().ison, auto_off: false};
    },
    // switch it on or off
    async set(ctx, on) {
      await hc.http({url: `http://${ctx.device.host}/relay/0?turn=${on ? "on" : "off"}`});
      return {on, auto_off: false};
    },
  },
});
```

Three things are in it:

1. **The description** in the comment at the very beginning, as plain JSON. It says what the plugin is and what it needs: here port 80
   of the devices the administrator adds.
2. **The form**: `device` lists what the administrator fills in for every plug. The values arrive in `ctx.device`.
3. **The code**: `definePlugin` with the functions Housecontrol calls. The object `hc` is the only way out of the plugin.

Change the two addresses and the field `ison` to what your device uses.

## Upload it and try it

As an administrator:

1. **Settings → Administration → Plugins → Upload** and choose the file.
2. Housecontrol shows what the plugin wants. Confirm it with your password.
3. A form for the first device opens. Fill it in and press **Try**: this calls your `state` and shows the result or your error.
4. Save the device. Then press **Add** in **Administration → Tiles**: choose *Switch or plug* to switch it from its own tile, or
   *Heating and air conditioning* and the plug as the heater of a room. A device of another kind opens its new tile right after it is saved.

To change the plugin, edit the file and upload it again. Its settings and devices stay. Raise `version` so that you can tell which one is running.

## When it does not work

- **Write to the log:** `hc.log("answer", r.status, r.text())` appears in **Administration → Status → Backend log**. Do not log passwords.
- **Throw readable errors:** `throw new Error("The plug refused the password")`. The administrator sees the text.
- **Listening plugins** can report their condition with `hc.status(false, "no connection to the gateway")`.

| What happens | Usual reason |
|---|---|
| The file is refused as not being a plugin | the description is not at the very beginning, or it does not start with `/* housecontrol-plugin` |
| The description is not valid JSON | a comment or a trailing comma in it |
| A port or an address is not allowed | it is missing in `device_ports` or `internet_hosts`, or the address is not in a field of type `host` |
| The plugin did not return the state of the plug | `on` must be `true` or `false`, not `"on"` or `1` |
| The plug did not accept the command | `set` returned another `on` than was asked for |
| The plugin was stopped because of a loop | it computed for more than 5 s without `await` |
| `fetch`, `console`, `setTimeout`, `require` is not defined | there are none; use `hc.http`, `hc.log`, `hc.sleep` |

## A tile of your own

When no kind in the table above fits, or you want the tile to look differently, describe your own. You write down **what the device knows**,
**what it can do**, **how the tile looks** and **what its window shows**. It is only data, no HTML and no code, so the same description works
in all looks, on a phone, a computer and a television, in widgets and on panels, and people can use your values and actions in scenes,
automations and notifications without any more work.

The least that works is a name, values and actions:

```json
"device_ports": [80],
"device": [{"key": "host", "label": "IP address", "type": "host"}],
"tiles": [{
  "id": "aquarium", "name": "Aquarium", "icon": "water",
  "values": {
    "water": {"name": "Water", "type": "number", "unit": "°C", "digits": 1, "chart": true},
    "light": {"name": "Light", "type": "bool"}
  },
  "actions": {
    "light": {"name": "Light", "type": "switch", "value": "light"}
  }
}]
```

and two functions named by the `id`:

```js
definePlugin({
  aquarium: {
    async state(ctx) {                       // called every 30 s
      const r = await hc.http({url: `http://${ctx.device.host}/status`});
      const s = r.json();
      return {water: s.temperature, light: s.light === 1};
    },
    async set(ctx, action, value) {          // action "light", value true or false
      await hc.http({url: `http://${ctx.device.host}/light?on=${value ? 1 : 0}`});
      return this.state(ctx);                // the state after the command, or nothing: then it is asked for in a moment
    },
  },
});
```

The tile then shows the temperature of the water, the light is its button in widgets, and the window has a chart and a switch. Everything
below is optional and changes this. [`examples/aquarium.js`](examples/aquarium.js) uses all of it.

Leave `kinds` out when the plugin has only tiles of its own. A plugin can have up to 10 of them.

### What the administrator sets

Fields in `device` are filled in for every device and come in `ctx.device`; besides text, number and address they can be a
`choice` or a `bool`, see [the fields](#the-description). The name and the icon of the tile can always be changed by the administrator.

### `values`: what it knows

`"id": {"name", "type", …}`, up to 40; the id has small letters, digits and `_`.

| `type` | `state` returns | More |
|---|---|---|
| `number` | a number | `unit`, `digits` after the decimal point (0–3), `min`, `max` (a value outside is thrown away), `chart`: `true` keeps the last month for charts |
| `bool` | `true` or `false` | `on` and `off`: what to show, such as `"Open"` and `"Closed"` |
| `choice` | a key of `options` | `options`: `{"key": "what to show"}`, up to 20; a key has letters, digits and `_.:+-` |
| `time` | seconds since 1970 | shown as a day and an hour |
| `text` | a text | the first 80 characters |

A value that is missing in the answer stays as it was, `null` = not known. The answer can also have `error`: a text for people about a fault
(`null` = none); the tile turns red. Throw an error when the device does not answer, the tile is then unavailable. Temperatures with the unit
`°C` are shown in °F to people who use them.

### `actions`: what it can do

`"id": {"name", "type", "value", …}`, up to 20. `value` is the id of the value that shows the result; `set` gets what the person has chosen.

| `type` | `set` gets | More |
|---|---|---|
| `switch` | `true` or `false` | needs a `value` of type `bool` |
| `number` | a number | `min`, `max`, `step`, `unit` |
| `choice` | a key | `options`, or those of its `value` |
| `button` | `null` | |

- `"confirm": "Really start changing the water?"` asks before the action. Use it for everything that could do harm.
- `"auto": false` keeps the action out of scenes, automations and widgets. Actions with `confirm` are always out: nobody would be there to answer.

Something that opens a house belongs to the kinds `gate` and `lock`: with those the administrator says who may do it.

### `tile`: how it looks on the home page

| Key | |
|---|---|
| `main` | the value in the middle: a number or a time. Without it the first number is there; `null` = the icon |
| `chip` | the value at the bottom right, without it the first `bool`, `choice` or `text` |
| `small` | the small text at the bottom left |
| `tap` | the action of the button in widgets and on panels: a `switch` or a `button`. Without it the first switch |

`color` is a list; the first line that is true colours the tile: `{"when": "filter", "is": false, "color": "red"}`,
`{"when": "water", "above": 30, "color": "orange"}`, `{"when": "water", "above": 20, "below": 30, "color": "green"}`. The colours are `yellow`, `orange`,
`amber`, `red`, `alarm` (the strongest), `green`, `teal`, `blue` and `sky`; every look has its own shade of them. Without `color` the tile is yellow
when its switch is on.

`icon` is a name or your own drawing: a list of SVG paths for a picture of 24 × 24, drawn by a line without a fill, for example
`["M3 6h18v14H3z", "M3 10h18"]`. Panels on old displays show a common icon in place of an own one.

<details><summary>Names of the icons</summary>

`aircon`, `animal`, `appliances`, `attic`, `awning`, `balcony`, `bath`, `bed`, `beddouble`, `bell`, `bellring`, `blind`,
`boiler`, `bulb`, `camera`, `car`, `ceiling`, `cellar`, `charger`, `child`, `clock`, `coffee`, `desk`, `desklamp`,
`dining`, `dishwasher`, `door`, `doorbell`, `dryer`, `electronics`, `fan`, `fire`, `floorheat`, `floorlamp`, `flow`, `fridge`, `furnace`, `games`,
`gate`, `gear`, `grid`, `grill`, `gym`, `heart`, `heater`, `heatpump`, `home`, `hood`, `hottub`, `houseplug`,
`humidifier`, `kitchen`, `leak`, `lock`, `meter`, `mic`, `microwave`, `moon`, `motion`, `movie`, `mower`, `music`, `oven`,
`party`, `person`, `plan`, `planclock`, `plant`, `plug`, `pool`, `purifier`, `recuperation`, `sauna`, `scene`, `shade`,
`shapes`, `shield`, `shower`, `sliders`, `smarthome`, `sofa`, `solar`, `speaker`, `spot`, `sprinkler`, `stairs`, `star`, `strip`, `sun`,
`switch`, `tank`, `terrace`, `thermo`, `toilet`, `tree`, `tv`, `vacuum`, `walllamp`, `wardrobe`, `washer`, `water`,
`whitegoods`, `window`, `workshop`, `wrench`

</details>

### `window`: what opens

A list of up to 30 parts from top to bottom. Without it everything the tile knows and can do is there.

| Part | |
|---|---|
| `{"show": "big", "value": "water"}` | a big value with its name |
| `{"show": "chart", "value": "water"}` | the last 24 hours of a number with `chart` |
| `{"show": "values", "of": ["ph", "filter"]}` | small boxes next to each other, up to 12 |
| `{"show": "switch", "action": "light"}` | a switch |
| `{"show": "slider", "action": "pump"}` | a slider from `min` to `max` |
| `{"show": "stepper", "action": "goal"}` | a number with − and + |
| `{"show": "choice", "action": "program"}` | one of the options |
| `{"show": "buttons", "of": ["feed", "drain"]}` | buttons |
| `{"show": "text", "text": "…"}` | a note for people |

### More

- `"poll": 60` – how often `state` is called, 10–3600 s (30 without it).
- A plugin with MQTT, or one that finds its devices by itself, leaves `device` out and reports them like
  [the common kinds](#blinds-garden-appliances-heating-and-meters): `hc.things.replace("aquarium", [{uid, name, model, can}])` and
  `hc.things.update("aquarium", uid, values)`; `can` is the list of actions this very device knows. `state` is then not called and `set` gets `ctx.device.uid`.
- Names and texts are translated by `i18n` like the others. You can write them in your language and add the others there.
- Keep the ids: a changed `id` of a tile, a value or an action is a new one, and scenes and automations with the old one stop working.
- A mistake in the description is refused with the place where it is, such as `tiles[0].window[2]`.

## Complete examples

- [`examples/aquarium.js`](examples/aquarium.js) – a tile of its own with everything it can have
- [`examples/shelly-plug.js`](examples/shelly-plug.js) – a plug over HTTP that can also switch itself off
- [`examples/mqtt-sensors.js`](examples/mqtt-sensors.js) – sensors over MQTT
- [`tapo.js`](tapo.js) – a plug with a login and an encrypted protocol
- [`zigbee2mqtt.js`](zigbee2mqtt.js) – sensors, plugs and lights with pairing, renaming and their own settings
- [`slwf01pro.js`](slwf01pro.js) – air conditioners
- [`homemote.js`](homemote.js) – televisions behind a server in the home network
- [`camera.js`](camera.js) – cameras and doorbells by the standards ONVIF and RTSP
- [`roborock.js`](roborock.js) – vacuum cleaners over TCP, with a sign-in to the vendor's account

The files in `examples` can be uploaded as they are. The Shelly one and the aquarium were tested against simulated devices, not real hardware.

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

## The description

| Key | Meaning |
|---|---|
| `api` | always `1` |
| `id` | permanent name of the plugin: 2–31 characters `a-z 0-9 -`, starts with a letter. The same `id` replaces the installed plugin. |
| `name`, `version` | shown to the administrator; the version has the form `1.2.3` |
| `author`, `description` | optional |
| `kinds` | one or more of the kinds in [the table above](#is-a-plugin-possible-for-my-device); not needed with `tiles` |
| `tiles` | [tiles of your own](#a-tile-of-your-own) |
| `device_ports` | ports of the devices in the home network, 10 at most |
| `internet_hosts` | hosts on the internet, exact names without `https://`, 10 at most |
| `settings` | fields filled in once for the whole plugin → `ctx.settings` |
| `device` | fields filled in for every device → `ctx.device`; leave it out when the plugin finds its devices by itself |
| `mqtt_topics`, `mqtt_publish`, `mqtt_skip` | see [MQTT](#mqtt-sensors-pairing) |
| `i18n` | translations of the texts of the plugin, `{"en": {"Zásuvka vrátila HTTP {0}": "The plug returned HTTP {0}"}}`: the key is the text as the plugin sends it (also labels, hints and the description), `{0}`, `{1}` … stand for the values in it. A text without a translation is shown as it is |
| `backup` | `true` when `backup.create(ctx)` returns the data of the plugin's own server as a zip in Base64 (1.5 MB at most); a restore unpacks it to `restore/<id>` in the data directory |
| `login` | label of the user name, when the devices are added by [signing in](#signing-in-to-the-vendors-account) |
| `signin` | fields filled in only when adding, see [a server with the devices](#a-server-with-the-devices) |
| `pairing` | `true` when the plugin can pair new devices |
| `setup` | what to do to make the devices appear; shown after the installation |

A field is `{"key", "label", "type", "hint", "default", "required"}`; only `key` and `label` are needed. Fields are required unless you
write `"required": false`. All values arrive as strings.

| `type` | |
|---|---|
| `text` | the default |
| `secret` | a password; never shown again |
| `host` | an IP address or a name, without `http://` and without a port. In `device` it also allows the connection to that address. |
| `number` | checked to be a number, still a string |
| `topic` | an MQTT topic, used as `{key}` in `mqtt_topics` |
| `choice` | one of `"options": {"key": "what to show"}`; the value is the key |
| `bool` | yes or no; the value is `"yes"` or `"no"` |

The file may have 256 kB.

## Plugs

- `plug.state(ctx)` → the state
- `plug.set(ctx, on, {auto_off})` → the state after the command

The state is `{on, auto_off, remain, model, name}`; only `on` is required.

`auto_off` is the safety of a heater: when the backend stops working, the plug has to switch itself off. Return `auto_off: true` only when
your plug can do that. Then `set` must arrange it for the given number of minutes (`null` = never) every time it is called, and return
the remaining seconds in `remain`. The backend keeps renewing it. A plug that returns `false` works, too, but the administrator is warned.

One call may take 40 s at most.

## hc

- `await hc.http({method, url, headers, body, timeout})` → `{status, headers, body, text(), json()}`; body = string or bytes,
  timeout in ms (20 s at most), the answer up to 1 MB. Cookies are yours to handle (`headers["set-cookie"]`).
- `const c = await hc.tcp.connect({host, port, timeout})` → a TCP connection to a device in the home network (8 at a time):
  `await c.write(bytes)`, `await c.read(timeout)` → what has arrived (empty = the device closed it, an error when nothing came in time),
  `c.close()`
- `await hc.mqtt.publish(topic, payload, {retain})`; objects are sent as JSON
- `hc.sensors`, `hc.plugs`, `hc.lights`, `hc.things`, `hc.pairing`, `hc.status` – see below
- `await hc.sleep(ms)`, `hc.log(…)` (backend log)
- bytes are `Uint8Array`: `hc.bytes(text)`, `hc.text(bytes)`, `hc.concat(…)`, `hc.toHex`, `hc.fromHex`, `hc.base64`, `hc.fromBase64`
- `hc.random(n)`, `hc.md5`, `hc.sha1`, `hc.sha256`, `hc.sha512`, `hc.hmacSha1(key, data)`, `hc.hmacSha256(key, data)`,
  `hc.aesCbcEncrypt(key, iv, data)`, `hc.aesCbcDecrypt(key, iv, data)`, `hc.aesEcbEncrypt(key, data)`, `hc.aesEcbDecrypt(key, data)` (PKCS#7 padding),
  `hc.aesGcmEncrypt(key, iv, data, aad)`, `hc.aesGcmDecrypt(key, iv, data, aad)` (the tag is at the end of the data)

## MQTT, sensors, pairing

A plugin with `mqtt_topics` runs all the time and gets `mqtt.message(ctx, topic, text, {retained})` for every message; after a restart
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
- a motion sensor has `motion: true` in `hc.sensors.replace` and reports `occupancy`: `true`/`false` in `hc.sensors.update`
- sensors for tiles have `measures`, a list of what they report, in `hc.sensors.replace`: `contact` (`true` = closed), `smoke`,
  `carbon_monoxide`, `leak` (`true` = alarm), `co2`, `co` (ppm), `no2`, `pm25` (µg/m³), `voc`; the values come in `hc.sensors.update`
- `hc.gates.replace([{uid, name, model, garage, stop}])` – gates; `garage`: `true` for a garage door, `stop`: `true` when it can be stopped on its way.
  `hc.gates.update(uid, {state, position, battery, online})`: state `open`, `closed`, `opening`, `closing` or `stopped`, position 0 (closed) – 100.
  The backend calls `gate.set(ctx, action)` with `open`, `close` or `stop`
- `hc.locks.replace([{uid, name, model}])`, `hc.locks.update(uid, {locked, door, battery, online})` (`door`: `true` = open) and
  `lock.set(ctx, action)` with `lock` or `unlock`; throw an error when the lock does not answer
- blinds, garden, appliances and the rest have one interface for all: [see below](#blinds-garden-appliances-heating-and-meters)
- a gate or a lock gets a tile only when the administrator wants it, and he says who may control it
- `hc.plugs.replace([{uid, name, model}])` – plugs the plugin finds by itself; `plug.set` gets `ctx.device.uid`
- `hc.plugs.update(uid, {on, online})` – the state of such a plug, also when somebody switched it by hand; the administrator can say
  that it controls a light and it then behaves like one
- `hc.lights.replace([{uid, name, model, brightness, temp}])` – the complete list of lights; `brightness`: `true` when it can be
  dimmed, `temp`: `{min, max}` in kelvins when its white can be changed (else `null`). The administrator can correct both.
- `hc.remotes.replace([{uid, name, model, keys}])` – wall switches, dimmers and small buttons (kind `remote`); the administrator chooses what
  every press does in *Administration → Buttons*. `keys`: `[{id, gestures}]`, where `gestures` are those the remote tells itself: `click`,
  `double`, `triple`, `hold` and `release` (the end of a hold). The backend counts double and triple clicks of a remote that knows only
  `click`. Known ids have a name in every language and work with *the whole remote controls*: `main` (the only button), `power`, `on`, `off`,
  `up`, `down`, `left`, `right`, `both`, `white`, `turn_left`, `turn_right` (a dial, one `click` a step) and the numbers `"1"`, `"2"` …
- `hc.remotes.event(uid, key, gesture)` – a press (backend 1.0.27+; the older calls below go on working)
- older: `hc.remotes.replace([{uid, name, model, buttons}])` with the presses it can send, e.g. `["one", "two", "long"]`, and
  `hc.remotes.press(uid, button)`: `one`, `two`, `three`, `long` (how many times a single button was pressed), `power` (on or off),
  `on`, `off`, `up`, `down`, `white` (warm → neutral → cold), `up_hold` and
  `down_hold` (brightness changes until `release`)
- `light.move(ctx, direction)` – called for a held button: brightness goes up (1), down (-1) or stops (0)
- `hc.lights.update(uid, {on, brightness, temp, online})` – what has changed: brightness 1–100 %, temp in K
- the backend calls `light.set(ctx, {on, brightness, temp})` with only what is to change (`ctx.device.uid`); throw an error when the
  light does not answer and report the new state with `hc.lights.update` before the function ends
- `"pairing": true` in the description and `pairing.start(ctx, seconds)` (0 = stop); report with `hc.pairing.status({version, until})`
  (until in ms since 1970, 0 = off) and `hc.pairing.event({type, name, uid, status, model, vendor, description})`, where type is
  `device_joined` or `device_interview` and status `successful` or `failed`
- a plugin that can add a device by its serial number adds `serial: "help text"` to `hc.pairing.status` and has
  `pairing.serial(ctx, list)`; when it takes long, start it, return at once and report with `busy: "what is going on"` and
  `error: "what went wrong"` in the status
- `hc.status(ok, text)` – shown in Administration → Status

`zigbee2mqtt.js` is a complete example. Its blinds (Zigbee2MQTT calls them *cover*) come as `cover` and as `gate`, because modules sold for
blinds move gates as well; once one of the two has a tile, the other one is not offered any more.

## Blinds, garden, appliances, heating and meters

People can prepare the tile first and choose its device when a plugin adds it. All these kinds work in the same way:

- `hc.things.replace(kind, [{uid, name, model, can}])` – the complete list of the plugin's devices of the kind; `can`: the actions this
  very device knows (the tile shows only their buttons), without it all of its kind
- `hc.things.update(kind, uid, values)` – only what has changed; `null` = not known any more. Every kind also has `online`, `error` (a text
  for people or `null`) and, when something runs, `program` (its name). Times are in seconds since 1970, temperatures in °C, parts in %.
- the backend calls `"<kind>.set"(ctx, action, value)`, for example `"cover.set"`; report the new state with `hc.things.update` and throw an
  error when the device does not answer
- a device that does not use MQTT is added by the administrator through a form (`device`): instead of `hc.things` the backend then calls
  `"<kind>.state"(ctx)` every 30 s, which returns the values; `set` may return them, too

| Kind | Values | Actions (value) |
|---|---|---|
| `cover` – shades, blinds, awnings | `state`: `open`, `closed`, `opening`, `closing`, `stopped`; `position` 0 closed – 100 open (an awning: 100 = extended); `tilt` | `open`, `close`, `stop`, `position` (%), `tilt` (%) |
| `floor`, `boiler`, `heatpump` | `on`, `heats`, `temp`, `target`; `heatpump` also `power` (W) | `on`, `off`, `target` (°C) |
| `valve` – of a radiator, belongs to a room and has no tile | `temp` (its own reading), `target`, `heats`, `position` (0 closed – 100 open), `battery`; `hc.things.replace` also takes `min`, `max` and `step` of the temperature | `target` (°C); the valve may sleep, do not wait for its answer |
| `sauna` | `on`, `temp`, `target` | `on`, `off`, `target` (°C) |
| `hottub` | `on`, `heats`, `temp`, `target`, `bubbles` | `on`, `off`, `target` (°C), `bubbles` (0/1) |
| `pool` | `on` (the filter), `heats`, `temp`, `target` | `on`, `off`, `target` (°C) |
| `fan`, `hood` | `on`, `speed` | `on`, `off`, `speed` (1–100 %) |
| `recuperation` | `on`, `speed`, `temp` (of the air blown in), `co2` (ppm) | as `fan` |
| `purifier` | `on`, `speed`, `pm25` (µg/m³), `filter` | as `fan` |
| `humidifier` | `on`, `speed`, `humidity`, `target`, `water` | as `fan` and `target` (%) |
| `washer`, `dryer`, `dishwasher` | `state`: `off`, `idle`, `running`, `paused`, `done`; `until`, `programs` | `start` (value: a program, or none), `pause` |
| `oven` | `state`: `off`, `heating`, `running`, `done`; `temp`, `target`, `until` | `start` (°C), `off` |
| `microwave` | `state`: `off`, `running`, `paused`, `done`; `until` | `off` |
| `coffee` | `state`: `off`, `heating`, `ready`, `running`; `programs` (drinks) | `on`, `off`, `start` (value: a drink) |
| `fridge` | `temp`, `freezer`, `target`, `door` (`true` = open) | `target` (°C) |
| `mower` | `state`: `mowing`, `paused`, `returning`, `docked`; `battery`, `next`, `zones` | `start` (value: a list of zones, or none = everywhere), `pause`, `dock` |
| `irrigation` – one valve | `on`, `until`, `next`, `soil` (moisture) | `start` (minutes), `stop` |
| `solar` | `power` (W), `today` (kWh), `battery`, `grid` (W, negative = to the grid), `load` (W) | – |
| `electricity` | `power` (W), `today`, `month` (kWh) | – |
| `charger` – of a car | `state`: `off`, `idle` (no car), `charging`, `done`; `power` (W), `energy` (kWh), `battery` | `start`, `stop` |
| `water` | `flow` (l/min), `today`, `month` (litres) | – |
| `gas` | `today`, `month` (m³) | – |
| `tank` | `level` (%), `litres` | – |
| `speaker` – anything that plays music: a speaker, a soundbar, an amplifier, a television | `state`: `off`, `stopped`, `paused`, `playing`; `title`, `artist`, `volume`, `muted`, `source`; the lists `sources` and `favorites` as `[{value, name}]` | `on`, `off`, `play`, `pause`, `next`, `previous`, `volume` (%), `mute` (0/1), `source` and `favorite` (a `value` from the list), `station` (`{url, name}` of an internet radio) |
| `camera` – also of a doorbell | `motion`, `ring` (somebody rings right now), `battery` (%) | – |

A `camera` also has `camera.source(ctx)` → `{stream: "rtsp://…", snapshot: "http://…", user, password}`; one of the two addresses is enough and both must
lead to the address the administrator entered for the camera (any port). The backend takes the picture from there itself, the plugin never gets it. Video
is H.264 or H.265. `ring` in `hc.things.update` is a ring every time; in the answer of `camera.state` only when it changes to `true`.

With `"events": true` in the manifest and `camera.events(ctx)` (backend 1.0.31+) the plugin waits for a ring or motion itself: the backend calls it again
and again for every camera that has a tile. One call waits at most 20 s and returns what has changed, e.g. `{ring: true}` or `{motion: false}`, or `{}`.

`programs` and `zones` are lists `[{value, name}]`; the tile, scenes, automations and buttons then offer them and `start` gets the chosen
`value` (for zones a list). Without them `start` comes with no value.

For a `speaker` leave out of `can` what the player does not know; the window then shows no buttons for it. `favorites` are what is saved in the
player itself (its stations, playlists). `station` is for players that can play an address: the administrator keeps the list of internet radios in
the settings of the tile, the same for all speakers. One box can be both a `tv` and a `speaker`.

## Air conditioners

- `hc.acs.update(id, state)` – the complete state on every change; `id` is permanent (letters, digits, `_.-`, one `/`).
  Required: `power` (boolean) and `mode` (`heat`, `cool`, `auto`, `dry`, `fan_only`, `off`). Further `target` (°C, 16–30), `indoor`,
  `outdoor`, `fan`, `swing`, `preset`, `name`, `caps: {min, max}` with the range the unit accepts.
- `hc.acs.online(id, true|false)`
- the backend calls `ac.set(ctx, id, command)`, where command has only what is to change (the same fields as the state), and
  `ac.followme(ctx, id, temperature)` with the room temperature for units that regulate by it themselves
- `"setup"` in the description is shown to the administrator after the installation: what to do to make the device appear

`slwf01pro.js` is a complete example.

## Vacuum cleaners

- `vacuum.state(ctx)` → the state
- `vacuum.set(ctx, command)` → the state after the command; command is `{action: "start" | "pause" | "dock"}` `{suction: value}` or `{mop: value}`;
  levels can come together with `start` and must be set before it

The state is `{state, text, battery, error, suction, suctions}`. `state` is one of `docked`, `cleaning`, `paused`, `returning`, `idle`, `error`;
`text` says the same in more detail, `battery` is in %, `error` is what the user should do something about (else `null`), `suctions` is a list
of `{value, name}` to choose from and `suction` the value in use; `mops` and `mop` are the same for mopping (leave out without a mop). The device needs a field `host` in `device`.

## Televisions

- `tv.state(ctx)` → `{on, typed}`; `typed` is the content of the text field selected on the television (optional)
- `tv.key(ctx, key, how)` – a button: `power`, `guide`, `settings`, `up`, `down`, `left`, `right`, `ok`, `back`, `home`, `vol_up`, `vol_down`, `mute`,
  `ch_up`, `ch_down`, `enter`; `how` is `press`, or `down` and later `up` when `ok` is held
- `tv.text(ctx, text)` – the whole content of the selected text field
- `tv.inputs(ctx)` → `[{value, name}]` and `tv.input(ctx, value)` – switching the input

Throw an error when the television refuses something; the user sees the text. The device needs a field `host` in `device`.

## Cars

- `car.vent(ctx, on)` – ventilation of a parked car; the window has its button when the state has `vent` (`true` or `false`, `null` = cannot)
- `car.state(ctx)` → `{locked, open, lights, moving, fuel, battery, range, mileage, position, time, expires}`, everything optional (`null` = not known)

`locked`, `lights` and `moving` are booleans, `open` is a list of the names of what is open (empty = all closed), `fuel` and `battery` are in %, `range` and
`mileage` in km, `position` is `{lat, lon, address}` (shown only to administrators), `time` says how old the data are and `expires` when the access to them
ends (both in ms). It is called every 5 minutes; the last known values stay on the tile when it throws an error. Return the car from `server.signin` with the
kind `car`, see below; `myskoda.js` is a complete example.

## A server with the devices

When the devices are behind a server in the home network that wants a password, list the password in `signin`. The form for adding then has
the fields `device` and `signin`, and the backend calls `server.signin(ctx, values)` → `[{uid, kind, name, model, secret}]`. The values of `device`
are stored with every returned device, those of `signin` are not stored anywhere. `secret` (a token) is stored, never shown and added to
`ctx.device`. Signing in again brings new tokens to the same devices.

## Signing in to the vendor's account

Some devices are controlled at home, but their key is only in the vendor's account. With `"login": "E-mail of the account"` in the description
a new device is added by signing in with a code from an e-mail (now for `vacuum` only):

- `login.start(ctx, user)` – lets the vendor send the code
- `login.finish(ctx, user, code)` → `[{uid, kind, name, model, secret}]`, the devices of the account; `secret` is an object the backend stores
  with the device, never shows and adds to `ctx.device`

The backend then looks for the devices in the home network (the first of `device_ports` is open and `vacuum.state` works), or asks for the
address. It does not store the sign-in, only the devices. Signing in again brings new keys to the same devices.

## Share your plugin

- **Give the file to anybody**, for example from your own GitHub repository. They upload it the same way.
- **Offer it to the catalogue**, which every Housecontrol shows when adding a device: open a pull request that adds the file to this folder
  and run `python3 plugins/make_catalog.py`, which updates `catalog.json`. Raise `version` with every change, otherwise nobody gets it.
  Say which devices you tried it with.

Never put your own passwords, tokens or addresses into the file.
