#pragma once

#include "q4t/model/model.h"
#include "q4t/mtp/mtp.h"
#include "q4t/server/session_cache.h"

namespace q4t::server {

// Target prefix layout: attention, recurrent/PLE and effective RoPE.
// Media identity and rope_delta are separately bound by SessionCache. No
// sampler, grammar, draft, scratch or model-owned page table is transferred.
// With a fence only the first completed_layers are ready. The caller must
// supply the same fence to Save, and commit the sequence in fence->finish.
Status TargetSessionStateRanges(const model::Model& model, int slot, int prefix,
                                std::vector<SessionRange>* ranges,
                                int completed_layers = 0,
                                SessionCache::SaveFence* fence = nullptr);

// Effective state at a completed target+shifted-draft prefix. Page tables and
// all workspace/checkpoint ownership stay with the destination slot. Text
// rope_delta must be zero; every effective RoPE position is copied explicitly.
Status SessionStateRanges(const model::Model& model, const mtp::MtpModel& draft,
                          int slot, int prefix, uint16_t* rolling_g,
                          uint16_t* last_main_trunk,
                          std::vector<SessionRange>* ranges);

}  // namespace q4t::server
