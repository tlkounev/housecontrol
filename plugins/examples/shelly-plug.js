/* housecontrol-plugin
{
  "api": 1,
  "id": "shelly-plug",
  "name": "Shelly plug",
  "version": "1.0.0",
  "author": "Housecontrol example",
  "description": "Shelly plugs of the second generation and newer, controlled directly in the home network.",
  "kinds": ["plug"],
  "device_ports": [80],
  "internet_hosts": [],
  "settings": [],
  "device": [
    {"key": "host", "label": "IP address of the plug", "type": "host", "hint": "Give the plug a fixed address in your router."}
  ]
}
*/
// Example for plugins/README.md. Written from the Shelly documentation and tested against a simulated plug, not real hardware.
// The plug must have no password set.
"use strict";

async function rpc(host, method, params = {}) {
  const query = Object.entries(params).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
  const r = await hc.http({url: `http://${host}/rpc/${method}${query ? "?" + query : ""}`});
  if (r.status !== 200) throw new Error(`The plug answered with HTTP ${r.status}`);
  return r.json();
}

async function read(host) {
  const s = await rpc(host, "Switch.GetStatus", {id: 0});
  const left = s.timer_duration ? s.timer_started_at + s.timer_duration - Date.now() / 1000 : 0;
  // auto_off: true = this plug can switch itself off after a time
  return {on: s.output, auto_off: true, remain: left > 0 ? Math.round(left) : null};
}

definePlugin({
  plug: {
    async state(ctx) {
      const info = await rpc(ctx.device.host, "Shelly.GetDeviceInfo");
      return {...await read(ctx.device.host), model: info.model, name: info.name || ""};
    },
    // auto_off = minutes after which the plug must switch itself off when it hears nothing more, null = never
    async set(ctx, on, {auto_off}) {
      const params = {id: 0, on};
      if (on && auto_off) params.toggle_after = auto_off * 60;
      await rpc(ctx.device.host, "Switch.Set", params);
      const now = await read(ctx.device.host);
      // a timer left on a plug that is off would switch the heater on
      if (!now.on && now.remain) throw new Error("The plug still has a timer running, cancel it in the Shelly app");
      return now;
    },
  },
});
