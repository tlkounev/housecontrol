// Decides when to ask the unit again what it can do. After a power cut the module and the unit start together and the unit
// may answer before it knows itself: a unit that was heating reported cooling only and no swing (seen on a Midea MA-09NXD0-I).
// Independent of Arduino, tested on a PC: firmware/test/caps_guard_test.cpp
#pragma once
#include <cstdint>

class CapsGuard {
 public:
  // true = ask now. link = the unit communicates, busy = a question is under way,
  // wrong = the last answer is missing or does not fit the mode the unit runs in
  bool step(uint32_t now, bool link, bool busy, bool wrong) {
    if (!link || busy)
      return false;
    if (!waiting_) {  // the first contact with the unit
      waiting_ = true;
      until_ = now + FIRST;
    }
    if ((int32_t)(now - until_) < 0)
      return false;
    if (asked_ && !wrong) {
      tries_ = 0;
      until_ = now + CHECK;
      return false;
    }
    if (tries_ < FAST_TRIES)
      tries_++;
    until_ = now + (tries_ < FAST_TRIES ? FIRST : BACKOFF);  // some units never answer: do not keep asking them
    asked_ = true;
    return true;
  }

  static constexpr uint32_t FIRST = 60000, CHECK = 10000, BACKOFF = 1800000;
  static constexpr uint8_t FAST_TRIES = 3;

 private:
  bool waiting_ = false, asked_ = false;
  uint8_t tries_ = 0;
  uint32_t until_ = 0;
};
