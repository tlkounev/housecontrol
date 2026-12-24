#pragma once
#include <Arduino.h>

// Midea IR "Follow Me" – sends the temperature to the unit's IR receiver through the FOLLOW ME pad
// (SLWF-01pro v2.1, GPIO13, no carrier = carrier_duty 100 % as in the SMLIGHT config).
// Encoding taken from ESPHome remote_base/midea_protocol and midea/ir_transmitter.h.
void irInit(uint8_t pin, bool inverted);
void irSendFollowMe(uint8_t tempC, bool beeper);
