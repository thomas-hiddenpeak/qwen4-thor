#pragma once

#include "q4t/model/model.h"
#include "q4t/mtp/mtp.h"
#include "q4t/server/session_cache.h"

namespace q4t::server {

// A shared, target-only 35B snapshot needs raw index rows only for
// the last unfinished group. Private and draft sessions keep all rows.
enum class TargetStateUse { kSession, kSharedPrefix };

// Describe a target prefix. Only read completed state. Optional layer_ends
// gives the exclusive range limit at each layer, excluding the RoPE tail.
// Media identity and rope_delta are separately bound by SessionCache. No
// sampler, grammar, draft, scratch or model-owned page table is transferred.
Status TargetSessionStateRanges(const model::Model& model, int slot, int prefix,
                                std::vector<SessionRange>* ranges,
                                TargetStateUse use = TargetStateUse::kSession,
                                std::span<size_t> layer_ends = {});

// Effective state at a completed target+shifted-draft prefix. Page tables and
// all workspace/checkpoint ownership stay with the destination slot. Text
// rope_delta must be zero; every effective RoPE position is copied explicitly.
Status SessionStateRanges(const model::Model& model, const mtp::MtpModel& draft,
                          int slot, int prefix, uint16_t* rolling_g,
                          uint16_t* last_main_trunk,
                          std::vector<SessionRange>* ranges);

}  // namespace q4t::server
