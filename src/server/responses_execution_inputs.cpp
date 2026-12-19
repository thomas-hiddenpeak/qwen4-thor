#include "q4t/server/responses_execution.h"

#include "object_protocol.h"
#include "container_tool_credentials.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_owner.h"
#include "q4t/server/tool_result_contracts.h"

namespace q4t::server {
namespace {
using namespace object_detail;
ObjectReply Invalid() {
  return Error(503, "response_prepared_inputs_invalid",
               "Private queued response inputs are inconsistent");
}
bool Same(const Json& left, const Json& right) {
  std::string a, b;
  return InputValueIdentity(left, &a) && InputValueIdentity(right, &b) && a == b;
}
}  // namespace

bool ResponsesExecution::BindPromptOrigin(const Json& original,
                                          const Json& expanded) {
  const auto* input = original.Find("input");
  const auto* items = expanded.GetArray("input");
  const bool scalar = input && input->IsString();
  const size_t count =
      input && input->IsArray() ? input->array.size() : size_t(scalar);
  if (!items || items->array.size() < count) return false;
  prompt_scalar_ = scalar;
  prompt_prefix_ = items->array.size() - count;
  return true;
}

ObjectReply ResponsesExecution::FreezeInputs(Json* inputs) {
  return FreezeInputsImpl(inputs, nullptr);
}

ObjectReply ResponsesExecution::FreezeInputsImpl(Json* inputs,
                                                 const Json* batch_row) {
  const bool pending = batch_row && PendingProgramReplay() && !prepared_ &&
                       files_ && files_->PendingSheets();
  if (!inputs || (!prepared_ && !pending) || begun_ || commit_unknown_ ||
      plan_.finished || standalone_compaction_ || batch_replay_)
    return Invalid();
  if (access_.cancelled && access_.cancelled())
    return Error(499, "request_cancelled", "Input freezing cancelled");
  if (std::chrono::steady_clock::now() >= access_.deadline)
    return Error(408, "request_deadline_exceeded", "Input freezing expired");
  // Queue inputs must survive even with public store=false. No model step,
  // Response record or event is published here; pending sheets stay pending.
  // Pending entries contain only decoded, inline row data. Never persist
  // them as completed snapshots or publish an unverified Response.
  if (files_ && !pending) {
    auto reply = files_->Persist(
        {access_.scope, access_.deadline, access_.cancelled});
    if (!reply.ok()) {
      if (reply.commit_unknown) {
        commit_unknown_ = true;
        files_->RetainUncertainHolds();
      }
      return reply;
    }
    plan_.input_snapshots = files_->Bindings();
  }
  *inputs =
      Object({{"format", String("q4t.responses_prepared.v1")},
              {"id", String(plan_.id)},
              {"scope", String(plan_.scope)},
              {"store", Boolean(plan_.store)},
              {"ephemeral", Boolean(plan_.ephemeral)},
              {"history", plan_.history},
              {"own_input", plan_.own_input},
              {"input_snapshots", plan_.input_snapshots},
              {"tool_contracts", plan_.tool_contracts},
              {"web_content", plan_.web_content},
              {"mcp_catalogs", plan_.mcp_catalogs},
              {"mcp_credential_source_sha256",
               String(mcp_credential_source_sha256_)},
              {"request", plan_.request},
              {"options", envelope_.options},
              {"conversation_id", String(plan_.conversation_id)},
              {"conversation_revision", Number(plan_.conversation_revision)},
              {"conversation", plan_.conversation}});
  if (pending) {
    std::string source;
    if (!InputValueIdentity(*batch_row, &source))
      return Error(413, "batch_prepared_input_capacity",
                   "Batch row exceeds identity limits");
    Set(inputs, "format", String("q4t.responses_program_replay.v1"));
    Set(inputs, "batch_row_sha256", String(source));
    Json sources;
    auto frozen = files_->FreezeBatchSources(
        generation_history_, plan_.input_snapshots,
        {access_.scope, access_.deadline, access_.cancelled}, source, &sources);
    if (!frozen.ok()) {
      if (frozen.commit_unknown) {
        commit_unknown_ = true;
        files_->RetainUncertainHolds();
      }
      return ProjectInputError(std::move(frozen), generation_history_);
    }
    if (!sources.array.empty())
      Set(inputs, "batch_sources", std::move(sources));
  }
  if (plan_.multi_agent_beta) Set(inputs, "multi_agent_beta", Boolean(true));
  if (!plan_.shell_authority.empty())
    Set(inputs, "shell_authority", String(plan_.shell_authority));
  return {};
}

void ResponsesExecution::InputsPublished(bool uncertain) noexcept {
  if (!files_) return;
  if (uncertain) {
    files_->RetainUncertainHolds();
    return;
  }
  try {
    files_->Release(
        {access_.scope,
         std::chrono::steady_clock::now() + std::chrono::milliseconds(250),
         {}});
  } catch (...) {
    // Parent publication has already retained the immutable dependencies.
  }
}

ObjectReply ResponsesExecution::RestoreInputs(
    const Json& inputs, const ChatPlanConfig& config, StateAccess access,
    int64_t created, const BatchResponseLink* batch_parent,
    const Json* credential_source) {
  const auto format = inputs.GetString("format");
  const bool pending = format == "q4t.responses_program_replay.v1";
  if (prepared_ || begun_ || files_ || standalone_compaction_ || created <= 0 ||
      (!pending && format != "q4t.responses_prepared.v1") ||
      inputs.GetString("scope") != access.scope || access.scope.empty())
    return Invalid();
  if (pending) {
    std::string source;
    if (!credential_source ||
        !InputValueIdentity(*credential_source, &source) ||
        source != inputs.GetString("batch_row_sha256"))
      return Invalid();
  }
  const auto* request = inputs.Find("request");
  const auto* options = inputs.Find("options");
  const auto* history = inputs.GetArray("history");
  const auto* own = inputs.GetArray("own_input");
  const auto* store = inputs.Find("store");
  const auto* ephemeral = inputs.Find("ephemeral");
  const auto* bindings = inputs.Find("input_snapshots");
  const auto* revision = inputs.Find("conversation_revision");
  const auto* conversation = inputs.Find("conversation");
  const auto id = inputs.GetString("id");
  if (!request || !request->IsObject() || !options || !options->IsObject() ||
      !history || !own || history->array.size() > 4096 ||
      own->array.size() > history->array.size() || !store || !store->IsBool() ||
      !ephemeral || !ephemeral->IsBool() || !bindings ||
      !revision || !IsInputInteger(*revision) || revision->AsInt() < 0 ||
      !conversation || !id.starts_with("resp_") || !ValidId(id))
    return Invalid();
  access_ = std::move(access);
  if (access_.cancelled && access_.cancelled())
    return Error(499, "request_cancelled", "Queued input restoration cancelled");
  if (std::chrono::steady_clock::now() >= access_.deadline)
    return Error(408, "request_deadline_exceeded", "Queued inputs expired");
  ChatPlanError error;
  auto selected_config = config;
  selected_config.responses_multi_agent = false;
  if (const auto* selected = inputs.Find("multi_agent_beta")) {
    if (!selected->IsBool()) return Invalid();
    selected_config.responses_multi_agent = selected->boolean;
  }
  auto public_request = *request;
  RemoveContainerToolSecrets(public_request);
  auto status = ParseResponsesEnvelope(public_request, selected_config,
                                       &envelope_, &error);
  if (!status) {
    auto reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return reply;
  }
  if (store->boolean != (envelope_.store || envelope_.background) ||
      ephemeral->boolean != (envelope_.background && !envelope_.store) ||
      inputs.GetString("conversation_id") != envelope_.conversation_id)
    return Invalid();
  const auto prefix = history->array.size() - own->array.size();
  for (size_t i = 0; i < own->array.size(); ++i)
    if (!Same(own->array[i], history->array[prefix + i])) return Invalid();
  if (envelope_.conversation_id.empty()) {
    if (revision->AsInt() != 0 || !conversation->IsNull()) return Invalid();
  } else {
    const auto* items = conversation->GetArray("items");
    if (revision->AsInt() <= 0 || !items || items->array.size() != prefix)
      return Invalid();
    for (size_t i = 0; i < prefix; ++i)
      if (!Same(items->array[i], history->array[i])) return Invalid();
  }
  if (batch_parent) {
    bool cancelled = false;
    if (!envelope_.background || batch_parent->response_id != id)
      return Invalid();
    auto parent =
        CheckBatchResponseParent(objects_, *batch_parent, access_, &cancelled);
    if (!parent.ok()) return parent;
    if (cancelled)
      return Error(499, "batch_cancelled",
                   "Original Batch no longer accepts work");
    plan_.batch_parent = *batch_parent;
  }
  plan_.id = id;
  plan_.scope = access_.scope;
  plan_.store = store->boolean;
  plan_.ephemeral = ephemeral->boolean;
  plan_.shell_authority = inputs.GetString("shell_authority");
  plan_.request = std::move(public_request);
  // The private Batch row and its already expanded request determine the
  // original positions. Never resolve the template a second time.
  if (const auto* prompt = plan_.request.Find("prompt");
      pending && prompt && !prompt->IsNull() &&
      !BindPromptOrigin(*credential_source, plan_.request))
    return Invalid();
  plan_.multi_agent_beta = envelope_.multi_agent_beta;
  if (const auto* catalogs = inputs.Find("mcp_catalogs"))
    plan_.mcp_catalogs = *catalogs;
  plan_.history = *history;
  plan_.own_input = *own;
  RemoveContainerHistorySecrets(plan_.history);
  RemoveContainerHistorySecrets(plan_.own_input);
  if (const auto* content = inputs.Find("web_content")) {
    auto restored = MergeWebContexts(*content, plan_.history,
                                    &plan_.web_content);
    if (!restored.ok()) return restored;
  }
  plan_.conversation_id = envelope_.conversation_id;
  plan_.conversation_revision = revision->AsInt();
  plan_.conversation = *conversation;
  if (plan_.conversation.GetArray("items"))
    RemoveContainerHistorySecrets(Field(plan_.conversation, "items"));
  auto reply =
      MergeInputSnapshots(*bindings, plan_.history, &plan_.input_snapshots);
  if (!reply.ok()) return reply;
  if (plan_.store) plan_.execution_owner = CurrentResponseOwner();
  if (const auto* contracts = inputs.Find("tool_contracts")) {
    reply = MergeToolResultContracts(*contracts, plan_.history,
                                     &plan_.tool_contracts);
    if (!reply.ok()) return reply;
  }
  reply = BindToolResultContracts(object_detail::Object(), plan_.history,
                                  &plan_.tool_contracts);
  if (!reply.ok()) return reply;
  require_frozen_inputs_ = true;
  mcp_credential_source_sha256_ =
      inputs.GetString("mcp_credential_source_sha256");
  if (credential_source) {
    // The Batch adapter has authenticated the original immutable File row.
    // Bind it again to this preparation before accepting request-local keys.
    // A direct/background restart has no such source and cannot recover keys.
    auto source = *credential_source;
    std::vector<ResponsesMcpDefinition> credentials;
    status = CaptureResponsesMcpCredentials(&source, &credentials, &error);
    if (!status) return Invalid();
    if (!credentials.empty()) {
      std::string identity;
      if (mcp_credential_source_sha256_.empty() ||
          !InputValueIdentity(*credential_source, &identity) ||
          identity != mcp_credential_source_sha256_)
        return Error(409, "mcp_credential_source_changed",
                     "MCP credentials require the original prepared request");
      mcp_credentials_ = std::move(credentials);
    }
  }
  // Never resolve a public file or URL again. Bind raw sources separately
  // from prior verified results, only after reconstructing the pending proof.
  batch_replay_ = pending;
  if (pending) plan_.rate_domain = ClientRateDomain::kBatch;
  reply = PlanGeneration(config, created, nullptr, pending);
  if (!reply.ok()) return reply;
  if (pending != PendingProgramReplay()) {
    prepared_ = false;
    replay_.reset();
    return Invalid();
  }
  auto public_options = *options;
  // CaptureMcpCredentials projects the sanitized declarations before
  // history validation. Effective tools are only known after proof.
  if (pending) {
    if (const auto* tools = envelope_.request.Find("tools"))
      Set(&envelope_.options, "tools", *tools);
  }
  RemoveContainerToolSecrets(public_options);
  RemoveContainerToolSecrets(envelope_.options);
  if (!Same(public_options, envelope_.options)) {
    prepared_ = false;
    replay_.reset();
    return Error(409, "response_prepared_policy_changed",
                 "Queued response treatment changed since validation");
  }
  if (pending || inputs.Has("batch_sources")) {
    reply = pending && files_
                ? files_->RestoreBatchSources(inputs, generation_history_)
                : Invalid();
    if (!reply.ok()) {
      prepared_ = false;
      replay_.reset();
      return ProjectInputError(std::move(reply), generation_history_);
    }
  }
  return {};
}
}  // namespace q4t::server
