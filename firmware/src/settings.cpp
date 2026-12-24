#include "settings.h"
#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <LittleFS.h>

Settings cfg;

static const char *CFG_PATH = "/config.json";
static const char *CFG_TMP = "/config.tmp";

String defaultHostname() {
  uint8_t mac[6];
  WiFi.macAddress(mac);
  char buf[16];
  snprintf(buf, sizeof(buf), "klima-%02x%02x%02x", mac[3], mac[4], mac[5]);
  return String(buf);
}

bool isValidHostname(const String &h) {
  if (h.length() < 1 || h.length() > 24)
    return false;
  if (h[0] == '-' || h[h.length() - 1] == '-')
    return false;
  for (size_t i = 0; i < h.length(); i++) {
    const char c = h[i];
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-'))
      return false;
  }
  return true;
}

String baseTopic() { return cfg.mqttTopic.length() ? cfg.mqttTopic : cfg.hostname; }

String updateUrl() { return cfg.updateUrl.length() ? cfg.updateUrl : String(F(DEFAULT_UPDATE_URL)); }

static void applyDefaults() {
  cfg = Settings();
  cfg.displayName = "Klimatizace";
  cfg.hostname = defaultHostname();
}

static String getStr(JsonVariantConst v, const String &def) {
  return v.is<const char *>() ? String(v.as<const char *>()) : def;
}

template <typename T>
static T getNum(JsonVariantConst v, T def) {
  return v.is<T>() ? v.as<T>() : def;
}

static bool readJson(const char *path, JsonDocument &d) {
  File f = LittleFS.open(path, "r");
  if (!f)
    return false;
  const DeserializationError err = deserializeJson(d, f);
  f.close();
  return !err && d.is<JsonObject>();
}

static String randomPass() {
  static const char A[] = "abcdefghijkmnpqrstuvwxyz23456789";  // without 0/o/1/l
  String s;
  for (int i = 0; i < 12; i++)
    s += A[ESP.random() % (sizeof(A) - 1)];
  return s;
}

bool loadSettings() {
  applyDefaults();
  JsonDocument d;
  // Power cut while saving: either the old file or the finished new one (CFG_TMP) stays valid
  if (!readJson(CFG_PATH, d) && !readJson(CFG_TMP, d)) {
    cfg.apPass = randomPass();
    return false;
  }
  cfg.displayName = getStr(d["display_name"], cfg.displayName);
  cfg.hostname = getStr(d["hostname"], cfg.hostname);
  if (!isValidHostname(cfg.hostname))
    cfg.hostname = defaultHostname();
  cfg.wifiSsid = getStr(d["wifi_ssid"], "");
  cfg.wifiPass = getStr(d["wifi_pass"], "");
  cfg.mqttHost = getStr(d["mqtt_host"], "");
  cfg.mqttPort = getNum<uint16_t>(d["mqtt_port"], 1883);
  cfg.mqttUser = getStr(d["mqtt_user"], "");
  cfg.mqttPass = getStr(d["mqtt_pass"], "");
  cfg.mqttTopic = getStr(d["mqtt_topic"], "");
  cfg.webPass = getStr(d["web_pass"], "");
  cfg.apPass = getStr(d["ap_pass"], "");
  cfg.beeper = getNum<bool>(d["beeper"], false);
  cfg.displayOff = getNum<bool>(d["display_off"], false);
  cfg.followMeEnabled = getNum<bool>(d["followme_enabled"], false);
  cfg.followMeInverted = getNum<bool>(d["followme_inverted"], false);
  cfg.followMeTimeout = getNum<uint16_t>(d["followme_timeout"], 600);
  cfg.debugLog = getNum<bool>(d["debug_log"], false);
  cfg.updateUrl = getStr(d["update_url"], "");
  cfg.updateCheck = getNum<bool>(d["update_check"], true);
  // Only after all items are loaded: saving in the middle would overwrite the rest of the file with defaults
  if (cfg.apPass.length() < 8) {
    cfg.apPass = randomPass();
    saveSettings();
  }
  return true;
}

bool saveSettings() {
  JsonDocument d;
  d["display_name"] = cfg.displayName;
  d["hostname"] = cfg.hostname;
  d["wifi_ssid"] = cfg.wifiSsid;
  d["wifi_pass"] = cfg.wifiPass;
  d["mqtt_host"] = cfg.mqttHost;
  d["mqtt_port"] = cfg.mqttPort;
  d["mqtt_user"] = cfg.mqttUser;
  d["mqtt_pass"] = cfg.mqttPass;
  d["mqtt_topic"] = cfg.mqttTopic;
  d["web_pass"] = cfg.webPass;
  d["ap_pass"] = cfg.apPass;
  d["beeper"] = cfg.beeper;
  d["display_off"] = cfg.displayOff;
  d["followme_enabled"] = cfg.followMeEnabled;
  d["followme_inverted"] = cfg.followMeInverted;
  d["followme_timeout"] = cfg.followMeTimeout;
  d["debug_log"] = cfg.debugLog;
  d["update_url"] = cfg.updateUrl;
  d["update_check"] = cfg.updateCheck;
  File f = LittleFS.open(CFG_TMP, "w");
  if (!f)
    return false;
  const size_t n = serializeJson(d, f);
  f.close();
  if (n == 0)
    return false;
  // LittleFS renames over an existing file atomically – the old file is not deleted first
  if (LittleFS.rename(CFG_TMP, CFG_PATH))
    return true;
  LittleFS.remove(CFG_PATH);
  return LittleFS.rename(CFG_TMP, CFG_PATH);
}

void resetSettings() {
  LittleFS.remove(CFG_PATH);
  LittleFS.remove(CFG_TMP);
  applyDefaults();
  cfg.apPass = randomPass();
}
