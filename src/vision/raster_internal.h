#pragma once

#include <cstddef>
#include <cstdint>
#include <span>

#include "q4t/vision/media_plan.h"
#include "q4t/vision/raster.h"

namespace q4t::vision::raster {
using Bytes = std::span<const uint8_t>;
struct Invalid {};
inline void Require(bool value) {
  if (!value) throw Invalid{};
}
inline unsigned Big16(const uint8_t* p) { return unsigned(p[0]) * 256 + p[1]; }
inline unsigned Big32(const uint8_t* p) {
  return (Big16(p) << 16) | Big16(p + 2);
}

// One frame. Output and all heap workspaces live together during decoding.
// Account before allocating. Codec tables with a fixed size use the stack.
struct Decoder {
  const ProcessorOptions& options;
  int channels;
  size_t owned = 0;
  MediaHeader header{};
  Pixels pixels{};

  Pixels Allocate(size_t count, size_t size = 1);
  void Png(Bytes source);
  void Gif(Bytes source);
  void Jpeg(Bytes source);
};
}  // namespace q4t::vision::raster
