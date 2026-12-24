#include "github_update.h"

#include <ESP8266HTTPClient.h>
#include <ESP8266WiFi.h>
#include <LittleFS.h>
#include <Updater.h>
#include <WiFiClientSecureBearSSL.h>
#include <time.h>

extern "C" {
#include <user_interface.h>
}

#include "logbuf.h"
#include "settings.h"
#include "update_roots.h"

#ifndef FW_VERSION
#define FW_VERSION "dev"
#endif

UpdateInfo upd;

static int16_t imageModeByte = -1;  // flash mode byte from the header of the image being uploaded (-1 = unknown)

void updNoteHeader(const uint8_t *data, size_t len) {
  imageModeByte = (len > 2 && data[0] == 0xE9) ? data[2] : -1;
}

void HeaderFixHash::begin() {
  first_ = true;
  inner_->begin();
}

void HeaderFixHash::add(const void *data, uint32_t len) {
  if (first_) {
    first_ = false;
    const uint8_t *p = static_cast<const uint8_t *>(data);
    if (imageModeByte >= 0 && len > 2 && p[0] == 0xE9 && p[2] != imageModeByte) {
      uint8_t head[4] = {p[0], p[1], (uint8_t)imageModeByte, len > 3 ? p[3] : (uint8_t)0};
      const uint32_t n = len < 4 ? len : 4;
      inner_->add(head, n);
      if (len > n)
        inner_->add(p + n, len - n);
      return;
    }
  }
  inner_->add(data, len);
}

namespace {

const char *TAG = "update";
const char *REQ_PATH = "/upd_req.txt";
const char *RES_PATH = "/upd_res.json";
const char *LOG_PATH = "/upd_log.txt";        // log of the last update mode
const char *DONE_MARK = "-- konec --";
constexpr time_t VALID_TIME = 1700000000;
constexpr uint32_t MIN_BLOCK = 17500;  // TLS needs a contiguous 16 kB RX buffer

// "0.1.12" -> {0,1,12}; anything else (e.g. "dev-abc") -> {0,0,0}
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
  if (ESP.getMaxFreeBlockSize() >= MIN_BLOCK)
    return true;
  upd.error = String(F("málo paměti pro HTTPS (")) + heapStr() + F(")");
  return false;
}

// HTTP client error text with the TLS error (BearSSL) and the memory state added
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

time_t nowOrZero() {
  const time_t t = time(nullptr);
  return t >= VALID_TIME ? t : 0;
}

void saveResult() {
  JsonDocument d;
  d["checked"] = upd.checked;
  d["latest"] = upd.latest;
  d["url"] = upd.url;
  d["md5"] = upd.md5;
  d["size"] = upd.size;
  d["error"] = upd.error;
  d["ts"] = upd.ts;
  File f = LittleFS.open(RES_PATH, "w");
  if (!f)
    return;
  serializeJson(d, f);
  f.close();
}

void loadResult() {
  File f = LittleFS.open(RES_PATH, "r");
  if (!f)
    return;
  JsonDocument d;
  const bool ok = !deserializeJson(d, f);
  f.close();
  if (!ok)
    return;
  upd.checked = d["checked"] | false;
  upd.latest = d["latest"] | "";
  upd.url = d["url"] | "";
  upd.md5 = d["md5"] | "";
  upd.size = d["size"] | 0;
  upd.error = d["error"] | "";
  upd.ts = d["ts"] | 0;
  upd.available = upd.checked && compareVersions(upd.latest, FW_VERSION) > 0;
}

bool doCheck() {
  upd.error = "";
  LOGI(TAG, "Stahuji manifest %s (%s)", updateUrl().c_str(), heapStr().c_str());
  if (!heapOk())
    return false;
  bool ok = false;
  {
    BearSSL::X509List roots(UPDATE_ROOTS_PEM);
    BearSSL::WiFiClientSecure client;
    client.setTrustAnchors(&roots);
    client.setX509Time(time(nullptr));
    HTTPClient http;
    http.setTimeout(10000);
    http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
    http.setUserAgent(F("housecontrol-slwf01pro/" FW_VERSION));
    if (!http.begin(client, updateUrl())) {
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
          upd.checked = true;
          ok = true;
        }
      }
      http.end();
    }
  }
  upd.available = upd.checked && compareVersions(upd.latest, FW_VERSION) > 0;
  if (ok)
    LOGI(TAG, "Nejnovější verze %s, nainstalovaná %s", upd.latest.c_str(), FW_VERSION);
  else
    LOGW(TAG, "Kontrola selhala: %s", upd.error.c_str());
  return ok;
}

bool doInstall() {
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
  bool ok = false;
  {
    // The connection for the .bin is not verified by a certificate (GitHub redirects to a CDN with changing certificates).
    // Integrity is guaranteed by the MD5 of the manifest downloaded over verified HTTPS. Without a match nothing is activated.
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
        WiFiClient *s = http.getStreamPtr();
        uint8_t buf[1024];
        size_t written = 0;
        uint32_t lastData = millis();
        while (written < (size_t)len && millis() - lastData < 20000) {
          const size_t avail = s->available();
          if (!avail) {
            if (!s->connected())
              break;
            delay(2);
            continue;
          }
          const int n = s->readBytes(buf, avail < sizeof(buf) ? avail : sizeof(buf));
          if (n <= 0)
            continue;
          if (written == 0)
            updNoteHeader(buf, n);
          if (Update.write(buf, n) != (size_t)n)
            break;
          written += n;
          lastData = millis();
          yield();
        }
        if (written != (size_t)len) {
          upd.error = String(F("staženo jen ")) + written + F(" z ") + len + F(" B");
          Update.end(true);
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
  if (ok)
    LOGI(TAG, "Firmware %s nainstalován", upd.latest.c_str());
  else
    LOGE(TAG, "Instalace selhala: %s", upd.error.c_str());
  return ok;
}

// Update mode: only Wi-Fi + NTP + the action, nothing else runs (as much free RAM as possible).
// Everything is written to LOG_PATH so that it can be seen even after a crash or a restart.
[[noreturn]] void runUpdateMode(const String &action) {
  LittleFS.remove(LOG_PATH);
  logMirrorToFile(LOG_PATH);
  // Certificate verification and the TLS key exchange take over 3 s at 80 MHz and the software watchdog would kill them
  system_update_cpu_freq(SYS_CPU_160MHZ);
  LOGI(TAG, "Aktualizační režim: %s, firmware %s, %u MHz (%s)", action.c_str(), FW_VERSION, system_get_cpu_freq(),
       heapStr().c_str());
  upd.error = "";
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.hostname(cfg.hostname);
  if (cfg.wifiSsid.length())
    WiFi.begin(cfg.wifiSsid.c_str(), cfg.wifiPass.c_str());
  else
    WiFi.begin();
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 25000)
    delay(100);
  LOGI(TAG, "Wi-Fi: %s (%s)", WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString().c_str() : "nepřipojeno",
       heapStr().c_str());
  if (WiFi.status() != WL_CONNECTED) {
    upd.error = F("Wi-Fi se nepřipojila");
  } else {
    configTime("CET-1CEST,M3.5.0,M10.5.0/3", "pool.ntp.org", "time.cloudflare.com");  // log in local time
    t0 = millis();
    while (!nowOrZero() && millis() - t0 < 15000)
      delay(100);
    LOGI(TAG, "Čas: %s", nowOrZero() ? "OK" : "nesynchronizován");
    if (!nowOrZero())
      upd.error = F("nepodařilo se získat čas (NTP)");
    else if (action == "install" && upd.available && upd.md5.length() == 32)
      doInstall();  // target from the last check or from the backend – the manifest is not downloaded again
    else if (doCheck() && action == "install")
      doInstall();  // on success the restart below goes straight into the new firmware
  }
  upd.ts = nowOrZero();
  saveResult();
  LOGI(TAG, "%s", DONE_MARK);
  logMirrorToFile(nullptr);
  delay(200);
  ESP.restart();
  for (;;)
    delay(1000);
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

void updBootHook() {
  loadResult();
  // An update mode that did not finish (crash, power cut): show it instead of a silent nothing
  File lf = LittleFS.open(LOG_PATH, "r");
  if (lf) {
    const String text = lf.readString();
    lf.close();
    if (text.length() && text.indexOf(DONE_MARK) < 0 && !LittleFS.exists(REQ_PATH)) {
      upd.error = String(F("aktualizační režim se nedokončil (restart: ")) + ESP.getResetReason() + F(") – viz log aktualizace");
      String done = String(DONE_MARK) + F(" (přerušeno)\n");
      File a = LittleFS.open(LOG_PATH, "a");
      if (a) {
        a.print(done);
        a.close();
      }
      saveResult();
    }
  }
  File f = LittleFS.open(REQ_PATH, "r");
  if (!f)
    return;
  String action = f.readString();
  f.close();
  action.trim();
  // The request is deleted before anything is tried – a restart loop can never arise
  LittleFS.remove(REQ_PATH);
  if (action == "check" || action == "install")
    runUpdateMode(action);
}

String updSetTarget(const String &version, const String &url, const String &md5, uint32_t size) {
  if (!url.startsWith(F("https://")) || url.length() > 300)
    return F("adresa firmwaru musí začínat https://");
  if (md5.length() != 32)
    return F("chybí MD5");
  for (size_t i = 0; i < md5.length(); i++)
    if (!isHexadecimalDigit(md5[i]))
      return F("neplatné MD5");
  if (compareVersions(version, FW_VERSION) <= 0)
    return String(F("verze ")) + version + F(" není novější než ") + FW_VERSION;
  upd.latest = version;
  upd.url = url;
  upd.md5 = md5;
  upd.md5.toLowerCase();
  upd.size = size;
  upd.checked = true;
  upd.available = true;
  upd.error = "";
  upd.ts = nowOrZero();
  saveResult();
  return "";
}

bool updRequest(const char *action) {
  File f = LittleFS.open(REQ_PATH, "w");
  if (!f)
    return false;
  f.print(action);
  f.close();
  LOGI(TAG, "Požadavek '%s' – restart do aktualizačního režimu", action);
  return true;
}

void updLoop() {
  static uint32_t lastTry = 0;
  // With MQTT (a backend) the backend decides about checks – the module does not restart itself for them
  if (!cfg.updateCheck || cfg.mqttHost.length() || millis() < 10UL * 60UL * 1000UL)
    return;
  if (lastTry && millis() - lastTry < 60UL * 60UL * 1000UL)
    return;
  const time_t now = nowOrZero();
  if (!now)
    return;
  struct tm lt;
  localtime_r(&now, &lt);
  if (lt.tm_hour != 3)
    return;
  lastTry = millis();
  if (upd.ts && now - (time_t)upd.ts < 20 * 3600)
    return;
  if (updRequest("check")) {
    delay(200);
    ESP.restart();
  }
}

void updToJson(JsonObject o) {
  o["installed"] = FW_VERSION;
  o["checked"] = upd.checked;
  if (upd.checked) {
    o["latest"] = upd.latest;
    o["available"] = upd.available;
  }
  if (upd.ts)
    o["ts"] = upd.ts;
  const time_t now = nowOrZero();
  if (upd.ts && now >= (time_t)upd.ts)
    o["age"] = (uint32_t)(now - upd.ts);
  if (upd.error.length())
    o["error"] = upd.error;
  o["auto"] = cfg.updateCheck;
}

String updLastLog() {
  File f = LittleFS.open(LOG_PATH, "r");
  if (!f)
    return String();
  String t = f.readString();
  f.close();
  return t;
}
