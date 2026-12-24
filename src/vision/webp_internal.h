#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <span>

#include "q4t/vision/webp.h"

namespace q4t::vision::webp {
struct Invalid {};
inline void Require(bool ok) {
  if (!ok) throw Invalid{};
}
using Bytes = std::span<const uint8_t>;
using Pixels = std::vector<uint32_t>;  // ARGB, blue in the low byte.
inline int Clip(int value) { return std::clamp(value, 0, 255); }
inline unsigned Little(Bytes p, int count) {
  Require(p.size() >= size_t(count));
  unsigned n = 0;
  for (int i = 0; i < count; ++i) n |= unsigned(p[i]) << (8 * i);
  return n;
}

struct Plane {
  int stride = 0;
  std::vector<uint8_t> bytes;
  void Allocate(int w, int h) {
    stride = w;
    bytes.resize(size_t(w) * h);
  }
  uint8_t* At(int x, int y) { return bytes.data() + y * stride + x; }
  int Get(int x, int y) const { return bytes[y * stride + x]; }
};
struct Frame {
  Plane y, u, v, alpha;
};

Pixels Lossless(Bytes data, int width, int height);
Frame KeyFrame(Bytes data, int width, int height, bool filter = true);
void Pack(Pixels& pixels, int w, int h, int dw, int dh, bool preview,
          uint8_t* dst);
void Pack(Frame& frame, int w, int h, int dw, int dh, bool preview,
          uint8_t* dst);
}  // namespace q4t::vision::webp
