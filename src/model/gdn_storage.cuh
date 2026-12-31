#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>

namespace q4t::model::gdn_storage {

// A group holds 32 rows of eight BF16 values. Reserve the worst case for
// every group (one descriptor and 512 bytes) and two device counters.
constexpr int kQkvGroups = 8192 * 2048 / 256;
constexpr int kZGroups = 4096 * 2048 / 256;
constexpr size_t kHeader = 256;
constexpr size_t kGroup = 516;
constexpr size_t kSlot = kHeader + (kQkvGroups + kZGroups) * kGroup;
static_assert(kSlot % 256 == 0);

bool Build(void* slot, const uint16_t* qkv, const uint16_t* z,
           cudaStream_t stream);
bool InputRow(const uint16_t* x, const void* slot, const uint16_t* a_w,
              const uint16_t* b_w, uint16_t* qkv, uint16_t* z, uint16_t* a,
              uint16_t* b, cudaStream_t stream);

}  // namespace q4t::model::gdn_storage
