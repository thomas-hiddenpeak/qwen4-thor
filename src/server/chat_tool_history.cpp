#include "q4t/server/chat_tool_history.h"

#include <algorithm>
#include <numeric>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>

#include "q4t/server/custom_tools.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
constexpr size_t kMaxCalls = 128;
constexpr size_t kMaxIdBytes = 256;

std::string MessagePath(size_t message) {
  return "messages[" + std::to_string(message) + "]";
}

std::string CallPath(size_t message, size_t call) {
  return MessagePath(message) + ".tool_calls[" + std::to_string(call) + "]";
}

Status Invalid(std::string* error_param, std::string path, const char* reason) {
  if (error_param) *error_param = std::move(path);
  return Status::Fail(reason);
}

bool ValidId(const io::Json* id) {
  return id && id->IsString() && !id->str.empty() &&
         id->str.size() <= kMaxIdBytes;
}

Status ValidateCall(const io::Json& call, bool identified, size_t message,
                    size_t index, std::string* error_param) {
  const std::string path = error_param ? CallPath(message, index) : "";
  if (call.GetString("type") == "custom") {
    auto status =
        InputFields(call, {"id", "type", "custom"}, error_param, path);
    if (!status) return status;
    const auto* custom = call.Find("custom");
    if (!ValidId(call.Find("id")))
      return Invalid(error_param, path + ".id",
                     "custom history requires an ID");
    if (!custom)
      return Invalid(error_param, path + ".custom", "missing custom object");
    status =
        InputFields(*custom, {"name", "input"}, error_param, path + ".custom");
    if (!status) return status;
    const auto* input = custom->Find("input");
    if (!SafeToolName(custom->GetString("name")))
      return Invalid(error_param, path + ".custom.name", "invalid custom name");
    if (!input || !input->IsString())
      return Invalid(error_param, path + ".custom.input",
                     "custom history requires an input string");
    return Status();
  }
  const auto* fn = call.Find("function");
  auto status =
      fn || identified
          ? InputFields(call, {"id", "type", "function"}, error_param, path)
          : InputFields(call, {"type", "name", "arguments"}, error_param, path);
  if (!status) return status;
  if (identified && !ValidId(call.Find("id")))
    return Invalid(error_param, path + ".id",
                   "invalid historical tool call ID");
  if ((identified || call.Has("type")) && call.GetString("type") != "function")
    return Invalid(error_param, path + ".type", "expected function tool call");
  if (identified && !fn)
    return Invalid(error_param, path + ".function", "missing function object");
  const auto function_path = fn ? path + ".function" : path;
  if (fn) {
    status =
        InputFields(*fn, {"name", "arguments"}, error_param, function_path);
    if (!status) return status;
  } else {
    fn = &call;  // Explicit native legacy flat shape, without an ID.
  }
  if (!ValidInputName(fn->GetString("name")))
    return Invalid(error_param, function_path + ".name",
                   "invalid historical function name");
  const auto* args = fn->Find("arguments");
  io::Json decoded;
  if (args && args->IsString()) {
    // A completed API call can carry the exact text a tool rejected. Decode
    // mappings in the renderer; other identified history stays opaque there.
    if (identified) {
      if (args->str.size() > kSchemaJsonLimits.max_string_bytes)
        return Invalid(error_param, function_path + ".arguments",
                       "historical arguments exceed the text budget");
      return Status();
    }
    status = io::ParseJson(args->str, &decoded, true, kSchemaJsonLimits);
    if (!status)
      return Invalid(error_param, function_path + ".arguments",
                     "invalid historical arguments JSON");
    args = &decoded;
  }
  if (!args || !args->IsObject())
    return Invalid(error_param, function_path + ".arguments",
                   "tool arguments require an object or JSON object text");
  // JSON property names are data. The model renderer encodes unsafe native
  // XML keys in one JSON object instead of rejecting valid API arguments.
  return Status();
}

bool TextResult(const io::Json& message) {
  const auto* content = message.Find("content");
  if (!content || content->IsNull() || content->IsString()) return true;
  if (!content->IsArray()) return false;
  for (const auto& part : content->array) {
    const auto* text = part.Find("text");
    const auto type = part.GetString("type");
    if (!part.IsObject() || !text || !text->IsString() ||
        part.Has("image_url") || part.Has("video_frames") ||
        (!type.empty() && type != "text"))
      return false;
  }
  return true;
}

// Async history is chronological: a result can arrive after unrelated turns.
// IDs, rather than result position, associate it with its original call. Only
// explicitly bound async IDs may remain pending at a message boundary.
Status AsyncHistory(const io::Json& messages,
                    std::span<const std::string> async_call_ids,
                    std::string* error_param) {
  const std::unordered_set<std::string> async(async_call_ids.begin(),
                                              async_call_ids.end());
  std::unordered_set<std::string> seen, pending, synchronous;
  size_t batch = 0;
  const auto missing_result = [&]() {
    // All outstanding synchronous calls belong to the last assistant batch.
    // Choose the first unresolved declaration in the client's input order.
    const auto& calls = messages.array[batch].GetArray("tool_calls")->array;
    const auto missing =
        std::find_if(calls.begin(), calls.end(), [&](const io::Json& call) {
          return synchronous.contains(call.GetString("id"));
        });
    return Invalid(error_param,
                   CallPath(batch, missing - calls.begin()) + ".id",
                   "all synchronous tool results are required");
  };
  for (size_t i = 0; i < messages.array.size(); ++i) {
    const auto& message = messages.array[i];
    const auto role = message.GetString("role");
    if (role == "tool") {
      const auto* id = message.Find("tool_call_id");
      if (!ValidId(id) || !pending.erase(id->str))
        return Invalid(error_param, MessagePath(i) + ".tool_call_id",
                       "orphan or duplicate tool_call_id result");
      synchronous.erase(id->str);
      continue;
    }
    if (!synchronous.empty()) return missing_result();
    const auto* calls = message.Find("tool_calls");
    if (role != "assistant" || !calls || calls->IsNull()) continue;
    if (!calls->IsArray() || calls->array.size() > kMaxCalls)
      return Invalid(error_param, MessagePath(i) + ".tool_calls",
                     "tool batch requires an array of at most 128 calls");
    batch = i;
    for (size_t k = 0; k < calls->array.size(); ++k) {
      const auto& call = calls->array[k];
      auto status = ValidateCall(call, true, i, k, error_param);
      if (!status) return status;
      const auto id = call.GetString("id");
      if (!seen.insert(id).second)
        return Invalid(error_param, CallPath(i, k) + ".id",
                       "duplicate tool call id in history");
      pending.insert(id);
      if (!async.contains(id)) synchronous.insert(id);
    }
  }
  if (!synchronous.empty()) return missing_result();
  for (const auto& id : async)
    if (!seen.contains(id))
      return Invalid(error_param, "messages",
                     "async policy references an unknown tool call");
  return {};
}
}  // namespace

Status PlanToolResultOrder(const io::Json& messages,
                           std::vector<size_t>* render_order,
                           std::span<const std::string> async_call_ids) {
  return PlanToolResultOrder(messages, render_order, async_call_ids, nullptr);
}

Status PlanToolResultOrder(const io::Json& messages,
                           std::vector<size_t>* render_order,
                           std::span<const std::string> async_call_ids,
                           std::string* error_param) {
  if (error_param) error_param->clear();
  if (render_order) render_order->clear();
  if (!messages.IsArray())
    return Invalid(error_param, "messages", "messages must be an array");
  const auto& ms = messages.array;
  for (size_t i = 0; i < ms.size(); ++i) {
    const auto& message = ms[i];
    if (!message.IsObject())
      return Invalid(error_param, MessagePath(i), "message must be an object");
    if (message.Has("tool_call_id") && message.GetString("role") != "tool")
      return Invalid(error_param, MessagePath(i) + ".tool_call_id",
                     "tool_call_id is only valid on tool results");
    if (message.GetString("role") == "tool") {
      const auto* content = message.Find("content");
      if (!content || !(content->IsString() || content->IsArray()))
        return Invalid(error_param, MessagePath(i) + ".content",
                       "tool result requires string or array content");
    }
  }
  std::vector<size_t> order;
  if (render_order) {
    order.resize(ms.size());
    std::iota(order.begin(), order.end(), size_t{0});
  }
  if (!async_call_ids.empty()) {
    auto status = AsyncHistory(messages, async_call_ids, error_param);
    if (status && render_order) *render_order = std::move(order);
    return status;
  }
  for (size_t i = 0; i < ms.size();) {
    const auto role = ms[i].GetString("role");
    if (role == "tool" && ms[i].Has("tool_call_id"))
      return Invalid(error_param, MessagePath(i) + ".tool_call_id",
                     "orphan tool_call_id result");
    const auto* calls =
        role == "assistant" ? ms[i].Find("tool_calls") : nullptr;
    if (!calls || calls->IsNull()) {
      ++i;
      continue;
    }
    if (!calls->IsArray())
      return Invalid(error_param, MessagePath(i) + ".tool_calls",
                     "tool_calls must be an array");
    if (calls->array.empty()) {
      ++i;
      continue;
    }
    const bool identified =
        std::any_of(calls->array.begin(), calls->array.end(),
                    [](const io::Json& call) { return call.Has("id"); });
    if (calls->array.size() > kMaxCalls)
      return Invalid(error_param, MessagePath(i) + ".tool_calls",
                     "tool batch exceeds 128 calls");
    for (size_t k = 0; k < calls->array.size(); ++k) {
      auto status =
          ValidateCall(calls->array[k], identified, i, k, error_param);
      if (!status) return status;
    }
    size_t end = i + 1;
    while (end < ms.size() && ms[end].GetString("role") == "tool") ++end;
    if (!identified) {
      // Preserve the frozen native-template path, including legacy fixtures
      // with multiple result messages for one unlabelled function call.
      for (size_t j = i + 1; j < end; ++j)
        if (ms[j].Has("tool_call_id"))
          return Invalid(error_param, MessagePath(j) + ".tool_call_id",
                         "tool result IDs require IDs on all calls");
      i = end;
      continue;
    }
    std::unordered_map<std::string, size_t> slots;
    for (size_t k = 0; k < calls->array.size(); ++k) {
      const auto& call = calls->array[k];
      const auto* id = call.Find("id");
      if (!slots.emplace(id->str, k).second)
        return Invalid(error_param, CallPath(i, k) + ".id",
                       "duplicate tool call id within assistant batch");
    }
    std::vector<size_t> results(calls->array.size(), ms.size());
    for (size_t j = i + 1; j < end; ++j) {
      const auto* id = ms[j].Find("tool_call_id");
      if (!ValidId(id))
        return Invalid(error_param, MessagePath(j) + ".tool_call_id",
                       "tool result requires tool_call_id");
      const auto slot = slots.find(id->str);
      if (slot == slots.end())
        return Invalid(error_param, MessagePath(j) + ".tool_call_id",
                       "tool_call_id does not match the preceding batch");
      if (results[slot->second] != ms.size())
        return Invalid(error_param, MessagePath(j) + ".tool_call_id",
                       "duplicate result for tool_call_id");
      results[slot->second] = j;
    }
    const auto missing = std::find(results.begin(), results.end(), ms.size());
    if (missing != results.end())
      return Invalid(error_param,
                     CallPath(i, missing - results.begin()) + ".id",
                     "all tool results are required before continuing");
    bool reordered = false;
    for (size_t k = 0; k < results.size(); ++k)
      reordered = reordered || results[k] != i + 1 + k;
    if (reordered) {
      // RenderContent gathers vision features in original message order.
      // Moving media markers independently would misassociate those features.
      for (size_t j = i + 1; j < end; ++j)
        if (!TextResult(ms[j]))
          return Invalid(error_param, MessagePath(j) + ".content",
                         "media tool results must follow call order");
    }
    if (render_order)
      for (size_t k = 0; k < results.size(); ++k) order[i + 1 + k] = results[k];
    i = end;
  }
  if (render_order) *render_order = std::move(order);
  return Status();
}

}  // namespace q4t::server
