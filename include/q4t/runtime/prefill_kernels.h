#pragma once

namespace q4t::runtime {
namespace detail {
// A short prompt chunk still uses prefill kernels. Keep the selection local
// to this worker so a concurrent decoder can select its own kernels.
inline thread_local bool prefill_kernels = false;
}  // namespace detail

inline bool UsePrefillKernels() { return detail::prefill_kernels; }

class PrefillKernelScope {
 public:
  explicit PrefillKernelScope(bool enabled)
      : previous_(detail::prefill_kernels) {
    detail::prefill_kernels = enabled;
  }
  ~PrefillKernelScope() { detail::prefill_kernels = previous_; }
  PrefillKernelScope(const PrefillKernelScope&) = delete;
  PrefillKernelScope& operator=(const PrefillKernelScope&) = delete;

 private:
  bool previous_;
};
}  // namespace q4t::runtime
