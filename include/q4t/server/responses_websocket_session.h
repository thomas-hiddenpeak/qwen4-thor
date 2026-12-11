#pragma once

#include <deque>
#include <future>
#include <map>
#include <set>

#include "q4t/server/native_responses_stream.h"
#include "q4t/server/responses_websocket.h"
#include "q4t/server/websocket_session.h"

namespace q4t::server {
struct ResponsesWebSocketBackend {
  using Control = std::shared_ptr<RequestControl>;
  std::function<Control()> acquire;
  std::function<void(const Control&)> release;
  std::function<ObjectReply(const std::string&, ResponsesWebSocketHistory&,
                            const Control&, NativeResponsesStream::Sink)>
      run;
};

// The socket thread owns scheduling. An executor can block on the mailbox
// without blocking peer close, ping, revocation or delivery on another lane.
class ResponsesWebSocketSession {
 public:
  ResponsesWebSocketSession(WebSocketOutput& output, HttpBodyBudget& inputs,
                            ResponsesWebSocketBackend backend);
  ~ResponsesWebSocketSession();
  bool Message(WebSocketOpcode opcode, std::string_view message);
  bool Tick();
  bool Ready() const {
    return deferred_error_.empty() && !stopped_ && !expiring_;
  }
  void Expire();
  bool Expired() const { return expiry_reported_ && deferred_error_.empty(); }
  void Stop();

 private:
  struct Pending {
    Pending(HttpBodyBudget& inputs, HttpBodyBudget& local)
        : bytes(inputs), local_bytes(local) {}
    HttpBodyLease bytes, local_bytes;
    std::string body, lane, previous;
  };
  struct Active {
    std::shared_ptr<RequestControl> control;
    std::future<ObjectReply> finished;
  };
  bool Reject(const ObjectReply& reply, std::string_view lane);
  void CancelPending();
  ObjectReply Execute(const Pending&, const std::shared_ptr<RequestControl>&,
                      ResponsesWebSocketHistory history);
  WebSocketOutput& output_;
  HttpBodyBudget& inputs_;
  ResponsesWebSocketBackend backend_;
  HttpBodyBudget queued_bytes_{32ULL << 20};
  std::set<std::string> lanes_;
  std::deque<std::unique_ptr<Pending>> pending_;
  std::map<std::string, Active> active_;
  std::string deferred_error_;
  bool stopped_ = false, expiring_ = false, expiry_reported_ = false;
  HttpBodyBudget cache_budget_{64ULL << 20};
  std::mutex cache_mutex_;
  std::map<std::string, std::shared_ptr<const ResponsesWebSocketParent>> cache_;
};
}  // namespace q4t::server
