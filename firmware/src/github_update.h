#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>

// Aktualizace firmwaru z GitHubu.
// Manifest (JSON: version, url, size, md5) se stáhne přes HTTPS s ověřením certifikátu.
// Samotný .bin se stáhne z GitHub Releases a před aktivací se ověří MD5 z manifestu.
struct UpdateInfo {
  bool checked = false;     // proběhla úspěšná kontrola
  bool available = false;   // na GitHubu je novější verze
  String latest;            // verze z manifestu
  String url;
  String md5;
  uint32_t size = 0;
  String error;             // poslední chyba (prázdné = bez chyby)
  uint32_t checkedAt = 0;   // millis() poslední kontroly
  bool busy = false;        // probíhá kontrola nebo instalace
  bool installing = false;
};

extern UpdateInfo upd;

// Volá se před navázáním HTTPS (uvolnění paměti, např. odpojení MQTT)
extern void (*updBeforeTls)();

int compareVersions(const String &a, const String &b);
bool updCheck();                  // blokuje ~1–3 s
bool updInstall();                // blokuje; při úspěchu restartuje modul
void updRequestCheck();           // odložená kontrola (provede se v updLoop)
void updRequestInstall();         // odložená instalace (provede se v updLoop)
void updLoop();                   // volat z loop(): odložené akce + denní automatická kontrola
void updToJson(JsonObject o);
