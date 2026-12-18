#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <stdarg.h>

// Kruhový buffer posledních logů pro webové rozhraní + výpis na Serial (USB-C)
// level: 1=E, 2=W, 3=I, 4=CONFIG, 5=D, 6+=V
void logvP(int level, const char *tag, PGM_P fmt, va_list args);
void logMsg(int level, const char *tag, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
// Doplní do pole "lines" záznamy s seq > since, vrátí poslední seq
uint32_t logToJson(JsonArray lines, uint32_t since);
// Každý další řádek logu se připíše i do souboru v LittleFS (nullptr = vypnout). Pro aktualizační režim.
void logMirrorToFile(const char *path);

#define LOGE(tag, ...) logMsg(1, tag, __VA_ARGS__)
#define LOGW(tag, ...) logMsg(2, tag, __VA_ARGS__)
#define LOGI(tag, ...) logMsg(3, tag, __VA_ARGS__)
#define LOGD(tag, ...) logMsg(5, tag, __VA_ARGS__)
