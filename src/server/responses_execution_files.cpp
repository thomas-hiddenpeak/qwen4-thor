#include "q4t/server/responses_execution.h"

#include "object_protocol.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
using namespace object_detail;
ObjectReply FileState() {
  return Error(500, "response_file_state_invalid",
               "Invalid response file preparation state");
}
ObjectReply Active(const StateAccess& access) {
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "File preparation cancelled");
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded", "File preparation expired");
  return {};
}
}  // namespace

bool ResponsesExecution::TransferBatchSheetRate(ClientRateLease& rate,
                                                const ClientIdentity& client) {
  if (!batch_replay_ || !plan_.batch_parent || !envelope_.background ||
      !plan_.accepted_sheet_steps || !prepared_ || begun_ || commit_unknown_ ||
      plan_.rate_domain != ClientRateDomain::kBatch ||
      plan_.scope != (client.Scoped() ? "client:" + std::string(client.Id())
                                      : "local:anonymous"))
    return false;
  const auto& cost = plan_.accepted_sheet_usage;
  return rate.SettleBatchPreparation(client, cost.input, cost.output);
}

bool ResponsesExecution::BindAcceptedSheetRate(ClientRateLease& rate,
                                               const ClientIdentity& client) {
  if (!plan_.accepted_sheet_steps || accepted_rate_bound_ ||
      !envelope_.background || !begun_ || plan_.finished || commit_unknown_ ||
      rate.domain_ != plan_.rate_domain || !client.Allowed() ||
      plan_.scope != (client.Scoped() ? "client:" + std::string(client.Id())
                                      : "local:anonymous"))
    return false;
  if (plan_.rate_domain == ClientRateDomain::kBatch) {
    // A live transfer keeps its residual reservation. After a process
    // restart the original Batch scheduler re-admits only remaining work.
    if (!plan_.batch_parent || !rate.PrechargedFor(client) ||
        rate.precharge_claimed_ ||
        (batch_replay_ &&
         rate.settled_input_ != plan_.accepted_sheet_usage.input) ||
        (!batch_replay_ && rate.settled_input_))
      return false;
  } else if (rate.attempted_ || rate.settled_input_ || plan_.batch_parent) {
    return false;
  }
  rate.settled_input_ = plan_.accepted_sheet_usage.input;
  rate.precharged_identity_ = client;
  accepted_rate_bound_ = true;
  return true;
}

ObjectReply ResponsesExecution::BuildPreparedGeneration(
    const ChatPlanConfig& config) {
  if (PendingModelPreparation() || generation_ready_) return FileState();
  auto reply = Active(access_);
  if (!reply.ok()) return reply;
  std::vector<RenderedFilePart> parts;
  if (files_) {
    reply = files_->Render(file_history_, &generation_history_, &parts);
    if (!reply.ok()) return reply;
    if (PendingProgramResume()) {
      reply = CheckResponsesProgramHistory(generation_history_);
      if (!reply.ok()) return reply;
    }
    envelope_.prepared_file_media = true;
    // Authorization/order/schema were checked against the original input.
    // Only tool result values are replaced by immutable prepared content.
    // The VM cannot fetch URLs or open files on its own.
    for (auto& program : programs_)
      for (auto& result : Field(program.worker_input, "results").array) {
        const auto& call = program.calls.at(result.GetInt("index"));
        // MCP has no public call_id. Its authenticated native result must not
        // match an unrelated item through two empty call_id strings.
        if (call.GetString("type") != "function_call" &&
            call.GetString("type") != "custom_tool_call")
          continue;
        for (const auto& item : generation_history_.array) {
          if (item.GetString("call_id") != call.GetString("call_id") ||
              !item.Has("output"))
            continue;
          auto value = *item.Find("output");
          if (call.GetString("type") == "function_call" && value.IsString()) {
            Json decoded;
            if (io::ParseJson(value.str, &decoded, true, kSchemaJsonLimits))
              value = std::move(decoded);
          }
          Set(&result, "value", std::move(value));
          break;
        }
      }
  }
  if (mcp_media_) {
    auto used = OtherMcpMediaBudget();
    AddResponsesMediaBudget(mcp_media_->Budget(), &used);
    reply = CheckResponsesMediaBudget(program_file_options_, used);
    if (!reply.ok()) return reply;
  }
  ChatPlanError error;
  auto status = PrepareResponsesGeneration(envelope_, generation_history_,
                                           config, &generation_, &error);
  if (!status) {
    reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return ProjectInputError(std::move(reply), generation_history_, parts);
  }
  generation_.input.public_origins = InputOrigins(generation_history_, parts);
  generation_ready_ = true;
  return {};
}

ObjectReply ResponsesExecution::PersistPreparedInputs() {
  if (!files_ || (!plan_.store && plan_.conversation_id.empty())) return {};
  if (commit_unknown_) return FileState();
  auto reply =
      files_->Persist({access_.scope, access_.deadline, access_.cancelled});
  if (!reply.ok()) {
    if (reply.commit_unknown) {
      commit_unknown_ = true;
      files_->RetainUncertainHolds();
    }
    return reply;
  }
  plan_.input_snapshots = files_->Bindings();
  return {};
}

void ResponsesExecution::ReleasePreparedInputs() noexcept {
  if (!files_ || commit_unknown_ ||
      (!plan_.store && !plan_.finished && !plan_.conversation_id.empty()))
    return;
  try {
    // The durable record now owns its references. Releasing preparation holds
    // is auxiliary cleanup; a failed release expires and cannot fail service.
    files_->Release(
        {access_.scope,
         std::chrono::steady_clock::now() + std::chrono::milliseconds(250),
         {}});
  } catch (...) {
  }
}

ObjectReply ResponsesExecution::NextFileSheet(const ChatPlanConfig& config,
                                              FileSheetStep* step) {
  if ((!prepared_ && !replay_) || !PendingFileSheets() || plan_.finished ||
      commit_unknown_)
    return FileState();
  auto reply = Active(access_);
  if (!reply.ok()) return reply;
  mcp_sheet_issued_ = !(files_ && files_->PendingSheets());
  return mcp_sheet_issued_ ? mcp_media_->NextSheet(config, step)
                           : files_->NextSheet(config, step);
}

ObjectReply ResponsesExecution::PrepareInputSheets(
    const ChatPlanConfig& config,
    const std::function<ObjectReply(FileExpansion&)>& prepare,
    const McpTranscribe& transcribe) {
  if ((!prepared_ && !replay_) || begun_ || plan_.finished || commit_unknown_)
    return FileState();
  auto result = Active(access_);
  if (!result.ok()) return result;
  const auto sheets = [&]() -> ObjectReply {
    if (!prepare)
      return Error(503, "file_preparation_unavailable",
                   "Input count requires native sheet preparation");
    auto completed = prepare(*files_);
    if (!completed.ok() || completed.commit_unknown) return completed;
    if (files_->PendingSheets())
      return Error(503, "file_preparation_incomplete",
                   "Input count preparation did not complete");
    return {};
  };
  while (replay_) {
    result = sheets();
    if (!result.ok() || result.commit_unknown) return result;
    result = PlanProgramHistory(config, *replay_);
    if (!result.ok() || result.commit_unknown) return result;
  }
  if (PendingMcpAudio()) {
    result = PrepareMcpAudio(config, transcribe);
    if (!result.ok() || result.commit_unknown) return result;
  }
  if (files_ && files_->PendingSheets()) {
    result = sheets();
    if (!result.ok() || result.commit_unknown) return result;
  }
  if (mcp_media_) {
    result = mcp_media_->PrepareSheets(prepare);
    if (!result.ok()) return result;
    result = mcp_media_->Persist(*mcp_state_, access_);
    if (!result.ok() || result.commit_unknown)
      return BindMutationResult(std::move(result));
    result = mcp_media_->Render(&envelope_.mcp_content);
    if (!result.ok()) return result;
  }
  return generation_ready_ ? ObjectReply{} : BuildPreparedGeneration(config);
}

ObjectReply ResponsesExecution::CompleteFileSheet(
    const FileSheetStep& step, std::string_view output,
    std::string_view finish_reason, uint64_t input_tokens,
    uint64_t output_tokens, const ChatPlanConfig& config) {
  if ((!prepared_ && !replay_) || !PendingFileSheets() || plan_.finished ||
      commit_unknown_)
    return FileState();
  auto reply = Active(access_);
  if (!reply.ok()) return reply;
  reply = mcp_sheet_issued_
              ? mcp_media_->CompleteSheet(step, output, finish_reason,
                                          input_tokens, output_tokens)
              : files_->CompleteSheet(step, output, finish_reason, input_tokens,
                                      output_tokens);
  if (!reply.ok()) return reply;
  if (replay_ && !files_->PendingSheets()) {
    reply = PlanProgramHistory(config, *replay_);
    if (reply.ok() && prepared_ && envelope_.background) {
      const auto& used = files_->Usage();
      plan_.accepted_sheet_usage =
          ActualUsage{used.model_input_tokens, used.model_output_tokens};
      plan_.accepted_sheet_steps = used.model_steps;
      actual_usage_ = plan_.accepted_sheet_usage;
    }
    return reply;
  }
  if (mcp_media_) {
    auto budget = OtherMcpMediaBudget();
    AddResponsesMediaBudget(mcp_media_->Budget(), &budget);
    reply = CheckResponsesMediaBudget(program_file_options_, budget);
    if (!reply.ok()) return reply;
    reply = mcp_media_->Persist(*mcp_state_, access_);
    if (!reply.ok() || reply.commit_unknown)
      return BindMutationResult(std::move(reply));
    if (!mcp_media_->PendingSheets() && !mcp_media_->PendingAudio()) {
      reply = mcp_media_->Render(&envelope_.mcp_content);
      if (!reply.ok()) return reply;
    }
  }
  if (!PendingModelPreparation() && !generation_ready_) {
    reply = BuildPreparedGeneration(config);
    if (!reply.ok()) return reply;
  }
  if (begun_) {
    reply = PersistPreparedInputs();
    if (reply.ok()) reply = Checkpoint();
    if (!reply.ok()) {
      if (reply.commit_unknown && files_) files_->RetainUncertainHolds();
      return reply;
    }
    ReleasePreparedInputs();
  }
  return {};
}
}  // namespace q4t::server
