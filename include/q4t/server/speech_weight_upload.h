// Admission while lazily backing CUDA speech weights on unified-memory hosts.
#pragma once

#include <cstddef>
#include <cstdint>

#include "q4t/runtime/system_memory.h"
#include "q4t/server/auxiliary_resources.h"

namespace q4t::server {

class SpeechWeightUploadBudget {
 public:
  static constexpr size_t kChunkBytes = 4U << 20;
  static constexpr uint64_t kHostMargin = OptionalMemoryBudget::kMargin;

  SpeechWeightUploadBudget() = default;
  explicit SpeechWeightUploadBudget(const OptionalMemoryLease& loading)
      : loading_(&loading) {}

  // The loader already admitted the complete allocation. Before populating
  // each window, recheck the safety margin without charging already-backed
  // storage a second time. Count destination bytes, including BF16 expansion.
  bool Admit(size_t bytes) {
    if (declined_) return false;
    if (bytes > credit_) {
      if (bytes > kChunkBytes || !HasHeadroom()) {
        declined_ = true;
        return false;
      }
      credit_ = kChunkBytes;
    }
    credit_ -= bytes;
    return true;
  }

  bool declined() const { return declined_; }

 private:
  bool HasHeadroom() const {
    return loading_ ? loading_->CheckRemaining(0)
                    : runtime::CanAllocateOptionalMemory(kHostMargin);
  }

  const OptionalMemoryLease* loading_ = nullptr;
  size_t credit_ = 0;
  bool declined_ = false;
};

}  // namespace q4t::server
