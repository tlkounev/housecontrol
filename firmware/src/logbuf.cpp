#include "logbuf.h"
#include "settings.h"
#include <LittleFS.h>
#include <time.h>

namespace {

constexpr size_t LOG_LINES = 32;
constexpr size_t MSG_LEN = 100;

struct LogLine {
  uint32_t seq;
  char time[10];
  char level;
  char tag[16];
  char msg[MSG_LEN];
};

LogLine lines_[LOG_LINES];
const char *mirror_ = nullptr;
uint32_t nextSeq_ = 1;

char levelChar(int level) {
  switch (level) {
    case 1: return 'E';
    case 2: return 'W';
    case 3:
    case 4: return 'I';
    case 5: return 'D';
    default: return 'V';
  }
}

void formatTime(char *buf, size_t len) {
  const time_t now = time(nullptr);
  if (now > 1700000000) {
    struct tm tmv;
    localtime_r(&now, &tmv);
    snprintf(buf, len, "%02d:%02d:%02d", tmv.tm_hour, tmv.tm_min, tmv.tm_sec);
  } else {
    const uint32_t s = millis() / 1000;
    snprintf(buf, len, "+%lu", (unsigned long)s);
  }
}

}  // namespace

void logvP(int level, const char *tag, PGM_P fmt, va_list args) {
  if (level >= 5 && !cfg.debugLog)
    return;
  LogLine &l = lines_[nextSeq_ % LOG_LINES];
  l.seq = nextSeq_++;
  formatTime(l.time, sizeof(l.time));
  l.level = levelChar(level);
  strncpy(l.tag, tag ? tag : "", sizeof(l.tag) - 1);
  l.tag[sizeof(l.tag) - 1] = 0;
  vsnprintf_P(l.msg, sizeof(l.msg), fmt, args);
  Serial.printf("%s [%c][%s] %s\n", l.time, l.level, l.tag, l.msg);
  if (mirror_) {
    File f = LittleFS.open(mirror_, "a");
    if (f) {
      f.printf("%s [%c][%s] %s\n", l.time, l.level, l.tag, l.msg);
      f.close();
    }
  }
}

void logMirrorToFile(const char *path) { mirror_ = path; }

void logMsg(int level, const char *tag, const char *fmt, ...) {
  va_list args;
  va_start(args, fmt);
  logvP(level, tag, fmt, args);
  va_end(args);
}

uint32_t logToJson(JsonArray out, uint32_t since) {
  const uint32_t last = nextSeq_ - 1;
  uint32_t first = last >= LOG_LINES ? last - LOG_LINES + 1 : 1;
  if (since + 1 > first)
    first = since + 1;
  for (uint32_t s = first; s <= last; s++) {
    const LogLine &l = lines_[s % LOG_LINES];
    if (l.seq != s)
      continue;
    JsonObject o = out.add<JsonObject>();
    o["seq"] = l.seq;
    o["t"] = l.time;
    o["l"] = String(l.level);
    o["tag"] = l.tag;
    o["msg"] = l.msg;
  }
  return last;
}
