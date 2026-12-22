// Trvale zhasnutý displej jednotky. UART umí displej jen přepnout, proto se přepíná jedině tehdy, když jednotka
// sama hlásí, že svítí (stav 0xC0, bajt 14: 0x70 = zhasnutý, ověřeno na Midea MA-09NXD0-I).
// Bez závislosti na Arduinu, testuje se na PC: firmware/test/display_guard_test.cpp
#pragma once
#include <cstdint>

class DisplayGuard {
 public:
  // true = teď poslat přepnutí displeje
  bool step(uint32_t now, bool power, bool wantOff, bool known, bool lit) {
    if (power != power_) {  // po zapnutí jednotka displej rozsvítí; chvíli počkat, až se stav ustálí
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
    wait(now, tries_ >= MAX_TRIES ? BACKOFF : RETRY);  // jednotka povel neposlechla: nezkoušet to pořád dokola
    return true;
  }
  // nový povel uživatele: hned, bez čekání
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
