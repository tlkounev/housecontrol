#pragma once
#include <Arduino.h>

// Midea IR "Follow Me" – posílá teplotu do IR přijímače jednotky přes pad FOLLOW ME
// (SLWF-01pro v2.1, GPIO13, bez nosné = carrier_duty 100 % jako v configu SMLIGHT).
// Kódování převzato z ESPHome remote_base/midea_protocol a midea/ir_transmitter.h.
void irInit(uint8_t pin, bool inverted);
void irSendFollowMe(uint8_t tempC, bool beeper);
