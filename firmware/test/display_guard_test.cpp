// g++ -std=c++20 -Wall -Werror -o /tmp/t firmware/test/display_guard_test.cpp && /tmp/t
#include "../src/display_guard.h"

#include <cstdio>
#include <cstdlib>
#include <initializer_list>

#define CHECK(x) do { if (!(x)) { printf("%d: %s\n", __LINE__, #x); exit(1); } } while (0)

// Jednotka: po zapnutí displej rozsvítí, přepnutí ho otočí (pokud poslouchá)
struct Unit {
  bool power = false, lit = false, obeys = true;
  int toggles = 0;
  void set(bool on) { power = on; lit = on; }
  void run(DisplayGuard &g, uint32_t &now, uint32_t ms, bool wantOff) {
    for (const uint32_t end = now + ms; now != end; now += 100)
      if (g.step(now, power, wantOff, true, lit)) {
        toggles++;
        if (obeys) lit = !lit;
      }
  }
};

int main() {
  for (uint32_t start : {0u, 4294960000u}) {  // i přes přetečení millis()
    uint32_t now = start;
    DisplayGuard g;
    Unit u;
    u.set(true);
    u.run(g, now, 60000, false);
    CHECK(u.toggles == 0 && u.lit);  // nechce se zhasnout: nic
    u.run(g, now, 60000, true);
    CHECK(u.toggles == 1 && !u.lit);  // zhasne jednou
    for (int i = 0; i < 5; i++) {     // vypnutí/zapnutí: vždy znovu zhasne
      u.set(false);
      u.run(g, now, 20000, true);
      CHECK(u.toggles == 1 + i);  // u vypnuté jednotky se nic neposílá
      u.set(true);
      u.run(g, now, 20000, true);
      CHECK(u.toggles == 2 + i && !u.lit);
    }
    Unit deaf;
    deaf.obeys = false;
    DisplayGuard g2;
    deaf.set(true);
    deaf.run(g2, now, 3600000, true);
    CHECK(deaf.toggles >= 3 && deaf.toggles <= 21);  // neposlouchá: nejvýš 3 pokusy za 10 minut
    DisplayGuard g3;
    CHECK(!g3.step(now, true, true, false, true));  // neznámý stav: nepřepínat naslepo
  }
  puts("OK");
}
