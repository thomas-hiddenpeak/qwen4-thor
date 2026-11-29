#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

namespace q4t::server::video_detail {
// QuickTime vmhd transfer modes for an RGB24 presentation canvas.
struct GraphicsTransfer {
  static constexpr uint16_t kCopy = 0, kBlend = 0x20, kTransparent = 0x24,
                            kDitherCopy = 0x40, kComposition = 0x103;
  uint16_t mode = kCopy;
  std::array<uint16_t, 3> color{};

  bool CopiesRgb() const {
    return mode == kCopy || mode == kDitherCopy || mode == kComposition;
  }
  bool Supported() const {
    return CopiesRgb() || mode == kBlend || mode == kTransparent;
  }

  void Paint(const std::array<uint8_t, 3>& source, uint8_t* dest) const {
    if (mode == kBlend) {
      for (std::size_t i = 0; i < source.size(); ++i) {
        const uint32_t weight = color[i];
        dest[i] =
            (source[i] * weight + dest[i] * (65535 - weight) + 32767) / 65535;
      }
      return;
    }
    if (mode == kTransparent &&
        std::equal(source.begin(), source.end(), color.begin(),
                   [](uint8_t a, uint16_t b) { return a * 257 == b; }))
      return;
    std::copy(source.begin(), source.end(), dest);
  }
};
}  // namespace q4t::server::video_detail
