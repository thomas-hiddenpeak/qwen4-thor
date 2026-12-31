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

// A compact slot reserves the full descriptor and body but only one
// 128-byte tail per 16 groups. If either matrix exceeds its own limit,
// its entire projection reads the original BF16 matrix instead.
constexpr int kTailRatio = 16;
constexpr size_t kCompactGroup = 388 + 128 / kTailRatio;
constexpr size_t kCompactSlot =
    kHeader + (kQkvGroups + kZGroups) * kCompactGroup;
static_assert(kCompactSlot % 256 == 0);

bool Build(void* slot, const uint16_t* qkv, const uint16_t* z,
           cudaStream_t stream, size_t bytes = kSlot);
bool InputRow(const uint16_t* x, const void* slot, const uint16_t* a_w,
              const uint16_t* b_w, uint16_t* qkv, uint16_t* z, uint16_t* a,
              uint16_t* b, cudaStream_t stream, size_t bytes = kSlot,
              const uint16_t* raw_qkv = nullptr,
              const uint16_t* raw_z = nullptr);

}  // namespace q4t::model::gdn_storage
