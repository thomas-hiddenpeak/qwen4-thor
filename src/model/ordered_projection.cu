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

// Each thread reads two aligned vectors per operand. Keep the next slice
// packed in registers while the block consumes the current shared tile.
constexpr int kRowsPerLoad = kThreads / 4;
static_assert(kSide == 2 * kRowsPerLoad);

struct Slice {
  Pack first;
  Pack second;
};

__device__ __forceinline__ Slice Fetch(const Pack* matrix, int packs,
                                       int rows) {
  const int row = threadIdx.x / 4;
  const int lane = threadIdx.x % 4;
  Slice slice{};
  if (row < rows)
    slice.first = matrix[static_cast<size_t>(row) * packs + lane];
  if (row + kRowsPerLoad < rows) {
    slice.second =
        matrix[static_cast<size_t>(row + kRowsPerLoad) * packs + lane];
  }
  return slice;
}

__device__ __forceinline__ void Stage(const Slice& slice,
                                       float (&tile)[kDepth][kSide + 1]) {
  const int row = threadIdx.x / 4;
  const int base = (threadIdx.x % 4) * 8;
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    tile[base + i][row] = __bfloat162float(slice.first.value[i]);
    tile[base + i][row + kRowsPerLoad] =
        __bfloat162float(slice.second.value[i]);
  }
}

__global__ __launch_bounds__(kThreads, 2) void ProjectTile(
    const Pack* __restrict__ x, const Pack* __restrict__ w,
    __nv_bfloat16* __restrict__ out, int m, int n, int packs) {
  __shared__ float xs[kDepth][kSide + 1];
  __shared__ float ws[kDepth][kSide + 1];
  const int row = blockIdx.x * kSide;
  const int col = blockIdx.y * kSide;
  const int tx = threadIdx.x % 16;
  const int ty = threadIdx.x / 16;
  float accum[kPerThread][kPerThread] = {};
  x += static_cast<size_t>(row) * packs;
  w += static_cast<size_t>(col) * packs;
  Slice inputs = Fetch(x, packs, m - row);
  Slice weights = Fetch(w, packs, kSide);
  for (int base = 0; base < packs; base += kDepth / 8) {
    Stage(inputs, xs);
    Stage(weights, ws);
    __syncthreads();
    const int next = base + kDepth / 8;
    if (next < packs) {
      inputs = Fetch(x + next, packs, m - row);
      weights = Fetch(w + next, packs, kSide);
    }
#pragma unroll 2
    for (int p = 0; p < kDepth; ++p) {
      float a[kPerThread], b[kPerThread];
#pragma unroll
      for (int i = 0; i < kPerThread; ++i) {
        a[i] = xs[p][ty + i * 16];
        b[i] = ws[p][tx + i * 16];
      }
#pragma unroll
      for (int i = 0; i < kPerThread; ++i) {
#pragma unroll
        for (int j = 0; j < kPerThread; ++j)
          accum[i][j] = __fmaf_rn(a[i], b[j], accum[i][j]);
      }
    }
    __syncthreads();
  }
#pragma unroll
  for (int i = 0; i < kPerThread; ++i) {
    const int r = row + ty + i * 16;
    if (r >= m) continue;
#pragma unroll
    for (int j = 0; j < kPerThread; ++j) {
      out[static_cast<size_t>(r) * n + col + tx + j * 16] =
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

__global__ void ProjectWide(const Pack* __restrict__ x,
                            const Pack* __restrict__ w,
                            __nv_bfloat16* __restrict__ out, int packs) {
  __shared__ RowTile buffers[2];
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
  if (m >= kSide && n >= 256 && n % kSide == 0 && k % kDepth == 0) {
    const dim3 grid((m - 1) / kSide + 1, n / kSide);
    ProjectTile<<<grid, kThreads, 0, stream>>>(input, weight, output, m, n,
                                              k / 8);
  } else if (k == 8192 && n == 4 && m <= 65535) {
    ProjectHcRow<4><<<dim3(1, m), kTile, 0, stream>>>(input, weight, output,
                                                       nullptr, nullptr);
  } else if (m == 1 && k == 8192 && n == 256) {
    ProjectHcRow<256><<<n / kColumns, kTile, 0, stream>>>(
        input, weight, output, nullptr, nullptr);
  } else if (m == 1 && n >= 2048 && n % 32 == 0 &&
             (k == 2048 || k == 4096)) {
    ProjectWide<<<tiles, 32, 0, stream>>>(input, weight, output, k / 8);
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
                   uint16_t* inject, cudaStream_t stream) {
  if (!x || !down_weight || !inject_weight || !down || !inject ||
      ((reinterpret_cast<uintptr_t>(x) |
        reinterpret_cast<uintptr_t>(down_weight) |
        reinterpret_cast<uintptr_t>(inject_weight)) & 15u))
    return false;
  ProjectHcRow<256, true><<<256 / kColumns + 1, kTile, 0, stream>>>(
      reinterpret_cast<const Pack*>(x),
      reinterpret_cast<const Pack*>(down_weight),
      reinterpret_cast<__nv_bfloat16*>(down),
      reinterpret_cast<const Pack*>(inject_weight),
      reinterpret_cast<__nv_bfloat16*>(inject));
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model
