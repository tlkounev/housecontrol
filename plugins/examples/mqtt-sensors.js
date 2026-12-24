/* housecontrol-plugin
{
  "api": 1,
  "id": "mqtt-sensors",
  "name": "MQTT sensors",
  "version": "1.0.0",
  "author": "Housecontrol example",
  "description": "Sensors that publish JSON like {\"temperature\": 21.5, \"humidity\": 45} to <topic>/<name>.",
  "kinds": ["sensor"],
  "mqtt_topics": ["{topic}/+"],
  "mqtt_publish": [],
  "settings": [
    {"key": "topic", "label": "Base topic", "type": "topic", "default": "sensors"}
  ]
}
*/
// Example for plugins/README.md: every sub-topic becomes one sensor. After a restart the plugin knows only
// the sensors that have reported again, so let them publish retained messages.
"use strict";

const names = new Set();

definePlugin({
  mqtt: {
    message(ctx, topic, text) {
      const name = topic.split("/").pop();
      let values;
      try { values = JSON.parse(text); } catch (e) { return; }  // not ours
      if (!values || typeof values.temperature !== "number") return;
      if (!names.has(name)) {
        names.add(name);
        hc.sensors.replace([...names].map(n => ({name: n, uid: n})));  // always the complete list
        hc.log("new sensor", name);
      }
      hc.sensors.update(name, {temperature: values.temperature, humidity: values.humidity});  // °C
      hc.status(true, `${names.size} sensors`);
    },
  },
});
