#include "q4t/server/responses_websocket_session.h"

#include <algorithm>

#include "object_protocol.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/realtime_conversation.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using namespace std::chrono_literals;
constexpr size_t kNamedLanes = 32, kActive = 16, kQueued = 64;
constexpr size_t kSteers = 16, kNoticeBytes = 32ULL << 20;
ObjectReply BodyCapacity() {
  return Error(503, "body_capacity_exhausted",
               "Aggregate request body capacity exhausted");
}

Json Sequence(Json event, std::string_view lane, int64_t sequence) {
  if (!lane.empty()) Set(&event, "stream_id", String(std::string(lane)));
  Set(&event, "sequence_number", Number(sequence));
  return event;
}
}  // namespace

ResponsesWebSocketSession::ResponsesWebSocketSession(
    WebSocketOutput& output, HttpBodyBudget& inputs,
    ResponsesWebSocketBackend backend)
    : output_(output), inputs_(inputs), backend_(std::move(backend)) {}

ResponsesWebSocketSession::~ResponsesWebSocketSession() {
  Stop();
  // The registry, output and cache outlive all model and tool invocations.
  for (auto& [lane, task] : active_)
    if (task.finished.valid()) task.finished.wait();
}

bool ResponsesWebSocketSession::Notice(Json event) {
  auto wire = OutputJson(event);
  if (notices_.empty() && output_.TryPush(WebSocketOpcode::kText, wire))
    return true;
  if (output_.Closed() || wire.size() > output_.MessageLimit() ||
      notices_.size() >= kQueued ||
      wire.capacity() > kNoticeBytes - notice_bytes_)
    return false;
  notice_bytes_ += wire.capacity();
  notices_.push_back(std::move(wire));
  return true;
}
bool ResponsesWebSocketSession::Reject(const ObjectReply& reply,
                                       std::string_view lane) {
  return Notice(ResponsesWebSocketError(reply, lane));
}
ObjectReply ResponsesWebSocketSession::MakeWork(
    std::string lane, const Json& request, std::shared_ptr<Pending>* result) {
  auto work = std::make_shared<Pending>(inputs_, queued_bytes_);
  work->body = OutputJson(request);
  if (!work->local_bytes.Acquire(work->body.capacity()))
    return Error(429, "client_capacity_exhausted",
                 "Connection request byte capacity exhausted");
  if (!work->bytes.Acquire(work->body.capacity())) return BodyCapacity();
  work->previous = request.GetString("previous_response_id");
  work->lane = std::move(lane);
  *result = std::move(work);
  return {};
}

bool ResponsesWebSocketSession::Deliver(Target& target, Json event,
                                        RequestControl* control) {
  const bool numbered = event.GetString("type") != "error";
  if (numbered) {
    target.sequence = std::max(
        target.sequence, event.GetInt("sequence_number", target.sequence));
    event = Sequence(std::move(event), target.lane, target.sequence);
  }
  const std::string wire = OutputJson(event);
  const bool accepted =
      control ? output_.Push(WebSocketOpcode::kText, wire, *control)
              : output_.TryPush(WebSocketOpcode::kText, wire);
  if (accepted && numbered) ++target.sequence;
  return accepted;
}

bool ResponsesWebSocketSession::SubmitSteer() {
  auto& value = incoming_->value;
  std::shared_ptr<Target> target;
  {
    const std::lock_guard lock(index_mutex_);
    if (const auto it = index_.find(value.previous); it != index_.end())
      target = it->second.lock();
  }
  if (!target) {
    value.id.clear();
    auto event =
        value.Failed(incoming_valid_ ? "response_not_found" : "invalid_input",
                     incoming_valid_ ? "Response unavailable on this connection"
                                     : "Invalid steering input");
    incoming_.reset();
    return Notice(Sequence(std::move(event), {}, unknown_sequence_++));
  }
  // The native worker can hold this lock while waiting for a slow peer.
  // Never block the socket thread that drains its output or handles close.
  const std::unique_lock guard(target->mutex, std::try_to_lock);
  if (!guard.owns_lock()) return true;
  const char* code = nullptr;
  if (!incoming_valid_)
    code = "invalid_input";
  else if (!target->steerable)
    code = "steering_not_supported";
  else if (target->phase != Target::Phase::kRunning)
    code = "response_already_completed";
  else if (!incoming_capacity_ || target->owned.size() >= kSteers)
    code = "too_many_pending_steers";
  if (!code && value.id.empty()) {
    value.id = detail::NewRequestId("steer_");
    if (value.id.empty()) code = "response_not_active";
  }
  if (code) value.id.clear();
  auto event = code ? value.Failed(code, "Steering input could not be queued")
                    : value.Accepted();
  if (!Deliver(*target, std::move(event), nullptr)) return !output_.Closed();
  if (!code) target->owned.push_back(incoming_);
  incoming_.reset();
  return true;
}

bool ResponsesWebSocketSession::ApplySteers(
    Pending& work, const std::shared_ptr<Target>& target, Json request) {
  auto merged = Array();
  for (const auto& submission : target->owned)
    AppendResponsesSteerInput(submission->value.input, &merged);
  if (const auto* input = request.Find("input")) {
    if (!input->IsString() && !input->IsArray()) return false;
    AppendResponsesSteerInput(*input, &merged);
  }
  Set(&request, "input", std::move(merged));
  auto wire = OutputJson(request);
  const auto capacity = std::max(work.body.capacity(), wire.capacity());
  if (!work.local_bytes.GrowTo(capacity) || !work.bytes.GrowTo(capacity))
    return false;
  work.body = std::move(wire);
  work.parent = target;
  work.inherited.swap(target->owned);
  return true;
}

bool ResponsesWebSocketSession::ReturnOwned(
    Target& target, std::vector<std::shared_ptr<Submission>>& owned) {
  for (const auto& submission : owned) {
    auto failed = submission->value.Failed("successor_creation_failed",
                                           "Successor was not created");
    if (!Notice(Sequence(std::move(failed), target.lane, target.sequence++)))
      return false;
  }
  owned.clear();
  // A finished response can remain addressable until the lane is reused.
  // Its tool requirements only live until the last steer is returned.
  if (target.owned.empty() && target.phase == Target::Phase::kTools) {
    target.required.reset();
    target.phase = Target::Phase::kClosed;
  }
  return true;
}

bool ResponsesWebSocketSession::Finish(Active& task, const ObjectReply& reply) {
  auto& target = *task.target;
  auto& work = *task.work;
  if (work.parent && !ReturnOwned(*work.parent, work.inherited)) return false;
  if (!expiring_ && !reply.ok() && !Reject(reply, work.lane)) return false;
  if (target.owned.empty()) return true;
  if (!expiring_ && reply.ok()) {
    if (target.phase == Target::Phase::kTools) return true;
    if (target.phase == Target::Phase::kAuto && pending_.size() < kQueued) {
      Json next;
      if (!io::ParseJson(work.body, &next, true, kApplicationJsonLimits))
        return false;
      std::erase_if(next.object, [](const auto& field) {
        return field.first == "input" || field.first == "request_id" ||
               field.first == "cancel_token";
      });
      Set(&next, "previous_response_id", String(target.id));
      std::shared_ptr<Pending> successor;
      if (MakeWork(work.lane, next, &successor).ok() &&
          ApplySteers(*successor, task.target, std::move(next))) {
        pending_.push_front(std::move(successor));
        return true;
      }
    }
  }
  return ReturnOwned(target, target.owned);
}

bool ResponsesWebSocketSession::Message(WebSocketOpcode opcode,
                                        std::string_view message) {
  if (!Ready()) return false;
  if (opcode != WebSocketOpcode::kText)
    return Reject(Error(400, "invalid_request", "Expected a JSON text frame"),
                  {});
  std::optional<OptionalMemoryLease> workspace;
  // The lane and steering identity cannot be trusted until parsing succeeds.
  if (!inputs_.ReserveJsonWorkspace(message, kApplicationJsonLimits.max_values,
                                    workspace, /*copy_input=*/true))
    return Reject(BodyCapacity(), {});
  ResponsesWebSocketCommand event;
  auto parsed = ParseResponsesWebSocketCommand(message, &event);
  if (event.steer) {
    incoming_ = std::make_shared<Submission>(inputs_, steer_bytes_);
    incoming_->value = std::move(*event.steer);
    incoming_valid_ = parsed.ok();
    size_t charge = 0;
    incoming_capacity_ =
        MeasureRealtimeStorage(incoming_->value.input, 8ULL << 20, &charge) &&
        incoming_->bytes.Acquire(charge) && incoming_->global.Acquire(charge);
    return SubmitSteer();
  }
  if (!parsed.ok()) return Reject(parsed, event.lane);
  if (!event.lane.empty() && !lanes_.contains(event.lane) &&
      lanes_.size() >= kNamedLanes) {
    auto error = Error(400, "websocket_stream_limit_reached",
                       "Connection already has 32 named streams");
    error.value = Object({{"param", String("stream_id")}});
    return Reject(error, event.lane);
  }
  if (pending_.size() >= kQueued)
    return Reject(Error(429, "client_capacity_exhausted", "Request queue full"),
                  event.lane);
  std::shared_ptr<Pending> work;
  const auto made = MakeWork(event.lane, event.request, &work);
  if (!made.ok()) return Reject(made, event.lane);
  if (!work->lane.empty()) lanes_.insert(work->lane);
  pending_.push_back(std::move(work));
  event.request = {};
  workspace.reset();
  return Tick();
}

bool ResponsesWebSocketSession::Tick() {
  if (stopped_ || output_.Closed()) return false;
  while (!notices_.empty() &&
         output_.TryPush(WebSocketOpcode::kText, notices_.front())) {
    notice_bytes_ -= notices_.front().capacity();
    notices_.pop_front();
  }
  if (incoming_ && notices_.empty() && !SubmitSteer()) return false;
  for (auto it = active_.begin(); it != active_.end() && notices_.empty();) {
    if (it->second.finished.wait_for(0s) != std::future_status::ready) {
      ++it;
      continue;
    }
    const auto result = it->second.finished.get();
    if (!Finish(it->second, result)) return false;
    it = active_.erase(it);
  }
  if (expiring_) {
    if (active_.empty() && notices_.empty() && !expiry_reported_) {
      expiry_reported_ = Reject(Error(400, "websocket_connection_limit_reached",
                                      "Connection lifetime reached"),
                                {});
      return expiry_reported_;
    }
    return true;
  }
  for (auto it = pending_.begin();
       it != pending_.end() && active_.size() < kActive && notices_.empty();) {
    if (active_.contains((*it)->lane)) {
      ++it;
      continue;
    }
    auto work = std::move(*it);
    it = pending_.erase(it);
    const auto reserve_tree = [&] {
      return inputs_.ReserveJsonWorkspace(
          work->body, kApplicationJsonLimits.max_values, work->workspace);
    };
    const auto reject_capacity = [&] {
      if (work->parent && !ReturnOwned(*work->parent, work->inherited))
        return false;
      return Reject(BodyCapacity(), work->lane);
    };
    if (!reserve_tree()) {
      if (!reject_capacity()) return false;
      continue;
    }
    Json request;
    if (!io::ParseJson(work->body, &request, true, kApplicationJsonLimits))
      return false;
    ResponsesWebSocketHistory history{cache_budget_, {}, {}};
    if (!work->previous.empty()) {
      const std::lock_guard lock(cache_mutex_);
      for (const auto& [lane, parent] : cache_)
        if (parent->id == work->previous) {
          history.previous = parent;
          break;
        }
    }
    // Pin the selected history, then observe memory outside the cache lock.
    // Reject before consuming tool requirements or retiring the prior lane.
    if (history.previous &&
        !inputs_.ReserveJsonWorkspace(history.previous->data,
                                      ResponsesWebSocketParent::kMaxValues,
                                      work->history_workspace)) {
      if (!reject_capacity()) return false;
      continue;
    }
    const bool steerable = SupportsResponsesSteer(request);
    const auto latest = latest_.find(work->lane);
    if (latest != latest_.end()) {
      const auto& target = latest->second;
      if (!target->owned.empty() && target->phase == Target::Phase::kTools &&
          target->id == work->previous) {
        const auto* input = request.Find("input");
        if (!input ||
            !HasResponsesSteerResults(target->required->items, *input)) {
          if (!Reject(Error(400, "tool_outputs_required",
                            "Submit all pending tool results"),
                      work->lane))
            return false;
          continue;
        }
        // Complete tool results have been checked. Even a failed handoff
        // returns all steers, so retaining their requirements would leak
        // both the connection and aggregate byte reservations.
        target->required.reset();
        target->phase = Target::Phase::kClosed;
        if (!ApplySteers(*work, target, std::move(request))) {
          if (!ReturnOwned(*target, target->owned)) return false;
          if (!Reject(Error(429, "client_capacity_exhausted",
                            "Steered request exceeds connection capacity"),
                      work->lane))
            return false;
          continue;
        }
        // The merged body can cross the exemption threshold or contain a
        // larger tree. Drop the old claim only after its parser has drained.
        work->workspace.reset();
        if (!reserve_tree()) {
          if (!reject_capacity()) return false;
          continue;
        }
      }
      if (!ReturnOwned(*target, target->owned)) return false;
      const std::lock_guard index_lock(index_mutex_);
      index_.erase(target->id);
      latest_.erase(latest);
    }
    // The executor may reparse this body as soon as its thread starts.
    // Keep a single reservation for the two non-overlapping trees.
    request = {};
    auto control = backend_.acquire();
    if (!control) {
      if (work->parent && !ReturnOwned(*work->parent, work->inherited))
        return false;
      if (!Reject(Error(503, "response_owner_unavailable",
                        "Response execution unavailable"),
                  work->lane))
        return false;
      continue;
    }
    bool launched = false;
    ScopeExit release([&] {
      if (!launched) backend_.release(control);
    });
    {
      const std::lock_guard lock(cache_mutex_);
      cache_.erase(work->lane);
    }
    auto slot = active_.try_emplace(work->lane).first;
    auto& task = slot->second;
    task.control = control;
    task.work = work;
    task.target = std::make_shared<Target>();
    task.target->owned.reserve(kSteers);
    task.target->lane = work->lane;
    task.target->steerable = steerable;
    latest_[work->lane] = task.target;
    try {
      task.finished = std::async(
          std::launch::async, [this, work, target = task.target, control,
                               history = std::move(history)]() mutable {
            ScopeExit unregister([&] { backend_.release(control); });
            try {
              return Execute(*work, *target, control, std::move(history));
            } catch (const std::bad_alloc&) {
              return Error(503, "host_memory_exhausted",
                           "Request memory unavailable");
            } catch (...) {
              return Error(500, "server_error", "Response execution failed");
            }
          });
    } catch (const std::system_error&) {
      const auto lane = slot->first;
      if (work->parent && !ReturnOwned(*work->parent, work->inherited))
        return false;
      active_.erase(slot);
      if (!Reject(Error(503, "response_owner_unavailable",
                        "Response worker unavailable"),
                  lane))
        return false;
      continue;
    }
    launched = true;
  }
  return true;
}

ObjectReply ResponsesWebSocketSession::NativeEvent(
    Pending& work, Target& target, const Json& event,
    ResponsesWebSocketHistory& history, RequestControl& control) {
  const auto type = event.GetString("type");
  const auto* response = event.Find("response");
  const std::lock_guard lock(target.mutex);
  if (type == "response.created" && response) {
    target.id = response->GetString("id");
    target.phase = Target::Phase::kRunning;
    target.steerable = target.steerable && SupportsResponsesSteer(*response);
    const std::lock_guard index_lock(index_mutex_);
    if (!target.id.empty()) index_[target.id] = target.weak_from_this();
  }
  const bool success =
      type == "response.completed" || type == "response.incomplete";
  if (success && history.next) {
    const std::lock_guard cache_lock(cache_mutex_);
    cache_.insert_or_assign(work.lane, std::move(history.next));
  }
  auto wire = ResponsesWebSocketEvent(event, work.lane);
  if (!Deliver(target, std::move(wire), &control)) {
    control.Cancel(RequestControl::State::kDisconnect);
    return Error(503, "response_output_unavailable", "Socket delivery failed");
  }
  if (type == "response.created") work.inherited.clear();
  if (!success && type != "response.failed" && type != "error") return {};
  target.phase = Target::Phase::kClosed;
  if (target.owned.empty() || !success || !response) return {};
  if (type == "response.incomplete") {
    const auto* detail = response->Find("incomplete_details");
    if (!detail || detail->GetString("reason") != "steered") return {};
  }
  auto required = ResponsesSteerRequired(*response);
  if (!required) return {};
  if (required->array.empty()) {
    target.phase = Target::Phase::kAuto;
    return {};
  }
  size_t charge = 0;
  if (!MeasureRealtimeStorage(*required, 8ULL << 20, &charge)) return {};
  auto& needs = target.required.emplace(inputs_, steer_bytes_);
  if (!needs.bytes.Acquire(charge) || !needs.global.Acquire(charge)) {
    target.required.reset();
    return {};
  }
  needs.items = std::move(*required);
  target.phase = Target::Phase::kTools;
  for (const auto& submission : target.owned) {
    if (!Deliver(target, submission->value.Pending(needs.items), &control)) {
      control.Cancel(RequestControl::State::kDisconnect);
      return Error(503, "response_output_unavailable",
                   "Socket delivery failed");
    }
  }
  return {};
}

ObjectReply ResponsesWebSocketSession::Execute(
    Pending& work, Target& target,
    const std::shared_ptr<RequestControl>& control,
    ResponsesWebSocketHistory history) {
  bool terminal = false;
  auto reply =
      backend_.run(work.body, history, control, [&](const Json& event) {
        const auto type = event.GetString("type");
        const bool success =
            type == "response.completed" || type == "response.incomplete";
        auto delivered = NativeEvent(work, target, event, history, *control);
        if (!delivered.ok()) return delivered;
        terminal = success || type == "response.failed" || type == "error";
        return ObjectReply{};
      });
  if (terminal) return {};
  if (control->Cancelled() && reply.ok())
    reply = Error(409, control->Reason(), "Response execution was cancelled");
  if (reply.ok())
    reply = Error(503, "native_response_incomplete",
                  "Native response ended without a terminal event");
  return reply;
}

void ResponsesWebSocketSession::CancelPending() {
  for (auto& [lane, task] : active_)
    if (task.control) task.control->Cancel(RequestControl::State::kDisconnect);
  pending_.clear();
  incoming_.reset();
}
void ResponsesWebSocketSession::Expire() {
  if (expiring_ || stopped_) return;
  expiring_ = true;
  for (auto& work : pending_)
    if (work->parent && !ReturnOwned(*work->parent, work->inherited))
      stopped_ = true;
  for (auto& [lane, target] : latest_)
    if (!active_.contains(lane) && !ReturnOwned(*target, target->owned))
      stopped_ = true;
  CancelPending();
}
void ResponsesWebSocketSession::Stop() {
  if (stopped_) return;
  stopped_ = true;
  CancelPending();
}
}  // namespace q4t::server
