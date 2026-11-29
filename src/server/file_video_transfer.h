#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

namespace q4t::server::video_detail {
// QuickTime vmhd transfer modes for an RGB24 presentation canvas.
struct GraphicsTransfer {
  static constexpr uint16_t kCopy = 0, kBlend = 0x20, kTransparent = 0x24,
                            kDitherCopy = 0x40, kStraightAlpha = 0x100,
                            kWhiteAlpha = 0x101, kBlackAlpha = 0x102,
                            kComposition = 0x103, kStraightAlphaBlend = 0x104;
  uint16_t mode = kCopy;
  std::array<uint16_t, 3> color{};

  bool CopiesRgb() const {
    return mode == kCopy || mode == kDitherCopy || mode == kComposition;
  }
  bool UsesAlpha() const {
    return mode == kStraightAlpha || mode == kWhiteAlpha ||
           mode == kBlackAlpha || mode == kStraightAlphaBlend;
  }
  bool Supported() const {
    return CopiesRgb() || mode == kBlend || mode == kTransparent || UsesAlpha();
  }

  static constexpr uint32_t kAlphaDenominator = 255U * 65535;
  // Keep the full transfer numerator while interpolating the four samples.
  // Premultiplied footage already contains its black or white matte.
  uint32_t AlphaNumerator(const uint8_t* rgba, uint8_t dest,
                          size_t channel) const {
    const int alpha = rgba[3];
    if (mode == kBlackAlpha || mode == kWhiteAlpha) {
      const int matte = mode == kWhiteAlpha ? 255 : 0;
      const int value = rgba[channel] * 255 + (dest - matte) * (255 - alpha);
      return uint32_t(std::clamp(value, 0, 255 * 255)) * 65535;
    }
    const uint32_t weight =
        alpha *
        (mode == kStraightAlphaBlend ? uint32_t(color[channel]) : 65535U);
    return rgba[channel] * weight + dest * (kAlphaDenominator - weight);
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
