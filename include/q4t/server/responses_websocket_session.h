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
    return notices_.empty() && !incoming_ && !stopped_ && !expiring_;
  }
  void Expire();
  bool Expired() const { return expiry_reported_ && notices_.empty(); }
  void Stop();

 private:
  struct Submission {
    Submission(HttpBodyBudget& inputs, HttpBodyBudget& local)
        : global(inputs), bytes(local) {}
    HttpBodyLease global, bytes;
    ResponsesSteerInput value;
  };
  struct Target : std::enable_shared_from_this<Target> {
    struct ToolRequirements {
      ToolRequirements(HttpBodyBudget& inputs, HttpBodyBudget& local)
          : global(inputs), bytes(local) {}
      HttpBodyLease global, bytes;
      io::Json items;
    };
    enum class Phase { kStarting, kRunning, kAuto, kTools, kClosed };
    std::mutex mutex;
    std::string id, lane;
    int64_t sequence = 0;
    bool steerable = false;
    Phase phase = Phase::kStarting;
    std::optional<ToolRequirements> required;
    std::vector<std::shared_ptr<Submission>> owned;
  };
  struct Pending {
    Pending(HttpBodyBudget& inputs, HttpBodyBudget& local)
        : bytes(inputs), local_bytes(local) {}
    HttpBodyLease bytes, local_bytes;
    // Queue storage is charged by capacity. Only running work retains the
    // separate parse reservation, including automatic successor creation.
    std::optional<OptionalMemoryLease> workspace;
    // The cached wire has a connection allowance. Each reader can expand
    // that same history into its own tree alongside the current request.
    std::optional<OptionalMemoryLease> history_workspace;
    std::string body, lane, previous;
    std::shared_ptr<Target> parent;
    std::vector<std::shared_ptr<Submission>> inherited;
  };
  struct Active {
    std::shared_ptr<RequestControl> control;
    std::shared_ptr<Pending> work;
    std::shared_ptr<Target> target;
    std::future<ObjectReply> finished;
  };
  bool Notice(io::Json event);
  bool Reject(const ObjectReply& reply, std::string_view lane);
  ObjectReply MakeWork(std::string lane, const io::Json& request,
                       std::shared_ptr<Pending>* result);
  bool SubmitSteer();
  bool ApplySteers(Pending& work, const std::shared_ptr<Target>& target,
                   io::Json request);
  bool Finish(Active& task, const ObjectReply& reply);
  bool ReturnOwned(Target& target,
                   std::vector<std::shared_ptr<Submission>>& owned);
  bool Deliver(Target& target, io::Json event, RequestControl* control);
  ObjectReply NativeEvent(Pending& work, Target& target, const io::Json& event,
                          ResponsesWebSocketHistory& history,
                          RequestControl& control);
  void CancelPending();
  ObjectReply Execute(Pending&, Target&, const std::shared_ptr<RequestControl>&,
                      ResponsesWebSocketHistory history);
  WebSocketOutput& output_;
  HttpBodyBudget& inputs_;
  ResponsesWebSocketBackend backend_;
  HttpBodyBudget queued_bytes_{32ULL << 20};
  HttpBodyBudget steer_bytes_{8ULL << 20};
  std::set<std::string> lanes_;
  std::deque<std::shared_ptr<Pending>> pending_;
  std::map<std::string, Active> active_;
  std::deque<std::string> notices_;
  size_t notice_bytes_ = 0;
  std::shared_ptr<Submission> incoming_;
  bool incoming_valid_ = false, incoming_capacity_ = false;
  int64_t unknown_sequence_ = 0;
  std::mutex index_mutex_;
  std::map<std::string, std::weak_ptr<Target>> index_;
  std::map<std::string, std::shared_ptr<Target>> latest_;
  bool stopped_ = false, expiring_ = false, expiry_reported_ = false;
  HttpBodyBudget cache_budget_{64ULL << 20};
  std::mutex cache_mutex_;
  std::map<std::string, std::shared_ptr<const ResponsesWebSocketParent>> cache_;
};
}  // namespace q4t::server
