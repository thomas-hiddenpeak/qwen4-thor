// Complete MoE MLP implementation. See moe.h.
//
// Pipeline (on `stream`, except the opt-in single-row side path):
//   1. router logits = x @ gate^T                [T, E]  (Bf16Gemm)
//   2. top-k + softmax-over-topk                 (kernel) -> expert_ids, router_w
//   3. routed = MoERoutedForward(x, ids, w)      [T, hs] f32 (quant/moe_gemm)
//   4. shared_gu = x @ shared_gu^T               [T, 2*shared_is] (Bf16Gemm)
//   5. shared_swiglu = silu(g)*u                 [T, shared_is] (kernel)
//   6. shared_down = shared_swiglu @ shared_down^T [T, hs] (Bf16Gemm)
//   7. y = routed + sigmoid(x @ gate_scalar) * shared_down  (kernel)
#include "q4t/model/moe.h"
#include "q4t/trace/router_collector.h"

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <numeric>
#include <string>
#include <vector>

#include "q4t/io/pending_host_storage.h"
#include "q4t/model/metadata_upload_batch.h"
#include "q4t/model/linear.h"
#include "q4t/model/moe_chunk_order.h"
#include "q4t/model/moe_partition.h"
#include "q4t/model/ordered_projection.h"
#include "q4t/quant/moe_decode.h"
#include "q4t/quant/moe_gemm.h"
#include "q4t/quant/moe_residency.h"

namespace q4t {
namespace model {

namespace {

constexpr int kBlock = 256;

int MoEChunkOrderMode() {
  static const int mode = [] {
    const int parsed =
        ParseMoEChunkOrder(std::getenv("Q4T_MOE_CHUNK_ORDER"));
    if (parsed < 0) {
      std::fprintf(stderr,
                   "[q4t][residency] invalid Q4T_MOE_CHUNK_ORDER; "
                   "expected 0 or 1\n");
    } else {
      std::fprintf(stderr,
                   "[q4t][residency] chunk_order=%d policy=%s "
                   "prefill_only=1 tie=original_chunk_index\n",
                   parsed, parsed == 1 ? "greedy_overlap" : "original");
    }
    return parsed;
  }();
  return mode;
}

int MoEPartitionMode() {
  static const int mode = [] {
    const int parsed =
        ParseMoEPartitionMode(std::getenv("Q4T_MOE_PARTITION"));
    if (parsed < 0) {
      std::fprintf(stderr,
                   "[q4t][residency] invalid Q4T_MOE_PARTITION; "
                   "expected 0 or 1\n");
    } else {
      std::fprintf(stderr,
                   "[q4t][residency] partition=%d policy=%s "
                   "prefill_only=1 budget=32*T*k\n",
                   parsed, parsed == 1 ? "min_new_csr_v1" : "original");
    }
    return parsed;
  }();
  return mode;
}

__device__ __forceinline__ float Bf16ToFloat(uint16_t b) {
  uint32_t bits = static_cast<uint32_t>(b) << 16;
  float f;
  std::memcpy(&f, &bits, sizeof(f));
  return f;
}

// Slot-mode sub-chunk prefill helpers (see MoEForward): move a sub-chunk's
// token rows in/out of the full-token buffers. One thread per element.
__global__ void GatherTokenRowsKernel(const uint16_t* __restrict__ x,
                                      const int32_t* __restrict__ token_list,
                                      int rows, int hs,
                                      uint16_t* __restrict__ out) {
  const int idx = blockIdx.x * blockDim.x + threadIdx.x;
  const int total = rows * hs;
  if (idx >= total) return;
  const int r = idx / hs;
  const int c = idx % hs;
  out[static_cast<size_t>(r) * hs + c] =
      x[static_cast<size_t>(token_list[r]) * hs + c];
}

__global__ void ScatterTokenRowsKernel(const float* __restrict__ in,
                                       const int32_t* __restrict__ token_list,
                                       int rows, int hs, float* __restrict__ y) {
  const int idx = blockIdx.x * blockDim.x + threadIdx.x;
  const int total = rows * hs;
  if (idx >= total) return;
  const int r = idx / hs;
  const int c = idx % hs;
  y[static_cast<size_t>(token_list[r]) * hs + c] =
      in[static_cast<size_t>(r) * hs + c];
}
__device__ __forceinline__ uint16_t FloatToBf16(float f) {
  const __nv_bfloat16 b = __float2bfloat16_rn(f);
  return *reinterpret_cast<const uint16_t*>(&b);
}

// Top-k selection + softmax over the selected k logits. One block per token.
//
// Parallel top-k (was: thread 0 sequential scan, ~113us for E=512 k=10 — the
// 512×k dependent min-find comparisons form a serial dependency chain that
// no amount of memory parallelism can hide). The E logits are loaded into
// shared memory by all 256 threads, then k rounds of parallel max-reduction
// (warp shuffle + cross-warp shared) pick the top-k values in descending
// order. Each round masks the selected expert (set to -1e30f) so it is not
// re-selected. The (value desc, expert_id asc) tie-break makes the selection
// deterministic.
//
// Output slot order is value-descending (vs the old insertion order), so the
// downstream ScatterAdd atomicAdd accumulation order differs. This only
// changes floating-point rounding order of the same (expert, weight) sum —
// well within the test's l2_rel tolerance.
__global__ void RouterTopkKernel(const uint16_t* __restrict__ logits,
                                 int32_t* __restrict__ expert_ids,
                                 float* __restrict__ router_w, int T, int E,
                                 int k) {
  const int t = blockIdx.x;
  if (t >= T) return;
  const uint16_t* row = logits + static_cast<size_t>(t) * E;
  __shared__ float s_vals[512];
  __shared__ float s_wv[8];
  __shared__ int s_wi[8];
  __shared__ float s_sel_v[16];
  __shared__ int s_sel_i[16];
  constexpr int kWarp = 32;
  const int warp = threadIdx.x / kWarp;
  const int lane = threadIdx.x % kWarp;
  const int nwarps = kBlock / kWarp;  // 8

  for (int e = threadIdx.x; e < E; e += kBlock)
    s_vals[e] = Bf16ToFloat(row[e]);
  __syncthreads();

  for (int i = 0; i < k; ++i) {
    // Strided scan: each thread finds max over its strided subset.
    float m = -1e30f;
    int mid = 0;
    for (int e = threadIdx.x; e < E; e += kBlock) {
      const float v = s_vals[e];
      if (v > m || (v == m && e < mid)) {
        m = v;
        mid = e;
      }
    }
    // Warp reduce (max by value, tie-break by id asc).
#pragma unroll
    for (int off = 16; off > 0; off >>= 1) {
      const float om = __shfl_xor_sync(0xffffffffu, m, off);
      const int oid = __shfl_xor_sync(0xffffffffu, mid, off);
      if (om > m || (om == m && oid < mid)) {
        m = om;
        mid = oid;
      }
    }
    if (lane == 0) {
      s_wv[warp] = m;
      s_wi[warp] = mid;
    }
    __syncthreads();
    if (threadIdx.x == 0) {
      float bv = s_wv[0];
      int bi = s_wi[0];
      for (int w = 1; w < nwarps; ++w) {
        if (s_wv[w] > bv || (s_wv[w] == bv && s_wi[w] < bi)) {
          bv = s_wv[w];
          bi = s_wi[w];
        }
      }
      s_sel_v[i] = bv;
      s_sel_i[i] = bi;
      s_vals[bi] = -1e30f;  // mask so it is not re-selected
    }
    __syncthreads();
  }
  // Thread 0: softmax over selected k (from shared memory).
  if (threadIdx.x != 0) return;
  float max_val = s_sel_v[0];
  for (int i = 1; i < k; ++i) max_val = fmaxf(max_val, s_sel_v[i]);
  float sum = 0.0f;
  for (int i = 0; i < k; ++i) {
    s_sel_v[i] = __expf(s_sel_v[i] - max_val);
    sum += s_sel_v[i];
  }
  const float inv = 1.0f / sum;
  int32_t* out_ids = expert_ids + static_cast<size_t>(t) * k;
  float* out_w = router_w + static_cast<size_t>(t) * k;
  for (int i = 0; i < k; ++i) {
    out_ids[i] = s_sel_i[i];
    out_w[i] = s_sel_v[i] * inv;
  }
}

// One warp owns all 256 logits. Sort BF16 values as unsigned keys, making
// signed zeros equal, and prefer the lowest id on ties. Key zero has the
// original reduction's sentinel value and id (also for unordered inputs).
__global__ void RouterRow35(const uint16_t* logits, int32_t* expert_ids,
                            float* router_w) {
  unsigned keys[8];
#pragma unroll
  for (int j = 0; j < 8; ++j) {
    const unsigned id = threadIdx.x + 32 * j;
    const uint16_t raw = logits[id];
    const float v = Bf16ToFloat(raw);
    const unsigned bits = v == 0.0f ? 0 : raw;
    const unsigned rank = bits ^ ((bits & 0x8000u) ? 0xffffu : 0x8000u);
    keys[j] = v > -1e30f ? (rank << 8) | (255u - id) : 0;
  }
  unsigned picks[8];
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    unsigned best = 0;
#pragma unroll
    for (int j = 0; j < 8; ++j) best = max(best, keys[j]);
    best = __reduce_max_sync(0xffffffffu, best);
    picks[i] = best;
#pragma unroll
    for (int j = 0; j < 8; ++j)
      if (keys[j] == best) keys[j] = 0;
  }
  if (threadIdx.x != 0) return;
  float selected[8];
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    const int id = picks[i] ? 255 - (picks[i] & 255) : 0;
    expert_ids[i] = id;
    selected[i] = picks[i] ? Bf16ToFloat(logits[id]) : -1e30f;
  }
  float maximum = selected[0];
#pragma unroll
  for (int i = 1; i < 8; ++i) maximum = fmaxf(maximum, selected[i]);
  float sum = 0.0f;
#pragma unroll
  for (int i = 0; i < 8; ++i) {
    selected[i] = __expf(selected[i] - maximum);
    sum += selected[i];
  }
  const float inv = 1.0f / sum;
#pragma unroll
  for (int i = 0; i < 8; ++i) router_w[i] = selected[i] * inv;
}

#ifdef Q4T_MOE_REPLAY_DIAGNOSTIC
// Diagnostic-only: IDs have been validated and copied by the owning wrapper.
// Preserve the production FP32 operation and slot order exactly.
__global__ void RouterReplayKernel(const uint16_t* logits,
                                   const int32_t* fixed_ids, int32_t* ids,
                                   float* weights, int E, int k) {
  const size_t offset = static_cast<size_t>(blockIdx.x) * k;
  const uint16_t* row = logits + static_cast<size_t>(blockIdx.x) * E;
  float selected[16];
  for (int i = 0; i < k; ++i) selected[i] = Bf16ToFloat(row[fixed_ids[offset + i]]);
  float max_val = selected[0];
  for (int i = 1; i < k; ++i) max_val = fmaxf(max_val, selected[i]);
  float sum = 0.0f;
  for (int i = 0; i < k; ++i) {
    selected[i] = __expf(selected[i] - max_val);
    sum += selected[i];
  }
  const float inv = 1.0f / sum;
  for (int i = 0; i < k; ++i) {
    ids[offset + i] = fixed_ids[offset + i];
    weights[offset + i] = selected[i] * inv;
  }
}
#endif

// Debug: when Q4T_MOE_DUMP=<tag>, copy this MoE block's router top-k expert
// ids [T, k] int32 and router weights [T, k] f32 to
// <tag>_m<idx>.{eid,rw}.bin so a prefill-vs-decode (or C++-vs-reference)
// comparison can check whether the top-k expert SELECTION flips (a single
// flipped expert in a 512-expert MoE changes the output far more than the
// GEMM rounding noise). Each forward calls MoEForward once per layer, in
// layer order, so idx (0-based, reset when the tag changes) is the layer.
void DumpRouterTopk(const int32_t* eid, const float* rw, int T, int k) {
  const char* e = std::getenv("Q4T_MOE_DUMP");
  if (!e || !*e) return;
  static std::string last_tag;
  static int idx = 0;
  if (std::string(e) != last_tag) {
    last_tag = e;
    idx = 0;
  }
  const int li = idx++;
  std::string base = std::string(e) + "_m" + std::to_string(li);
  std::vector<int32_t> h_eid(static_cast<size_t>(T) * k);
  cudaMemcpy(h_eid.data(), eid, h_eid.size() * sizeof(int32_t),
             cudaMemcpyDeviceToHost);
  FILE* f = std::fopen((base + ".eid.bin").c_str(), "wb");
  if (f) {
    std::fwrite(h_eid.data(), sizeof(int32_t), h_eid.size(), f);
    std::fclose(f);
  }
  std::vector<float> h_rw(static_cast<size_t>(T) * k);
  cudaMemcpy(h_rw.data(), rw, h_rw.size() * sizeof(float),
             cudaMemcpyDeviceToHost);
  f = std::fopen((base + ".rw.bin").c_str(), "wb");
  if (f) {
    std::fwrite(h_rw.data(), sizeof(float), h_rw.size(), f);
    std::fclose(f);
  }
}

// shared_swiglu[t, c] = silu(gu[t, c]) * gu[t, shared_is + c].
__global__ void SwiGLUKernel(const uint16_t* __restrict__ gu,
                             uint16_t* __restrict__ out, int T, int shared_is) {
  const int idx = blockIdx.x * blockDim.x + threadIdx.x;
  if (idx >= T * shared_is) return;
  const int t = idx / shared_is;
  const int c = idx % shared_is;
  const uint16_t* row = gu + static_cast<size_t>(t) * (2 * shared_is);
  const float g = Bf16ToFloat(row[c]);
  const float u = Bf16ToFloat(row[shared_is + c]);
  const float sig = 1.0f / (1.0f + __expf(-g));
  out[idx] = FloatToBf16((g * sig) * u);
}

// Keep the same strided products and block reduction in both paths.
__device__ __forceinline__ float SharedGate(const uint16_t* xrow,
                                            const uint16_t* grow, int hs) {
  __shared__ float s_part[kBlock];
  __shared__ float s_gate;
  float acc = 0.0f;
  for (int i = threadIdx.x; i < hs; i += blockDim.x)
    acc += Bf16ToFloat(xrow[i]) * Bf16ToFloat(grow[i]);
  s_part[threadIdx.x] = acc;
  __syncthreads();
  for (int off = blockDim.x / 2; off > 0; off >>= 1) {
    if (threadIdx.x < off) s_part[threadIdx.x] += s_part[threadIdx.x + off];
    __syncthreads();
  }
  if (threadIdx.x == 0) s_gate = 1.0f / (1.0f + __expf(-s_part[0]));
  __syncthreads();
  return s_gate;
}

// Two blocks own SwiGLU. The third can compute the independent gate as
// soon as the router has finished reading the projection scratch.
__global__ void SharedRow35(const uint16_t* gu, uint16_t* swiglu,
                            const uint16_t* x, const uint16_t* weights,
                            float* gate) {
  static_assert(kBlock == 256);
  if (blockIdx.x == 2) {
    const float value = SharedGate(x, weights, 2048);
    if (threadIdx.x == 0) *gate = value;
    return;
  }
  const int c = blockIdx.x * kBlock + threadIdx.x;
  const float g = Bf16ToFloat(gu[c]);
  const float u = Bf16ToFloat(gu[512 + c]);
  const float sig = 1.0f / (1.0f + __expf(-g));
  swiglu[c] = FloatToBf16((g * sig) * u);
}

__global__ void CombineRow35(const float* routed, const uint16_t* shared_down,
                             const float* gate, uint16_t* y) {
  const int c = blockIdx.x * kBlock + threadIdx.x;
  y[c] = FloatToBf16(routed[c] + *gate * Bf16ToFloat(shared_down[c]));
}

// y[t, c] = routed[t, c] + sigmoid(dot(x[t], gate_scalar)) * shared_down[t, c].
__global__ void MoECombineKernel(const float* __restrict__ routed,
                                 const uint16_t* __restrict__ shared_down,
                                 const uint16_t* __restrict__ x,
                                 const uint16_t* __restrict__ gate_scalar,
                                 uint16_t* __restrict__ y, int T, int hs) {
  const int t = blockIdx.x;
  if (t >= T) return;
  const float gate = SharedGate(x + static_cast<size_t>(t) * hs, gate_scalar,
                                hs);
  const float* rrow = routed + static_cast<size_t>(t) * hs;
  const uint16_t* sdrow = shared_down + static_cast<size_t>(t) * hs;
  uint16_t* yrow = y + static_cast<size_t>(t) * hs;
  for (int c = threadIdx.x; c < hs; c += blockDim.x) {
    const float v = rrow[c] + gate * Bf16ToFloat(sdrow[c]);
    yrow[c] = FloatToBf16(v);
  }
}

Status CheckGemm(const Bf16GemmResult& r) {
  if (r.status != CUBLAS_STATUS_SUCCESS || !r.has_algo) {
    return Status::Fail(std::string("Bf16Gemm failed (status=") +
                        std::to_string((int)r.status) + ")");
  }
  return Status();
}

}  // namespace

#ifndef Q4T_MOE_REPLAY_DIAGNOSTIC
void MoEExtraWeights::Free() {
  shared_stream.reset();
  if (gate) cudaFree(gate);
  if (shared_gu) cudaFree(shared_gu);
  if (shared_down) cudaFree(shared_down);
  if (shared_gate_scalar) cudaFree(shared_gate_scalar);
  shared_gu_fp8.Free();
  shared_down_fp8.Free();
  gate = shared_gu = shared_down = shared_gate_scalar = nullptr;
}

Status LoadMoEExtra(const io::WeightLoader& loader, const std::string& prefix,
                    int E, int hs, int shared_is, MoEExtraWeights* out,
                    cudaStream_t stream) {
  if (E <= 0 || hs <= 0 || shared_is <= 0) return Status::Fail("bad dims");
  out->E = E;
  out->hs = hs;
  out->shared_is = shared_is;

  auto alloc = [](uint16_t** p, size_t bytes) -> Status {
    if (cudaMalloc(reinterpret_cast<void**>(p), bytes) != cudaSuccess)
      return Status::Fail("cudaMalloc failed");
    return Status();
  };
  auto load = [&loader, stream](const std::string& name, uint16_t* dst,
                                size_t bytes) -> Status {
    return loader.LoadTensorToDevice(name, dst, bytes, stream);
  };

  Status s;
  if (!(s = alloc(&out->gate, static_cast<size_t>(E) * hs * sizeof(uint16_t))))
    return s;
  if (!(s = alloc(&out->shared_gu,
                  static_cast<size_t>(2 * shared_is) * hs * sizeof(uint16_t))))
    return s;
  if (!(s = alloc(&out->shared_down,
                  static_cast<size_t>(hs) * shared_is * sizeof(uint16_t))))
    return s;
  if (!(s = alloc(&out->shared_gate_scalar, hs * sizeof(uint16_t)))) return s;

  if (!(s = load(prefix + ".gate.weight", out->gate,
                 static_cast<size_t>(E) * hs * sizeof(uint16_t))))
    return s;
  // shared_gu: gate rows first, then up rows.
  if (!(s = load(prefix + ".shared_expert.gate_proj.weight", out->shared_gu,
                 static_cast<size_t>(shared_is) * hs * sizeof(uint16_t))))
    return s;
  if (!(s = load(prefix + ".shared_expert.up_proj.weight",
                 out->shared_gu + static_cast<size_t>(shared_is) * hs,
                 static_cast<size_t>(shared_is) * hs * sizeof(uint16_t))))
    return s;
  if (!(s = load(prefix + ".shared_expert.down_proj.weight", out->shared_down,
                 static_cast<size_t>(hs) * shared_is * sizeof(uint16_t))))
    return s;
  if (!(s = load(prefix + ".shared_expert_gate.weight", out->shared_gate_scalar,
                 hs * sizeof(uint16_t))))
    return s;
  // FP8 (e4m3) decode shadows for the shared-expert projections (gated by
  // Q4T_FP8_PROJ). The router `gate` stays BF16 (exact top-k routing).
  if (!BuildFp8Shadow(out->shared_gu, 2 * shared_is, hs, &out->shared_gu_fp8,
                      Fp8Part::kMoeShared, stream))
    return Status::Fail("shared_gu FP8 shadow");
  if (!BuildFp8Shadow(out->shared_down, hs, shared_is, &out->shared_down_fp8,
                      Fp8Part::kMoeShared, stream))
    return Status::Fail("shared_down FP8 shadow");
  if (stream != nullptr && cudaStreamSynchronize(stream) != cudaSuccess)
    return Status::Fail("stream sync failed");
  return Status();
}

size_t MoEForwardWorkspaceBytes(int T, int k, int hs, int moe_is, int shared_is,
                                int E) {
  const size_t routed = quant::MoEWorkspace::RequiredBytes(T, k, hs, moe_is);
  size_t scratch = 0;
  scratch += static_cast<size_t>(T) * E * sizeof(uint16_t);  // router logits
  scratch += static_cast<size_t>(T) * k * sizeof(int32_t);  // expert_ids
  scratch += static_cast<size_t>(T) * k * sizeof(float);  // router_w
  scratch += static_cast<size_t>(T) * hs * sizeof(float);  // routed y (f32)
  scratch += static_cast<size_t>(T) * (2 * shared_is) * sizeof(uint16_t);  // gu
  scratch += static_cast<size_t>(T) * shared_is * sizeof(uint16_t);  // swiglu
  scratch += static_cast<size_t>(T) * hs * sizeof(uint16_t);  // shared_down
  // 8-byte alignment padding. NOTE: parentheses are required — `+` binds
  // tighter than `&`, so without them this miscomputes to a tiny value.
  return ((routed + 7) & ~size_t(7)) + ((scratch + 7) & ~size_t(7));
}

#endif  // !Q4T_MOE_REPLAY_DIAGNOSTIC

#ifdef Q4T_MOE_REPLAY_DIAGNOSTIC
#define Q4T_MOE_FORWARD_NAME MoEForwardReplayImpl
#else
#define Q4T_MOE_FORWARD_NAME MoEForward
#endif

Status Q4T_MOE_FORWARD_NAME(const uint16_t* x, const quant::MoEWeightLayout& routed,
                  const MoEExtraWeights& extra, uint16_t* y, int T, int k,
                  void* workspace, size_t workspace_bytes, void* gemm_ws,
                  size_t gemm_ws_bytes, cudaStream_t stream,
                  trace::RouterCollector* trace, int layer_id,
                  const quant::MoEResidency* residency,
                  MoEForwardDiagnostics* diagnostics
#ifdef Q4T_MOE_REPLAY_DIAGNOSTIC
                  , const int32_t* replay_ids
#else
                  , std::span<uint8_t> decode_scratch
#endif
                  ) {
#ifdef Q4T_MOE_REPLAY_DIAGNOSTIC
  const std::span<uint8_t> decode_scratch;
#endif
  if (diagnostics) *diagnostics = {};
  const int hs = extra.hs;
  const int E = extra.E;
  const int shared_is = extra.shared_is;
  if (T <= 0) return Status();
  if (k <= 0 || k > 16) return Status::Fail("k out of range");
  if (workspace_bytes < MoEForwardWorkspaceBytes(T, k, hs, routed.moe_is,
                                                 shared_is, E)) {
    return Status::Fail("workspace too small");
  }

  // Carve workspace: routed region first, then scratch.
  uint8_t* base = static_cast<uint8_t*>(workspace);
  const size_t routed_bytes = quant::MoEWorkspace::RequiredBytes(T, k, hs,
                                                                 routed.moe_is);
  uint8_t* routed_ws = base;
  uint8_t* scratch = base + ((routed_bytes + 7) & ~size_t(7));

  uint16_t* d_logits = reinterpret_cast<uint16_t*>(scratch);
  scratch += static_cast<size_t>(T) * E * sizeof(uint16_t);
  int32_t* d_eid = reinterpret_cast<int32_t*>(scratch);
  scratch += static_cast<size_t>(T) * k * sizeof(int32_t);
  float* d_rw = reinterpret_cast<float*>(scratch);
  scratch += static_cast<size_t>(T) * k * sizeof(float);
  float* d_routed = reinterpret_cast<float*>(scratch);
  scratch += static_cast<size_t>(T) * hs * sizeof(float);
  uint16_t* d_gu = reinterpret_cast<uint16_t*>(scratch);
  scratch += static_cast<size_t>(T) * (2 * shared_is) * sizeof(uint16_t);
  uint16_t* d_swiglu = reinterpret_cast<uint16_t*>(scratch);
  scratch += static_cast<size_t>(T) * shared_is * sizeof(uint16_t);
  uint16_t* d_shared_down = reinterpret_cast<uint16_t*>(scratch);
  scratch += static_cast<size_t>(T) * hs * sizeof(uint16_t);

  Status s;
  // 1. The resident 35B single-row path can also produce d_gu here.
  // Its scratch is disjoint from the router and the routed expert workspace.
  const bool joint = OrderedProjectionScope::Enabled() && !residency &&
                     T == 1 && hs == 2048 && E == 256 && k == 8 &&
                     shared_is == 512;
  const auto* side = joint && !trace && !diagnostics && !decode_scratch.empty()
                         ? extra.shared_stream.get()
                         : nullptr;
  if (joint) {
    if (!OrderedMoeRow(x, extra.gate, extra.shared_gu, d_logits, d_gu, stream))
      return Status::Fail("ordered MoE input projection launch failed");
  } else {
    s = CheckGemm(Bf16Gemm(x, extra.gate, d_logits, T, E, hs, 1.0f, 0.0f,
                           gemm_ws, gemm_ws_bytes, stream));
    if (!s.ok()) return s;
  }
  // 2. top-k + softmax.
#ifdef Q4T_MOE_REPLAY_DIAGNOSTIC
  if (replay_ids) {
    RouterReplayKernel<<<T, 1, 0, stream>>>(d_logits, replay_ids, d_eid, d_rw,
                                           E, k);
  } else
#endif
  if (side) {
    RouterRow35<<<1, 32, 0, stream>>>(d_logits, d_eid, d_rw);
  } else {
    RouterTopkKernel<<<T, kBlock, 0, stream>>>(d_logits, d_eid, d_rw, T, E, k);
  }
  if (cudaGetLastError() != cudaSuccess) return Status::Fail("topk launch");
  if (trace) {
    s = trace->CaptureLayer(layer_id, d_eid, T, k, stream);
    if (!s.ok()) return s;
  }
  DumpRouterTopk(d_eid, d_rw, T, k);
  // 2b/3. Routed experts (NVFP4). In slot mode the router's full E expert
  //     IDs must be mapped to the layer's C resident slots; missing experts
  //     load on demand, stream-ordered after every earlier GEMM that read the
  //     evicted slot and before any GEMM that reads the new one (see
  //     moe_residency.h). The trace above already captured the ORIGINAL ids.
  if (residency) {
    const int chunk_order_mode = MoEChunkOrderMode();
    if (chunk_order_mode < 0)
      return Status::Fail("Q4T_MOE_CHUNK_ORDER must be 0 or 1");
    const int partition_mode = MoEPartitionMode();
    if (partition_mode < 0)
      return Status::Fail("Q4T_MOE_PARTITION must be 0 or 1");
    if (partition_mode == 1 && chunk_order_mode != 0) {
      return Status::Fail("Q4T_MOE_PARTITION requires chunk order 0");
    }
    if (diagnostics) diagnostics->partition_requested = partition_mode == 1;
    const int C = residency->Slots();
    if (C < k) return Status::Fail("residency slots below top-k");
    struct RoutingReadback {
      std::vector<int32_t> ids;
      std::vector<float> weights;
    };
    io::PendingHostStorage<RoutingReadback> readback(stream);
    auto& ids_h = readback.Get().ids;
    auto& rw_h = readback.Get().weights;
    ids_h.resize(static_cast<size_t>(T) * k);
    rw_h.resize(static_cast<size_t>(T) * k);
    const bool tim = residency->TimingEnabled();
    const auto t_d2h =
        tim ? std::chrono::steady_clock::now()
            : std::chrono::steady_clock::time_point{};
    readback.MarkPending();
    if (cudaMemcpyAsync(ids_h.data(), d_eid,
                        ids_h.size() * sizeof(int32_t),
                        cudaMemcpyDeviceToHost, stream) != cudaSuccess)
      return Status::Fail("residency D2H expert ids");
    if (cudaMemcpyAsync(rw_h.data(), d_rw, rw_h.size() * sizeof(float),
                        cudaMemcpyDeviceToHost, stream) != cudaSuccess)
      return Status::Fail("residency D2H router weights");
    if (!readback.Drain().ok())
      return Status::Fail("residency stream sync");
    if (tim) {
      residency->RecordD2HSync(static_cast<uint64_t>(
          std::chrono::duration_cast<std::chrono::nanoseconds>(
              std::chrono::steady_clock::now() - t_d2h)
              .count()));
    }

    for (int i = 0; i < static_cast<int>(ids_h.size()); ++i) {
      if (ids_h[i] < 0 || ids_h[i] >= E) {
        return Status::Fail("residency expert id out of range");
      }
    }

    // Cluster tokens by expert-set similarity before partitioning. The
    // grouped GEMM computes each token's full top-k sum in the router's
    // top-k order regardless of token order, and results scatter back to the
    // original token rows. New sub-chunk shapes still require a numerical
    // contract, especially when a singleton uses the direct decode dispatch.
    // The candidate and original partition share this exact lex tie order.
    std::vector<int32_t> order(T);
    std::iota(order.begin(), order.end(), 0);
    std::vector<int32_t> keys(static_cast<size_t>(T) * k);
    for (int t = 0; t < T; ++t) {
      int32_t* key = keys.data() + static_cast<size_t>(t) * k;
      for (int j = 0; j < k; ++j) {
        key[j] = ids_h[static_cast<size_t>(t) * k + j];
      }
      std::sort(key, key + k);
    }
    std::sort(order.begin(), order.end(),
              [&](int a, int b) {
                const int32_t* ka = keys.data() + static_cast<size_t>(a) * k;
                const int32_t* kb = keys.data() + static_cast<size_t>(b) * k;
                return std::lexicographical_compare(ka, ka + k, kb, kb + k);
              });

    // Partition the (sorted) tokens into sub-chunks whose distinct
    // NON-protected expert set fits the dynamic capacity. Resolve keeps at
    // most that many experts loadable at once; protected hot slots are always
    // resident and never evicted, so they do not count. Each token belongs to
    // exactly one sub-chunk, so every token's routed sum is unchanged.
    const int D =
        residency->HotProtected() ? C - residency->ProtectedCount() : C;
    std::vector<std::vector<int32_t>> chunks;
    bool partition_applied = false;
    bool partition_fallback = false;
    PartitionCounters partition_counters;
    const char* partition_reason = T == 1 ? "decode" : "unsupported";
    if (partition_mode == 1 &&
        MoEPartitionSupported(T, E, D, k, residency->HotProtected())) {
      try {
        auto result = PlanMoEPartition(E, D, k, residency->HotProtected(),
                                       ids_h, order);
        chunks = std::move(result.chunks);
        partition_counters = result.counters;
        partition_fallback = result.fallback;
        partition_applied = !result.fallback;
        partition_reason = result.fallback ? "budget" : "candidate";
      } catch (const std::exception& error) {
        return Status::Fail(std::string("MoE partition rejected: ") +
                            error.what());
      }
    }
    if (chunks.empty()) {
      std::vector<uint8_t> in_set(E, 0);
      std::vector<int32_t> cur;
      int distinct = 0;
      auto flush = [&]() {
        if (cur.empty()) return;
        int actual = 0;
        {
          std::vector<uint8_t> chk(E, 0);
          for (int tt : cur)
            for (int jj = 0; jj < k; ++jj) {
              const int e = ids_h[static_cast<size_t>(tt) * k + jj];
              if (!chk[e]) {
                chk[e] = 1;
                ++actual;
              }
            }
        }
        std::fprintf(stderr,
                     "[q4t][residency][diag] layer=%d flush size=%zu "
                     "book=%d actual=%d\n",
                     layer_id, cur.size(), distinct, actual);
        chunks.push_back(std::move(cur));
        cur.clear();
        std::fill(in_set.begin(), in_set.end(), 0);
        distinct = 0;
      };
      for (int oi = 0; oi < T; ++oi) {
        const int t = order[oi];
        std::vector<int> fresh;
        for (int j = 0; j < k; ++j) {
          const int e = ids_h[static_cast<size_t>(t) * k + j];
          if (!in_set[e]) {
            in_set[e] = 1;
            fresh.push_back(e);
          }
        }
        if (distinct + static_cast<int>(fresh.size()) > D) {
          for (int e : fresh) in_set[e] = 0;  // roll back the probe
          if (!cur.empty()) flush();
          // The flush emptied the bookkeeping: re-probe against the NEW
          // chunk, or experts shared with the previous chunk are missed and
          // the chunk's true distinct set can exceed D (observed: book=256
          // actual=257 at C=256, PlanResolve capacity failure).
          fresh.clear();
          for (int j = 0; j < k; ++j) {
            const int e = ids_h[static_cast<size_t>(t) * k + j];
            if (!in_set[e]) {
              in_set[e] = 1;
              fresh.push_back(e);
            }
          }
          distinct += static_cast<int>(fresh.size());
        } else {
          distinct += static_cast<int>(fresh.size());
        }
        cur.push_back(t);
        if (oi % 64 == 63) {
          int cnt = 0;
          std::vector<uint8_t> chk(E, 0);
          for (int tt : cur)
            for (int jj = 0; jj < k; ++jj) {
              const int e = ids_h[static_cast<size_t>(tt) * k + jj];
              if (!chk[e]) {
                chk[e] = 1;
                ++cnt;
              }
            }
          if (cnt != distinct || cnt > D) {
            std::fprintf(stderr,
                         "[q4t][residency][diag] layer=%d oi=%d t=%d "
                         "INVARIANT BROKEN book=%d actual=%d D=%d\n",
                         layer_id, oi, t, distinct, cnt, D);
          }
        }
      }
      if (!cur.empty()) flush();
    }

    size_t singleton_chunks = 0;
    for (const auto& chunk : chunks) singleton_chunks += chunk.size() == 1;
    if (diagnostics) {
      diagnostics->partition_applied = partition_applied;
      diagnostics->partition_fallback = partition_fallback;
      diagnostics->chunks = chunks.size();
      diagnostics->singleton_chunks = singleton_chunks;
    }
    if (partition_mode == 1) {
      std::fprintf(
          stderr,
          "[q4t][residency][partition] layer=%d T=%d "
          "policy=min_new_csr_v1 requested=1 applied=%d fallback=%d "
          "reason=%s chunks=%zu singleton_chunks=%zu "
          "work_used=%llu work_budget=%llu metadata_bytes=%llu\n",
          layer_id, T, partition_applied, partition_fallback,
          partition_reason, chunks.size(), singleton_chunks,
          static_cast<unsigned long long>(partition_counters.work_used),
          static_cast<unsigned long long>(partition_counters.work_budget),
          static_cast<unsigned long long>(
              partition_counters.metadata_payload_bytes));
    }

    // Multi-sub-chunk pipeline: per sub-chunk, commit its staged experts
    // (H2D stream-ordered after the previous sub-chunk's GEMM, so evicting a
    // slot is safe), gather its rows, run the grouped GEMM, scatter the
    // result back. While the GPU runs sub-chunk j's GEMM, the host stages
    // sub-chunk j+1's missing experts (NVMe read + swizzle) in parallel, so
    // the next commit finds them ready.
    const size_t xsub_b = static_cast<size_t>(T) * hs * sizeof(uint16_t);
    const size_t ysub_b = static_cast<size_t>(T) * hs * sizeof(float);
    const size_t idsub_b = static_cast<size_t>(T) * k * sizeof(int32_t);
    const size_t idx_b = static_cast<size_t>(T) * sizeof(int32_t);
    struct SubBuf {
      uint8_t* p = nullptr;
      cudaStream_t s;
      ~SubBuf() {
        if (p) cudaFreeAsync(p, s);
      }
    } buf{nullptr, stream};
    if (cudaMallocAsync(&buf.p, xsub_b + ysub_b + 2 * idsub_b + idx_b,
                        stream) != cudaSuccess)
      return Status::Fail("residency sub-chunk buffers");
    uint16_t* d_xsub = reinterpret_cast<uint16_t*>(buf.p);
    float* d_ysub = reinterpret_cast<float*>(buf.p + xsub_b);
    int32_t* d_idsub =
        reinterpret_cast<int32_t*>(buf.p + xsub_b + ysub_b);
    float* d_rwsub =
        reinterpret_cast<float*>(buf.p + xsub_b + ysub_b + idsub_b);
    int32_t* d_tokidx =
        reinterpret_cast<int32_t*>(buf.p + xsub_b + ysub_b + 2 * idsub_b);
    if (cudaMemsetAsync(d_routed, 0,
                        static_cast<size_t>(T) * hs * sizeof(float),
                        stream) != cudaSuccess)
      return Status::Fail("memset routed");

    struct Sub {
      const std::vector<int32_t>* toks = nullptr;
      std::vector<int32_t> slots;  // slot id per (token, top-k) entry
      quant::MoEResidency::LoadPlan plan;
    };
    std::vector<Sub> subs(chunks.size());
    for (size_t j = 0; j < chunks.size(); ++j) {
      subs[j].toks = &chunks[j];
      subs[j].slots.resize(chunks[j].size() * static_cast<size_t>(k));
    }
    auto plan_sub = [&](size_t j) -> Status {
      const auto& toks = *subs[j].toks;
      const int T_sub = static_cast<int>(toks.size());
      std::vector<int32_t> exp_sub(static_cast<size_t>(T_sub) * k);
      for (int i = 0; i < T_sub; ++i) {
        const size_t base = static_cast<size_t>(toks[i]) * k;
        for (int jj = 0; jj < k; ++jj) {
          exp_sub[static_cast<size_t>(i) * k + jj] = ids_h[base + jj];
        }
      }
      // Existing counters classify the sub-chunk shape. A singleton inside
      // prefill also counts here; these are not whole-request phase totals.
      return residency->PlanResolve(exp_sub.data(), T_sub * k,
                                    subs[j].slots.data(), &subs[j].plan,
                                    T_sub == 1);
    };

    {
      int maxd = 0;
      // Phase C diagnostic (2026-10-02): per-chunk distinct expert sets and
      // the overlap between adjacent chunks. overlap(j,j+1) = experts in
      // both; new(j+1) = experts in j+1 not in j (the reload pressure if the
      // resident set tracks chunk j). Prints one compact line per layer.
      std::vector<std::vector<uint8_t>> sets(chunks.size(),
                                            std::vector<uint8_t>(E, 0));
      std::vector<int> dcount(chunks.size(), 0);
      for (size_t j = 0; j < chunks.size(); ++j) {
        for (int tt : chunks[j])
          for (int jj = 0; jj < k; ++jj) {
            const int e = ids_h[static_cast<size_t>(tt) * k + jj];
            if (!sets[j][e]) {
              sets[j][e] = 1;
              ++dcount[j];
            }
          }
        if (dcount[j] > maxd) maxd = dcount[j];
      }
      std::string ov, nw;
      for (size_t j = 1; j < chunks.size(); ++j) {
        int o = 0, n = 0;
        for (int e = 0; e < E; ++e) {
          if (sets[j][e] && sets[j - 1][e]) ++o;
          if (sets[j][e] && !sets[j - 1][e]) ++n;
        }
        ov += std::to_string(o);
        nw += std::to_string(n);
        if (j + 1 < chunks.size()) {
          ov += ",";
          nw += ",";
        }
      }
      std::fprintf(stderr,
                   "[q4t][residency][diag] layer=%d T=%d D=%d chunks=%zu "
                   "max_distinct=%d resident_before=%d overlap=%s "
                   "new=%s chunk_order=%d diag_order=%s partition=%d\n",
                   layer_id, T, D, chunks.size(), maxd,
                   residency->ResidentCount(), ov.c_str(), nw.c_str(),
                   chunk_order_mode,
                   partition_applied ? "min_new_partition"
                                     : "original_partition",
                   partition_mode);
    }
    // Keep Sub indexed by its ORIGINAL chunk: token rows, slot storage and
    // load plan always describe the same chunk, even for unequal chunk sizes.
    // Membership is computed once; selection reads the live residency after
    // the preceding LoadPhase1 worker barrier, without a new CUDA sync.
    const bool reorder_chunks =
        chunk_order_mode == 1 && T > 1 && chunks.size() > 1;
    MoEChunkOrderSelector chunk_selector;
    if (reorder_chunks) {
      chunk_selector.Init(chunks.size(), E);
      for (size_t j = 0; j < chunks.size(); ++j) {
        for (int token : chunks[j]) {
          for (int jj = 0; jj < k; ++jj) {
            chunk_selector.AddExpert(
                j, ids_h[static_cast<size_t>(token) * k + jj]);
          }
        }
      }
    }
    auto select_chunk = [&](size_t original) -> size_t {
      if (!reorder_chunks) return original;
      return chunk_selector.SelectNext(
          C, [&](int slot) { return residency->SlotExpert(slot); });
    };
    size_t current = select_chunk(0);
    if (current >= subs.size())
      return Status::Fail("residency chunk selection exhausted");
    Status ps = plan_sub(current);
    if (!ps.ok()) return ps;
    ps = residency->LoadPhase1(subs[current].plan);
    if (!ps.ok()) return ps;
    for (size_t j = 0; j < chunks.size(); ++j) {
      Sub& sub = subs[current];
      const auto& toks = *sub.toks;
      const int T_sub = static_cast<int>(toks.size());
      // Commit sub-chunk j's staged chunks (H2D after sub-chunk j-1's GEMM,
      // before sub-chunk j's GEMM). The stage-ahead below commits sub-chunk
      // j fully during the previous iteration, so this only does work for
      // j = 0.
      while (!sub.plan.fully_committed()) {
        s = residency->LoadPhase2(sub.plan, stream);
        if (!s.ok()) return s;
        ps = residency->LoadPhase1(sub.plan);
        if (!ps.ok()) return ps;
      }
      std::vector<float> rw_sub(static_cast<size_t>(T_sub) * k);
      for (int i = 0; i < T_sub; ++i) {
        const size_t base = static_cast<size_t>(toks[i]) * k;
        for (int jj = 0; jj < k; ++jj) {
          rw_sub[static_cast<size_t>(i) * k + jj] = rw_h[base + jj];
        }
      }
      // Snapshot all three sources; the event covers uploads and early exits.
      // GPU buffers remain ordered by the caller stream and buf's async free.
      MetadataUploadBatch uploads;
      s = uploads.Begin(stream);
      if (!s.ok()) return s;
      s = uploads.Copy(d_tokidx, toks.data(),
                       static_cast<size_t>(T_sub) * sizeof(int32_t));
      if (!s.ok()) return s;
      const int total = T_sub * hs;
      GatherTokenRowsKernel<<<(total + kBlock - 1) / kBlock, kBlock, 0,
                              stream>>>(x, d_tokidx, T_sub, hs, d_xsub);
      if (cudaGetLastError() != cudaSuccess)
        return Status::Fail("residency gather launch");
      s = uploads.Copy(d_idsub, sub.slots.data(),
                       sub.slots.size() * sizeof(int32_t));
      if (!s.ok()) return s;
      s = uploads.Copy(d_rwsub, rw_sub.data(), rw_sub.size() * sizeof(float));
      if (!s.ok()) return s;
      s = uploads.Finish();
      if (!s.ok()) return s;
      if (cudaMemsetAsync(d_ysub, 0,
                          static_cast<size_t>(T_sub) * hs * sizeof(float),
                          stream) != cudaSuccess)
        return Status::Fail("residency memset sub-chunk out");
      // Slot-mode loads/evictions are stream-ordered on the caller's stream;
      // the GEMM must therefore run single-stream (Q4T_MOE_STREAMS=1,
      // enforced at model load) or its extra streams would read a slot
      // before its load H2D lands or after it is evicted.
      // Decode (T_sub == 1) uses the fixed-shape device decode path
      // directly. MoERoutedForward's dispatch for that path requires
      // E == 512, which the C-slot layout (E == C) does not satisfy, so
      // routing slot-mode decode through it would fall back to the
      // host-orchestrated grouped GEMM (measured ~4x slower per token).
      // The device decode kernel itself is generic in E (its per-expert
      // stride is a constant, not derived from weights.E), so it is safe
      // to call it directly with the C-slot layout and slot IDs. GEMM
      // (moe_gemm.cu) is frozen for this goal; the dispatch therefore
      // lives in the residency layer (see the GEMM-freeze scope in
      // docs/MOE_RESIDENCY_PLAN_2026-09-30.md).
      if (T_sub == 1 && k == 10 && routed.hs == 2560 &&
          routed.moe_is == 640) {
        quant::MoEWorkspace ws;
        const int R = k;  // M == 1
        ws.a_packed_bytes = static_cast<size_t>(R) * (routed.hs / 2);
        ws.a_sf_bytes = quant::SfBufferSize(R, routed.hs);
        ws.gu_out_bytes =
            static_cast<size_t>(R) * (2 * routed.moe_is) * sizeof(uint16_t);
        ws.dn_out_bytes = static_cast<size_t>(R) * routed.hs * sizeof(uint16_t);
        ws.Init(static_cast<uint8_t*>(routed_ws));
        s = quant::MoEDeviceDecode(d_xsub, d_idsub, d_rwsub, d_ysub, routed,
                                   ws, gemm_ws, gemm_ws_bytes, stream);
        if (s.ok() && diagnostics) {
          ++diagnostics->actual_singleton_dispatches;
        }
      } else {
        s = quant::MoERoutedForward(d_xsub, d_idsub, d_rwsub, d_ysub,
                                   routed, routed_ws, gemm_ws,
                                   gemm_ws_bytes, T_sub, k, stream);
      }
      if (!s.ok()) return s;
      ScatterTokenRowsKernel<<<(total + kBlock - 1) / kBlock, kBlock, 0,
                               stream>>>(d_ysub, d_tokidx, T_sub, hs,
                                         d_routed);
      if (cudaGetLastError() != cudaSuccess)
        return Status::Fail("residency scatter launch");
      if (diagnostics) {
        ++diagnostics->actual_executed_chunks;
        diagnostics->executed_token_rows.insert(
            diagnostics->executed_token_rows.end(), toks.begin(), toks.end());
      }
      s = uploads.Drain();
      if (!s.ok()) return s;
      // Stage sub-chunk j+1 while the GPU runs sub-chunk j's GEMM: stage
      // chunk 0, then commit + stage the remaining chunks. Their H2Ds are
      // stream-ordered after sub-chunk j's GEMM, so any slot eviction is
      // safe for sub-chunk j.
      if (j + 1 < chunks.size()) {
        current = select_chunk(j + 1);
        if (current >= subs.size())
          return Status::Fail("residency chunk selection exhausted");
        ps = plan_sub(current);
        if (!ps.ok()) return ps;
        ps = residency->LoadPhase1(subs[current].plan);
        if (!ps.ok()) return ps;
        while (!subs[current].plan.fully_committed()) {
          s = residency->LoadPhase2(subs[current].plan, stream);
          if (!s.ok()) return s;
          ps = residency->LoadPhase1(subs[current].plan);
          if (!ps.ok()) return ps;
        }
      }
    }
  } else {
    // 3. routed experts (NVFP4).
    if (cudaMemsetAsync(d_routed, 0,
                        static_cast<size_t>(T) * hs * sizeof(float),
                        stream) != cudaSuccess)
      return Status::Fail("memset routed");
    // The router has consumed d_logits before the input fence. Reuse its
    // aligned storage for the gate. Routed GEMMs only see ids and weights.
    // Return all side writes to the caller before reusing layer scratch.
    struct Drain {
      cudaStream_t stream = nullptr;
      ~Drain() {
        if (stream) cudaStreamSynchronize(stream);
      }
    } pending;
    if (side) {
      if (cudaEventRecord(side->input, stream) != cudaSuccess ||
          cudaStreamWaitEvent(side->stream, side->input, 0) != cudaSuccess)
        return Status::Fail("shared expert input fence failed");
      pending.stream = side->stream;
      SharedRow35<<<3, kBlock, 0, side->stream>>>(
          d_gu, d_swiglu, x, extra.shared_gate_scalar,
          reinterpret_cast<float*>(d_logits));
      if (cudaGetLastError() != cudaSuccess ||
          !OrderedProjection(d_swiglu, extra.shared_down, d_shared_down, 1,
                             hs, shared_is, side->stream) ||
          cudaEventRecord(side->output, side->stream) != cudaSuccess)
        return Status::Fail("shared expert submission failed");
    }
    s = quant::MoERoutedForward(x, d_eid, d_rw, d_routed, routed, routed_ws,
                                gemm_ws, gemm_ws_bytes, T, k, stream,
                                joint ? decode_scratch : std::span<uint8_t>{});
    if (!s.ok()) return s;
    if (side) {
      if (cudaStreamWaitEvent(stream, side->output, 0) != cudaSuccess)
        return Status::Fail("shared expert output fence failed");
      pending.stream = nullptr;
      static const bool announced = [] {
        std::fprintf(stderr, "[shared-expert] single-row ordered side stream\n");
        std::fprintf(stderr, "[router-row] experts=256 top=8 gate=side\n");
        return true;
      }();
      (void)announced;
    }
  }
  // 4. shared gate/up. The down-projection output is dead until
  // after SwiGLU. It holds twice the width needed by the study audit.
  if (!residency && T >= 128 && T <= 8192 && hs == 2048 &&
      shared_is == 512 && E == 256 && k == 8 &&
      OrderedProjectionScope::Enabled() && StudyPrefillEnabled()) {
    if (!StudyPrefillInput(x, extra.shared_gu, d_gu, d_shared_down, T,
                           2 * shared_is, gemm_ws, gemm_ws_bytes, stream,
                           layer_id))
      return Status::Fail("shared expert prefill input study failed");
  } else if (!joint) {
    s = CheckGemm(ProjGemm(x, extra.shared_gu, &extra.shared_gu_fp8, d_gu, T,
                           2 * shared_is, hs, 1.0f, 0.0f, gemm_ws,
                           gemm_ws_bytes, stream));
    if (!s.ok()) return s;
  }
  // 5 and 6. Serial SwiGLU and shared down unless already joined.
  if (!side) {
    const int total = T * shared_is;
    SwiGLUKernel<<<(total + kBlock - 1) / kBlock, kBlock, 0, stream>>>(
        d_gu, d_swiglu, T, shared_is);
    s = CheckGemm(ProjGemm(d_swiglu, extra.shared_down, &extra.shared_down_fp8,
                           d_shared_down, T, hs, shared_is, 1.0f, 0.0f, gemm_ws,
                           gemm_ws_bytes, stream));
    if (!s.ok()) return s;
  }
  // 7. combine.
  if (side) {
    CombineRow35<<<2048 / kBlock, kBlock, 0, stream>>>(
        d_routed, d_shared_down, reinterpret_cast<float*>(d_logits), y);
  } else {
    MoECombineKernel<<<T, kBlock, 0, stream>>>(d_routed, d_shared_down, x,
                                               extra.shared_gate_scalar, y, T,
                                               hs);
  }
  if (cudaGetLastError() != cudaSuccess) return Status::Fail("combine launch");
  return Status();
}

#undef Q4T_MOE_FORWARD_NAME

}  // namespace model
}  // namespace q4t
