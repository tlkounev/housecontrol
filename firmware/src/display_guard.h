// Keeps the unit's display off. UART can only toggle the display, so it is toggled only when the unit itself
// reports that it is lit (state 0xC0, byte 14: 0x70 = off, verified on a Midea MA-09NXD0-I).
// Independent of Arduino, tested on a PC: firmware/test/display_guard_test.cpp
#pragma once
#include <cstdint>

class DisplayGuard {
 public:
  // true = send the display toggle now
  bool step(uint32_t now, bool power, bool wantOff, bool known, bool lit) {
    if (power != power_) {  // the unit lights the display when it is switched on; wait a while until the state settles
      power_ = power;
      tries_ = 0;
      wait(now, SETTLE);
    }
    if (!power || !wantOff || !known || !lit) {
      if (known && !lit)
        tries_ = 0;
      return false;
    }
    if (waiting_ && (int32_t)(now - until_) < 0)
      return false;
    if (tries_ >= MAX_TRIES)
      tries_ = 0;
    tries_++;
    wait(now, tries_ >= MAX_TRIES ? BACKOFF : RETRY);  // the unit did not obey: do not keep trying forever
    return true;
  }
  // a new command of the user: at once, no waiting
  void reset() {
    tries_ = 0;
    waiting_ = false;
  }

  uint8_t tries() const { return tries_; }

  static constexpr uint32_t SETTLE = 2000, RETRY = 5000, BACKOFF = 600000;
  static constexpr uint8_t MAX_TRIES = 3;

 private:
  void wait(uint32_t now, uint32_t ms) {
    waiting_ = true;
    until_ = now + ms;
  }
  bool power_ = false, waiting_ = false;
  uint8_t tries_ = 0;
  uint32_t until_ = 0;
};
