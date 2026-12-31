// Reversible BF16 storage for groups whose biased exponents fit in four bits.
#pragma once

#include <cuda_runtime.h>

#include <cstdint>

namespace q4t::model::vocab {

constexpr uint32_t kBase = 0x36003600u;
constexpr uint32_t kKept = 0x87ff87ffu;

__host__ __device__ constexpr bool Fits(uint32_t v) {
  const unsigned a = v & 0x7fffu;
  const unsigned b = (v >> 16) & 0x7fffu;
  return a - 0x3600u < 0x800u && b - 0x3600u < 0x800u;
}

// Subtract the repeated minimum exponent without borrowing between halves.
// Place the fourth pair in the three unused nibbles of each half.
__host__ __device__ constexpr uint3 Encode(uint4 raw, uint32_t base = kBase) {
  const uint32_t d = raw.w - base;
  return {(raw.x - base) | ((d << 11) & 0x78007800u),
          (raw.y - base) | ((d << 7) & 0x78007800u),
          (raw.z - base) | ((d << 3) & 0x38003800u) |
              ((d >> 1) & 0x40004000u)};
}

__host__ __device__ constexpr uint4 Decode(uint3 packed, uint32_t base = kBase) {
  const uint32_t d = ((packed.x >> 11) & 0x000f000fu) |
                     ((packed.y >> 7) & 0x00f000f0u) |
                     ((packed.z >> 3) & 0x07000700u) |
                     ((packed.z << 1) & 0x80008000u);
  return {(packed.x & kKept) + base, (packed.y & kKept) + base,
          (packed.z & kKept) + base, d + base};
}

}  // namespace q4t::model::vocab
