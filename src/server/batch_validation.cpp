#include "q4t/server/batch_validation.h"

#include <algorithm>
#include <ctime>

#include "object_protocol.h"
#include "q4t/server/batch_quota.h"
#include "q4t/server/client_policy.h"
#include "q4t/server/request_limits.h"
#include "q4t/server/embeddings_plan.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/responses_owner.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
ObjectReply Invalid() {
  return Error(503, "batch_validation_state_invalid",
               "Original Batch validation checkpoint is inconsistent");
}
}  // namespace

ObjectReply RecountBatchInput(ObjectStore& objects, const BinaryAccess& access,
                              const std::string& id, ChatPlanConfig config,
                              const BatchInputMeter& meter) {
  BatchState batches(objects);
  const auto root = batches.Load(access, id);
  if (!root.ok()) return root;
  const auto& data = *root.value.Find("data");
  const auto* owner = data.Find("owner");
  if (!owner || OutputJson(*owner) != OutputJson(CurrentResponseOwner()))
    return Error(409, "batch_owner_changed",
                 "Original Batch recount belongs to another process");
  if (!meter || data.Has("enqueued_input_tokens") ||
      !data.GetBool("inputs_frozen") || data.GetInt("validated_rows") < 1)
    return Error(409, "batch_budget_conflict", "No legacy input to recount");
  if (data.Find("batch")->GetString("endpoint") == "/v1/embeddings")
    config = EmbeddingPlanningConfig(data.GetString("canonical_model"), config);
  if (config.model != data.GetString("canonical_model"))
    return Error(409, "batch_budget_model_mismatch",
                 "Legacy input requires its original canonical model");
  BatchInputRecount progress;
  if (const auto* value = data.Find("input_recount");
      value && !ParseBatchInputRecount(*value, &progress))
    return Invalid();
  auto checkpoint = batches.Row(access, id, progress.rows);
  if (!checkpoint.ok()) return checkpoint;
  BatchInputRow row;
  auto read = batches.ReadInputRow(access, id, progress.rows, &row);
  if (!read.ok()) return read;
  const auto endpoint = data.Find("batch")->GetString("endpoint");
  Json prepared;
  read = BatchPreparation(objects).Read(access, id, endpoint, row,
                                        checkpoint.value, &prepared);
  if (!read.ok()) return read;
  // Current execution still enforces the current client policy. Recounting
  // accepted work must not discard its input after a policy limit decreases.
  ClientLimits identity;
  if (config.client_limits && config.access_program_policy &&
      endpoint == "/v1/responses") {
    // The principal selects the original treatment. This copy is used only
    // for counting, with the context and protocol ceilings, never admission.
    identity.id = config.client_limits->id;
    identity.max_prompt_tokens = config.max_len;
    identity.max_output_tokens = INT32_MAX;
    identity.max_body_bytes = kChatBodyBytes;
    config.client_limits = &identity;
  } else {
    config.client_limits = nullptr;
  }
  BatchInputBudget budget;
  read = meter(endpoint, row, prepared, config, access, &budget);
  if (!read.ok()) {
    // A revoked grant or changed treatment can prevent reconstructing a
    // legacy prompt. Account the entire context as an inexact bound. The
    // ordinary execution path still has to pass the current policy in full.
    const bool changed = (read.http_status == 409 &&
                          read.code == "response_prepared_policy_changed") ||
                         (read.http_status == 413 &&
                          read.code == "file_input_capacity_exceeded") ||
                         (read.http_status == 403 &&
                          read.code == "access_program_not_enabled") ||
                         (read.http_status == 400 &&
                          (read.code == "invalid_access_program" ||
                           read.code == "unsupported_access_program"));
    if (endpoint != "/v1/responses" || !changed || read.commit_unknown ||
        config.max_len < 1)
      return read;
    budget = {static_cast<uint64_t>(config.max_len), false};
  }
  return batches.RecountInput(access, id, progress.rows, budget);
}

BatchValidation::~BatchValidation() { ReleasePrepared(false); }

void BatchValidation::ReleasePrepared(bool uncertain) noexcept {
  if (!prepared_) return;
  preparation_.Published(access_, &*prepared_, uncertain);
  prepared_.reset();
}
ObjectReply BatchValidation::Fail(ObjectReply reply) {
  ReleasePrepared(reply.commit_unknown);
  result_ = std::move(reply);
  return result_;
}

ObjectReply BatchValidation::Initialize(const Json& data) {
  const auto* batch = data.Find("batch");
  const auto* blob = data.Find("blob");
  if (!batch || !blob || !ParseBinaryManifest(*blob, &source_))
    return Invalid();
  scope_ = access_.scope;
  endpoint_ = batch->GetString("endpoint");
  model_ = data.GetString("canonical_model");
  frozen_rows_ = data.GetInt("validated_rows");
  execution_deadline_at_ = batch->GetInt("expires_at");
  if (frozen_rows_ && model_.empty()) {
    // Old positions without prepared external inputs may restart validation.
    // Frozen records never use this reset path.
    if (data.GetBool("inputs_frozen"))
      return Error(409, "batch_validation_model_missing",
                   "Frozen validation has no original canonical model");
    auto reset = batches_.ResetValidation(access_, id_);
    if (!reset.ok()) return reset;
    frozen_rows_ = 0;
  }
  input_ = std::make_unique<BatchInput>(
      endpoint_, [this](const auto& row, auto* checked) {
        return Check(row, checked);
      },
      [this](auto&& row) { return Stage(std::move(row)); }, BatchInputLimits{},
      [this] {
        return Clock::now() >= access_.deadline ||
               (access_.cancelled && access_.cancelled());
      });
  return {};
}

ObjectReply BatchValidation::Check(const BatchInputRow& row,
                                    BatchRowCheck* checked) {
  if (endpoint_ == "/v1/embeddings") {
    EmbeddingsRequestPlan plan;
    ChatPlanError error;
    const auto status = PlanEmbeddingsRequest(row.body, config_, &plan, &error);
    if (!status) {
      auto reply = Error(error.http_status, error.code, status.message());
      reply.value = Object({{"param", String(error.param)}});
      return reply;
    }
    // Replayed frozen validation rows still count toward the standard total
    // embedding-input bound; a restart must not reset this counter to zero.
    checked->embedding_inputs = plan.inputs.size();
  }
  if (row.line <= frozen_rows_) {
    auto checkpoint = batches_.Row(access_, id_, row.line - 1);
    if (!checkpoint.ok()) return checkpoint;
    if (checkpoint.value.GetInt("line") != static_cast<int64_t>(row.line) ||
        checkpoint.value.GetInt("offset") != static_cast<int64_t>(row.offset) ||
        checkpoint.value.GetInt("wire_bytes") !=
            static_cast<int64_t>(row.wire_bytes) ||
        checkpoint.value.GetString("custom_id_sha256") != Digest(row.custom_id))
      return Invalid();
    Json restored;
    auto read = preparation_.Read(access_, id_, endpoint_, row,
                                   checkpoint.value, &restored);
    if (!read.ok()) return read;
    checked->canonical_model = model_;
    return {};
  }
  if (prepared_) return Invalid();
  prepared_.emplace();
  auto result = preparation_.Prepare(access_, id_, endpoint_, row, config_,
                                     &*prepared_, meter_);
  if (result.ok()) checked->canonical_model = prepared_->canonical_model;
  return result;
}

ObjectReply BatchValidation::Stage(BatchInputRow&& row) {
  if (row.line <= frozen_rows_) return {};
  if (!prepared_) return Invalid();
  BatchRowPosition position{row.line,
                            row.offset,
                            row.wire_bytes,
                            Digest(row.custom_id),
                            prepared_->reference,
                            prepared_->binding_sha256,
                            prepared_->inline_input,
                            prepared_->input_budget};
  auto reply = batches_.AppendValidatedRow(access_, id_, position,
                                            prepared_->canonical_model);
  ReleasePrepared(reply.commit_unknown);
  return reply;
}

ObjectReply BatchValidation::Fill() {
  if (next_chunk_ >= source_.chunks.size()) return Invalid();
  BinaryRead read;
  BinaryStore binary(objects_);
  auto result =
      binary.Open(access_, ObjectKind::kBatch, id_, 3600, &read);
  if (!result.ok()) return result;
  ScopeExit close([&] { binary.CloseBestEffort(read); });
  // A new bounded read pin cannot silently replace the original source.
  // Close it within this turn: fair scheduling may pause longer than a lease.
  if (OutputJson(BinaryManifestJson(read.manifest)) !=
      OutputJson(BinaryManifestJson(source_)))
    return Invalid();
  std::string bytes;
  result = binary.Read(access_, read, next_chunk_, &bytes);
  if (!result.ok()) return result;
  chunk_ = std::move(bytes);
  chunk_at_ = 0;
  ++next_chunk_;
  close.Release();
  binary.CloseBestEffort(read, access_.deadline);
  return {};
}

ObjectReply BatchValidation::Finish() {
  auto result = input_->Finish();
  if (!result.ok()) return Fail(result);
  if (input_->Bytes() != source_.bytes || input_->Rows() < frozen_rows_)
    return Fail(Invalid());
  result = batches_.CompleteValidation(access_, id_, input_->Model());
  if (!result.ok()) return Fail(result);
  complete_ = true;
  result_ = result;
  return result_;
}

ObjectReply BatchValidation::Step(BinaryAccess access) {
  if (access.scope.empty() || (!scope_.empty() && access.scope != scope_))
    return Invalid();
  if (!result_.ok() || complete_) return result_;
  scope_ = access.scope;
  access_ = std::move(access);
  if (access_.cancelled && access_.cancelled())
    return Fail(Error(499, "batch_cancelled", "Batch validation cancelled"));
  if (Clock::now() >= access_.deadline)
    return Fail(Error(408, "request_deadline_exceeded",
                       "Batch validation turn exceeded its deadline"));
  auto current = batches_.Load(access_, id_);
  if (!current.ok()) return Fail(current);
  const auto& data = *current.value.Find("data");
  const auto& batch = *data.Find("batch");
  try {
    const auto* owner = data.Find("owner");
    if (!owner || OutputJson(*owner) != OutputJson(CurrentResponseOwner()))
      return Fail(Error(409, "batch_owner_changed",
                         "Batch validation belongs to another process"));
  } catch (...) {
    return Fail(Error(503, "batch_owner_unavailable",
                       "Batch process identity is unavailable"));
  }
  const auto state = batch.GetString("status");
  if (state == "cancelling" || state == "cancelled")
    return Fail(Error(499, "batch_cancelled", "Batch validation cancelled"));
  if (state != "validating")
    return Fail(Error(409, "batch_state_conflict", "Batch is not validating"));
  if (meter_ && data.GetBool("inputs_frozen") &&
      data.GetInt("validated_rows") > 0 && !data.Has("enqueued_input_tokens")) {
    auto recounted = RecountBatchInput(objects_, access_, id_, config_, meter_);
    return recounted.ok() ? recounted : Fail(recounted);
  }
  if (!input_) {
    auto initialized = Initialize(data);
    if (!initialized.ok()) return Fail(initialized);
  }
  const auto remaining = execution_deadline_at_ - std::time(nullptr);
  if (remaining <= 0)
    return Fail(Error(408, "batch_expired",
                       "Original Batch execution window expired"));
  access_.deadline = std::min(access_.deadline,
                               Clock::now() + std::chrono::seconds(remaining));
  const auto before = input_->Rows();
  while (input_->Rows() == before) {
    if (chunk_at_ == chunk_.size()) {
      if (next_chunk_ == source_.chunks.size()) return Finish();
      auto filled = Fill();
      if (!filled.ok()) return Fail(filled);
    }
    const auto newline = chunk_.find('\n', chunk_at_);
    const auto end = newline == std::string::npos ? chunk_.size() : newline + 1;
    const auto fragment = std::string_view(chunk_).substr(chunk_at_,
                                                         end - chunk_at_);
    auto fed = input_->Feed(fragment);
    if (!fed.ok()) return Fail(fed);
    chunk_at_ = end;
  }
  if (chunk_at_ == chunk_.size() && next_chunk_ == source_.chunks.size())
    return Finish();
  return {};
}
}  // namespace q4t::server
