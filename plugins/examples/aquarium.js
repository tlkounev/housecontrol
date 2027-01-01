/* housecontrol-plugin
{
  "api": 1,
  "id": "aquarium",
  "name": "Aquarium",
  "version": "1.0.0",
  "author": "Housecontrol example",
  "description": "A home-made controller of an aquarium with a simple HTTP API. An example of a plugin with a tile of its own.",
  "device_ports": [80],
  "device": [
    {"key": "host", "label": "IP address of the controller", "type": "host"},
    {"key": "salt", "label": "Sea water", "type": "bool", "default": "no"}
  ],
  "tiles": [
    {
      "id": "aquarium",
      "name": "Aquarium",
      "icon": ["M3 6.500h18V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z", "M3 10c1.500-1 3-1 4.500 0s3 1 4.500 0 3-1 4.500 0 3 1 4.500 0",
               "M8 15.200c1.500-2.200 4.700-2.200 6.200 0-1.500 2.200-4.700 2.200-6.200 0zM14.200 15.200l2.300-1.700v3.400z"],
      "values": {
        "water": {"name": "Water", "type": "number", "unit": "°C", "digits": 1, "min": 0, "max": 50, "chart": true},
        "ph": {"name": "pH", "type": "number", "digits": 1, "min": 0, "max": 14},
        "goal": {"name": "Target temperature", "type": "number", "unit": "°C", "digits": 1},
        "light": {"name": "Light", "type": "bool", "on": "On", "off": "Off"},
        "pump": {"name": "Pump", "type": "number", "unit": "%", "min": 0, "max": 100},
        "program": {"name": "Program", "type": "choice", "options": {"day": "Day", "evening": "Evening", "night": "Night"}},
        "filter": {"name": "Filter", "type": "bool", "on": "OK", "off": "Clean it"},
        "fed": {"name": "Last fed", "type": "time"}
      },
      "actions": {
        "light": {"name": "Light", "type": "switch", "value": "light"},
        "goal": {"name": "Target temperature", "type": "number", "value": "goal", "min": 18, "max": 32, "step": 0.5},
        "pump": {"name": "Pump", "type": "number", "value": "pump", "min": 0, "max": 100, "step": 10},
        "program": {"name": "Program", "type": "choice", "value": "program"},
        "feed": {"name": "Feed", "type": "button"},
        "drain": {"name": "Change water", "type": "button", "confirm": "Really start changing the water?"}
      },
      "tile": {"main": "water", "chip": "program", "small": "ph", "tap": "light"},
      "color": [
        {"when": "filter", "is": false, "color": "red"},
        {"when": "water", "below": 20, "color": "blue"},
        {"when": "water", "above": 30, "color": "red"},
        {"when": "light", "is": true, "color": "sky"}
      ],
      "window": [
        {"show": "big", "value": "water"},
        {"show": "chart", "value": "water"},
        {"show": "switch", "action": "light"},
        {"show": "stepper", "action": "goal"},
        {"show": "slider", "action": "pump"},
        {"show": "choice", "action": "program"},
        {"show": "values", "of": ["ph", "filter", "fed"]},
        {"show": "buttons", "of": ["feed", "drain"]}
      ]
    }
  ],
  "i18n": {
    "cs": {
      "Aquarium": "Akvárium", "IP address of the controller": "IP adresa řídicí jednotky", "Sea water": "Mořská voda", "Water": "Voda",
      "Target temperature": "Cílová teplota", "Light": "Světlo", "On": "Zapnuto", "Off": "Vypnuto", "Pump": "Čerpadlo", "Day": "Den",
      "Evening": "Večer", "Night": "Noc", "OK": "V pořádku", "Filter": "Filtr", "Clean it": "Vyčisti ho", "Last fed": "Naposledy krmeno", "Feed": "Nakrmit",
      "Change water": "Vyměnit vodu", "Really start changing the water?": "Opravdu začít vyměňovat vodu?",
      "A home-made controller of an aquarium with a simple HTTP API. An example of a plugin with a tile of its own.":
        "Podomácku vyrobená řídicí jednotka akvária s jednoduchým HTTP API. Ukázka pluginu s vlastní dlaždicí."
    }
  }
}
*/
// Example for plugins/README.md: a tile the plugin describes itself. There is no such controller, it was tested against a simulated one:
//   GET /status        {"water": 25.3, "ph": 7.1, "goal": 25, "light": 1, "pump": 60, "program": "day", "filter": 1, "fed": 1798700000}
//   GET /set?pump=80   the same after the change; also /set?feed=1 and /set?drain=1
"use strict";

async function read(ctx, path) {
  const r = await hc.http({url: `http://${ctx.device.host}/${path}`});
  if (r.status !== 200) throw new Error(`The controller answered with HTTP ${r.status}`);
  const s = r.json();
  // only what is in "values" of the description, with the types written there
  return {water: s.water, ph: s.ph, goal: s.goal, light: !!s.light, pump: s.pump, program: s.program, filter: !!s.filter, fed: s.fed,
    error: s.leak ? "Water is leaking" : null};
}

definePlugin({
  aquarium: {
    state: ctx => read(ctx, "status"),
    set: (ctx, action, value) => read(ctx, `set?${action}=${value === null || value === true ? 1 : value === false ? 0 : encodeURIComponent(value)}`),
  },
});
