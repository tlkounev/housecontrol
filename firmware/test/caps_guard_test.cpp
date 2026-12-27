// g++ -std=c++20 -Wall -Werror -o /tmp/t firmware/test/caps_guard_test.cpp && /tmp/t
#include "../src/caps_guard.h"

#include <cstdio>
#include <cstdlib>
#include <initializer_list>

#define EXPECT(x) do { if (!(x)) { printf("%d: %s\n", __LINE__, #x); exit(1); } } while (0)

static int run(CapsGuard &g, uint32_t &now, uint32_t ms, bool link, bool wrong) {
  int asked = 0;
  for (const uint32_t end = now + ms; now != end; now += 100)
    asked += g.step(now, link, false, wrong);
  return asked;
}

int main() {
  for (uint32_t start : {0u, 4294960000u}) {  // also over a millis() overflow
    uint32_t now = start;
    CapsGuard g;
    EXPECT(run(g, now, 600000, false, true) == 0);  // no unit: nothing
    EXPECT(run(g, now, 59000, true, false) == 0);
    EXPECT(run(g, now, 7200000, true, false) == 1);  // once after the start even when the answer looks right
    EXPECT(run(g, now, 11000, true, true) == 1);     // does not fit the mode: at once
    EXPECT(run(g, now, 7200000, true, false) == 0);
    CapsGuard never;
    const int n = run(never, now, 86400000, true, true);  // a unit that never answers: 3 times, then every 30 minutes
    EXPECT(n >= 48 && n <= 52);
    CapsGuard busy;
    for (int i = 0; i < 10000; i++, now += 100)
      EXPECT(!busy.step(now, true, true, true));
  }
  puts("OK");
}
