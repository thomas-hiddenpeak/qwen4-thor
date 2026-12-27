#pragma once

#include <cuda_runtime.h>

#include <array>
#include <cstdio>

#include "q4t/d2/pool.h"
#include "q4t/runtime/device_memory.h"

namespace q4t::d2 {
// Only used by the isolated explicit-slot build. All operations run under
// model_mu_ on the legacy default stream. cudaMalloc/free go through the
// engine's existing reservation and quota wrappers.
class CudaPages {
 public:
  CudaPages(std::array<int*, kLayers> tables, int stride)
      : tables_(tables), stride_(stride) {
    addresses_.reserve(Pages(stride));
  }
  ~CudaPages() {
    if (last_) cudaEventDestroy(last_);
  }
  bool Drain() {
    if (!last_ &&
        cudaEventCreateWithFlags(&last_, cudaEventDisableTiming) != cudaSuccess)
      return false;
    return cudaEventRecord(last_, nullptr) == cudaSuccess &&
           cudaEventSynchronize(last_) == cudaSuccess;
  }
  std::byte* Allocate() {
    std::byte* ptr = nullptr;
    Allocator backend;
    const auto result = runtime::AllocateDeviceMemory(backend, ptr, kBytes);
    if (result.ok()) {
      // Every visible row is fully written by WriteKV or checksum-verified
      // restore. Never expose uninitialized data in an incomplete tail.
      if (cudaMemset(ptr, 0, kBytes) == cudaSuccess) return ptr;
      cudaFree(ptr);
    }
    failed_ = !result.exhausted();
    return nullptr;
  }
  bool Failed() const { return failed_; }
  bool Release(std::byte* p) { return cudaFree(p) == cudaSuccess; }
  bool Copy(std::byte* dest, const std::byte* source) {
    return cudaMemcpy(dest, source, kBytes, cudaMemcpyDeviceToDevice) ==
           cudaSuccess;
  }
  bool Clear(int id, size_t first, size_t count) {
    for (int* table : tables_)
      if (cudaMemset(reinterpret_cast<uintptr_t*>(table + id * stride_) + first,
                     0, count * sizeof(uintptr_t)) != cudaSuccess)
        return false;
    return true;
  }
  bool Publish(int id, std::span<const Page> pages, size_t first) {
    // The existing int[max_len] row has space for max_len/16 aligned
    // addresses. Keep pt_seq_stride unchanged, including mixed batches.
    static_assert(sizeof(uintptr_t) == 8);
    for (int l = 0; l < kLayers; ++l) {
      addresses_.clear();
      for (const auto& p : pages.subspan(first))
        addresses_.push_back(reinterpret_cast<uintptr_t>(p.get()) +
                             l * kLayerBytes);
      auto* dest = reinterpret_cast<uintptr_t*>(tables_[l] + id * stride_);
      if (cudaMemcpy(dest + first, addresses_.data(),
                     addresses_.size() * sizeof(uintptr_t),
                     cudaMemcpyHostToDevice) != cudaSuccess)
        return false;
    }
    return true;
  }

 private:
  struct Allocator {
    static constexpr int kSuccess = cudaSuccess;
    static constexpr int kExhausted = cudaErrorMemoryAllocation;
    static constexpr int kInvalidValue = cudaErrorInvalidValue;
    int Allocate(void** p, size_t bytes) { return cudaMalloc(p, bytes); }
    int PeekLastError() { return cudaPeekAtLastError(); }
    int ClearLastError() { return cudaGetLastError(); }
  };
  std::array<int*, kLayers> tables_;
  int stride_;
  std::vector<uintptr_t> addresses_;
  cudaEvent_t last_ = nullptr;
  bool failed_ = false;
};

class Target {
 public:
  Target(std::span<const int> capacities, std::array<int*, kLayers> tables,
         int stride, size_t limit)
      : device_(tables, stride), pool_(device_, capacities, limit) {}
  Pool<CudaPages>& PagesPool() { return pool_; }

  // Use the same host row order as the device metadata upload. Never
  // synthesize the slot from the packed batch order.
  Status Write(int id, const int* ids, const int* positions, int count,
               cudaStream_t stream) {
    if (stream || count <= 0) return Status::Fail("D2 invalid stream or rows");
    return pool_.WriteBatch(id, ids, positions, count);
  }

  bool Release(Ticket ticket) {
    const bool ok = pool_.Close(ticket).ok();
    const auto& s = pool_.Get();
    std::fprintf(stderr,
                 "[d2] slot=%d generation=%llu bundle_bytes=%zu reserved=%zu "
                 "logical=%zu live=%zu peak=%zu allocated=%zu released=%zu "
                 "shared=%zu cow=%zu poisoned=%d\n",
                 ticket.slot,
                 static_cast<unsigned long long>(ticket.generation), kBytes,
                 s.reserved, s.logical, s.live, s.peak, s.allocated, s.released,
                 s.shared, s.cow, s.poisoned);
    return ok;
  }

 private:
  CudaPages device_;
  Pool<CudaPages> pool_;
};
}  // namespace q4t::d2
