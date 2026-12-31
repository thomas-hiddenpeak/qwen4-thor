// Private readback stream for a single staged prefix write.
#pragma once

#include <cuda_runtime_api.h>

#include <cstddef>
#include <utility>

namespace q4t::server::detail {

// Only after a clean preflight, a memory allocation error and no handle.
// A quota may refuse before calling CUDA. Never consume an unrelated fault.
inline cudaError_t PrefixAllocationFailure() noexcept {
  auto pending = cudaPeekAtLastError();
  if (pending == cudaErrorMemoryAllocation) pending = cudaGetLastError();
  if (pending != cudaSuccess && pending != cudaErrorMemoryAllocation)
    return pending;
  return cudaPeekAtLastError();
}

class PrefixReadback {
 public:
  PrefixReadback() = default;
  PrefixReadback(const PrefixReadback&) = delete;
  PrefixReadback& operator=(const PrefixReadback&) = delete;
  ~PrefixReadback() { Close(); }

  bool Copy(void* host, const void* state, size_t bytes) noexcept {
    if (error_ != cudaSuccess || exhausted_ || closed_) return false;
    if (!stream_ && !Open()) return false;
    error_ = cudaMemcpyAsync(host, state, bytes, cudaMemcpyDeviceToHost,
                             stream_);
    if (error_ == cudaSuccess) error_ = cudaStreamSynchronize(stream_);
    return error_ == cudaSuccess;
  }

  bool exhausted() const noexcept { return exhausted_; }

  cudaError_t Close() noexcept {
    closed_ = true;
    if (auto owned = std::exchange(stream_, nullptr)) {
      const auto status = cudaStreamDestroy(owned);
      if (error_ == cudaSuccess) error_ = status;
    }
    return error_;
  }

 private:
  bool Open() noexcept {
    // A prior failure cannot be attributed to this optional allocation.
    error_ = cudaPeekAtLastError();
    if (error_ != cudaSuccess) return false;
    cudaStream_t created = nullptr;
    error_ = cudaStreamCreateWithFlags(&created, cudaStreamNonBlocking);
    if (error_ == cudaSuccess) {
      if (!created) {
        error_ = cudaErrorInvalidValue;
        return false;
      }
      stream_ = created;
      return true;
    }

    // A failed create never transfers ownership, even if the driver
    // returned a handle. Do not destroy a potentially aliased stream.
    if (created || error_ != cudaErrorMemoryAllocation) return false;
    error_ = PrefixAllocationFailure();
    exhausted_ = error_ == cudaSuccess;
    return false;
  }

  cudaStream_t stream_ = nullptr;
  cudaError_t error_ = cudaSuccess;
  bool exhausted_ = false;
  bool closed_ = false;
};

}  // namespace q4t::server::detail
