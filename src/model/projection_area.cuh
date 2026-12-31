// Opt-in prefill study, included by ordered_projection.cu. Sampled partial
// sums flag cancellation missed by a final-value filter. This empirical
// test cannot prove equivalence to sequential FP32 for every input.
#pragma once

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <bit>
#include <cstdint>
#include <cstdlib>
#include <vector>
#include <cstdio>

#include "q4t/model/linear.h"

namespace q4t::model::prefix_area {

// The HC up projection fits in one shared tile. Long reductions
// screen two column tiles together and correct them independently.
template <int K, bool Wide = false>
struct Layout {
  static constexpr bool kResident = K == 256;
  static constexpr int kRows = kResident ? 32 : 64;
  static constexpr int kCols = Wide ? 128 : kRows;
  static constexpr int kThreads = kRows * 4;
  static constexpr int kSlice = kResident ? 32 : (Wide ? 4 : 8);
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

using Mask = unsigned long long;
static_assert(sizeof(Mask) == 8);

template <int K, bool Wide = false>
using Tile = Pack[Layout<K, Wide>::kRows + Layout<K, Wide>::kCols]
                 [Layout<K, Wide>::kSlice + 1];

template <int K, bool Wide = false>
__device__ __forceinline__ void Fetch(Tile<K, Wide>& tile, const Pack* x,
                                      const Pack* w, int rows, int p) {
  constexpr int kRows = Layout<K, Wide>::kRows;
  constexpr int kSlice = Layout<K, Wide>::kSlice;
  constexpr int kThreads = Layout<K, Wide>::kThreads;
  constexpr int kPacks = K / 8;
  static_assert(kPacks % kSlice == 0 && kThreads % kSlice == 0);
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
  if constexpr (Wide) {
    static_assert(kThreads == kSlice * kRows);
    const int r = kRows + group;
    __pipeline_memcpy_async(&tile[kRows + r][lane],
                            w + r * kPacks + p + lane, 16);
  }
  __pipeline_commit();
}

// Four adjacent 8x8 matrices: two groups of rows, then the same
// groups at the next eight K positions. Both operands are K-contiguous.
template <int K, bool Wide = false>
__device__ __forceinline__ uint4 Fragment(const Tile<K, Wide>& tile, int row,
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

template <int K, bool Wide = false>
__device__ __forceinline__ void Advance(
    Tile<K, Wide> (&tiles)[Layout<K, Wide>::kStages], const Pack* x, const Pack* w,
    int rows, int p) {
  if constexpr (Layout<K, Wide>::kResident) {
    __pipeline_wait_prior(0);
  } else {
    constexpr int kSlice = Layout<K, Wide>::kSlice;
    const int slot = p / kSlice % 2;
    if (p + kSlice < K / 8)
      Fetch<K, Wide>(tiles[slot ^ 1], x, w, rows, p + kSlice);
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


// A row of flags always covers 64 output columns in the split path.
// Only the resident 32-column projection consumes two half masks directly.
template <int K>
__device__ __forceinline__ void Correct(
    Tile<K> (&tiles)[Layout<K>::kStages], const Pack* x, const Pack* w,
    __nv_bfloat16* y, int first, int col, int rows, int n, Mask mask) {
  constexpr int kRows = Layout<K>::kRows;
  constexpr int kThreads = Layout<K>::kThreads;
  constexpr int kSlice = Layout<K>::kSlice;
  constexpr int kStages = Layout<K>::kStages;
  constexpr int kPacks = K / 8;
  __shared__ unsigned queue[kRows * (kRows / kGroup)];
  __shared__ int count;
  const int tid = threadIdx.x;
  if (tid == 0) count = 0;
  __syncthreads();
  if (tid < rows) AppendRow(queue, &count, tid, mask);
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
    if constexpr (kStages == 2) Fetch<K>(tiles[0], x, w, rows, 0);
#pragma unroll 1
    for (int p = 0; p < kPacks; p += kSlice) {
      if constexpr (kStages == 2) Advance<K>(tiles, x, w, rows, p);
      const Tile<K>& tile = tiles[p / kSlice % kStages];
      // Unused slots read column zero. They never write a result. Share
      // the input across independent dots, retaining the exact K order.
      if (active) {
#pragma unroll 2
        for (int u = 0; u < kSlice; ++u) {
          const Pack a = tile[r][u];
#pragma unroll
          for (int i = 0; i < kGroup; ++i) {
            const Pack b = tile[kRows + c[i]][u];
#pragma unroll
            for (int v = 0; v < 8; ++v)
              acc[i] = __fmaf_rn(__bfloat162float(a.v[v]),
                                 __bfloat162float(b.v[v]), acc[i]);
          }
        }
      }
      if constexpr (kStages == 2) __syncthreads();
    }
#pragma unroll
    for (int i = 0; i < kGroup; ++i)
      if (active && i < size)
        y[(first + r) * n + col + c[i]] = __float2bfloat16_rn(acc[i]);
  }
}

template <int K>
__global__ void Repair(const Pack* x, const Pack* w, __nv_bfloat16* y,
                       const Mask* flags, int m, int n) {
  static_assert(K == 2048 || K == 4096);
  constexpr int kSide = Layout<K>::kRows;
  constexpr int kPacks = K / 8;
  __shared__ Tile<K> tiles[Layout<K>::kStages];
  const int tid = threadIdx.x;
  const int first = blockIdx.y * kSide;
  const int col = blockIdx.x * kSide;
  const int rows = min(kSide, m - first);
  const Mask mask = tid < rows ? flags[blockIdx.x * m + first + tid] : 0;
  Correct<K>(tiles, x + first * kPacks, w + col * kPacks, y, first, col,
             rows, n, mask);
}

// A warp owns 16 rows and one half of the columns.
template <int K, bool Trace>
__global__ __launch_bounds__(Layout<K>::kThreads, 2) void Project(
    const Pack* x, const Pack* w, const float* xs, const float* ws,
    __nv_bfloat16* y, int m, int n, float4* trace, Mask* flags) {
  constexpr bool wide = K != 256;
  constexpr int kRows = Layout<K>::kRows;
  constexpr int kCols = Layout<K, wide>::kCols;
  constexpr int kThreads = Layout<K>::kThreads;
  constexpr int kSlice = Layout<K, wide>::kSlice;
  constexpr int kStages = Layout<K>::kStages;
  constexpr int kPacks = K / 8;
  constexpr int kFragments = kCols / 16;
  static_assert(kThreads == kRows / 16 * 2 * 32);
  __shared__ Tile<K, wide> tiles[kStages];
  const int tid = threadIdx.x;
  const int lane = tid % 32;
  const int first = blockIdx.y * kRows;
  const int col = blockIdx.x * kCols;
  const int rows = min(kRows, m - first);
  x += first * kPacks;
  w += col * kPacks;
  const int r0 = (tid / 64) * 16;
  const int c0 = (tid / 32 % 2) * (kCols / 2);
  float d[kFragments][4] = {};
  float area[kFragments][4] = {};
  Fetch<K, wide>(tiles[0], x, w, rows, 0);
#pragma unroll 1
  for (int p = 0; p < kPacks; p += kSlice) {
    Advance<K, wide>(tiles, x, w, rows, p);
    const Tile<K, wide>& tile = tiles[p / kSlice % kStages];
#pragma unroll
    for (int u = 0; u < kSlice; u += 2) {
      const uint4 a = Fragment<K, wide>(tile, r0, u);
#pragma unroll
      for (int j = 0; j < kFragments; j += 2) {
        const uint4 b = Fragment<K, wide>(tile, kRows + c0 + j * 8, u);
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
  Mask selected[2] = {};
  // Index the register fragments with compile-time constants. Publish both
  // lanes together. A later kernel on the same stream consumes every flag and
  // sees all provisional writes. The resident path uses a block barrier.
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
        selected[h] |= Mask(redo) << (c - c0 + half);
        if constexpr (Trace)
          trace[dst + half] =
              make_float4(v, area[j][i], radius, redo ? 1.f : 0.f);
      }
      *reinterpret_cast<__nv_bfloat162*>(y + dst) =
          __halves2bfloat162(pair[0], pair[1]);
    }
  }
  // Four adjacent lanes cover 64 columns, or 16 for the resident case.
  // A single writer publishes each word, including empty rows of flags.
  __shared__ unsigned halves[32][2];
#pragma unroll
  for (int i = 0; i < 2; ++i) {
    Mask bits = selected[i];
    bits |= __shfl_xor_sync(0xffffffffu, bits, 1);
    bits |= __shfl_xor_sync(0xffffffffu, bits, 2);
    const int r = r0 + lane / 4 + 8 * i;
    if (lane % 4 == 0 && r < rows) {
      if constexpr (wide) {
        flags[((col + c0) / 64) * m + first + r] = bits;
      } else {
        halves[r][tid / 32 % 2] = static_cast<unsigned>(bits);
      }
    }
  }
  if constexpr (!wide) {
    __syncthreads();
    const Mask mask = tid < rows
                          ? halves[tid][0] | (halves[tid][1] << 16)
                          : 0;
    Correct<K>(tiles, x, w, y, first, col, rows, n, mask);
  }
}

// Optional diagnostics run only after the ordinary HTTP pilot. Record
// events on the caller stream. Copy the flags after the final event and
// retain aggregate counts only. Timing never changes the selected output.
struct Sample {
  cudaEvent_t events[4]{};

  ~Sample() {
    for (auto event : events)
      if (event) cudaEventDestroy(event);
  }

  bool Start(cudaStream_t stream) {
    for (auto& event : events)
      if (cudaEventCreate(&event) != cudaSuccess) return false;
    return Mark(0, stream);
  }

  bool Mark(int i, cudaStream_t stream) {
    return cudaEventRecord(events[i], stream) == cudaSuccess;
  }

  bool Finish(Mask* flags, int m, int n, int k, cudaStream_t stream) {
    if (!Mark(3, stream)) return false;
    std::vector<Mask> masks;
    if (flags) {
      masks.resize(static_cast<size_t>(m) * (n / 64));
      if (cudaMemcpyAsync(masks.data(), flags, masks.size() * sizeof(Mask),
                          cudaMemcpyDeviceToHost, stream) != cudaSuccess)
        return false;
    }
    if (cudaStreamSynchronize(stream) != cudaSuccess) return false;
    float ms[3]{};
    for (int i = 0; i < 3; ++i)
      if (cudaEventElapsedTime(&ms[i], events[i], events[i + 1]) !=
          cudaSuccess)
        return false;

    int selected = 0, groups = 0, batches = 0, tiles = 0;
    if (flags) {
      for (int c = 0; c < n / 64; ++c) {
        for (int r = 0; r < m; r += 64) {
          int count = 0;
          for (int i = r; i < m && i < r + 64; ++i) {
            const int bits = std::popcount(masks[c * m + i]);
            selected += bits;
            count += (bits + 3) / 4;
          }
          groups += count;
          batches += (count + 255) / 256;
          tiles += count != 0;
        }
      }
    }
    return std::fprintf(stderr,
                        "[split] m=%d n=%d k=%d norm=%.6f screen=%.6f "
                        "repair=%.6f selected=%d groups=%d batches=%d "
                        "tiles=%d\n",
                        m, n, k, ms[0], ms[1], flags ? ms[2] : 0.0f,
                        selected, groups, batches, tiles) > 0;
  }
};

template <int K>
bool Launch(const Pack* inputs, const Pack* weights, __nv_bfloat16* y,
            int m, int n, float* ws, cudaStream_t stream, float4* trace) {
  static const bool announced = [] {
    std::fprintf(stderr,
                 "[study] prefix_area=1 k=%d sample=16 tile=%d stages=%d\n",
                 K, Layout<K>::kRows, Layout<K>::kStages);
    return true;
  }();
  (void)announced;
  constexpr int kSide = Layout<K>::kRows;
  constexpr int kNormThreads = K < 2048 ? 32 : 256;
  auto* xs = ws + n;
  Mask* flags = nullptr;
  if constexpr (K != 256)
    flags = reinterpret_cast<Mask*>(ws + ((m + n + 1) & ~1));
  static const bool sample = [] {
    const char* env = std::getenv("Q4T_STUDY_MASK_STATS");
    return env && env[0] == '1' && !env[1];
  }();
  Sample timer;
  if (sample && !timer.Start(stream)) return false;
  Measure<K><<<n, kNormThreads, 0, stream>>>(weights, ws);
  if (cudaGetLastError() != cudaSuccess) return false;
  Measure<K><<<m, kNormThreads, 0, stream>>>(inputs, xs);
  if (cudaGetLastError() != cudaSuccess) return false;
  if (sample && !timer.Mark(1, stream)) return false;
  const dim3 grid(n / Layout<K, K != 256>::kCols,
                  (m + kSide - 1) / kSide);
  if (trace) {
    Project<K, true><<<grid, Layout<K>::kThreads, 0, stream>>>(
        inputs, weights, xs, ws, y, m, n, trace, flags);
  } else {
    Project<K, false><<<grid, Layout<K>::kThreads, 0, stream>>>(
        inputs, weights, xs, ws, y, m, n, nullptr, flags);
  }
  if (cudaGetLastError() != cudaSuccess) return false;
  if (sample && !timer.Mark(2, stream)) return false;
  if constexpr (K != 256) {
    const dim3 repair(n / kSide, grid.y);
    Repair<K><<<repair, Layout<K>::kThreads, 0, stream>>>(
        inputs, weights, y, flags, m, n);
    if (cudaGetLastError() != cudaSuccess) return false;
  }
  return !sample || timer.Finish(flags, m, n, K, stream);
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
  // Flag words follow the aligned pair of norm arrays. All shapes
  // accepted above fit into the existing 32 MiB GEMM workspace.
  const size_t end = ((m + n + 1) & ~1) * sizeof(float);
  if (k != 256 && bytes < end + static_cast<size_t>(m) * (n / 8))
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
