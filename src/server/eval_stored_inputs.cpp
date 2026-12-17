#include "eval_run_state.h"

#include <algorithm>
#include <charconv>
#include <map>
#include <optional>
#include <tuple>
#include <utility>

#include "eval_trajectory.h"
#include "q4t/server/binary_store.h"
#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_json.h"
#include "q4t/server/schema_decimal.h"

namespace q4t::server::eval_detail {
namespace {
using namespace object_detail;

bool ShadowedReasoning(const Json& message) {
  const auto* canonical = message.Find("reasoning");
  const auto* legacy = message.Find("reasoning_content");
  return canonical && canonical->IsNull() && legacy && legacy->IsString() &&
         !legacy->str.empty() && message.GetString("role") == "assistant";
}

bool MatchMetadata(const Json* filter, const Json* metadata) {
  if (!filter || filter->IsNull()) return true;
  for (const auto& [key, value] : filter->object) {
    const auto* found = metadata ? metadata->Find(key) : nullptr;
    if (!found || !found->IsString() || value.str != found->str) return false;
  }
  return true;
}

struct StoredFilters {
  int64_t limit = INT64_MAX;
  int64_t after = INT64_MIN;
  int64_t before = INT64_MAX;
  std::optional<SchemaDecimal> temperature;
  std::optional<SchemaDecimal> top_p;
};

bool StoredBound(const Json& value, int64_t* bound) {
  SchemaDecimal number;
  std::string text;
  if (!value.IsNumber() || !SchemaDecimal::Parse(OutputJson(value), &number) ||
      !number.IsInteger() || number.Digits().size() + number.Exponent() > 19 ||
      !number.Plain(&text))
    return false;
  const auto* end = text.data() + text.size();
  const auto parsed = std::from_chars(text.data(), end, *bound);
  return parsed.ec == std::errc() && parsed.ptr == end;
}

// Parse once, before opening the staging area or reading any records.
// A conversion failure must never fall back to an unbounded query.
ObjectReply ParseStoredFilters(const Json& query, StoredFilters* filters) {
  for (const auto& [key, bound] :
       {std::pair{"limit", &filters->limit},
        std::pair{"created_after", &filters->after},
        std::pair{"created_before", &filters->before}}) {
    const auto* value = query.Find(key);
    if (!value || value->IsNull()) continue;
    if (!StoredBound(*value, bound))
      return BadInput(std::string("data_source.source.") + key,
                      "Expected a signed 64-bit integer or null");
  }
  if (filters->limit < 0)
    return BadInput("data_source.source.limit", "Expected a nonnegative limit");
  for (const auto& [key, slot] :
       {std::pair{"temperature", &filters->temperature},
        std::pair{"top_p", &filters->top_p}}) {
    const auto* value = query.Find(key);
    if (!value || value->IsNull()) continue;
    if (!value->IsNumber() ||
        !SchemaDecimal::Parse(OutputJson(*value), &slot->emplace()))
      return BadInput(std::string("data_source.source.") + key,
                      "Expected a supported finite decimal or null");
  }
  return {};
}

bool MatchDecimal(const std::optional<SchemaDecimal>& filter,
                  const Json* value) {
  if (!filter) return true;
  SchemaDecimal actual;
  return value && value->IsNumber() &&
         SchemaDecimal::Parse(OutputJson(*value), &actual) &&
         actual.Compare(*filter) == 0;
}

bool Matches(const Json& query, const StoredFilters& filters,
             const Json& config, const Json& response, int64_t created) {
  if (created < filters.after || created > filters.before) return false;
  const auto* metadata = response.Find("metadata");
  if (!MatchMetadata(config.Find("metadata"), metadata) ||
      !MatchMetadata(query.Find("metadata"), metadata))
    return false;
  if (const auto* model = query.Find("model"); model && !model->IsNull()) {
    const auto* actual = response.Find("model");
    if (!actual || !actual->IsString() || actual->str != model->str)
      return false;
  }
  if (!MatchDecimal(filters.temperature, response.Find("temperature")) ||
      !MatchDecimal(filters.top_p, response.Find("top_p")))
    return false;
  if (const auto* needle = query.Find("reasoning_effort");
      needle && needle->IsString()) {
    const auto* reasoning = response.Find("reasoning");
    if (!reasoning || reasoning->GetString("effort") != needle->str)
      return false;
  }
  const auto search = query.GetString("instructions_search");
  if (!search.empty() &&
      response.GetString("instructions").find(search) == std::string::npos)
    return false;
  if (const auto* users = query.GetArray("users");
      users && !users->array.empty()) {
    const auto user = response.GetString("user");
    if (std::none_of(users->array.begin(), users->array.end(),
                     [&](const Json& v) { return v.str == user; }))
      return false;
  }
  if (const auto* tools = query.GetArray("tools");
      tools && !tools->array.empty()) {
    const auto* available = response.GetArray("tools");
    if (!available ||
        std::none_of(
            available->array.begin(), available->array.end(),
            [&](const Json& t) {
              const auto name = t.GetString("name", t.GetString("type"));
              return std::any_of(tools->array.begin(), tools->array.end(),
                                 [&](const Json& v) { return name == v.str; });
            }))
      return false;
  }
  return true;
}

struct DatasetSnapshots {
  InputSnapshotStore store;
  const BinaryAccess& access;
  std::map<std::string, Json> roots;
  std::map<std::tuple<std::string, std::string, std::string>, InputSnapshotRef>
      aliases;
  std::vector<InputSnapshotHold> holds;
};

ObjectReply ChatBinding(DatasetSnapshots* snapshots, const Json& original,
                        const Json& target, Json* binding) {
  const auto path = binding->GetString("path");
  const auto* parts = original.GetArray("content");
  if (!path.starts_with("/content/") || !parts ||
      original.GetString("role") != "user")
    return InvalidRecord();
  const auto index = std::string_view(path).substr(9);
  size_t part = 0;
  const auto [end, error] =
      std::from_chars(index.data(), index.data() + index.size(), part);
  if (error != std::errc{} || end != index.data() + index.size() ||
      part >= parts->array.size())
    return InvalidRecord();
  InputSnapshotRef source;
  if (!ParseInputSnapshotReference(*binding->Find("snapshot"), &source))
    return InvalidRecord();
  const auto key = std::tuple{source.id, source.sha256,
                              binding->GetString("binding_sha256")};
  auto found = snapshots->aliases.find(key);
  if (found == snapshots->aliases.end()) {
    if (snapshots->holds.size() >= 4096)
      return Error(413, "eval_snapshot_capacity",
                   "Dataset exceeds snapshot capacity");
    InputSnapshotRef alias;
    InputSnapshotHold hold;
    auto mapped = snapshots->store.ProjectChat(
        snapshots->access, source, parts->array[part], 900, &alias, &hold);
    if (!mapped.ok()) return mapped;
    snapshots->holds.push_back(std::move(hold));
    found = snapshots->aliases.emplace(key, std::move(alias)).first;
  }
  return BindInputSnapshot(target, path, found->second, binding);
}

ObjectReply DatasetRow(const Json& record, const Json& config,
                       const Json& query, const StoredFilters& filters,
                       bool chat, Json* row, DatasetSnapshots* snapshots) {
  const auto* data = record.Find("data");
  const auto* response = data ? data->Find("response") : nullptr;
  if (!response || response->GetString("id") != record.GetString("id"))
    return InvalidRecord();
  if (!chat) {
    // Internal model work and temporary background retention are not user logs.
    if (data->Has("eval_run_id") || data->Has("agent_session_id") ||
        data->Has("assistant_thread_id") || data->Has("chatkit_thread_id") ||
        data->Has("batch_parent") || !response->GetBool("store"))
      return {};
    const auto status = response->GetString("status");
    if (status != "completed" && status != "incomplete") return {};
  }
  const auto created = response->GetInt(chat ? "created" : "created_at");
  if (!Matches(query, filters, config, *response, created)) return {};
  const auto* messages = data->GetArray(chat ? "messages" : "history");
  const auto* output = response->GetArray(chat ? "choices" : "output");
  if (!output || !messages) return InvalidRecord();
  auto trajectory = Array(), outputs = Array();
  std::string text;
  if (chat) {
    for (auto message : messages->array) {
      const auto* parts = message.GetArray("content_parts");
      if (parts) Set(&message, "content", *parts);
      // Keep new datasets readable on rollback. Older samplers stop at the
      // first alias even when null. Leave the original stored Chat untouched.
      const bool shadowed = snapshots && ShadowedReasoning(message);
      std::erase_if(message.object, [shadowed](const auto& f) {
        return f.first == "id" || f.first == "content_parts" ||
               (shadowed && f.first == "reasoning") ||
               (f.first == "name" && f.second.IsNull());
      });
      trajectory.array.push_back(std::move(message));
    }
    for (const auto& choice : output->array) {
      const auto* msg = choice.Find("message");
      if (!msg) return InvalidRecord();
      outputs.array.push_back(*msg);
    }
    if (!outputs.array.empty())
      text = outputs.array.front().GetString("content");
  } else {
    ItemViewOptions view;
    view.include = {"message.input_image.image_url"};
    for (const auto& message : messages->array) {
      auto input = ProjectStoredItem(message, view);
      // The input-item list includes storage identifiers and lifecycle state.
      // EasyInputMessage accepts role/content when replaying these messages.
      const auto* parts = input.GetArray("content");
      const bool output_message =
          input.GetString("role") == "assistant" && parts &&
          std::any_of(parts->array.begin(), parts->array.end(),
                      [](const Json& part) {
                        return part.GetString("type") == "output_text" ||
                               part.GetString("type") == "refusal";
                      });
      if (input.GetString("type") == "message" && !output_message)
        std::erase_if(input.object, [](const auto& field) {
          return field.first == "id" || field.first == "status";
        });
      trajectory.array.push_back(std::move(input));
    }
    for (const auto& result : output->array) {
      auto item = ProjectStoredItem(result, {});
      if (item.GetString("type") == "message")
        if (const auto* content = item.GetArray("content"))
          for (const auto& part : content->array)
            if (part.GetString("type") == "output_text")
              text += part.GetString("text");
      outputs.array.push_back(std::move(item));
    }
  }
  auto item = Object({{"id", *response->Find("id")},
                      {"model", String(response->GetString("model"))},
                      {"created_at", Number(created)},
                      {"input_trajectory", std::move(trajectory)},
                      {"output_trajectory", std::move(outputs)},
                      {"output_text", String(std::move(text))}});
  if (const auto* metadata = response->Find("metadata"))
    Set(&item, "metadata", *metadata);
  *row = Object({{"item", std::move(item)}});
  if (!snapshots) return {};
  // Positions survive reissuing an easy message with a fresh storage ID.
  // The binding still authenticates the exact typed part and immutable root.
  auto indexed = Array();
  const auto* stored = data->Find("input_snapshots");
  if (stored && !stored->IsNull() && !stored->IsArray()) return InvalidRecord();
  if (stored && !stored->array.empty()) {
    Json checked, original, normalized;
    const Json* source_items = messages;
    std::vector<size_t> normalized_positions;
    if (chat) {
      // The public Chat messages view separates text from content_parts.
      // Reconstruct exactly the content on which StoredChats verified IDs and
      // bindings.
      original = *messages;
      for (auto& message : original.array)
        if (const auto* parts = message.GetArray("content_parts"))
          Set(&message, "content", *parts);
      source_items = &original;
      normalized = *row->Find("item")->GetArray("input_trajectory");
      auto projected =
          NormalizeEvalTrajectory(&normalized, &normalized_positions);
      if (!projected.ok()) return projected;
      if (normalized_positions.size() != original.array.size())
        return InvalidRecord();
    }
    auto valid = MergeInputSnapshots(*stored, *source_items, &checked);
    if (!valid.ok()) return valid;
    std::map<std::string, size_t> positions;
    for (size_t i = 0; i < source_items->array.size(); ++i)
      positions.emplace(source_items->array[i].GetString("id"), i);
    for (auto& binding : checked.array) {
      auto position = positions.at(binding.GetString("item_id"));
      if (chat) {
        const auto& message = original.array[position];
        position = normalized_positions[position];
        if (position >= normalized.array.size()) return InvalidRecord();
        auto& target = normalized.array[position];
        Set(&target, "id", *message.Find("id"));
        auto projected = ChatBinding(snapshots, message, target, &binding);
        if (!projected.ok()) return projected;
      }
      const auto& snapshot = *binding.Find("snapshot");
      const auto id = snapshot.GetString("id");
      const auto digest = binding.GetString("binding_sha256");
      auto [previous, added] = snapshots->roots.try_emplace(
          id,
          Object({{"snapshot", snapshot}, {"binding_sha256", String(digest)}}));
      if (!added && (previous->second.GetString("binding_sha256") != digest ||
                     previous->second.Find("snapshot")->GetString("sha256") !=
                         snapshot.GetString("sha256")))
        return InvalidRecord();
      if (snapshots->roots.size() > 4096)
        return Error(413, "eval_snapshot_capacity",
                     "Dataset exceeds the private snapshot reference limit");
      indexed.array.push_back(Object(
          {{"index", Number(position)}, {"binding", std::move(binding)}}));
    }
  }
  Set(row, "frozen_response_parts", std::move(indexed));
  return {};
}
}  // namespace

bool ReplaysStoredTrajectory(const Json& source) {
  const auto* origin = source.Find("source");
  const auto* messages = source.Find("input_messages");
  return origin &&
         (origin->GetString("type") == "responses" ||
          origin->GetString("type") == "stored_completions") &&
         (!messages || messages->IsNull() ||
          messages->GetString("item_reference") == "item.input_trajectory");
}

ObjectReply AlignStoredChatSnapshots(const Json& source, Json* row) {
  if (!ReplaysStoredTrajectory(source) ||
      source.Find("source")->GetString("type") != "stored_completions")
    return {};
  const auto* parts = row->GetArray("frozen_response_parts");
  if (!parts || parts->array.empty()) return {};
  const auto* item = row->Find("item");
  const auto* input = item ? item->GetArray("input_trajectory") : nullptr;
  if (!input || input->array.size() > 4096 || parts->array.size() > 4096)
    return InvalidRecord();
  if (std::none_of(input->array.begin(), input->array.end(), ShadowedReasoning))
    return {};

  // Old datasets indexed files before restoring the missing reasoning items.
  // Identify the exact source turn, even when two turns used the same file.
  // The normal snapshot verifier still checks the part digest and owner.
  const auto id = item->GetString("id");
  if (id.empty()) return InvalidRecord();
  Json projected = *input;
  std::vector<size_t> positions;
  auto normalized = NormalizeEvalTrajectory(&projected, &positions);
  if (!normalized.ok()) return normalized;
  if (positions.size() != input->array.size()) return InvalidRecord();
  std::map<std::string, std::pair<size_t, size_t>> offsets;
  size_t missed = 0;
  for (size_t i = 0; i < positions.size(); ++i) {
    const auto& message = input->array[i];
    if (positions[i] < missed) return InvalidRecord();
    if (message.GetString("role") == "user")
      offsets.emplace(StoredChatMessageId(id, i),
                      std::pair{positions[i] - missed, positions[i]});
    if (ShadowedReasoning(message)) ++missed;
  }
  auto updated = *parts;
  for (auto& entry : updated.array) {
    const auto* binding = entry.Find("binding");
    const auto* index = entry.Find("index");
    if (!binding || !index || !IsInputInteger(*index) || index->AsInt() < 0)
      return InvalidRecord();
    const auto found = offsets.find(binding->GetString("item_id"));
    if (found == offsets.end()) return InvalidRecord();
    const auto [previous, current] = found->second;
    const auto saved = static_cast<size_t>(index->AsInt());
    if (saved != previous && saved != current) return InvalidRecord();
    Set(&entry, "index", Number(current));
  }
  Set(row, "frozen_response_parts", std::move(updated));
  return {};
}

ObjectReply PublishStoredRun(ObjectStore& objects, const StateAccess& access,
                             const Json& config, const Json& query,
                             ObjectRequest run,
                             std::span<const ObjectRequest> parents) {
  const bool chat = query.GetString("type") == "stored_completions";
  StoredFilters filters;
  auto parsed = ParseStoredFilters(query, &filters);
  if (!parsed.ok()) return parsed;
  if (const auto* filter = query.Find("metadata");
      filter && !filter->IsNull()) {
    std::string param;
    auto status = ValidateChatMetadata(*filter, &param);
    if (!status)
      return BadInput("data_source.source." + param, status.message());
  }
  BinaryAccess auth{access.scope, access.deadline, access.cancelled};
  BinaryStore binary(objects);
  BinaryStage stage;
  auto began = binary.Begin(auth, kBinaryMaxBytes, 900, &stage);
  if (!began.ok()) return began;
  ScopeExit cleanup([&] {
    if (!stage.closed && !stage.commit_unknown &&
        !binary.Abort(auth, &stage).ok())
      objects.RecordAuxiliaryCleanupFailure();
  });
  ObjectRequest page;
  page.operation = ObjectOperation::kList;
  page.kind = chat ? ObjectKind::kChat : ObjectKind::kResponse;
  page.scope = access.scope;
  page.descending = true;
  page.limit = 8;
  std::string buffer;
  DatasetSnapshots snapshots{InputSnapshotStore(objects), auth, {}, {}, {}};
  const auto& source = *run.data.Find("resource")->Find("data_source");
  const bool freeze = ReplaysStoredTrajectory(source);
  ScopeExit release_aliases([&] {
    const BinaryAccess cleanup{
        auth.scope,
        std::chrono::steady_clock::now() + std::chrono::milliseconds(500),
        {}};
    for (auto& hold : snapshots.holds)
      if (!hold.commit_unknown && !stage.commit_unknown &&
          !snapshots.store.Release(cleanup, &hold).ok())
        objects.RecordAuxiliaryCleanupFailure();
  });
  int64_t rows = 0;
  while (rows < filters.limit) {
    auto records = objects.Execute(page, access.deadline, access.cancelled);
    if (!records.ok()) return records;
    const auto* entries = records.value.GetArray("data");
    if (!entries) return InvalidRecord();
    for (const auto& record : entries->array) {
      Json row;
      auto selected = DatasetRow(record, config, query, filters, chat, &row,
                                 freeze ? &snapshots : nullptr);
      if (!selected.ok()) return selected;
      if (row.IsNull()) continue;
      auto line = OutputJson(row);
      if (line.size() > kChatBodyBytes)
        return Error(413, "eval_row_too_large",
                     "Stored input exceeds row capacity");
      line.push_back('\n');
      for (std::string_view rest(line); !rest.empty();) {
        const auto take =
            std::min(rest.size(), kBinaryChunkBytes - buffer.size());
        buffer.append(rest.substr(0, take));
        rest.remove_prefix(take);
        if (buffer.size() == kBinaryChunkBytes) {
          auto appended = binary.Append(auth, &stage, buffer);
          if (!appended.ok()) return appended;
          buffer.clear();
        }
      }
      if (++rows == filters.limit) break;
    }
    if (!records.value.GetBool("has_more")) break;
    const auto cursor = records.value.GetString("last_id");
    if (cursor.empty() || cursor == page.after) return InvalidRecord();
    page.after = cursor;
  }
  if (!buffer.empty()) {
    auto appended = binary.Append(auth, &stage, buffer);
    if (!appended.ok()) return appended;
  }
  if (!snapshots.roots.empty()) {
    auto dependencies = Array();
    for (auto& entry : snapshots.roots)
      dependencies.array.push_back(std::move(entry.second));
    Set(&run.data, "input_snapshots", std::move(dependencies));
  }
  return binary.Publish(auth, &stage, std::move(run), parents);
}
}  // namespace q4t::server::eval_detail
