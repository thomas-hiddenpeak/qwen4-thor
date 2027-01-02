// Untimed, opt-in comparison on a strict input trajectory. The fast
// candidate uses dead scratch rows, never the buffers consumed downstream.
#pragma once

#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>

#include "gdn_pair_screen.cuh"
#include "q4t/model/ordered_projection.h"

namespace q4t::model::gdn_pair {

struct QueueCounts {
  unsigned groups;
  unsigned warps;
  unsigned batches;
  unsigned peak;
};

struct Counts {
  unsigned selected;
  unsigned different;
  unsigned selected_different;
  unsigned nonfinite;
  unsigned first_reverse;
  unsigned witness;
  unsigned panels;
  unsigned bits;
  QueueCounts layouts[5];
};

// Replay the existing per-row queue construction on the mask that was
// actually consumed. A repair batch fetches both complete operand tiles,
// even if just one warp is active. No change to screening or arithmetic.
__global__ void CountQueues(const Mask* flags, int rows, Counts* counts) {
  static_assert(kSide == 128 && kThreads == 512 && kGroup == 4);
  const int tid = threadIdx.x;
  const int row = blockIdx.y * kSide + tid;
  const int i = 2 * blockIdx.x * rows + row;
  unsigned n = 0;
  if (row < rows) n = __popcll(flags[i]) + __popcll(flags[i + rows]);
  __shared__ unsigned partial[6][kSide / 32];
  constexpr unsigned sizes[] = {3, 4, 5, 6, 8};
#pragma unroll
  for (int j = 0; j < 6; ++j) {
    unsigned v = n;
    if (j < 5) v = (v + sizes[j] - 1) / sizes[j];
    for (int d = 16; d; d /= 2)
      v += __shfl_down_sync(0xffffffffu, v, d);
    if (tid % 32 == 0) partial[j][tid / 32] = v;
  }
  __syncthreads();
  if (tid >= 6) return;
  unsigned sum = 0;
  for (int w = 0; w < kSide / 32; ++w) sum += partial[tid][w];
  if (tid == 5) {
    atomicAdd(&counts->panels, 1u);
    atomicAdd(&counts->bits, sum);
    return;
  }
  QueueCounts& q = counts->layouts[tid];
  atomicAdd(&q.groups, sum);
  atomicAdd(&q.warps, (sum + 31) / 32);
  atomicAdd(&q.batches, (sum + kThreads - 1) / kThreads);
  atomicMax(&q.peak, sum);
}

inline bool ReportQueues(const Counts& c, int layer, int rows, int cols) {
  if (c.bits != c.selected ||
      c.panels != unsigned((rows + kSide - 1) / kSide * (cols / kSide)))
    return false;
  constexpr unsigned sizes[] = {3, 4, 5, 6, 8};
  for (int i = 0; i < 5; ++i) {
    const auto& q = c.layouts[i];
    std::fprintf(stderr,
                 "[repair-queue] layer=%d rows=%d cols=%d selected=%u "
                 "panels=%u width=%u groups=%u warps=%u batches=%u peak=%u\n",
                 layer, rows, cols, c.bits, c.panels, sizes[i], q.groups,
                 q.warps, q.batches, q.peak);
  }
  return true;
}

// One warp compares a 32-column half of a mask word. The matrix extents
// are multiples of a block. No partial warp enters a ballot.
template <int Width>
__global__ void Count(const uint16_t* strict, const uint16_t* fast,
                      const Mask* flags, int rows, Counts* counts) {
  static_assert(Width == kQkv || Width == kZ || Width == 1024);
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
  Count<kQkv><<<m * kQkv / block, block, 0, stream>>>(
      strict_qkv, fast_qkv, flags, m, counters);
  if (cudaGetLastError() != cudaSuccess) return false;
  Count<kZ><<<m * kZ / block, block, 0, stream>>>(
      strict_z, fast_z, flags + (kQkv / 64) * m, m, counters + 1);
  if (cudaGetLastError() != cudaSuccess) return false;
  const int tiles = (m + kSide - 1) / kSide;
  CountQueues<<<dim3(kQkv / kSide, tiles), kSide, 0, stream>>>(
      flags, m, counters);
  if (cudaGetLastError() != cudaSuccess) return false;
  CountQueues<<<dim3(kZ / kSide, tiles), kSide, 0, stream>>>(
      flags + (kQkv / 64) * m, m, counters + 1);
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(result, counters, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  for (int i = 0; i < 2; ++i) {
    const auto& c = result[i];
    const int n = i ? kZ : kQkv;
    if (!ReportQueues(c, layer, m, n)) return false;
    const int first = c.different ? m * n - int(c.first_reverse) : -1;
    std::fprintf(stderr,
                 "[gdn-pair-check] layer=%d rows=%d cols=%d selected=%u "
                 "diff=%u selected_diff=%u nonfinite=%u first=%d witness=%u\n",
                 layer, m, n, c.selected, c.different, c.selected_different,
                 c.nonfinite, first, c.witness);
  }
  return true;
}

// During a comparison, the fast values live in a disjoint temporary
// matrix. Only the strict output may be consumed by the next operation.
template <int Width>
bool Single(const uint16_t* x, const uint16_t* w, uint16_t* y,
            uint16_t* temp, int m, void* scratch, size_t bytes,
            cudaStream_t stream, int layer, bool check) {
  static_assert(Width == 8192 || Width == 1024);
  static_assert(sizeof(Counts) <= Width * sizeof(float));
  if (check && (!temp || temp == y)) return false;
  if (!Run<Width>(x, w, nullptr, check ? temp : y, nullptr, m, scratch, bytes,
                  stream))
    return false;
  if (!check) return true;
  if (!OrderedProjection(x, w, y, m, Width, kInputs, stream)) return false;
  auto* counters = static_cast<Counts*>(scratch);
  const auto* flags = reinterpret_cast<const Mask*>(
      static_cast<const float*>(scratch) + ((Width + m + 1) & ~1));
  Counts result{};
  if (cudaMemsetAsync(counters, 0, sizeof(result), stream) != cudaSuccess)
    return false;
  Count<Width><<<m * Width / 256, 256, 0, stream>>>(y, temp, flags, m, counters);
  if (cudaGetLastError() != cudaSuccess) return false;
  const dim3 grid(Width / kSide, (m + kSide - 1) / kSide);
  CountQueues<<<grid, kSide, 0, stream>>>(flags, m, counters);
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(&result, counters, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  if (!ReportQueues(result, layer, m, Width)) return false;
  std::fprintf(stderr,
               "[single-check] layer=%d rows=%d cols=%d selected=%u "
               "diff=%u selected_diff=%u nonfinite=%u first=%d\n",
               layer, m, Width, result.selected, result.different,
               result.selected_different, result.nonfinite,
               result.different ? m * Width - int(result.first_reverse) : -1);
  return result.different == 0 && result.nonfinite == 0;
}

}  // namespace q4t::model::gdn_pair
