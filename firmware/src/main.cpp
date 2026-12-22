// Vlastní firmware pro SMLIGHT SLWF-01pro v2.1 + klimatizace Midea (UART)
// - webové rozhraní + REST API (funguje samostatně, bez serveru)
// - volitelné MQTT (zapne se vyplněním adresy brokeru)
// - nastavitelné jméno/hostname, OTA přes web, záložní AP s captive portálem
// - IR Follow Me přes pad FOLLOW ME (GPIO13)

#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <ESP8266WebServer.h>
#include <ESP8266WiFi.h>
#include <ESP8266mDNS.h>
#include <LittleFS.h>
#include <PubSubClient.h>
#include <SoftwareSerial.h>
#include <Updater.h>
#include <WiFiClientSecureBearSSL.h>
#include <math.h>
#include <time.h>

#include <Appliance/AirConditioner/AirConditioner.h>

#include "display_guard.h"
#include "followme_ir.h"
#include "github_update.h"
#include "logbuf.h"
#include "settings.h"
#include "web_ui.h"

#ifndef FW_VERSION
#define FW_VERSION "dev"
#endif
// Značka verze v obrazu (N10): modul ji hledá v nahrávaném souboru a starší verzi odmítne. Používá se i ve výpisu
// při startu, aby ji linker neodstranil.
static const char FW_MARK[] = "HCFWVER:" FW_VERSION;

using dudanov::Optional;
using namespace dudanov::midea;
using namespace dudanov::midea::ac;

// ---------------------------------------------------------------------------
// Hardware SLWF-01pro v2.1 (podle slwf01pro_v2.1.yaml od SMLIGHT)
// ---------------------------------------------------------------------------
static constexpr uint8_t PIN_UART_RX = 14;
static constexpr uint8_t PIN_UART_TX = 12;
static constexpr uint8_t PIN_IR = 13;
static constexpr uint8_t PIN_BUTTON = 0;  // tlačítko FLH: podržet 10 s = tovární nastavení

static const char *AP_PASSWORD = "slwf01pro";  // jen bez uložené Wi-Fi a po stisku tlačítka (výchozí, viz README)
static const char *DEVICE = "SMLIGHT SLWF-01pro v2.1";
static constexpr uint32_t AP_AFTER_OUTAGE = 15UL * 60UL * 1000UL;  // uložená Wi-Fi nedostupná tak dlouho -> AP s heslem zařízení
static const char *TZ_INFO = "CET-1CEST,M3.5.0,M10.5.0/3";
static const char *TAG = "main";

// ---------------------------------------------------------------------------
// UART se sledováním posledního příjmu (indikace spojení s jednotkou)
// ---------------------------------------------------------------------------
class CountingStream : public Stream {
 public:
  explicit CountingStream(Stream &s) : s_(s) {}
  int available() override { return s_.available(); }
  int read() override {
    const int c = s_.read();
    if (c >= 0)
      lastRx = millis();
    return c;
  }
  int peek() override { return s_.peek(); }
  using Print::write;
  size_t write(uint8_t b) override { return s_.write(b); }
  size_t write(const uint8_t *b, size_t n) override { return s_.write(b, n); }
  uint32_t lastRx = 0;

 private:
  Stream &s_;
};

// Přístup k chráněným členům knihovny
class MideaAC : public AirConditioner {
 public:
  bool isBusy() const { return this->m_sendControl; }
  Mode lastMode() const { return this->m_status.getRawMode(); }

  // Stav displeje knihovna nečte: vlastní dotaz na stav (stejný jako v knihovně) s přečtením bajtu 14
  bool displayKnown = false;
  bool displayLit = false;
  void m_onIdle() override {
    QueryStateData data{};
    this->m_queueRequest(FrameType::DEVICE_QUERY, std::move(data),
                         [this](FrameData d) -> ResponseStatus { return this->readStatus(std::move(d)); });
  }
  // Přepnutí displeje; beep = stejná zpráva jako v knihovně (jednotka pípne), jinak bez bitu 0x40
  void toggleDisplay(bool beep) {
    const uint8_t payload[] = {0x41, (uint8_t)(beep ? 0x61 : 0x21), 0x00, 0xFF, 0x02, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00,
                               0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, (uint8_t)random(256)};
    FrameData data(payload, sizeof(payload));
    data.appendCRC();
    this->m_queueRequest(FrameType::DEVICE_QUERY, std::move(data),
                         [this](FrameData d) -> ResponseStatus { return this->readStatus(std::move(d)); });
  }

 private:
  ResponseStatus readStatus(FrameData d) {
    if (d.hasStatus() && d.size() > 14) {
      const bool lit = (d.data()[14] & 0x70) != 0x70;
      if (!displayKnown || lit != displayLit) {
        displayKnown = true;
        displayLit = lit;
        this->sendUpdate();
      }
    }
    return this->m_readStatus(std::move(d));
  }

 public:

  // Experimentální dotaz na sériové číslo jednotky (zpráva 0x07 GET_ELECTRONIC_ID, kterou používá
  // originální Midea dongle). Formát odpovědi není zdokumentovaný: celou odpověď zalogujeme
  // a jako SN vezmeme nejdelší úsek tisknutelných ASCII znaků (aspoň 8).
  bool snRequested = false;
  String sn;
  void requestSerial() {
    snRequested = true;
    static const uint8_t payload[] = {0x00};
    FrameData data(payload, sizeof(payload));
    data.appendCRC();
    this->m_queueRequest(
        FrameType::GET_ELECTRONIC_ID, std::move(data),
        [this](FrameData d) -> ResponseStatus {
          String hex;
          String best, cur;
          for (uint8_t i = 0; i < d.size(); i++) {
            char b[4];
            snprintf(b, sizeof(b), "%02X ", d.data()[i]);
            hex += b;
            const char c = (char)d.data()[i];
            if (c >= 0x21 && c <= 0x7E) {
              cur += c;
            } else {
              if (cur.length() > best.length())
                best = cur;
              cur = "";
            }
          }
          if (cur.length() > best.length())
            best = cur;
          LOGI("ac", "Odpověď 0x07 (%u B): %s", d.size(), hex.c_str());
          if (best.length() >= 8) {
            sn = best;
            LOGI("ac", "Sériové číslo jednotky: %s", sn.c_str());
          } else {
            LOGI("ac", "Sériové číslo v odpovědi nenalezeno");
          }
          return RESPONSE_OK;
        },
        nullptr, []() { LOGI("ac", "Jednotka na dotaz na sériové číslo (0x07) neodpověděla"); });
  }
};

static SoftwareSerial acSerial(PIN_UART_RX, PIN_UART_TX);
static CountingStream acStream(acSerial);
static MideaAC aircon;  // ne "ac" – kolize s namespace dudanov::midea::ac

static ESP8266WebServer server(80);
// Podepsané aktualizace: veřejný klíč v src/signing_key.h (vzniká v CI z firmware/signing/public.pem).
// S klíčem modul přijme jen firmware podepsaný soukromým klíčem projektu – z webu i z GitHubu.
#if __has_include("signing_key.h")
#include "signing_key.h"
static BearSSL::PublicKey signPubKey(SIGNING_PUBKEY_PEM);
static BearSSL::HashSHA256 signHash;
static BearSSL::SigningVerifier signVerifier(&signPubKey);
static HeaderFixHash signHashFixed(&signHash);
static constexpr bool SIGNING = true;
#define SIGNING_HASH (&signHashFixed)
#define SIGNING_VERIFY (&signVerifier)
#else
static constexpr bool SIGNING = false;
#define SIGNING_HASH nullptr
#define SIGNING_VERIFY nullptr
#endif
static bool unsignedAllowed = !SIGNING;  // tlačítkem (3–9 s) povoleno do restartu – záchrana bez USB
static DNSServer dns;
static WiFiClient mqttNet;
static PubSubClient mqtt(mqttNet);

// ---------------------------------------------------------------------------
// Stav
// ---------------------------------------------------------------------------
static bool apActive = false;
static uint32_t apStarted = 0;
static bool wasConnected = false;
static uint32_t lastConnected = 0;
static bool mdnsStarted = false;
static bool legacyCreds = false;  // zkouší se Wi-Fi uložená v SDK (po přechodu z ESPHome)
static uint32_t rebootAt = 0;
static bool stateDirty = true;
static uint32_t lastStatePublish = 0;
static uint32_t mqttLastTry = 0;
static uint8_t mqttFailures = 0;
static uint32_t buttonPressed = 0;
static uint32_t pubRetryAt = 0;
static bool apDefaultPass = false;  // AP běží s výchozím heslem (bez uložené Wi-Fi / tlačítko)

struct PendingCmd {
  bool has = false;
  Optional<bool> power;
  Optional<Mode> mode;
  Optional<float> target;
  Optional<FanMode> fan;
  Optional<SwingMode> swing;
  Optional<Preset> preset;
  Optional<bool> display;  // true = má svítit, false = má být trvale zhasnutý
};
static PendingCmd pending;
static DisplayGuard displayGuard;

// Follow Me
static bool fmHave = false;
static float fmTemp = 0;
static uint32_t fmUpdated = 0;
static uint32_t fmLastSent = 0;
static int fmLastSentValue = -1;

// ---------------------------------------------------------------------------
// Převody názvů
// ---------------------------------------------------------------------------
static const char *modeName(Mode m) {
  switch (m) {
    case Mode::MODE_OFF: return "off";
    case Mode::MODE_AUTO: return "auto";
    case Mode::MODE_COOL: return "cool";
    case Mode::MODE_DRY: return "dry";
    case Mode::MODE_HEAT: return "heat";
    case Mode::MODE_FAN_ONLY: return "fan_only";
  }
  return "unknown";
}

static bool parseMode(const String &s, Mode &m) {
  if (s == "off") m = Mode::MODE_OFF;
  else if (s == "auto") m = Mode::MODE_AUTO;
  else if (s == "cool") m = Mode::MODE_COOL;
  else if (s == "dry") m = Mode::MODE_DRY;
  else if (s == "heat") m = Mode::MODE_HEAT;
  else if (s == "fan_only") m = Mode::MODE_FAN_ONLY;
  else return false;
  return true;
}

static const char *fanName(FanMode f) {
  switch (f) {
    case FanMode::FAN_AUTO: return "auto";
    case FanMode::FAN_SILENT: return "silent";
    case FanMode::FAN_LOW: return "low";
    case FanMode::FAN_MEDIUM: return "medium";
    case FanMode::FAN_HIGH: return "high";
    case FanMode::FAN_TURBO: return "turbo";
  }
  return "unknown";
}

static bool parseFan(const String &s, FanMode &f) {
  if (s == "auto") f = FanMode::FAN_AUTO;
  else if (s == "silent") f = FanMode::FAN_SILENT;
  else if (s == "low") f = FanMode::FAN_LOW;
  else if (s == "medium") f = FanMode::FAN_MEDIUM;
  else if (s == "high") f = FanMode::FAN_HIGH;
  else if (s == "turbo") f = FanMode::FAN_TURBO;
  else return false;
  return true;
}

static const char *swingName(SwingMode s) {
  switch (s) {
    case SwingMode::SWING_OFF: return "off";
    case SwingMode::SWING_VERTICAL: return "vertical";
    case SwingMode::SWING_HORIZONTAL: return "horizontal";
    case SwingMode::SWING_BOTH: return "both";
  }
  return "unknown";
}

static bool parseSwing(const String &s, SwingMode &w) {
  if (s == "off") w = SwingMode::SWING_OFF;
  else if (s == "vertical") w = SwingMode::SWING_VERTICAL;
  else if (s == "horizontal") w = SwingMode::SWING_HORIZONTAL;
  else if (s == "both") w = SwingMode::SWING_BOTH;
  else return false;
  return true;
}

static const char *presetName(Preset p) {
  switch (p) {
    case Preset::PRESET_NONE: return "none";
    case Preset::PRESET_SLEEP: return "sleep";
    case Preset::PRESET_TURBO: return "turbo";
    case Preset::PRESET_ECO: return "eco";
    case Preset::PRESET_FREEZE_PROTECTION: return "freeze_protection";
  }
  return "unknown";
}

static bool parsePreset(const String &s, Preset &p) {
  if (s == "none") p = Preset::PRESET_NONE;
  else if (s == "sleep") p = Preset::PRESET_SLEEP;
  else if (s == "turbo") p = Preset::PRESET_TURBO;
  else if (s == "eco") p = Preset::PRESET_ECO;
  else if (s == "freeze_protection") p = Preset::PRESET_FREEZE_PROTECTION;
  else return false;
  return true;
}

// ---------------------------------------------------------------------------
// Schopnosti jednotky (autoconf) a limity teploty
// ---------------------------------------------------------------------------
static bool capsOk() { return aircon.getAutoconfStatus() == AUTOCONF_OK; }

static void tempLimits(Mode m, float &lo, float &hi) {
  lo = 17.0f;
  hi = 30.0f;
  if (!capsOk())
    return;
  const Capabilities &c = aircon.getCapabilities();
  float l = 0, h = 0;
  switch (m) {
    case Mode::MODE_HEAT: l = c.minTempHeat(); h = c.maxTempHeat(); break;
    case Mode::MODE_AUTO: l = c.minTempAuto(); h = c.maxTempAuto(); break;
    default: l = c.minTempCool(); h = c.maxTempCool(); break;
  }
  if (l > 0 && h > l) {
    lo = l;
    hi = h;
  }
}

static void addCaps(JsonObject c) {
  const bool ok = capsOk();
  c["ok"] = ok;
  const Capabilities &cap = aircon.getCapabilities();
  JsonArray modes = c["modes"].to<JsonArray>();
  if (!ok || cap.supportAutoMode()) modes.add("auto");
  if (!ok || cap.supportCoolMode()) modes.add("cool");
  if (!ok || cap.supportHeatMode()) modes.add("heat");
  if (!ok || cap.supportDryMode()) modes.add("dry");
  modes.add("fan_only");
  JsonArray swing = c["swing"].to<JsonArray>();
  swing.add("off");
  if (!ok || cap.supportVerticalSwing()) swing.add("vertical");
  if (!ok || cap.supportHorizontalSwing()) swing.add("horizontal");
  if (!ok || cap.supportBothSwing()) swing.add("both");
  JsonArray presets = c["presets"].to<JsonArray>();
  presets.add("none");
  presets.add("sleep");
  if (!ok || cap.supportEcoPreset()) presets.add("eco");
  if (!ok || cap.supportTurboPreset()) presets.add("turbo");
  if (!ok || cap.supportFrostProtectionPreset()) presets.add("freeze_protection");
  c["fan"] = !ok || cap.fanSpeedControl();
  float lo, hi;
  tempLimits(aircon.getMode(), lo, hi);
  c["min"] = lo;
  c["max"] = hi;
}

// ---------------------------------------------------------------------------
// Follow Me
// ---------------------------------------------------------------------------
static bool followMeActive() {
  return cfg.followMeEnabled && fmHave && (millis() - fmUpdated) < (uint32_t)cfg.followMeTimeout * 1000UL;
}

static void sendFollowMe() {
  int v = lroundf(fmTemp);
  v = constrain(v, 0, 37);
  irSendFollowMe((uint8_t)v, false);
  fmLastSent = millis();
  fmLastSentValue = v;
  LOGI(TAG, "Follow Me odesláno: %d °C", v);
}

static void setFollowMe(float t) {
  if (!isfinite(t) || t < 0 || t > 40) {  // nesmyslná teplota by jednotku rozjela naplno
    LOGW(TAG, "Follow Me: teplota mimo rozsah 0–40 °C ignorována");
    return;
  }
  fmTemp = t;
  fmHave = true;
  fmUpdated = millis();
  stateDirty = true;
  if (!cfg.followMeEnabled)
    return;
  const int v = constrain((int)lroundf(t), 0, 37);
  if (v != fmLastSentValue && (fmLastSent == 0 || millis() - fmLastSent > 5000))
    sendFollowMe();
}

static void followMeLoop() {
  // Jednotka bez obnovy přejde zpět na vlastní čidlo, proto se teplota opakuje každé 2 minuty
  if (followMeActive() && millis() - fmLastSent > 120000UL)
    sendFollowMe();
}

// ---------------------------------------------------------------------------
// Stav jako JSON
// ---------------------------------------------------------------------------
static void addFloat(JsonObject o, const char *key, float v) { o[key] = serialized(String(v, 1)); }

static void buildState(JsonDocument &d) {
  JsonObject o = d.to<JsonObject>();
  o["name"] = cfg.displayName;
  o["device"] = DEVICE;
  if (aircon.sn.length())
    o["ac_sn"] = aircon.sn;
  o["hostname"] = cfg.hostname;
  o["fw"] = FW_VERSION;
  o["link"] = acStream.lastRx != 0 && (millis() - acStream.lastRx) < 15000UL;
  o["power"] = aircon.getPowerState();
  o["mode"] = modeName(aircon.getMode());
  addFloat(o, "target", aircon.getTargetTemp());
  addFloat(o, "indoor", aircon.getIndoorTemp());
  addFloat(o, "outdoor", aircon.getOutdoorTemp());
  if (capsOk() && aircon.getCapabilities().indoorHumidity())
    addFloat(o, "humidity", aircon.getIndoorHum());
  o["fan"] = fanName(aircon.getFanMode());
  o["swing"] = swingName(aircon.getSwingMode());
  // okamžitý příkon (W) z dotazu 0x41 power usage, který knihovna posílá každých 30 s; jednotky bez podpory vrací 0
  addFloat(o, "power_w", aircon.getPowerUsage());
  o["preset"] = presetName(aircon.getPreset());
  o["beeper"] = cfg.beeper;
  o["display_off"] = cfg.displayOff;
  if (aircon.displayKnown)
    o["display"] = aircon.displayLit;
  JsonObject fm = o["followme"].to<JsonObject>();
  fm["enabled"] = cfg.followMeEnabled;
  fm["active"] = followMeActive();
  if (fmHave) {
    addFloat(fm, "temp", fmTemp);
    fm["age"] = (millis() - fmUpdated) / 1000;
  }
  JsonObject w = o["wifi"].to<JsonObject>();
  w["connected"] = WiFi.status() == WL_CONNECTED;
  w["ssid"] = WiFi.SSID();
  w["rssi"] = WiFi.RSSI();
  w["ip"] = WiFi.localIP().toString();
  w["ap"] = apActive;
  if (cfg.mqttHost.length() == 0)
    o["mqtt"] = "disabled";
  else
    o["mqtt"] = mqtt.connected() ? "connected" : "disconnected";
  o["uptime"] = millis() / 1000;
  o["reset_reason"] = ESP.getResetReason();
  if (ESP.getResetInfoPtr()->reason == REASON_EXCEPTION_RST)  // kód výjimky a adresa pro diagnostiku pádu
    o["reset_info"] = ESP.getResetInfo();
  updToJson(o["update"].to<JsonObject>());
  JsonObject heap = o["heap"].to<JsonObject>();
  heap["free"] = ESP.getFreeHeap();
  heap["max_block"] = ESP.getMaxFreeBlockSize();
  addCaps(o["caps"].to<JsonObject>());
}

// ---------------------------------------------------------------------------
// Příkazy (REST i MQTT)
// ---------------------------------------------------------------------------
static String applyCommand(JsonVariantConst d) {
  PendingCmd p = pending;
  bool any = false;
  if (!d["power"].isNull()) {
    bool on;
    if (d["power"].is<bool>())
      on = d["power"].as<bool>();
    else {
      String s = d["power"].as<String>();
      s.toLowerCase();
      if (s == "on" || s == "1" || s == "true") on = true;
      else if (s == "off" || s == "0" || s == "false") on = false;
      else return "neplatná hodnota power";
    }
    p.power = on;
    any = true;
  }
  if (!d["mode"].isNull()) {
    Mode m;
    if (!parseMode(d["mode"].as<String>(), m))
      return "neplatný režim";
    p.mode = m;
    any = true;
  }
  JsonVariantConst t = d["target"].isNull() ? d["temperature"] : d["target"];
  if (!t.isNull()) {
    if (!t.is<float>())
      return "neplatná teplota";
    float v = t.as<float>();
    float lo, hi;
    tempLimits(p.mode.hasValue() ? p.mode.value() : aircon.getMode(), lo, hi);
    v = roundf(v * 2.0f) / 2.0f;
    v = constrain(v, lo, hi);
    p.target = v;
    any = true;
  }
  if (!d["fan"].isNull()) {
    FanMode f;
    if (!parseFan(d["fan"].as<String>(), f))
      return "neplatná rychlost ventilátoru";
    p.fan = f;
    any = true;
  }
  if (!d["swing"].isNull()) {
    SwingMode w;
    if (!parseSwing(d["swing"].as<String>(), w))
      return "neplatný režim lamel";
    p.swing = w;
    any = true;
  }
  if (!d["preset"].isNull()) {
    Preset pr;
    if (!parsePreset(d["preset"].as<String>(), pr))
      return "neplatný preset";
    p.preset = pr;
    any = true;
  }
  if (d["display_toggle"].is<bool>() && d["display_toggle"].as<bool>()) {
    // přepnutí = opačná volba, než je teď (podle skutečného stavu, když ho jednotka hlásí)
    p.display = aircon.getPowerState() && aircon.displayKnown ? !aircon.displayLit : cfg.displayOff;
    any = true;
  }
  if (!d["display"].isNull()) {
    if (!d["display"].is<bool>())
      return "neplatná hodnota display";
    p.display = d["display"].as<bool>();
    any = true;
  }
  if (!any)
    return "žádný příkaz";
  p.has = true;
  pending = p;
  return "";
}

// Volba displeje se ukládá do modulu; zhasnutí a jeho udržení řeší displayLoop()
static void setDisplay(bool on) {
  if (cfg.displayOff == on) {
    cfg.displayOff = !on;
    if (!saveSettings())
      LOGW(TAG, "Volbu displeje se nepodařilo uložit");
  }
  LOGI(TAG, "Displej: %s", on ? "svítí" : "zhasnutý");
  displayGuard.reset();
  stateDirty = true;
  if (!aircon.displayKnown || (on && aircon.getPowerState() && !aircon.displayLit))
    aircon.toggleDisplay(true);
}

static void displayLoop() {
  if (aircon.isBusy())
    return;
  if (displayGuard.step(millis(), aircon.getPowerState(), cfg.displayOff, aircon.displayKnown, aircon.displayLit)) {
    LOGI(TAG, "Displej svítí, má být zhasnutý: zhasínám");
    aircon.toggleDisplay(displayGuard.tries() > 1);  // potichu; když to jednotka nepřijme, ověřenou zprávou s pípnutím
  }
}

static void applyPending() {
  if (!pending.has || aircon.isBusy())
    return;
  PendingCmd p = pending;
  pending = PendingCmd();
  if (p.display.hasValue())
    setDisplay(p.display.value());
  if (p.power.hasValue() && !p.power.value()) {
    aircon.setPowerState(false);
    LOGI(TAG, "Příkaz: vypnout");
    return;
  }
  Control c;
  bool any = false;
  if (p.mode.hasValue()) {
    c.mode = p.mode.value();
    any = true;
  } else if (p.power.hasValue() && p.power.value() && !aircon.getPowerState()) {
    Mode m = aircon.lastMode();
    if (m == Mode::MODE_OFF)
      m = Mode::MODE_AUTO;
    c.mode = m;
    any = true;
  }
  if (p.target.hasValue()) { c.targetTemp = p.target.value(); any = true; }
  if (p.fan.hasValue()) { c.fanMode = p.fan.value(); any = true; }
  if (p.swing.hasValue()) { c.swingMode = p.swing.value(); any = true; }
  if (p.preset.hasValue()) { c.preset = p.preset.value(); any = true; }
  if (any) {
    aircon.control(c);
    LOGI(TAG, "Příkaz odeslán jednotce");
  }
}

// ---------------------------------------------------------------------------
// MQTT
// ---------------------------------------------------------------------------
static String topic(const char *suffix) { return baseTopic() + "/" + suffix; }

static void publishState() {
  if (!mqtt.connected())
    return;
  JsonDocument d;
  buildState(d);
  // N20: do MQTT jen provozní stav – schopnosti, stav aktualizace a info o pádu jsou v HTTP /api/status, aby se
  // zpráva vešla do bufferu i s dlouhým jménem a chybou aktualizace
  d.remove("caps");
  d.remove("update");
  d.remove("reset_info");
  String out;
  serializeJson(d, out);
  lastStatePublish = millis();
  if (!mqtt.publish(topic("state").c_str(), out.c_str(), true)) {
    LOGW(TAG, "MQTT: odeslání stavu selhalo (%u B)", out.length());
    pubRetryAt = millis() + 5000;  // stav zůstává neodeslaný, další pokus za 5 s
    return;
  }
  stateDirty = false;
}

static void mqttCallback(char *t, uint8_t *payload, unsigned int len) {
  String body;
  body.reserve(len);
  for (unsigned int i = 0; i < len; i++)
    body += (char)payload[i];
  const String tp(t);
  if (tp == topic("set")) {
    JsonDocument d;
    if (deserializeJson(d, body)) {
      LOGW(TAG, "MQTT: neplatný JSON v set");
      return;
    }
    const String err = applyCommand(d.as<JsonVariantConst>());
    if (err.length())
      LOGW(TAG, "MQTT: %s", err.c_str());
  } else if (tp == topic("followme")) {
    body.trim();
    char *end = nullptr;
    const float v = strtof(body.c_str(), &end);
    if (!body.length() || end == body.c_str() || *end)
      LOGW(TAG, "MQTT: neplatná teplota ve followme");
    else
      setFollowMe(v);
  }
}

static void mqttLoop() {
  if (cfg.mqttHost.length() == 0 || WiFi.status() != WL_CONNECTED) {
    if (mqtt.connected())
      mqtt.disconnect();
    return;
  }
  if (!mqtt.connected()) {
    // Pokus o spojení blokuje smyčku (DNS ≤ 1,5 s, TCP ≤ 1 s, odpověď brokeru ≤ 1 s), proto se interval
    // při neúspěchu prodlužuje až na 2 min
    const uint32_t interval = min<uint32_t>(10000UL << min<uint8_t>(mqttFailures, 4), 120000UL);
    if (mqttLastTry != 0 && millis() - mqttLastTry < interval)
      return;
    mqttLastTry = millis();
    IPAddress brokerIp;
    if (!brokerIp.fromString(cfg.mqttHost) && !WiFi.hostByName(cfg.mqttHost.c_str(), brokerIp, 1500)) {
      if (mqttFailures < 255)
        mqttFailures++;
      LOGW(TAG, "MQTT: adresu %s nelze přeložit", cfg.mqttHost.c_str());
      return;
    }
    mqtt.setServer(brokerIp, cfg.mqttPort);
    // WiFiClient má jeden timeout pro TCP spojení i pro zápis: krátký pro spojení k nedostupnému brokeru (výchozí
    // 5 s), po připojení delší, aby odeslání stavu na slabém Wi-Fi nerozpadlo spojení
    mqttNet.setTimeout(1000);
    const String avail = topic("availability");
    bool ok;
    if (cfg.mqttUser.length())
      ok = mqtt.connect(cfg.hostname.c_str(), cfg.mqttUser.c_str(), cfg.mqttPass.c_str(), avail.c_str(), 1, true,
                        "offline");
    else
      ok = mqtt.connect(cfg.hostname.c_str(), avail.c_str(), 1, true, "offline");
    if (!ok) {
      if (mqttFailures < 255)
        mqttFailures++;
      LOGW(TAG, "MQTT: připojení k %s:%u selhalo (rc=%d)", cfg.mqttHost.c_str(), cfg.mqttPort, mqtt.state());
      return;
    }
    mqttFailures = 0;
    mqttNet.setTimeout(3000);
    LOGI(TAG, "MQTT: připojeno k %s:%u", cfg.mqttHost.c_str(), cfg.mqttPort);
    if (!mqtt.publish(avail.c_str(), "online", true))
      LOGW(TAG, "MQTT: odeslání dostupnosti selhalo");
    mqtt.subscribe(topic("set").c_str());
    mqtt.subscribe(topic("followme").c_str());
    stateDirty = true;
  }
  mqtt.loop();
  if ((stateDirty && (int32_t)(millis() - pubRetryAt) >= 0) || millis() - lastStatePublish > 60000UL)
    publishState();
}

// ---------------------------------------------------------------------------
// Wi-Fi, AP, mDNS
// ---------------------------------------------------------------------------
// defaultPass: výchozí heslo (modul bez Wi-Fi, stisk tlačítka); jinak náhodné heslo zařízení (výpadek uložené Wi-Fi),
// které ukazuje backend a nastavení modulu
static void startAP(bool defaultPass) {
  if (apActive)
    return;
  const IPAddress ip(192, 168, 4, 1);
  WiFi.mode(cfg.wifiSsid.length() || legacyCreds ? WIFI_AP_STA : WIFI_AP);
  WiFi.softAPConfig(ip, ip, IPAddress(255, 255, 255, 0));
  WiFi.softAP(cfg.hostname.c_str(), defaultPass ? AP_PASSWORD : cfg.apPass.c_str());
  dns.start(53, "*", ip);
  apActive = true;
  apDefaultPass = defaultPass;
  apStarted = millis();
  LOGI(TAG, "AP spuštěn: %s (%s), http://192.168.4.1", cfg.hostname.c_str(),
       defaultPass ? "výchozí heslo" : "heslo zařízení z nastavení");
}

static void stopAP() {
  if (!apActive)
    return;
  dns.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  apActive = false;
  LOGI(TAG, "AP vypnut");
}

static void setupWifi() {
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setSleepMode(WIFI_NONE_SLEEP);
  WiFi.mode(WIFI_STA);
  WiFi.hostname(cfg.hostname);
  if (cfg.wifiSsid.length()) {
    WiFi.begin(cfg.wifiSsid.c_str(), cfg.wifiPass.c_str());
    LOGI(TAG, "Připojuji k Wi-Fi %s", cfg.wifiSsid.c_str());
    return;
  }
  // Po přechodu z továrního firmwaru zkusit Wi-Fi uloženou v SDK
  struct station_config sc;
  memset(&sc, 0, sizeof(sc));
  if (wifi_station_get_config_default(&sc) && sc.ssid[0]) {
    legacyCreds = true;
    LOGI(TAG, "Zkouším Wi-Fi uloženou v SDK: %s", (const char *)sc.ssid);
    WiFi.begin();
    return;
  }
  startAP(true);
}

static void onConnected() {
  LOGI(TAG, "Wi-Fi připojeno: %s, IP %s, RSSI %d dBm", WiFi.SSID().c_str(), WiFi.localIP().toString().c_str(),
       WiFi.RSSI());
  if (legacyCreds) {
    cfg.wifiSsid = WiFi.SSID();
    cfg.wifiPass = WiFi.psk();
    legacyCreds = false;
    saveSettings();
    LOGI(TAG, "Wi-Fi z SDK uložena do nastavení");
  }
  if (!mdnsStarted && MDNS.begin(cfg.hostname.c_str())) {
    MDNS.addService("http", "tcp", 80);
    mdnsStarted = true;
  }
  configTime(TZ_INFO, "pool.ntp.org", "time.cloudflare.com");
  mqttLastTry = 0;
}

static void wifiLoop() {
  if (apActive)
    dns.processNextRequest();
  const bool conn = WiFi.status() == WL_CONNECTED;
  if (conn) {
    lastConnected = millis();
    if (!wasConnected)
      onConnected();
    // AP vypnout, jakmile funguje Wi-Fi a k AP není nikdo připojený
    if (apActive && WiFi.softAPgetStationNum() == 0 && millis() - apStarted > 30000UL)
      stopAP();
  } else {
    if (wasConnected)
      LOGW(TAG, "Wi-Fi odpojeno");
    // Záložní AP, připojování k Wi-Fi běží dál:
    //  - Wi-Fi z ESPHome (zatím neuložená) nefunguje 30 s -> AP s výchozím heslem (první nastavení)
    //  - uložená Wi-Fi nefunguje 15 min (změněné heslo, jiný router) -> AP s heslem zařízení
    if (!apActive) {
      if (!cfg.wifiSsid.length() && millis() - lastConnected > 30000UL)
        startAP(true);
      else if (cfg.wifiSsid.length() && millis() - lastConnected > AP_AFTER_OUTAGE)
        startAP(false);
    }
  }
  wasConnected = conn;
}

// ---------------------------------------------------------------------------
// Webový server
// ---------------------------------------------------------------------------
// Ochrana před DNS rebindingem: jen přístup přes IP, hostname modulu, nebo hostname v místní doméně
static bool hostAllowed() {
  String h = server.hostHeader();
  const int colon = h.indexOf(':');
  if (colon >= 0)
    h = h.substring(0, colon);
  h.toLowerCase();
  if (h.length() == 0 || h == cfg.hostname)
    return true;
  IPAddress ip;
  if (ip.fromString(h))
    return true;
  static const char *const DOMAINS[] = {".local", ".lan", ".home", ".localdomain", ".home.arpa", ".internal"};
  for (const char *d : DOMAINS)
    if (h == cfg.hostname + d)
      return true;
  return false;
}

// Zápis jen z vlastní stránky modulu nebo z backendu: prohlížeč u požadavku z cizí stránky pošle její Origin
static bool originAllowed() {
  const String o = server.header("Origin");
  return o.length() == 0 || o == String("http://") + server.hostHeader();
}

static bool guard(bool write) {
  if (!hostAllowed()) {
    server.send(403, "text/plain", "Neplatný Host");
    return false;
  }
  if (write && !originAllowed()) {
    server.send(403, "text/plain", "Požadavek z cizí stránky");
    return false;
  }
  return true;
}

// N19: jen Digest – heslo nejde po síti čitelně (Basic je jen base64). Backend 0.1.71+ i prohlížeče Digest umí.
static bool authOk() {
  if (cfg.webPass.length() == 0)
    return true;
  if (server.header("Authorization").startsWith("Basic"))
    return false;
  return server.authenticate("admin", cfg.webPass.c_str());
}

static bool checkAuth(bool write = false) {
  if (!guard(write))
    return false;
  if (authOk())
    return true;
  server.requestAuthentication(DIGEST_AUTH, "SLWF", "Přihlášení vyžadováno");
  return false;
}

static void sendJson(int code, JsonDocument &d) {
  String out;
  serializeJson(d, out);
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json", out);
}

static void sendError(int code, const String &msg) {
  JsonDocument d;
  d["ok"] = false;
  d["error"] = msg;
  sendJson(code, d);
}

static void sendOk() {
  JsonDocument d;
  d["ok"] = true;
  sendJson(200, d);
}

static bool captiveRedirect() {
  // Přesměrování jen pro klienty připojené k záložnímu AP, ne pro přístup z domácí sítě
  if (!apActive || server.client().localIP() != WiFi.softAPIP())
    return false;
  const String host = server.hostHeader();
  if (host == WiFi.softAPIP().toString() || host == cfg.hostname + ".local" || host == cfg.hostname)
    return false;
  server.sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/", true);
  server.send(302, "text/plain", "");
  return true;
}

static void handleRoot() {
  if (captiveRedirect())
    return;
  if (!checkAuth())
    return;
  server.sendHeader("Cache-Control", "no-store");
  server.send_P(200, "text/html; charset=utf-8", INDEX_HTML);
}

static void handleStatus() {
  if (!checkAuth())
    return;
  JsonDocument d;
  buildState(d);
  // Jen pro HTTP: adresa, ze které dotaz přišel (backend z ní pozná IP hostitele = brokeru)
  // a nastavený broker (backend pozná, jestli modul potřebuje nastavit)
  d["client_ip"] = server.client().remoteIP().toString();
  d["mqtt_host"] = cfg.mqttHost;
  d["mqtt_port"] = cfg.mqttPort;
  sendJson(200, d);
}

static void handleControl() {
  if (!checkAuth(true))
    return;
  JsonDocument d;
  if (deserializeJson(d, server.arg("plain")))
    return sendError(400, "neplatný JSON");
  const String err = applyCommand(d.as<JsonVariantConst>());
  if (err.length())
    return sendError(400, err);
  sendOk();
}

static void handleFollowMe() {
  if (!checkAuth(true))
    return;
  JsonDocument d;
  if (deserializeJson(d, server.arg("plain")) || !d["temp"].is<float>())
    return sendError(400, "očekávám {\"temp\": číslo}");
  setFollowMe(d["temp"].as<float>());
  JsonDocument r;
  r["ok"] = true;
  r["sent"] = cfg.followMeEnabled;
  sendJson(200, r);
}

static void handleGetSettings() {
  if (!checkAuth())
    return;
  JsonDocument d;
  d["display_name"] = cfg.displayName;
  d["hostname"] = cfg.hostname;
  d["wifi_ssid"] = cfg.wifiSsid;
  d["wifi_pass_set"] = cfg.wifiPass.length() > 0;
  d["mqtt_host"] = cfg.mqttHost;
  d["mqtt_port"] = cfg.mqttPort;
  d["mqtt_user"] = cfg.mqttUser;
  d["mqtt_pass_set"] = cfg.mqttPass.length() > 0;
  d["mqtt_topic"] = cfg.mqttTopic;
  d["mqtt_topic_effective"] = baseTopic();
  d["web_pass_set"] = cfg.webPass.length() > 0;
  d["ap_pass"] = cfg.apPass;
  d["signed_updates"] = SIGNING;
  d["beeper"] = cfg.beeper;
  d["followme_enabled"] = cfg.followMeEnabled;
  d["followme_inverted"] = cfg.followMeInverted;
  d["followme_timeout"] = cfg.followMeTimeout;
  d["debug_log"] = cfg.debugLog;
  d["update_url"] = cfg.updateUrl;
  d["update_url_default"] = DEFAULT_UPDATE_URL;
  d["update_check"] = cfg.updateCheck;
  d["mac"] = WiFi.macAddress();
  d["fw"] = FW_VERSION;
  sendJson(200, d);
}

static bool hasStr(JsonVariantConst v) { return v.is<const char *>(); }

static void handleSetSettings() {
  if (!checkAuth(true))
    return;
  JsonDocument d;
  if (deserializeJson(d, server.arg("plain")))
    return sendError(400, "neplatný JSON");
  Settings n = cfg;
  bool reboot = false;
  bool mqttChanged = false;

  if (hasStr(d["display_name"])) {
    String v = d["display_name"].as<const char *>();
    v.trim();
    if (v.length() == 0 || v.length() > 48)
      return sendError(400, "zobrazované jméno musí mít 1–48 znaků");
    n.displayName = v;
  }
  if (hasStr(d["hostname"])) {
    String v = d["hostname"].as<const char *>();
    v.trim();
    v.toLowerCase();
    if (!isValidHostname(v))
      return sendError(400, "hostname: jen a–z, 0–9 a pomlčka, max. 24 znaků, nesmí začínat ani končit pomlčkou");
    if (v != n.hostname) {
      n.hostname = v;
      reboot = true;
      mqttChanged = true;
    }
  }
  if (hasStr(d["wifi_ssid"])) {
    String v = d["wifi_ssid"].as<const char *>();
    if (v.length() > 32)
      return sendError(400, "SSID je delší než 32 znaků");
    if (v != n.wifiSsid) {
      n.wifiSsid = v;
      reboot = true;
    }
  }
  if (hasStr(d["wifi_pass"])) {
    String v = d["wifi_pass"].as<const char *>();
    if (v.length() > 0 && (v.length() < 8 || v.length() > 64))
      return sendError(400, "heslo Wi-Fi musí mít 8–64 znaků");
    n.wifiPass = v;
    reboot = true;
  }
  if (hasStr(d["mqtt_host"])) {
    String v = d["mqtt_host"].as<const char *>();
    v.trim();
    if (v != n.mqttHost) { n.mqttHost = v; mqttChanged = true; }
  }
  if (!d["mqtt_port"].isNull()) {
    const long p = d["mqtt_port"].as<long>();
    if (p < 1 || p > 65535)
      return sendError(400, "neplatný port MQTT");
    if ((uint16_t)p != n.mqttPort) { n.mqttPort = (uint16_t)p; mqttChanged = true; }
  }
  if (hasStr(d["mqtt_user"])) { n.mqttUser = d["mqtt_user"].as<const char *>(); mqttChanged = true; }
  if (hasStr(d["mqtt_pass"])) { n.mqttPass = d["mqtt_pass"].as<const char *>(); mqttChanged = true; }
  if (hasStr(d["mqtt_topic"])) {
    String v = d["mqtt_topic"].as<const char *>();
    v.trim();
    while (v.endsWith("/"))
      v.remove(v.length() - 1);
    if (v.indexOf('#') >= 0 || v.indexOf('+') >= 0)
      return sendError(400, "MQTT topic nesmí obsahovat # ani +");
    if (v != n.mqttTopic) { n.mqttTopic = v; mqttChanged = true; }
  }
  bool passChanged = false;
  if (hasStr(d["web_pass"])) {
    String v = d["web_pass"].as<const char *>();
    if (v.length() > 0 && v.length() < 4)
      return sendError(400, "heslo webu musí mít aspoň 4 znaky");
    n.webPass = v;
    passChanged = true;
  }
  if (d["beeper"].is<bool>()) n.beeper = d["beeper"].as<bool>();
  if (d["followme_enabled"].is<bool>()) n.followMeEnabled = d["followme_enabled"].as<bool>();
  if (d["followme_inverted"].is<bool>()) n.followMeInverted = d["followme_inverted"].as<bool>();
  if (!d["followme_timeout"].isNull()) {
    const long t = d["followme_timeout"].as<long>();
    if (t < 60 || t > 3600)
      return sendError(400, "timeout Follow Me musí být 60–3600 s");
    n.followMeTimeout = (uint16_t)t;
  }
  if (d["debug_log"].is<bool>()) n.debugLog = d["debug_log"].as<bool>();
  if (d["update_check"].is<bool>()) n.updateCheck = d["update_check"].as<bool>();
  if (hasStr(d["update_url"])) {
    String v = d["update_url"].as<const char *>();
    v.trim();
    if (v.length() && !v.startsWith("https://"))
      return sendError(400, "adresa aktualizací musí začínat https://");
    n.updateUrl = v;
  }

  const bool irChanged = n.followMeInverted != cfg.followMeInverted;
  const bool beeperChanged = n.beeper != cfg.beeper;
  cfg = n;
  if (!saveSettings())
    return sendError(500, "uložení nastavení selhalo");
  LOGI(TAG, "Nastavení uloženo");

  if (beeperChanged)
    aircon.setBeeper(cfg.beeper);
  if (irChanged)
    irInit(PIN_IR, cfg.followMeInverted);
  if (mqttChanged) {
    if (mqtt.connected())
      mqtt.disconnect();
    mqttLastTry = 0;
    mqttFailures = 0;
  }
  stateDirty = true;
  JsonDocument r;
  r["ok"] = true;
  r["reboot"] = reboot;
  sendJson(200, r);
  if (reboot)
    rebootAt = millis() + 1000;
}

static void handleScan() {
  if (!checkAuth())
    return;
  const int n = WiFi.scanComplete();
  JsonDocument d;
  if (n == WIFI_SCAN_RUNNING) {
    d["running"] = true;
    return sendJson(202, d);
  }
  if (n < 0) {
    WiFi.scanNetworks(true, false);
    d["running"] = true;
    return sendJson(202, d);
  }
  JsonArray list = d["networks"].to<JsonArray>();
  for (int i = 0; i < n; i++) {
    const String ssid = WiFi.SSID(i);
    if (ssid.length() == 0)
      continue;
    bool dup = false;
    for (JsonObject o : list)
      if (ssid == o["ssid"].as<const char *>()) { dup = true; break; }
    if (dup)
      continue;
    JsonObject o = list.add<JsonObject>();
    o["ssid"] = ssid;
    o["rssi"] = WiFi.RSSI(i);
    o["secure"] = WiFi.encryptionType(i) != ENC_TYPE_NONE;
  }
  WiFi.scanDelete();
  sendJson(200, d);
}

static void handleLogs() {
  if (!checkAuth())
    return;
  const uint32_t since = server.hasArg("since") ? strtoul(server.arg("since").c_str(), nullptr, 10) : 0;
  JsonDocument d;
  d["last"] = logToJson(d["lines"].to<JsonArray>(), since);
  sendJson(200, d);
}

static void handleReboot() {
  if (!checkAuth(true))
    return;
  sendOk();
  rebootAt = millis() + 800;
}

static void handleFactoryReset() {
  if (!checkAuth(true))
    return;
  resetSettings();
  sendOk();
  rebootAt = millis() + 800;
}

// Kontrola i instalace běží po restartu v aktualizačním režimu (viz github_update.h)
static void handleUpdateCheck() {
  if (!checkAuth(true))
    return;
  if (!updRequest("check"))
    return sendError(500, "nelze zapsat požadavek");
  sendOk();
  rebootAt = millis() + 500;
}

// Volitelně JSON {"version","url","md5","size"} z manifestu, který zná backend – modul pak GitHub nekontroluje
static void handleUpdateInstall() {
  if (!checkAuth(true))
    return;
  if (server.hasArg("plain") && server.arg("plain").length() > 2) {
    JsonDocument d;
    if (deserializeJson(d, server.arg("plain")))
      return sendError(400, "neplatný JSON");
    if (d["url"].is<const char *>()) {
      const String err = updSetTarget(d["version"] | "", d["url"] | "", d["md5"] | "", d["size"] | 0);
      if (err.length())
        return sendError(400, err.c_str());
    }
  }
  if (!upd.checked || !upd.available)
    return sendError(400, "není k dispozici novější verze – nejdřív zkontroluj aktualizace");
  if (!updRequest("install"))
    return sendError(500, "nelze zapsat požadavek");
  sendOk();
  rebootAt = millis() + 500;
}

// Identifikace bez přihlášení (backend při hledání v síti pozná modul dřív, než pošle heslo)
static void handleHello() {
  if (!guard(false))
    return;
  JsonDocument d;
  d["device"] = DEVICE;
  d["fw"] = FW_VERSION;
  d["hostname"] = cfg.hostname;
  d["auth"] = cfg.webPass.length() > 0;
  d["flash_mode"] = (int)ESP.getFlashChipMode();  // 0 QIO, 1 QOUT, 2 DIO, 3 DOUT
  sendJson(200, d);
}

// Nahrání firmwaru z webu: POST /update (multipart, pole "firmware"). S klíčem jen podepsaný soubor.
static String uploadError;
static bool uploadAuthorized = false;
static bool uploadFirst = false;
// N10 – ochrana proti návratu: verze nahrávaného obrazu ze značky "HCFWVER:<verze>" (hledá se během zápisu,
// i přes hranice bloků). Starší verzi (nebo obraz bez značky, tj. starší než 0.1.17) modul nepřijme; v záchranném
// režimu (tlačítko FLH 3–9 s, dovolí i nepodepsaný soubor) ano – návrat na starší verzi jen vědomě u modulu.
static uint8_t markPos = 0;
static char upVer[16];
static uint8_t upVerLen = 0;
static bool upVerDone = false;

static void markReset() {
  markPos = 0;
  upVerLen = 0;
  upVerDone = false;
  upVer[0] = 0;
}

static void markScan(const uint8_t *buf, size_t n) {
  // prefix složený za běhu, aby se v obrazu nenašel jako řetězec tohoto skeneru
  const char pre[8] = {'H', 'C', 'F', 'W', 'V', 'E', 'R', ':'};
  for (size_t i = 0; i < n && !upVerDone; i++) {
    const char c = (char)buf[i];
    if (markPos < 8) {
      markPos = c == pre[markPos] ? markPos + 1 : (c == pre[0] ? 1 : 0);
      continue;
    }
    if ((c >= '0' && c <= '9') || c == '.') {
      if (upVerLen < sizeof(upVer) - 1)
        upVer[upVerLen++] = c;
      continue;
    }
    upVer[upVerLen] = 0;
    if (upVerLen && upVer[0] >= '0' && upVer[0] <= '9')
      upVerDone = true;  // platná verze
    else {               // jiný výskyt (např. text), hledej dál
      markPos = c == pre[0] ? 1 : 0;
      upVerLen = 0;
    }
  }
}

// -1 / 0 / 1 pro "a.b.c"; nečíselná verze (dev) je nejstarší
static int verCmp(const char *a, const char *b) {
  for (int k = 0; k < 4; k++) {
    long x = 0, y = 0;
    bool ax = *a >= '0' && *a <= '9', bx = *b >= '0' && *b <= '9';
    while (*a >= '0' && *a <= '9') x = x * 10 + (*a++ - '0');
    while (*b >= '0' && *b <= '9') y = y * 10 + (*b++ - '0');
    if (!ax) x = -1;
    if (!bx) y = -1;
    if (x != y) return x < y ? -1 : 1;
    if (*a == '.') a++;
    if (*b == '.') b++;
    if (!*a && !*b) return 0;
  }
  return 0;
}

static bool udpStopped = false;  // WiFiUDP::stopAll() při nahrávání zastavil DNS server AP (mDNS ne, má vlastní UDP)

static void handleUpload() {
  HTTPUpload &up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    uploadError = "";
    uploadFirst = true;
    uploadAuthorized = hostAllowed() && originAllowed() && authOk();
    if (!uploadAuthorized)
      return;
    WiFiUDP::stopAll();
    udpStopped = true;
    if (mqtt.connected())
      mqtt.disconnect();
    markReset();
    Update.installSignature(unsignedAllowed ? nullptr : SIGNING_HASH, unsignedAllowed ? nullptr : SIGNING_VERIFY);
    const uint32_t space = (ESP.getFreeSketchSpace() - 0x1000) & 0xFFFFF000;
    LOGI(TAG, "Nahrávání firmwaru %s%s", up.filename.c_str(), unsignedAllowed ? "" : " (ověřuji podpis)");
    if (!Update.begin(space, U_FLASH))
      uploadError = Update.getErrorString();
  } else if (!uploadAuthorized || uploadError.length()) {
    if ((up.status == UPLOAD_FILE_ABORTED || up.status == UPLOAD_FILE_END) && Update.isRunning())
      Update.end(false);
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (uploadFirst) {
      uploadFirst = false;
      updNoteHeader(up.buf, up.currentSize);
    }
    markScan(up.buf, up.currentSize);
    if (Update.write(up.buf, up.currentSize) != up.currentSize)
      uploadError = Update.getErrorString();
  } else if (up.status == UPLOAD_FILE_END) {
    const char *have = FW_MARK + 8;
    if (!unsignedAllowed && verCmp(upVerDone ? upVer : "", have) < 0) {
      Update.end(false);
      uploadError = String("starší firmware ") + (upVerDone ? upVer : "(bez verze)") + " než běžící " + have +
                    " – návrat jen v záchranném režimu (tlačítko FLH 3–9 s)";
      LOGW(TAG, "Nahrání odmítnuto: %s", uploadError.c_str());
    } else if (!Update.end(true))
      uploadError = Update.getErrorString();
    else
      LOGI(TAG, "Firmware nahrán (%u B)", up.totalSize);
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    Update.end(false);
    uploadError = "nahrávání přerušeno";
  }
  delay(0);
}

static void handleUploadDone() {
  if (!uploadAuthorized) {
    if (!hostAllowed() || !originAllowed())
      return (void)server.send(403, "text/plain", "Odmítnuto");
    return server.requestAuthentication(DIGEST_AUTH, "SLWF", "Přihlášení vyžadováno");
  }
  if (uploadError.length() || Update.hasError()) {
    if (!uploadError.length())
      uploadError = Update.getErrorString();
    LOGE(TAG, "Nahrání firmwaru selhalo: %s", uploadError.c_str());
    server.send(400, "text/plain; charset=utf-8", String("Update error: ") + uploadError);
    return;
  }
  server.send(200, "text/plain", "Update Success! Rebooting...");
  rebootAt = millis() + 500;
}

static void handleNotFound() {
  if (captiveRedirect())
    return;
  server.send(404, "text/plain", "Nenalezeno");
}

static void setupWeb() {
  server.collectHeaders("Origin");  // + Authorization (vždy)
  server.on("/", HTTP_GET, handleRoot);
  server.on("/api/hello", HTTP_GET, handleHello);
  server.on("/api/status", HTTP_GET, handleStatus);
  server.on("/api/control", HTTP_POST, handleControl);
  server.on("/api/followme", HTTP_POST, handleFollowMe);
  server.on("/api/settings", HTTP_GET, handleGetSettings);
  server.on("/api/settings", HTTP_POST, handleSetSettings);
  server.on("/api/wifi/scan", HTTP_GET, handleScan);
  server.on("/api/logs", HTTP_GET, handleLogs);
  server.on("/api/reboot", HTTP_POST, handleReboot);
  server.on("/api/factory-reset", HTTP_POST, handleFactoryReset);
  server.on("/api/update/check", HTTP_POST, handleUpdateCheck);
  server.on("/api/update/install", HTTP_POST, handleUpdateInstall);
  server.on("/api/update/log", HTTP_GET, []() {
    if (!checkAuth())
      return;
    server.sendHeader("Cache-Control", "no-store");
    server.send(200, "text/plain; charset=utf-8", updLastLog());
  });
  // Detekce captive portálu (Android/iOS/Windows)
  server.on("/generate_204", HTTP_GET, handleRoot);
  server.on("/hotspot-detect.html", HTTP_GET, handleRoot);
  server.on("/connecttest.txt", HTTP_GET, handleRoot);
  server.onNotFound(handleNotFound);
  // OTA: POST /update (multipart, pole "firmware")
  server.on("/update", HTTP_POST, handleUploadDone, handleUpload);
  server.begin();
}

// ---------------------------------------------------------------------------
// Tlačítko: podržení 10 s = tovární nastavení
// ---------------------------------------------------------------------------
// Tlačítko: podržení 3–9 s = záložní AP s výchozím heslem a do restartu i nepodepsaný firmware (záchrana bez USB),
// podržení 10 s = tovární nastavení
static void buttonLoop() {
  if (digitalRead(PIN_BUTTON) == LOW) {
    if (buttonPressed == 0)
      buttonPressed = millis();
    else if (millis() - buttonPressed > 10000UL) {
      LOGW(TAG, "Tlačítko podrženo 10 s: obnovení továrního nastavení");
      resetSettings();
      delay(200);
      ESP.restart();
    }
  } else {
    if (buttonPressed && millis() - buttonPressed >= 3000UL) {
      LOGW(TAG, "Tlačítko podrženo 3 s: záložní AP, nepodepsaný firmware povolen do restartu");
      unsignedAllowed = true;
      if (apActive && !apDefaultPass)
        stopAP();
      startAP(true);
    }
    buttonPressed = 0;
  }
}

// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  pinMode(PIN_BUTTON, INPUT_PULLUP);

  LittleFS.begin();
  loadSettings();
  LOGI(TAG, "Start, firmware %s, hostname %s", FW_MARK + 8, cfg.hostname.c_str());
  Update.installSignature(SIGNING_HASH, SIGNING_VERIFY);  // platí i pro aktualizace z GitHubu níže
  // Čeká-li požadavek na aktualizaci, provede se teď v aktualizačním režimu a modul se restartuje
  updBootHook();

  irInit(PIN_IR, cfg.followMeInverted);

  acSerial.begin(9600, SWSERIAL_8N1);
  ApplianceBase::setLogger([](int level, const char *tag, int line, const char *format, va_list args) {
    (void)line;
    logvP(level, tag, format, args);
  });
  aircon.setStream(&acStream);
  aircon.setAutoconf(true);
  aircon.setBeeper(cfg.beeper);
  aircon.addOnStateCallback([]() { stateDirty = true; });
  aircon.setup();

  mqtt.setBufferSize(1024);
  // Čekání na CONNACK a na zbytek rozpracovaného paketu; v LAN jde o milisekundy, víc by blokovalo obsluhu klimatizace
  mqtt.setSocketTimeout(2);
  mqtt.setKeepAlive(30);
  mqtt.setCallback(mqttCallback);

  setupWifi();
  setupWeb();
}

void loop() {
  server.handleClient();
  wifiLoop();
  if (mdnsStarted)
    MDNS.update();
  aircon.loop();
  applyPending();
  displayLoop();
  followMeLoop();
  mqttLoop();
  updLoop();
  if (!aircon.snRequested && capsOk() && !aircon.isBusy())
    aircon.requestSerial();
  buttonLoop();
  if (udpStopped && !Update.isRunning() && rebootAt == 0) {  // nahrání selhalo nebo bylo přerušeno, modul běží dál
    udpStopped = false;
    if (apActive) {
      dns.stop();
      dns.start(53, "*", WiFi.softAPIP());
      LOGI(TAG, "DNS server AP po nepovedeném nahrání znovu spuštěn");
    }
  }
  if (rebootAt != 0 && (int32_t)(millis() - rebootAt) >= 0) {
    if (mqtt.connected()) {
      mqtt.publish(topic("availability").c_str(), "offline", true);
      mqtt.disconnect();
    }
    delay(100);
    ESP.restart();
  }
}
