#include "github_update.h"

#include <ESP8266HTTPClient.h>
#include <ESP8266WiFi.h>
#include <Updater.h>
#include <WiFiClientSecureBearSSL.h>
#include <time.h>

#include "logbuf.h"
#include "settings.h"
#include "update_roots.h"

#ifndef FW_VERSION
#define FW_VERSION "dev"
#endif

UpdateInfo upd;
void (*updBeforeTls)() = nullptr;

namespace {

const char *TAG = "update";
constexpr uint32_t AUTO_FIRST_MS = 2UL * 60UL * 1000UL;          // první kontrola 2 min po startu
constexpr uint32_t AUTO_PERIOD_MS = 24UL * 60UL * 60UL * 1000UL;  // pak jednou denně
constexpr uint32_t AUTO_RETRY_MS = 60UL * 60UL * 1000UL;          // po chybě za hodinu
constexpr uint32_t MIN_BLOCK = 17500;  // TLS potřebuje souvislý 16 kB RX buffer

bool reqCheck = false;
bool reqInstall = false;
uint32_t nextAuto = AUTO_FIRST_MS;

// "0.1.12" -> {0,1,12}; cokoliv jiného (např. "dev-abc") -> {0,0,0}
void parseVer(const String &v, long out[3]) {
  out[0] = out[1] = out[2] = 0;
  if (!v.length() || !isDigit(v[0]))
    return;
  int part = 0;
  long cur = 0;
  for (size_t i = 0; i < v.length() && part < 3; i++) {
    const char c = v[i];
    if (isDigit(c)) {
      cur = cur * 10 + (c - '0');
    } else if (c == '.') {
      out[part++] = cur;
      cur = 0;
    } else {
      break;
    }
  }
  if (part < 3)
    out[part] = cur;
}

String heapStr() {
  return String(F("volná RAM ")) + ESP.getFreeHeap() + F(" B, největší blok ") + ESP.getMaxFreeBlockSize() + F(" B");
}

bool heapOk() {
  if (updBeforeTls)
    updBeforeTls();
  if (ESP.getMaxFreeBlockSize() >= MIN_BLOCK)
    return true;
  upd.error = String(F("málo paměti pro HTTPS (")) + heapStr() + F(")");
  return false;
}

// Text chyby HTTP klienta doplněný o chybu TLS (BearSSL) a stav paměti
String netError(const __FlashStringHelper *what, int code, BearSSL::WiFiClientSecure &client) {
  String e = String(what) + F(": ");
  if (code > 0)
    return e + F("HTTP ") + code;
  e += HTTPClient::errorToString(code);
  char buf[96];
  const int ssl = client.getLastSSLError(buf, sizeof(buf));
  if (ssl)
    e += String(F(" – TLS ")) + ssl + F(": ") + buf;
  e += String(F(" (")) + heapStr() + F(")");
  return e;
}

}  // namespace

int compareVersions(const String &a, const String &b) {
  long x[3], y[3];
  parseVer(a, x);
  parseVer(b, y);
  for (int i = 0; i < 3; i++) {
    if (x[i] != y[i])
      return x[i] < y[i] ? -1 : 1;
  }
  return 0;
}

bool updCheck() {
  upd.error = "";
  if (WiFi.status() != WL_CONNECTED) {
    upd.error = F("Wi-Fi není připojená");
    return false;
  }
  const time_t now = time(nullptr);
  if (now < 1700000000) {
    upd.error = F("čas ještě není synchronizovaný (NTP), zkus to za chvíli");
    return false;
  }
  if (!heapOk())
    return false;

  upd.busy = true;
  bool ok = false;
  {
    BearSSL::X509List roots(UPDATE_ROOTS_PEM);
    BearSSL::WiFiClientSecure client;
    client.setTrustAnchors(&roots);
    client.setX509Time(now);
    HTTPClient http;
    http.setTimeout(10000);
    http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
    http.setUserAgent(F("housecontrol-slwf01pro/" FW_VERSION));
    const String url = updateUrl();
    if (!http.begin(client, url)) {
      upd.error = F("neplatná adresa manifestu");
    } else {
      const int code = http.GET();
      if (code != HTTP_CODE_OK) {
        upd.error = netError(F("manifest"), code, client);
      } else {
        JsonDocument d;
        const DeserializationError err = deserializeJson(d, http.getString());
        if (err || !d["version"].is<const char *>() || !d["url"].is<const char *>()) {
          upd.error = F("manifest: neplatný JSON");
        } else {
          upd.latest = d["version"].as<const char *>();
          upd.url = d["url"].as<const char *>();
          upd.md5 = d["md5"] | "";
          upd.size = d["size"] | 0;
          upd.available = compareVersions(upd.latest, FW_VERSION) > 0;
          upd.checked = true;
          upd.checkedAt = millis();
          ok = true;
        }
      }
      http.end();
    }
  }
  upd.busy = false;
  if (ok)
    LOGI(TAG, "Nejnovější verze %s, nainstalovaná %s%s", upd.latest.c_str(), FW_VERSION,
         upd.available ? " – je dostupná aktualizace" : "");
  else
    LOGW(TAG, "Kontrola aktualizací selhala: %s", upd.error.c_str());
  return ok;
}

bool updInstall() {
  if (!upd.checked && !updCheck())
    return false;
  upd.error = "";
  if (!upd.available) {
    upd.error = F("žádná novější verze");
    return false;
  }
  if (!upd.url.startsWith(F("https://")) || upd.md5.length() != 32) {
    upd.error = F("manifest neobsahuje platnou adresu nebo MD5");
    return false;
  }
  if (!heapOk())
    return false;

  LOGI(TAG, "Stahuji firmware %s", upd.latest.c_str());
  upd.busy = upd.installing = true;
  bool ok = false;
  {
    // Spojení pro .bin se neověřuje certifikátem (GitHub přesměrovává na CDN s měnícími se certifikáty).
    // Integritu zaručuje MD5 z manifestu, který byl stažen přes ověřené HTTPS. Bez shody se nic neaktivuje.
    BearSSL::WiFiClientSecure client;
    client.setInsecure();
    HTTPClient http;
    http.setTimeout(15000);
    http.setFollowRedirects(HTTPC_FORCE_FOLLOW_REDIRECTS);
    http.setUserAgent(F("housecontrol-slwf01pro/" FW_VERSION));
    if (!http.begin(client, upd.url)) {
      upd.error = F("neplatná adresa firmwaru");
    } else {
      const int code = http.GET();
      const int len = http.getSize();
      if (code != HTTP_CODE_OK) {
        upd.error = netError(F("stažení"), code, client);
      } else if (len <= 0) {
        upd.error = F("server neposlal velikost souboru");
      } else if (upd.size && (uint32_t)len != upd.size) {
        upd.error = String(F("nesouhlasí velikost (")) + len + F(" B, manifest ") + upd.size + F(" B)");
      } else if (!Update.begin(len)) {
        upd.error = String(F("nelze začít zápis: ")) + Update.getErrorString();
      } else {
        Update.setMD5(upd.md5.c_str());
        const size_t written = Update.writeStream(*http.getStreamPtr());
        if (written != (size_t)len) {
          upd.error = String(F("staženo jen ")) + written + F(" z ") + len + F(" B");
          Update.end(true);  // zahodí rozepsanou aktualizaci
        } else if (!Update.end()) {
          upd.error = String(F("ověření selhalo: ")) + Update.getErrorString();
          Update.end(true);
        } else {
          ok = true;
        }
      }
      http.end();
    }
  }
  upd.busy = upd.installing = false;
  if (!ok) {
    LOGE(TAG, "Aktualizace selhala: %s", upd.error.c_str());
    return false;
  }
  LOGI(TAG, "Firmware %s nainstalován, restartuji", upd.latest.c_str());
  delay(300);
  ESP.restart();
  return true;
}

void updRequestCheck() { reqCheck = true; }
void updRequestInstall() { reqInstall = true; }

void updLoop() {
  if (reqInstall) {
    reqInstall = reqCheck = false;
    updInstall();
    return;
  }
  if (reqCheck) {
    reqCheck = false;
    updCheck();
    return;
  }
  if (cfg.updateCheck && WiFi.status() == WL_CONNECTED && (int32_t)(millis() - nextAuto) >= 0) {
    nextAuto = millis() + (updCheck() ? AUTO_PERIOD_MS : AUTO_RETRY_MS);
  }
}

void updToJson(JsonObject o) {
  o["installed"] = FW_VERSION;
  o["checked"] = upd.checked;
  if (upd.checked) {
    o["latest"] = upd.latest;
    o["available"] = upd.available;
    o["age"] = (millis() - upd.checkedAt) / 1000;
  }
  o["busy"] = upd.busy;
  if (upd.error.length())
    o["error"] = upd.error;
  o["auto"] = cfg.updateCheck;
}
