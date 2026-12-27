#pragma once

#include <cstdint>

namespace q4t::d2 {
// Null base is reserved for explicit target slots in the prototype.
// The draft and fixed slots always retain their original integer mapping.
template <class T>
__host__ __device__ inline T* Resolve(T* base, const int* table, int pos,
                                      int* slot) {
  *slot = pos % 16;
  if (base) {
    *slot += table[pos] * 16;
    return base;
  }
  return reinterpret_cast<T*>(
      reinterpret_cast<const uintptr_t*>(table)[pos / 16]);
}
}  // namespace q4t::d2
