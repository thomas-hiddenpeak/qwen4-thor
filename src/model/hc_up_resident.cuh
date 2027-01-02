// Isolated 35B prefill experiment. Keep both BF16 operands resident until
// all coordinates selected by the empirical screen have been recomputed.
#pragma once

#include "gdn_pair_screen.cuh"
#include "q4t/model/ordered_projection.h"

namespace q4t::model::hc_up {

using gdn_pair::Pack;
constexpr int kDepth = 256;
constexpr int kWidth = 8192;
constexpr int kRows = 64;
constexpr int kCols = 128;
constexpr int kThreads = 512;
constexpr int kPacks = kDepth / 8;
constexpr int kElements = (kRows + kCols) * kPacks;
constexpr int kBytes = kElements * sizeof(Pack);
static_assert(kBytes == 98304 && kPacks == 32);

__global__ void Norms(const Pack* x, const Pack* w, float* norms) {
  const int r = blockIdx.x;
  const Pack* base = r < kWidth ? w + r * kPacks : x + (r - kWidth) * kPacks;
  const Pack data = base[threadIdx.x];
  float sum = 0;
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    const float f = __bfloat162float(data.v[i]);
    sum = __fmaf_rn(f, f, sum);
  }
  for (int d = 16; d; d /= 2)
    sum += __shfl_down_sync(0xffffffffu, sum, d);
  if (threadIdx.x == 0) norms[r] = sqrtf(sum);
}

// A pack is 16 bytes. XOR the low three pack bits to give eight
// consecutive rows different banks without padding the 96 KiB tile.
__device__ __forceinline__ int Offset(int row, int pack) {
  return row * kPacks + (pack ^ (row & 7));
}

__device__ __forceinline__ uint4 Load(const Pack* tile, int row, int p) {
  const int lane = threadIdx.x % 32;
  const unsigned addr = __cvta_generic_to_shared(
      tile + Offset(row + lane % 16, p + lane / 16));
  uint4 v;
  asm volatile("ldmatrix.sync.aligned.m8n8.x4.shared.b16 {%0,%1,%2,%3}, [%4];"
               : "=r"(v.x), "=r"(v.y), "=r"(v.z), "=r"(v.w)
               : "r"(addr)
               : "memory");
  return v;
}

// Place the four branches for 32 adjacent channels in the same CTA.
// Compact the last tile so that even the spill path fits in m * kWidth.
__device__ __forceinline__ int BranchColumn(int c) {
  return c / 32 * 2048 + c % 32;
}

__device__ __forceinline__ int TilePair(int row, int c, int rows) {
  return (c / 32 * rows + row) * 16 + c % 32 / 2;
}

using Provisional = __nv_bfloat162[2][4];

__device__ __forceinline__ void StoreTile(__nv_bfloat162* tile, int rows,
                                          int r0, int c0, int lane,
                                          const Provisional& values) {
#pragma unroll
  for (int h = 0; h < 2; ++h) {
    const int row = r0 + lane / 4 + 8 * h;
    if (row >= rows) continue;
#pragma unroll
    for (int j = 0; j < 4; ++j)
      tile[TilePair(row, c0, rows) + 4 * j + lane % 4] = values[h][j];
  }
}

__device__ __forceinline__ void MixTile(const __nv_bfloat162* tile, int rows,
                                        int start, int col,
                                        const __nv_bfloat162* normed,
                                        __nv_bfloat162* mixed) {
  for (int i = threadIdx.x; i < rows * 16; i += kThreads) {
    const int row = start + i / 16;
    const int channel = col / 2 + i % 16;
    float2 sum = make_float2(0.f, 0.f);
#pragma unroll
    for (int b = 0; b < 4; ++b) {
      const float2 u = __bfloat1622float2(tile[b * rows * 16 + i]);
      const float2 h =
          __bfloat1622float2(normed[row * 4096 + b * 1024 + channel]);
      const float2 g = make_float2(1.f / (1.f + expf(-u.x)),
                                   1.f / (1.f + expf(-u.y)));
      sum = __fadd2_rn(sum, __fmul2_rn(g, h));
    }
    mixed[row * 1024 + channel] =
        __floats2bfloat162_rn(sum.x / 4, sum.y / 4);
  }
}

template <bool Trace, bool Mix = false>
__global__ __launch_bounds__(kThreads) void Up(
    const Pack* x, const Pack* w, __nv_bfloat16* y, const float* norms,
    int m, float4* trace, const __nv_bfloat162* normed,
    __nv_bfloat162* mixed) {
  extern __shared__ Pack resident[];
  __shared__ unsigned short queue[kThreads];
  __shared__ int count;
  const int tid = threadIdx.x;
  const int start = blockIdx.y * kRows;
  const int col = blockIdx.x * (Mix ? 32 : kCols);
  const int rows = min(kRows, m - start);
  if (!tid) count = 0;
#pragma unroll
  for (int i = tid; i < kElements; i += kThreads) {
    const int r = i / kPacks;
    const int p = i % kPacks;
    const int wc = Mix ? BranchColumn(r - kRows) : r - kRows;
    const Pack* src = r < kRows ? x + (start + (r < rows ? r : 0)) * kPacks
                                : w + (col + wc) * kPacks;
    __pipeline_memcpy_async(resident + Offset(r, p), src + p, sizeof(Pack));
  }
  __pipeline_commit();
  __pipeline_wait_prior(0);
  __syncthreads();

  // Sixteen warps, each responsible for a 16 by 32 rectangle.
  const int lane = tid % 32;
  const int r0 = tid / 128 * 16;
  const int c0 = tid / 32 % 4 * 32;
  float d[4][4] = {};
  float area[4][4] = {};
#pragma unroll 4
  for (int p = 0; p < kPacks; p += 2) {
    const uint4 a = Load(resident, r0, p);
#pragma unroll
    for (int j = 0; j < 4; j += 2) {
      const uint4 b = Load(resident, kRows + c0 + j * 8, p);
      gdn_pair::Mma(d[j], a, b.x, b.z);
      gdn_pair::Mma(d[j + 1], a, b.y, b.w);
#pragma unroll
      for (int t = j; t < j + 2; ++t)
#pragma unroll
        for (int i = 0; i < 4; ++i) area[t][i] += fabsf(d[t][i]);
    }
  }
  unsigned mask = 0;
  Provisional values;
#pragma unroll
  for (int h = 0; h < 2; ++h) {
    const int row = r0 + lane / 4 + 8 * h;
    if (row >= rows) continue;
    const float norm = norms[kWidth + start + row];
#pragma unroll
    for (int j = 0; j < 4; ++j) {
      const int c = col + (Mix ? BranchColumn(c0) : c0) + 8 * j +
                    2 * (lane % 4);
      const int dst = (start + row) * kWidth + c;
      __nv_bfloat16 pair[2];
#pragma unroll
      for (int half = 0; half < 2; ++half) {
        const int i = 2 * h + half;
        const float v = d[j][i];
        const float scale = __fmul_rn(norm, norms[c + half]);
        const float radius = __fmul_rn(1.25f * 0x1p-20f,
                                       __fadd_rn(area[j][i], 0.5f * scale));
        const auto lo = __float2bfloat16_rn(__fsub_rd(v, radius));
        const auto hi = __float2bfloat16_rn(__fadd_ru(v, radius));
        const bool redo = !isfinite(v) || !isfinite(scale) ||
                          !isfinite(radius) || radius < 0x1p-126f ||
                          __bfloat16_as_ushort(lo) != __bfloat16_as_ushort(hi);
        mask |= unsigned(redo) << (j * 4 + i);
        pair[half] = lo;
        if constexpr (Trace)
          trace[dst + half] = make_float4(v, area[j][i], radius, redo ? 1 : 0);
      }
      const auto result = __halves2bfloat162(pair[0], pair[1]);
      if constexpr (Mix)
        values[h][j] = result;
      else
        *reinterpret_cast<__nv_bfloat162*>(y + dst) = result;
    }
  }

  // Reserve once per producer. Keep unsent bits through every refill.
  // The first barrier also orders the provisional stores before correction.
  int next = mask ? atomicAdd(&count, __popc(mask)) : 0;
  __syncthreads();
  // Keep one patch per worker in registers until all operand reads finish.
  // A CTA needing refills uses its own region of the old output instead.
  const bool local = count <= kThreads;
  auto* tile = reinterpret_cast<__nv_bfloat162*>(resident);
  int patch_index = -1;
  __nv_bfloat16 patch;
  if constexpr (Mix) {
    if (!local) {
      tile = reinterpret_cast<__nv_bfloat162*>(
          y + start * kWidth + blockIdx.x * rows * kCols);
      StoreTile(tile, rows, r0, c0, lane, values);
    }
  }
  for (int base = 0; base < count; base += kThreads) {
    while (mask && next < base + kThreads) {
      const int bit = __ffs(mask) - 1;
      mask &= mask - 1;
      const int row = r0 + lane / 4 + 8 * (bit / 2 % 2);
      const int c = c0 + 8 * (bit / 4) + 2 * (lane % 4) + bit % 2;
      queue[next++ - base] = row * kCols + c;
    }
    __syncthreads();
    if (base + tid < count) {
      const unsigned coord = queue[tid];
      const int row = coord / kCols;
      const int c = coord % kCols;
      float acc = 0;
#pragma unroll 8
      for (int p = 0; p < kPacks; ++p) {
        const Pack a = resident[Offset(row, p)];
        const Pack b = resident[Offset(kRows + c, p)];
#pragma unroll
        for (int i = 0; i < 8; ++i)
          acc = __fmaf_rn(__bfloat162float(a.v[i]), __bfloat162float(b.v[i]),
                          acc);
      }
      const auto fixed = __float2bfloat16_rn(acc);
      if constexpr (Mix) {
        const int idx = 2 * TilePair(row, c, rows) + c % 2;
        if (local) {
          patch_index = idx;
          patch = fixed;
        } else {
          reinterpret_cast<__nv_bfloat16*>(tile)[idx] = fixed;
        }
      } else {
        y[(start + row) * kWidth + col + c] = fixed;
      }
    }
    __syncthreads();
  }
  if constexpr (Mix) {
    if (local) {
      StoreTile(tile, rows, r0, c0, lane, values);
      __syncthreads();
      if (patch_index >= 0)
        reinterpret_cast<__nv_bfloat16*>(tile)[patch_index] = patch;
      __syncthreads();
    }
    MixTile(tile, rows, start, col, normed, mixed);
  }
}

inline bool Run(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                void* scratch, size_t bytes, cudaStream_t stream,
                float4* trace = nullptr, const uint16_t* normed = nullptr,
                uint16_t* mixed = nullptr) {
  if (m < 128 || m > 8192 || !x || !w || !y || !scratch ||
      (bool(normed) != bool(mixed)) || (trace && mixed) ||
      bytes < (kWidth + m) * sizeof(float) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w) |
        reinterpret_cast<uintptr_t>(trace)) & 15) ||
      ((reinterpret_cast<uintptr_t>(y) | reinterpret_cast<uintptr_t>(scratch) |
        reinterpret_cast<uintptr_t>(normed) |
        reinterpret_cast<uintptr_t>(mixed)) & 3))
    return false;
  auto* norms = static_cast<float*>(scratch);
  const auto* inputs = reinterpret_cast<const Pack*>(x);
  const auto* weights = reinterpret_cast<const Pack*>(w);
  auto* out = reinterpret_cast<__nv_bfloat16*>(y);
  auto kernel = mixed ? Up<false, true> : (trace ? Up<true> : Up<false>);
  if (cudaFuncSetAttribute(kernel,
                           cudaFuncAttributeMaxDynamicSharedMemorySize,
                           kBytes) != cudaSuccess)
    return false;
  Norms<<<kWidth + m, 32, 0, stream>>>(inputs, weights, norms);
  if (cudaGetLastError() != cudaSuccess) return false;
  const dim3 grid(kWidth / kCols, (m + kRows - 1) / kRows);
  kernel<<<grid, kThreads, kBytes, stream>>>(
      inputs, weights, out, norms, m, trace,
      reinterpret_cast<const __nv_bfloat162*>(normed),
      reinterpret_cast<__nv_bfloat162*>(mixed));
  return cudaGetLastError() == cudaSuccess;
}

__global__ void Compare(uint16_t* trial, const uint16_t* expected,
                        unsigned* counts) {
  const int i = blockIdx.x * blockDim.x + threadIdx.x;
  const uint16_t a = trial[i], b = expected[i];
  if (a != b) atomicAdd(counts, 1u);
  if ((a & 0x7f80u) == 0x7f80u || (b & 0x7f80u) == 0x7f80u)
    atomicAdd(counts + 1, 1u);
  trial[i] = b;
}

// Check mode returns the original value downstream. Use disjoint chunks
// of the existing GEMM scratch after the norms have been consumed.
inline bool Check(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                  void* scratch, size_t bytes, cudaStream_t stream) {
  constexpr int kChunk = 1024;
  constexpr size_t kTemp = size_t{kChunk} * kWidth * sizeof(uint16_t);
  if (bytes < kTemp + 2 * sizeof(unsigned) ||
      !Run(x, w, y, m, scratch, bytes, stream))
    return false;
  auto* expected = static_cast<uint16_t*>(scratch);
  auto* counts = reinterpret_cast<unsigned*>(expected + kChunk * kWidth);
  unsigned host[2]{};
  if (cudaMemsetAsync(counts, 0, sizeof(host), stream) != cudaSuccess)
    return false;
  for (int row = 0; row < m; row += kChunk) {
    const int rows = m - row < kChunk ? m - row : kChunk;
    if (!OrderedProjection(x + row * kDepth, w, expected, rows, kWidth, kDepth,
                           stream))
      return false;
    Compare<<<rows * kWidth / 256, 256, 0, stream>>>(y + row * kWidth,
                                                     expected, counts);
    if (cudaGetLastError() != cudaSuccess) return false;
  }
  if (cudaMemcpyAsync(host, counts, sizeof(host), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return false;
  std::fprintf(stderr, "[hc-up-check] rows=%d diff=%u nonfinite=%u\n", m,
               host[0], host[1]);
  return host[0] == 0 && host[1] == 0;
}

}  // namespace q4t::model::hc_up
