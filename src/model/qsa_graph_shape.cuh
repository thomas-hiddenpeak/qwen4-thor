// Host-side launch shape for the single-slot 35B decode study.
#pragma once

#include "q4t/model/full_attention.h"

namespace q4t::model {

// Zero excludes this call from capture. Short paths already have static
// shapes, but must not share a graph across the scoring threshold. For the
// one-pass long path, never cross a slice or the allocated logits extent.
inline int QsaGraphGroups(const FullAttentionWeights& w, int position) {
  if (position < 0 || position >= w.max_len || w.max_len < 2048 ||
      (w.min_slot_capacity > 0 && w.min_slot_capacity < 2048) ||
      w.hidden_size != 2048 || w.nq != 16 || w.nkv != 2 || w.hd != 256 ||
      w.idx_n_heads != 4 || w.idx_kv_heads != 1 || w.idx_head_dim != 128 ||
      w.idx_compress != 4 || w.idx_budget != 2048)
    return 0;
  const int groups = (position + 1) / 4;
  if (groups <= 512) return 512;
  if (groups <= 2048) return 2048;
  if (groups > 65536) return 0;
  const int padded = (groups + 127) & ~127;
  return padded < w.max_len / 4 ? padded : w.max_len / 4;
}

}  // namespace q4t::model
