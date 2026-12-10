#include "chatkit_thread_state.h"

#include "agent_subagent_internal.h"
#include "chatkit_structured.h"
#include "chatkit_widget_stream.h"
#include "chatkit_workflow.h"

#include <algorithm>
#include <ctime>
#include <optional>
#include <unordered_map>
#include <unordered_set>

#include "object_protocol.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/request_json.h"
#include "chatkit_credentials.h"

namespace q4t::server::chatkit_detail {
namespace {
using namespace object_detail;
std::string Date(int64_t timestamp) {
  const std::time_t time = timestamp;
  std::tm utc{};
  char result[32]{};
  if (!gmtime_r(&time, &utc) ||
      !std::strftime(result, sizeof(result), "%Y-%m-%dT%H:%M:%SZ", &utc))
    return {};
  return result;
}

ObjectReply Corrupt() {
  return Error(503, "chatkit_thread_invalid", "Invalid stored ChatKit thread");
}

void OmitNullFields(Json* value) {
  std::erase_if(value->object,
                [](const auto& field) { return field.second.IsNull(); });
}

Json BrowserAttachment(const Json& attachment, const std::string& thread_id) {
  auto result = Object({{"thread_id", String(thread_id)}});
  for (const auto* key : {"id", "name", "mime_type", "type"})
    if (const auto* value = attachment.Find(key)) Set(&result, key, *value);
  if (attachment.GetString("type") == "image" &&
      Nonnull(attachment, "preview_url"))
    Set(&result, "preview_url", *attachment.Find("preview_url"));
  return result;
}

bool ConfirmedClientCall(const Json& response, const Json& call) {
  const auto terminal = response.GetString("status");
  if (terminal != "completed" && terminal != "incomplete") return false;
  const auto* status = call.Find("status");
  // Older successful responses can omit the optional per-item status.
  if (!status || status->IsNull()) return terminal == "completed";
  return status->IsString() && status->str == "completed";
}

// Old projectors could save unfinished calls with valid JSON. A later user
// turn can leave several pending rows, each owned by a different Response.
ObjectReply CheckStoredClientCalls(ObjectStore& objects,
                                   const StateAccess& access, Json* data) {
  const auto last = data->GetString("last_response");
  if (data->GetBool("client_call_history_verified") &&
      data->GetString("checked_client_calls_for") == last)
    return {};
  auto& items = Field(*data, "items").array;
  const auto pending = [](const Json& item) {
    return item.GetString("type") == "chatkit.client_tool_call" &&
           item.GetString("status") == "in_progress";
  };
  std::unordered_map<std::string, const Json*> unresolved;
  for (const auto& item : items) {
    if (!pending(item)) continue;
    const auto id = item.GetString("id");
    if (id.empty() || item.GetString("call_id").empty() ||
        !unresolved.emplace(id, &item).second)
      return Corrupt();
  }
  if (unresolved.empty()) return {};

  const auto thread = data->Find("thread")->GetString("id");
  ResponsesState state(objects);
  std::unordered_set<std::string> visited;
  std::unordered_set<std::string> confirmed;
  auto cursor = last;
  while (!cursor.empty() && !unresolved.empty()) {
    if (!visited.insert(cursor).second) return Corrupt();
    auto record = state.ReadRecord(cursor, access);
    // A previously superseded Response may have been explicitly deleted.
    if (cursor != last && record.http_status == 404) break;
    if (!record.ok()) return record;
    const auto& response = *record.value.Find("response");
    if (record.value.GetString("chatkit_thread_id") != thread) return Corrupt();
    for (const auto& call : response.GetArray("output")->array) {
      if (call.GetString("type") != "function_call") continue;
      auto match = unresolved.find(call.GetString("id"));
      if (match == unresolved.end()) continue;
      const auto& projected = *match->second;
      if (projected.GetString("call_id") != call.GetString("call_id") ||
          projected.GetString("name") != call.GetString("name") ||
          projected.GetString("arguments") != call.GetString("arguments"))
        continue;
      if (ConfirmedClientCall(response, call)) confirmed.insert(match->first);
      unresolved.erase(match);
    }
    cursor = response.GetString("previous_response_id");
  }

  // An unavailable journal cannot establish completion. Retain its original
  // rows privately when saving this view without offering them to a client.
  auto unverified = Array();
  std::erase_if(items, [&](const Json& item) {
    if (!pending(item)) return false;
    const auto id = item.GetString("id");
    if (unresolved.contains(id)) unverified.array.push_back(item);
    return !confirmed.contains(id);
  });
  if (!unverified.array.empty()) {
    if (!data->Has("unverified_client_calls"))
      Set(data, "unverified_client_calls", Array());
    auto& retained = Field(*data, "unverified_client_calls");
    if (!retained.IsArray()) return Corrupt();
    for (auto& item : unverified.array)
      retained.array.push_back(std::move(item));
  }
  Set(data, "client_call_history_verified", Boolean(true));
  Set(data, "checked_client_calls_for", String(last));
  return {};
}

bool Owns(const Json& data, const Grant& grant) {
  const auto& session = *grant.data.Find("session");
  const auto* thread = data.Find("thread");
  const auto* user = thread ? thread->Find("user") : nullptr;
  const bool own = data.GetString("created_by") == grant.session;
  const auto& history = *session.Find("chatkit_configuration")->Find("history");
  return user && user->IsString() && user->str == session.GetString("user") &&
         data.GetString("workflow") ==
             session.Find("workflow")->GetString("id") &&
         (own || (history.GetBool("enabled") && !data.GetBool("session_only")));
}
ObjectReply Missing() {
  return Error(404, "object_not_found", "Thread not found");
}
}  // namespace

ObjectReply AppendUserContent(const Json& parts, Json* content, Json* model) {
  const bool tagged = std::ranges::any_of(parts.array, [](const Json& part) {
    return part.GetString("type") == "input_tag";
  });
  std::string rendered;
  for (const auto& part : parts.array) {
    const auto type = part.GetString("type");
    const auto* text = part.Find("text");
    if (!text || !text->IsString() ||
        (type != "input_text" && type != "input_tag"))
      return Error(400, "invalid_request", "Expected a ChatKit text or tag");
    auto wire = Object({{"type", String(type)}, {"text", *text}});
    if (type == "input_tag") {
      const auto* id = part.Find("id");
      const auto* data = part.Find("data");
      const auto* group = part.Find("group");
      const auto* interactive = part.Find("interactive");
      if (!id || !id->IsString() || !data || !data->IsObject() ||
          (group && !group->IsNull() && !group->IsString()) ||
          (interactive && !interactive->IsBool()))
        return Error(400, "invalid_request", "Invalid ChatKit entity tag");
      Set(&wire, "id", *id);
      Set(&wire, "data", *data);
      Set(&wire, "group", group ? *group : Json{});
      Set(&wire, "interactive", interactive ? *interactive : Boolean(false));
      rendered += '@';
    }
    if (tagged)
      rendered += text->str;
    else
      model->array.push_back(wire);
    content->array.push_back(std::move(wire));
  }
  if (tagged)
    model->array.push_back(Object({{"type", String("input_text")},
                                   {"text", String(std::move(rendered))}}));
  return {};
}

bool HasPartialAssistantText(const Json& item) {
  if (agent_detail::IsChildAgentOutput(item) ||
      item.GetString("type") != "message" ||
      item.GetString("role") != "assistant")
    return false;
  const auto* content = item.GetArray("content");
  if (!content) return false;
  for (const auto& part : content->array) {
    const auto type = part.GetString("type");
    const auto* value = type == "output_text" ? part.Find("text")
                        : type == "refusal"   ? part.Find("refusal")
                                              : nullptr;
    if (!value || !value->IsString()) continue;
    // UTF-8 spellings of non-ASCII whitespace recognized by str.strip() in
    // the reference client. The stored string was already validated as UTF-8.
    std::string_view text = value->str;
    while (!text.empty()) {
      const auto c = static_cast<unsigned char>(text.front());
      if (c == ' ' || (c >= 9 && c <= 13) || (c >= 0x1c && c <= 0x1f)) {
        text.remove_prefix(1);
        continue;
      }
      static constexpr std::string_view spaces[] = {
          "\u0085", "\u00A0", "\u1680", "\u2000", "\u2001", "\u2002", "\u2003",
          "\u2004", "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200A",
          "\u2028", "\u2029", "\u202F", "\u205F", "\u3000",
      };
      const auto it = std::ranges::find_if(
          spaces, [&](auto space) { return text.starts_with(space); });
      if (it == std::end(spaces)) return true;
      text.remove_prefix(it->size());
    }
  }
  return false;
}

Json BrowserAnnotation(const Json& citation) {
  const auto type = citation.GetString("type");
  const bool url = type == "url_citation";
  if (!url && type != "file_citation" && type != "container_file_citation")
    return {};
  const auto* location = citation.Find(url ? "url" : "filename");
  const auto* title = url ? citation.Find("title") : location;
  const auto* index =
      citation.Find(type == "file_citation" ? "index" : "end_index");
  if (!location || !location->IsString() || location->str.empty() || !title ||
      !title->IsString() || !index || !IsInputInteger(*index))
    return {};
  auto source = Object({{"type", String(url ? "url" : "file")},
                        {"title", *title},
                        {url ? "url" : "filename", *location}});
  return Object({{"type", String("annotation")},
                 {"index", *index},
                 {"source", std::move(source)}});
}

Json AssistantContent(const Json& part) {
  const bool refusal = part.GetString("type") == "refusal";
  if (!refusal && part.GetString("type") != "output_text") return {};
  auto annotations = Array();
  if (!refusal) {
    if (const auto* refs = part.GetArray("annotations")) {
      for (const auto& ref : refs->array) {
        auto converted = BrowserAnnotation(ref);
        if (!converted.IsNull())
          annotations.array.push_back(std::move(converted));
      }
    }
  }
  return Object({{"type", String("output_text")},
                 {"text", String(part.GetString(refusal ? "refusal" : "text"))},
                 {"annotations", std::move(annotations)}});
}

void ProjectManagementItem(Json* item) {
  // Management exposes the original typed function call and its result.
  std::erase_if(item->object, [](const auto& field) {
    return field.first == "browser_form";
  });
  if (item->GetString("type") == "chatkit.task_group") {
    ManagementWorkflow(*item);
    return;
  }
  if (item->GetString("type") == "chatkit.assistant_message") {
    // Management uses file/url discriminators and has no browser title/index.
    for (auto& part : Field(*item, "content").array) {
      for (auto& ref : Field(part, "annotations").array) {
        const auto* source = ref.Find("source");
        if (ref.GetString("type") != "annotation" || !source) continue;
        const auto type = source->GetString("type");
        const char* key = type == "url" ? "url" : "filename";
        const auto* value = source->Find(key);
        if ((type != "url" && type != "file") || !value) continue;
        ref = Object(
            {{"type", String(type)},
             {"source", Object({{"type", String(type)}, {key, *value}})}});
      }
    }
    return;
  }
  if (item->GetString("type") != "chatkit.user_message") return;
  for (auto& part : Field(*item, "content").array) {
    const auto* text = part.Find("text");
    if (part.GetString("type") == "input_tag" && text && text->IsString())
      part = Object(
          {{"type", String("input_text")}, {"text", String("@" + text->str)}});
  }
}

ObjectReply ProjectOutput(const Json& response, const std::string& id,
                          std::string_view form_tool, const Json* times,
                          const Json* previous_workflow) {
  const auto* output = response.GetArray("output");
  if (!output) return Corrupt();
  auto items = Array();
  const bool cancelled = response.GetString("status") == "cancelled";
  std::optional<size_t> open;
  if (previous_workflow) {
    items.array.push_back(*previous_workflow);
    open = 0;
  }
  for (const auto& item : output->array) {
    if (agent_detail::IsChildAgentOutput(item) ||
        agent_detail::IsManagedAgentOperation(item))
      continue;
    const auto type = item.GetString("type");
    const auto at = WorkflowItemTime(times, item.GetString("id"));
    if (type == "reasoning") {
      if (item.GetString("id").empty()) return Corrupt();
      if (!open) {
        open = items.array.size();
        items.array.push_back(
            NewWorkflow(item, id, at ? at : response.GetInt("created_at")));
      }
      if (const auto* parts = item.GetArray("summary")) {
        for (const auto& part : parts->array) {
          if (part.GetString("type") == "summary_text" && part.Find("text") &&
              part.Find("text")->IsString())
            WorkflowTasks(items.array[*open])
                .array.push_back(PublicThought(part.GetString("text")));
        }
      }
      continue;
    }
    if (type == "message" && open) {
      CloseWorkflow(items.array[*open], at);
      open.reset();
    }
    if (cancelled && !HasPartialAssistantText(item)) continue;
    if (item.GetString("type") == "function_call") {
      if (!ConfirmedClientCall(response, item)) continue;
      Json arguments;
      if (item.GetString("call_id").empty() || item.GetString("name").empty() ||
          !io::ParseJson(item.GetString("arguments"), &arguments, true,
                         kApplicationJsonLimits) ||
          !arguments.IsObject())
        return Corrupt();
      items.array.push_back(
          Object({{"id", String(item.GetString("id"))},
                  {"thread_id", String(id)},
                  {"created_at", Number(response.GetInt("created_at"))},
                  {"object", String("chatkit.thread_item")},
                  {"type", String("chatkit.client_tool_call")},
                  {"status", String("in_progress")},
                  {"name", String(item.GetString("name"))},
                  {"arguments", String(item.GetString("arguments"))},
                  {"call_id", String(item.GetString("call_id"))},
                  {"output", {}}}));
      if (!form_tool.empty() && item.GetString("name") == form_tool) {
        auto form = PendingStructuredInput(arguments);
        if (!form.IsNull())
          Set(&items.array.back(), "browser_form", std::move(form));
      }
      continue;
    }
    if (item.GetString("type") != "message" ||
        item.GetString("role") != "assistant")
      continue;
    const auto* content = item.GetArray("content");
    if (!content) return Corrupt();
    Json parts = Array();
    for (const auto& part : content->array) {
      auto converted = AssistantContent(part);
      if (!converted.IsNull()) parts.array.push_back(std::move(converted));
    }
    if (parts.array.empty()) continue;
    items.array.push_back(
        Object({{"id", String(item.GetString("id"))},
                {"thread_id", String(id)},
                {"object", String("chatkit.thread_item")},
                {"type", String("chatkit.assistant_message")},
                {"created_at", Number(response.GetInt("created_at"))},
                {"content", std::move(parts)}}));
  }
  // The upstream converter stores a trailing open workflow before handing
  // pending client calls back to the browser.
  if (open && cancelled) {
    // Retain workflows closed before a delivered message. An interruption
    // drops the pending workflow updates; its earlier durable seed survives.
    items.array.erase(items.array.begin() + *open);
  } else if (open && (!previous_workflow || *open != 0)) {
    auto begin = items.array.begin();
    auto first = begin + *open;
    while (first != begin &&
           (first - 1)->GetString("type") == "chatkit.client_tool_call")
      --first;
    std::rotate(first, begin + *open, begin + *open + 1);
  }
  ObjectReply result;
  result.value = std::move(items);
  return result;
}

ObjectReply BrowserHistory(ObjectStore& objects, const StateAccess& access,
                           const Grant& grant, std::string_view only_id) {
  const auto& session = *grant.data.Find("session");
  const auto& history = *session.Find("chatkit_configuration")->Find("history");
  const auto limit = history.GetInt("recent_threads", -1);
  int64_t prior = 0;
  ObjectRequest scan;
  scan.operation = ObjectOperation::kList;
  scan.kind = ObjectKind::kChatKitThread;
  scan.scope = access.scope;
  scan.limit = 100;
  scan.descending = true;
  ObjectReply result;
  result.value = Array();
  for (;;) {
    auto page = objects.Execute(scan, access.deadline, access.cancelled);
    if (!page.ok()) return page;
    const auto* records = page.value.GetArray("data");
    if (!records) return Corrupt();
    for (const auto& record : records->array) {
      const auto* data = record.Find("data");
      if (!data || !Owns(*data, grant)) continue;
      if (data->GetString("created_by") != grant.session && limit >= 0 &&
          prior++ >= limit)
        continue;
      const auto id = record.GetString("id");
      if (!only_id.empty() && id != only_id) continue;
      const auto& thread = *data->Find("thread");
      ChatPlanError error;
      const auto* domains = data->Find("allowed_image_domains");
      if (thread.GetString("id") != id || !ValidImageDomains(domains) ||
          !ValidateChatKit(thread, "thread", &error))
        return Corrupt();
      result.value.array.push_back(ClientThread(thread, nullptr, domains));
      if (!only_id.empty()) return result;
    }
    if (!page.value.GetBool("has_more")) break;
    const auto next = page.value.GetString("last_id");
    if (next.empty() || next == scan.after) return Corrupt();
    scan.after = next;
  }
  // PageAssistantRows consumes creation order, reversing it for desc.
  std::ranges::reverse(result.value.array);
  return result;
}

ObjectReply ReadThread(ObjectStore& objects, const StateAccess& access,
                       const std::string& id, const Grant* grant) {
  if (!id.starts_with("cthr_") || !ValidApplicationId(id)) return Missing();
  ObjectRequest read;
  read.scope = access.scope;
  read.kind = ObjectKind::kChatKitThread;
  read.id = id;
  for (int attempt = 0; attempt != 4; ++attempt) {
    auto found = objects.Execute(read, access.deadline, access.cancelled);
    if (!found.ok()) return found;
    auto& data = Field(found.value, "data");
    if (grant) {
      if (!Owns(data, *grant)) return Missing();
      const auto& history = *grant->data.Find("session")
                                 ->Find("chatkit_configuration")
                                 ->Find("history");
      if (data.GetString("created_by") != grant->session &&
          history.GetInt("recent_threads", -1) >= 0) {
        auto visible = BrowserHistory(objects, access, *grant, id);
        if (!visible.ok()) return visible;
        if (visible.value.array.empty()) return Missing();
      }
    }
    const auto* thread = data.Find("thread");
    ChatPlanError error;
    if (!thread || !ValidateChatKit(*thread, "thread", &error) ||
        (grant && !ValidImageDomains(data.Find("allowed_image_domains"))) ||
        thread->GetString("id") != id || !data.GetArray("items"))
      return Corrupt();
    auto checked = CheckStoredClientCalls(objects, access, &data);
    if (!checked.ok()) return checked;
    const auto pending = data.GetString("pending_response");
    if (pending.empty()) return found;
    ResponsesState state(objects);
    Json times;
    auto retrieved = state.Retrieve(pending, access, &times);
    if (!retrieved.ok()) return retrieved;
    const auto& response = retrieved.value;
    const auto status = response.GetString("status");
    if (status == "queued" || status == "in_progress") return found;
    if (status != "completed" && status != "incomplete" && status != "failed" &&
        status != "cancelled")
      return Corrupt();
    auto& items = Field(data, "items").array;
    const auto previous_id = data.GetString("pending_workflow_id");
    auto previous =
        std::find_if(items.begin(), items.end(), [&](const Json& v) {
          return !previous_id.empty() && v.GetString("id") == previous_id;
        });
    const size_t previous_index = previous - items.begin();
    auto projected =
        ProjectOutput(response, id, data.GetString("pending_form_tool"), &times,
                      previous == items.end() ? nullptr : &*previous);
    if (!projected.ok()) return projected;
    for (auto& item : projected.value.array) {
      if (!previous_id.empty() && item.GetString("id") == previous_id) {
        if (previous_index >= items.size()) return Corrupt();
        items[previous_index] = std::move(item);
      } else {
        items.push_back(std::move(item));
      }
    }
    Set(&data, "last_response", String(pending));
    Set(&data, "client_call_history_verified", Boolean(true));
    Set(&data, "checked_client_calls_for", String(pending));
    Set(&data, "pending_response", {});
    std::erase_if(data.object, [](const auto& field) {
      return field.first == "pending_form_tool" ||
             field.first == "pending_workflow_id";
    });
    auto request = read;
    request.operation = ObjectOperation::kPut;
    request.expected_revision = found.value.GetInt("revision");
    request.expires_at = found.value.GetInt("expires_at");
    request.data = data;
    auto result = objects.Execute(request, access.deadline, access.cancelled);
    if (result.ok()) continue;
    if (result.code != "object_revision_conflict") return result;
  }
  return Error(409, "chatkit_thread_busy", "Thread changed during retrieval");
}

namespace {
io::Json ProjectItem(io::Json item, bool browser_widget) {
  std::erase_if(item.object,
                [](const auto& field) { return field.first == "object"; });
  auto type = item.GetString("type");
  if (type.starts_with("chatkit.")) type.erase(0, 8);
  Set(&item, "type", String(type));
  Set(&item, "created_at", String(Date(item.GetInt("created_at"))));
  if (const auto* form = item.Find("browser_form");
      form && form->Find("status") && form->GetArray("inputs")) {
    auto inputs = *form->GetArray("inputs");
    for (auto& question : inputs.array) OmitNullFields(&question);
    return Object({{"type", String("structured_input")},
                   {"id", String(item.GetString("id"))},
                   {"thread_id", String(item.GetString("thread_id"))},
                   {"created_at", String(item.GetString("created_at"))},
                   {"status", *form->Find("status")},
                   {"inputs", std::move(inputs)}});
  }
  if (type == "task_group" && item.Has("workflow")) {
    Set(&item, "type", String("workflow"));
    auto& workflow = Field(item, "workflow");
    if (workflow.GetArray("tasks")) {
      for (auto& task : Field(workflow, "tasks").array)
        task = BrowserWorkflowTask(std::move(task));
    }
    OmitNullFields(&workflow);
    std::erase_if(item.object, [](const auto& field) {
      return field.first == "workflow_closed";
    });
    return item;
  }
  if (type == "widget") {
    Json widget;
    if (io::ParseJson(item.GetString("widget"), &widget, true,
                      kApplicationJsonLimits))
      Set(&item, "widget",
          browser_widget ? BrowserWidget(std::move(widget))
                         : std::move(widget));
  }
  if (type == "client_tool_call") {
    Json arguments, output;
    io::ParseJson(item.GetString("arguments"), &arguments, true,
                  kApplicationJsonLimits);
    if (item.GetString("status") == "in_progress")
      Set(&item, "status", String("pending"));
    if (const auto* encoded = item.Find("output");
        encoded && encoded->IsString())
      io::ParseJson(encoded->str, &output, true, kApplicationJsonLimits);
    Set(&item, "arguments", std::move(arguments));
    if (output.IsNull()) {
      std::erase_if(item.object,
                    [](const auto& field) { return field.first == "output"; });
    } else {
      Set(&item, "output", std::move(output));
    }
  }
  if (type == "user_message") {
    auto& parts = Field(item, "content").array;
    Json quote;
    std::erase_if(parts, [&](const Json& part) {
      if (part.GetString("type") != "quoted_text") return false;
      quote = String(part.GetString("text"));
      return true;
    });
    for (auto& part : parts) {
      if (part.GetString("type") == "input_tag") OmitNullFields(&part);
    }
    if (!quote.IsNull()) Set(&item, "quoted_text", std::move(quote));
    if (const auto* attachments = item.GetArray("attachments")) {
      // The persisted message owns the association, including in old threads
      // whose uploaded file may have since been reused or deleted.
      const auto thread_id = item.GetString("thread_id");
      auto files = Array();
      for (const auto& attachment : attachments->array)
        files.array.push_back(BrowserAttachment(attachment, thread_id));
      Set(&item, "attachments", std::move(files));
    }
    auto& options = Field(item, "inference_options");
    if (options.IsNull()) options = Object();
    OmitNullFields(&options);
  }
  return item;
}

}  // namespace

io::Json ClientItem(io::Json item) {
  return ProjectItem(std::move(item), true);
}

io::Json ActionSender(io::Json item) {
  return ProjectItem(std::move(item), false);
}

bool IsHiddenItem(const io::Json& item) {
  const auto type = item.GetString("type");
  std::string_view name = type;
  if (name.starts_with("chatkit.")) name.remove_prefix(8);
  return name == "hidden_context_item" || name == "sdk_hidden_context";
}

io::Json BrowserPage(io::Json rows, bool has_more) {
  auto page =
      Object({{"data", std::move(rows)}, {"has_more", Boolean(has_more)}});
  if (has_more)
    Set(&page, "after",
        String(page.GetArray("data")->array.back().GetString("id")));
  return page;
}

io::Json BrowserItemPage(io::Json items, bool has_more) {
  // The cursor names the last stored item, even on an entirely hidden page.
  auto page = BrowserPage(std::move(items), has_more);
  auto& rows = Field(page, "data").array;
  std::erase_if(rows, IsHiddenItem);
  for (auto& item : rows) item = ClientItem(std::move(item));
  return page;
}

bool ValidImageDomains(const io::Json* domains) {
  return !domains || domains->IsNull() ||
         (domains->IsArray() &&
          std::ranges::all_of(domains->array, [](const Json& name) {
            return name.IsString();
          }));
}

io::Json ClientThread(const io::Json& thread, const io::Json* stored_items,
                      const io::Json* image_domains) {
  auto items = Array();
  if (stored_items) {
    for (const auto& item : stored_items->array) {
      if (items.array.size() == 20) break;
      items.array.push_back(item);
    }
  }
  const bool more =
      stored_items && items.array.size() < stored_items->array.size();
  const auto& stored_status = *thread.Find("status");
  auto status = Object({{"type", String(stored_status.GetString("type"))}});
  if (Nonnull(stored_status, "reason"))
    Set(&status, "reason", *stored_status.Find("reason"));
  auto result =
      Object({{"id", *thread.Find("id")},
              {"created_at", String(Date(thread.GetInt("created_at")))},
              {"status", std::move(status)},
              {"metadata", Object()},
              {"items", BrowserItemPage(std::move(items), more)}});
  if (Nonnull(thread, "title")) Set(&result, "title", *thread.Find("title"));
  if (image_domains && image_domains->IsArray())
    Set(&result, "allowed_image_domains", *image_domains);
  return result;
}
}  // namespace q4t::server::chatkit_detail
