// Untimed, opt-in comparison on a strict input trajectory. The fast
// candidate uses dead scratch rows, never the buffers consumed downstream.
#pragma once

#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>

#include "gdn_pair_screen.cuh"
#include "gdn_lattice.cuh"
#include "q4t/model/ordered_projection.h"

namespace q4t::model::gdn_pair {

struct Counts {
  unsigned selected;
  unsigned different;
  unsigned selected_different;
  unsigned nonfinite;
  unsigned first_reverse;
  unsigned witness;
};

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
  if (m < 128 || m > 8192 || !scratch) return false;
  const int panels = (m + kSide - 1) / kSide;
  const size_t offset = (Scratch(m) + 255) & ~size_t(255);
  const int points = panels * kOutputs;
  const int summaries = (kOutputs + m) * kIntervals;
  static_assert(kOutputs % 256 == 0 && kIntervals % 8 == 0);
  if (bytes < offset + points * sizeof(float4) +
                  points * kIntervals * sizeof(__nv_bfloat16) +
                  summaries * sizeof(Profile) + 2 * sizeof(LatticeStats))
    return false;
  auto* trace = reinterpret_cast<float4*>(static_cast<char*>(scratch) + offset);
  auto* peaks = reinterpret_cast<__nv_bfloat16*>(trace + points);
  auto* profiles = reinterpret_cast<Profile*>(peaks + points * kIntervals);
  auto* stats = reinterpret_cast<LatticeStats*>(profiles + summaries);
  if (cudaMemsetAsync(peaks, 0xff, points * kIntervals * sizeof(*peaks),
                      stream) != cudaSuccess)
    return false;
  if (!Run<kOutputs, true>(x, qkv, z, fast_qkv, fast_z, m, scratch, bytes,
                           stream, trace) ||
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
  LatticeStats sums[2]{};
  if (cudaMemsetAsync(stats, 0, sizeof(sums), stream) != cudaSuccess)
    return false;
  Profiles<<<summaries, kInterval, 0, stream>>>(
      reinterpret_cast<const __nv_bfloat16*>(x),
      reinterpret_cast<const __nv_bfloat16*>(qkv),
      reinterpret_cast<const __nv_bfloat16*>(z), profiles);
  if (cudaGetLastError() != cudaSuccess) return false;
  Lattice<<<dim3(kOutputs / block, panels), block, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const Pack*>(qkv),
      reinterpret_cast<const Pack*>(z), strict_qkv, strict_z, flags, trace, m,
      stats, profiles, peaks);
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(sums, stats, sizeof(sums), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess)
    return false;
  Count<kQkv><<<m * kQkv / block, block, 0, stream>>>(
      strict_qkv, fast_qkv, flags, m, counters);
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
    const auto& s = sums[i];
    std::fprintf(stderr,
                 "[lattice] layer=%d rows=%d cols=%d dots=%u selected=%u "
                 "raw=%u invalid=%u changed=%u half=%u residual=%u grid=%u "
                 "split=%u misses=%u witness=%u rounded=%llu off_grid=%llu "
                 "separated=%llu\n",
                 layer, m, n, s.dots, s.selected, s.raw, s.invalid, s.changed,
                 s.half, s.residual, s.grid, s.split, s.misses, s.witness,
                 s.rounded, s.off_grid, s.separated);
    std::fprintf(stderr,
                 "[slicegrid] layer=%d rows=%d cols=%d local=%u "
                 "independent=%u three=%u enclosed=%u escaped=%u faults=%u "
                 "products=%llu split_terms=%llu three_terms=%llu "
                 "enclosed_terms=%llu\n",
                 layer, m, n, s.local, s.independent, s.three, s.enclosed,
                 s.escaped, s.faults, s.products, s.split_terms, s.three_terms,
                 s.enclosed_terms);
    std::fprintf(stderr,
                 "[rankgrid] layer=%d rows=%d cols=%d rank1=%u rank2=%u "
                 "rank3=%u live=%u perfect=%u old_bound=%u center_only=%u "
                 "slips=%u unbounded=%u outside=%u errors=%u\n",
                 layer, m, n, s.rank1, s.rank2, s.rank3, s.live, s.perfect,
                 s.old_bound, s.center_only, s.slips, s.unbounded, s.outside,
                 s.errors);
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
  if (cudaGetLastError() != cudaSuccess ||
      cudaMemcpyAsync(&result, counters, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  std::fprintf(stderr,
               "[single-check] layer=%d rows=%d cols=%d selected=%u "
               "diff=%u selected_diff=%u nonfinite=%u first=%d\n",
               layer, m, Width, result.selected, result.different,
               result.selected_different, result.nonfinite,
               result.different ? m * Width - int(result.first_reverse) : -1);
  return result.different == 0 && result.nonfinite == 0;
}

}  // namespace q4t::model::gdn_pair
