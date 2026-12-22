#pragma once
#include <Arduino.h>

// Trvalé nastavení uložené v LittleFS (/config.json)
struct Settings {
  String displayName;  // zobrazované jméno (UTF-8, s diakritikou)
  String hostname;     // DHCP hostname, mDNS, AP SSID, MQTT client ID
  String wifiSsid;
  String wifiPass;
  String mqttHost;     // prázdné = MQTT vypnuté
  uint16_t mqttPort = 1883;
  String mqttUser;
  String mqttPass;
  String mqttTopic;    // prázdné = použije se hostname
  String webPass;      // prázdné = webové rozhraní bez hesla (uživatel "admin")
  String apPass;       // heslo záložního AP při výpadku uložené Wi-Fi (náhodné, vznikne při prvním startu)
  bool beeper = false;
  bool displayOff = false;     // displej jednotky má být trvale zhasnutý
  bool followMeEnabled = false;
  bool followMeInverted = false;
  uint16_t followMeTimeout = 600;  // s, po této době bez nové teploty se Follow Me přestane posílat
  bool debugLog = false;
  String updateUrl;          // manifest aktualizací (JSON), prázdné = výchozí GitHub
  bool updateCheck = true;   // jednou denně zkontrolovat novou verzi (jen bez MQTT – s backendem rozhoduje backend)
};

// Výchozí zdroj aktualizací: manifest v repozitáři projektu
#define DEFAULT_UPDATE_URL "https://raw.githubusercontent.com/tlkounev/housecontrol/main/firmware/manifest.json"

extern Settings cfg;

String defaultHostname();
bool isValidHostname(const String &h);
bool loadSettings();
bool saveSettings();
void resetSettings();
String baseTopic();
String updateUrl();
