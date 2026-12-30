// Isolated 35B arithmetic experiment. The screening radius is empirical.
// It is NOT a bound on the error of the ordinary ordered FP32 dot product.
#pragma once

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>

#include "q4t/model/linear.h"
#include "q4t/status.h"

namespace q4t::model::rounding_study {

constexpr int kDepth = 2048;
constexpr int kChunk = 512;
constexpr int kRows = 128;
constexpr int kCols = 32;
constexpr int kThreads = 128;
constexpr size_t kPlanBytes = 8u << 20;

inline bool Enabled() {
  static const bool enabled = [] {
    const char* value = std::getenv("Q4T_STUDY_GDN_ROUNDING");
    if (!value || std::strcmp(value, "observe") != 0) return false;
    std::fprintf(stderr, "[study] gdn_qkv_z=observe chunk=512 k=2048\n");
    return true;
  }();
  return enabled;
}

struct alignas(16) Pack {
  __nv_bfloat16 v[8];
};

__global__ void Norm(const Pack* input, float* norm) {
  constexpr int kWarps = kThreads / 32;
  __shared__ float sums[kWarps];
  const int tid = threadIdx.x;
  float part = 0;
  for (int i = tid; i < kDepth / 8; i += kThreads) {
    const Pack pack = input[blockIdx.x * (kDepth / 8) + i];
#pragma unroll
    for (int j = 0; j < 8; ++j) {
      const float v = __bfloat162float(pack.v[j]);
      part = __fmaf_rn(v, v, part);
    }
  }
  for (int d = 16; d > 0; d >>= 1) {
    part += __shfl_down_sync(0xffffffffu, part, d);
  }
  if (tid % 32 == 0) sums[tid / 32] = part;
  __syncthreads();
  if (tid == 0) {
    float sum = 0;
#pragma unroll
    for (int i = 0; i < kWarps; ++i) sum += sums[i];
    norm[blockIdx.x] = sqrtf(sum);
  }
}

// Compute each selected dot with exactly the baseline channel order.
__device__ __forceinline__ float OrderedDot(const Pack* x, const Pack* w) {
  float sum = 0;
  for (int p = 0; p < kDepth / 8; p += 8) {
    Pack a[8], b[8];
#pragma unroll
    for (int i = 0; i < 8; ++i) {
      a[i] = x[p + i];
      b[i] = w[p + i];
    }
#pragma unroll
    for (int i = 0; i < 8; ++i) {
#pragma unroll
      for (int j = 0; j < 8; ++j) {
        sum = __fmaf_rn(__bfloat162float(a[i].v[j]),
                        __bfloat162float(b[i].v[j]), sum);
      }
    }
  }
  return sum;
}

// One block owns its complete list, including the all-ambiguous case.
// Each warp tests 32 adjacent columns. Lanes reassigned by the compaction
// order still write independent outputs, never partial sums.
__global__ void Screen(const Pack* x, const Pack* w, const float* guess,
                       const float* x_norm, const float* w_norm,
                       __nv_bfloat16* out, int m, int n) {
  static_assert(kRows * kCols <= 65536);
  __shared__ uint16_t selected[kRows * kCols];
  __shared__ int count;
  const int tid = threadIdx.x;
  if (tid == 0) count = 0;
  __syncthreads();
  const int first = blockIdx.y * kRows;
  const int col0 = blockIdx.x * kCols;
  const int lane = tid % 32;
  const int col = col0 + lane;
  const float scale = w_norm[col] * (0.5f / sqrtf(float(kDepth)));
  for (int r = tid / 32; r < kRows && first + r < m; r += kThreads / 32) {
    const int offset = (first + r) * n + col;
    const float v = guess[offset];
    // The second term keeps the interval open around cancellation, where
    // scaling the radius by |v| alone would systematically miss corrections.
    const float sigma = x_norm[first + r] * scale;
    const float radius = 0x1p-15f * fmaxf(fabsf(v), sigma);
    const auto low = __float2bfloat16_rn(v - radius);
    const auto high = __float2bfloat16_rn(v + radius);
    const bool redo = !isfinite(v) || !isfinite(sigma) || radius == 0 ||
                      __bfloat16_as_ushort(low) != __bfloat16_as_ushort(high);
    const unsigned mask = __ballot_sync(0xffffffffu, redo);
    if (mask != 0) {
      int start = lane == 0 ? atomicAdd(&count, __popc(mask)) : 0;
      start = __shfl_sync(0xffffffffu, start, 0);
      if (redo) {
        const int rank = __popc(mask & ((1u << lane) - 1u));
        selected[start + rank] = r * kCols + lane;
      }
    }
    if (!redo) out[offset] = low;
  }
  __syncthreads();
  for (int i = tid; i < count; i += kThreads) {
    const int id = selected[i];
    const int row = first + id / kCols;
    const int c = col0 + id % kCols;
    const float value =
        OrderedDot(x + row * (kDepth / 8), w + c * (kDepth / 8));
    out[row * n + c] = __float2bfloat16_rn(value);
  }
}

// All counts refer to the same ordered inputs. Never let a different
// projection enter the next layer, even when the estimate rounds differently.
struct Counts {
  unsigned raw;
  unsigned selected[3];
  unsigned missed[3];
  unsigned reversed_index;
  unsigned unexpected;
};

__device__ void CountIf(bool condition, unsigned* dst) {
  const unsigned mask = __ballot_sync(0xffffffffu, condition);
  if (threadIdx.x % 32 == 0 && mask) atomicAdd(dst, __popc(mask));
}

__global__ void Compare(const uint16_t* strict, const uint16_t* screened,
                        const float* guess, const float* x_norm,
                        const float* w_norm, int n, int start, Counts* counts) {
  const int i = blockIdx.x * blockDim.x + threadIdx.x;
  const float scale = w_norm[i % n] * (0.5f / sqrtf(float(kDepth)));
  const float sigma = x_norm[i / n] * scale;
  const float v = guess[i];
  const float radius = 0x1p-15f * fmaxf(fabsf(v), sigma);
  const auto raw = __bfloat16_as_ushort(__float2bfloat16_rn(v));
  const bool wrong = raw != strict[i];
  const bool invalid = !isfinite(v) || !isfinite(sigma);
  CountIf(wrong, &counts->raw);
  for (int level = 0; level < 3; ++level) {
    const float r = radius * (1 << level);
    const auto lo = __bfloat16_as_ushort(__float2bfloat16_rn(v - r));
    const auto hi = __bfloat16_as_ushort(__float2bfloat16_rn(v + r));
    const bool selected = invalid || r == 0 || lo != hi;
    CountIf(selected, &counts->selected[level]);
    CountIf(wrong && !selected, &counts->missed[level]);
    if (level == 0) {
      CountIf(invalid || screened[i] != (selected ? strict[i] : raw),
              &counts->unexpected);
      if (screened[i] != strict[i]) {
        // Reverse the index to take a minimum using an initially zero word.
        atomicMax(&counts->reversed_index, ~(unsigned(start * n + i)));
      }
    }
  }
}

inline Status Project(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                      int n, void* scratch, size_t bytes, cudaStream_t stream,
                      int layer) {
  // All arrays share the existing stream-local GEMM arena. Do not borrow
  // the attention intermediates or increase the reservation.
  if (!x || !w || !y || !scratch || m <= 0 || m > 8192 ||
      (n != 8192 && n != 4096) ||
      (reinterpret_cast<uintptr_t>(scratch) & 255u) ||
      ((reinterpret_cast<uintptr_t>(x) | reinterpret_cast<uintptr_t>(w)) &
       15u) ||
      bytes < kPlanBytes + (kChunk * n + n + kChunk) * sizeof(float) +
                  sizeof(Counts)) {
    return Status::Fail("GDN study shape or workspace");
  }
  auto* guess =
      reinterpret_cast<float*>(static_cast<char*>(scratch) + kPlanBytes);
  float* w_norm = guess + kChunk * n;
  float* x_norm = w_norm + n;
  auto* counts = reinterpret_cast<Counts*>(x_norm + kChunk);
  static_assert(kChunk * 8192 * sizeof(uint16_t) <= kPlanBytes);
  if (!OrderedProjection(x, w, y, m, n, kDepth, stream) ||
      cudaMemsetAsync(counts, 0, sizeof(Counts), stream) != cudaSuccess) {
    return Status::Fail("GDN study ordered reference");
  }
  const auto* weights = reinterpret_cast<const Pack*>(w);
  Norm<<<n, kThreads, 0, stream>>>(weights, w_norm);
  if (cudaGetLastError() != cudaSuccess) {
    return Status::Fail("GDN study weight norm");
  }
  for (int start = 0; start < m; start += kChunk) {
    const int rows = std::min(m - start, kChunk);
    const auto* input = x + start * kDepth;
    {
      std::lock_guard<std::mutex> lock(quant::LtCacheMutex());
      auto* plan = GetBf16Plan(rows, n, kDepth, kPlanBytes, true);
      const float alpha = 1, beta = 0;
      if (!plan || !plan->has_algo ||
          cublasLtMatmul(quant::GlobalLtHandle(), plan->op, &alpha, w,
                         plan->la, input, plan->lb, &beta, guess, plan->lc,
                         guess, plan->lc, &plan->algo, scratch, kPlanBytes,
                         stream) != CUBLAS_STATUS_SUCCESS) {
        return Status::Fail("GDN study FP32 estimate");
      }
    }
    const auto* activations = reinterpret_cast<const Pack*>(input);
    Norm<<<rows, kThreads, 0, stream>>>(activations, x_norm);
    if (cudaGetLastError() != cudaSuccess) {
      return Status::Fail("GDN study input norm");
    }
    const dim3 grid(n / kCols, (rows + kRows - 1) / kRows);
    // GEMM has finished using its workspace on this stream. The output
    // of the original screen is diagnostic only, never an alias of y.
    Screen<<<grid, kThreads, 0, stream>>>(
        activations, weights, guess, x_norm, w_norm,
        static_cast<__nv_bfloat16*>(scratch), rows, n);
    if (cudaGetLastError() != cudaSuccess) {
      return Status::Fail("GDN study ordered correction");
    }
    Compare<<<rows * n / 256, 256, 0, stream>>>(
        y + start * n, static_cast<uint16_t*>(scratch), guess, x_norm, w_norm,
        n, start, counts);
    if (cudaGetLastError() != cudaSuccess) {
      return Status::Fail("GDN study comparison");
    }
  }
  Counts result{};
  if (cudaMemcpyAsync(&result, counts, sizeof(result), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess) {
    return Status::Fail("GDN study counters");
  }
  std::fprintf(stderr,
               "[gdn-observe] %d %d %d %u %u %u %u %u %u %u %d %u\n",
               layer, m, n, result.raw, result.selected[0], result.missed[0],
               result.selected[1], result.missed[1], result.selected[2],
               result.missed[2],
               result.reversed_index ? int(~result.reversed_index) : -1,
               result.unexpected);
  if (result.unexpected) return Status::Fail("GDN study inconsistent counts");
  return Status();
}

}  // namespace q4t::model::rounding_study
