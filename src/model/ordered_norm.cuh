#pragma once

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <cstdint>

namespace q4t::model {

// One full warp per row. Match the reference FP32 reduction at both supported
// widths: 16 interleaved sums per 256 values, then four groups of four.
template <int Width>
__device__ __forceinline__ float OrderedSquareSum(const uint16_t* row) {
  static_assert(Width == 128 || Width == 2048);
  const auto* values = reinterpret_cast<const __nv_bfloat16*>(row);
  const int lane = threadIdx.x & 31;
  constexpr int kBlock = Width < 256 ? Width : 256;
  float sum = 0;
  if (lane < 16) {
    for (int i = 0; i < Width; i += kBlock) {
      float partial = 0;
#pragma unroll
      for (int j = 0; j < kBlock; j += 16) {
        const float v = __bfloat162float(values[i + j + lane]);
        partial = __fmaf_rn(v, v, partial);
      }
      sum = __fadd_rn(sum, partial);
    }
  }
  float group = 0;
#pragma unroll
  for (int i = 0; i < 16; i += 4)
    group = __fadd_rn(group, __shfl_sync(0xffffffffu, sum, i + (lane & 3)));
  float result = 0;
#pragma unroll
  for (int i = 0; i < 4; ++i)
    result = __fadd_rn(result, __shfl_sync(0xffffffffu, group, i));
  return result;
}

__device__ __forceinline__ float OrderedRsqrt(float v) {
  return __fdiv_rn(1.f, __fsqrt_rn(v));
}

}  // namespace q4t::model
