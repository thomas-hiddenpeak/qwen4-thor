// Load-time layout and full-vocabulary decode for 35B.
// Included by gemv.cu to share the original FP32 lane operations.
#pragma once

#include <cstdio>

#include "vocab_bits.cuh"
#include "vocab_storage.cuh"

namespace q4t::model::vocab {
namespace {

constexpr int kPacks = kWidth / 8;
constexpr int kGroup = kPacks / 2;
constexpr int kFull = kGroup * sizeof(uint4);
constexpr int kShort = kGroup * sizeof(uint3);
constexpr int kHeader = kRows * sizeof(uint32_t);
static_assert(kHeader % 256 == 0 && kFull == 2048 && kShort == 1536);
static_assert(kHeader + kDenseBytes < (1u << 31));

__global__ void Classify(const uint4* dense, uint32_t* table) {
  const int i = threadIdx.x;
  const auto* row = dense + blockIdx.x * kPacks;
  unsigned flags = 0;
#pragma unroll
  for (int g = 0; g < 2; ++g) {
    const uint4 a = row[g * kGroup + i];
    const bool fits = Fits(a.x) && Fits(a.y) && Fits(a.z) && Fits(a.w);
    if (__syncthreads_and(fits)) flags |= 1u << g;
  }
  if (i == 0) table[blockIdx.x] = flags;
}

// Sequential at load only. Flags use the low bits of aligned byte offsets.
__global__ void Layout(uint32_t* table) {
  unsigned offset = kHeader;
  for (int row = 0; row < kRows; ++row) {
    const unsigned flags = table[row];
    table[row] = offset | flags;
    offset += 2 * kFull - __popc(flags) * (kFull - kShort);
  }
  table[kRows] = offset;
}

__device__ __forceinline__ unsigned Offset(unsigned entry, int g) {
  return (entry & ~3u) + g * (entry & 1 ? kShort : kFull);
}

// For one compressed half-row the warp consumes four packs per lane.
// Put each encoded word in its own 512-byte plane. Within each plane
// the four words for one lane form one aligned uint4, in channel order.
constexpr int kLanes = 32;
static_assert(kGroup == 4 * kLanes && kShort == 3 * kLanes * sizeof(uint4));
static_assert(kHeader % alignof(uint4) == 0 && kFull % alignof(uint4) == 0);

__device__ __forceinline__ int PlaneWord(int i) {
  return 4 * (i % kLanes) + i / kLanes;
}

__global__ void Store(const uint4* dense, uint32_t* table) {
  const int row = blockIdx.x;
  const int g = threadIdx.x / kGroup;
  const int lane = threadIdx.x % kGroup;
  const uint4 bits = dense[row * kPacks + threadIdx.x];
  const unsigned entry = table[row];
  auto* p = reinterpret_cast<char*>(table) + Offset(entry, g);
  if (entry & (1u << g)) {
    const uint3 a = Encode(bits);
    auto* words = reinterpret_cast<uint32_t*>(p) + PlaneWord(lane);
    words[0] = a.x;
    words[kGroup] = a.y;
    words[2 * kGroup] = a.z;
  } else {
    reinterpret_cast<uint4*>(p)[lane] = bits;
  }
}

__device__ __forceinline__ uint4 Read(const char* p, bool small, int i) {
  if (!small) return reinterpret_cast<const uint4*>(p)[i];
  const auto* words = reinterpret_cast<const uint32_t*>(p) + PlaneWord(i);
  return Decode({words[0], words[kGroup], words[2 * kGroup]});
}

__device__ __forceinline__ void ReadLane(const uint4* p, bool small, int lane,
                                         uint4 (&w)[4]) {
  if (small) {
    const uint4 a = p[lane];
    const uint4 b = p[lane + kLanes];
    const uint4 c = p[lane + 2 * kLanes];
    w[0] = Decode({a.x, b.x, c.x});
    w[1] = Decode({a.y, b.y, c.y});
    w[2] = Decode({a.z, b.z, c.z});
    w[3] = Decode({a.w, b.w, c.w});
  } else {
#pragma unroll
    for (int i = 0; i < 4; ++i) w[i] = p[lane + i * kLanes];
  }
}

__global__ void Restore(const uint32_t* table, uint4* dense) {
  const int row = blockIdx.x;
  const int g = threadIdx.x / kGroup;
  const unsigned entry = table[row];
  const auto* p = reinterpret_cast<const char*>(table) + Offset(entry, g);
  dense[row * kPacks + threadIdx.x] =
      Read(p, entry & (1u << g), threadIdx.x % kGroup);
}

__device__ __forceinline__ float2 Pair(uint32_t bits) {
  const auto a = __ushort_as_bfloat16(static_cast<unsigned short>(bits));
  const auto b = __ushort_as_bfloat16(static_cast<unsigned short>(bits >> 16));
  return make_float2(__bfloat162float(a), __bfloat162float(b));
}

__global__ void ProjectStored(const uint32_t* __restrict__ table,
                              const uint4* __restrict__ x,
                              __nv_bfloat16* __restrict__ logits) {
  __shared__ uint4 inputs[kPacks];
  const int tid = threadIdx.x;
  const int row = blockIdx.x * (kPacks / 32) + tid / 32;
  const unsigned entry = table[row];
  inputs[tid] = x[tid];
  __syncthreads();
  uint64_t acc = 0;
  const int lane = tid % 32;
#pragma unroll
  for (int g = 0; g < 2; ++g) {
    const auto* p = reinterpret_cast<const char*>(table) + Offset(entry, g);
    uint4 weights[4];
    ReadLane(reinterpret_cast<const uint4*>(p), entry & (1u << g), lane,
             weights);
#pragma unroll
    for (int i = 0; i < 4; ++i) {
      const uint4 activation = inputs[g * kGroup + lane + i * kLanes];
      const uint4 w = weights[i];
      F32x2Fma(acc, Pair(activation.x), Pair(w.x));
      F32x2Fma(acc, Pair(activation.y), Pair(w.y));
      F32x2Fma(acc, Pair(activation.z), Pair(w.z));
      F32x2Fma(acc, Pair(activation.w), Pair(w.w));
    }
  }
  float sum = F32x2Reduce(acc);
#pragma unroll
  for (int off = 16; off > 0; off >>= 1)
    sum += __shfl_down_sync(0xffffffff, sum, off);
  if (lane == 0) logits[row] = __float2bfloat16_rn(sum);
}

}  // namespace

Status Prepare(ModelHeadWeights& head, int max_rows, void*& workspace,
               size_t bytes, std::span<char>& head_scratch,
               cudaStream_t stream) {
  if (head.vocab != kRows || head.hs != kWidth || head.hc != 4 ||
      !head.lm_head || head.lm_head_fp8.w || !workspace || max_rows <= 0 ||
      std::getenv("Q4T_ABLATE_GEMV_T1") ||
      std::getenv("Q4T_ABLATE_GEMM_TILE"))
    return {};
  constexpr size_t kMinimum = kHeader + 2 * kRows * kShort;
  const size_t scratch = ModelHeadWorkspaceBytes(max_rows, kWidth);
  const bool split = bytes < kDenseBytes + scratch;
  if (split && (bytes > kDenseBytes || bytes < kMinimum + scratch))
    return {};
  const auto* dense = reinterpret_cast<const uint4*>(head.lm_head);
  auto* table = static_cast<uint32_t*>(workspace);
  Classify<<<kRows, kGroup, 0, stream>>>(dense, table);
  if (cudaGetLastError() != cudaSuccess)
    return Status::Fail("vocabulary classify");
  Layout<<<1, 1, 0, stream>>>(table);
  if (cudaGetLastError() != cudaSuccess)
    return Status::Fail("vocabulary layout");
  uint32_t used = 0;
  if (cudaMemcpyAsync(&used, table + kRows, sizeof(used),
                      cudaMemcpyDeviceToHost, stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return Status::Fail("vocabulary layout size");
  if (used < kMinimum || used > kHeader + kDenseBytes)
    return Status::Fail("vocabulary layout bounds");
  if (used >= kDenseBytes || used > bytes - scratch) return {};
  Store<<<kRows, kPacks, 0, stream>>>(dense, table);
  if (cudaGetLastError() != cudaSuccess)
    return Status::Fail("vocabulary storage");
  if (split) {
    // The original workspace holds the packed matrix and head scratch.
    // Its former owner now receives the entire dense allocation, large
    // enough for the same decoder budget and for later dense expansion.
    head.stored_lm_head = static_cast<uint16_t*>(workspace);
    head_scratch = {static_cast<char*>(workspace) + used, bytes - used};
    workspace = head.lm_head;
  } else {
    if (cudaMemcpyAsync(head.lm_head, table, used, cudaMemcpyDeviceToDevice,
                        stream) != cudaSuccess)
      return Status::Fail("vocabulary copy");
    head.stored_lm_head = head.lm_head;
  }
  head.lm_head = nullptr;
  std::fprintf(stderr,
               "[35b] stored_vocab rows=%d bytes=%u dense=%zu split=%d\n",
               kRows, used, kDenseBytes, int(split));
  return {};
}

bool Expand(const uint16_t* packed, uint16_t* dense, cudaStream_t stream) {
  Restore<<<kRows, kPacks, 0, stream>>>(
      reinterpret_cast<const uint32_t*>(packed),
      reinterpret_cast<uint4*>(dense));
  return cudaGetLastError() == cudaSuccess;
}

bool Project(const uint16_t* packed, const uint16_t* x, uint16_t* logits,
             cudaStream_t stream) {
  static_assert(kRows % (kPacks / 32) == 0);
  ProjectStored<<<kRows / (kPacks / 32), kPacks, 0, stream>>>(
      reinterpret_cast<const uint32_t*>(packed),
      reinterpret_cast<const uint4*>(x),
      reinterpret_cast<__nv_bfloat16*>(logits));
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace q4t::model::vocab
