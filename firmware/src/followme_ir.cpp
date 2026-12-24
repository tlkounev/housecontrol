#include "followme_ir.h"

namespace {

constexpr uint32_t TICK_US = 560;
constexpr uint32_t HEADER_MARK_US = 8 * TICK_US;
constexpr uint32_t HEADER_SPACE_US = 8 * TICK_US;
constexpr uint32_t BIT_MARK_US = TICK_US;
constexpr uint32_t BIT_ONE_SPACE_US = 3 * TICK_US;
constexpr uint32_t BIT_ZERO_SPACE_US = TICK_US;
constexpr uint32_t FOOTER_MARK_US = TICK_US;
constexpr uint32_t FOOTER_SPACE_US = 10 * TICK_US;

uint8_t pin_ = 255;
uint8_t activeLevel_ = HIGH;
uint8_t idleLevel_ = LOW;

uint8_t reverseBits(uint8_t b) {
  b = (b & 0xF0) >> 4 | (b & 0x0F) << 4;
  b = (b & 0xCC) >> 2 | (b & 0x33) << 2;
  b = (b & 0xAA) >> 1 | (b & 0x55) << 1;
  return b;
}

inline void mark(uint32_t us) {
  digitalWrite(pin_, activeLevel_);
  delayMicroseconds(us);
}

inline void space(uint32_t us) {
  digitalWrite(pin_, idleLevel_);
  delayMicroseconds(us);
}

void sendBytes(const uint8_t *data, size_t len, bool inverted) {
  for (size_t i = 0; i < len; i++) {
    for (int bit = 7; bit >= 0; bit--) {
      bool one = (data[i] >> bit) & 1;
      if (inverted)
        one = !one;
      mark(BIT_MARK_US);
      space(one ? BIT_ONE_SPACE_US : BIT_ZERO_SPACE_US);
    }
  }
}

}  // namespace

void irInit(uint8_t pin, bool inverted) {
  pin_ = pin;
  activeLevel_ = inverted ? LOW : HIGH;
  idleLevel_ = inverted ? HIGH : LOW;
  pinMode(pin_, OUTPUT);
  digitalWrite(pin_, idleLevel_);
}

void irSendFollowMe(uint8_t tempC, bool beeper) {
  if (pin_ == 255)
    return;
  if (tempC > 37)
    tempC = 37;
  // 0xA4 = Follow Me, default bytes as in ESPHome IrFollowMeData
  uint8_t d[6] = {0xA4, 0x82, 0x48, 0x7F, 0x1F, 0x00};
  if (beeper)
    d[3] |= 0x80;
  d[4] = tempC + 1;
  uint8_t cs = 0;
  for (int i = 0; i < 5; i++)
    cs -= reverseBits(d[i]);
  d[5] = reverseBits(cs);

  // Frame + inverted copy (MSB first), about 190 ms in total
  mark(HEADER_MARK_US);
  space(HEADER_SPACE_US);
  sendBytes(d, sizeof(d), false);
  mark(FOOTER_MARK_US);
  space(FOOTER_SPACE_US);
  mark(HEADER_MARK_US);
  space(HEADER_SPACE_US);
  sendBytes(d, sizeof(d), true);
  mark(FOOTER_MARK_US);
  digitalWrite(pin_, idleLevel_);
}
