#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Updater.h>

// Aktualizace firmwaru z GitHubu.
//
// HTTPS na ESP8266 potřebuje ~30 kB RAM, což při běžném provozu (web, MQTT, klimatizace) není volné.
// Kontrola i instalace proto běží v samostatném "aktualizačním režimu": modul si zapíše požadavek,
// restartuje se, spustí jen Wi-Fi, provede akci, výsledek uloží do LittleFS a restartuje se zpět
// (po úspěšné instalaci rovnou do nového firmwaru). Trvá to ~15–60 s, klimatizace běží dál sama.
//
// Manifest (JSON: version, url, size, md5) se stahuje přes HTTPS s ověřením certifikátu,
// .bin z GitHub Releases se před aktivací ověří MD5 z manifestu.
struct UpdateInfo {
  bool checked = false;     // existuje výsledek úspěšné kontroly
  bool available = false;   // na GitHubu je novější verze
  String latest;            // verze z manifestu
  String url;
  String md5;
  uint32_t size = 0;
  String error;             // chyba poslední akce (prázdné = bez chyby)
  uint32_t ts = 0;          // čas (epoch) poslední akce, 0 = neznámý
};

extern UpdateInfo upd;

// Ověření podpisu: Updater při zápisu přepíše v hlavičce obrazu bajt režimu flash (offset 2) na režim čipu, pokud
// se liší, a hash pak počítá z flash – s přepsaným bajtem podpis nesedí (Arduino core 3.1.2). Původní bajt se
// proto zaznamená z prvních dat (updNoteHeader) a HeaderFixHash ho při hashování vrátí.
void updNoteHeader(const uint8_t *data, size_t len);
class HeaderFixHash : public UpdaterHashClass {
public:
  explicit HeaderFixHash(UpdaterHashClass *inner) : inner_(inner) {}
  void begin() override;
  void add(const void *data, uint32_t len) override;
  void end() override { inner_->end(); }
  int len() override { return inner_->len(); }
  const void *hash() override { return inner_->hash(); }
  const unsigned char *oid() override { return inner_->oid(); }

private:
  UpdaterHashClass *inner_;
  bool first_ = true;
};

int compareVersions(const String &a, const String &b);

// Volat v setup() hned po loadSettings(). Pokud čeká požadavek, provede ho a modul restartuje (nevrací se).
// Jinak jen načte výsledek poslední akce.
void updBootHook();
// Zapíše požadavek ("check" nebo "install"); volající pak modul restartuje
bool updRequest(const char *action);
// Cíl instalace zadaný zvenku (backend zná manifest): instalace pak manifest znovu nestahuje.
// Vrací chybu, nebo prázdný řetězec. Integritu hlídá MD5 a (s klíčem) podpis firmwaru.
String updSetTarget(const String &version, const String &url, const String &md5, uint32_t size);
// Denní automatická kontrola (kolem 3:00, jen když je zapnutá a modul nemá MQTT); sama restartuje modul
void updLoop();
void updToJson(JsonObject o);
// Text logu posledního aktualizačního režimu (prázdný, pokud ještě neproběhl)
String updLastLog();
