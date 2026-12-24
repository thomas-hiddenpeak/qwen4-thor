#pragma once

#include <cstdint>
#include <memory>
#include <span>

#include "q4t/vision/processor.h"

namespace q4t::vision {
struct FreeRaster {
  void operator()(uint8_t* ptr) const noexcept;
};
using Pixels = std::unique_ptr<uint8_t[], FreeRaster>;
struct Raster {
  Pixels pixels;
  int width = 0;
  int height = 0;
  bool limited = false;
};

// RGB preserves hidden palette colors. RGBA gives the display preview.
// A null result distinguishes invalid bytes from a refused allocation via
// limited. Physical allocation failures propagate as std::bad_alloc.
Raster DecodeRaster(std::span<const uint8_t> source, int channels,
                    const ProcessorOptions& options = {});
}  // namespace q4t::vision
