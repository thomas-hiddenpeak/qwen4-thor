// Untimed, opt-in comparison on a strict input trajectory. The fast
// candidate uses dead scratch rows, never the buffers consumed downstream.
#pragma once

#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>

#include "gdn_pair_screen.cuh"
#include "q4t/model/ordered_projection.h"

namespace q4t::model::gdn_pair {

struct Counts {
  unsigned selected;
  unsigned different;
  unsigned selected_different;
  unsigned nonfinite;
  unsigned first_reverse;
  unsigned witness;
  unsigned batches_four;
  unsigned batches_seven;
};

// One warp compares a 32-column half of a mask word. The matrix extents
// are multiples of a block. No partial warp enters a ballot.
template <int Width>
__global__ void Count(const uint16_t* strict, const uint16_t* fast,
                      const Mask* flags, int rows, Counts* counts) {
  static_assert(Width == kQkv || Width == kZ || Width == 1024 ||
                Width == kProjection);
  const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
  const unsigned x = strict[i];
  const unsigned y = fast[i];
  const bool invalid = (x & 0x7f80u) == 0x7f80u || (y & 0x7f80u) == 0x7f80u;
  const unsigned diff = __ballot_sync(0xffffffffu, x != y);
  const unsigned bad = __ballot_sync(0xffffffffu, invalid);
  if (threadIdx.x % 32) return;

  const int row = i / Width;
  const int col = i % Width;
  const Mask word = flags[(col / 64) * rows + row];
  const unsigned redo = static_cast<unsigned>(word >> (col & 32));
  if (redo) atomicAdd(&counts->selected, __popc(redo));
  if (diff) {
    atomicAdd(&counts->different, __popc(diff));
    atomicAdd(&counts->selected_different, __popc(diff & redo));
    const unsigned first = i + __ffs(diff) - 1;
    atomicMax(&counts->first_reverse, rows * Width - first);
  }
  if (bad) atomicAdd(&counts->nonfinite, __popc(bad));
  // Include the earlier rounding study's missed QKV coordinate on this
  // shape. Bit 2 marks observation, bit 1 selection, bit 0 inequality.
  if constexpr (Width == kQkv) {
    if (rows == 4074 && row == 3240 && col == 3232)
      counts->witness = 4u | ((redo & 1u) << 1) | (diff & 1u);
  }
}

inline bool Check(const uint16_t* x, const uint16_t* qkv, const uint16_t* z,
                  uint16_t* strict_qkv, uint16_t* strict_z, uint16_t* fast_qkv,
                  uint16_t* fast_z, int m, void* scratch, size_t bytes,
                  cudaStream_t stream, int layer) {
  if (!Run(x, qkv, z, fast_qkv, fast_z, m, scratch, bytes, stream) ||
      !OrderedProjection(x, qkv, strict_qkv, m, kQkv, kInputs, stream) ||
      !OrderedProjection(x, z, strict_z, m, kZ, kInputs, stream))
    return false;
  // Run completed on this stream before we reuse its norm storage.
  // The adjacent mask is still live. OrderedProjection uses neither.
  constexpr int block = 256;
  static_assert(kQkv % block == 0 && kZ % block == 0);
  static_assert(2 * sizeof(Counts) <= kOutputs * sizeof(float));
  auto* counters = static_cast<Counts*>(scratch);
  const auto* flags = reinterpret_cast<const Mask*>(
      static_cast<const float*>(scratch) + ((kOutputs + m + 1) & ~1));
  Counts result[2]{};
  if (cudaMemsetAsync(counters, 0, sizeof(result), stream) != cudaSuccess)
    return false;
  Count<kQkv><<<m * kQkv / block, block, 0, stream>>>(strict_qkv, fast_qkv,
                                                      flags, m, counters);
  if (cudaGetLastError() != cudaSuccess) return false;
  Count<kZ><<<m * kZ / block, block, 0, stream>>>(
      strict_z, fast_z, flags + (kQkv / 64) * m, m, counters + 1);
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(result, counters, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  for (int i = 0; i < 2; ++i) {
    const auto& c = result[i];
    const int n = i ? kZ : kQkv;
    const int first = c.different ? m * n - int(c.first_reverse) : -1;
    std::fprintf(stderr,
                 "[gdn-pair-check] layer=%d rows=%d cols=%d selected=%u "
                 "diff=%u selected_diff=%u nonfinite=%u first=%d witness=%u\n",
                 layer, m, n, c.selected, c.different, c.selected_different,
                 c.nonfinite, first, c.witness);
  }
  return true;
}

// Count the two queue schedules on exactly the same mask. This
// diagnostic runs only after repair, never in a timed request.
static __global__ void OutputBatches(const Mask* flags, int rows,
                                     Counts* counts) {
  const int r = blockIdx.y * kSide + threadIdx.x;
  int n = 0;
  if (r < rows) {
    const int i = blockIdx.x * 2 * rows + r;
    n = __popcll(flags[i]) + __popcll(flags[i + rows]);
  }
  __shared__ uint2 groups[kSide];
  const int tid = threadIdx.x;
  groups[tid] = make_uint2((n + 3) / 4, (n + kOutputGroup - 1) / kOutputGroup);
  for (int step = kSide / 2; step; step /= 2) {
    __syncthreads();
    if (tid < step) {
      groups[tid].x += groups[tid + step].x;
      groups[tid].y += groups[tid + step].y;
    }
  }
  if (tid == 0) {
    atomicAdd(&counts->batches_four, (groups[0].x + kThreads - 1) / kThreads);
    atomicAdd(&counts->batches_seven, (groups[0].y + kThreads - 1) / kThreads);
  }
}

// During a comparison, the fast values live in a disjoint temporary
// matrix. Only the strict output may be consumed by the next operation.
template <int Width>
bool Single(const uint16_t* x, const uint16_t* w, uint16_t* y, uint16_t* temp,
            int m, void* scratch, size_t bytes, cudaStream_t stream, int layer,
            bool check) {
  static_assert(Width == 8192 || Width == 1024 || Width == kProjection);
  if (check && (!temp || temp == y)) return false;
  if (!Run<Width>(x, w, nullptr, check ? temp : y, nullptr, m, scratch, bytes,
                  stream))
    return false;
  if (!check) return true;
  if (!OrderedProjection(x, w, y, m, Width, kChannels<Width>, stream))
    return false;
  auto* counters = static_cast<Counts*>(scratch);
  const auto* flags = reinterpret_cast<const Mask*>(
      static_cast<const float*>(scratch) + ((Width + m + 1) & ~1));
  Counts result{};
  if (cudaMemsetAsync(counters, 0, sizeof(result), stream) != cudaSuccess)
    return false;
  Count<Width>
      <<<m * Width / 256, 256, 0, stream>>>(y, temp, flags, m, counters);
  if constexpr (Width == kProjection) {
    if (cudaGetLastError() != cudaSuccess) return false;
    const dim3 grid(Width / kSide, (m + kSide - 1) / kSide);
    OutputBatches<<<grid, kSide, 0, stream>>>(flags, m, counters);
  }
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(&result, counters, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  if constexpr (Width == kProjection) {
    std::fprintf(stderr,
                 "[output-check] layer=%d rows=%d k=4096 cols=%d selected=%u "
                 "diff=%u selected_diff=%u nonfinite=%u first=%d "
                 "four=%u seven=%u\n",
                 layer, m, Width, result.selected, result.different,
                 result.selected_different, result.nonfinite,
                 result.different ? m * Width - int(result.first_reverse) : -1,
                 result.batches_four, result.batches_seven);
  } else {
    std::fprintf(stderr,
                 "[single-check] layer=%d rows=%d cols=%d selected=%u "
                 "diff=%u selected_diff=%u nonfinite=%u first=%d\n",
                 layer, m, Width, result.selected, result.different,
                 result.selected_different, result.nonfinite,
                 result.different ? m * Width - int(result.first_reverse) : -1);
  }
  return result.different == 0 && result.nonfinite == 0;
}

}  // namespace q4t::model::gdn_pair
