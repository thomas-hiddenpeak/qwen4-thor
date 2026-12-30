// Isolated prefill experiment. Included once by ordered_projection.cu.
// The interval is a risk filter, not a proof of correct BF16 rounding.
#pragma once

#include <cuda_bf16.h>
#include <cuda_pipeline.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <mutex>

#include "q4t/model/linear.h"

namespace q4t::model::band {

constexpr int kDepth = 2048;
constexpr int kRows = 64;
constexpr int kCols = 64;
constexpr int kThreads = 256;
constexpr int kChunk = 512;
constexpr int kSlice = 8;
constexpr int kPacks = kDepth / 8;
constexpr size_t kPlanBytes = 8u << 20;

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

// Compact independent output coordinates. Every thread participates in
// the cooperative loads, including the last partial group. Only the owner
// of an uncertain coordinate performs its ordered FP32 computation.
__global__ void Correct(const Pack* x, const Pack* w, const float* guess,
                        const float2* xs, const float2* ws,
                        __nv_bfloat16* y, int m, int n) {
  __shared__ Tile tiles[2];
  __shared__ uint16_t selected[kRows * kCols];
  __shared__ int count;
  const int tid = threadIdx.x;
  const int first = blockIdx.y * kRows;
  const int col = blockIdx.x * kCols;
  const int rows = min(kRows, m - first);
  if (tid == 0) count = 0;
  __syncthreads();
  const float2 weight = ws[col + tid % kCols];
  const float scale = weight.x * (0.5f / sqrtf(float(kDepth)));
  for (int id = tid; id < rows * kCols; id += kThreads) {
    const int r = first + id / kCols;
    const int i = r * n + col + id % kCols;
    const float2 input = xs[r];
    const float v = guess[i];
    const float sigma = input.x * scale;
    const float spike = input.y * weight.y;
    const float radius =
        0x1p-14f * fmaxf(fmaxf(fabsf(v), sigma), 2.f * spike);
    const auto lo = __float2bfloat16_rn(__fsub_rd(v, radius));
    const auto hi = __float2bfloat16_rn(__fadd_ru(v, radius));
    const bool redo = !isfinite(v) || !isfinite(sigma) ||
                      !isfinite(radius) || radius == 0 ||
                      __bfloat16_as_ushort(lo) != __bfloat16_as_ushort(hi);
    const unsigned mask = __ballot_sync(0xffffffffu, redo);
    if (mask) {
      const int lane = tid % 32;
      int start = lane == 0 ? atomicAdd(&count, __popc(mask)) : 0;
      start = __shfl_sync(0xffffffffu, start, 0);
      if (redo) selected[start + __popc(mask & ((1u << lane) - 1u))] = id;
    }
    if (!redo) y[i] = lo;
  }
  __syncthreads();
  x += first * kPacks;
  w += col * kPacks;
  for (int batch = 0; batch < count; batch += kThreads) {
    const bool active = batch + tid < count;
    const int id = active ? selected[batch + tid] : 0;
    const int r = id / kCols;
    const int c = id % kCols;
    Fetch(tiles[0], x, w, rows, 0);
    float acc = 0;
    for (int p = 0; p < kPacks; p += kSlice) {
      const int slot = p / kSlice % 2;
      if (p + kSlice < kPacks) {
        Fetch(tiles[slot ^ 1], x, w, rows, p + kSlice);
      } else {
        __pipeline_commit();
      }
      __pipeline_wait_prior(1);
      __syncthreads();
      if (active) {
#pragma unroll
        for (int j = 0; j < kSlice; ++j) {
          const Pack a = tiles[slot][r][j];
          const Pack b = tiles[slot][kRows + c][j];
#pragma unroll
          for (int k = 0; k < 8; ++k) {
            acc = __fmaf_rn(__bfloat162float(a.v[k]),
                            __bfloat162float(b.v[k]), acc);
          }
        }
      }
      __syncthreads();
    }
    if (active) y[(first + r) * n + col + c] = __float2bfloat16_rn(acc);
  }
}

}  // namespace q4t::model::band

namespace q4t::model {

bool StudyProjectionBand(const uint16_t* x, const uint16_t* w, uint16_t* y,
                         int m, int n, void* scratch, size_t bytes,
                         cudaStream_t stream) {
  using namespace band;
  if (!x || !w || !y || !scratch || m < 2 || m > 8192 ||
      (n != 8192 && n != 4096 && n != 1024) ||
      (reinterpret_cast<uintptr_t>(scratch) & 255u) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) &
       15u) ||
      bytes < kPlanBytes + kChunk * n * sizeof(float) +
                  (kChunk + n) * sizeof(float2)) {
    return false;
  }
  static const bool announced = [] {
    std::fprintf(stderr, "[study] projection_band=1 k=2048 chunk=512 tile=64\n");
    return true;
  }();
  (void)announced;
  auto* guess =
      reinterpret_cast<float*>(static_cast<char*>(scratch) + kPlanBytes);
  auto* ws = reinterpret_cast<float2*>(guess + kChunk * n);
  auto* xs = ws + n;
  const auto* weights = reinterpret_cast<const Pack*>(w);
  Measure<<<n, kThreads, 0, stream>>>(weights, ws);
  if (cudaGetLastError() != cudaSuccess) return false;
  for (int first = 0; first < m; first += kChunk) {
    const int rows = std::min(m - first, kChunk);
    const auto* input = x + first * kDepth;
    {
      std::lock_guard<std::mutex> lock(quant::LtCacheMutex());
      auto* plan = GetBf16Plan(rows, n, kDepth, kPlanBytes, true);
      const float alpha = 1, beta = 0;
      if (!plan || !plan->has_algo ||
          cublasLtMatmul(quant::GlobalLtHandle(), plan->op, &alpha, w,
                         plan->la, input, plan->lb, &beta, guess, plan->lc,
                         guess, plan->lc, &plan->algo, scratch, kPlanBytes,
                         stream) != CUBLAS_STATUS_SUCCESS) {
        return false;
      }
    }
    const auto* activations = reinterpret_cast<const Pack*>(input);
    Measure<<<rows, kThreads, 0, stream>>>(activations, xs);
    if (cudaGetLastError() != cudaSuccess) return false;
    const dim3 grid(n / kCols, (rows + kRows - 1) / kRows);
    Correct<<<grid, kThreads, 0, stream>>>(
        activations, weights, guess, xs, ws,
        reinterpret_cast<__nv_bfloat16*>(y + first * n), rows, n);
    if (cudaGetLastError() != cudaSuccess) return false;
  }
  return true;
}

}  // namespace q4t::model
