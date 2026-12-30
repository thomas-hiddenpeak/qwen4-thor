#include "q4t/model/ordered_projection.h"

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <cstdint>

namespace q4t::model {
namespace {

struct alignas(16) Pack {
  __nv_bfloat16 value[8];
};
static_assert(sizeof(Pack) == 16);

// Reuse both operands across a block of independent dot products. Only the
// output dimensions are parallel; each accumulator still visits K in order.
constexpr int kSide = 128;
constexpr int kDepth = 32;
constexpr int kThreads = 256;
constexpr int kPerThread = kSide / 16;
static_assert(kThreads == 16 * 16 && kDepth == 4 * 8);

struct alignas(16) Quad {
  float value[4];
};
using SharedTile = Quad[kDepth][kSide / 4];
static_assert(kSide == 128 && sizeof(SharedTile) == 16384);

// Four lanes stage different K groups for the same row. Give each group
// its own eight banks without breaking the alignment of a four-row read.
__device__ __forceinline__ int QuadIndex(int quad, int group) {
  return quad ^ (group * 2);
}

// Each lane owns two groups of four adjacent rows or columns.
__device__ __forceinline__ int OutputOffset(int lane, int index) {
  return 4 * lane + (index % 4) + (index / 4) * (kSide / 2);
}

__device__ __forceinline__ void Stage(const Pack* matrix, int packs,
                                       int rows, SharedTile& tile) {
  // Four adjacent lanes read 32 consecutive BF16 values from one row.
#pragma unroll
  for (int index = threadIdx.x; index < kSide * 4; index += kThreads) {
    const int row = index / 4;
    const int group = index % 4;
    const int quad = QuadIndex(row / 4, group);
    Pack v{};
    if (row < rows) v = matrix[static_cast<size_t>(row) * packs + group];
#pragma unroll
    for (int i = 0; i < 8; ++i)
      tile[group * 8 + i][quad].value[row % 4] = __bfloat162float(v.value[i]);
  }
}

__global__ __launch_bounds__(kThreads, 2) void ProjectTile(
    const Pack* __restrict__ x, const Pack* __restrict__ w,
    __nv_bfloat16* __restrict__ out, int m, int n, int packs) {
  __shared__ SharedTile xs;
  __shared__ SharedTile ws;
  const int row = blockIdx.x * kSide;
  const int col = blockIdx.y * kSide;
  const int tx = threadIdx.x % 16;
  const int ty = threadIdx.x / 16;
  float accum[kPerThread][kPerThread] = {};
  x += static_cast<size_t>(row) * packs;
  w += static_cast<size_t>(col) * packs;
  for (int base = 0; base < packs; base += kDepth / 8) {
    Stage(x + base, packs, m - row, xs);
    Stage(w + base, packs, kSide, ws);
    __syncthreads();
#pragma unroll 4
    for (int p = 0; p < kDepth; ++p) {
      Quad a[2], b[2];
#pragma unroll
      for (int i = 0; i < 2; ++i) {
        a[i] = xs[p][QuadIndex(ty + i * 16, p / 8)];
        b[i] = ws[p][QuadIndex(tx + i * 16, p / 8)];
      }
#pragma unroll
      for (int i = 0; i < kPerThread; ++i) {
#pragma unroll
        for (int j = 0; j < kPerThread; ++j)
          accum[i][j] = __fmaf_rn(a[i / 4].value[i % 4],
                                  b[j / 4].value[j % 4], accum[i][j]);
      }
    }
    __syncthreads();
  }
#pragma unroll
  for (int i = 0; i < kPerThread; ++i) {
    const int r = row + OutputOffset(ty, i);
    if (r >= m) continue;
#pragma unroll
    for (int j = 0; j < kPerThread; ++j) {
      out[static_cast<size_t>(r) * n + col + OutputOffset(tx, j)] =
          __float2bfloat16_rn(accum[i][j]);
    }
  }
}

// Each 35B HC down or injection output spans 8192 channels. Load contiguous
// intervals cooperatively, without reducing partial sums across lanes.
constexpr int kHcPacks = 8192 / 8;
constexpr int kTile = 128;
constexpr int kColumns = 4;
static_assert(kHcPacks % kTile == 0);

template <int Columns, bool Paired = false>
__global__ void ProjectHcRow(const Pack* __restrict__ x,
                             const Pack* __restrict__ w,
                             __nv_bfloat16* __restrict__ out,
                             const Pack* inject_w,
                             __nv_bfloat16* inject) {
  static_assert(!Paired || Columns == 256);
  x += static_cast<size_t>(blockIdx.y) * kHcPacks;
  out += static_cast<size_t>(blockIdx.y) * Columns;
  int first = blockIdx.x * kColumns;
  if constexpr (Paired) {
    // The extra CTA reads the same row and writes four disjoint results.
    if (first == Columns) {
      w = inject_w;
      out = inject;
      first = 0;
    }
  }
  // Pad each row by one vector so the four readers use distinct banks.
  __shared__ Pack tile[kColumns + 1][kTile + 1];
  const int tid = threadIdx.x;
  float acc = 0;
  for (int base = 0; base < kHcPacks; base += kTile) {
    tile[0][tid] = x[base + tid];
#pragma unroll
    for (int i = 0; i < kColumns; ++i)
      tile[i + 1][tid] = w[(first + i) * kHcPacks + base + tid];
    __syncthreads();
    if (tid < kColumns) {
#pragma unroll 8
      for (int j = 0; j < kTile; ++j) {
        const Pack inputs = tile[0][j];
        const Pack weights = tile[tid + 1][j];
#pragma unroll
        for (int k = 0; k < 8; ++k)
          acc = __fmaf_rn(__bfloat162float(inputs.value[k]),
                          __bfloat162float(weights.value[k]), acc);
      }
    }
    __syncthreads();
  }
  if (tid < kColumns) out[first + tid] = __float2bfloat16_rn(acc);
}

// Narrow projections leave too few warps to hide a serial walk through K.
// Stage each weight vector once for four independent, ordered output rows.
template <int Packs, bool Paired = false>
__global__ void ProjectFourNarrow(const Pack* __restrict__ x,
                                  const Pack* __restrict__ w,
                                  __nv_bfloat16* __restrict__ out, int n,
                                  const Pack* inject_w,
                                  __nv_bfloat16* inject) {
  static_assert(Packs % kTile == 0);
  static_assert(!Paired || Packs == kHcPacks);
  int first = blockIdx.x * kColumns;
  if constexpr (Paired) {
    // The last CTA writes the separate [4,4] raw injection matrix.
    if (first == n) {
      w = inject_w;
      out = inject;
      first = 0;
      n = 4;
    }
  }
  __shared__ Pack tile[4 + kColumns][kTile + 1];
  const int tid = threadIdx.x;
  const int row = tid / kColumns;
  const int col = tid % kColumns;
  const bool active = row < 4 && first + col < n;
  float acc = 0;
  for (int base = 0; base < Packs; base += kTile) {
#pragma unroll
    for (int i = 0; i < 4; ++i)
      tile[i][tid] = x[i * Packs + base + tid];
#pragma unroll
    for (int i = 0; i < kColumns; ++i)
      if (first + i < n)
        tile[4 + i][tid] = w[(first + i) * Packs + base + tid];
    __syncthreads();
    if (active) {
#pragma unroll 8
      for (int j = 0; j < kTile; ++j) {
        const Pack inputs = tile[row][j];
        const Pack weights = tile[4 + col][j];
#pragma unroll
        for (int k = 0; k < 8; ++k)
          acc = __fmaf_rn(__bfloat162float(inputs.value[k]),
                          __bfloat162float(weights.value[k]), acc);
      }
    }
    __syncthreads();
  }
  if (active) out[row * n + first + col] = __float2bfloat16_rn(acc);
}

// Issue consecutive 128-byte spans ahead of the dependent FP32 chain.
// A lane owns a complete output, including the final rounding.
constexpr int kBurst = 8;

__global__ void ProjectRow(const Pack* __restrict__ x,
                           const Pack* __restrict__ w,
                           __nv_bfloat16* __restrict__ out, int packs) {
  const int col = blockIdx.x * 32 + threadIdx.x;
  w += static_cast<size_t>(col) * packs;
  float acc = 0;
  for (int i = 0; i < packs; i += kBurst) {
    Pack a[kBurst], b[kBurst];
#pragma unroll
    for (int p = 0; p < kBurst; ++p) {
      b[p] = w[i + p];
      a[p] = x[i + p];
    }
#pragma unroll
    for (int p = 0; p < kBurst; ++p) {
#pragma unroll
      for (int j = 0; j < 8; ++j)
        acc = __fmaf_rn(__bfloat162float(a[p].value[j]),
                        __bfloat162float(b[p].value[j]), acc);
    }
  }
  out[col] = __float2bfloat16_rn(acc);
}

// One warp owns 32 output channels. Eight lanes fetch each contiguous
// 128-byte range, then the output owner reads it in channel order. Pad by
// one vector for the transposed shared read. Only complete bursts enter.
using RowTile = Pack[32][kBurst + 1];

__device__ __forceinline__ void FetchRows(RowTile& tile, const Pack* w,
                                          int packs) {
  static_assert(kBurst == 8);
  const int group = threadIdx.x / kBurst;
  const int lane = threadIdx.x % kBurst;
#pragma unroll
  for (int r = group; r < 32; r += 4) {
    __pipeline_memcpy_async(&tile[r][lane],
                            w + static_cast<size_t>(r) * packs + lane, 16);
  }
  __pipeline_commit();
}

template <bool Routed>
__global__ void ProjectWide(const Pack* __restrict__ x,
                            const Pack* __restrict__ w,
                            __nv_bfloat16* __restrict__ out, int packs,
                            const int32_t* __restrict__ ids) {
  __shared__ RowTile buffers[2];
  if constexpr (Routed) {
    const int slot = blockIdx.y;
    const int n = gridDim.x * 32;
    w += static_cast<size_t>(ids[slot]) * n * packs;
    if (packs == 512 / 8) x += slot * packs;
    out += slot * n;
  }
  w += static_cast<size_t>(blockIdx.x) * 32 * packs;
  FetchRows(buffers[0], w, packs);
  float acc = 0;
  for (int i = 0; i < packs; i += kBurst) {
    const int slot = (i / kBurst) & 1;
    if (i + kBurst < packs) {
      FetchRows(buffers[slot ^ 1], w + i + kBurst, packs);
    } else {
      // Match the lookahead group so wait_prior(1) drains the last tile.
      __pipeline_commit();
    }
    Pack a[kBurst];
#pragma unroll
    for (int p = 0; p < kBurst; ++p) a[p] = x[i + p];
    __pipeline_wait_prior(1);
    __syncwarp();
#pragma unroll
    for (int p = 0; p < kBurst; ++p) {
      const Pack b = buffers[slot][threadIdx.x][p];
#pragma unroll
      for (int j = 0; j < 8; ++j)
        acc = __fmaf_rn(__bfloat162float(a[p].value[j]),
                        __bfloat162float(b.value[j]), acc);
    }
    __syncwarp();
  }
  out[blockIdx.x * 32 + threadIdx.x] = __float2bfloat16_rn(acc);
}

// Four independent FP32 chains per output lane. Fetch the 4x64 input tile
// with the weight tile, one 16-byte vector per lane. The warp broadcasts
// each input row and reuses each weight across all four rows.
struct VerifyTile {
  RowTile w;
  Pack x[4][kBurst];
};

__device__ __forceinline__ void FetchVerify(VerifyTile& tile, const Pack* x,
                                           const Pack* w, int packs) {
  const int row = threadIdx.x / kBurst;
  const int col = threadIdx.x % kBurst;
  __pipeline_memcpy_async(&tile.x[row][col], x + row * packs + col, 16);
  FetchRows(tile.w, w, packs);
}

__global__ void ProjectFour(const Pack* __restrict__ x,
                            const Pack* __restrict__ w,
                            __nv_bfloat16* __restrict__ out, int n, int packs) {
  __shared__ VerifyTile buffers[2];
  w += static_cast<size_t>(blockIdx.x) * 32 * packs;
  FetchVerify(buffers[0], x, w, packs);
  float acc[4] = {};
  for (int i = 0; i < packs; i += kBurst) {
    const int slot = (i / kBurst) & 1;
    const int next = i + kBurst;
    if (next < packs) {
      FetchVerify(buffers[slot ^ 1], x + next, w + next, packs);
    } else {
      __pipeline_commit();
    }
    __pipeline_wait_prior(1);
    __syncwarp();
#pragma unroll 2
    for (int p = 0; p < kBurst; ++p) {
      const Pack b = buffers[slot].w[threadIdx.x][p];
#pragma unroll
      for (int r = 0; r < 4; ++r) {
        const Pack a = buffers[slot].x[r][p];
#pragma unroll
        for (int j = 0; j < 8; ++j)
          acc[r] = __fmaf_rn(__bfloat162float(a.value[j]),
                             __bfloat162float(b.value[j]), acc[r]);
      }
    }
    __syncwarp();
  }
#pragma unroll
  for (int r = 0; r < 4; ++r)
    out[r * n + blockIdx.x * 32 + threadIdx.x] = __float2bfloat16_rn(acc[r]);
}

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

bool OrderedDraftExperts(const uint16_t* x, const uint16_t* w,
                         const int32_t* ids, uint16_t* y, bool down,
                         cudaStream_t stream) {
  if (!x || !w || !y || !ids ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) & 15u))
    return false;
  const dim3 grid((down ? 2048 : 1024) / 32, 8);
  ProjectWide<true><<<grid, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const Pack*>(w),
      reinterpret_cast<__nv_bfloat16*>(y), (down ? 512 : 2048) / 8, ids);
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedProjection(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                       int n, int k, cudaStream_t stream) {
  if (!x || !w || !y || m <= 0 || n <= 0 || n > 8192 || k <= 0 || k % 8 ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) & 15u))
    return false;
  const int tiles = (n + 31) / 32;
  const auto* input = reinterpret_cast<const Pack*>(x);
  const auto* weight = reinterpret_cast<const Pack*>(w);
  auto* output = reinterpret_cast<__nv_bfloat16*>(y);
  if (m >= kSide && n >= 256 && n % kSide == 0 && k % kDepth == 0) {
    const dim3 grid((m - 1) / kSide + 1, n / kSide);
    ProjectTile<<<grid, kThreads, 0, stream>>>(input, weight, output, m, n,
                                              k / 8);
  } else if (m == 4 && k == 2048 && n < 1024) {
    const int blocks = (n + kColumns - 1) / kColumns;
    ProjectFourNarrow<2048 / 8><<<blocks, kTile, 0, stream>>>(
        input, weight, output, n, nullptr, nullptr);
  } else if (m == 4 && k == 8192 && (n == 4 || n == 256)) {
    ProjectFourNarrow<kHcPacks><<<n / kColumns, kTile, 0, stream>>>(
        input, weight, output, n, nullptr, nullptr);
  } else if (k == 8192 && n == 4 && m <= 65535) {
    ProjectHcRow<4><<<dim3(1, m), kTile, 0, stream>>>(input, weight, output,
                                                       nullptr, nullptr);
  } else if (m == 1 && k == 8192 && n == 256) {
    ProjectHcRow<256><<<dim3(n / kColumns, m), kTile, 0, stream>>>(
        input, weight, output, nullptr, nullptr);
  } else if (m == 4 && n >= 1024 && n % 32 == 0 &&
             (k == 2048 || k == 4096)) {
    ProjectFour<<<tiles, 32, 0, stream>>>(input, weight, output, n, k / 8);
  } else if (m == 1 && n >= 2048 && n % 32 == 0 &&
             (k == 2048 || k == 4096)) {
    ProjectWide<false><<<tiles, 32, 0, stream>>>(input, weight, output, k / 8,
                                                nullptr);
  } else if (m == 1 && n % 32 == 0 && k % (8 * kBurst) == 0) {
    ProjectRow<<<tiles, 32, 0, stream>>>(input, weight, output, k / 8);
  } else if (m == 1) {
    Project<1><<<tiles, 32, 0, stream>>>(input, weight, output, m, n, k / 8);
  } else {
    const int64_t blocks = ((int64_t{m} + 3) / 4) * tiles;
    if (blocks > INT32_MAX) return false;
    Project<4><<<static_cast<int>(blocks), 32, 0, stream>>>(
        input, weight, output, m, n, k / 8);
  }
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedHcPair(const uint16_t* x, const uint16_t* down_weight,
                   const uint16_t* inject_weight, uint16_t* down,
                   uint16_t* inject, cudaStream_t stream, int rows) {
  if ((rows != 1 && rows != 4) || !x || !down_weight || !inject_weight ||
      !down || !inject ||
      ((reinterpret_cast<uintptr_t>(x) |
        reinterpret_cast<uintptr_t>(down_weight) |
        reinterpret_cast<uintptr_t>(inject_weight)) & 15u))
    return false;
  const auto* input = reinterpret_cast<const Pack*>(x);
  const auto* weight = reinterpret_cast<const Pack*>(down_weight);
  auto* output = reinterpret_cast<__nv_bfloat16*>(down);
  const auto* gate = reinterpret_cast<const Pack*>(inject_weight);
  auto* raw = reinterpret_cast<__nv_bfloat16*>(inject);
  constexpr int blocks = 256 / kColumns + 1;
  if (rows == 4) {
    ProjectFourNarrow<kHcPacks, true><<<blocks, kTile, 0, stream>>>(
        input, weight, output, 256, gate, raw);
  } else {
    ProjectHcRow<256, true><<<blocks, kTile, 0, stream>>>(input, weight, output,
                                                          gate, raw);
  }
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model
