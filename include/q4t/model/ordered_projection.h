#pragma once

#include <cuda_runtime.h>

#include <cstdint>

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

// BF16 [m,k] times transposed [n,k]. Each dot uses FP32 RN in increasing
// channel order with a single BF16 rounding at the destination.
bool OrderedProjection(const uint16_t* x, const uint16_t* w, uint16_t* y, int m,
                       int n, int k, cudaStream_t stream);

// One 35B draft token, eight distinct router IDs in [0,256). Gate/up shares
// x[2048], down takes x[8,512]. Both outputs are in router slot order.
bool OrderedDraftExperts(const uint16_t* x, const uint16_t* w,
                         const int32_t* ids, uint16_t* y, bool down,
                         cudaStream_t stream);

// One or four normalized 35B HC rows, shared by [256,8192] down and [4,8192]
// injection. Both destinations hold raw BF16 projections, before gating.
bool OrderedHcPair(const uint16_t* x, const uint16_t* down_weight,
                   const uint16_t* inject_weight, uint16_t* down,
                   uint16_t* inject, cudaStream_t stream, int rows = 1);

}  // namespace q4t::model
