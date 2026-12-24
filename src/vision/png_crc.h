#pragma once

#include <array>
#include <cstdint>
#include <span>

namespace q4t::vision {
inline uint32_t PngCrc(std::span<const uint8_t> bytes) noexcept {
  static constexpr auto table = [] {
    std::array<uint32_t, 256> values{};
    for (unsigned i = 0; i < 256; ++i) {
      unsigned v = i;
      for (int j = 0; j < 8; ++j) v = (v >> 1) ^ ((v & 1) ? 0xedb88320u : 0);
      values[i] = v;
    }
    return values;
  }();
  uint32_t crc = 0xffffffffu;
  for (uint8_t byte : bytes) crc = table[(crc ^ byte) & 255] ^ (crc >> 8);
  return ~crc;
}
}  // namespace q4t::vision
