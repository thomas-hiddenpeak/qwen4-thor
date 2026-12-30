#pragma once

#include <cstddef>
#include <cstdint>

#include "q4t/mtp/mtp.h"

namespace q4t::mtp::draft_head {

// A row has eight 256-value sectors. Each sector has three contiguous
// planes of 32 words. A zero mask bit always selects the original BF16.
constexpr int kRows = 248320;
constexpr int kWidth = 2048;
constexpr int kSectors = 8;
constexpr int kWords = kSectors * 3 * 32;
constexpr size_t kBytes = kRows * (sizeof(uint8_t) + kWords * sizeof(uint32_t));
static_assert(kRows % 256 == 0 && kBytes % 256 == 0);

// Only the largest single-slot workspace saves more than the packed copy.
inline bool Enabled(const MtpConfig& cfg) {
  return cfg.family == io::TextFamily::kQwen4Moe35B && cfg.hs == kWidth &&
         cfg.vocab == kRows && cfg.max_prefill == 8192 && cfg.max_seq == 1 &&
         cfg.subset_head_dir.empty();
}

}  // namespace q4t::mtp::draft_head
