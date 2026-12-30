#pragma once

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include "q4t/mtp/draft_head_layout.h"

namespace q4t::mtp::draft_head {

constexpr int kWarps = 8;
constexpr uint32_t kBias = 0x36003600u;
constexpr uint32_t kKeep = 0x87ff87ffu;

// Preserve the sign, all seven mantissa bits and four exponent bits for
// BF16 exponents 108..123. Put the fourth pair in the three four-bit gaps.
__device__ __forceinline__ bool Fits(uint32_t w) {
  const uint32_t a = w & 0x7fff;
  const uint32_t b = (w >> 16) & 0x7fff;
  return a >= 0x3600 && a < 0x3e00 && b >= 0x3600 && b < 0x3e00;
}

__global__ void Pack(const uint4* __restrict__ raw, uint8_t* masks,
                     uint32_t* __restrict__ data) {
  const int lane = threadIdx.x % 32;
  const int row = blockIdx.x * kWarps + threadIdx.x / 32;
  uint8_t bits = 0;
  for (int i = 0; i < kSectors; ++i) {
    const int sector = row * kSectors + i;
    const uint4 w = raw[sector * 32 + lane];
    const bool fits = Fits(w.x) && Fits(w.y) && Fits(w.z) && Fits(w.w);
    if (!__all_sync(0xffffffff, fits)) continue;
    bits |= 1u << i;
    // Neither halfword borrows from the other on subtraction.
    const uint32_t d =
        ((w.w - kBias) & 0x07ff07ffu) | ((w.w >> 4) & 0x08000800u);
    uint32_t* base = data + sector * 96 + lane;
    base[0] = ((w.x - kBias) & kKeep) | ((d << 11) & ~kKeep);
    base[32] = ((w.y - kBias) & kKeep) | ((d << 7) & ~kKeep);
    base[64] = ((w.z - kBias) & kKeep) | ((d << 3) & ~kKeep);
  }
  if (lane == 0) masks[row] = bits;
}

__device__ __forceinline__ uint4 Expand(const uint32_t* base) {
  const uint32_t x = base[0], y = base[32], z = base[64];
  const uint32_t d = ((x >> 11) & 0x000f000fu) | ((y >> 7) & 0x00f000f0u) |
                     ((z >> 3) & 0x0f000f00u);
  const uint32_t w = (d & 0x07ff07ffu) | ((d << 4) & 0x80008000u);
  return make_uint4((x & kKeep) + kBias, (y & kKeep) + kBias,
                    (z & kKeep) + kBias, w + kBias);
}

// Same mapping, even/odd FP32 chains and shuffle reduction as Bf16Gev.
// All logits are retained; the main model still uses its original weights.
__global__ void Project(const uint4* __restrict__ x,
                        const uint4* __restrict__ raw,
                        const uint8_t* __restrict__ masks,
                        const uint32_t* __restrict__ data,
                        uint16_t* __restrict__ logits) {
  __shared__ uint4 input[kWidth / 8];
  const int lane = threadIdx.x % 32;
  const int row = blockIdx.x + (threadIdx.x / 32) * gridDim.x;
  input[threadIdx.x] = x[threadIdx.x];
  __syncthreads();
  const uint8_t bits = masks[row];
  float2 acc = {};
#pragma unroll
  for (int i = 0; i < kSectors; ++i) {
    const int sector = row * kSectors + i;
    const uint4 w = (bits & (1u << i)) ? Expand(data + sector * 96 + lane)
                                       : raw[sector * 32 + lane];
    const uint4 v = input[i * 32 + lane];
    const auto* a = reinterpret_cast<const __nv_bfloat162*>(&v);
    const auto* b = reinterpret_cast<const __nv_bfloat162*>(&w);
#pragma unroll
    for (int j = 0; j < 4; ++j)
      acc = __ffma2_rn(__bfloat1622float2(a[j]), __bfloat1622float2(b[j]), acc);
  }
  float sum = acc.x + acc.y;
#pragma unroll
  for (int off = 16; off > 0; off >>= 1)
    sum += __shfl_down_sync(0xffffffff, sum, off);
  if (lane == 0) logits[row] = __bfloat16_as_ushort(__float2bfloat16_rn(sum));
}

inline uint8_t* Masks(const MtpModel& m) {
  return static_cast<uint8_t*>(m.d_ws) + (m.ws_bytes - kBytes);
}

inline uint32_t* Data(const MtpModel& m) {
  return reinterpret_cast<uint32_t*>(Masks(m) + kRows);
}

}  // namespace q4t::mtp::draft_head
