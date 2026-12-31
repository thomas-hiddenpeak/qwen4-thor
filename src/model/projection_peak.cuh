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

namespace q4t::model::prefix_peak {

constexpr int kDepth = 2048;
constexpr int kRows = 64;
constexpr int kCols = 64;
constexpr int kThreads = 256;
constexpr int kSlice = 8;
constexpr int kPacks = kDepth / 8;

struct alignas(16) Pack {
  __nv_bfloat16 v[8];
};

// One vector per lane. Track peak magnitudes separately: a single early
// large product can dominate the partial sum for most of the dot.
__global__ void Measure(const Pack* matrix, float2* stats) {
  static_assert(kPacks == kThreads);
  __shared__ float2 warps[kThreads / 32];
  const int tid = threadIdx.x;
  const Pack row = matrix[blockIdx.x * kPacks + tid];
  float sum = 0;
  float peak = 0;
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    const float f = __bfloat162float(row.v[i]);
    sum = __fmaf_rn(f, f, sum);
    peak = fmaxf(peak, fabsf(f));
  }
  for (int s = 16; s; s /= 2) {
    sum += __shfl_down_sync(0xffffffffu, sum, s);
    peak = fmaxf(peak, __shfl_down_sync(0xffffffffu, peak, s));
  }
  if (tid % 32 == 0) warps[tid / 32] = make_float2(sum, peak);
  __syncthreads();
  if (tid == 0) {
    float energy = 0;
    float high = 0;
#pragma unroll
    for (int i = 0; i < kThreads / 32; ++i) {
      energy += warps[i].x;
      high = fmaxf(high, warps[i].y);
    }
    stats[blockIdx.x] = make_float2(sqrtf(energy), high);
  }
}

using Tile = Pack[kRows + kCols][kSlice + 1];

__device__ __forceinline__ void Fetch(Tile& tile, const Pack* x,
                                      const Pack* w, int rows, int p) {
  static_assert(kRows == kCols && kDepth % (8 * kSlice) == 0);
  const int lane = threadIdx.x % kSlice;
  const int group = threadIdx.x / kSlice;
#pragma unroll
  for (int i = 0; i < kRows; i += kThreads / kSlice) {
    const int r = i + group;
    const int src = r < rows ? r : 0;
    __pipeline_memcpy_async(&tile[r][lane], x + src * kPacks + p + lane, 16);
    __pipeline_memcpy_async(&tile[kRows + r][lane],
                            w + r * kPacks + p + lane, 16);
  }
  __pipeline_commit();
}

// Four adjacent 8x8 matrices: two groups of rows, then the same
// groups at the next eight K positions. Both operands are K-contiguous.
__device__ __forceinline__ uint4 Fragment(const Tile& tile, int row, int p) {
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

__device__ __forceinline__ void Advance(Tile (&tiles)[2], const Pack* x,
                                        const Pack* w, int rows, int p) {
  const int slot = p / kSlice % 2;
  if (p + kSlice < kPacks)
    Fetch(tiles[slot ^ 1], x, w, rows, p + kSlice);
  else
    __pipeline_commit();
  __pipeline_wait_prior(1);
  __syncthreads();
}

// A tile row has 64 outputs. One queue entry describes at most four of
// them. The low 24 bits hold four column indices, bits 24..29 the input
// row and bits 30..31 the number of valid columns minus one.
constexpr int kGroup = 4;
static_assert(kRows == 64 && kCols == 64 && kThreads >= kRows);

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

// A 32-channel strip is expanded once for all correction threads. Each
// warp stages four packs of eight rows from each operand. An extra quad
// per row keeps adjacent pairs in separate shared-memory banks.
constexpr int kStrip = 4;
struct alignas(16) Quad {
  float v[4];
};
struct Strip {
  Pack next[2][kThreads];
  Quad values[kRows + kCols][2 * kStrip + 1];
};
union Storage {
  Tile mma[2];
  Strip redo;
};
static_assert(kStrip * kRows == kThreads && kPacks % kStrip == 0);
static_assert(sizeof(Storage) == 2 * sizeof(Tile));

__device__ __forceinline__ void ReadStrip(Strip& strip, const Pack* x,
                                          const Pack* w, int rows, int p) {
  const int tid = threadIdx.x;
  const int row = tid / kStrip;
  const int src = row < rows ? row : 0;
  const int k = p + tid % kStrip;
  __pipeline_memcpy_async(&strip.next[0][tid], x + src * kPacks + k, 16);
  __pipeline_memcpy_async(&strip.next[1][tid], w + row * kPacks + k, 16);
  __pipeline_commit();
}

__device__ __forceinline__ void ExpandStrip(Strip& strip) {
  const int tid = threadIdx.x;
  __pipeline_wait_prior(0);
#pragma unroll
  for (int side = 0; side < 2; ++side) {
    const Pack packed = strip.next[side][tid];
    const int row = side * kRows + tid / kStrip;
#pragma unroll
    for (int h = 0; h < 2; ++h) {
      Quad q;
#pragma unroll
      for (int i = 0; i < 4; ++i)
        q.v[i] = __bfloat162float(packed.v[h * 4 + i]);
      strip.values[row][2 * (tid % kStrip) + h] = q;
    }
  }
  __syncthreads();
}

// Each warp handles 16 x 32 outputs. The partial sums stay in registers.
// A launch with trace enabled is used only by the independent probe.
__global__ __launch_bounds__(kThreads, 2) void Project(
    const Pack* x, const Pack* w, const float2* xs, const float2* ws,
    __nv_bfloat16* y, int m, int n, float4* trace) {
  __shared__ Storage storage;
  auto& tiles = storage.mma;
  __shared__ unsigned masks[kRows][2];
  __shared__ unsigned queue[kRows * (kCols / kGroup)];
  __shared__ int count;
  const int tid = threadIdx.x;
  const int lane = tid % 32;
  const int first = blockIdx.y * kRows;
  const int col = blockIdx.x * kCols;
  const int rows = min(kRows, m - first);
  x += first * kPacks;
  w += col * kPacks;
  if (tid == 0) count = 0;
  const int r0 = (tid / 64) * 16;
  const int c0 = (tid / 32 % 2) * 32;
  float d[4][4] = {};
  float peak[4][4] = {};
  Fetch(tiles[0], x, w, rows, 0);
#pragma unroll 1
  for (int p = 0; p < kPacks; p += kSlice) {
    Advance(tiles, x, w, rows, p);
    const Tile& tile = tiles[p / kSlice % 2];
#pragma unroll
    for (int u = 0; u < kSlice; u += 2) {
      const uint4 a = Fragment(tile, r0, u);
#pragma unroll
      for (int j = 0; j < 4; j += 2) {
        const uint4 b = Fragment(tile, kRows + c0 + j * 8, u);
        Mma(d[j], a, b.x, b.z);
        Mma(d[j + 1], a, b.y, b.w);
#pragma unroll
        for (int t = j; t < j + 2; ++t)
#pragma unroll
          for (int i = 0; i < 4; ++i)
            peak[t][i] = fmaxf(peak[t][i], fabsf(d[t][i]));
      }
    }
    __syncthreads();
  }
  // Keep the original norm and single-product guards. Include all 128
  // samples, including the last, even when the final value is small.
  // Padded rows still participate in every collective.
  unsigned selected[2] = {};
#pragma unroll 1
  for (int j = 0; j < 4; ++j) {
#pragma unroll
    for (int i = 0; i < 4; ++i) {
      const int r = r0 + lane / 4 + (i / 2) * 8;
      const int c = c0 + j * 8 + 2 * (lane % 4) + i % 2;
      const float2 input = xs[first + (r < rows ? r : 0)];
      const float2 weight = ws[col + c];
      const float sigma = input.x * (weight.x * (0.5f / sqrtf(float(kDepth))));
      const float spike = input.y * weight.y;
      const float v = d[j][i];
      const float radius =
          0x1p-13f * fmaxf(fmaxf(peak[j][i], spike), 0.5f * sigma);
      const auto lo = __float2bfloat16_rn(__fsub_rd(v, radius));
      const auto hi = __float2bfloat16_rn(__fadd_ru(v, radius));
      const bool redo = r < rows &&
          (!isfinite(v) || !isfinite(sigma) || !isfinite(spike) ||
           !isfinite(radius) || radius == 0 ||
           __bfloat16_as_ushort(lo) != __bfloat16_as_ushort(hi));
      if (redo) selected[i / 2] |= 1u << (c % 32);
      if (r < rows) {
        const int dst = (first + r) * n + col + c;
        if (!redo) y[dst] = lo;
        if (trace)
          trace[dst] = make_float4(v, peak[j][i], radius, redo ? 1.f : 0.f);
      }
    }
  }
  // Each four-lane group owns half of each of two rows. A single lane
  // publishes each half, including empty masks for the padded rows.
#pragma unroll
  for (int i = 0; i < 2; ++i) {
    unsigned bits = selected[i];
    bits |= __shfl_xor_sync(0xffffffffu, bits, 1);
    bits |= __shfl_xor_sync(0xffffffffu, bits, 2);
    if (lane % 4 == 0) masks[r0 + lane / 4 + 8 * i][c0 / 32] = bits;
  }
  __syncthreads();
  if (tid < rows) {
    const unsigned long long upper = masks[tid][1];
    AppendRow(queue, &count, tid, masks[tid][0] | (upper << 32));
  }
  __syncthreads();
  for (int batch = 0; batch < count; batch += kThreads) {
    const bool active = batch + tid < count;
    const unsigned entry = active ? queue[batch + tid] : 0;
    const int r = (entry >> 24) & 63;
    const int size = (entry >> 30) + 1;
    int c[kGroup];
    float acc[kGroup] = {};
#pragma unroll
    for (int i = 0; i < kGroup; ++i) c[i] = (entry >> (6 * i)) & 63;
    // The MMA loop drained its copies and all warps joined before queue
    // construction. The same storage now belongs to the ordered pass.
    Strip& strip = storage.redo;
    ReadStrip(strip, x, w, rows, 0);
#pragma unroll 1
    for (int p = 0; p < kPacks; p += kStrip) {
      ExpandStrip(strip);
      if (p + kStrip < kPacks)
        ReadStrip(strip, x, w, rows, p + kStrip);
      if (active) {
#pragma unroll 2
        for (int u = 0; u < 2 * kStrip; ++u) {
          const Quad a = strip.values[r][u];
#pragma unroll
          for (int i = 0; i < kGroup; ++i) {
            const Quad b = strip.values[kRows + c[i]][u];
#pragma unroll
            for (int v = 0; v < 4; ++v)
              acc[i] = __fmaf_rn(a.v[v], b.v[v], acc[i]);
          }
        }
      }
      // Readers must retire before any lane overwrites the expanded strip.
      __syncthreads();
    }
#pragma unroll
    for (int i = 0; i < kGroup; ++i)
      if (active && i < size)
        y[(first + r) * n + col + c[i]] = __float2bfloat16_rn(acc[i]);
  }
}
}  // namespace q4t::model::prefix_peak

namespace q4t::model {

bool StudyPrefixPeak(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                     int n, void* scratch, size_t bytes, cudaStream_t stream,
                     float4* trace) {
  using namespace prefix_peak;
  if (!x || !w || !y || !scratch || m < 2 || m > 8192 ||
      (n != 8192 && n != 4096 && n != 1024) ||
      (reinterpret_cast<uintptr_t>(scratch) & 15u) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) &
       15u) ||
      bytes < (m + n) * sizeof(float2))
    return false;
  static const bool announced = [] {
    std::fprintf(stderr,
                 "[study] prefix_peak=1 k=2048 sample=16 tile=64 group=4 "
                 "expand=32\n");
    return true;
  }();
  (void)announced;
  auto* ws = static_cast<float2*>(scratch);
  auto* xs = ws + n;
  const auto* weights = reinterpret_cast<const Pack*>(w);
  const auto* inputs = reinterpret_cast<const Pack*>(x);
  Measure<<<n, kThreads, 0, stream>>>(weights, ws);
  if (cudaGetLastError() != cudaSuccess) return false;
  Measure<<<m, kThreads, 0, stream>>>(inputs, xs);
  if (cudaGetLastError() != cudaSuccess) return false;
  const dim3 grid(n / kCols, (m + kRows - 1) / kRows);
  Project<<<grid, kThreads, 0, stream>>>(
      inputs, weights, xs, ws, reinterpret_cast<__nv_bfloat16*>(y), m, n,
      trace);
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model
