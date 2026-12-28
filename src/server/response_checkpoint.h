// Shared by the execution owner and the isolated store. These projections
// never invoke a tool or add events to the committed journal.
#pragma once

#include "q4t/server/object_store.h"
#include "responses_json.h"

namespace q4t::server::responses_detail {
inline Json ResponseTokenUsage(int64_t input, int64_t cached, int64_t output,
                               int64_t reasoning, int64_t cache_write) {
  return Object(
      {{"input_tokens", Number(input)},
       {"input_tokens_details",
        Object({{"cached_tokens", Number(cached)},
                {"cache_write_tokens", Number(cache_write)}})},
       {"output_tokens", Number(output)},
       {"output_tokens_details",
        Object({{"reasoning_tokens", Number(reasoning)}})},
       {"total_tokens", Number(input + output)}});
}

inline Json CancelUsage(const DeferredResponseCancel& cancel) {
  if (!cancel.usage) return {};
  const auto& v = *cancel.usage;
  return ResponseTokenUsage(v.input, v.cached, v.output, v.reasoning,
                            v.cache_write);
}

inline void CloseInterruptedItems(Json& snapshot) {
  for (auto& item : Field(snapshot, "output").array) {
    // Only open items need a transition. A committed agent exchange has no
    // status field, and a completed child message remains completed.
    auto* status = item.Find("status");
    if (!status || !status->IsString() ||
        (status->str != "in_progress" && status->str != "calling" &&
         status->str != "searching" && status->str != "interpreting" &&
         status->str != "generating"))
      continue;
    const auto type = item.GetString("type");
    // Apply-patch calls can only be in_progress or completed. A dead owner
    // cannot establish completion. Preserve the last observed item state.
    if (type != "apply_patch_call")
      Set(&item, "status",
          String(type == "image_generation_call" ? "failed" : "incomplete"));
  }
}
}  // namespace q4t::server::responses_detail
