#include "q4t/server/batch_jobs.h"

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <ctime>
#include <mutex>
#include <optional>
#include <thread>

#include "object_protocol.h"
#include "q4t/server/application_owner.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/batch_usage.h"
#include "q4t/server/http_response.h"
#include "q4t/server/responses_owner.h"
#include "q4t/server/responses_state.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
std::string Scope(const ClientIdentity& client) {
  return client.Scoped() ? "client:" + std::string(client.Id())
                         : "local:anonymous";
}
ObjectReply Busy() {
  return Error(503, "batch_executor_unavailable", "Batch executor unavailable");
}
ObjectReply Interrupted() {
  return Error(503, "batch_execution_interrupted",
               "Prior execution drained without a confirmed result; "
               "started work is not replayed");
}
}  // namespace

struct BatchJobs::Job {
  // Identity and slot exist before any durable create or takeover.
  std::string id, scope;
  ClientIdentity client, validation_client;
  size_t scheduling_client = kMaxClients;
  bool submitting = true, active = false;
  bool rate_waiting = false;  // state mutex
  std::atomic<bool> cancel{false};
  Clock::time_point next;
  size_t attempts = 0;
  std::shared_ptr<RequestControl> control;  // state mutex
  // The remaining fields are exclusively owned by the selected worker.
  std::unique_ptr<BatchValidation> validation;
  ObjectReply validation_error;
  std::optional<BatchRateBudget> rate_budget;
  ClientIdentity rate_client;  // Retains the exact policy snapshot.
  size_t rate_index = 0;
  std::optional<BatchRowResult> result;
  std::optional<BatchRowResult> submission;
  size_t result_index = 0;
  std::string custom_id;
  bool result_reserved = false;  // state mutex
  // This exact in-memory owner started the row and has returned from its
  // callback (or never called it). A claimed root is not equivalent proof.
  std::optional<size_t> locally_drained;
  std::string local_ticket;
};
struct BatchJobs::State {
  ObjectStore& objects;
  ClientAdmission& clients;
  ChatPlanConfig config;
  BatchJobsOptions options;
  Executor execute;
  BatchInputMeter meter;
  BatchRatePlanner planner;
  Continuation continuation;
  mutable std::mutex mutex;
  std::condition_variable changed;
  std::vector<std::shared_ptr<Job>> jobs;
  std::vector<std::thread> workers;
  std::thread recovery;
  std::atomic<bool> stopping{false}, failed{false};
  size_t cursor = 0, last_client = kMaxClients + 1, result_bytes = 0;
  uint64_t turns = 0, recovered = 0, interrupted = 0, errors = 0;
  uint64_t recovery_errors = 0, recovery_pending = 0;
  uint64_t rate_deferrals = 0;
  bool recovery_scanned = false;
  State(ObjectStore& o, ClientAdmission& c, ChatPlanConfig p,
        BatchJobsOptions limits, Executor e, BatchInputMeter measure,
        BatchRatePlanner plan, Continuation follow)
      : objects(o),
        clients(c),
        config(std::move(p)),
        options(limits),
        execute(std::move(e)),
        meter(std::move(measure)),
        planner(std::move(plan)),
        continuation(std::move(follow)),
        jobs(limits.max_jobs) {}
};

BatchJobs::BatchJobs(ObjectStore& objects, ClientAdmission& clients,
                     ChatPlanConfig config, BatchJobsOptions options,
                     Executor execute, BatchInputMeter meter,
                     BatchRatePlanner planner, Continuation continuation) {
  if (!options.workers || options.workers > 8 || !options.max_jobs ||
      options.max_jobs > 64 || options.workers > options.max_jobs ||
      !options.max_client_jobs || options.max_client_jobs > options.max_jobs ||
      options.max_result_bytes < kChatBodyBytes ||
      options.max_result_bytes > (1ULL << 30) ||
      options.turn_timeout.count() < 1 ||
      options.turn_timeout > std::chrono::hours(24) ||
      options.retry_delay.count() < 1 ||
      options.retry_backoff < options.retry_delay ||
      options.scan_interval.count() < 1 || !execute)
    throw std::invalid_argument("Invalid native Batch executor limits");
  state_ = std::make_unique<State>(objects, clients, std::move(config), options,
                                   std::move(execute), std::move(meter),
                                   std::move(planner), std::move(continuation));
  try {
    for (size_t i = 0; i < options.workers; ++i) {
      ApplicationThreadStart(ApplicationThreadKind::kBatchWorker);
      state_->workers.emplace_back([this] { Worker(); });
    }
    ApplicationThreadStart(ApplicationThreadKind::kBatchScanner);
    state_->recovery = std::thread([this] { Recover(); });
  } catch (...) {
    RequestStop();
    Join();
    throw;
  }
}
BatchJobs::~BatchJobs() {
  RequestStop();
  Join();
}

ObjectReply BatchJobs::Reserve(const std::shared_ptr<Job>& job) {
  const std::lock_guard lock(state_->mutex);
  if (state_->stopping || state_->failed) return Busy();
  size_t count = 0;
  std::shared_ptr<Job>* free = nullptr;
  for (auto& existing : state_->jobs) {
    if (!existing) {
      if (!free) free = &existing;
    } else if (existing->scope == job->scope) {
      ++count;
      if (existing->id == job->id)
        return Error(409, "batch_already_owned", "Batch already has an owner");
    }
  }
  if (!free || count >= state_->options.max_client_jobs)
    return Error(429, "batch_job_capacity", "Batch queue capacity exhausted");
  *free = job;  // shared_ptr assignment cannot allocate after reservation.
  return {};
}

ObjectReply BatchJobs::Submit(const BinaryAccess& access,
                              const BatchCreate& options,
                              const ClientIdentity& client,
                              const StoredWrite* write) {
  const auto current = state_->clients.RecoveryIdentity(client.Index());
  if (!state_->clients.OwnsIdentity(client) || !current.Allowed() ||
      current.Id() != client.Id() || access.scope != Scope(current))
    return Error(403, "object_scope_mismatch", "Batch client changed");
  auto job = std::make_shared<Job>();
  job->id = NewObjectId(ObjectKind::kBatch);
  if (job->id.empty())
    return Error(503, "object_entropy_unavailable", "No Batch identity");
  job->scope = access.scope;
  job->client = current;
  job->scheduling_client = current.Index();
  auto accepted = Reserve(job);
  if (!accepted.ok()) return accepted;
  // Preserve this ID/slot even if constructing a return value throws after
  // storage has committed. No model is eligible until the worker reconciles.
  ScopeExit published([&] {
    {
      const std::lock_guard lock(state_->mutex);
      job->submitting = false;
    }
    state_->changed.notify_all();
  });
  accepted = BatchState(state_->objects).Create(access, options, job->id, write);
  if (!accepted.ok() && !accepted.commit_unknown) {
    const std::lock_guard lock(state_->mutex);
    for (auto& slot : state_->jobs)
      if (slot == job) slot.reset();
  }
  return accepted;
}

ObjectReply BatchJobs::Cancel(const BinaryAccess& access,
                              const std::string& id) {
  auto reply = BatchState(state_->objects).Cancel(access, id);
  if (reply.ok() || reply.commit_unknown) {
    const std::lock_guard lock(state_->mutex);
    for (const auto& job : state_->jobs) {
      if (!job || job->scope != access.scope || job->id != id) continue;
      job->cancel = true;
      job->next = Clock::now();
      if (job->control) job->control->Cancel();
    }
    state_->changed.notify_all();
  }
  return reply;
}

void BatchJobs::ReleaseResult(const std::shared_ptr<Job>& job,
                              bool keep_ticket) {
  job->result.reset();
  job->custom_id.clear();
  if (!keep_ticket) {
    job->locally_drained.reset();
    job->local_ticket.clear();
    job->submission.reset();
  }
  const std::lock_guard lock(state_->mutex);
  job->control.reset();
  if (job->result_reserved) {
    state_->result_bytes -= kChatBodyBytes;
    job->result_reserved = false;
  }
}

ObjectReply BatchJobs::SaveResult(const std::shared_ptr<Job>& job,
                                  const BinaryAccess& access) {
  auto saved = BatchState(state_->objects)
                   .FinishRow(access, job->id, job->result_index,
                              job->custom_id, *job->result);
  if (saved.ok()) {
    ReleaseResult(job);
  } else if (!saved.commit_unknown &&
             (saved.code == "batch_response_invalid" ||
              saved.code == "batch_result_capacity_exceeded")) {
    // The finite endpoint contract failed. Publish an honest per-row error
    // on the next turn instead of retrying the model or invalid JSON forever.
    job->result->response_body.clear();
    job->result->error = saved;
  }
  return saved;
}

ObjectReply BatchJobs::RunRow(const std::shared_ptr<Job>& job, const Json& data,
                              const BinaryAccess& access) {
  BatchState batches(state_->objects);
  const auto index = static_cast<size_t>(data.GetInt("next_row"));
  // A lost finish receipt is reconciled before another row can be considered.
  if (job->result) {
    if (index > job->result_index) {
      const auto committed = batches.Row(access, job->id, job->result_index);
      if (!committed.ok()) return committed;
      const auto status = committed.value.GetString("status");
      if ((status != "completed" && status != "failed") ||
          committed.value.GetString("request_id") != job->result->request_id)
        return Error(503, "batch_result_state_invalid",
                     "Stored result receipt is inconsistent");
      ReleaseResult(job);
      return {};
    }
    if (index != job->result_index)
      return Error(503, "batch_result_state_invalid",
                   "Stored result position is inconsistent");
    return SaveResult(job, access);
  }
  const auto& batch = *data.Find("batch");
  const auto status = batch.GetString("status");
  const auto total = batch.Find("request_counts")->GetInt("total");
  if (index >= static_cast<size_t>(total)) {
    ReleaseResult(job);
    if (status == "finalizing") return batches.Finalize(access, job->id);
    if (status == "cancelling")
      return batches.BeginFinalization(access, job->id, "cancelled");
    if (batch.GetInt("expires_at") <= std::time(nullptr))
      return batches.BeginFinalization(access, job->id, "expired");
    return batches.BeginFinalization(access, job->id, "completed");
  }
  auto checkpoint = batches.Row(access, job->id, index);
  if (!checkpoint.ok()) return checkpoint;
  const bool running = checkpoint.value.GetString("status") == "running";
  if (running && checkpoint.value.Has("background_response"))
    return FollowResponse(job, data, checkpoint.value, access);
  if (running) {
    const auto* owner = checkpoint.value.Find("execution_owner");
    const bool drained =
        job->locally_drained == index && !job->local_ticket.empty() &&
        checkpoint.value.GetString("request_id") == job->local_ticket;
    if (!drained &&
        (!owner || ResponseOwnerStatus(*owner) != ResponseOwnerState::kGone))
      return Error(503, "batch_execution_owner_unconfirmed",
                   "Started row owner is not confirmed drained");
  } else if (status == "cancelling") {
    return batches.BeginFinalization(access, job->id, "cancelled");
  } else if (status != "finalizing" &&
             batch.GetInt("expires_at") <= std::time(nullptr)) {
    return batches.BeginFinalization(access, job->id, "expired");
  }
  if (!running && status == "in_progress" && job->rate_budget &&
      job->rate_index == index && job->client.Limits() &&
      job->rate_client.Limits() == job->client.Limits() &&
      !state_->clients.RatesFrozen()) {
    const auto& limits = *job->client.Limits();
    const auto amount = job->rate_budget->Total();
    const auto usage = state_->clients.RateUsage(
        job->client.Index(), ClientClock::now(), ClientRateDomain::kBatch);
    const bool rpm = limits.requests_per_minute &&
                     usage.requests >= limits.requests_per_minute;
    const uint64_t ceiling = limits.tokens_per_minute;
    const bool tpm =
        ceiling && amount <= ceiling &&
        (usage.tokens > ceiling || usage.reserved > ceiling - usage.tokens ||
         amount > ceiling - usage.tokens - usage.reserved);
    // This is only a cheap deferral, never an admission grant. On available
    // capacity the atomic precharge below still arbitrates competing workers.
    // Do not reread a potentially large JSONL row or frozen inputs each poll.
    if (rpm || tpm)
      return Error(429, "batch_rate_wait",
                   "Batch row awaits its original client's minute quota");
  }
  BatchInputRow row;
  auto read = batches.ReadInputRow(access, job->id, index, &row);
  if (!read.ok()) return read;
  if (running || status == "finalizing") {
    BatchRowResult result;
    result.request_id = running ? checkpoint.value.GetString("request_id") : "";
    const auto final = data.GetString("final_status");
    result.error = running ? Interrupted()
                   : final == "cancelled"
                       ? Error(499, "batch_cancelled", "Batch was cancelled")
                       : Error(408, "batch_expired", "Batch execution expired");
    auto saved =
        batches.FinishRow(access, job->id, index, row.custom_id, result);
    if (saved.ok()) {
      ReleaseResult(job);
      if (running) {
        const std::lock_guard lock(state_->mutex);
        ++state_->interrupted;
      }
    }
    return saved;
  }
  Json frozen;
  bool inputs_read = false;
  const auto read_inputs = [&] {
    auto loaded = BatchPreparation(state_->objects)
                      .Read(access, job->id, batch.GetString("endpoint"), row,
                            checkpoint.value, &frozen);
    inputs_read = loaded.ok();
    return loaded;
  };
  BatchRateBudget budget;
  ObjectReply row_error;
  bool file_limit = false;
  if (state_->planner) {
    auto config = state_->config;
    config.client_limits = job->client.Limits();
    auto bounded = access;
    bounded.deadline = std::min(
        access.deadline,
        Clock::now() + std::chrono::seconds(batch.GetInt("expires_at") -
                                            std::time(nullptr)));
    bounded.cancelled = [&] {
      return state_->stopping.load() || job->cancel.load();
    };
    ObjectReply planned;
    if (job->rate_budget && job->rate_index == index &&
        job->rate_client.Limits() == job->client.Limits()) {
      budget = *job->rate_budget;
    } else {
      read = read_inputs();
      if (!read.ok()) return read;
      planned = state_->planner(batch.GetString("endpoint"), row, frozen,
                                config, bounded, &budget);
    }
    if (!planned.ok()) {
      // A treatment mismatch is final for this immutable row. A storage
      // conflict or uncertain write still requires reconciliation.
      const bool changed = planned.http_status == 409 &&
                           planned.code == "response_prepared_policy_changed";
      file_limit = batch.GetString("endpoint") == "/v1/responses" &&
                   planned.http_status == 413 &&
                   planned.code == "file_input_capacity_exceeded";
      if (planned.commit_unknown ||
          (planned.http_status != 400 && planned.http_status != 403 &&
           planned.http_status != 422 && !changed && !file_limit))
        return planned;
      row_error = std::move(planned);
    } else if (!budget.prompt_capacity ||
               budget.prompt_capacity > kBatchTokenLimit ||
               budget.output > kBatchTokenLimit - budget.prompt_capacity ||
               budget.auxiliary_output > kMaxAuxiliaryOutputTokens ||
               budget.preparation_output > kMaxPreparationOutputTokens ||
               budget.Total() > kBatchTokenLimit) {
      return Error(503, "batch_rate_budget_invalid",
                   "Native Batch execution budget is invalid");
    } else if (config.client_limits &&
               config.client_limits->tokens_per_minute &&
               budget.Total() > config.client_limits->tokens_per_minute) {
      // This envelope cannot fit even an empty minute window. Do not turn a
      // deterministic configuration boundary into an endless waiting job.
      row_error = Error(429, "batch_request_token_reservation_exceeded",
                        budget.input_exact
                            ? "Request input/output reservation exceeds TPM"
                            : "Multi-step input ceiling/output reservation "
                              "exceeds TPM");
    }
    if (planned.ok() && row_error.ok()) {
      job->rate_budget = budget;
      job->rate_client = job->client;
      job->rate_index = index;
    }
  } else if (const auto* limits = job->client.Limits();
             limits &&
             (limits->requests_per_minute || limits->tokens_per_minute)) {
    return Error(503, "batch_rate_planner_unavailable",
                 "Native Batch minute admission is unavailable");
  }
  ClientLease permit;
  if (row_error.ok() &&
      !permit.Acquire(state_->clients, job->client, ClientLane::kData))
    return Error(429, "batch_data_admission", "Client data capacity is busy");
  {
    const std::lock_guard lock(state_->mutex);
    if (!job->result_reserved) {
      if (state_->result_bytes >
          state_->options.max_result_bytes - kChatBodyBytes)
        return Error(429, "batch_result_capacity",
                     "Batch pending result capacity is busy");
      state_->result_bytes += kChatBodyBytes;
      job->result_reserved = true;
    }
  }
  std::shared_ptr<ClientRateLease> rate;
  ScopeExit settle_unused([&] {
    if (rate) rate->Settle();
  });
  if (state_->planner && row_error.ok()) {
    rate = std::make_shared<ClientRateLease>(ClientRateDomain::kBatch);
    const auto reserved = rate->PrechargeBatch(
        state_->clients, job->client, budget.prompt_capacity, budget.output,
        ClientClock::now(), budget.auxiliary_output, budget.preparation_output);
    if (reserved != ClientRateResult::kAllowed) {
      ReleaseResult(job);
      if (reserved == ClientRateResult::kRpm ||
          reserved == ClientRateResult::kTpm)
        return Error(429, "batch_rate_wait",
                     "Batch row awaits its original client's minute quota");
      return Error(503,
                   reserved == ClientRateResult::kFrozen
                       ? "service_draining"
                       : "batch_rate_identity_changed",
                   "Batch minute admission is unavailable");
    }
  }
  if (row_error.ok() && !inputs_read) {
    read = read_inputs();
    if (!read.ok()) {
      ReleaseResult(job);
      return read;
    }
  }
  // Set before the mutation: an unknown StartRow can only be closed as an
  // interruption, never invoked. This thread owns it until callback drain.
  auto identity = NewObjectId(ObjectKind::kToolRun);
  if (identity.empty())
    return Error(503, "object_entropy_unavailable",
                 "No row execution identity");
  job->local_ticket = "req_" + identity;
  job->locally_drained = index;
  const auto* frozen_request = frozen.Find("request");
  if (row_error.ok() && batch.GetString("endpoint") == "/v1/responses" &&
      frozen_request && frozen_request->GetBool("background")) {
    row.background_response = BatchResponseLink{
        job->id, frozen.GetString("id"), job->local_ticket, job->scope, index};
  }
  const auto started = batches.StartRow(
      access, job->id, index, job->local_ticket,
      row.background_response ? &*row.background_response : nullptr);
  if (!started.ok()) return started;
  const auto request_id = started.value.GetString("request_id");
  const auto remaining = batch.GetInt("expires_at") - std::time(nullptr);
  const auto deadline =
      std::min(access.deadline, Clock::now() + std::chrono::seconds(remaining));
  auto control = std::make_shared<RequestControl>(request_id, "", deadline,
                                                  job->client.Id());
  {
    const std::lock_guard lock(state_->mutex);
    job->control = control;
    if (state_->stopping) control->Cancel(RequestControl::State::kShutdown);
    if (job->cancel) control->Cancel();
  }
  job->custom_id = row.custom_id;
  job->result_index = index;
  job->result.emplace();
  job->result->request_id = request_id;
  job->result->error = Interrupted();
  // Even a throwing executor must have drained before returning control.
  try {
    if (!row_error.ok()) {
      if (file_limit) {
        // Preserve the original public field in the endpoint error body.
        job->result->http_status = row_error.http_status;
        job->result->response_body = detail::ErrorJson(
            row_error.http_status, row_error.ClientMessage(),
            row_error.ClientCode(), row_error.value.GetString("param"));
        job->result->error = {};
      } else {
        job->result->error = std::move(row_error);
      }
      // Planning rejected the row before any model permit or invocation.
      // This zero is known. An interruption after dispatch remains unknown.
      job->result->actual_usage = ActualUsage{};
    } else if (control->Cancelled()) {
      job->result->error = Error(499, "batch_cancelled",
                                 "Execution was cancelled before invocation");
    } else {
      auto result =
          state_->execute(batch.GetString("endpoint"), row, frozen, job->client,
                          permit, control, std::move(rate));
      if (result.request_id != request_id ||
          result.response_body.size() > kChatBodyBytes) {
        job->result->error = Error(503, "batch_endpoint_result_invalid",
                                   "Native endpoint result is invalid");
      } else {
        *job->result = std::move(result);
      }
    }
  } catch (...) {
    // Keep the interruption cached; never replay the invocation.
  }
  if (row.background_response) {
    // The callback may have durably submitted even if its HTTP receipt was
    // lost. Observe the pre-bound ID before choosing any endpoint result.
    job->submission = std::move(job->result);
    ReleaseResult(job, true);
    return {};
  }
  // Cancellation of execution must not cancel storage of its drained result.
  const BinaryAccess close{
      job->scope, Clock::now() + std::chrono::seconds(2), {}};
  return SaveResult(job, close);
}

ObjectReply BatchJobs::FollowResponse(const std::shared_ptr<Job>& job,
                                      const Json& data, const Json& row,
                                      const BinaryAccess& access) {
  BatchResponseLink link;
  if (!ParseBatchResponseLink(*row.Find("background_response"), &link) ||
      link.batch_id != job->id || link.scope != job->scope ||
      link.index != static_cast<size_t>(data.GetInt("next_row")) ||
      link.request_id != row.GetString("request_id"))
    return Error(503, "batch_response_binding_invalid",
                 "Stored Batch continuation is invalid");
  {
    const std::lock_guard lock(state_->mutex);
    if (!job->result_reserved) {
      if (state_->result_bytes >
          state_->options.max_result_bytes - kChatBodyBytes)
        return Error(429, "batch_result_capacity",
                     "Batch result capacity busy");
      state_->result_bytes += kChatBodyBytes;
      job->result_reserved = true;
    }
  }
  bool keep_result = false;
  ScopeExit release([&] {
    if (!keep_result) ReleaseResult(job, true);
  });
  const auto& batch = *data.Find("batch");
  const bool cancel = job->cancel ||
                      batch.GetString("status") == "cancelling" ||
                      batch.GetString("status") == "finalizing" ||
                      batch.GetInt("expires_at") <= std::time(nullptr);
  const StateAccess response_access{access.scope, access.deadline,
                                    access.cancelled};
  auto observed = state_->continuation
                      ? state_->continuation(link, response_access, cancel)
                      : Error(503, "batch_response_observer_unavailable",
                              "Original Response observer is unavailable");
  if (observed.code == "batch_response_observer_unavailable") {
    // Auxiliary owner construction may fail before any Response is created.
    // Absence plus the original submitter's drain below is enough to close
    // that finite error. An existing record still needs its actual owner;
    // storage alone cannot certify that model/grammar cleanup has completed.
    auto stored = ResponsesState(state_->objects)
                      .ReadRecord(link.response_id, response_access);
    if (!stored.ok()) observed = std::move(stored);
  }
  BatchRowResult result;
  result.request_id = link.request_id;
  if (observed.ok()) {
    const auto status = observed.value.GetString("status");
    if (observed.value.GetString("id") != link.response_id ||
        (status != "completed" && status != "incomplete" &&
         status != "failed" && status != "cancelled"))
      return Error(503, "batch_response_binding_invalid",
                   "Original Response observer returned a different result");
    // These are the actual Response bytes, including tool output, error and
    // usage. An application failed/cancelled resource still has HTTP 200.
    result.http_status = 200;
    result.response_body = OutputJson(observed.value);
    job->submission.reset();
  } else if (observed.http_status == 404) {
    const auto* owner = row.Find("execution_owner");
    const bool drained = job->locally_drained == link.index &&
                         job->local_ticket == link.request_id;
    if (!drained &&
        (!owner || ResponseOwnerStatus(*owner) != ResponseOwnerState::kGone))
      return Error(503, "batch_response_pending",
                   "Original submission owner has not drained");
  } else {
    if (observed.code == "batch_response_pending") job->submission.reset();
    return observed;
  }
  BatchInputRow original;
  auto read = BatchState(state_->objects)
                  .ReadInputRow(access, job->id, link.index, &original);
  if (!read.ok()) return read;
  // A rejection before publication has no durable Response to reload.
  // Keep its body and paid usage until the row can own the result.
  if (!observed.ok()) {
    if (job->submission) {
      result = std::move(*job->submission);
      job->submission.reset();
      // A queued receipt alone cannot certify terminal success.
      if (result.error.ok() && result.http_status < 300) {
        result.response_body.clear();
        result.error = Interrupted();
      }
    } else {
      result.error = Interrupted();
    }
  }
  job->result = std::move(result);
  job->result_index = link.index;
  job->custom_id = std::move(original.custom_id);
  keep_result = true;
  return SaveResult(job, access);
}

ObjectReply BatchJobs::Turn(const std::shared_ptr<Job>& job, bool* terminal) {
  BinaryAccess access{
      job->scope, Clock::now() + state_->options.turn_timeout, {}};
  BatchState batches(state_->objects);
  auto loaded = batches.Load(access, job->id);
  if (!loaded.ok()) {
    if (loaded.http_status == 404) *terminal = true;
    return loaded;
  }
  auto& data = *loaded.value.Find("data");
  const auto& batch = *data.Find("batch");
  auto status = batch.GetString("status");
  if (BatchTerminal(status)) {
    *terminal = true;
    return {};
  }
  const auto* owner = data.Find("owner");
  if (!owner || OutputJson(*owner) != OutputJson(CurrentResponseOwner())) {
    auto claimed = batches.ClaimAbandoned(access, job->id);
    if (claimed.ok()) {
      const std::lock_guard lock(state_->mutex);
      ++state_->recovered;
    }
    return claimed;  // Reload the actual owner/state on the next fair turn.
  }
  const auto current = state_->clients.RecoveryIdentity(job->client.Index());
  const bool authorized = current.Allowed() && Scope(current) == job->scope;
  if (authorized) job->client = current;
  if ((!authorized || job->cancel) && status != "cancelling" &&
      status != "finalizing") {
    if (!authorized && status == "validating")
      return batches.FailValidation(access, job->id,
                                    Error(403, "batch_client_revoked",
                                          "Original client is unauthorized"));
    return batches.Cancel(access, job->id);
  }
  if (BatchUsageRows(data) < static_cast<size_t>(data.GetInt("next_row"))) {
    // Legacy results are read one at a time under the same bounded result
    // workspace admission. Never count input/output reservations as usage.
    const bool reserved = !job->result_reserved;
    if (reserved) {
      const std::lock_guard lock(state_->mutex);
      if (state_->result_bytes >
          state_->options.max_result_bytes - kChatBodyBytes)
        return Error(429, "batch_result_capacity",
                     "Batch result capacity busy");
      state_->result_bytes += kChatBodyBytes;
    }
    ScopeExit release([&] {
      if (reserved) {
        const std::lock_guard lock(state_->mutex);
        state_->result_bytes -= kChatBodyBytes;
      }
    });
    access.cancelled = [&] { return state_->stopping.load(); };
    return batches.RecountUsage(access, job->id);
  }
  if (status == "in_progress" && state_->meter &&
      batch.GetInt("expires_at") > std::time(nullptr) &&
      data.GetBool("inputs_frozen") && data.GetInt("validated_rows") > 0 &&
      !data.Has("enqueued_input_tokens")) {
    access.cancelled = [&] { return state_->stopping.load() || job->cancel; };
    auto config = state_->config;
    config.client_limits = job->client.Limits();
    return RecountBatchInput(state_->objects, access, job->id, config,
                             state_->meter);
  }
  if (status == "validating") {
    if (batch.GetInt("expires_at") <= std::time(nullptr))
      return batches.BeginFinalization(access, job->id, "expired");
    if (!job->validation_error.ok())
      return batches.FailValidation(access, job->id, job->validation_error);
    if (!job->validation) {
      job->validation_client = job->client;
      auto config = state_->config;
      config.client_limits = job->validation_client.Limits();
      job->validation = std::make_unique<BatchValidation>(
          state_->objects, job->id, config, state_->meter);
    }
    access.cancelled = [&] { return state_->stopping.load() || job->cancel; };
    auto result = job->validation->Step(access);
    if (!result.ok()) {
      job->validation.reset();
      // A failed read/publication is not a malformed user's JSONL.
      if (!result.commit_unknown && result.http_status >= 400 &&
          result.http_status < 500 && result.http_status != 408 &&
          result.http_status != 409 &&
          (result.http_status != 429 ||
           result.code == "batch_enqueued_token_limit_exceeded") &&
          result.http_status != 499)
        job->validation_error = result;
    }
    return result;
  }
  job->validation.reset();
  return RunRow(job, data, access);
}

void BatchJobs::Worker() noexcept {
  try {
    for (;;) {
      std::shared_ptr<Job> job;
      {
        std::unique_lock lock(state_->mutex);
        while (!state_->stopping) {
          const auto now = Clock::now();
          // Rotate both client identity and job slot. Multiple jobs owned by
          // one client cannot consume every turn while another is ready.
          for (int pass = 0; pass < 2 && !job; ++pass) {
            for (size_t n = 0; n < state_->jobs.size(); ++n) {
              const size_t i = (state_->cursor + n) % state_->jobs.size();
              const auto& candidate = state_->jobs[i];
              if (!candidate || candidate->submitting || candidate->active ||
                  candidate->next > now ||
                  (!pass &&
                   candidate->scheduling_client == state_->last_client))
                continue;
              job = candidate;
              job->active = true;
              state_->cursor = (i + 1) % state_->jobs.size();
              state_->last_client = job->scheduling_client;
              break;
            }
          }
          if (job) break;
          state_->changed.wait_for(lock, std::chrono::milliseconds(25));
        }
        if (state_->stopping) return;
      }
      bool terminal = false;
      ObjectReply result;
      try {
        result = Turn(job, &terminal);
      } catch (...) {
        result = Busy();
        job->validation.reset();
      }
      if (terminal) ReleaseResult(job);
      {
        const std::lock_guard lock(state_->mutex);
        ++state_->turns;
        job->active = false;
        job->rate_waiting = result.code == "batch_rate_wait";
        if (terminal) {
          for (auto& slot : state_->jobs)
            if (slot == job) slot.reset();
        } else if (job->rate_waiting ||
                   result.code == "batch_response_pending") {
          if (job->rate_waiting) ++state_->rate_deferrals;
          job->attempts = 0;
          job->next = Clock::now() + state_->options.retry_delay;
        } else if (!result.ok()) {
          ++state_->errors;
          ++job->attempts;
          job->next = Clock::now() + (job->attempts % 3 == 0
                                          ? state_->options.retry_backoff
                                          : state_->options.retry_delay);
        } else {
          job->attempts = 0;
          job->next = Clock::now();
        }
      }
      state_->changed.notify_all();
    }
  } catch (...) {
    state_->failed = true;
    RequestStop();
  }
}

void BatchJobs::Recover() noexcept {
  try {
    std::string cursor;
    size_t pending = 0, errors = 0;
    while (!state_->stopping) {
      const auto cancelled = [&] { return state_->stopping.load(); };
      try {
        auto page = state_->objects.ScanBatches(
            cursor, Clock::now() + std::chrono::seconds(2), cancelled);
        if (page.ok()) {
          const auto* rows = page.value.GetArray("data");
          if (!rows) throw std::runtime_error("Invalid Batch recovery page");
          for (const auto& row : rows->array) {
            if (state_->stopping) break;
            const auto scope = row.GetString("scope"), id = row.GetString("id");
            bool owned = false;
            {
              const std::lock_guard lock(state_->mutex);
              for (const auto& job : state_->jobs) {
                if (!job || job->scope != scope || job->id != id) continue;
                owned = true;
                if (row.GetString("status") == "cancelling") {
                  job->cancel = true;
                  if (job->control) job->control->Cancel();
                }
                break;
              }
            }
            if (owned) continue;
            const auto* owner = row.Find("owner");
            if (scope.empty() || !owner ||
                ResponseOwnerStatus(*owner) != ResponseOwnerState::kGone) {
              ++pending;
              continue;
            }
            auto job = std::make_shared<Job>();
            job->scope = scope;
            job->id = id;
            const size_t count = state_->clients.Enabled()
                                     ? state_->clients.Size()
                                     : kMaxClients + 1;
            for (size_t i = 0; i < count; ++i) {
              auto identity = state_->clients.RecoveryIdentity(i);
              if (identity.Allowed() && Scope(identity) == scope) {
                job->client = identity;
                job->scheduling_client = identity.Index();
                break;
              }
            }
            // Revoked clients still need an owner to close their durable jobs.
            if (Reserve(job).ok()) {
              const std::lock_guard lock(state_->mutex);
              job->submitting = false;
              state_->changed.notify_all();
            } else {
              ++pending;
            }
          }
          cursor = page.value.GetString("cursor");
          if (!page.value.GetBool("has_more")) {
            cursor.clear();
            const std::lock_guard lock(state_->mutex);
            state_->recovery_scanned = true;
            state_->recovery_pending = pending;
            pending = 0;
          }
          errors = 0;
        } else {
          ++errors;
          const std::lock_guard lock(state_->mutex);
          ++state_->recovery_errors;
        }
      } catch (...) {
        // One failed scan cannot permanently disable recovery or stop owned
        // work. Keep its cursor, use the same bounded worker and backoff.
        ++errors;
        const std::lock_guard lock(state_->mutex);
        ++state_->recovery_errors;
      }
      std::unique_lock lock(state_->mutex);
      const auto delay = errors && errors % 3 == 0
                             ? state_->options.retry_backoff
                             : state_->options.scan_interval;
      state_->changed.wait_for(lock, delay, cancelled);
    }
  } catch (...) {
    // Scanner failure does not stop healthy model execution or owned jobs.
    const std::lock_guard lock(state_->mutex);
    ++state_->recovery_errors;
  }
}

void BatchJobs::RequestStop() noexcept {
  if (!state_) return;
  state_->stopping = true;
  const std::lock_guard lock(state_->mutex);
  for (const auto& job : state_->jobs)
    if (job && job->control)
      job->control->Cancel(RequestControl::State::kShutdown);
  state_->changed.notify_all();
}
void BatchJobs::Join() {
  if (state_->recovery.joinable()) state_->recovery.join();
  for (auto& worker : state_->workers)
    if (worker.joinable()) worker.join();
}
BatchJobsHealth BatchJobs::Health() const {
  const std::lock_guard lock(state_->mutex);
  BatchJobsHealth health;
  for (const auto& job : state_->jobs) {
    if (!job) continue;
    ++health.owned;
    health.active += job->active;
    health.rate_waiting += job->rate_waiting;
  }
  health.rate_deferrals = state_->rate_deferrals;
  health.reserved_result_bytes = state_->result_bytes;
  health.turns = state_->turns;
  health.recovered = state_->recovered;
  health.interrupted = state_->interrupted;
  health.errors = state_->errors;
  health.recovery_errors = state_->recovery_errors;
  health.recovery_pending = state_->recovery_pending;
  health.stopping = state_->stopping;
  health.failed = state_->failed;
  health.recovery_scanned = state_->recovery_scanned;
  return health;
}
}  // namespace q4t::server
