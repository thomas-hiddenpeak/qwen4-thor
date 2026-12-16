#pragma once

#include <cstdint>
#include <optional>
#include <span>

#include "object_protocol.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/http_response.h"
#include "q4t/server/responses_execution.h"

namespace q4t::server::responses_detail {
// Standalone callers can have a service budget but no HTTP response owner.
inline OptionalMemoryLease* ReadLease(std::optional<OptionalMemoryLease>& local,
                                      OptionalMemoryLease* memory) {
  if (memory) return memory;
  if (auto budget = OptionalMemoryBudget::Service())
    return &local.emplace(budget);
  return nullptr;
}

// Object IPC admission ends at decode. A short record can still contain a
// large tree of tiny values, or expand while rendering images or a replay.
// Size the selected view before copying any rows or encoding any events.
struct ReadFootprint {
  using Json = io::Json;
  uint64_t tree = 0;
  uint64_t wire = 0;

  void Add(const Json& value) {
    const auto size = MeasureInputJson(value);
    tree += size.capacity;
    wire += size.encoded;
  }

  void ItemExtras(const Json& item, const Json* images) {
    const auto type = item.GetString("type");
    if (type == "message" || type == "multi_agent_call_output") {
      const auto* parts =
          item.GetArray(type == "message" ? "content" : "output");
      if (!parts) return;
      for (const auto& part : parts->array) {
        if (part.GetString("type") == "output_text" && !part.Has("logprobs")) {
          tree += 2 * sizeof(Json);
          wire += 16;
        }
      }
    } else if (type == "web_search_call" && images) {
      // ProjectWebImageResults repeats the page URL once per image. Match
      // by ID for sizing only; rendering still verifies the full identity.
      for (const auto& binding : images->array) {
        if (binding.GetString("item_id") != item.GetString("id")) continue;
        const auto* context = binding.Find("context");
        const auto* pages = context ? context->GetArray("results") : nullptr;
        if (!pages) continue;
        for (const auto& page : pages->array) {
          const auto* entries = page.GetArray("images");
          const auto* source = page.Find("url");
          if (!entries || !source || !source->IsString()) continue;
          const auto url = MeasureInputJson(*source);
          Add(*entries);
          tree += entries->array.size() * (url.capacity + 8 * sizeof(Json));
          wire += entries->array.size() * (url.encoded + 96);
        }
      }
    } else if (type == "mcp_call" &&
               detail::HttpResponseContext::LegacyMcpError()) {
      // Stringifying the error object escapes quotes and backslashes again.
      if (const auto* error = item.Find("error"); error && error->IsObject())
        Add(*error);
    }
  }

  void OutputExtras(const Json& value, const Json* images) {
    if (const auto* output = value.GetArray("output"))
      for (const auto& item : output->array) ItemExtras(item, images);
  }

  static ReadFootprint Items(std::span<const Json> rows, const Json* images,
                             bool page) {
    ReadFootprint cost;
    if (page) cost = {8 * sizeof(Json), 384};
    for (const auto& row : rows) {
      cost.Add(row);
      cost.ItemExtras(row, images);
    }
    return cost;
  }

  uint64_t GuardedBytes() const {
    // Single 64 MiB object frame. Allow for projected copies, temporary
    // serialization buffers, growth of the replay and the HTTP response.
    constexpr uint64_t small = 64U << 10;
    return tree <= small && wire <= small ? 0 : 2 * tree + 6 * wire;
  }

  bool Admit(OptionalMemoryLease& lease) const {
    const auto bytes = GuardedBytes();
    return !bytes || lease.Acquire(bytes);
  }
};

// An SDK retry count has no durable operation identity. A previous attempt
// could have committed before the connection failed, even if the current
// revision differs. The caller needs to reconcile, not write that revision.
inline ObjectReply StoredWriteReplay() {
  return object_detail::Error(
      409, "stored_write_outcome_unknown",
      "Automatic retry skipped. Check the previous write before resubmitting");
}

// A metadata patch rewrites the whole record, including private history.
// Decide before staging any change. The object worker separately guards its
// IPC frames and confirms the write using the original revision.
inline ObjectReply AdmitStoredMetadata(const io::Json& data,
                                       const io::Json& metadata,
                                       OptionalMemoryLease* memory) {
  if (!memory) return {};
  ReadFootprint cost;
  cost.Add(data);
  cost.Add(metadata);
  if (cost.Admit(*memory)) return {};
  return object_detail::Error(503, "stored_metadata_memory_exhausted",
                              "Insufficient memory to update stored metadata");
}
}  // namespace q4t::server::responses_detail
