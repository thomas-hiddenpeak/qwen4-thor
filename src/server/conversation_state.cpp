#include "q4t/server/responses_web_search.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/tool_result_contracts.h"

#include <algorithm>
#include <optional>
#include <span>
#include <unordered_set>

#include "object_protocol.h"
#include "container_tool_credentials.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/responses_compaction.h"
#include "q4t/server/responses_item_shape.h"
#include "stored_read.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr size_t kMaxConversationItems = 4096;
ObjectReply Invalid(std::string message, std::string param = {}) {
  auto error = Error(400, "invalid_request", std::move(message));
  error.value = Object({{"param", String(std::move(param))}});
  return error;
}
ObjectReply StateError() {
  return Error(503, "conversation_state_invalid",
               "Conversation has inconsistent stored state");
}
ObjectReply Result(Json value) {
  ObjectReply result;
  result.value = std::move(value);
  return result;
}
ObjectReply AdmitItems(std::span<const Json> rows, const ItemViewOptions& view,
                       const Json* web, bool page, OptionalMemoryLease* memory) {
  if (!memory) return {};
  const bool images =
      std::ranges::find(view.include, "web_search_call.results") !=
      view.include.end();
  if (ReadFootprint::Items(rows, images ? web : nullptr, page).Admit(*memory))
    return {};
  return Error(503, "conversation_read_memory_exhausted",
               "Insufficient memory to render conversation items");
}

// One record can hold thousands of earlier items even for a tiny mutation.
// The worker guards IPC separately. Keep this claim for staging the history,
// the per-item writes and the public reply, growing it for imported bindings.
ObjectReply AdmitMutation(OptionalMemoryLease* memory,
                          const ReadFootprint& cost, bool recheck = false) {
  const auto bytes = cost.GuardedBytes();
  if (!memory || !bytes ||
      (memory->GrowGuardedTo(bytes) &&
       (!recheck || memory->CheckRemaining(bytes))))
    return {};
  return Error(503, "conversation_write_memory_exhausted",
               "Insufficient memory to change conversation items");
}

bool ValidScope(const StateAccess& access) {
  return !access.scope.empty() && access.scope.size() <= 256;
}
size_t Characters(std::string_view value) {
  return std::count_if(value.begin(), value.end(), [](unsigned char byte) {
    return (byte & 0xc0) != 0x80;
  });
}
ObjectReply ValidateItems(const Json& items) {
  if (!items.IsArray() || items.array.size() > 20)
    return Invalid("At most 20 items may be added at a time", "items");
  std::unordered_set<std::string> ids;
  for (size_t i = 0; i < items.array.size(); ++i) {
    const auto& item = items.array[i];
    const auto path = "items[" + std::to_string(i) + ']';
    ChatPlanError error;
    const auto type = item.GetString("type");
    const bool custom =
        type == "custom_tool_call" || type == "custom_tool_call_output";
    auto status = ValidateResponsesItemShape(
        custom ? ProjectStoredItem(item, {}, StoredItemView::kConversation)
               : item,
        ResponsesItemShape::kConversation, &error, path);
    if (!status) {
      auto result = Error(error.http_status, error.code, status.message());
      result.value = Object({{"param", String(error.param)}});
      return result;
    }
    const auto id = item.GetString("id");
    if (!ValidId(id) || !ids.insert(id).second)
      return Invalid("Invalid or repeated item identity", path + ".id");
  }
  return {};
}
ObjectRequest Write(ObjectKind kind, const std::string& id, int64_t revision,
                    Json data, const StateAccess& access) {
  ObjectRequest request;
  request.operation = ObjectOperation::kPut;
  request.kind = kind;
  request.id = id;
  request.scope = access.scope;
  request.expected_revision = revision;
  request.ttl_seconds = 0;
  request.data = std::move(data);
  return request;
}
void Hide(Json* value, const std::string& key, bool nullable = true) {
  if (!value->IsObject()) return;
  if (nullable) {
    if (value->Has(key)) Set(value, key, Json());
  } else {
    std::erase_if(value->object,
                  [&](const auto& field) { return field.first == key; });
  }
}
Json Page(Json items, bool more) {
  const auto first =
      items.array.empty() ? "" : items.array.front().GetString("id");
  const auto last =
      items.array.empty() ? "" : items.array.back().GetString("id");
  return Object({{"object", String("list")},
                 {"data", std::move(items)},
                 {"first_id", String(first)},
                 {"last_id", String(last)},
                 {"has_more", Boolean(more)}});
}
}  // namespace

ObjectReply NormalizeObjectMetadata(const Json& metadata,
                                    ObjectMetadataLimits limits) {
  if (metadata.IsNull()) return Result(Object());
  if (!metadata.IsObject() || metadata.object.size() > limits.entries)
    return Invalid("metadata requires at most " +
                       std::to_string(limits.entries) + " entries",
                   "metadata");
  std::unordered_set<std::string> seen;
  for (const auto& [key, value] : metadata.object) {
    if (Characters(key) > limits.key_characters || !value.IsString() ||
        Characters(value.str) > limits.value_characters ||
        !seen.insert(key).second)
      return Invalid("metadata keys/values require at most " +
                         std::to_string(limits.key_characters) + "/" +
                         std::to_string(limits.value_characters) +
                         " characters",
                     InputParamPath("metadata", key));
  }
  return Result(metadata);
}

ObjectReply NormalizeConversationMetadata(const Json& metadata) {
  return NormalizeObjectMetadata(
      metadata, {.entries = 16, .key_characters = 64, .value_characters = 512});
}

Status ParseItemViewOptions(const Json& query, ItemViewOptions* options,
                            ChatPlanError* error, bool pagination) {
  *options = {};
  *error = {};
  auto status = pagination
                    ? InputFields(query, {"after", "limit", "order", "include"},
                                  &error->param, "query")
                    : InputFields(query, {"include"}, &error->param, "query");
  if (!status) return status;
  const auto fail = [&](std::string field, std::string message) {
    *error = {"invalid_request", std::move(field), 400};
    return Status::Fail(std::move(message));
  };
  if (const auto* limit = query.Find("limit")) {
    if (!IsInputInteger(*limit) || limit->number < 1 || limit->number > 100)
      return fail("limit", "limit requires an integer between 1 and 100");
    options->limit = limit->AsInt();
  }
  if (const auto* after = query.Find("after")) {
    if (!after->IsString() || !ValidId(after->str))
      return fail("after", "Invalid item cursor");
    options->after = after->str;
  }
  if (const auto* order = query.Find("order")) {
    if (!order->IsString() || (order->str != "asc" && order->str != "desc"))
      return fail("order", "order requires asc or desc");
    options->descending = order->str == "desc";
  }
  if (const auto* include = query.Find("include")) {
    auto parsed = ParseResponseIncludes(*include, &options->include, error);
    if (!parsed) {
      error->param = "include";
      return parsed;
    }
  }
  return {};
}

Json ProjectStoredItem(const Json& item, const ItemViewOptions& options,
                       StoredItemView view) {
  return ProjectStoredItem(item, options, view, nullptr);
}

Json ProjectStoredItem(const Json& item, const ItemViewOptions& options,
                       StoredItemView view, const Json* web_content) {
  auto result = item;
  RemoveDiscoveredContainerSecrets(result);
  if (view == StoredItemView::kAgentSession) return result;
  const auto included = [&](std::string_view key) {
    return std::find(options.include.begin(), options.include.end(), key) !=
           options.include.end();
  };
  const auto type = result.GetString("type");
  if (type == "mcp_approval_response" && !result.Has("request_id")) {
    if (const auto* target = item.Find("approval_request_id");
        target && target->IsString())
      Set(&result, "request_id", *target);
  }
  if (type == "local_shell_call_output" && !result.Has("call_id")) {
    if (const auto* id = item.Find("id"); id && id->IsString())
      Set(&result, "call_id", *id);
  }
  // The SDK's conversation union uses the base custom-call types. Its
  // Responses input_items list uses the Item variants with status instead.
  if (view == StoredItemView::kConversation &&
      (type == "custom_tool_call" || type == "custom_tool_call_output")) {
    Hide(&result, "status", false);
    Hide(&result, "created_by", false);
  }
  if (type == "file_search_call" && !included("file_search_call.results"))
    Hide(&result, "results");
  if (type == "web_search_call") {
    if (included("web_search_call.results"))
      ProjectWebImageResults(web_content, &result);
    else
      Hide(&result, "results");
    if (result.Has("action") && !included("web_search_call.action.sources"))
      Hide(&Field(result, "action"), "sources", false);
  }
  if (type == "code_interpreter_call" &&
      !included("code_interpreter_call.outputs"))
    Hide(&result, "outputs");
  if (type == "computer_call_output" && result.Has("output") &&
      !included("computer_call_output.output.image_url"))
    Hide(&Field(result, "output"), "image_url", false);
  if (type == "reasoning" && !included("reasoning.encrypted_content"))
    Hide(&result, "encrypted_content");
  if (type == "message" && result.GetArray("content")) {
    for (auto& part : Field(result, "content").array) {
      if (part.GetString("type") == "input_image" &&
          !included("message.input_image.image_url"))
        Hide(&part, "image_url");
      if (part.GetString("type") == "output_text" &&
          (!included("message.output_text.logprobs") || !part.Has("logprobs")))
        Set(&part, "logprobs", Array());
    }
  }
  return result;
}

ObjectReply PageStoredItems(const Json& items, const ItemViewOptions& options,
                            StoredItemView view) {
  return PageStoredItems(items, options, view, nullptr);
}

ObjectReply PageStoredItems(const Json& items, const ItemViewOptions& options,
                            StoredItemView view, const Json* web_content,
                            const StoredPageAdmission& admit) {
  if (!items.IsArray()) return StateError();
  if (options.limit < 1 || options.limit > 100)
    return Invalid("limit requires an integer between 1 and 100", "limit");
  const auto size = items.array.size();
  size_t start = 0;
  if (!options.after.empty()) {
    const auto found = std::find_if(
        items.array.begin(), items.array.end(), [&](const auto& item) {
          return item.GetString("id") == options.after;
        });
    if (found == items.array.end())
      return Invalid("Cursor does not belong to this item list", "after");
    const auto index = static_cast<size_t>(found - items.array.begin());
    start = options.descending ? size - index : index + 1;
  }
  const auto end = std::min(size, start + options.limit);
  if (admit) {
    const auto first = options.descending ? size - end : start;
    auto result = admit(std::span(items.array).subspan(first, end - start));
    if (!result.ok()) return result;
  }
  auto page = Array();
  page.array.reserve(end - start);
  for (size_t i = start; i < end; ++i)
    page.array.push_back(
        ProjectStoredItem(items.array[options.descending ? size - 1 - i : i],
                          options, view, web_content));
  return Result(Page(std::move(page), end < size));
}

ObjectReply ConversationState::Read(const std::string& id,
                                    const StateAccess& access) {
  if (!ValidScope(access))
    return Error(503, "object_scope_unavailable",
                 "Authenticated scope unavailable");
  if (!ValidId(id)) return Invalid("Invalid conversation identity");
  ObjectRequest request;
  request.kind = ObjectKind::kConversation;
  request.id = id;
  request.scope = access.scope;
  auto result = objects_.Execute(request, access.deadline, access.cancelled);
  if (!result.ok()) return result;
  const auto* data = result.value.Find("data");
  const auto* resource = data ? data->Find("resource") : nullptr;
  const auto* items = data ? data->GetArray("items") : nullptr;
  if (!resource || !items || resource->GetString("id") != id ||
      resource->GetString("object") != "conversation" ||
      result.value.GetInt("revision") < 1 ||
      items->array.size() > kMaxConversationItems)
    return StateError();
  RemoveContainerHistorySecrets(Field(Field(result.value, "data"), "items"));
  return result;
}

ObjectReply ConversationState::Publish(const std::string& id, int64_t revision,
                                       Json data, size_t added,
                                       const StateAccess& access,
                                       const StoredWrite& write,
                                       const ItemViewOptions* view,
                                       OptionalMemoryLease* memory) {
  std::vector<ObjectRequest> mutations;
  const auto* all_items = data.GetArray("items");
  if (!all_items || added > all_items->array.size()) return StateError();
  RemoveContainerHistorySecrets(Field(data, "items"));
  auto items = std::span(Field(data, "items").array);
  const auto new_items = items.last(added);
  ReadFootprint cost;
  const bool images =
      view && std::ranges::find(view->include, "web_search_call.results") !=
                  view->include.end();
  if (memory) {
    cost.Add(data);
    for (const auto& item : new_items) {
      cost.Add(item);
      if (view)
        cost.ItemExtras(item, images ? data.Find("web_content") : nullptr);
    }
    auto admitted = AdmitMutation(memory, cost, true);
    if (!admitted.ok()) return admitted;
  }
  auto bindings =
      data.Find("input_snapshots") ? *data.Find("input_snapshots") : Json();
  const auto history = items.first(items.size() - added);
  auto targets = ResolveFunctionOutputIds(history, new_items, "items");
  if (!targets.ok()) return targets;
  auto checked = MergeInputSnapshots(Json(), *all_items, &bindings);
  if (!checked.ok()) return checked;
  auto contracts =
      data.Find("tool_contracts") ? *data.Find("tool_contracts") : Json();
  auto web = data.Find("web_content") ? *data.Find("web_content") : Json();
  auto web_checked = MergeWebContexts(Json(), *all_items, &web);
  if (!web_checked.ok()) return web_checked;
  checked = MergeToolResultContracts(Json(), *all_items, &contracts);
  if (!checked.ok()) return checked;
  std::vector<int64_t> item_revisions;
  for (const auto& item : new_items) {
    ObjectRequest get;
    get.kind = ObjectKind::kConversationItem;
    get.scope = access.scope;
    get.id = item.GetString("id");
    auto previous = objects_.Execute(get, access.deadline, access.cancelled);
    int64_t item_revision = 0;
    if (previous.ok()) {
      const auto* old_data = previous.value.Find("data");
      const auto* old_item = old_data ? old_data->Find("item") : nullptr;
      if (!old_item) return StateError();
      if (memory) {
        cost.Add(*old_data);
        if (images) cost.ItemExtras(item, old_data->Find("web_content"));
        auto admitted = AdmitMutation(memory, cost);
        if (!admitted.ok()) return admitted;
      }
      auto identical =
          CompareStoredItem(*old_item, item, old_data->Find("web_content"));
      if (!identical.ok()) return identical;
      if (const auto* bound = old_data->Find("input_snapshots")) {
        checked = MergeInputSnapshots(*bound, *all_items, &bindings);
        if (!checked.ok()) return checked;
      }
      if (const auto* bound = old_data->Find("tool_contracts")) {
        checked = MergeToolResultContracts(*bound, *all_items, &contracts);
        if (!checked.ok()) return checked;
      }
      if (const auto* bound = old_data->Find("web_content")) {
        checked = MergeWebContexts(*bound, *all_items, &web);
        if (!checked.ok()) return checked;
      }
      // Imported items keep their original binding, including explicit null
      // for legacy items. This conversation cannot retroactively grant one.
      checked = BindToolResultContracts(Object(), Array({item}), &contracts);
      if (!checked.ok()) return checked;
      item_revision = previous.value.GetInt("revision");
    } else if (previous.http_status != 404) {
      return previous;
    }
    item_revisions.push_back(item_revision);
  }
  // Newly supplied calls can follow explicit discovery/additional_tools in
  // this conversation. Bind at that actual position after all imported
  // invocation contracts have been collected, before publishing any item.
  checked = BindToolResultContracts(Object(), *all_items, &contracts);
  if (!checked.ok()) return checked;
  checked = CheckConversationToolResults(history, new_items, contracts, access);
  if (!checked.ok()) return checked;
  size_t index = 0;
  for (const auto& item : new_items) {
    Json own;
    checked = SelectInputSnapshots(bindings, Array({item}), &own);
    if (!checked.ok()) return checked;
    Json own_contracts;
    checked =
        MergeToolResultContracts(contracts, Array({item}), &own_contracts);
    if (!checked.ok()) return checked;
    Json own_web;
    checked = MergeWebContexts(web, Array({item}), &own_web);
    if (!checked.ok()) return checked;
    mutations.push_back(Write(ObjectKind::kConversationItem,
                              item.GetString("id"), item_revisions[index++],
                              Object({{"item", item},
                                      {"input_snapshots", own},
                                      {"tool_contracts", own_contracts},
                                      {"web_content", own_web}}),
                              access));
  }
  auto visible = Array();
  if (view)
    for (const auto& item : new_items)
      visible.array.push_back(
          ProjectStoredItem(item, *view, StoredItemView::kConversation, &web));
  if (write.Enabled())
    mutations.emplace_back(write.Receipt(
        access, id, view ? std::span<const Json>(new_items)
                         : std::span<const Json>()));
  Set(&data, "input_snapshots", std::move(bindings));
  Set(&data, "tool_contracts", std::move(contracts));
  Set(&data, "web_content", std::move(web));
  mutations.insert(mutations.begin(), Write(ObjectKind::kConversation, id,
                                            revision, std::move(data), access));
  auto written =
      objects_.ExecuteBatch(mutations, access.deadline, access.cancelled);
  if (!written.ok() || !view) return written;
  return Result(Page(std::move(visible), false));
}

ObjectReply ConversationState::Create(const Json& metadata, const Json& items,
                                      const StateAccess& access,
                                      const StoredWrite& write) {
  if (!ValidScope(access))
    return Error(503, "object_scope_unavailable",
                 "Authenticated scope unavailable");
  auto normalized = NormalizeConversationMetadata(metadata);
  if (!normalized.ok()) return normalized;
  auto valid = ValidateItems(items);
  if (!valid.ok()) return valid;
  std::optional<OptionalMemoryLease> local;
  auto* memory = ReadLease(local, write_memory_);
  if (memory) {
    ReadFootprint cost;
    cost.Add(items);
    cost.Add(normalized.value);
    auto admitted = AdmitMutation(memory, cost);
    if (!admitted.ok()) return admitted;
  }
  const auto id = NewObjectId(ObjectKind::kConversation);
  if (id.empty())
    return Error(503, "object_identity_unavailable",
                 "Conversation identity unavailable");
  const auto created_at =
      std::chrono::duration_cast<std::chrono::seconds>(
          std::chrono::system_clock::now().time_since_epoch())
          .count();
  auto resource = Object({{"id", String(id)},
                          {"object", String("conversation")},
                          {"created_at", Number(created_at)},
                          {"metadata", normalized.value}});
  auto written =
      Publish(id, 0, Object({{"resource", resource}, {"items", items}}),
              items.array.size(), access, write, nullptr, memory);
  if (!written.ok()) {
    // Concurrent creators can both observe a missing receipt. Only the
    // winner's conversation and its items can commit.
    if (!written.commit_unknown && written.http_status == 409) {
      if (auto receipt = write.Find(objects_, access)) {
        if (!receipt->ok()) return std::move(*receipt);
        return Replay(receipt->value, normalized.value, nullptr, access,
                      nullptr);
      }
    }
    // A lost receipt must be reconciled by this exact generated identity.
    if (written.commit_unknown) written.value = Object({{"id", String(id)}});
    return written;
  }
  return Result(std::move(resource));
}

ObjectReply ConversationState::Replay(const Json& receipt, const Json& metadata,
                                      const ItemViewOptions* view,
                                      const StateAccess& access,
                                      OptionalMemoryLease* memory) {
  auto existing = Read(receipt.GetString("resource_id"), access);
  if (!existing.ok()) {
    if (existing.http_status == 404)
      return Error(409, "stored_result_unavailable",
                   "The original conversation is no longer available");
    return existing;
  }
  const auto& data = *existing.value.Find("data");
  const auto* ids = receipt.GetArray("item_ids");
  if (!ids) return StateError();
  if (!view) {
    if (!ids->array.empty()) return StateError();
    auto resource = *data.Find("resource");
    Set(&resource, "metadata", metadata);
    return Result(std::move(resource));
  }
  // Appended items retain their original order. Deletions before the batch
  // can shift its offset, so resolve the actual IDs before copying anything.
  auto items = std::span(data.GetArray("items")->array);
  if (ids->array.empty()) return Result(Page(Array(), false));
  while (!items.empty() &&
         items.front().GetString("id") != ids->array.front().str)
    items = items.subspan(1);
  if (items.size() < ids->array.size() ||
      !std::equal(ids->array.begin(), ids->array.end(), items.begin(),
                  [](const auto& key, const auto& item) {
                    return key.IsString() && ValidId(key.str) &&
                           key.str == item.GetString("id");
                  }))
    return Error(409, "stored_result_unavailable",
                 "The original conversation items are no longer available");
  items = items.first(ids->array.size());
  const auto* web = data.Find("web_content");
  std::optional<OptionalMemoryLease> local;
  auto admitted = AdmitItems(items, *view, web, true, ReadLease(local, memory));
  if (!admitted.ok()) return admitted;
  auto visible = Array();
  for (const auto& item : items)
    visible.array.push_back(
        ProjectStoredItem(item, *view, StoredItemView::kConversation, web));
  return Result(Page(std::move(visible), false));
}

ObjectReply ConversationState::Retrieve(const std::string& id,
                                        const StateAccess& access) {
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  return Result(*existing.value.Find("data")->Find("resource"));
}

ObjectReply ConversationState::Update(const std::string& id,
                                      const Json& metadata,
                                      const StateAccess& access,
                                      OptionalMemoryLease* memory, bool sdk_retry,
                                      const StoredWrite& write) {
  auto normalized = NormalizeConversationMetadata(metadata);
  if (!normalized.ok()) return normalized;
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  auto receipt = write.Find(objects_, access, id);
  if (receipt && !receipt->ok()) return std::move(*receipt);
  if (sdk_retry && !receipt) return StoredWriteReplay();
  std::optional<OptionalMemoryLease> local;
  auto& data = Field(existing.value, "data");
  auto admitted =
      AdmitStoredMetadata(data, normalized.value, ReadLease(local, memory));
  if (!admitted.ok()) return admitted;
  Set(&Field(data, "resource"), "metadata", normalized.value);
  auto resource = *data.Find("resource");
  if (receipt) return Result(std::move(resource));
  auto written = write.Commit(
      objects_, access,
      Write(ObjectKind::kConversation, id, existing.value.GetInt("revision"),
            std::move(data), access));
  return written.ok() ? Result(std::move(resource)) : written;
}

ObjectReply ConversationState::Erase(const std::string& id,
                                     const StateAccess& access) {
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  ObjectRequest request;
  request.kind = ObjectKind::kConversation;
  request.operation = ObjectOperation::kErase;
  request.scope = access.scope;
  request.id = id;
  request.expected_revision = existing.value.GetInt("revision");
  auto written = objects_.Execute(request, access.deadline, access.cancelled);
  return written.ok()
             ? Result(Object({{"id", String(id)},
                              {"object", String("conversation.deleted")},
                              {"deleted", Boolean(true)}}))
             : written;
}

ObjectReply ConversationState::PlanCompaction(
    const std::string& id, const Json& metadata, const Json& raw,
    const Json& resolved, const ItemViewOptions& view,
    const StateAccess& access, ConversationCompaction* plan,
    const StoredWrite& write) {
  if (!plan)
    return Error(503, "compaction_executor_unavailable",
                 "Context compaction executor is not available");
  if (!raw.IsArray() || !resolved.IsArray() || raw.array.empty() ||
      raw.array.size() != resolved.array.size() ||
      resolved.array.back().GetString("type") != "compaction_trigger")
    return Invalid("Missing final compaction trigger", "items");
  ConversationCompaction work;
  work.write = write;
  work.id = id;
  work.scope = access.scope;
  work.metadata = metadata;
  work.view = view;
  work.new_items = raw.array.size() - 1;
  work.input = Array();
  if (auto budget = OptionalMemoryBudget::Service())
    work.reservation = std::make_shared<OptionalMemoryLease>(budget);
  auto* memory = work.reservation ? work.reservation.get() : write_memory_;
  ReadFootprint cost;
  if (memory) {
    cost.Add(raw);
    cost.Add(resolved);
    cost.Add(metadata);
  }
  if (!id.empty()) {
    auto base = Read(id, access);
    if (!base.ok()) return base;
    const auto& current = *base.value.Find("data")->GetArray("items");
    if (current.array.size() + raw.array.size() > kMaxConversationItems)
      return Error(413, "conversation_item_limit",
                   "Conversation item limit exceeded");
    std::unordered_set<std::string> new_ids;
    for (const auto& item : resolved.array) new_ids.insert(item.GetString("id"));
    for (const auto& item : current.array)
      if (new_ids.contains(item.GetString("id")))
        return Error(409, "item_already_in_conversation",
                     "Item already belongs to this conversation");
    if (memory) {
      cost.Add(*base.value.Find("data"));
      auto admitted = AdmitMutation(memory, cost);
      if (!admitted.ok()) return admitted;
    }
    for (const auto& item : current.array) {
      work.input.array.push_back(
          Object({{"type", String("item_reference")},
                  {"id", String(item.GetString("id"))}}));
    }
    work.prefix_items = current.array.size();
    work.revision = base.value.GetInt("revision");
  } else {
    auto admitted = AdmitMutation(memory, cost);
    if (!admitted.ok()) return admitted;
  }
  // Re-resolve the client's new inputs under the generation owner. In
  // particular, keep references so their private file/tool bindings survive.
  work.input.array.insert(work.input.array.end(), raw.array.begin(),
                          raw.array.end() - 1);
  *plan = std::move(work);
  return {};
}

ObjectReply ConversationState::CommitCompaction(
    const ConversationCompaction& plan, const Json& resolved_input,
    const Json& sealed_item, const StateAccess& access) {
  const auto id = sealed_item.GetString("id");
  if (plan.scope != access.scope || !ValidScope(access) ||
      !resolved_input.IsArray() || plan.prefix_items > resolved_input.array.size() ||
      resolved_input.array.size() - plan.prefix_items != plan.new_items ||
      sealed_item.GetString("type") != "compaction" || id.empty() ||
      ResponsesCompactionId(sealed_item.GetString("encrypted_content")) != id)
    return StateError();
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded", "Compaction expired");
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "Compaction cancelled");
  std::optional<OptionalMemoryLease> local;
  auto* memory = plan.reservation ? plan.reservation.get()
                                  : ReadLease(local, write_memory_);
  if (memory) {
    ReadFootprint cost;
    cost.Add(resolved_input);
    cost.Add(sealed_item);
    auto admitted = AdmitMutation(memory, cost, true);
    if (!admitted.ok()) return admitted;
  }
  auto items = Array();
  items.array.insert(items.array.end(),
                     resolved_input.array.begin() + plan.prefix_items,
                     resolved_input.array.end());
  items.array.push_back(sealed_item);
  ConversationState writer(objects_, memory);
  return plan.id.empty()
             ? writer.Create(plan.metadata, items, access, plan.write)
             : writer.AppendAtRevision(plan.id, items, plan.view, access,
                                       plan.revision, plan.write);
}

ObjectReply ConversationState::Append(const std::string& id, const Json& items,
                                      const ItemViewOptions& options,
                                      const StateAccess& access,
                                      const StoredWrite& write) {
  return AppendAtRevision(id, items, options, access, -1, write);
}

ObjectReply ConversationState::AppendAtRevision(
    const std::string& id, const Json& items, const ItemViewOptions& options,
    const StateAccess& access, int64_t expected_revision,
    const StoredWrite& write) {
  auto valid = ValidateItems(items);
  if (!valid.ok()) return valid;
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  if (expected_revision >= 0 &&
      existing.value.GetInt("revision") != expected_revision)
    return Error(409, "conversation_revision_conflict",
                 "Conversation changed during compaction");
  auto data = std::move(Field(existing.value, "data"));
  auto& current = Field(data, "items").array;
  if (items.array.size() + current.size() > kMaxConversationItems)
    return Error(413, "conversation_item_limit",
                 "Conversation item limit exceeded");
  std::unordered_set<std::string> ids;
  for (const auto& item : current) ids.insert(item.GetString("id"));
  for (const auto& item : items.array)
    if (!ids.insert(item.GetString("id")).second)
      return Error(409, "item_already_in_conversation",
                   "Item already belongs to this conversation");
  std::optional<OptionalMemoryLease> local;
  auto* memory = ReadLease(local, write_memory_);
  if (memory) {
    ReadFootprint cost;
    cost.Add(data);
    cost.Add(items);
    auto admitted = AdmitMutation(memory, cost);
    if (!admitted.ok()) return admitted;
  }
  current.insert(current.end(), items.array.begin(), items.array.end());
  return Publish(id, existing.value.GetInt("revision"), std::move(data),
                 items.array.size(), access, write, &options, memory);
}

ObjectReply ConversationState::ListItems(const std::string& id,
                                         const ItemViewOptions& options,
                                         const StateAccess& access,
                                         OptionalMemoryLease* memory) {
  std::optional<OptionalMemoryLease> local;
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  const auto& data = *existing.value.Find("data");
  const auto* web = data.Find("web_content");
  const auto admit = [&](std::span<const Json> rows) {
    return AdmitItems(rows, options, web, true, ReadLease(local, memory));
  };
  return PageStoredItems(*data.Find("items"), options,
                         StoredItemView::kConversation, web, admit);
}

ObjectReply ConversationState::RetrieveItem(const std::string& id,
                                            const std::string& item_id,
                                            const ItemViewOptions& options,
                                            const StateAccess& access,
                                            OptionalMemoryLease* memory) {
  std::optional<OptionalMemoryLease> local;
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  const auto& data = *existing.value.Find("data");
  const auto* web = data.Find("web_content");
  for (const auto& item : data.GetArray("items")->array) {
    if (item.GetString("id") != item_id) continue;
    auto admitted =
        AdmitItems({&item, 1}, options, web, false, ReadLease(local, memory));
    if (!admitted.ok()) return admitted;
    return Result(
        ProjectStoredItem(item, options, StoredItemView::kConversation, web));
  }
  return Error(404, "object_not_found",
               "Item does not belong to this conversation");
}

ObjectReply ConversationState::EraseItem(const std::string& id,
                                         const std::string& item_id,
                                         const StateAccess& access) {
  auto existing = Read(id, access);
  if (!existing.ok()) return existing;
  auto data = std::move(Field(existing.value, "data"));
  auto& items = Field(data, "items").array;
  const auto match = [&](const auto& item) {
    return item.GetString("id") == item_id;
  };
  if (std::ranges::none_of(items, match))
    return Error(404, "object_not_found",
                 "Item does not belong to this conversation");
  std::optional<OptionalMemoryLease> local;
  if (auto* memory = ReadLease(local, write_memory_)) {
    ReadFootprint cost;
    cost.Add(data);
    auto admitted = AdmitMutation(memory, cost);
    if (!admitted.ok()) return admitted;
  }
  std::erase_if(items, match);
  if (const auto* bindings = data.Find("input_snapshots")) {
    Json retained;
    auto checked =
        SelectInputSnapshots(*bindings, *data.Find("items"), &retained);
    if (!checked.ok()) return checked;
    Set(&data, "input_snapshots", std::move(retained));
  }
  if (const auto* contracts = data.Find("tool_contracts")) {
    Json retained;
    auto checked =
        MergeToolResultContracts(*contracts, Field(data, "items"), &retained);
    if (!checked.ok()) return checked;
    Set(&data, "tool_contracts", std::move(retained));
  }
  if (const auto* web = data.Find("web_content")) {
    Json retained;
    auto checked = MergeWebContexts(*web, Field(data, "items"), &retained);
    if (!checked.ok()) return checked;
    Set(&data, "web_content", std::move(retained));
  }
  auto resource = *data.Find("resource");
  auto written = objects_.Execute(
      Write(ObjectKind::kConversation, id, existing.value.GetInt("revision"),
            std::move(data), access),
      access.deadline, access.cancelled);
  return written.ok() ? Result(std::move(resource)) : written;
}
}  // namespace q4t::server
