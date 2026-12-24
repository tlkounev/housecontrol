#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Updater.h>

// Firmware update from GitHub.
//
// HTTPS on the ESP8266 needs ~30 kB RAM, which is not free in normal operation (web, MQTT, air conditioner).
// The check and the installation therefore run in a separate "update mode": the module stores the request,
// restarts, starts only Wi-Fi, does the action, stores the result in LittleFS and restarts back
// (after a successful installation straight into the new firmware). It takes ~15–60 s, the AC keeps running by itself.
//
// The manifest (JSON: version, url, size, md5) is downloaded over HTTPS with certificate verification,
// the .bin from GitHub Releases is verified with the MD5 of the manifest before it is activated.
struct UpdateInfo {
  bool checked = false;     // a result of a successful check exists
  bool available = false;   // there is a newer version on GitHub
  String latest;            // version from the manifest
  String url;
  String md5;
  uint32_t size = 0;
  String error;             // error of the last action (empty = none)
  uint32_t ts = 0;          // time (epoch) of the last action, 0 = unknown
};

extern UpdateInfo upd;

// Signature check: while writing, Updater changes the flash mode byte in the image header (offset 2) to the chip's mode
// if they differ, and then computes the hash from the flash – with the byte changed the signature does not match (Arduino core
// 3.1.2). The original byte is therefore noted from the first data (updNoteHeader) and HeaderFixHash puts it back for hashing.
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

// Call in setup() right after loadSettings(). If a request is waiting, does it and restarts the module (does not return).
// Otherwise only loads the result of the last action.
void updBootHook();
// Stores a request ("check" or "install"); the caller then restarts the module
bool updRequest(const char *action);
// Installation target given from outside (the backend knows the manifest): the manifest is not downloaded again.
// Returns an error or an empty string. Integrity is guarded by the MD5 and (with a key) the firmware signature.
String updSetTarget(const String &version, const String &url, const String &md5, uint32_t size);
// Daily automatic check (around 3:00, only when enabled and without MQTT); restarts the module itself
void updLoop();
void updToJson(JsonObject o);
// Log text of the last update mode (empty if there was none yet)
String updLastLog();
