#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>
#include <span>

namespace q4t::model {

// Bind projection arithmetic to the model being forwarded on this host thread.
// Kept separate from prefill selection so decode and prefill agree. CUDA
// kernels receive the selected policy at launch, never a device-global flag.
class OrderedProjectionScope {
 public:
  explicit OrderedProjectionScope(bool enabled) : saved_(enabled_) {
    enabled_ = enabled;
  }
  ~OrderedProjectionScope() { enabled_ = saved_; }
  OrderedProjectionScope(const OrderedProjectionScope&) = delete;
  OrderedProjectionScope& operator=(const OrderedProjectionScope&) = delete;

  static bool Enabled() { return enabled_; }

  // The 35B residual path uses at most 8192 output channels. Leave vocabulary
  // scoring and the 128-wide sparse index score matrix on their own paths.
  static bool Applies(int n, int k) {
    return enabled_ && n > 0 && n <= 8192 && k >= 256;
  }

 private:
  static inline thread_local bool enabled_ = false;
  const bool saved_;
};

// Explicit 35B prefill experiment. The default ordered path stays intact.
bool StudyPrefillEnabled();
// One paired 35B row. The four branches share their channel within a
// warp. The caller supplies separate down, normalized and mixed buffers.
bool StudyHcRowMix(const uint16_t* down, const uint16_t* weight,
                   const uint16_t* normed, uint16_t* mixed,
                   cudaStream_t stream);
bool StudyHcUp(const uint16_t* x, const uint16_t* weight, uint16_t* y,
               int rows, void* scratch, size_t bytes, cudaStream_t stream,
               const uint16_t* normed, uint16_t* mixed, bool* fused);
bool StudyPrefillInput(const uint16_t* x, const uint16_t* weight, uint16_t* y,
                       uint16_t* check_temp, int rows, int width,
                       void* scratch, size_t bytes, cudaStream_t stream,
                       int layer);

// BF16 [m,k] times transposed [n,k]. Each dot uses FP32 RN in increasing
// channel order with a single BF16 rounding at the destination.
bool OrderedProjection(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                       int n, int k, cudaStream_t stream);

enum class HcPairOutput { kRaw, kActivated };

// One normalized 35B HC row, shared by [256,8192] down and [4,8192]
// injection. Optional SiLU and 2 * sigmoid follow BF16 projection rounding
// and division by the four branches. Diagnostics need both raw outputs.
// An optional read-only [8192,256] up matrix can be hinted into L2.
bool OrderedHcPair(const uint16_t* x, const uint16_t* down_weight,
                   const uint16_t* inject_weight, uint16_t* down,
                   uint16_t* inject, cudaStream_t stream,
                   std::span<const uint16_t> up = {},
                   HcPairOutput result = HcPairOutput::kRaw);

// One 35B GDN token. All four projections share a BF16 [2048] input.
// Weights are row-major. Outputs hold 8192, 4096, 32 and 32 raw values.
bool OrderedGdnRow(const uint16_t* x, const uint16_t* qkv_weight,
                   const uint16_t* z_weight, const uint16_t* a_weight,
                   const uint16_t* b_weight, uint16_t* qkv, uint16_t* z,
                   uint16_t* a, uint16_t* b, cudaStream_t stream);

// One 35B MoE input row. Produce all 256 BF16 router logits and the
// independent 512 + 512 shared expert values before top-k and SwiGLU.
bool OrderedMoeRow(const uint16_t* x, const uint16_t* router,
                   const uint16_t* shared_gu, uint16_t* logits,
                   uint16_t* gate_up, cudaStream_t stream);

// One 35B shared down projection [2048,512]. Round each ordered dot to
// BF16 before combining it with the scalar gate and the routed FP32 row.
bool OrderedMoeFinish(const uint16_t* x, const uint16_t* w,
                      const float* routed, const float* gate, uint16_t* y,
                      cudaStream_t stream);

// One 35B attention token. The index weights contain 512 query rows
// followed by 128 key rows. All five outputs are independent BF16 ranges.
bool OrderedQsaRow(const uint16_t* x, const uint16_t* qg_weight,
                   const uint16_t* k_weight, const uint16_t* v_weight,
                   const uint16_t* index_weight, uint16_t* qg, uint16_t* k,
                   uint16_t* v, uint16_t* iq, uint16_t* ik, cudaStream_t stream);

}  // namespace q4t::model
