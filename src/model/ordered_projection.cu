#include "q4t/model/ordered_projection.h"

#include "gdn_storage.cuh"
#include "vocab_bits.cuh"

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>
#include <cstring>

namespace q4t::model {
namespace {

struct alignas(16) Pack {
  __nv_bfloat16 value[8];

  // Expand a little-endian BF16 pair without a second permutation of its
  // high lane. Copy the object representation without aliasing the pack.
  __device__ __forceinline__ float At(int channel) const {
    uint32_t pair;
    std::memcpy(&pair, value + (channel & ~1), sizeof(pair));
    return __uint_as_float(channel % 2 ? pair & 0xffff0000u : pair << 16);
  }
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

// Two fixed rows per lane. An unused row in the last tile can read the
// first valid row instead: no dot product mixes rows and only r < m is
// stored. Choose the source once, outside the loop over channels.
struct TileReader {
  const Pack* rows[2];

  __device__ TileReader(const Pack* matrix, int packs, int count) {
    static_assert(kSide * 4 == kThreads * 2);
#pragma unroll
    for (int i = 0; i < 2; ++i) {
      const int row = threadIdx.x / 4 + i * (kThreads / 4);
      const size_t src = row < count ? row : 0;
      rows[i] = matrix + src * packs + threadIdx.x % 4;
    }
  }

  using Slice = Pack[2][kThreads];

  __device__ __forceinline__ void Fetch(int base, Slice& slice) const {
#pragma unroll
    for (int i = 0; i < 2; ++i)
      __pipeline_memcpy_async(&slice[i][threadIdx.x], rows[i] + base,
                              sizeof(Pack));
  }

  static __device__ __forceinline__ void Stage(const Slice& slice,
                                               SharedTile& tile) {
    const int group = threadIdx.x % 4;
#pragma unroll
    for (int i = 0; i < 2; ++i) {
      const Pack values = slice[i][threadIdx.x];
      const int row = threadIdx.x / 4 + i * (kThreads / 4);
      const int quad = QuadIndex(row / 4, group);
#pragma unroll
      for (int j = 0; j < 8; ++j) {
        tile[group * 8 + j][quad].value[row % 4] =
            __bfloat162float(values.value[j]);
      }
    }
  }
};

struct alignas(8) ResultQuad {
  __nv_bfloat16 value[4];
};
static_assert(sizeof(ResultQuad) == 8 && kPerThread == 8);

template <bool VectorStore>
__global__ __launch_bounds__(kThreads, 2) void ProjectTile(
    const Pack* __restrict__ x, const Pack* __restrict__ w,
    __nv_bfloat16* __restrict__ out, int m, int n, int packs) {
  __shared__ SharedTile xs;
  __shared__ SharedTile ws;
  __shared__ TileReader::Slice next_x, next_w;
  static_assert(2 * (sizeof(xs) + sizeof(next_x)) == 48 * 1024);
  const int row = blockIdx.x * kSide;
  const int col = blockIdx.y * kSide;
  const int tx = threadIdx.x % 16;
  const int ty = threadIdx.x / 16;
  float accum[kPerThread][kPerThread] = {};
  const TileReader inputs(x + static_cast<size_t>(row) * packs, packs, m - row);
  const TileReader weights(w + static_cast<size_t>(col) * packs, packs, kSide);
  inputs.Fetch(0, next_x);
  weights.Fetch(0, next_w);
  __pipeline_commit();
  for (int base = 0; base < packs; base += kDepth / 8) {
    // Each thread expands only its own completed copies. The block barrier
    // publishes both FP32 tiles before anyone reuses the packed storage.
    __pipeline_wait_prior(0);
    TileReader::Stage(next_x, xs);
    TileReader::Stage(next_w, ws);
    __syncthreads();
    const int next = base + kDepth / 8;
    if (next < packs) {
      inputs.Fetch(next, next_x);
      weights.Fetch(next, next_w);
      __pipeline_commit();
    }
    // Keep each shared-memory address within the slice a compile-time
    // offset. The dependent FMA chain for each output still runs in order.
#pragma unroll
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
    auto* dst = out + static_cast<size_t>(r) * n + col;
    if constexpr (VectorStore) {
      // Both the row stride and each lane's two groups are multiples of
      // four BF16 values. Round once per channel before the aligned store.
#pragma unroll
      for (int j = 0; j < kPerThread; j += 4) {
        ResultQuad packed;
#pragma unroll
        for (int v = 0; v < 4; ++v)
          packed.value[v] = __float2bfloat16_rn(accum[i][j + v]);
        *reinterpret_cast<ResultQuad*>(dst + OutputOffset(tx, j)) = packed;
      }
    } else {
#pragma unroll
      for (int j = 0; j < kPerThread; ++j)
        dst[OutputOffset(tx, j)] = __float2bfloat16_rn(accum[i][j]);
    }
  }
}

// The two GDN gates have 32 columns and the index key has 128. Share
// weights across 32 inputs instead of loading them every four rows.
// Each thread stages eight elements from each matrix and owns 4x4 dots.
using NarrowTile = Quad[16][8];

__device__ __forceinline__ void StageNarrow(Pack values, NarrowTile& tile) {
  const int row = threadIdx.x / 2;
  const int group = threadIdx.x % 2;
  const int quad = (row / 4) ^ (group * 4);
#pragma unroll
  for (int j = 0; j < 8; ++j)
    tile[group * 8 + j][quad].value[row % 4] =
        __bfloat162float(values.value[j]);
}

__global__ void ProjectNarrow(const Pack* __restrict__ x,
                              const Pack* __restrict__ w,
                              __nv_bfloat16* __restrict__ out, int m, int n) {
  constexpr int kPacks = 2048 / 8;
  __shared__ NarrowTile xs, ws;
  const int row = blockIdx.x * 32;
  const int col = blockIdx.y * 32;
  const int load = threadIdx.x / 2;
  const int tx = threadIdx.x % 8;
  const int ty = threadIdx.x / 8;
  const int src = row + load < m ? row + load : row;
  x += static_cast<size_t>(src) * kPacks + threadIdx.x % 2;
  w += (col + load) * kPacks + threadIdx.x % 2;
  float acc[4][4] = {};
  for (int base = 0; base < kPacks; base += 2) {
    const Pack inputs = x[base];
    const Pack weights = w[base];
    StageNarrow(inputs, xs);
    StageNarrow(weights, ws);
    __syncthreads();
#pragma unroll 8
    for (int p = 0; p < 16; ++p) {
      const int mask = (p / 8) * 4;
      const Quad a = xs[p][ty ^ mask];
      const Quad b = ws[p][tx ^ mask];
#pragma unroll
      for (int i = 0; i < 4; ++i) {
#pragma unroll
        for (int j = 0; j < 4; ++j)
          acc[i][j] = __fmaf_rn(a.value[i], b.value[j], acc[i][j]);
      }
    }
    __syncthreads();
  }
#pragma unroll
  for (int i = 0; i < 4; ++i) {
    const int r = row + ty * 4 + i;
    if (r >= m) continue;
#pragma unroll
    for (int j = 0; j < 4; ++j)
      out[static_cast<size_t>(r) * n + col + tx * 4 + j] =
          __float2bfloat16_rn(acc[i][j]);
  }
}

// Each 35B HC down or injection output spans 8192 channels. Load contiguous
// intervals cooperatively, without reducing partial sums across lanes.
constexpr int kHcPacks = 8192 / 8;
constexpr int kTile = 128;
constexpr int kColumns = 4;
constexpr int kHcWarp = 32;
static_assert(kHcPacks % kTile == 0 && kHcPacks % kHcWarp == 0);

template <int Columns>
__global__ void ProjectHcRow(const Pack* __restrict__ x,
                             const Pack* __restrict__ w,
                             __nv_bfloat16* __restrict__ out) {
  x += static_cast<size_t>(blockIdx.y) * kHcPacks;
  out += static_cast<size_t>(blockIdx.y) * Columns;
  const int first = blockIdx.x * kColumns;
  // Pad each row by one vector so the four readers use distinct banks.
  __shared__ Pack tile[kColumns + 1][kTile + 1];
  const int tid = threadIdx.x;
  float acc = 0;
  w += first * kHcPacks;
  for (int base = 0; base < kHcPacks; base += kTile) {
    tile[0][tid] = x[base + tid];
#pragma unroll
    for (int i = 0; i < kColumns; ++i)
      tile[i + 1][tid] = w[i * kHcPacks + base + tid];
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

// Treat the 256 down and four inject rows as a logical 260-row matrix.
// Twenty blocks own thirteen rows each. The last block straddles the
// physical allocations. Two warps supply 512 channels per operand per step.
constexpr int kFeedCols = 13;
constexpr int kFeedBlocks = (256 + kColumns) / kFeedCols;
constexpr int kFeedPacks = 2 * kHcWarp;
constexpr int kHcFeedThreads = kHcWarp + (1 + kFeedCols) * kFeedPacks;
constexpr int kHcUpElements = 8192 * 256;
using HcPlane = Quad[2 * kFeedPacks + 1];
using HcSlot = HcPlane[kFeedCols + 1];
constexpr int kFeedBytes = 2 * sizeof(HcSlot);
static_assert(kFeedBlocks * kFeedCols == 256 + kColumns);
static_assert(kHcFeedThreads == 928 && kFeedBytes == 57792);

__device__ __forceinline__ void ExpandHc(HcPlane& dst, Pack pack, int lane) {
#pragma unroll
  for (int h = 0; h < 2; ++h) {
    Quad q;
#pragma unroll
    for (int j = 0; j < 4; ++j)
      q.value[j] = pack.At(h * 4 + j);
    dst[h * kFeedPacks + lane] = q;
  }
}

template <bool Activate>
__global__ __launch_bounds__(kHcFeedThreads) void ProjectHcFeed(
    const Pack* x, const Pack* weight, __nv_bfloat16* output,
    const Pack* inject_weight, __nv_bfloat16* inject, const uint16_t* up) {
  constexpr int rounds = kHcPacks / kFeedPacks;
  static_assert(rounds == 16 && kHcPacks % kFeedPacks == 0);
  const int first = blockIdx.x * kFeedCols;
  const int tid = threadIdx.x;
  const int producer = tid - kHcWarp;
  const int lane = producer % kFeedPacks;
  const int plane = producer / kFeedPacks;
  extern __shared__ HcSlot hc_ring[];
  const Pack* src = nullptr;
  Pack next{};
  if (producer >= 0) {
    const int row = first + plane - 1;
    src = plane == 0 ? x
          : row < 256 ? weight + row * kHcPacks
                      : inject_weight + (row - 256) * kHcPacks;
    const Pack head = src[lane];
    next = src[lane + kFeedPacks];
    ExpandHc(hc_ring[0][plane], head, lane);
  }
  float acc = 0;
#pragma unroll 1
  for (int r = 0; r < rounds; ++r) {
    // The first input warp distributes 128 disjoint 2 KiB hints per round.
#if __CUDA_ARCH__ >= 900
    constexpr int slice = 2048 / sizeof(uint16_t);
    constexpr int hints = kHcUpElements / (rounds * slice);
    static_assert(hints * rounds * slice == kHcUpElements);
    static_assert(hints <= kHcWarp * kFeedBlocks);
    const int hint = producer * kFeedBlocks + static_cast<int>(blockIdx.x);
    if (up && hint >= 0 && hint < hints) {
      const auto* ptr = up + (r * hints + hint) * slice;
      asm volatile("cp.async.bulk.prefetch.L2.global [%0], %1;"
                   :
                   : "l"(__cvta_generic_to_global(ptr)),
                     "n"(slice * sizeof(uint16_t)));
    }
#else
    (void)up;
#endif
    // All warps participate. Publish this slot and retire the previous
    // readers before its storage can be reused for the next round.
    __syncthreads();
    const int slot = r & 1;
    if (tid < kFeedCols) {
#pragma unroll
      for (int i = 0; i < 2 * kFeedPacks; ++i) {
        const int col = i / 2 + (i % 2) * kFeedPacks;
        const Quad a = hc_ring[slot][0][col];
        const Quad b = hc_ring[slot][1 + tid][col];
#pragma unroll
        for (int j = 0; j < 4; ++j)
          acc = __fmaf_rn(a.value[j], b.value[j], acc);
      }
    } else if (producer >= 0 && r + 1 < rounds) {
      const Pack ready = next;
      if (r + 2 < rounds) next = src[lane + (r + 2) * kFeedPacks];
      ExpandHc(hc_ring[slot ^ 1][plane], ready, lane);
    }
  }
  if (tid < kFeedCols) {
    const int row = first + tid;
    auto value = __float2bfloat16_rn(acc);
    if constexpr (Activate) {
      // Preserve both roundings of the separate BF16 projection and gate.
      const float v = __bfloat162float(value) * 0.25f;
      value = __float2bfloat16_rn((row < 256 ? v : 2.f) / (1.f + expf(-v)));
    }
    if (row < 256)
      output[row] = value;
    else
      inject[row - 256] = value;
  }
}

// Issue consecutive 128-byte spans ahead of the dependent FP32 chain.
// A lane owns a complete output, including the final rounding.
constexpr int kBurst = 8;

// One warp covers eight tokens and all four HC injection columns. Each
// group of eight lanes stages two input rows and one shared weight row.
// A padded row is never stored, but its lanes still serve other rows.
constexpr int kInjectRows = 8;
using InjectTile = Pack[kInjectRows + kColumns][kBurst + 1];
static_assert(kInjectRows * kColumns == 32 && kBurst * kColumns == 32);
static_assert(kInjectRows == 2 * kColumns && kHcPacks % kBurst == 0);

__device__ __forceinline__ void FetchInject(
    InjectTile& tile, const Pack* a, const Pack* b, const Pack* weights) {
  const int r = threadIdx.x / kBurst;
  const int p = threadIdx.x % kBurst;
  __pipeline_memcpy_async(&tile[r][p], a + p, sizeof(Pack));
  __pipeline_memcpy_async(&tile[r + kColumns][p], b + p, sizeof(Pack));
  __pipeline_memcpy_async(&tile[r + kInjectRows][p], weights + p, sizeof(Pack));
  __pipeline_commit();
}

__global__ void ProjectHcInject(const Pack* __restrict__ x,
                                const Pack* __restrict__ w,
                                __nv_bfloat16* __restrict__ out, int m) {
  __shared__ InjectTile tiles[2];
  const int first = blockIdx.x * kInjectRows;
  const int group = threadIdx.x / kBurst;
  const int i = first + group;
  const int j = i + kColumns;
  const Pack* a = x + static_cast<size_t>(i < m ? i : first) * kHcPacks;
  const Pack* b = x + static_cast<size_t>(j < m ? j : first) * kHcPacks;
  w += group * kHcPacks;
  const int row = threadIdx.x / kColumns;
  const int col = threadIdx.x % kColumns;
  float acc = 0;
  FetchInject(tiles[0], a, b, w);
  for (int base = 0; base < kHcPacks; base += kBurst) {
    const int slot = (base / kBurst) & 1;
    const int next = base + kBurst;
    if (next < kHcPacks)
      FetchInject(tiles[slot ^ 1], a + next, b + next, w + next);
    else
      __pipeline_commit();  // Last wait must consume the last real group.
    __pipeline_wait_prior(1);
    __syncwarp();
#pragma unroll
    for (int p = 0; p < kBurst; ++p) {
      const Pack inputs = tiles[slot][row][p];
      const Pack weights = tiles[slot][kInjectRows + col][p];
#pragma unroll
      for (int k = 0; k < 8; ++k)
        acc = __fmaf_rn(__bfloat162float(inputs.value[k]),
                        __bfloat162float(weights.value[k]), acc);
    }
    __syncwarp();
  }
  if (first + row < m)
    out[static_cast<size_t>(first + row) * kColumns + col] =
        __float2bfloat16_rn(acc);
}

template <bool Combine = false>
__global__ void ProjectRow(const Pack* __restrict__ x,
                           const Pack* __restrict__ w,
                           __nv_bfloat16* __restrict__ out, int packs,
                           const float* routed = nullptr,
                           const float* gate = nullptr) {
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
        acc = __fmaf_rn(a[p].At(j), b[p].At(j), acc);
    }
  }
  const auto rounded = __float2bfloat16_rn(acc);
  if constexpr (Combine) {
    const float v = routed[col] + *gate * __bfloat162float(rounded);
    out[col] = __float2bfloat16_rn(v);
  } else {
    out[col] = rounded;
  }
}

// One warp owns 32 output channels. Eight lanes fetch each contiguous
// 128-byte range, then the output owner reads it in channel order. Pad by
// one vector for the transposed shared read. Only complete bursts enter.
using RowTile = Pack[32][kBurst + 1];

template <bool Branches>
__device__ __forceinline__ void FetchRows(RowTile& tile, const Pack* w,
                                          int packs) {
  static_assert(kBurst == 8);
  const int group = threadIdx.x / kBurst;
  const int lane = threadIdx.x % kBurst;
#pragma unroll
  for (int r = group; r < 32; r += 4) {
    const int row = Branches ? (r / 8) * 2048 + r % 8 : r;
    __pipeline_memcpy_async(&tile[r][lane],
                            w + static_cast<size_t>(row) * packs + lane, 16);
  }
  __pipeline_commit();
}

template <bool Branches = false>
__device__ __forceinline__ __nv_bfloat16 WideDot(const Pack* x, const Pack* w,
                                                int packs) {
  __shared__ RowTile buffers[2];
  // The shortest row (HC up, K = 256) still has four complete bursts.
  FetchRows<Branches>(buffers[0], w, packs);
  FetchRows<Branches>(buffers[1], w + kBurst, packs);
  float acc = 0;
  for (int i = 0; i < packs; i += kBurst) {
    const int slot = (i / kBurst) & 1;
    Pack a[kBurst], b[kBurst];
#pragma unroll
    for (int p = 0; p < kBurst; ++p) a[p] = x[i + p];
    __pipeline_wait_prior(1);
    __syncwarp();
#pragma unroll
    for (int p = 0; p < kBurst; ++p) b[p] = buffers[slot][threadIdx.x][p];
    // Every lane has consumed its row. Refill this slot while computing
    // from registers, keeping one younger group even during the drain.
    __syncwarp();
    const int next = i + 2 * kBurst;
    if (next < packs) {
      FetchRows<Branches>(buffers[slot], w + next, packs);
    } else {
      __pipeline_commit();
    }
#pragma unroll
    for (int p = 0; p < kBurst; ++p) {
#pragma unroll
      for (int j = 0; j < 8; ++j)
        acc = __fmaf_rn(a[p].At(j), b[p].At(j), acc);
    }
  }
  return __float2bfloat16_rn(acc);
}

__global__ void ProjectWide(const Pack* __restrict__ x,
                            const Pack* __restrict__ w,
                            __nv_bfloat16* __restrict__ out, int packs) {
  const int first = blockIdx.x * 32;
  out[first + threadIdx.x] =
      WideDot(x, w + static_cast<size_t>(first) * packs, packs);
}

// Eight adjacent channels in each of four branches. Round each projection
// before the sigmoid. All lanes take part in the four ordered shuffles.
__global__ void ProjectHcRowMix(const Pack* down, const Pack* weight,
                                const __nv_bfloat16* normed,
                                __nv_bfloat16* mixed) {
  constexpr int packs = 256 / 8;
  const int first = blockIdx.x * 8;
  const int lane = threadIdx.x;
  const int c = first + lane % 8;
  const auto up = WideDot<true>(down, weight + first * packs, packs);
  const float gate = 1.f / (1.f + expf(-__bfloat162float(up)));
  const float h = __bfloat162float(normed[(lane / 8) * 2048 + c]);
  const float product = __fmul_rn(gate, h);
  float sum = 0.f;
#pragma unroll
  for (int b = 0; b < 4; ++b) {
    const float v = __shfl_sync(0xffffffffu, product, b * 8 + lane % 8);
    sum = __fadd_rn(sum, v);
  }
  if (lane < 8) mixed[c] = __float2bfloat16_rn(sum * 0.25f);
}

struct Projection {
  const Pack* weights;
  __nv_bfloat16* output;
};

bool ValidInput(const uint16_t* ptr) {
  return ptr && (reinterpret_cast<uintptr_t>(ptr) & 15u) == 0;
}

Projection Pair(const uint16_t* w, uint16_t* y) {
  return {reinterpret_cast<const Pack*>(w),
          reinterpret_cast<__nv_bfloat16*>(y)};
}

}  // namespace

#include "gdn_storage_impl.cuh"

namespace {

// Dispatch the two one-warp projections alongside the wide grids. Keep
// disjoint output rows and complete each dot in the same lane as before.
__global__ void ProjectGdn(const Pack* x, Projection qkv, Projection z,
                           Projection a, Projection b) {
  constexpr int kPacks = 2048 / 8;
  constexpr int kZ = 2 + 8192 / 32;
  const int block = blockIdx.x;
  Projection p = block == 0 ? a : b;
  int first = 0;
  if (block >= 2) {
    p = block < kZ ? qkv : z;
    first = (block - (block < kZ ? 2 : kZ)) * 32;
  }
  p.output[first + threadIdx.x] =
      WideDot(x, p.weights + first * kPacks, kPacks);
}

// The shared expert always runs. Its raw gates are independent of the
// selected expert IDs and can be computed alongside the router logits.
__global__ void ProjectMoe(const Pack* x, Projection router, Projection gu) {
  constexpr int kPacks = 2048 / 8;
  constexpr int kRouterBlocks = 256 / 32;
  const int block = blockIdx.x;
  const bool routing = block < kRouterBlocks;
  const Projection p = routing ? router : gu;
  const int first = (routing ? block : block - kRouterBlocks) * 32;
  p.output[first + threadIdx.x] =
      WideDot(x, p.weights + first * kPacks, kPacks);
}

// Keep all five output intervals separate. The early blocks handle the
// four smaller projections alongside the 256 blocks of the query and gate.
__global__ void ProjectQsa(const Pack* x, Projection qg, Projection k,
                           Projection v, Projection iq, Projection ik) {
  constexpr int kPacks = 2048 / 8;
  const int block = blockIdx.x;
  const int slot = block / 16;
  const Projection p = slot == 0 ? k : slot == 1 ? v : slot == 2 ? iq :
                       block < 52 ? ik : qg;
  const int first = (block < 52 ? block % 16 : block - 52) * 32;
  p.output[first + threadIdx.x] =
      WideDot(x, p.weights + first * kPacks, kPacks);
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
    if (reinterpret_cast<uintptr_t>(y) % alignof(ResultQuad) == 0)
      ProjectTile<true><<<grid, kThreads, 0, stream>>>(
          input, weight, output, m, n, k / 8);
    else
      ProjectTile<false><<<grid, kThreads, 0, stream>>>(
          input, weight, output, m, n, k / 8);
  } else if (m >= kSide && k == 2048 && (n == 32 || n == 128)) {
    const dim3 grid((m - 1) / 32 + 1, n / 32);
    ProjectNarrow<<<grid, 64, 0, stream>>>(input, weight, output, m, n);
  } else if (k == 8192 && n == 4 && m >= kSide) {
    ProjectHcInject<<<(m - 1) / kInjectRows + 1, 32, 0, stream>>>(
        input, weight, output, m);
  } else if (k == 8192 && n == 4) {
    ProjectHcRow<4><<<dim3(1, m), kTile, 0, stream>>>(input, weight, output);
  } else if (m == 1 && k == 8192 && n == 256) {
    ProjectHcRow<256><<<n / kColumns, kTile, 0, stream>>>(input, weight,
                                                         output);
  } else if (m == 1 && n >= 2048 && n % 32 == 0 &&
             (k == 2048 || k == 4096 || (n == 8192 && k == 256))) {
    ProjectWide<<<tiles, 32, 0, stream>>>(input, weight, output, k / 8);
  } else if (m == 1 && n % 32 == 0 && k % (8 * kBurst) == 0) {
    ProjectRow<><<<tiles, 32, 0, stream>>>(input, weight, output, k / 8);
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

bool OrderedGdnRow(const uint16_t* x, const uint16_t* qkv_weight,
                   const uint16_t* z_weight, const uint16_t* a_weight,
                   const uint16_t* b_weight, uint16_t* qkv, uint16_t* z,
                   uint16_t* a, uint16_t* b, cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(qkv_weight) || !ValidInput(z_weight) ||
      !ValidInput(a_weight) || !ValidInput(b_weight) || !qkv || !z || !a || !b)
    return false;
  ProjectGdn<<<2 + (8192 + 4096) / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), Pair(qkv_weight, qkv),
      Pair(z_weight, z), Pair(a_weight, a), Pair(b_weight, b));
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedMoeRow(const uint16_t* x, const uint16_t* router,
                   const uint16_t* shared_gu, uint16_t* logits,
                   uint16_t* gate_up, cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(router) || !ValidInput(shared_gu) ||
      !logits || !gate_up)
    return false;
  ProjectMoe<<<(256 + 2 * 512) / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), Pair(router, logits),
      Pair(shared_gu, gate_up));
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedMoeFinish(const uint16_t* x, const uint16_t* w,
                      const float* routed, const float* gate, uint16_t* y,
                      cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(w) || !routed || !gate || !y)
    return false;
  ProjectRow<true><<<2048 / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const Pack*>(w),
      reinterpret_cast<__nv_bfloat16*>(y), 512 / 8, routed, gate);
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedQsaRow(const uint16_t* x, const uint16_t* qg_weight,
                   const uint16_t* k_weight, const uint16_t* v_weight,
                   const uint16_t* index_weight, uint16_t* qg, uint16_t* k,
                   uint16_t* v, uint16_t* iq, uint16_t* ik, cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(qg_weight) || !ValidInput(k_weight) ||
      !ValidInput(v_weight) || !ValidInput(index_weight) || !qg || !k || !v ||
      !iq || !ik)
    return false;
  ProjectQsa<<<(8192 + 3 * 512 + 128) / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), Pair(qg_weight, qg), Pair(k_weight, k),
      Pair(v_weight, v), Pair(index_weight, iq),
      Pair(index_weight + 512 * 2048, ik));
  return cudaGetLastError() == cudaSuccess;
}

bool StudyHcRowMix(const uint16_t* down, const uint16_t* weight,
                   const uint16_t* normed, uint16_t* mixed,
                   cudaStream_t stream) {
  if (!ValidInput(down) || !ValidInput(weight) || !normed || !mixed)
    return false;
  ProjectHcRowMix<<<2048 / 8, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(down),
      reinterpret_cast<const Pack*>(weight),
      reinterpret_cast<const __nv_bfloat16*>(normed),
      reinterpret_cast<__nv_bfloat16*>(mixed));
  return cudaGetLastError() == cudaSuccess;
}

bool OrderedHcPair(const uint16_t* x, const uint16_t* down_weight,
                   const uint16_t* inject_weight, uint16_t* down,
                   uint16_t* inject, cudaStream_t stream,
                   std::span<const uint16_t> up, HcPairOutput result) {
  if (!up.empty() && (up.size() != kHcUpElements || !ValidInput(up.data())))
    return false;
  if (!x || !down_weight || !inject_weight || !down || !inject ||
      ((reinterpret_cast<uintptr_t>(x) |
        reinterpret_cast<uintptr_t>(down_weight) |
        reinterpret_cast<uintptr_t>(inject_weight)) & 15u))
    return false;
  static const bool announced = [] {
    std::fprintf(stderr,
                 "[hc-feed] blocks=%d columns=%d packs=%d shared=%d pair32=1\n",
                 kFeedBlocks, kFeedCols, kFeedPacks, kFeedBytes);
    return true;
  }();
  (void)announced;
  auto project = [&]<bool activate>() {
    if (cudaFuncSetAttribute(ProjectHcFeed<activate>,
                             cudaFuncAttributeMaxDynamicSharedMemorySize,
                             kFeedBytes) != cudaSuccess)
      return false;
    ProjectHcFeed<activate><<<kFeedBlocks, kHcFeedThreads, kFeedBytes, stream>>>(
        reinterpret_cast<const Pack*>(x),
        reinterpret_cast<const Pack*>(down_weight),
        reinterpret_cast<__nv_bfloat16*>(down),
        reinterpret_cast<const Pack*>(inject_weight),
        reinterpret_cast<__nv_bfloat16*>(inject),
        up.empty() ? nullptr : up.data());
    return cudaGetLastError() == cudaSuccess;
  };
  return result == HcPairOutput::kActivated ? project.operator()<true>()
                                             : project.operator()<false>();
}

}  // namespace q4t::model
