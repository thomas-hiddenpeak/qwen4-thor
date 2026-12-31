// Opt-in prefill study, included by ordered_projection.cu. Sampled partial
// sums flag cancellation missed by a final-value filter. This empirical
// test cannot prove equivalence to sequential FP32 for every input.
#pragma once

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>

#include "q4t/model/linear.h"

namespace q4t::model::prefix_area {

// Keep HC up resident. For the long reductions, two 64-row panels use
// the same weight slice, with separate bounded queues for the repairs.
template <int K>
struct Layout {
  static constexpr bool kResident = K == 256;
  static constexpr int kCols = kResident ? 32 : 64;
  static constexpr int kPanels = kResident ? 1 : 2;
  static constexpr int kRows = kCols * kPanels;
  static constexpr int kThreads = kCols * 4;
  static constexpr int kSlice = kResident ? 32 : 4;
  static constexpr int kStages = kResident ? 1 : 2;
};

struct alignas(16) Pack {
  __nv_bfloat16 v[8];
};

template <int K>
__global__ void Measure(const Pack* matrix, float* norms) {
  constexpr int kThreads = K < 2048 ? 32 : 256;
  constexpr int kPacks = K / 8;
  static_assert(kPacks % kThreads == 0);
  __shared__ float warps[kThreads / 32];
  const int tid = threadIdx.x;
  float sum = 0;
#pragma unroll
  for (int j = tid; j < kPacks; j += kThreads) {
    const Pack row = matrix[blockIdx.x * kPacks + j];
#pragma unroll
    for (int i = 0; i < 8; ++i) {
      const float f = __bfloat162float(row.v[i]);
      sum = __fmaf_rn(f, f, sum);
    }
  }
  for (int s = 16; s; s /= 2)
    sum += __shfl_down_sync(0xffffffffu, sum, s);
  if (tid % 32 == 0) warps[tid / 32] = sum;
  __syncthreads();
  if (tid == 0) {
    float energy = 0;
#pragma unroll
    for (int i = 0; i < kThreads / 32; ++i) energy += warps[i];
    norms[blockIdx.x] = sqrtf(energy);
  }
}

template <int K>
using Tile = Pack[Layout<K>::kRows + Layout<K>::kCols][Layout<K>::kSlice + 1];

template <int K>
__device__ __forceinline__ void Fetch(Tile<K>& tile, const Pack* x,
                                      const Pack* w, int rows, int p) {
  constexpr int kRows = Layout<K>::kRows;
  constexpr int kCols = Layout<K>::kCols;
  constexpr int kSlice = Layout<K>::kSlice;
  constexpr int kThreads = Layout<K>::kThreads;
  constexpr int kPacks = K / 8;
  static_assert(kPacks % kSlice == 0 && kThreads % kSlice == 0);
  static_assert(kCols % (kThreads / kSlice) == 0);
  const int lane = threadIdx.x % kSlice;
  const int group = threadIdx.x / kSlice;
#pragma unroll
  for (int i = 0; i < kRows; i += kThreads / kSlice) {
    const int r = i + group;
    const int src = r < rows ? r : 0;
    __pipeline_memcpy_async(&tile[r][lane], x + src * kPacks + p + lane, 16);
  }
#pragma unroll
  for (int i = 0; i < kCols; i += kThreads / kSlice) {
    const int r = i + group;
    __pipeline_memcpy_async(&tile[kRows + r][lane],
                            w + r * kPacks + p + lane, 16);
  }
  __pipeline_commit();
}

// Four adjacent 8x8 matrices: two groups of rows, then the same
// groups at the next eight K positions. Both operands are K-contiguous.
template <int K>
__device__ __forceinline__ uint4 Fragment(const Tile<K>& tile, int row,
                                          int p) {
  const int lane = threadIdx.x % 32;
  const unsigned address = __cvta_generic_to_shared(
      &tile[row + lane % 16][p + lane / 16]);
  uint4 value;
  asm volatile(
      "ldmatrix.sync.aligned.m8n8.x4.shared.b16 {%0,%1,%2,%3}, [%4];\n"
      : "=r"(value.x), "=r"(value.y), "=r"(value.z), "=r"(value.w)
      : "r"(address)
      : "memory");
  return value;
}

__device__ __forceinline__ void Mma(float (&d)[4], uint4 a, unsigned b0,
                                    unsigned b1) {
  asm volatile(
      "mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32 "
      "{%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};\n"
      : "+f"(d[0]), "+f"(d[1]), "+f"(d[2]), "+f"(d[3])
      : "r"(a.x), "r"(a.y), "r"(a.z), "r"(a.w), "r"(b0), "r"(b1));
}

template <int K>
__device__ __forceinline__ void Advance(
    Tile<K> (&tiles)[Layout<K>::kStages], const Pack* x, const Pack* w,
    int rows, int p) {
  if constexpr (Layout<K>::kResident) {
    __pipeline_wait_prior(0);
  } else {
    constexpr int kSlice = Layout<K>::kSlice;
    const int slot = p / kSlice % 2;
    if (p + kSlice < K / 8)
      Fetch<K>(tiles[slot ^ 1], x, w, rows, p + kSlice);
    else
      __pipeline_commit();
    __pipeline_wait_prior(1);
  }
  __syncthreads();
}

// The low 24 bits hold four column indices, bits 24..29 the input row
// and bits 30..31 the number of valid columns minus one.
constexpr int kGroup = 4;

__device__ __forceinline__ void AppendRow(unsigned* queue, int* count, int row,
                                          unsigned long long mask) {
  if (!mask) return;
  const int groups = (__popcll(mask) + kGroup - 1) / kGroup;
  const int offset = atomicAdd(count, groups);
  for (int i = 0; i < groups; ++i) {
    unsigned entry = static_cast<unsigned>(row) << 24;
    unsigned last = 0;
#pragma unroll
    for (int c = 0; c < kGroup; ++c) {
      if (mask) {
        const unsigned index = __ffsll(mask) - 1;
        entry |= index << (6 * c);
        mask &= mask - 1;
        last = c;
      }
    }
    // Every full group has four columns, even if the row continues.
    queue[offset + i] = entry | (last << 30);
  }
}

// One warp covers 16x64 for long reductions, 16x16 for HC up.
template <int K, bool Trace>
__global__ __launch_bounds__(Layout<K>::kThreads, 2) void Project(
    const Pack* x, const Pack* w, const float* xs, const float* ws,
    __nv_bfloat16* y, int m, int n, float4* trace) {
  constexpr int kRows = Layout<K>::kRows;
  constexpr int kCols = Layout<K>::kCols;
  constexpr int kPanels = Layout<K>::kPanels;
  constexpr int kThreads = Layout<K>::kThreads;
  constexpr int kSlice = Layout<K>::kSlice;
  constexpr int kStages = Layout<K>::kStages;
  constexpr int kPacks = K / 8;
  constexpr int kWarpsPerRow = 2 / kPanels;
  constexpr int kFragments = kCols / (8 * kWarpsPerRow);
  static_assert(kThreads == kRows / 16 * kWarpsPerRow * 32);
  static_assert(kCols <= 64 && kRows == kPanels * kCols);
  __shared__ Tile<K> tiles[kStages];
  __shared__ unsigned masks[kRows][2];
  __shared__ unsigned queue[kPanels][kCols * (kCols / kGroup)];
  __shared__ int count[kPanels];
  const int tid = threadIdx.x;
  const int lane = tid % 32;
  const int first = blockIdx.y * kRows;
  const int col = blockIdx.x * kCols;
  const int rows = min(kRows, m - first);
  x += first * kPacks;
  w += col * kPacks;
  if (tid < kPanels) count[tid] = 0;
  const int r0 = tid / (32 * kWarpsPerRow) * 16;
  const int half_row = tid / 32 % kWarpsPerRow;
  const int c0 = half_row * (kCols / 2);
  float d[kFragments][4] = {};
  float area[kFragments][4] = {};
  Fetch<K>(tiles[0], x, w, rows, 0);
#pragma unroll 1
  for (int p = 0; p < kPacks; p += kSlice) {
    Advance<K>(tiles, x, w, rows, p);
    const Tile<K>& tile = tiles[p / kSlice % kStages];
#pragma unroll
    for (int u = 0; u < kSlice; u += 2) {
      const uint4 a = Fragment<K>(tile, r0, u);
#pragma unroll
      for (int j = 0; j < kFragments; j += 2) {
        const uint4 b = Fragment<K>(tile, kRows + c0 + j * 8, u);
        Mma(d[j], a, b.x, b.z);
        Mma(d[j + 1], a, b.y, b.w);
#pragma unroll
        for (int t = j; t < j + 2; ++t)
#pragma unroll
          for (int i = 0; i < 4; ++i)
            area[t][i] += fabsf(d[t][i]);
      }
    }
    __syncthreads();
  }
  // For each K=16 interval use the nearer endpoint as a proxy for each
  // prefix, plus up to eight times the absolute products for excursions.
  // Cauchy bounds the sum of those products by ||x|| * ||w||. Multiply
  // by FP32 unit roundoff and reserve 25% extra. MMA endpoints are not
  // exact and the allowance is empirical, not a correctness guarantee.
  unsigned selected[2][kPanels] = {};
  // Index the register fragments with compile-time constants. Publish both
  // lanes together. The block barrier before the queue is read orders these
  // provisional writes before any corrections, including cross-warp pairs.
#pragma unroll
  for (int h = 0; h < 2; ++h) {
    const int r = r0 + lane / 4 + h * 8;
    if (r >= rows) continue;
    const float norm = xs[first + r];
#pragma unroll
    for (int j = 0; j < kFragments; ++j) {
      const int c = c0 + j * 8 + 2 * (lane % 4);
      const int dst = (first + r) * n + col + c;
      __nv_bfloat16 pair[2];
#pragma unroll
      for (int half = 0; half < 2; ++half) {
        const int i = 2 * h + half;
        const float magnitude = __fmul_rn(norm, ws[col + c + half]);
        const float v = d[j][i];
        const float radius = __fmul_rn(
            1.25f * 0x1p-20f, __fadd_rn(area[j][i], 0.5f * magnitude));
        const auto lo = __float2bfloat16_rn(__fsub_rd(v, radius));
        const auto hi = __float2bfloat16_rn(__fadd_ru(v, radius));
        const bool redo = !isfinite(v) || !isfinite(magnitude) ||
            !isfinite(radius) || radius < 0x1p-126f ||
            __bfloat16_as_ushort(lo) != __bfloat16_as_ushort(hi);
        pair[half] = lo;
        selected[h][j / 4] |= unsigned(redo) << (c % 32 + half);
        if constexpr (Trace)
          trace[dst + half] =
              make_float4(v, area[j][i], radius, redo ? 1.f : 0.f);
      }
      *reinterpret_cast<__nv_bfloat162*>(y + dst) =
          __halves2bfloat162(pair[0], pair[1]);
    }
  }
  // Each four-lane group produces two 32-bit words for long reductions.
  // HC up still uses two independent warps with one 16-bit half each.
#pragma unroll
  for (int i = 0; i < 2; ++i) {
#pragma unroll
    for (int j = 0; j < kPanels; ++j) {
      unsigned bits = selected[i][j];
      bits |= __shfl_xor_sync(0xffffffffu, bits, 1);
      bits |= __shfl_xor_sync(0xffffffffu, bits, 2);
      if (lane % 4 == 0)
        masks[r0 + lane / 4 + 8 * i][half_row + j] = bits;
    }
  }
  __syncthreads();
  if (tid < rows) {
    const unsigned long long upper = masks[tid][1];
    const auto mask = masks[tid][0] | (upper << (kCols == 64 ? 32 : 0));
    const int panel = tid / kCols;
    AppendRow(queue[panel], &count[panel], tid % kCols, mask);
  }
  __syncthreads();
  int groups = count[0];
  if constexpr (kPanels == 2) groups = max(groups, count[1]);
  for (int batch = 0; batch < groups; batch += kThreads) {
    bool active[kPanels];
    int row[kPanels], size[kPanels], c[kPanels][kGroup];
    float acc[kPanels][kGroup] = {};
#pragma unroll
    for (int h = 0; h < kPanels; ++h) {
      active[h] = batch + tid < count[h];
      const unsigned entry = active[h] ? queue[h][batch + tid] : 0;
      row[h] = h * kCols + ((entry >> 24) & 63);
      size[h] = (entry >> 30) + 1;
#pragma unroll
      for (int i = 0; i < kGroup; ++i) c[h][i] = (entry >> (6 * i)) & 63;
    }
    if constexpr (kStages == 2) Fetch<K>(tiles[0], x, w, rows, 0);
#pragma unroll 1
    for (int p = 0; p < kPacks; p += kSlice) {
      if constexpr (kStages == 2) Advance<K>(tiles, x, w, rows, p);
      const Tile<K>& tile = tiles[p / kSlice % kStages];
      // Unused slots read column zero. They never write a result. Share
      // the input across independent dots, retaining the exact K order.
#pragma unroll
      for (int h = 0; h < kPanels; ++h) {
        if (!active[h]) continue;
#pragma unroll 2
        for (int u = 0; u < kSlice; ++u) {
          const Pack a = tile[row[h]][u];
#pragma unroll
          for (int i = 0; i < kGroup; ++i) {
            const Pack b = tile[kRows + c[h][i]][u];
#pragma unroll
            for (int v = 0; v < 8; ++v)
              acc[h][i] = __fmaf_rn(__bfloat162float(a.v[v]),
                                    __bfloat162float(b.v[v]), acc[h][i]);
          }
        }
      }
      if constexpr (kStages == 2) __syncthreads();
    }
#pragma unroll
    for (int h = 0; h < kPanels; ++h)
#pragma unroll
      for (int i = 0; i < kGroup; ++i)
        if (active[h] && i < size[h])
          y[(first + row[h]) * n + col + c[h][i]] =
              __float2bfloat16_rn(acc[h][i]);
  }
}
template <int K>
bool Launch(const Pack* inputs, const Pack* weights, __nv_bfloat16* y,
            int m, int n, float* ws, cudaStream_t stream, float4* trace) {
  static const bool announced = [] {
    std::fprintf(stderr,
                 "[study] prefix_panel=1 k=%d sample=16 tile=%dx%d stages=%d\n",
                 K, Layout<K>::kRows, Layout<K>::kCols, Layout<K>::kStages);
    return true;
  }();
  (void)announced;
  constexpr int kRows = Layout<K>::kRows;
  constexpr int kNormThreads = K < 2048 ? 32 : 256;
  auto* xs = ws + n;
  Measure<K><<<n, kNormThreads, 0, stream>>>(weights, ws);
  if (cudaGetLastError() != cudaSuccess) return false;
  Measure<K><<<m, kNormThreads, 0, stream>>>(inputs, xs);
  if (cudaGetLastError() != cudaSuccess) return false;
  const dim3 grid(n / Layout<K>::kCols, (m + kRows - 1) / kRows);
  if (trace) {
    Project<K, true><<<grid, Layout<K>::kThreads, 0, stream>>>(
        inputs, weights, xs, ws, y, m, n, trace);
  } else {
    Project<K, false><<<grid, Layout<K>::kThreads, 0, stream>>>(
        inputs, weights, xs, ws, y, m, n, nullptr);
  }
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model::prefix_area

namespace q4t::model {

bool StudyPrefixArea(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                     int n, int k, void* scratch, size_t bytes,
                     cudaStream_t stream, float4* trace) {
  using namespace prefix_area;
  if (!x || !w || !y || !scratch || !AreaProjectionShape(m, n, k) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w) |
        reinterpret_cast<uintptr_t>(scratch)) & 15u) ||
      (reinterpret_cast<uintptr_t>(y) & 3u) ||
      bytes < (m + n) * sizeof(float))
    return false;
  const auto* weights = reinterpret_cast<const Pack*>(w);
  const auto* inputs = reinterpret_cast<const Pack*>(x);
  auto* out = reinterpret_cast<__nv_bfloat16*>(y);
  auto* ws = static_cast<float*>(scratch);
  if (k == 256)
    return Launch<256>(inputs, weights, out, m, n, ws, stream, trace);
  if (k == 4096)
    return Launch<4096>(inputs, weights, out, m, n, ws, stream, trace);
  return Launch<2048>(inputs, weights, out, m, n, ws, stream, trace);
}

}  // namespace q4t::model
