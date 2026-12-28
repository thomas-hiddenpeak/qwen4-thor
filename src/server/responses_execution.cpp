#include "q4t/server/responses_python.h"
#include "q4t/server/responses_execution.h"
#include "shell_authority.h"
#include "q4t/server/generation_style.h"
#include "q4t/server/tool_result_contracts.h"

#include <algorithm>
#include <charconv>
#include <map>
#include <cstring>
#include <ctime>
#include <unordered_set>

#include "agent_session_internal.h"
#include "agent_environment_bindings.h"
#include "assistant_runs_internal.h"
#include "agent_subagent_internal.h"
#include "chatkit_retry.h"
#include "object_protocol.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_owner.h"
#include "q4t/server/responses_crypto.h"

namespace q4t::server {
void ResponsesExecution::BindBackgroundControl(
    std::shared_ptr<RequestControl> control) {
  background_control_ = std::move(control);
  BindCancellation(
      background_control_->deadline(),
      [control = background_control_] { return control->Cancelled(); });
  if (!plan_.execution_deadline_at) {
    const auto remaining = std::chrono::ceil<std::chrono::seconds>(
        access_.deadline - std::chrono::steady_clock::now());
    plan_.execution_deadline_at =
        std::time(nullptr) + std::max<int64_t>(0, remaining.count());
  }
}

namespace {
using namespace object_detail;
ObjectReply OutputError(const Status& status) {
  return Error(503, "response_storage_exhausted", status.message());
}

bool SameTransformations(const Json* first, const Json* second) {
  if (!first || !second) return first == second;
  std::string a, b;
  return InputValueIdentity(*first, &a) && InputValueIdentity(*second, &b) &&
         a == b;
}

bool IsToolOutputItem(std::string_view type) {
  return type == "function_call_output" || type == "custom_tool_call_output" ||
         type == "shell_call_output" || type == "apply_patch_call_output";
}

// Failed and cancelled responses do not publish individual output items.
// Only after opening the window do we know their original lifecycle. Keep
// the persisted input and item references consistent with model history.
void RestoreCompactLifecycle(const Json& opened, ResponseStatePlan* plan) {
  std::map<std::string, const Json*> interrupted;
  for (const auto& item : opened.array) {
    const auto type = item.GetString("type");
    if (type != "custom_tool_call" && type != "custom_tool_call_output")
      continue;
    const auto status = item.GetString("status");
    if (status == "in_progress" || status == "incomplete")
      interrupted.emplace(item.GetString("id"), &item);
  }
  if (interrupted.empty()) return;
  for (auto* items : {&plan->history, &plan->own_input}) {
    bool prefix = false;
    for (auto it = items->array.rbegin(); it != items->array.rend(); ++it) {
      if (it->GetString("type") == "compaction") {
        prefix = true;
        continue;
      }
      if (!prefix) continue;
      const auto match = interrupted.find(it->GetString("id"));
      if (match == interrupted.end()) continue;
      const auto& source = *match->second;
      if (it->GetString("type") == source.GetString("type") &&
          it->GetString("call_id") == source.GetString("call_id"))
        Set(&*it, "status", *source.Find("status"));
    }
  }
}

// Resolution reports public fields before references or files are expanded.
// Only the template's leading items can move these fields.
void ProjectPromptField(size_t prefix, bool scalar, std::string* param) {
  constexpr std::string_view input = "input[";
  if (!param->starts_with(input)) return;
  const auto end = param->find(']', input.size());
  if (end == param->npos) return;
  size_t index = 0;
  const auto parsed =
      std::from_chars(param->data() + input.size(), param->data() + end, index);
  if (parsed.ec != std::errc{} || parsed.ptr != param->data() + end) return;
  if (index < prefix)
    *param = "prompt";
  else if (scalar)
    *param = "input";
  else
    param->replace(input.size(), end - input.size(),
                   std::to_string(index - prefix));
}
}  // namespace

ResponsesInputOrigin ResponsesExecution::SubmittedOrigin(const Json& source,
                                                         size_t index) const {
  using Kind = ResponsesInputOrigin::Kind;
  if (prompt_prefix_) {
    if (index < *prompt_prefix_) return {Kind::kPrompt, 0};
    if (prompt_scalar_) return {Kind::kInput, 0};
    index -= *prompt_prefix_;
  } else if (Nonnull(plan_.request, "prompt")) {
    // A stored effective request does not identify the original split.
    return {Kind::kInput, 0};
  }
  const auto type = source.GetString("type");
  if (type == "item_reference") return {Kind::kReference, index};
  if (type == "program_output") return {Kind::kProgramOutput, index};
  if (type == "computer_call_output") return {Kind::kComputerOutput, index};
  if (IsToolOutputItem(type)) return {Kind::kToolOutput, index};
  if (type.ends_with("_call") || type == "program")
    return {Kind::kToolCall, index};
  if (source.Has("role")) return {Kind::kMessage, index};
  return {Kind::kReference, index};
}

// The planner sees inherited and expanded history. Keep only public positions
// and field kinds, never borrowed JSON pointers or copies of private media.
std::vector<ResponsesInputOrigin> ResponsesExecution::InputOrigins(
    const Json& history, std::span<const RenderedFilePart> parts) const {
  using Kind = ResponsesInputOrigin::Kind;
  const auto* raw = plan_.request.GetArray("input");
  std::map<std::string, size_t> submitted;
  for (size_t i = 0; i < plan_.own_input.array.size(); ++i)
    submitted.emplace(plan_.own_input.array[i].GetString("id"), i);
  std::vector<ResponsesInputOrigin> origins(history.array.size());
  for (size_t i = 0; i < history.array.size(); ++i) {
    const auto& item = history.array[i];
    const auto type = item.GetString("type");
    const bool tool = IsToolOutputItem(type) || type == "program_output" ||
                      type == "computer_call_output";
    const bool call = type.ends_with("_call") || type == "program";
    if (!tool && !call && type != "message") continue;
    const auto id = item.GetString("id");
    if (id.empty()) continue;
    auto& origin = origins[i];
    const auto match = submitted.find(id);
    if (match == submitted.end() ||
        plan_.own_input.array[match->second].GetString("type") != type) {
      origin.kind = !plan_.conversation_id.empty() ? Kind::kConversation
                    : !envelope_.previous_response_id.empty() ? Kind::kPrevious
                                                              : Kind::kInput;
    } else if (!raw || raw->array.size() != plan_.own_input.array.size()) {
      origin.kind = Kind::kInput;
    } else {
      origin = SubmittedOrigin(raw->array[match->second], match->second);
    }
  }
  for (const auto& part : parts) {
    auto& origin = origins.at(part.item);
    if (origin.kind == Kind::kMessage || origin.kind == Kind::kToolOutput)
      origin.files.push_back({part.first, part.count});
  }
  return origins;
}

ObjectReply ResponsesExecution::ProjectInputError(
    ObjectReply reply, const Json& history,
    std::span<const RenderedFilePart> parts) const {
  using namespace object_detail;
  auto param = reply.value.GetString("param");
  if (!param.starts_with("input[")) return reply;
  ProjectResponsesInputParam(InputOrigins(history, parts), &param);
  Set(&reply.value, "param", String(std::move(param)));
  return reply;
}

ObjectReply ResponsesExecution::BindMutationResult(ObjectReply reply) {
  if (reply.commit_unknown) {
    commit_unknown_ = true;
    if (files_) files_->RetainUncertainHolds();
    if (mcp_media_) mcp_media_->RetainUncertainHolds();
    reply.message +=
        "; retrieve response " + plan_.id + " before retrying this request";
    reply.value = Object({{"response_id", String(plan_.id)}});
  }
  return reply;
}

ObjectReply ResponsesExecution::BindEvalSampling(ObjectRequest mutation) {
  const auto* run = mutation.data.Find("resource");
  if (!Prepared() || Begun() || !Envelope().background || !plan_.store ||
      plan_.eval_sampling_write || mutation.operation != ObjectOperation::kPut ||
      mutation.kind != ObjectKind::kEvalRun || mutation.scope != Scope() ||
      mutation.expected_revision < 1 || !run || run->GetString("id") != mutation.id ||
      run->GetString("status") != "in_progress" ||
      mutation.data.GetString("pending_response") != Id())
    return Error(500, "eval_sampling_invalid", "Invalid evaluation sampling claim");
  plan_.eval_run_id = mutation.id;
  plan_.eval_sampling_write = std::move(mutation);
  return {};
}

ObjectReply ResponsesExecution::BindAutomationDelivery(ObjectRequest write) {
  const auto* row = write.data.Find("resource");
  if (!plan_.agent_session_write || plan_.automation_delivery_write ||
      write.operation != ObjectOperation::kPut ||
      write.kind != ObjectKind::kAutomationInvocation ||
      write.scope != Scope() || write.expected_revision < 1 || !row ||
      row->GetString("id") != write.id || row->GetString("status") != "completed" ||
      row->GetString("session_id") != plan_.agent_session_id)
    return Error(500, "automation_delivery_invalid", "Invalid delivery receipt");
  plan_.automation_delivery_write = std::move(write);
  return {};
}

ObjectReply ResponsesExecution::BindAgentSession(
    ObjectRequest mutation, std::optional<ObjectRequest> environment,
    std::shared_ptr<environment_detail::WorkspaceCopies> workspace_copies) {
  const auto* session = mutation.data.Find("session");
  const auto* turns = mutation.data.GetArray("turns");
  if (!prepared_ || begun_ || !plan_.store || plan_.ephemeral ||
      !envelope_.background || plan_.agent_session_write ||
      mutation.operation != ObjectOperation::kPut ||
      mutation.kind != ObjectKind::kAgentSession || mutation.scope != Scope() ||
      !mutation.id.starts_with("agent_session_") || !ValidId(mutation.id) ||
      !session ||
      session->GetString("id") != mutation.id ||
      session->GetString("object") != "agent.session" || !turns ||
      turns->array.empty() || turns->array.back().GetString("response_id") != Id() ||
      mutation.ttl_seconds != 0)
    return Error(500, "agent_session_binding_invalid", "Invalid session handoff");
  if (environment &&
      (environment->kind != ObjectKind::kEnvironment ||
       environment->operation != ObjectOperation::kPut ||
       environment->scope != mutation.scope ||
       !environment_detail::HasAttachedSession(environment->data,
                                               mutation.id) ||
       !session->Find("environment") ||
       session->Find("environment")->GetString("id") != environment->id))
    return Error(500, "agent_environment_binding_invalid",
                 "Invalid environment handoff");
  plan_.workspace_copies = std::move(workspace_copies);
  plan_.agent_environment_write = std::move(environment);
  plan_.agent_session_id = mutation.id;
  plan_.agent_session_write = std::move(mutation);
  return {};
}

ObjectReply ResponsesExecution::BindChatKitThread(ObjectRequest mutation) {
  const auto* thread = mutation.data.Find("thread");
  if (!prepared_ || begun_ || !plan_.store || plan_.ephemeral ||
      !envelope_.background || plan_.chatkit_thread_write ||
      plan_.agent_session_write || !plan_.assistant_writes.empty() ||
      mutation.operation != ObjectOperation::kPut ||
      mutation.kind != ObjectKind::kChatKitThread ||
      mutation.scope != Scope() ||
      (!plan_.chatkit_thread_id.empty() &&
       plan_.chatkit_thread_id != mutation.id) ||
      !mutation.id.starts_with("cthr_") || !ValidId(mutation.id) || !thread ||
      thread->GetString("id") != mutation.id ||
      mutation.data.GetString("pending_response") != Id())
    return Error(500, "chatkit_binding_invalid", "Invalid ChatKit thread handoff");
  auto saved =
      chatkit_detail::RememberAgentTree(plan_.agent_tree, &mutation.data);
  if (!saved.ok()) return saved;
  plan_.chatkit_thread_id = mutation.id;
  plan_.chatkit_thread_write = std::move(mutation);
  return {};
}

ObjectReply ResponsesExecution::BindAssistantRun(
    std::string thread_id, std::string run_id, std::vector<ObjectRequest> writes) {
  if (!prepared_ || begun_ || !plan_.store || !envelope_.background ||
      !plan_.assistant_writes.empty() || plan_.agent_session_write ||
      !thread_id.starts_with("thread_") || !ValidId(thread_id) ||
      !run_id.starts_with("run_") || !ValidId(run_id))
    return Error(500, "assistant_run_binding_invalid", "Invalid run handoff");
  bool linked = false;
  for (const auto& write : writes) {
    if (write.scope != plan_.scope || write.operation != ObjectOperation::kPut)
      return Error(500, "assistant_run_binding_invalid", "Invalid participant");
    if (write.kind == ObjectKind::kThread) {
      const auto* runs = write.data.GetArray("runs");
      if (linked || write.id != thread_id || !runs || runs->array.empty())
        return Error(500, "assistant_run_binding_invalid", "Invalid thread handoff");
      const auto& entry = runs->array.back();
      const auto* resource = entry.Find("run");
      const auto* legs = entry.GetArray("response_ids");
      if (!resource || resource->GetString("id") != run_id || !legs ||
          legs->array.empty() || legs->array.back().str != plan_.id)
        return Error(500, "assistant_run_binding_invalid", "Run handoff changed");
      linked = true;
    } else if (write.kind != ObjectKind::kVectorStore &&
               write.kind != ObjectKind::kVectorStoreFile &&
               write.kind != ObjectKind::kVectorStoreBatch) {
      return Error(500, "assistant_run_binding_invalid", "Unexpected participant");
    }
  }
  if (!linked) return Error(500, "assistant_run_binding_invalid", "Missing thread");
  plan_.assistant_thread_id = std::move(thread_id);
  plan_.assistant_run_id = std::move(run_id);
  plan_.assistant_writes = std::move(writes);
  return {};
}

responses_detail::InputJsonSize responses_detail::MeasureInputJson(
    const io::Json& value) {
  const auto quoted = [](std::string_view text) {
    size_t bytes = text.size() + 2;
    for (unsigned char c : text) {
      if (c == '"' || c == '\\' || c == '\b' || c == '\f' || c == '\n' ||
          c == '\r' || c == '\t')
        ++bytes;
      else if (c < 0x20)
        bytes += 5;  // Six bytes for a Unicode escape.
    }
    return bytes;
  };
  // Child headers are already part of their parent's vector allocation.
  // Count even the inline string capacity as a conservative allowance.
  InputJsonSize result{
      0, sizeof(value) + value.str.capacity() + 1 +
             value.array.capacity() * sizeof(io::Json) +
             value.object.capacity() * sizeof(decltype(value.object)::value_type)};
  if (value.IsString()) {
    result.encoded = quoted(value.str);
  } else if (value.IsNumber() && !value.str.empty()) {
    result.encoded = value.str.size();
  } else if (!value.IsObject() && !value.IsArray()) {
    // Only generated numbers, null and booleans. Preserve OutputJson's
    // exact number formatting without materializing any container or text.
    result.encoded = OutputJson(value).size();
  } else {
    result.encoded = 2;
    const auto child = [&](const io::Json& item) {
      const auto size = MeasureInputJson(item);
      result.encoded += size.encoded;
      result.capacity += size.capacity - sizeof(item);
    };
    if (value.IsArray()) {
      if (!value.array.empty()) result.encoded += value.array.size() - 1;
      for (const auto& item : value.array) child(item);
    } else {
      if (!value.object.empty()) result.encoded += value.object.size() - 1;
      for (const auto& [key, item] : value.object) {
        result.encoded += quoted(key) + 1;
        result.capacity += key.capacity() + 1;
        child(item);
      }
    }
  }
  return result;
}

size_t ResponsesExecution::RetainedInputBytes(size_t* reservation) const {
  size_t extra = sizeof(*this);
  const auto json_bytes = [&](const io::Json& input) {
    const auto size = responses_detail::MeasureInputJson(input);
    if (size.capacity > size.encoded)
      extra += size.capacity - size.encoded;
    return size.encoded;
  };
  size_t bytes = plan_.agent_session_write
                     ? json_bytes(plan_.agent_session_write->data)
                     : 0;
  if (plan_.chatkit_thread_write)
    bytes += json_bytes(plan_.chatkit_thread_write->data);
  // The Eval claim can retain the dataset, the current row and the
  // frozen sampling request even for a very short model prompt.
  if (plan_.eval_sampling_write)
    bytes += json_bytes(plan_.eval_sampling_write->data);
  if (!plan_.agent_tree.IsNull()) bytes += json_bytes(plan_.agent_tree);
  if (plan_.automation_delivery_write)
    bytes += json_bytes(plan_.automation_delivery_write->data);
  for (const auto& write : plan_.assistant_writes)
    bytes += json_bytes(write.data);
  if (plan_.agent_environment_write)
    bytes += json_bytes(plan_.agent_environment_write->data);
  for (const auto* value : {&plan_.request,
                            &plan_.history,
                            &plan_.own_input,
                            &plan_.input_snapshots,
                            &plan_.tool_contracts,
                            &plan_.mcp_catalogs,
                            &mcp_resume_,
                            &plan_.conversation,
                            &plan_.execution_owner,
                            &envelope_.request,
                            &envelope_.options,
                            &envelope_.mcp_content,
                            &generation_.generation_request,
                            &generation_.effective_tools,
                            &generation_.active_tools,
                            &tool_search_catalog_.definitions,
                            &tool_search_catalog_.deferred,
                            &tool_search_catalog_.eager,
                            &tool_search_catalog_.search,
                            &tool_search_catalog_.summaries,
                            &program_tools_,
                            &generation_.input.items,
                            &generation_.input.messages,
                            &generation_history_,
                            &compaction_.source,
                            &compaction_.retained,
                            &compaction_.request,
                            &compaction_window_,
                            &output_.Snapshot()})
    bytes += json_bytes(*value);
  if (generation_.chat.normalized_request)
    bytes += json_bytes(*generation_.chat.normalized_request);
  if (generation_.chat.header_tools)
    bytes += json_bytes(*generation_.chat.header_tools);
  for (const auto& format : generation_.chat.tool_call_formats)
    bytes += sizeof(format) + format.call_id.size();
  for (const auto& format : generation_.input.tool_call_formats)
    bytes += sizeof(format) + format.call_id.size();
  if (compaction_.chat.normalized_request)
    bytes += json_bytes(*compaction_.chat.normalized_request);
  for (const auto& path : generation_.input.message_paths) bytes += path.size();
  bytes += generation_.input.public_origins.size() * sizeof(ResponsesInputOrigin);
  for (const auto& origin : generation_.input.public_origins)
    bytes += origin.files.capacity() * sizeof(ResponsesInputOrigin::FileRange);
  bytes += generation_.input.phase_origins.size() *
           sizeof(ResponsesInputPlan::PhaseOrigin);
  bytes += generation_.input.cache_boundaries.size() *
           sizeof(PromptCacheInputBoundary);
  bytes += generation_.input_source_indices.size() * sizeof(size_t);
  bytes += generation_.chat.constraints.structural_tag.size();
  if (files_) bytes += files_->RetainedBytes();
  if (mcp_media_) bytes += mcp_media_->Budget().retained;
  if (!file_history_.IsNull()) bytes += json_bytes(file_history_);
  bytes += file_search_argument_bytes_;
  bytes += web_argument_bytes_ + json_bytes(plan_.web_content) +
           json_bytes(envelope_.web_content);
  for (const auto& page : web_sources_) {
    bytes += page.url.size() + page.title.size() + page.text.size() + page.source_sha256.size();
    for (const auto& link : page.links) bytes += link.size();
    for (const auto& image : page.images) bytes += image.url.size() + image.caption.size();
  }
  for (const auto& binding : web_bindings_) {
    bytes += binding.model_name.size() + json_bytes(binding.options.location);
    for (const auto& value : binding.options.allowed_domains) bytes += value.size();
    for (const auto& value : binding.options.blocked_domains) bytes += value.size();
  }
  bytes += tool_search_argument_bytes_;
  bytes += program_argument_bytes_;
  bytes += session_call_argument_bytes_ + agent_argument_bytes_ +
           (agents_ ? agents_->StoredText() : 0);
  bytes += mcp_argument_bytes_;
  for (const auto& program : programs_) {
    for (const auto* value : {&program.program, &program.tools,
                              &program.worker_input, &program.terminal})
      bytes += json_bytes(*value);
    for (const auto& call : program.calls) bytes += json_bytes(call);
  }
  for (const auto& binding : file_search_bindings_) {
    bytes += binding.model_name.size() +
             json_bytes(binding.tool.search.filters);
    for (const auto& id : binding.tool.store_ids) bytes += id.size();
  }
  bytes += plan_.chatkit_mcp_session_id.size() +
           mcp_credential_source_sha256_.size() + agent_session_id_.size() +
           agent_http_sealed_.size();
  if (!agent_mcp_tools_.IsNull())
    bytes += json_bytes(agent_mcp_tools_) + json_bytes(agent_vaults_);
  for (const auto* definitions : {&mcp_credentials_, &mcp_definitions_})
    for (const auto& definition : *definitions) {
      bytes += json_bytes(definition.declaration) +
               definition.target_kind.size() + definition.target_id.size() +
               definition.credentials.url.size() +
               definition.credentials.authorization.size();
      for (const auto& [name, value] : definition.credentials.headers)
        bytes += name.size() + value.size();
    }
  for (const auto& binding : mcp_bindings_)
    bytes +=
        json_bytes(binding.function) + json_bytes(binding.tool);
  if (reservation) *reservation = bytes + extra;
  return bytes;
}

ObjectReply ResponsesExecution::Prepare(
    const Json& request, const ChatPlanConfig& config, StateAccess access,
    int64_t created, bool background_executor,
    const CancelledAgentHistory* cancelled, const Json* frozen_eval_parts,
    const chatkit_detail::RetryHistory* retry, std::string_view chatkit_thread,
    std::string_view chatkit_mcp_session, bool allow_history_preparation) {
  if (prepared_ || begun_ || files_)
    return Error(500, "response_state_invalid", "Response already prepared");
  access_ = std::move(access);
  ChatPlanError error;
  Json compact_request;
  Json expanded_request;
  const Json* effective = &request;
  Status status;
  prompt_prefix_.reset();
  prompt_scalar_ = false;
  if (standalone_compaction_) {
    status = NormalizeResponsesCompactRequest(request, config, &compact_request,
                                              &error);
    effective = &compact_request;
  } else {
    // Validate the original envelope before any prompt lookup/expansion. The
    // expanded request is checked again because template defaults can change
    // the effective generation settings and client resource requirements.
    status = ParseResponsesEnvelope(request, config, &envelope_, &error);
    if (status && Nonnull(request, "prompt")) {
      auto expanded = prompts_.Expand(request, config, access_);
      if (!expanded.ok()) return expanded;
      expanded_request = std::move(expanded.value);
      if (!BindPromptOrigin(request, expanded_request))
        return Error(500, "prompt_expansion_invalid",
                     "Invalid expanded prompt input");
      effective = &expanded_request;
    }
  }
  if (status && (standalone_compaction_ || effective != &request))
    status = ParseResponsesEnvelope(*effective, config, &envelope_, &error);
  if (!status) {
    auto reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return reply;
  }
  auto required = RequiredExecutors(background_executor);
  if (!required.ok()) return required;
  auto container_authority = CaptureContainerToolAuthority(
      envelope_.request, config.shell_network.get(), access_,
      config.count_input_only ? nullptr : &container_tool_credentials_);
  if (!container_authority.ok()) return container_authority;
  auto credentials = CaptureMcpCredentials();
  if (!credentials.ok()) return credentials;
  if (!mcp_credentials_.empty()) {
    const auto identity =
        InputValueIdentity(request, &mcp_credential_source_sha256_);
    if (!identity)
      return Error(413, "mcp_credential_source_capacity", identity.message());
  }
  auto resolved = state_.Resolve(envelope_, access_, &plan_, cancelled,
                                 agent_session_id_, chatkit_thread, retry);
  if (!resolved.ok() && prompt_prefix_) {
    auto param = resolved.value.GetString("param");
    if (!param.empty()) {
      ProjectPromptField(*prompt_prefix_, prompt_scalar_, &param);
      Set(&resolved.value, "param", String(std::move(param)));
    }
  }
  if (!resolved.ok()) return resolved;
  if (!container_tool_credentials_.object.empty()) {
    auto plain = OutputJson(container_tool_credentials_);
    auto sealed = cipher_.Seal(plain, ShellAuthorityBinding(plan_.id), access_,
                               &plan_.shell_authority);
    CryptoWipe(&plain);
    if (!sealed.ok()) return sealed;
  }
  plan_.chatkit_thread_id = chatkit_thread;
  plan_.chatkit_time_awareness =
      !chatkit_thread.empty() && agent_time_awareness_;
  if (!chatkit_mcp_session.empty()) {
    if (chatkit_thread.empty() || !chatkit_mcp_session.starts_with("cksess_") ||
        !ValidId(chatkit_mcp_session))
      return Error(500, "chatkit_binding_invalid",
                   "Invalid MCP session binding");
    plan_.chatkit_mcp_session_id = chatkit_mcp_session;
  }
  if (retry) {
    auto restored = chatkit_detail::ApplyRetryHistory(*retry, &plan_);
    if (!restored.ok()) return restored;
  }
  if (frozen_eval_parts) {
    // This comes only from the scoped, server-authored Evals dataset. Keep
    // canonical IDs assigned by this execution; recheck the part digest at
    // its indexed location before permitting any snapshot read.
    if (!frozen_eval_parts->IsArray() ||
        frozen_eval_parts->array.size() > 4096 ||
        plan_.own_input.array.size() != plan_.history.array.size())
      return Error(422, "eval_frozen_input_invalid", "Invalid frozen history");
    auto bindings = Array();
    for (const auto& indexed : frozen_eval_parts->array) {
      const auto* position = indexed.Find("index");
      const auto* saved = indexed.Find("binding");
      if (!position || !IsInputInteger(*position) || position->AsInt() < 0 ||
          static_cast<size_t>(position->AsInt()) >=
              plan_.history.array.size() ||
          !saved || !saved->IsObject())
        return Error(422, "eval_frozen_input_invalid",
                     "Invalid snapshot index");
      auto binding = *saved;
      const auto& item = plan_.history.array[position->AsInt()];
      Set(&binding, "item_id", *item.Find("id"));
      bindings.array.push_back(std::move(binding));
    }
    auto checked =
        MergeInputSnapshots(bindings, plan_.history, &plan_.input_snapshots);
    if (!checked.ok())
      return Error(422, "eval_frozen_input_invalid",
                   "Stored file binding does not match its replayed part");
  }
  const char* frozen_input_error = nullptr;
  if (frozen_eval_parts) frozen_input_error = "eval_frozen_input_invalid";
  if (retry) frozen_input_error = "chatkit_retry_input_invalid";
  // The online owner can prove the history here. Batch validation can
  // only freeze the original immutable row for its later execution.
  return PlanGeneration(config, created, frozen_input_error,
                        !background_executor || allow_history_preparation);
}

ObjectReply ResponsesExecution::RequiredExecutors(
    bool background_executor) const {
  // Required application executors remain explicit work in A07--A11. Until
  // attached, do not silently run a different foreground/uncompressed task.
  std::string required;
  if (envelope_.background && !background_executor) required = "background";
  if (!required.empty()) {
    auto reply =
        Error(503, "response_executor_unavailable",
              "Required response executor is unavailable: " + required);
    reply.value = Object({{"param", String(required)}});
    return reply;
  }
  return {};
}

bool ResponsesExecution::BeforeModelOutput() const {
  const auto* output = output_.Snapshot().GetArray("output");
  if (!output || !mcp_pending_.empty()) return false;
  if (output->array.empty()) return true;
  // Background execution publishes its prepared discovery catalogs when the
  // queue starts. They can precede token measurement and model generation.
  if (output->array.size() != plan_.mcp_catalogs.array.size()) return false;
  for (size_t i = 0; i < output->array.size(); ++i) {
    const auto& item = output->array[i];
    if (item.GetString("type") != "mcp_list_tools" ||
        item.GetString("id") != plan_.mcp_catalogs.array[i].GetString("id"))
      return false;
  }
  return true;
}

ObjectReply ResponsesExecution::FitContext(const ChatPlanConfig& config,
                                           const ResponsesContextCheck& check) {
  if (!prepared_ || !generation_ready_ || plan_.finished || !BeforeModelOutput())
    return Error(500, "response_state_invalid",
                 "Context must be selected before model output");
  if (envelope_.truncate && !check)
    return Error(503, "response_executor_unavailable",
                 "Context measurement is unavailable");
  ChatPlanError error;
  const auto cancelled = [&](ChatPlanError* failure) -> Status {
    if (std::chrono::steady_clock::now() >= access_.deadline) {
      *failure = {"request_deadline_exceeded", "input", 408};
      return Status::Fail("Context preparation exceeded request deadline");
    }
    if (access_.cancelled && access_.cancelled()) {
      *failure = {"request_cancelled", "input", 499};
      return Status::Fail("Context preparation cancelled");
    }
    return {};
  };
  auto status = FitResponsesContext(
      envelope_, config,
      [&](const ResponsesGenerationPlan& candidate, ChatPlanError* failure) {
        auto active = cancelled(failure);
        if (!active) return active;
        const auto measured = check(candidate, failure);
        active = cancelled(failure);
        return active ? measured : active;
      },
      &generation_, &error);
  if (status) return {};
  ResponsesInputErrorParam(generation_.input, &error.param);
  auto reply = Error(error.http_status, error.code, status.message());
  reply.value = Object({{"param", String(error.param)}});
  return reply;
}

ObjectReply ResponsesExecution::PlanGeneration(const ChatPlanConfig& config,
                                               int64_t created,
                                               const char* frozen_input_error,
                                               bool allow_sheet_replay) {
  envelope_.managed_agent_tools =
      !agent_session_id_.empty() || !plan_.chatkit_thread_id.empty();
  envelope_.chatkit_tool_result =
      !plan_.chatkit_thread_id.empty() && plan_.own_input.array.size() == 1 &&
      plan_.own_input.array.front().GetString("type") == "function_call_output";
  envelope_.session_automations = session_automations_;
  envelope_.session_skill_reader = skill_reader_;
  if (const auto* agents = envelope_.request.Find("multi_agent");
      agents && agents->GetBool("enabled")) {
    // Beyond one response's item capacity every greater requested slot limit
    // has the same effect. Keep the original requested value on the wire.
    const auto* count = agents->Find("max_concurrent_subagents");
    agents_.emplace(count ? static_cast<size_t>(std::min<double>(
                                count->number, ResponsesOutput::kMaxItems)) : 3);
  }
  if (agents_ && envelope_.managed_agent_tools && !plan_.agent_tree.IsNull()) {
    auto restored = agents_->RestoreSession(plan_.agent_tree);
    if (!restored) return Error(503, "agent_state_invalid", restored.message());
  }
  web_policy_ = config.web_policy;
  cipher_config_.shell_network = config.shell_network;
  if (container_tool_credentials_.IsNull() && !plan_.shell_authority.empty()) {
    std::string plain;
    auto open = cipher_.Open(plan_.shell_authority,
                             ShellAuthorityBinding(plan_.id), access_, &plain);
    if (!open.ok()) return open;
    const bool valid = plain.size() <= (64 << 10) &&
                       Parse(plain, &container_tool_credentials_) &&
                       container_tool_credentials_.IsObject();
    CryptoWipe(&plain);
    if (!valid)
      return Error(503, "shell_credential_invalid",
                   "Invalid saved shell authority");
  }
  envelope_.agent_time_awareness = agent_time_awareness_;
  envelope_.web_content = plan_.web_content;
  cipher_config_.model = config.model;
  cipher_config_.count_input_only = config.count_input_only;
  auto history = plan_.history;
  if (envelope_.managed_agent_tools) {
    // A child may answer between the root's wait call and its result. Only
    // the owner's wait result belongs in the root model's tool exchange.
    // Preserve every native item in the independently queryable record.
    std::erase_if(history.array, [&](const Json& item) {
      if (agent_detail::IsChildAgentOutput(item)) return true;
      if (plan_.chatkit_thread_id.empty() || agents_) return false;
      // A newer signed deployment may disable delegation on this thread.
      const auto type = item.GetString("type");
      return type == "multi_agent_call" || type == "multi_agent_call_output" ||
             agent_detail::IsManagedAgentOperation(item);
    });
  }
  compaction_trigger_ =
      !plan_.own_input.array.empty() &&
      plan_.own_input.array.back().GetString("type") == "compaction_trigger";
  // Old triggers remain in original input records but do not recur as future
  // model messages or contaminate an authenticated compaction prefix.
  std::erase_if(history.array, [](const auto& item) {
    return item.GetString("type") == "compaction_trigger";
  });
  const bool encrypted_input = std::any_of(
      history.array.begin(), history.array.end(), [](const auto& item) {
        return (item.GetString("type") == "reasoning" ||
                item.GetString("type") == "compaction") &&
               Nonnull(item, "encrypted_content");
      });
  const bool encrypted_state = envelope_.encrypted_reasoning || encrypted_input;
  if (encrypted_state) {
    auto selected_config = config;
    selected_config.responses_multi_agent = envelope_.multi_agent_beta;
    auto opened = OpenResponsesReasoning(cipher_, history, selected_config,
                                         access_, &generation_history_,
                                         &envelope_.has_compaction_memory);
    if (!opened.ok()) return opened;
    RestoreCompactLifecycle(generation_history_, &plan_);
  } else {
    generation_history_ = std::move(history);
  }
  const auto* declarations = envelope_.request.GetArray("tools");
  if (!agent_session_id_.empty() && declarations) {
    auto bound = agent_detail::ReconcileSessionDiscovery(*declarations,
                                                         &generation_history_);
    if (!bound.ok()) return bound;
  }
  program_file_options_ =
      config.file_inputs ? *config.file_inputs : FileExpansionOptions{};
  return PlanProgramHistory(config,
                            {created, encrypted_input, allow_sheet_replay},
                            frozen_input_error);
}

ObjectReply ResponsesExecution::PlanProgramHistory(
    const ChatPlanConfig& config, ProgramReplay context,
    const char* frozen_input_error) {
  replay_.reset();
  const auto* declarations = envelope_.request.GetArray("tools");
  if (std::any_of(generation_history_.array.begin(),
                  generation_history_.array.end(), [](const auto& item) {
                    const auto* caller = item.Find("caller");
                    return item.GetString("type") == "program" ||
                           item.GetString("type") == "program_output" ||
                           (caller && caller->GetString("type") == "program");
                  })) {
    if (!files_ && (!require_frozen_inputs_ || batch_replay_) &&
        !frozen_input_error && HasFileInputs(generation_history_))
      files_ =
          std::make_unique<FileExpansion>(&objects_, program_file_options_);
    ResponsesMcpState authority(objects_, config, plan_.id);
    auto opened = OpenResponsesPrograms(
        cipher_, generation_history_, config, access_, &programs_, &authority,
        ProgramOwner(), &objects_, &plan_.input_snapshots, false, files_.get());
    // An inline sheet has no persisted summary. Run only that prerequisite,
    // then authenticate the entire history again. No discovery, new file
    // access, output initialization or queued write before this proof.
    if (!opened.ok() && context.allow_sheet_replay && files_ &&
        files_->PendingSheets()) {
      replay_ = context;
      return {};
    }
    if (!opened.ok())
      return ProjectInputError(std::move(opened), generation_history_);
    for (const auto& program : programs_) {
      // The row may have waited past the continuation lifetime. Check
      // before granting file access and again at actual program execution.
      if (batch_replay_ && program.terminal.IsNull() &&
          program.worker_input.GetInt("expires_at") <= std::time(nullptr)) {
        auto expired = Error(400, "invalid_program_state",
                             "Program continuation has expired");
        expired.value = Object(
            {{"param", String("input[" + std::to_string(program.input_index) +
                              "].fingerprint")}});
        return ProjectInputError(std::move(expired), generation_history_);
      }
      auto bound = BindResponsesProgramContracts(program, generation_history_,
                                                 &plan_.tool_contracts);
      if (!bound.ok()) return bound;
    }
  }
  ChatPlanError error;
  Json effective_tools, input_transformations;
  if (!ProgramOwner().empty() && PendingProgramResume() &&
      (!declarations || !ResponsesProgramsEnabled(*declarations)))
    return Error(403, "program_tool_disabled",
                 "The current workflow does not enable program execution");
  auto mcp = PrepareMcp(config);
  if (!mcp.ok())
    return ProjectInputError(std::move(mcp), generation_history_);
  auto status = PlanResponsesFileSearchBindings(envelope_.request,
                                                &file_search_bindings_, &error);
  if (status)
    status = ValidateResponsesPreparation(envelope_, generation_history_,
                                          config, &effective_tools, &error,
                                          &input_transformations);
  if (!status) {
    auto reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return ProjectInputError(std::move(reply), generation_history_);
  }
  ResponsesToolHistory tools;
  if (HasResponsesToolDiscovery(declarations ? *declarations : Json(),
                                generation_history_)) {
    status = ResolveResponsesToolHistory(declarations ? *declarations : Array(),
                                         generation_history_, &tools, &error);
    if (!status) return Error(error.http_status, error.code, status.message());
    tool_search_catalog_ = std::move(tools.initial);
  } else {
    tools.active = effective_tools;
  }
  status = BindActiveTools(tools.active, &error);
  if (!status) return Error(error.http_status, error.code, status.message());
  auto result_contracts = plan_.tool_contracts;
  if (context.encrypted_input) {
    // Opening an authenticated compaction may expand consumed historical
    // calls. Their results were checked before sealing, and cannot acquire
    // today's tool definitions. Newly supplied calls retain bound schemas.
    auto bound = BindToolResultContracts(Object(), generation_history_,
                                         &result_contracts);
    if (!bound.ok()) return bound;
  }
  auto result_contract = CheckToolResultContracts(
      envelope_.request, generation_history_, result_contracts, access_);
  if (!result_contract.ok())
    return ProjectInputError(std::move(result_contract), generation_history_);
  if (HasFileInputs(generation_history_)) {
    file_history_ = std::move(generation_history_);
    if (!files_)
      files_ =
          std::make_unique<FileExpansion>(&objects_, program_file_options_);
    auto prepared = files_->Prepare(
        file_history_, FileInputProfile::kResponsesStored,
        plan_.input_snapshots,
        {access_.scope, access_.deadline, access_.cancelled},
        (require_frozen_inputs_ && !batch_replay_) || frozen_input_error, {},
        "input",
        batch_replay_ ? FileSourceAccess::kBatchReplay
                      : FileSourceAccess::kNormal);
    if (frozen_input_error && prepared.code == "file_expansion_invalid")
      return Error(422, frozen_input_error,
                   "Stored file input has no matching immutable snapshot");
    if (!prepared.ok())
      return ProjectInputError(std::move(prepared), file_history_);
    if (require_frozen_inputs_ && plan_.accepted_sheet_steps) {
      const auto& prior = plan_.accepted_sheet_usage;
      auto restored = files_->RestoreSheetUsage(prior.input, prior.output,
                                                plan_.accepted_sheet_steps);
      if (!restored.ok()) return restored;
    }
  }
  if (!files_ && plan_.accepted_sheet_steps)
    return Error(503, "response_state_invalid",
                 "Missing queued program file history");
  auto media = PrepareMcpMedia(config, files_ ? file_history_ : generation_history_);
  if (!media.ok()) return media;
  if (!PendingModelPreparation()) {
    auto built = BuildPreparedGeneration(config);
    if (!built.ok()) return built;
  }
  if (envelope_.encrypted_reasoning || program_enabled_) {
    auto ready = cipher_.Ready(access_);
    if (!ready.ok()) return ready;
  }
  cipher_config_.model = config.model;
  Set(&envelope_.options, "tools", std::move(effective_tools));
  // Keep the public Responses shape, not Chat's nested function/custom shape.
  // NormalizeResponsesTools has already validated the selection and defaults.
  const auto* choice = envelope_.request.Find("tool_choice");
  auto public_choice = choice ? *choice : String("auto");
  const auto kind = public_choice.GetString("type");
  if (kind == "web_search" || kind == "web_search_2025_08_26") {
    // The standard specific-selector enum still lists only preview names.
    // Report the equivalent standard required subset without weakening the
    // original selection or exposing private native function names.
    public_choice = Object({{"type", String("allowed_tools")},
                            {"mode", String("required")},
                            {"tools", Array({public_choice})}});
  }
  Set(&envelope_.options, "tool_choice", std::move(public_choice));
  // The local scheduler reports the tier actually used.
  Set(&envelope_.options, "service_tier", String("default"));
  if (input_transformations.IsArray()) {
    // A sealed item can restore an omitted private prefix. Only identify
    // reasoning from the owner's resolved history, including references.
    std::unordered_set<std::string> visible;
    for (const auto& item : plan_.history.array)
      if (item.GetString("type") == "reasoning")
        visible.insert(item.GetString("id"));
    std::erase_if(input_transformations.array, [&](const auto& change) {
      return !visible.contains(change.GetString("id"));
    });
    if (input_transformations.array.empty()) input_transformations = {};
  }
  // Output only. Never change the request or the frozen admission options.
  status = output_.Init(envelope_.options, plan_.id, context.created,
                        envelope_.obfuscation, ResponsesOutput::kStorageLimit,
                        std::move(input_transformations));
  if (!status) return OutputError(status);
  status = output_.BindTools(tools.active);
  if (!status) return OutputError(status);
  events_ = Array();
  prepared_ = true;
  return {};
}

ObjectReply ResponsesExecution::RestoreQueued(const std::string& id,
                                              const ChatPlanConfig& config,
                                              StateAccess access) {
  if (prepared_ || begun_ || files_)
    return Error(500, "response_state_invalid", "Response already prepared");
  access_ = std::move(access);
  auto restored = state_.LoadPlan(id, access_, &plan_, true);
  if (!restored.ok()) return restored;
  agent_time_awareness_ = plan_.chatkit_time_awareness;
  const auto& snapshot = Field(restored.value, "response");
  if (snapshot.GetString("status") != "queued" ||
      !snapshot.GetBool("background"))
    return Error(409, "response_not_queued",
                 "Only unexecuted queued work can resume");
  const auto* frozen_reasoning = snapshot.Find("reasoning");
  const auto* frozen_effort =
      frozen_reasoning ? frozen_reasoning->Find("effort") : nullptr;
  if (!frozen_effort || !frozen_effort->IsString() ||
      !IsReasoningEffort(frozen_effort->str))
    return Error(503, "response_state_invalid",
                 "Queued reasoning effort is missing or invalid");
  const auto* original_reasoning = plan_.request.Find("reasoning");
  const auto* original_effort =
      original_reasoning ? original_reasoning->Find("effort") : nullptr;
  if (original_effort && !original_effort->IsNull() &&
      (!original_effort->IsString() ||
       original_effort->str != frozen_effort->str))
    return Error(503, "response_state_invalid",
                 "Queued reasoning effort conflicts with its request");
  const auto* frozen_limit = snapshot.Find("max_output_tokens");
  const auto* requested_limit = plan_.request.Find("max_output_tokens");
  if (!frozen_limit || !IsInputInteger(*frozen_limit) ||
      frozen_limit->number < 1 || frozen_limit->number > INT32_MAX ||
      (requested_limit && !requested_limit->IsNull() &&
       (!IsInputInteger(*requested_limit) ||
        requested_limit->number != frozen_limit->number)))
    return Error(503, "response_state_invalid",
                 "Invalid or conflicting queued output limit");
  const auto& saved_events = Field(restored.value, "events").array;
  if (saved_events.size() != 2 ||
      saved_events[0].GetString("type") != "response.created" ||
      saved_events[1].GetString("type") != "response.queued")
    return Error(503, "response_state_invalid",
                 "Queued events are inconsistent");
  const auto* changes = snapshot.Find("input_transformations");
  for (const auto& event : saved_events) {
    const auto* resource = event.Find("response");
    const auto* reasoning = resource ? resource->Find("reasoning") : nullptr;
    if (!resource || resource->GetString("id") != id ||
        resource->GetString("status") != "queued" || !reasoning ||
        reasoning->GetString("effort") != frozen_effort->str)
      return Error(503, "response_state_invalid",
                   "Queued event identity or reasoning changed");
    const auto* recorded = resource->Find("input_transformations");
    if (!SameTransformations(changes, recorded))
      return Error(503, "response_state_invalid",
                   "Queued event input transformations changed");
    const auto* limit = resource->Find("max_output_tokens");
    if (!limit || !IsInputInteger(*limit) ||
        limit->number != frozen_limit->number)
      return Error(503, "response_state_invalid",
                   "Queued event output limit changed");
  }
  // Preserve the accepted effective default without rewriting the original
  // persisted request or events. Every subsequent internal step uses it too.
  auto effective_request = plan_.request;
  auto effective_reasoning =
      original_reasoning && original_reasoning->IsObject() ? *original_reasoning
                                                           : Object();
  Set(&effective_reasoning, "effort", *frozen_effort);
  Set(&effective_request, "reasoning", std::move(effective_reasoning));
  Set(&effective_request, "max_output_tokens", *frozen_limit);
  const auto* prior_safety = plan_.request.Find("safety_identifier");
  const bool legacy_safety = !ValidateSafetyIdentifier(plan_.request);
  if (legacy_safety) {
    // The previous public limit was 4096 characters. Keep accepted work only
    // when the request and every frozen output agree; new requests use 128.
    if (!prior_safety || !prior_safety->IsString() ||
        std::count_if(prior_safety->str.begin(), prior_safety->str.end(),
                      [](unsigned char c) { return (c & 0xc0) != 0x80; }) >
            4096 ||
        snapshot.GetString("safety_identifier") != prior_safety->str ||
        std::any_of(
            saved_events.begin(), saved_events.end(), [&](const Json& event) {
              return event.Find("response")->GetString("safety_identifier") !=
                     prior_safety->str;
            }))
      return Error(503, "response_state_invalid",
                   "Queued attribution differs from its accepted snapshot");
    std::erase_if(effective_request.object, [](const auto& entry) {
      return entry.first == "safety_identifier";
    });
  }
  ChatPlanError error;
  auto selected_config = config;
  selected_config.responses_multi_agent = plan_.multi_agent_beta;
  auto status = ParseResponsesEnvelope(effective_request, selected_config,
                                       &envelope_, &error);
  if (!status) return Error(error.http_status, error.code, status.message());
  if (legacy_safety) {
    Set(&envelope_.request, "safety_identifier", *prior_safety);
    Set(&envelope_.options, "safety_identifier", *prior_safety);
  }
  if (!plan_.chatkit_thread_id.empty() &&
      plan_.chatkit_mcp_session_id.empty()) {
    const auto* tools = envelope_.request.GetArray("tools");
    if (tools && std::ranges::any_of(tools->array, [](const Json& tool) {
          const auto type = tool.GetString("type");
          return type == "mcp" || type == "programmatic_tool_calling";
        }))
      return Error(503, "chatkit_binding_invalid",
                   "Queued ChatKit tool work requires its admitting session");
  }
  // Queued work may resume only with the original actual treatment. A new
  // grant/default/policy must not silently alter previously accepted work.
  for (const auto* key : {"access_programs", "q4t_access_program"}) {
    const auto* prior = snapshot.Find(key);
    const auto* current = envelope_.options.Find(key);
    if (OutputJson(prior ? *prior : Json()) !=
        OutputJson(current ? *current : Json()))
      return Error(409, "response_access_program_changed",
                   "Queued response access program policy changed");
  }
  require_frozen_inputs_ = true;
  auto result = RestoreAgentSession();
  if (result.ok()) result = RequiredExecutors(true);
  if (result.ok())
    result = PlanGeneration(config, snapshot.GetInt("created_at"));
  if (!result.ok()) return result;
  // Legacy queues omitted this field from both events and the snapshot.
  // Keep their original projection. Never trust a supplied list of item IDs.
  if (changes) {
    const auto* actual = output_.Snapshot().Find("input_transformations");
    if (!SameTransformations(actual, changes)) {
      prepared_ = false;
      return Error(503, "response_state_invalid",
                   "Queued input transformations disagree with history");
    }
  }
  for (const auto& event : saved_events) {
    status = Capture("event: " + event.GetString("type") +
                         "\r\ndata: " + OutputJson(event) + "\r\n\r\n",
                     &events_, &event_bytes_);
    if (!status) return OutputError(status);
  }
  status = output_.RestoreQueued(snapshot, events_.array.size());
  if (!status) return OutputError(status);
  if (plan_.accepted_sheet_steps) actual_usage_ = plan_.accepted_sheet_usage;
  plan_.execution_owner = CurrentResponseOwner();
  checkpoint_bytes_ = event_bytes_;
  checkpoint_time_ = std::chrono::steady_clock::now();
  begun_ = true;
  return {};
}

Status ResponsesExecution::Capture(std::string_view wire, Json* events,
                                   size_t* bytes) const {
  if (!plan_.store || wire.empty()) return {};
  // Retain actual event objects, never reconstructed snapshots. Both the
  // journal and the final object are additionally bounded by store quotas.
  constexpr size_t limit = 16 * 1024 * 1024;
  if (wire.size() > limit || *bytes > limit - wire.size())
    return Status::Fail("Responses event journal capacity exhausted");
  const size_t appended_bytes = wire.size();
  Json added = Array();
  while (!wire.empty()) {
    const auto line = wire.find("\r\n");
    const auto end = wire.find("\r\n\r\n");
    if (!wire.starts_with("event: ") || line == wire.npos || end == wire.npos ||
        end <= line + 8 || wire.substr(line + 2, 6) != "data: ")
      return Status::Fail("Invalid native Responses event framing");
    const auto type = wire.substr(7, line - 7);
    Json value;
    auto status =
        io::ParseJson(std::string(wire.substr(line + 8, end - line - 8)),
                      &value, true, kSchemaJsonLimits);
    if (!status || value.GetString("type") != type ||
        value.GetInt("sequence_number", -1) !=
            static_cast<int64_t>(events->array.size() + added.array.size()))
      return Status::Fail("Invalid native Responses event sequence");
    // Store one canonical journal regardless of the subscriber that created it.
    if (value.Has("response"))
      SetResponseCacheRetentionSpelling(Field(value, "response"), false);
    added.array.push_back(std::move(value));
    wire.remove_prefix(end + 4);
  }
  events->array.insert(events->array.end(),
                       std::make_move_iterator(added.array.begin()),
                       std::make_move_iterator(added.array.end()));
  *bytes += appended_bytes;
  return {};
}

ObjectReply ResponsesExecution::Begin(std::string* wire) {
  wire->clear();
  if (batch_replay_ && envelope_.background && !plan_.batch_parent)
    return Error(500, "batch_execution_owner_invalid",
                 "Missing original Batch response owner");
  if (!prepared_ || begun_ || commit_unknown_)
    return Error(500, "response_state_invalid", "Invalid response begin");
  if (!plan_.chatkit_mcp_session_id.empty() && !plan_.chatkit_thread_write)
    return Error(500, "chatkit_binding_invalid",
                 "Missing ChatKit thread handoff");
  auto persisted = PersistPreparedInputs();
  if (!persisted.ok()) return persisted;
  auto candidate = output_;
  auto events = events_;
  size_t bytes = event_bytes_;
  std::string start;
  auto status = candidate.Start(&start);
  if (status && !envelope_.background) {
    std::string catalogs;
    status = BeginMcpCatalogs(&candidate, &catalogs);
    start += catalogs;
  }
  if (status) status = Capture(start, &events, &bytes);
  if (!status) return OutputError(status);
  if ((plan_.store || mcp_state_) && require_cleanup_ && !cleanup_)
    return Error(503, "response_reconciliation_unavailable",
                 "Response lifecycle owner unavailable");
  if (!envelope_.background && (plan_.store || mcp_state_) && cleanup_ &&
      !cleanup_ticket_) {
    const auto reserved =
        cleanup_->Reserve(plan_.scope, plan_.id, &cleanup_ticket_);
    if (!reserved.ok()) return reserved;
  }
  // An exception after submitting the mutation is also uncertain. A missing
  // begun_ flag alone cannot prove that no durable record was written.
  durable_begin_attempted_ = plan_.store;
  auto reply = BindMutationResult(
      state_.Begin(candidate.Snapshot(), events, access_, &plan_));
  if (!reply.ok()) {
    if (reply.commit_unknown && files_) files_->RetainUncertainHolds();
    if (!reply.commit_unknown) durable_begin_attempted_ = false;
    return reply;
  }
  output_ = std::move(candidate);
  events_ = std::move(events);
  event_bytes_ = checkpoint_bytes_ = bytes;
  checkpoint_time_ = std::chrono::steady_clock::now();
  begun_ = true;
  ReleasePreparedInputs();
  *wire = std::move(start);
  return {};
}

ObjectReply ResponsesExecution::Checkpoint() {
  if (!begun_ || plan_.finished || commit_unknown_)
    return Error(500, "response_state_invalid", "Invalid response checkpoint");
  if (moderation_safe_) return {};  // Private draft is not a public checkpoint.
  auto reply = BindMutationResult(
      state_.Checkpoint(output_.Snapshot(), events_, access_, &plan_));
  if (reply.ok()) {
    checkpoint_time_ = std::chrono::steady_clock::now();
    checkpoint_bytes_ = event_bytes_;
  }
  return reply;
}

ObjectReply ResponsesExecution::CheckParentCancellation(bool* cancelled) {
  if (!cancelled)
    return Error(500, "batch_response_binding_invalid",
                 "Missing parent output");
  *cancelled = false;
  if (!plan_.eval_run_id.empty()) {
    ObjectRequest parent;
    parent.scope = access_.scope;
    parent.kind = ObjectKind::kEvalRun;
    parent.id = plan_.eval_run_id;
    auto stored = objects_.Execute(parent, access_.deadline, access_.cancelled);
    if (!stored.ok()) return stored;
    const auto* data = stored.value.Find("data");
    const auto* run = data ? data->Find("resource") : nullptr;
    if (!run || data->GetString("pending_response") != Id())
      return Error(503, "eval_sampling_invalid", "Invalid evaluation parent");
    *cancelled = data->GetBool("deleting") ||
                 run->GetString("status") != "in_progress";
    return {};
  }
  if (!plan_.agent_session_id.empty()) {
    auto row = agent_detail::ReadRow(objects_, plan_.agent_session_id, access_);
    if (!row.ok()) return row;
    const auto* data = row.value.Find("data");
    const auto* turns = data ? data->GetArray("turns") : nullptr;
    if (!turns || turns->array.empty() ||
        turns->array.back().GetString("response_id") != plan_.id)
      return Error(503, "agent_session_record_invalid", "Invalid active session step");
    *cancelled = turns->array.back().GetInt("cancel_requested_at") > 0;
    return {};
  }
  if (!plan_.batch_parent) return {};
  return CheckBatchResponseParent(objects_, *plan_.batch_parent, access_,
                                  cancelled);
}

bool ResponsesExecution::AdmitAssistantPrompt(uint64_t consumed,
                                              uint64_t next) {
  if (!assistant_prompt_remaining_) return true;
  const auto limit = *assistant_prompt_remaining_;
  if (consumed <= limit && next <= limit - consumed) return true;
  plan_.assistant_prompt_exhausted = true;
  return false;
}

ObjectReply ResponsesExecution::StartRunning(std::string* wire) {
  wire->clear();
  if (!begun_ || plan_.finished || commit_unknown_)
    return Error(500, "response_state_invalid", "Invalid response start");
  // A prepared background request can spend minutes behind earlier work.
  if (!generation_.RefreshAgentUtc())
    return Error(503, "response_state_invalid", "Queued UTC guidance changed");
  if (!plan_.assistant_thread_id.empty()) {
    auto budget = assistant_detail::LoadRunPromptBudget(
        objects_, access_, plan_, &assistant_prompt_remaining_);
    if (!budget.ok()) return budget;
  }
  auto candidate = output_;
  auto events = events_;
  size_t bytes = event_bytes_;
  std::string start;
  auto status = candidate.StartRunning(&start);
  if (status) {
    std::string catalogs;
    status = BeginMcpCatalogs(&candidate, &catalogs);
    start += catalogs;
  }
  if (status) status = Capture(start, &events, &bytes);
  if (!status) return OutputError(status);
  auto result = BindMutationResult(
      state_.Checkpoint(candidate.Snapshot(), events, access_, &plan_));
  if (!result.ok()) return result;
  output_ = std::move(candidate);
  events_ = std::move(events);
  event_bytes_ = checkpoint_bytes_ = bytes;
  checkpoint_time_ = std::chrono::steady_clock::now();
  *wire = std::move(start);
  return {};
}

ObjectReply ResponsesExecution::Cancel(bool server_shutdown,
                                      DeferredResponseCancel* deferred) {
  if (deferred) *deferred = {};
  if (plan_.finished) return {};
  if (!begun_ || commit_unknown_)
    return Error(409, "response_state_invalid", "Response cannot be cancelled");
  StateAccess cleanup{
      access_.scope,
      std::chrono::steady_clock::now() + std::chrono::milliseconds(2000),
      {}};
  auto closed = BindMutationResult(CloseMcpExecution(cleanup));
  if (!closed.ok() || closed.commit_unknown) return closed;
  DiscardUnreviewedOutput();
  auto candidate = output_;
  auto status = ApplyActualUsage(&candidate);
  if (status) status = candidate.Cancel();
  if (!status) return OutputError(status);
  plan_.eval_shutdown = server_shutdown && !plan_.eval_run_id.empty();
  auto result = BindMutationResult(
      state_.Finish(candidate.Snapshot(), events_, cleanup, &plan_));
  if (!result.commit_unknown && (result.code == "object_too_large" ||
                                 result.code == "object_quota_exceeded"))
    result = BindMutationResult(
        state_.FailWithinReservation(candidate.Snapshot(), cleanup, &plan_));
  // Both the previous-payload read and the write workspace checks precede
  // dispatch of the parent mutation. Never retry an unknown commit.
  if (deferred && !result.commit_unknown &&
      (result.code == "object_write_memory_exhausted" ||
       result.code == "object_reply_memory_exhausted")) {
    deferred->usage = actual_usage_;
    if (!actual_usage_ && output_.Snapshot().GetString("status") == "queued")
      deferred->usage = ActualUsage{};
    deferred->eval_shutdown = plan_.eval_shutdown;
    deferred->revision = plan_.response_revision;
    // The owner has drained. Seal only the committed checkpoint, even if
    // the parent cannot afford to read it back. If this receipt is lost,
    // the existing reconciler will read the actual revision before acting.
    auto receipt = BindMutationResult(objects_.CancelResponseCheckpoint(
        plan_.scope, plan_.id, *deferred, cleanup.deadline));
    if (receipt.ok()) {
      ++plan_.response_revision;
      plan_.finished = true;
    }
    return receipt;
  }
  if (result.ok()) output_ = std::move(candidate);
  return result;
}

Status ResponsesExecution::Append(const ResponseDelta& delta,
                                  std::string_view probabilities,
                                  std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_) {
    wire->clear();
    return Status::Fail("Response cannot accept execution output");
  }
  bool handled = false;
  auto status = AppendAgent(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendWorkspaceCall(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendWebSearch(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendFileSearch(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendToolSearch(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendProgram(delta, &handled, wire);
  if (!status || handled) return status;
  status = AppendMcp(delta, &handled, wire);
  if (!status || handled) return status;
  return RecordOutput(output_.Append(delta, probabilities, wire), wire);
}

Status ResponsesExecution::CiteFileSearchSources(std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_) {
    wire->clear();
    return Status::Fail("Response cannot accept file citations");
  }
  return RecordOutput(output_.CiteFileSearchSources(wire), wire);
}

Status ResponsesExecution::AppendSummary(std::string_view text,
                                         std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_) {
    wire->clear();
    return Status::Fail("Response cannot accept summary output");
  }
  return RecordOutput(output_.AppendSummary(text, wire), wire);
}

Status ResponsesExecution::AppendAudio(std::string_view pcm,
                                       std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_ || moderation_safe_ ||
      !envelope_.audio.enabled)
    return Status::Fail("Response cannot accept speech output");
  return RecordOutput(output_.AppendAudio(pcm, wire), wire);
}

Status ResponsesExecution::CompleteAudio(std::string_view transcript,
                                         const SpeechEncodingReceipt& receipt,
                                         std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_ || moderation_safe_ ||
      !envelope_.audio.enabled)
    return Status::Fail("Response cannot complete speech output");
  return RecordOutput(output_.CompleteAudio(transcript, receipt, wire), wire);
}

Status ResponsesExecution::RecordOutput(Status status, std::string* wire,
                                        bool checkpoint) {
  if (!status) {
    if (moderation_safe_) wire->clear();
    return status;
  }
  status = Capture(*wire, &events_, &event_bytes_);
  if (!status) {
    if (!moderation_safe_) failure_prefix_ = std::move(*wire);
    wire->clear();
    return status;
  }
  if (moderation_safe_) {
    if (wire->size() >
        ResponsesOutput::kStorageLimit - moderation_wire_.size()) {
      wire->clear();
      return Status::Fail("Moderation output hold capacity exhausted");
    }
    moderation_wire_ += *wire;
    wire->clear();
    return {};
  }
  if (status && plan_.store &&
      ((checkpoint && event_bytes_ != checkpoint_bytes_) ||
       event_bytes_ - checkpoint_bytes_ >= 64 * 1024 ||
       std::chrono::steady_clock::now() - checkpoint_time_ >=
           std::chrono::milliseconds(500))) {
    auto saved = Checkpoint();
    if (!saved.ok()) {
      failure_prefix_ = std::move(*wire);
      wire->clear();
      ObserveError(this, saved.http_status, saved.message, saved.code);
      return Status::Fail(saved.message);
    }
  }
  return status;
}

ObjectReply ResponsesExecution::Finish(bool incomplete, size_t completed_calls,
                                       const ResponsesUsage& usage,
                                       int64_t completed_at, std::string* wire,
                                       bool content_filtered) {
  wire->clear();
  if (!begun_ || !generation_ready_ || plan_.finished || commit_unknown_)
    return Error(500, "response_state_invalid", "Invalid response finish");
  if (moderation_safe_)
    return Error(409, "moderation_review_pending",
                 "Unreviewed output cannot finish");
  // Work on a candidate: a failed transaction must not consume a success
  // sequence number or make the live renderer think it already completed.
  auto candidate = output_;
  auto events = events_;
  size_t bytes = event_bytes_;
  std::string terminal;
  ObjectReply encryption;
  ResponsesReasoningSeal seal;
  if (envelope_.encrypted_reasoning)
    seal = [&](size_t index, std::string* opaque) {
      encryption =
          SealResponsesReasoning(cipher_, generation_history_,
                                 *candidate.Snapshot().GetArray("output"),
                                 index, cipher_config_, access_, opaque);
      return encryption.ok() ? Status() : Status::Fail(encryption.message);
    };
  auto total = usage;
  if (plan_.accepted_sheet_steps) {
    const auto& prior = plan_.accepted_sheet_usage;
    if (usage.input_tokens < 0 || usage.output_tokens < 0 ||
        usage.input_tokens > INT64_MAX - static_cast<int64_t>(prior.input) ||
        usage.output_tokens > INT64_MAX - static_cast<int64_t>(prior.output))
      return Error(500, "response_state_invalid", "Invalid response usage");
    total.input_tokens += prior.input;
    total.output_tokens += prior.output;
  }
  auto status = candidate.Finish(
      incomplete, completed_calls, total, completed_at, &terminal, seal,
      content_filtered, plan_.assistant_prompt_exhausted);
  if (!encryption.ok()) return encryption;
  if (status) status = Capture(terminal, &events, &bytes);
  if (!status) return OutputError(status);
  // Cancellation and success have one monotonic decision point. A cancel that
  // wins may not be overwritten by a later durable completed response.
  if (background_control_ && !background_control_->Finish())
    return Error(409, "response_cancelled",
                 "Background response was cancelled");
  auto result = BindMutationResult(
      state_.Finish(candidate.Snapshot(), events, access_, &plan_));
  if (!result.ok()) return result;
  output_ = std::move(candidate);
  events_ = std::move(events);
  event_bytes_ = bytes;
  ReleasePreparedInputs();
  *wire = std::move(terminal);
  return {};
}

void ResponsesExecution::ObserveUsage(
    void* owner, const std::optional<ActualUsage>& usage) noexcept {
  auto& run = *static_cast<ResponsesExecution*>(owner);
  run.actual_usage_ = usage && ValidActualUsage(*usage) ? usage : std::nullopt;
}

Status ResponsesExecution::ApplyActualUsage(ResponsesOutput* output) const {
  if (output->Terminal()) return {};
  if (!actual_usage_) {
    // A still-queued original owner has not invoked any model step.
    if (output->Snapshot().GetString("status") == "queued")
      return output->SetUsage({});
    return {};
  }
  const auto& usage = *actual_usage_;
  return output->SetUsage({static_cast<int64_t>(usage.input),
                           static_cast<int64_t>(usage.cached),
                           static_cast<int64_t>(usage.output),
                           static_cast<int64_t>(usage.reasoning),
                           static_cast<int64_t>(usage.cache_write)});
}

ObjectReply ResponsesExecution::RecordedFailure() const {
  if (commit_unknown_) {
    auto failure = Error(failure_status_ ? failure_status_ : 503,
                         failure_status_ ? failure_code_.data()
                                         : "object_commit_unknown",
                         "Response storage did not confirm the write", true);
    failure.value = Object({{"response_id", String(Id())}});
    return failure;
  }
  if (!failure_status_) return {};
  return Error(failure_status_, failure_code_.data(),
               detail::NormalizeUtf8(failure_message_.data()));
}

void ResponsesExecution::ObserveError(void* owner, int status,
                                      std::string_view message,
                                      std::string_view code) noexcept {
  auto& run = *static_cast<ResponsesExecution*>(owner);
  if (run.failure_status_) return;
  run.failure_status_ = status;
  const auto save = [](auto& destination, std::string_view source) {
    const auto size = std::min(destination.size() - 1, source.size());
    std::memcpy(destination.data(), source.data(), size);
    destination[size] = '\0';
  };
  save(run.failure_code_, code.empty() ? "response_execution_failed" : code);
  save(run.failure_message_, message);
}

std::string ResponsesExecution::RenderStreamError(void* owner, int status,
                                                  const std::string& message,
                                                  std::string_view code,
                                                  std::string_view param) {
  auto& run = *static_cast<ResponsesExecution*>(owner);
  ObserveError(owner, status, message, code);
  run.DiscardUnreviewedOutput();
  std::string prefix = std::move(run.failure_prefix_);
  run.failure_prefix_.clear();
  if (run.commit_unknown_) {
    // The durable decision is unknown; do not falsely advertise failed when
    // retrieval might find a completed transaction.
    const auto event = Object({{"type", String("error")},
                               {"sequence_number", Number((*run.Sequence())++)},
                               {"code", String("object_commit_unknown")},
                               {"message", String(message)},
                               {"param", Json()}});
    prefix += "event: error\r\ndata: " + OutputJson(event) + "\r\n\r\n";
    return run.PublicWire(prefix);
  }
  // The error observer refreshed committed counters before invoking this
  // renderer, so JSON retrieval and response.failed share the same usage.
  (void)run.ApplyActualUsage(&run.output_);
  auto wire = ResponsesOutput::RenderStreamError(&run.output_, status, message,
                                                 code, param);
  // A failed response can still be retrieved when its event journal exceeded
  // its resource budget; no invented events are substituted for the originals.
  if (!run.Capture(wire, &run.events_, &run.event_bytes_))
    run.events_ = Array();
  prefix += wire;
  return run.PublicWire(prefix);
}

ObjectReply ResponsesExecution::CloseUnfinished() {
  ScopeExit release_cleanup([&] {
    DiscardUnreviewedOutput();
    if (cleanup_ticket_) {
      // A terminal parent does not prove that preparations of historical MCP
      // calls closed. Keep their tracked cleanup responsibility until the
      // reconciler confirms each invocation/resource under this exact owner.
      cleanup_->Close(
          cleanup_ticket_,
          !mcp_state_ && (plan_.finished || !durable_begin_attempted_));
      cleanup_ticket_ = 0;
    }
  });
  if (!begun_ || plan_.finished) return {};
  StateAccess cleanup{
      access_.scope,
      std::chrono::steady_clock::now() + std::chrono::milliseconds(2000),
      {}};
  // A lost parent/child commit receipt is no permission to replay. Cleanup
  // first reads actual child state and closes only this drained invocation.
  auto closed = BindMutationResult(CloseMcpExecution(cleanup));
  if (!closed.ok() || closed.commit_unknown) return closed;
  DiscardUnreviewedOutput();
  if (commit_unknown_) return {};
  if (!output_.Terminal()) {
    auto usage_status = ApplyActualUsage(&output_);
    if (!usage_status) return OutputError(usage_status);
    const auto code = failure_status_ ? failure_code_.data()
                                      : "response_execution_interrupted";
    const auto message = failure_status_
                             ? detail::NormalizeUtf8(failure_message_.data())
                             : "Response execution ended before completion";
    std::string wire;
    auto status = output_.Fail(code, message, &wire);
    if (!status) return OutputError(status);
    if (!Capture(wire, &events_, &event_bytes_)) events_ = Array();
  }
  auto saved = BindMutationResult(
      state_.Finish(output_.Snapshot(), events_, cleanup, &plan_));
  if (!saved.commit_unknown && (saved.code == "object_too_large" ||
                                saved.code == "object_quota_exceeded"))
    return BindMutationResult(
        state_.FailWithinReservation(output_.Snapshot(), cleanup, &plan_));
  return saved;
}

}  // namespace q4t::server
