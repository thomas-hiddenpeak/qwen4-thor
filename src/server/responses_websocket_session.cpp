#include "q4t/server/responses_websocket_session.h"

#include <algorithm>

#include "object_protocol.h"
#include "q4t/server/lifetime.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using namespace std::chrono_literals;
constexpr size_t kNamedLanes = 32, kActive = 16, kQueued = 64;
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

bool ResponsesWebSocketSession::Reject(const ObjectReply& reply,
                                       std::string_view lane) {
  if (!deferred_error_.empty()) return false;
  auto wire = OutputJson(ResponsesWebSocketError(reply, lane));
  if (!output_.TryPush(WebSocketOpcode::kText, wire))
    deferred_error_ = std::move(wire);
  return !output_.Closed();
}

bool ResponsesWebSocketSession::Message(WebSocketOpcode opcode,
                                        std::string_view message) {
  if (!Ready()) return false;
  if (opcode != WebSocketOpcode::kText)
    return Reject(Error(400, "invalid_request", "Expected a JSON text frame"),
                  {});
  ResponsesWebSocketCreate event;
  auto parsed = ParseResponsesWebSocketCreate(message, &event);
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
  auto work = std::make_unique<Pending>(inputs_, queued_bytes_);
  work->body = OutputJson(event.request);
  if (!work->local_bytes.Acquire(work->body.capacity()))
    return Reject(Error(429, "client_capacity_exhausted",
                        "Connection request byte capacity exhausted"),
                  event.lane);
  if (!work->bytes.Acquire(work->body.capacity()))
    return Reject(Error(503, "body_capacity_exhausted",
                        "Aggregate request body capacity exhausted"),
                  event.lane);
  work->previous = event.request.GetString("previous_response_id");
  work->lane = std::move(event.lane);
  if (!work->lane.empty()) lanes_.insert(work->lane);
  pending_.push_back(std::move(work));
  return Tick();
}

bool ResponsesWebSocketSession::Tick() {
  if (stopped_ || output_.Closed()) return false;
  if (!deferred_error_.empty() &&
      output_.TryPush(WebSocketOpcode::kText, deferred_error_))
    deferred_error_.clear();
  for (auto it = active_.begin();
       it != active_.end() && deferred_error_.empty();) {
    if (it->second.finished.wait_for(0s) != std::future_status::ready) {
      ++it;
      continue;
    }
    const auto result = it->second.finished.get();
    if (!expiring_ && !result.ok() && !Reject(result, it->first)) return false;
    it = active_.erase(it);
  }
  if (expiring_) {
    if (active_.empty() && deferred_error_.empty() && !expiry_reported_) {
      expiry_reported_ = Reject(Error(400, "websocket_connection_limit_reached",
                                      "Connection lifetime reached"),
                                {});
      return expiry_reported_;
    }
    return true;
  }
  for (auto it = pending_.begin(); it != pending_.end() &&
                                   active_.size() < kActive &&
                                   deferred_error_.empty();) {
    if (active_.contains((*it)->lane)) {
      ++it;
      continue;
    }
    auto work = std::move(*it);
    it = pending_.erase(it);
    auto control = backend_.acquire();
    if (!control) {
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
    ResponsesWebSocketHistory history{cache_budget_, {}, {}};
    {
      const std::lock_guard lock(cache_mutex_);
      for (const auto& [lane, parent] : cache_)
        if (parent->id == work->previous) {
          history.previous = parent;
          break;
        }
      cache_.erase(work->lane);
    }
    auto slot = active_.try_emplace(work->lane).first;
    auto& task = slot->second;
    task.control = control;
    try {
      task.finished = std::async(
          std::launch::async, [this, work = std::move(work), control,
                               history = std::move(history)]() mutable {
            ScopeExit unregister([&] { backend_.release(control); });
            try {
              return Execute(*work, control, std::move(history));
            } catch (const std::bad_alloc&) {
              return Error(503, "host_memory_exhausted",
                           "Request memory unavailable");
            } catch (...) {
              return Error(500, "server_error", "Response execution failed");
            }
          });
    } catch (const std::system_error&) {
      const auto lane = slot->first;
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

ObjectReply ResponsesWebSocketSession::Execute(
    const Pending& work, const std::shared_ptr<RequestControl>& control,
    ResponsesWebSocketHistory history) {
  bool terminal = false;
  auto reply =
      backend_.run(work.body, history, control, [&](const Json& event) {
        const auto type = event.GetString("type");
        const bool success =
            type == "response.completed" || type == "response.incomplete";
        if (success && history.next) {
          const std::lock_guard lock(cache_mutex_);
          cache_.insert_or_assign(work.lane, std::move(history.next));
        }
        if (!output_.Push(WebSocketOpcode::kText,
                          OutputJson(ResponsesWebSocketEvent(event, work.lane)),
                          *control)) {
          control->Cancel(RequestControl::State::kDisconnect);
          return Error(503, "response_output_unavailable",
                       "Socket delivery failed");
        }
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
}
void ResponsesWebSocketSession::Expire() {
  if (expiring_ || stopped_) return;
  expiring_ = true;
  CancelPending();
}
void ResponsesWebSocketSession::Stop() {
  if (stopped_) return;
  stopped_ = true;
  CancelPending();
}
}  // namespace q4t::server
