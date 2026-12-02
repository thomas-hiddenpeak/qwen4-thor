#include "chatkit_retry.h"

#include <algorithm>
#include <iterator>
#include <unordered_map>
#include <unordered_set>

#include "chatkit_attachments.h"
#include "chatkit_thread_state.h"
#include "object_protocol.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_web_search.h"
#include "q4t/server/tool_result_contracts.h"

namespace q4t::server::chatkit_detail {
namespace {
using namespace object_detail;

ObjectReply Corrupt() {
  return Error(503, "chatkit_record_invalid", "Inconsistent retry history");
}

bool IsUser(const Json& item) {
  return item.GetString("type") == "message" &&
         item.GetString("role") == "user";
}

// A new child turn appends to the predecessor's committed messages. Save
// its prefix length and identity so retry needs only the current owned
// journal, even after a user deletes an older Response.
ObjectReply MakeAgentCheckpoint(const Json& tree, Json* checkpoint) {
  *checkpoint = Array();
  for (const auto& child : tree.array) {
    const auto* messages = child.GetArray("messages");
    std::string digest;
    if (!messages || !InputValueIdentity(*messages, &digest)) return Corrupt();
    auto row = Object();
    for (const auto& field : child.object)
      if (field.first != "messages") row.object.push_back(field);
    Set(&row, "message_count", Number(messages->array.size()));
    Set(&row, "messages_sha256", String(std::move(digest)));
    checkpoint->array.push_back(std::move(row));
  }
  return {};
}

ObjectReply RewindAgents(const Json& checkpoint, const Json& record,
                         Json* tree) {
  const auto* current = record.GetArray("agent_tree");
  if (!checkpoint.IsArray() || !current) return Corrupt();
  std::unordered_map<std::string, const Json*> children;
  for (const auto& child : current->array) {
    const auto name = child.GetString("name");
    if (name.empty() || !children.emplace(name, &child).second)
      return Corrupt();
  }
  auto restored = Array();
  for (const auto& row : checkpoint.array) {
    const auto found = children.find(row.GetString("name"));
    if (found == children.end()) return Corrupt();
    const auto* messages = found->second->GetArray("messages");
    const auto count = row.GetInt("message_count", -1);
    if (!messages || count < 1 ||
        static_cast<size_t>(count) > messages->array.size())
      return Corrupt();
    auto prefix = Array();
    prefix.array.assign(messages->array.begin(),
                        messages->array.begin() + count);
    std::string digest;
    if (!InputValueIdentity(prefix, &digest) ||
        digest != row.GetString("messages_sha256"))
      return Corrupt();
    auto child = row;
    std::erase_if(child.object, [](const auto& field) {
      return field.first == "message_count" || field.first == "messages_sha256";
    });
    Set(&child, "messages", std::move(prefix));
    restored.array.push_back(std::move(child));
    children.erase(found);
  }
  *tree = std::move(restored);
  return {};
}
}  // namespace

ObjectReply RememberAgentTree(const Json& tree, Json* thread_data) {
  if (tree.IsNull() || (tree.IsArray() && tree.array.empty())) return {};
  const auto* items = thread_data->GetArray("items");
  if (!tree.IsArray() || !items || items->array.empty()) return Corrupt();
  const auto& user = items->array.back();
  if (user.GetString("type") != "chatkit.user_message") return {};
  const auto id = user.GetString("id");
  if (id.empty()) return Corrupt();
  Json checkpoint;
  auto captured = MakeAgentCheckpoint(tree, &checkpoint);
  if (!captured.ok()) return captured;
  const auto* checkpoints = thread_data->Find("agent_checkpoints");
  if (checkpoints) {
    if (!checkpoints->IsObject()) return Corrupt();
    // Consecutive ordinary turns share the same checkpoint.
    for (auto it = items->array.rbegin(); it != items->array.rend(); ++it) {
      const auto* prior = checkpoints->Find(it->GetString("id"));
      if (!prior) continue;
      if (!prior->IsArray()) return Corrupt();
      if (OutputJson(*prior) == OutputJson(checkpoint)) return {};
      break;
    }
  } else {
    Set(thread_data, "agent_checkpoints", Object());
  }
  Set(&Field(*thread_data, "agent_checkpoints"), id, std::move(checkpoint));
  return {};
}

ObjectReply SelectRetryHistory(const Json& record, std::string_view item_id,
                               Json* thread_data, Json* user,
                               RetryHistory* history) {
  auto& visible = Field(*thread_data, "items");
  const auto* saved = record.GetArray("history");
  const auto* response = record.Find("response");
  const auto* thread = thread_data->Find("thread");
  if (!visible.IsArray() || !saved || !response || !thread ||
      record.GetString("chatkit_thread_id") != thread->GetString("id") ||
      response->GetString("id") != thread_data->GetString("last_response"))
    return Corrupt();

  const auto target = std::ranges::find_if(visible.array, [&](const Json& row) {
    return row.GetString("id") == item_id;
  });
  if (target == visible.array.end()) return {};
  const auto browser_user = [](const Json& item) {
    return item.GetString("type") == "chatkit.user_message";
  };
  if (!browser_user(*target)) {
    auto error = Error(400, "invalid_request", "Retry requires a user message");
    error.value = Object({{"param", String("item_id")}});
    return error;
  }
  // Released threads use a separate browser ID for the same user input.
  // The ordered user turns are shared; tool results are separate model items.
  const auto ordinal =
      std::count_if(visible.array.begin(), target, browser_user);
  if (std::ranges::count_if(visible.array, browser_user) !=
      std::ranges::count_if(saved->array, IsUser))
    return Corrupt();
  auto end = saved->array.begin();
  for (auto index = ordinal; end != saved->array.end(); ++end) {
    if (IsUser(*end) && index-- == 0) break;
  }
  if (end == saved->array.end() || end->GetString("id").empty())
    return Corrupt();
  const auto browser = ClientItem(*target);
  const auto* attachments = browser.GetArray("attachments");
  const auto* parts = browser.GetArray("content");
  if (!parts || !attachments || !end->GetArray("content")) return Corrupt();
  auto model = Array(), public_parts = Array();
  const auto& original = end->GetArray("content")->array;
  if (attachments->array.size() > original.size()) return Corrupt();
  for (const auto& attachment : attachments->array) {
    const auto* id = attachment.Find("id");
    if (!id || !id->IsString()) return Corrupt();
    // Early releases forwarded every generic browser file as a document.
    // Keep its stored modality and verify the entire canonical message below.
    if (attachment.GetString("type") == "file" &&
        original[model.array.size()].GetString("type") == "input_file")
      model.array.push_back(
          Object({{"type", String("input_file")}, {"file_id", *id}}));
    else
      model.array.push_back(AttachmentModelInput(attachment));
  }
  if (const auto* quote = browser.Find("quoted_text"))
    model.array.push_back(
        Object({{"type", String("input_text")}, {"text", *quote}}));
  auto projected = AppendUserContent(*parts, &public_parts, &model);
  std::string expected, actual;
  if (!projected.ok() || !InputValueIdentity(model, &expected) ||
      !InputValueIdentity(*end->GetArray("content"), &actual) ||
      actual != expected)
    return Corrupt();
  history->source_response_id = response->GetString("id");
  history->items = Array();
  history->items.array.assign(saved->array.begin(), end + 1);
  const Json empty;
  const auto field = [&](const char* name) -> const Json& {
    const auto* value = record.Find(name);
    return value ? *value : empty;
  };
  auto valid = SelectInputSnapshots(field("input_snapshots"), history->items,
                                    &history->snapshots);
  if (!valid.ok()) return valid;
  valid = MergeToolResultContracts(field("tool_contracts"), history->items,
                                   &history->contracts);
  if (!valid.ok()) return valid;
  valid = MergeWebContexts(field("web_content"), history->items,
                           &history->web_content);
  if (!valid.ok()) return valid;

  history->agent_tree = {};
  if (const auto* checkpoints = thread_data->Find("agent_checkpoints")) {
    if (!checkpoints->IsObject()) return Corrupt();
    for (auto it = std::make_reverse_iterator(target + 1);
         it != visible.array.rend(); ++it) {
      const auto* checkpoint = checkpoints->Find(it->GetString("id"));
      if (!checkpoint) continue;
      auto restored = RewindAgents(*checkpoint, record, &history->agent_tree);
      if (!restored.ok()) return restored;
      break;
    }
  }
  *user = *target;
  visible.array.erase(target + 1, visible.array.end());
  if (thread_data->Has("feedback") || thread_data->Has("agent_checkpoints")) {
    std::unordered_set<std::string> retained;
    for (const auto& item : visible.array)
      retained.insert(item.GetString("id"));
    for (const auto* key : {"feedback", "agent_checkpoints"}) {
      if (!thread_data->Has(key)) continue;
      auto& entries = Field(*thread_data, key);
      if (!entries.IsObject()) return Corrupt();
      std::erase_if(entries.object, [&](const auto& entry) {
        return !retained.contains(entry.first);
      });
    }
  }
  return {};
}

ObjectReply ReadRetryReference(ResponsesState& state, const StateAccess& access,
                               std::string_view thread, const Json& input,
                               const RetryHistory& history) {
  if (thread.empty() || history.source_response_id.empty() ||
      !history.items.IsArray() || history.items.array.empty() ||
      !input.IsArray() || input.array.size() != 1)
    return Corrupt();
  const auto& reference = input.array.front();
  if (reference.GetString("type") != "item_reference" ||
      reference.object.size() != 2)
    return Corrupt();
  auto saved = state.ReadRecord(history.source_response_id, access);
  if (!saved.ok()) return saved;
  const auto* rows = saved.value.GetArray("history");
  if (saved.value.GetString("chatkit_thread_id") != thread || !rows ||
      rows->array.size() < history.items.array.size())
    return Corrupt();
  const auto& user = rows->array[history.items.array.size() - 1];
  if (!IsUser(user) || user.GetString("id") != reference.GetString("id"))
    return Corrupt();
  ObjectReply result;
  result.value = Array({user});
  return result;
}

ObjectReply ApplyRetryHistory(const RetryHistory& history,
                              ResponseStatePlan* plan) {
  if (!history.items.IsArray() || history.items.array.empty() ||
      history.items.array.size() > 4096 || plan->history.array.size() != 1 ||
      !plan->conversation_id.empty())
    return Corrupt();
  std::string saved, admitted;
  if (!InputValueIdentity(history.items.array.back(), &saved) ||
      !InputValueIdentity(plan->history.array.front(), &admitted) ||
      saved != admitted)
    return Corrupt();
  plan->history = history.items;
  plan->agent_tree = history.agent_tree;
  auto valid = MergeInputSnapshots(history.snapshots, plan->history,
                                   &plan->input_snapshots);
  if (!valid.ok()) return valid;
  valid = MergeToolResultContracts(history.contracts, plan->history,
                                   &plan->tool_contracts);
  if (!valid.ok()) return valid;
  return MergeWebContexts(history.web_content, plan->history,
                          &plan->web_content);
}
}  // namespace q4t::server::chatkit_detail
