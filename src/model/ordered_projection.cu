#include "q4t/model/ordered_projection.h"

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <cstdint>

namespace q4t::model {
namespace {

struct alignas(16) Pack {
  __nv_bfloat16 value[8];
};
static_assert(sizeof(Pack) == 16);

// Share each weight load across rows. Splitting K across lanes would
// introduce another rounding order before the NVFP4 activation quantizer.
template <int Rows>
__global__ void Project(const Pack* __restrict__ x, const Pack* __restrict__ w,
                        __nv_bfloat16* __restrict__ out, int m, int n,
                        int packs) {
  const int tiles = (n + 31) / 32;
  const int column = (blockIdx.x % tiles) * 32 + threadIdx.x;
  if (column >= n) return;
  const int first = (blockIdx.x / tiles) * Rows;
  float acc[Rows] = {};
  for (int i = 0; i < packs; ++i) {
    const Pack weights = w[static_cast<size_t>(column) * packs + i];
#pragma unroll
    for (int r = 0; r < Rows; ++r) {
      if (first + r >= m) continue;
      const Pack inputs = x[static_cast<size_t>(first + r) * packs + i];
#pragma unroll
      for (int j = 0; j < 8; ++j) {
        acc[r] = __fmaf_rn(__bfloat162float(inputs.value[j]),
                           __bfloat162float(weights.value[j]), acc[r]);
      }
    }
  }
#pragma unroll
  for (int r = 0; r < Rows; ++r) {
    if (first + r < m)
      out[static_cast<size_t>(first + r) * n + column] =
          __float2bfloat16_rn(acc[r]);
  }
}

}  // namespace

bool OrderedProjection(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                       int n, int k, cudaStream_t stream) {
  if (!x || !w || !y || m <= 0 || n <= 0 || n > 8192 || k <= 0 || k % 8 ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) & 15u))
    return false;
  const int tiles = (n + 31) / 32;
  const auto* input = reinterpret_cast<const Pack*>(x);
  const auto* weight = reinterpret_cast<const Pack*>(w);
  auto* output = reinterpret_cast<__nv_bfloat16*>(y);
  if (m == 1) {
    Project<1><<<tiles, 32, 0, stream>>>(input, weight, output, m, n, k / 8);
  } else {
    const int64_t blocks = ((int64_t{m} + 3) / 4) * tiles;
    if (blocks > INT32_MAX) return false;
    Project<4><<<static_cast<int>(blocks), 32, 0, stream>>>(
        input, weight, output, m, n, k / 8);
  }
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model
