// Opt-in 35B GDN prefill study. The BF16 rounding screen is empirical.
// Only the strict fallback guarantees the original arithmetic for all inputs.
#pragma once

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>
#include <cstdio>

namespace q4t::model::gdn_pair {

constexpr int kInputs = 2048;
constexpr int kQkv = 8192;
constexpr int kZ = 4096;
constexpr int kOutputs = kQkv + kZ;
// The attention output and GDN output are both [2048,4096]. All
// other supported widths are inputs to a layer and use 2048 channels.
constexpr int kProjection = 2048;
template <int Width>
constexpr int kChannels = Width == kProjection ? 4096 : kInputs;
template <int Width>
constexpr int kPacks = kChannels<Width> / 8;
constexpr int kSide = 128;
constexpr int kSlice = 4;
constexpr int kThreads = kSide * kSlice;
constexpr int kOutputGroup = 7;
static_assert(kSide == 128 && kOutputGroup * 7 + 11 <= 64);

struct alignas(16) Pack {
  __nv_bfloat16 v[8];
};
using Mask = unsigned long long;
using PairTile = Pack[2 * kSide][kSlice + 1];
static_assert(sizeof(Mask) == 8 && sizeof(Pack) == 16);
static_assert(2 * sizeof(PairTile) + kThreads * sizeof(uint2) + sizeof(int) <=
              48 * 1024);

struct Matrices {
  const Pack* x;
  const Pack* qkv;
  const Pack* z;
  __nv_bfloat16* y;
  __nv_bfloat16* gate;
};

// Keep the two physical matrices separate. Each tile falls entirely on
// one side of the boundary. Only the norms and flag arrays are contiguous.
template <int Width>
struct Panel {
  const Pack* x;
  const Pack* w;
  __nv_bfloat16* out;
  int stride;
  int rows;

  __device__ explicit Panel(const Matrices& a, int m) {
    static_assert(kQkv % kSide == 0 && kZ % kSide == 0);
    const int start = blockIdx.y * kSide;
    const int column = blockIdx.x * kSide;
    const bool z = Width == kOutputs && column >= kQkv;
    const int offset = z ? column - kQkv : column;
    stride = Width == kOutputs ? (z ? kZ : kQkv) : Width;
    rows = min(kSide, m - start);
    x = a.x + start * kPacks<Width>;
    w = (z ? a.z : a.qkv) + offset * kPacks<Width>;
    out = (z ? a.gate : a.y) + start * stride + offset;
  }
};

// The normalized activation is shared by both projections. Each norm is
// reduced with the same order as before for 2048 inputs, or 512 threads for
// 4096.
template <int Width>
__global__ void Measure(Matrices a, float* norms) {
  const int r = blockIdx.x;
  const Pack* matrix;
  if (r >= Width)
    matrix = a.x + (r - Width) * kPacks<Width>;
  else if (Width == kOutputs && r >= kQkv)
    matrix = a.z + (r - kQkv) * kPacks<Width>;
  else
    matrix = a.qkv + r * kPacks<Width>;
  __shared__ float warps[kPacks<Width> / 32];
  const int tid = threadIdx.x;
  float sum = 0;
  const Pack row = matrix[tid];
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    const float f = __bfloat162float(row.v[i]);
    sum = __fmaf_rn(f, f, sum);
  }
  for (int s = 16; s; s /= 2) sum += __shfl_down_sync(0xffffffffu, sum, s);
  if (tid % 32 == 0) warps[tid / 32] = sum;
  __syncthreads();
  if (tid == 0) {
    float energy = 0;
#pragma unroll
    for (int i = 0; i < kPacks<Width> / 32; ++i) energy += warps[i];
    norms[blockIdx.x] = sqrtf(energy);
  }
}

template <int Width>
__device__ __forceinline__ void FetchPair(PairTile& tile, const Pack* x,
                                          const Pack* w, int rows, int p) {
  static_assert(kThreads == kSide * kSlice);
  const int r = threadIdx.x / kSlice;
  const int lane = threadIdx.x % kSlice;
  const int offset = p + lane;
  __pipeline_memcpy_async(&tile[r][lane],
                          x + (r < rows ? r : 0) * kPacks<Width> + offset, 16);
  __pipeline_memcpy_async(&tile[kSide + r][lane],
                          w + r * kPacks<Width> + offset, 16);
  __pipeline_commit();
}

// Four adjacent 8x8 matrices: two groups of rows, then the same
// groups at the next eight K positions. Both operands are K-contiguous.
__device__ __forceinline__ uint4 Fragment(const PairTile& tile, int row,
                                          int p) {
  const int lane = threadIdx.x % 32;
  const unsigned address =
      __cvta_generic_to_shared(&tile[row + lane % 16][p + lane / 16]);
  uint4 value;
  asm volatile("ldmatrix.sync.aligned.m8n8.x4.shared.b16 {%0,%1,%2,%3}, [%4];\n"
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

// One block covers 128 rows by 128 columns. Each warp holds 16 by 64
// partial sums. Adjacent groups of 64 input rows use the same weight panel.
template <bool Trace, int Width>
__global__ __launch_bounds__(kThreads) void Screen(Matrices a,
                                                   const float* norms,
                                                   Mask* flags, int m,
                                                   float4* trace) {
  const Panel<Width> panel(a, m);
  const int tid = threadIdx.x;
  const int lane = tid % 32;
  const int first = blockIdx.y * kSide;
  const int col = blockIdx.x * kSide;
  const int r0 = tid / 64 * 16;
  const int c0 = tid / 32 % 2 * 64;
  constexpr int kFragments = 8;
  __shared__ PairTile tiles[2];
  float d[kFragments][4] = {};
  float area[kFragments][4] = {};
  FetchPair<Width>(tiles[0], panel.x, panel.w, panel.rows, 0);
#pragma unroll 1
  for (int p = 0; p < kPacks<Width>; p += kSlice) {
    const int slot = p / kSlice % 2;
    if (p + kSlice < kPacks<Width>)
      FetchPair<Width>(tiles[slot ^ 1], panel.x, panel.w, panel.rows,
                       p + kSlice);
    else
      __pipeline_commit();
    __pipeline_wait_prior(1);
    __syncthreads();
    const PairTile& tile = tiles[slot];
#pragma unroll
    for (int u = 0; u < kSlice; u += 2) {
      const uint4 a = Fragment(tile, r0, u);
#pragma unroll
      for (int j = 0; j < kFragments; j += 2) {
        const uint4 b = Fragment(tile, kSide + c0 + j * 8, u);
        Mma(d[j], a, b.x, b.z);
        Mma(d[j + 1], a, b.y, b.w);
#pragma unroll
        for (int t = j; t < j + 2; ++t)
#pragma unroll
          for (int i = 0; i < 4; ++i) area[t][i] += fabsf(d[t][i]);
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
  // Four lanes own one 64-bit flag word per valid row. Always write
  // even empty words. The repair launch follows on the same stream.
#pragma unroll
  for (int h = 0; h < 2; ++h) {
    const int r = r0 + lane / 4 + h * 8;
    if (r >= panel.rows) continue;
    const float norm = norms[Width + first + r];
#pragma unroll
    for (int j = 0; j < kFragments; ++j) {
      const int c = c0 + j * 8 + 2 * (lane % 4);
      const int dst = r * panel.stride + c;
      __nv_bfloat16 pair[2];
#pragma unroll
      for (int half = 0; half < 2; ++half) {
        const int i = 2 * h + half;
        const float magnitude = __fmul_rn(norm, norms[col + c + half]);
        const float v = d[j][i];
        const float radius = __fmul_rn(1.25f * 0x1p-20f,
                                       __fadd_rn(area[j][i], 0.5f * magnitude));
        const auto lo = __float2bfloat16_rn(__fsub_rd(v, radius));
        const auto hi = __float2bfloat16_rn(__fadd_ru(v, radius));
        const bool redo = !isfinite(v) || !isfinite(magnitude) ||
                          !isfinite(radius) || radius < 0x1p-126f ||
                          __bfloat16_as_ushort(lo) != __bfloat16_as_ushort(hi);
        pair[half] = lo;
        selected[h] |= Mask(redo) << (c - c0 + half);
        if constexpr (Trace)
          trace[(first + r) * Width + col + c + half] =
              make_float4(v, area[j][i], radius, redo ? 1.f : 0.f);
      }
      *reinterpret_cast<__nv_bfloat162*>(panel.out + dst) =
          __halves2bfloat162(pair[0], pair[1]);
    }
  }
#pragma unroll
  for (int i = 0; i < 2; ++i) {
    Mask bits = selected[i];
    bits |= __shfl_xor_sync(0xffffffffu, bits, 1);
    bits |= __shfl_xor_sync(0xffffffffu, bits, 2);
    const int r = r0 + lane / 4 + 8 * i;
    if (lane % 4 == 0 && r < panel.rows)
      flags[((col + c0) / 64) * m + first + r] = bits;
  }
}

// Each row producer holds the unqueued mask bits across batch boundaries.
// Accumulate every selected coordinate in ascending channel order.
template <int Width>
__global__ __launch_bounds__(kThreads, 2) void Repair(Matrices a,
                                                      const Mask* flags,
                                                      int m) {
  __shared__ PairTile tiles[2];
  __shared__ uint2 queue[kThreads];
  __shared__ int count;
  const Panel<Width> panel(a, m);
  const int rows = panel.rows;
  const int tid = threadIdx.x;
  const int first = blockIdx.y * kSide;
  if (tid == 0) count = 0;
  const int index = 2 * blockIdx.x * m + first + tid;
  Mask low = tid < rows ? flags[index] : 0;
  Mask high = tid < rows ? flags[index + m] : 0;
  __syncthreads();
  constexpr int kGroup = Width == kProjection ? kOutputGroup : 4;
  const int selected = __popcll(low) + __popcll(high);
  const int groups = (selected + kGroup - 1) / kGroup;
  int begin = groups ? atomicAdd(&count, groups) : 0;
  const int end = begin + groups;
  __syncthreads();
  for (int batch = 0; batch < count; batch += kThreads) {
    const int limit = min(end, batch + kThreads);
    for (; begin < limit; ++begin) {
      // Each coordinate needs seven bits. The low word holds four
      // columns. The high word holds row, count and up to three more.
      unsigned columns = 0, extra = 0;
      int size = 0;
#pragma unroll
      for (int i = 0; i < kGroup; ++i) {
        if (!(low | high)) break;
        const unsigned c = low ? __ffsll(low) - 1 : __ffsll(high) + 63;
        if (low)
          low &= low - 1;
        else
          high &= high - 1;
        if (i < 4)
          columns |= c << (7 * i);
        else
          extra |= c << (7 * (i - 4));
        ++size;
      }
      queue[begin - batch] =
          make_uint2(columns, tid | (size << 8) | (extra << 11));
    }
    __syncthreads();
    const bool active = batch + tid < count;
    const uint2 entry = active ? queue[tid] : make_uint2(0, 0);
    const int row = entry.y & 127;
    const int size = (entry.y >> 8) & 7;
    int c[kGroup];
    float acc[kGroup] = {};
#pragma unroll
    for (int i = 0; i < kGroup; ++i) {
      if (i < 4)
        c[i] = (entry.x >> (7 * i)) & 127;
      else
        c[i] = (entry.y >> (11 + 7 * (i - 4))) & 127;
    }
    FetchPair<Width>(tiles[0], panel.x, panel.w, rows, 0);
#pragma unroll 1
    for (int p = 0; p < kPacks<Width>; p += kSlice) {
      const int slot = p / kSlice % 2;
      if (p + kSlice < kPacks<Width>)
        FetchPair<Width>(tiles[slot ^ 1], panel.x, panel.w, rows, p + kSlice);
      else
        __pipeline_commit();
      __pipeline_wait_prior(1);
      __syncthreads();
      if (active) {
        const PairTile& tile = tiles[slot];
#pragma unroll 2
        for (int u = 0; u < kSlice; ++u) {
          const Pack a = tile[row][u];
#pragma unroll
          for (int i = 0; i < kGroup; ++i) {
            const Pack b = tile[kSide + c[i]][u];
#pragma unroll
            for (int v = 0; v < 8; ++v)
              acc[i] = __fmaf_rn(__bfloat162float(a.v[v]),
                                 __bfloat162float(b.v[v]), acc[i]);
          }
        }
      }
      // Nobody can refill this operand slot, or publish the next queue,
      // before all warps have finished reading from this batch.
      __syncthreads();
    }
#pragma unroll
    for (int i = 0; i < kGroup; ++i)
      if (i < size)
        panel.out[row * panel.stride + c[i]] = __float2bfloat16_rn(acc[i]);
  }
}

// The original width denotes two physical matrices. Other supported
// widths use only the first matrix and its own leading dimension.
template <int Width = kOutputs>
constexpr size_t Scratch(int rows) {
  const size_t norms = (Width + rows + 1) & ~1;
  return norms * sizeof(float) + static_cast<size_t>(rows) * (Width / 8);
}
static_assert(Scratch(8192) <= (32u << 20));

template <int Width = kOutputs>
inline bool Run(const uint16_t* x, const uint16_t* qkv, const uint16_t* z,
                uint16_t* out, uint16_t* gate, int m, void* scratch,
                size_t bytes, cudaStream_t stream, float4* trace = nullptr) {
  static_assert(Width == kOutputs || Width == 8192 || Width == 1024 ||
                Width == kProjection);
  static_assert(Width % kSide == 0);
  if (m < 128 || m > 8192 || !x || !qkv || !out || !scratch ||
      (Width == kOutputs ? (!z || !gate) : (z || gate)) ||
      bytes < Scratch<Width>(m) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(qkv) |
        reinterpret_cast<uintptr_t>(z) | reinterpret_cast<uintptr_t>(scratch) |
        reinterpret_cast<uintptr_t>(trace)) &
       15u) ||
      ((reinterpret_cast<uintptr_t>(out) | reinterpret_cast<uintptr_t>(gate)) &
       3u))
    return false;
  const Matrices a{
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const Pack*>(qkv),
      reinterpret_cast<const Pack*>(z), reinterpret_cast<__nv_bfloat16*>(out),
      reinterpret_cast<__nv_bfloat16*>(gate)};
  auto* norms = static_cast<float*>(scratch);
  auto* flags = reinterpret_cast<Mask*>(norms + ((Width + m + 1) & ~1));
  const dim3 grid(Width / kSide, (m + kSide - 1) / kSide);
  Measure<Width><<<Width + m, kPacks<Width>, 0, stream>>>(a, norms);
  if (cudaGetLastError() != cudaSuccess) return false;
  if (trace)
    Screen<true, Width>
        <<<grid, kThreads, 0, stream>>>(a, norms, flags, m, trace);
  else
    Screen<false, Width>
        <<<grid, kThreads, 0, stream>>>(a, norms, flags, m, nullptr);
  if (cudaGetLastError() != cudaSuccess) return false;
  Repair<Width><<<grid, kThreads, 0, stream>>>(a, flags, m);
  if (cudaGetLastError() != cudaSuccess) return false;
  static const bool announced = [] {
    if constexpr (Width == kOutputs)
      std::fprintf(stderr,
                   "[study] gdn_pair=1 k=2048 qkv=8192 z=4096 "
                   "tile=128x128 sample=16\n");
    else if constexpr (Width == kProjection)
      std::fprintf(stderr,
                   "[output-screen] k=4096 width=2048 tile=128x128 group=%d\n",
                   kOutputGroup);
    else
      std::fprintf(stderr, "[single-screen] k=2048 width=%d tile=128x128\n",
                   Width);
    return true;
  }();
  (void)announced;
  return true;
}

}  // namespace q4t::model::gdn_pair
