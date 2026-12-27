#pragma once

#include <limits>

#include "q4t/d2/pool.h"
#include "q4t/runtime/cuda_allocation_quota.h"
#include "q4t/runtime/system_memory.h"

namespace q4t::d2 {
// Additional entry metadata for the prototype only. CUDA byte limits
// continue to cover all these owners. Two full 256K target sequences.
constexpr size_t kMaxBundles = 32768;
using QuotaLedger = runtime::quota::Ledger<16384 + kMaxBundles>;

inline bool Fits(const Stats& s, const runtime::CudaQuotaSnapshot& quota,
                 uint64_t floor, uint64_t* need) {
  if (s.poisoned || s.live > s.reserved || s.reserved > kMaxBundles)
    return false;
  // live is already charged. Include all private growth promises, even
  // if some of the shared pages later become private.
  const size_t growth = s.reserved - s.live;
  const uint64_t bytes = growth * kBytes;
  if (floor > std::numeric_limits<uint64_t>::max() - bytes) return false;
  *need = floor + bytes;
  const auto& q = quota.memory;
  return !quota.enabled || (!q.poisoned && q.entries <= q.capacity &&
                            growth <= q.capacity - q.entries &&
                            q.charged_bytes <= q.limit_bytes &&
                            bytes <= q.limit_bytes - q.charged_bytes);
}

template <class Device>
Status Admit(Pool<Device>& pool, int slot, size_t required, size_t lookahead,
             uint64_t floor, Ticket* ticket) {
  auto s = pool.Open(slot, required, lookahead, ticket);
  if (!s) return s;
  uint64_t need = 0;
  runtime::CudaQuotaSnapshot quota;
#ifdef Q4T_STARTUP_RESERVATION
  quota = runtime::ReadCudaAllocationQuota();
#endif
  if (Fits(pool.Get(), quota, floor, &need) &&
      runtime::CanAllocateOptionalMemory(need))
    return {};
  s = pool.Close(*ticket);
  *ticket = {};
  return s ? Status::Fail("D2 growth headroom unavailable") : s;
}
}  // namespace q4t::d2
