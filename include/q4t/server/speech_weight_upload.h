// Admission while lazily backing CUDA speech weights on unified-memory hosts.
#pragma once

#include <cstddef>
#include <cstdint>

#include "q4t/runtime/system_memory.h"

namespace q4t::server {

class SpeechWeightUploadBudget {
 public:
  static constexpr size_t kChunkBytes = 4U << 20;
  static constexpr uint64_t kHostMargin = 512ULL << 20;

  // The loader already admitted the complete allocation. Before populating
  // each window, recheck the safety margin without charging already-backed
  // storage a second time. Count destination bytes, including BF16 expansion.
  bool Admit(size_t bytes) {
    if (declined_) return false;
    if (bytes > credit_) {
      if (bytes > kChunkBytes ||
          !runtime::CanAllocateOptionalMemory(kHostMargin)) {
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
  size_t credit_ = 0;
  bool declined_ = false;
};

}  // namespace q4t::server
