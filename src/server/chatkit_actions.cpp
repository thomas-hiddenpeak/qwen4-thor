#include "chatkit_actions.h"

#include <algorithm>
#include <ctime>

#include "agent_definition_cipher.h"
#include "chatkit_thread_state.h"
#include "chatkit_widget_stream.h"
#include "object_protocol.h"
#include "program_vm.h"
#include "q4t/server/files.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/request_json.h"
#include "q4t/server/schema_graph.h"

namespace q4t::server::chatkit_detail {
namespace {
using namespace object_detail;
constexpr size_t kActionFileBytes = 512 * 1024;
constexpr size_t kWorkerCodeBytes = 65536;

ObjectReply Invalid(std::string field, std::string message) {
  auto error = Error(400, "invalid_request", std::move(message));
  error.value = Object({{"param", String(std::move(field))}});
  return error;
}

ObjectReply BadOutput() {
  return Error(502, "chatkit_action_invalid_result",
               "The workflow action returned an invalid result");
}

ObjectReply Execute(const StateAccess& access, const Json& code, Json context,
                    int64_t now,
                    const std::function<bool(const Json&)>& progress,
                    const Json& streamed_widget) {
  auto input = Object({{"code", code},
                       {"action_context", std::move(context)},
                       {"tools", Array()},
                       {"calls", Array()},
                       {"results", Array()},
                       {"seed", Number(0)},
                       {"epoch_ms", Number(now * 1000)}});
  auto run = ExecuteActionWorker(
      input, {access.scope, access.deadline, access.cancelled}, progress);
  if (!run.ok()) return run;
  const auto* output = run.value.GetArray("output");
  if (run.value.GetString("status") != "completed" || !output)
    return BadOutput();
  if (output->array.empty() && streamed_widget.IsObject()) {
    run.value = Object();
    return run;
  }
  if (output->array.size() != 1 ||
      output->array.front().GetString("type") != "text")
    return BadOutput();
  Json result;
  if (!io::ParseJson(output->array.front().GetString("value"), &result, true,
                     kApplicationJsonLimits) ||
      !result.IsObject())
    return BadOutput();
  for (const auto& [key, value] : result.object)
    if (key != "state" && key != "widget" && key != "effects" &&
        key != "progress" && key != "notices" && key != "title" &&
        key != "status" && key != "allowed_image_domains" &&
        key != "remove_sender")
      return BadOutput();
  if (!ValidImageDomains(result.Find("allowed_image_domains")))
    return BadOutput();
  run.value = std::move(result);
  return run;
}

ObjectReply ApplyThreadMetadata(const Json& result, Json* thread,
                                bool* changed) {
  const auto* title = result.Find("title");
  const auto* status = result.Find("status");
  if (!title && !status) return {};
  auto next = *thread;
  if (title) Set(&next, "title", *title);
  if (status) {
    auto value = *status;
    const auto type = value.GetString("type");
    // Management readers require a nullable reason for both inactive states.
    if ((type == "locked" || type == "closed") && !value.Has("reason"))
      Set(&value, "reason", Json{});
    Set(&next, "status", std::move(value));
  }
  ChatPlanError error;
  std::string before, after;
  if (!ValidateChatKit(next, "thread", &error) ||
      !CanonicalSchemaValue(*thread, &before) ||
      !CanonicalSchemaValue(next, &after))
    return BadOutput();
  *changed = before != after;
  if (*changed) *thread = std::move(next);
  return {};
}

ObjectReply PrepareEvents(const Json& result, bool streaming, Json* events) {
  if (const auto* progress = result.Find("progress")) {
    if (!streaming || !progress->IsArray()) return BadOutput();
    for (const auto& text : progress->array) {
      if (!text.IsString()) return BadOutput();
      events->array.push_back(
          Object({{"type", String("progress_update")}, {"text", text}}));
    }
  }
  if (const auto* notices = result.Find("notices")) {
    if (!streaming || !notices->IsArray()) return BadOutput();
    for (const auto& notice : notices->array) {
      const auto level = notice.GetString("level");
      const auto* message = notice.Find("message");
      const auto* title = notice.Find("title");
      if ((level != "info" && level != "warning" && level != "danger") ||
          !message || !message->IsString() ||
          (title && !title->IsString() && !title->IsNull()))
        return BadOutput();
      auto event = Object({{"type", String("notice")},
                           {"level", String(level)},
                           {"message", *message}});
      if (title && !title->IsNull()) Set(&event, "title", *title);
      events->array.push_back(std::move(event));
    }
  }
  if (const auto* effects = result.Find("effects")) {
    if (!streaming || !effects->IsArray()) return BadOutput();
    for (const auto& effect : effects->array) {
      const auto* data = effect.Find("data");
      if (effect.GetString("name").empty() || (data && !data->IsObject()))
        return BadOutput();
      events->array.push_back(Object({{"type", String("client_effect")},
                                      {"name", *effect.Find("name")},
                                      {"data", data ? *data : Object()}}));
    }
  }
  return {};
}
}  // namespace

ObjectReply OpenWorkflow(ObjectStore& objects, const StateAccess& access,
                         const Grant& grant, Json* definition) {
  const auto* snapshot = grant.data.Find("workflow_snapshot");
  const auto* session = grant.data.Find("session");
  const auto* workflow = session ? session->Find("workflow") : nullptr;
  if (!snapshot || !workflow)
    return Error(503, "workflow_record_invalid", "Invalid workflow snapshot");
  auto opened = agent_detail::OpenDefinition(
      objects, access, agent_detail::DefinitionKind::kChatKitWorkflow,
      grant.session, *snapshot, definition);
  if (!opened.ok()) return opened;
  if (definition->GetString("id") != workflow->GetString("id") ||
      !ValidImageDomains(definition->Find("chatkit_allowed_image_domains")))
    return Error(503, "workflow_record_invalid", "Invalid workflow snapshot");
  return {};
}

ObjectReply OpenMcpWorkflow(ObjectStore& objects, const StateAccess& access,
                            const std::string& session_id, Json* definition) {
  ObjectRequest read;
  read.kind = ObjectKind::kChatKitSession;
  read.scope = access.scope;
  read.id = session_id;
  auto row = objects.Execute(read, access.deadline, access.cancelled);
  if (!row.ok()) return row;
  const auto* data = row.value.Find("data");
  const auto* session = data ? data->Find("session") : nullptr;
  if (!session || session->GetString("id") != session_id)
    return Error(503, "chatkit_record_invalid",
                 "Invalid stored ChatKit session");
  if (session->GetString("status") != "active" ||
      session->GetInt("expires_at") <= std::time(nullptr))
    return Error(401, "invalid_client_secret",
                 "Invalid or expired ChatKit session");
  Grant grant{session_id, std::move(Field(row.value, "data"))};
  return OpenWorkflow(objects, access, grant, definition);
}

ObjectReply BindActionFile(ObjectStore& objects, const StateAccess& access,
                           Json* workflow) {
  const auto* meta = workflow->Find("metadata");
  const auto* file = meta ? meta->Find("q4t_chatkit_actions_file") : nullptr;
  if (!file) return {};
  if (!file->IsString() || !file->str.starts_with("file_") ||
      !ValidApplicationId(file->str))
    return Invalid("workflow", "Invalid workflow actions file");
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  BinaryRead pin;
  auto opened =
      Files(objects).Open(owner, file->str, &pin, nullptr, kActionFileBytes);
  if (!opened.ok()) return opened;
  BinaryStore store(objects);
  std::string source;
  for (size_t i = 0; i < pin.manifest.chunks.size(); ++i) {
    std::string bytes;
    opened = store.Read(owner, pin, i, &bytes);
    if (!opened.ok()) break;
    source += bytes;
  }
  auto closed = store.Close(owner, &pin);
  if (!opened.ok()) return opened;
  if (!closed.ok()) return closed;
  Json deployment;
  const auto parsed =
      io::ParseJson(source, &deployment, true, kApplicationJsonLimits);
  CryptoWipe(&source);
  const auto* actions = deployment.Find("actions");
  const auto* domains = deployment.Find("allowed_image_domains");
  if (!parsed || !ValidImageDomains(domains) ||
      (actions && !actions->IsObject()) ||
      ((!actions || actions->object.empty()) && !domains))
    return Invalid("workflow",
                   "Expected named actions or allowed image domains");
  if (actions) {
    for (const auto& [name, code] : actions->object)
      if (name.empty() || !code.IsString() || code.str.empty() ||
          code.str.size() > kWorkerCodeBytes ||
          code.str.find('\0') != std::string::npos)
        return Invalid("workflow", "Invalid action name or handler source");
    Set(workflow, "chatkit_actions", *actions);
  }
  if (domains) Set(workflow, "chatkit_allowed_image_domains", *domains);
  return {};
}

ObjectReply DispatchAction(ObjectStore& objects, const StateAccess& access,
                           const Grant& grant, const Json& params,
                           bool streaming,
                           const std::function<bool(const Json&)>& emit) {
  const auto id = params.GetString("thread_id");
  const auto* sender_id = params.Find("item_id");
  const auto* action = params.Find("action");
  if (id.empty()) return Invalid("thread_id", "Expected a thread ID");
  if (sender_id && !sender_id->IsNull() && !sender_id->IsString())
    return Invalid("item_id", "Expected a widget ID");
  if (!action || action->GetString("type").empty())
    return Invalid("action.type", "Expected a workflow action name");
  auto row = ReadThread(objects, access, id, &grant);
  if (!row.ok()) return row;
  auto& data = Field(row.value, "data");
  auto& items = Field(data, "items").array;
  Json* sender = nullptr;
  if (sender_id && !sender_id->str.empty()) {
    const auto it = std::ranges::find_if(items, [&](const Json& item) {
      return item.GetString("id") == sender_id->str;
    });
    if (it == items.end())
      return Error(404, "object_not_found", "Widget not found");
    if (it->GetString("type") != "chatkit.widget") {
      if (!streaming) return Invalid("item_id", "Expected a widget sender");
      ObjectReply error_event;
      error_event.value = Array({Object({{"type", String("error")},
                                         {"code", String("stream.error")},
                                         {"allow_retry", Boolean(false)}})});
      return error_event;
    }
    sender = &*it;
  }
  Json workflow;
  auto opened = OpenWorkflow(objects, access, grant, &workflow);
  if (!opened.ok()) return opened;
  const auto* handlers = workflow.Find("chatkit_actions");
  const auto* code =
      handlers ? handlers->Find(action->GetString("type")) : nullptr;
  if (!code)
    return Error(404, "chatkit_action_not_found",
                 "Workflow action not registered");
  const auto* state = data.Find("action_state");
  const auto* payload = action->Find("payload");
  const auto* variables =
      grant.data.Find("session")->Find("workflow")->Find("state_variables");
  const auto now = std::time(nullptr);
  const auto* prior_domains = data.Find("allowed_image_domains");
  auto thread_context = Field(data, "thread");
  if (prior_domains && prior_domains->IsArray())
    Set(&thread_context, "allowed_image_domains", *prior_domains);
  auto context =
      Object({{"action", Object({{"type", *action->Find("type")},
                                 {"payload", payload ? *payload : Json{}}})},
              {"thread", std::move(thread_context)},
              {"sender", sender ? ActionSender(*sender) : Json{}},
              {"state", state ? *state : Json{}},
              {"state_variables", variables ? *variables : Object()},
              {"streaming", Boolean(streaming)}});
  Json item, current;
  auto ensure_item = [&]() {
    if (item.IsObject()) return true;
    if (sender) {
      item = *sender;
      auto stored = ActionSender(item);
      if (const auto* widget = stored.Find("widget")) current = *widget;
    } else {
      item = Object({{"id", String(NewObjectId(ObjectKind::kConversationItem))},
                     {"thread_id", String(id)},
                     {"created_at", Number(now)},
                     {"object", String("chatkit.thread_item")},
                     {"type", String("chatkit.widget")}});
    }
    return !item.GetString("id").empty();
  };
  auto publish = [&](const Json& node,
                     const Json* target = nullptr) -> ObjectReply {
    if (!ensure_item())
      return Error(503, "chatkit_id_unavailable", "No widget ID");
    Json widget = target ? current : node;
    if (target && !ReplaceWidgetComponent(&widget, target->str, node))
      return BadOutput();
    if (!target && !ValidWidget(widget, true)) return BadOutput();
    auto encoded = OutputJson(widget);
    if (encoded.size() > detail::kMaxActionFrameBytes) return BadOutput();
    // A valid subtree can exceed the storage reader's depth or node budget
    // once grafted onto an existing tree.
    if (target &&
        !io::ParseJson(encoded, &widget, true, kApplicationJsonLimits))
      return BadOutput();
    Set(&item, "widget", String(std::move(encoded)));
    if (current.IsNull()) {
      if (!emit(Object({{"type", String("thread.item.added")},
                        {"item", ClientItem(item)}})))
        return Error(499, "request_cancelled", "Widget stream cancelled");
    } else {
      const auto updates =
          target ? Array({Object({{"type", String("widget.component.updated")},
                                  {"component_id", *target},
                                  {"component", BrowserWidget(node)}})})
                 : WidgetUpdates(current, widget);
      for (const auto& update : updates.array)
        if (!emit(Object({{"type", String("thread.item.updated")},
                          {"item_id", *item.Find("id")},
                          {"update", update}})))
          return Error(499, "request_cancelled", "Widget stream cancelled");
    }
    current = std::move(widget);
    return {};
  };
  ObjectReply frame_error;
  std::function<bool(const Json&)> on_frame;
  if (streaming && emit) {
    on_frame = [&](const Json& frame) {
      if (frame.IsString())
        return emit(
            Object({{"type", String("progress_update")}, {"text", frame}}));
      frame_error = frame.IsArray() ? publish(frame.array[1], &frame.array[0])
                                    : publish(frame);
      return frame_error.ok();
    };
  }
  auto run = Execute(access, *code, std::move(context), now, on_frame, current);
  if (!frame_error.ok()) return frame_error;
  if (!run.ok()) return run;
  Json events = Array(), visible;
  auto prepared = PrepareEvents(run.value, streaming, &events);
  if (!prepared.ok()) return prepared;
  const bool provisional = current.IsObject();
  const auto* widget = run.value.Find("widget");
  const bool final_widget = widget && !widget->IsNull();
  const bool update = provisional || final_widget;
  const auto* remove = run.value.Find("remove_sender");
  if (remove && (!remove->IsBool() ||
                 (remove->boolean && (!streaming || !sender || update))))
    return BadOutput();
  const bool erase = remove && remove->boolean;
  bool metadata_changed = false;
  auto& thread = Field(data, "thread");
  auto metadata = ApplyThreadMetadata(run.value, &thread, &metadata_changed);
  if (!metadata.ok()) return metadata;
  const auto* domains = run.value.Find("allowed_image_domains");
  const bool domains_changed =
      domains && OutputJson(*domains) !=
                     (prior_domains ? OutputJson(*prior_domains) : "null");
  if (update) {
    if (final_widget) {
      if (provisional) {
        auto sent = publish(*widget);
        if (!sent.ok()) return sent;
      } else {
        if (!ValidWidget(*widget, false)) return BadOutput();
        if (!ensure_item())
          return Error(503, "chatkit_id_unavailable", "No widget ID");
        Set(&item, "widget", String(OutputJson(*widget)));
      }
    }
    visible = ClientItem(item);
    if (sender)
      *sender = std::move(item);
    else
      items.push_back(std::move(item));
    if (streaming) {
      if (!sender && !provisional)
        events.array.push_back(
            Object({{"type", String("thread.item.added")}, {"item", visible}}));
      events.array.push_back(Object(
          {{"type",
            String(sender ? "thread.item.replaced" : "thread.item.done")},
           {"item", visible}}));
    }
  }
  if (erase) {
    const auto sender_key = *sender_id;
    std::erase_if(items, [&](const Json& item) {
      return item.GetString("id") == sender_key.str;
    });
    events.array.push_back(Object(
        {{"type", String("thread.item.removed")}, {"item_id", sender_key}}));
  }
  if ((metadata_changed || domains_changed) && streaming)
    events.array.push_back(
        Object({{"type", String("thread.updated")},
                {"thread", ClientThread(thread, nullptr,
                                        domains ? domains : prior_domains)}}));
  if (domains_changed) Set(&data, "allowed_image_domains", *domains);
  const auto* next_state = run.value.Find("state");
  if (next_state) Set(&data, "action_state", *next_state);
  if (next_state || update || erase || metadata_changed || domains_changed) {
    ObjectRequest put;
    put.kind = ObjectKind::kChatKitThread;
    put.operation = ObjectOperation::kPut;
    put.scope = access.scope;
    put.id = id;
    put.data = std::move(data);
    put.expected_revision = row.value.GetInt("revision");
    put.expires_at = row.value.GetInt("expires_at");
    auto saved = objects.Execute(put, access.deadline, access.cancelled);
    if (!saved.ok()) return saved;
  }
  ObjectReply reply;
  if (streaming) {
    reply.value = std::move(events);
  } else {
    reply.value = Object({});
    if (!visible.IsNull())
      Set(&reply.value, "updated_item", std::move(visible));
  }
  return reply;
}
}  // namespace q4t::server::chatkit_detail
