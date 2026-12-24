#pragma once
#include <Arduino.h>

// Permanent settings stored in LittleFS (/config.json)
struct Settings {
  String displayName;  // displayed name (UTF-8, with diacritics)
  String hostname;     // DHCP hostname, mDNS, AP SSID, MQTT client ID
  String wifiSsid;
  String wifiPass;
  String mqttHost;     // empty = MQTT off
  uint16_t mqttPort = 1883;
  String mqttUser;
  String mqttPass;
  String mqttTopic;    // empty = the hostname is used
  String webPass;      // empty = web UI without a password (user "admin")
  String apPass;       // password of the fallback AP when the stored Wi-Fi is down (random, made on the first start)
  bool beeper = false;
  bool displayOff = false;     // the unit's display is to stay off
  bool followMeEnabled = false;
  bool followMeInverted = false;
  uint16_t followMeTimeout = 600;  // s, after this time without a new temperature Follow Me is no longer sent
  bool debugLog = false;
  String updateUrl;          // update manifest (JSON), empty = the default GitHub
  bool updateCheck = true;   // check for a new version once a day (only without MQTT – with a backend the backend decides)
};

// Default update source: the manifest in the project's repository
#define DEFAULT_UPDATE_URL "https://raw.githubusercontent.com/tlkounev/housecontrol/main/firmware/manifest.json"

extern Settings cfg;

String defaultHostname();
bool isValidHostname(const String &h);
bool loadSettings();
bool saveSettings();
void resetSettings();
String baseTopic();
String updateUrl();
