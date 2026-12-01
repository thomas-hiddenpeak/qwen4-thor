// Host upload storage for the BF16 routed experts in the draft checkpoint.
#pragma once

#include <algorithm>
#include <cstddef>
#include <string_view>

namespace q4t::mtp {
inline constexpr size_t kExpertUploadChunkBytes = size_t{16} << 20;

// Other draft tensors and an optional standalone subset head have their own
// staging requirements. Only the two packed expert weights use chunked I/O.
constexpr size_t WeightStagingBytes(std::string_view name, size_t bytes) {
  if (name == "mtp.layers.0.mlp.experts.gate_up_proj" ||
      name == "mtp.layers.0.mlp.experts.down_proj") {
    return std::min(bytes, kExpertUploadChunkBytes);
  }
  return bytes;
}
}  // namespace q4t::mtp
