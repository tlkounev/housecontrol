/* housecontrol-plugin
{
  "api": 1,
  "id": "slwf01pro",
  "name": "Klimatizace SLWF-01pro",
  "version": "1.0.2",
  "author": "tlkounev",
  "description": "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.",
  "setup": "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.",
  "kinds": ["ac"],
  "mqtt_topics": ["+/state", "+/+/state", "+/availability", "+/+/availability"],
  "mqtt_publish": ["+/set", "+/+/set", "+/followme", "+/+/followme"],
  "i18n": {
    "en": {
      "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Midea air conditioners and related brands with the SMLIGHT SLWF-01pro Wi-Fi module and the Housecontrol firmware.",
      "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Connect the module with the Housecontrol firmware to the home Wi-Fi. Then find it in Administration under Modules with the button Search for modules."
    },
    "sk": {
      "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Klimatizácie Midea a príbuzné značky s Wi-Fi modulom SMLIGHT SLWF-01pro a firmvérom Housecontrol.",
      "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Modul s firmvérom Housecontrol pripoj k domácej Wi-Fi. Potom ho nájdeš v Administrácii pod Moduly tlačidlom Hľadať moduly."
    }
  }
}
*/
"use strict";

const BASE = /^[A-Za-z0-9_.-]{1,64}(\/[A-Za-z0-9_.-]{1,64})?$/;
const known = new Set();      // modules that already sent a state
const early = new Map();      // availability may come before it

definePlugin({
  mqtt: {
    message(ctx, topic, payload) {
      const cut = topic.lastIndexOf("/"), id = topic.slice(0, cut);
      if (!BASE.test(id) || id === "housecontrol") return;
      if (topic.slice(cut + 1) === "availability") {
        const online = payload.trim().toLowerCase();
        if (online !== "online" && online !== "offline") return;
        if (known.has(id)) hc.acs.online(id, online === "online");
        else if (early.size < 200) early.set(id, online === "online");
        return;
      }
      let state;
      try { state = JSON.parse(payload); } catch (e) { return; }
      // other devices use <name>/state, too: these fields are in every state of the firmware
      if (!state || typeof state !== "object" || !["power", "mode", "target", "hostname"].every(k => k in state)) return;
      hc.acs.update(id, state);
      if (!known.has(id)) {
        known.add(id);
        if (early.has(id)) hc.acs.online(id, early.get(id));
        early.delete(id);
        hc.status(true, "");
      }
    },
  },
  ac: {
    set: (ctx, id, command) => hc.mqtt.publish(id + "/set", command),
    // temperature of the room for the unit's own regulation (Follow Me)
    followme: (ctx, id, temperature) => hc.mqtt.publish(id + "/followme", temperature.toFixed(1)),
  },
});
