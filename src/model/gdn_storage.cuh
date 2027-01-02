#pragma once

#include <cuda_runtime.h>

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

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
constexpr size_t kCompactQ = kHeader + kQkvGroups * kCompactGroup;
constexpr size_t kCompactZ = kZGroups * kCompactGroup;
constexpr size_t kCompactSlot = kCompactQ + kCompactZ;
static_assert(kCompactSlot % 256 == 0);

// qkv includes the two device counters. In the ordinary full layout z
// follows the QKV table within the same allocation.
struct View {
  std::span<char> qkv;
  std::span<char> z;

  bool Compact() const { return !z.empty(); }
  bool Valid() const {
    const auto start = reinterpret_cast<uintptr_t>(qkv.data());
    if (!start || start % 16) return false;
    if (!Compact()) return qkv.size() == kSlot;
    const auto other = reinterpret_cast<uintptr_t>(z.data());
    return other && other % 16 == 0 && qkv.size() == kCompactQ &&
           z.size() == kCompactZ &&
           (start < other ? other - start >= kCompactQ
                          : start - other >= kCompactZ);
  }
};

using SplitViews = std::array<View, 30>;

// Inputs are disjoint, model-owned idle ranges. Consume only whole
// matrices. A partial assignment must never become available to decode.
inline bool PlanSplit(std::span<char> dense, std::span<char> head,
                      std::span<char> ping, std::span<char> pong,
                      SplitViews& slots) {
  if (dense.size() < slots.size() * kCompactQ) return false;
  const auto rest = dense.subspan(slots.size() * kCompactQ);
  size_t i = 0;
  for (auto area : {rest, head, ping, pong}) {
    while (area.size() >= kCompactZ) {
      slots[i] = {dense.subspan(i * kCompactQ, kCompactQ),
                  area.first(kCompactZ)};
      if (!slots[i].Valid()) return false;
      if (++i == slots.size()) return true;
      area = area.subspan(kCompactZ);
    }
  }
  return false;
}

bool Build(View view, const uint16_t* qkv, const uint16_t* z,
           cudaStream_t stream);

// 35B attention outputs share the same [2048,4096] BF16 weight shape.
// At load time, replace only a whole device matrix that shrinks. A zero
// byte count on success leaves the original row-major matrix in place.
constexpr size_t kOutputElements = 2048 * 4096;
constexpr size_t kOutputBytes = kOutputElements * sizeof(uint16_t);
bool PackOutput(std::span<uint16_t> matrix, void* scratch, size_t available,
                size_t& stored, cudaStream_t stream);
bool UnpackOutput(const uint16_t* packed, std::span<uint16_t> dense,
                  cudaStream_t stream);
bool ProjectOutput(const uint16_t* x, const uint16_t* packed, uint16_t* y,
                   int rows, void* scratch, size_t bytes, cudaStream_t stream);

bool InputRow(const uint16_t* x, View view, const uint16_t* a_w,
              const uint16_t* b_w, uint16_t* qkv, uint16_t* z, uint16_t* a,
              uint16_t* b, cudaStream_t stream, const uint16_t* raw_qkv,
              const uint16_t* raw_z);

}  // namespace q4t::model::gdn_storage
