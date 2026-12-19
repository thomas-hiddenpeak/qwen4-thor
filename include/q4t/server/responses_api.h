#pragma once

#include <functional>
#include <memory>

#include "q4t/server/application_routes.h"
#include "q4t/server/conversation_state.h"

namespace q4t::server {

struct ResponsesReadPlan {
  enum class Operation { kRetrieve, kInputItems, kDelete, kCancel };
  Operation operation = Operation::kRetrieve;
  std::string id;
  ItemViewOptions view;
  bool stream = false;
  bool obfuscation = true;
  int64_t starting_after = -1;
};

struct ResponsesReplay {
  std::string wire;
  int64_t last_sequence = -1;
  bool terminal = false;
};

// Resolve the SDK's beta selector before admission and dispatch of a POST
// command. Other queries retain the endpoint's ordinary rejection behavior.
void NormalizeResponsesPostTarget(std::string_view method, std::string& target);

// Only for a marked retry of POST /v1/responses. Check the original
// envelope before expanding prompts or handing work to either executor.
ObjectReply CheckResponseCreationRetry(const std::string& body,
                                       const ChatPlanConfig& config);

// A matching receipt resolves to a GET of the original resource. An empty
// target authorizes only a fresh, explicitly keyed, stored HTTP creation.
ObjectReply PlanResponseCreationReceipt(
    ObjectStore& objects, const StateAccess& access, const std::string& body,
    const ChatPlanConfig& config, std::string_view key, bool sdk_retry,
    StoredWrite* write, std::string* replay_target);

// Native read/delete protocol, independently testable without a model.
ObjectReply PlanResponsesRead(std::string_view method, std::string_view target,
                              std::string_view body, ResponsesReadPlan* plan);
// An HTTP caller owns the lease through the last write of this poll.
ObjectReply ReadResponsesState(ObjectStore& objects,
                               const ResponsesReadPlan& plan,
                               const StateAccess& access,
                               ResponsesReplay* replay,
                               class OptionalMemoryLease* memory = nullptr);
// Follow retained events until a terminal or this subscriber's own deadline.
// Disconnect never cancels or rewrites the underlying generation.
void ServeResponsesState(int fd, ObjectStore& objects, std::string_view method,
                         std::string_view target, std::string_view body,
                         const StateAccess& access,
                         class ResponsesJobs* jobs = nullptr);

// Native background creation owns the admitted job independently of the
// subscriber. Uses the same handler in the real server and CPU HTTP fixture.
void ServeBackgroundResponse(
    int fd, ObjectStore& objects, ResponsesJobs& jobs, const io::Json& request,
    const ChatPlanConfig& config, const StateAccess& access,
    const std::function<ObjectReply(class ResponsesExecution&)>&
        verify_history = {});
// Trusted already-prepared input, used by native queues. No second Resolve,
// file acquisition, client admission or public request parsing takes place.
void ServePreparedBackgroundResponse(
    int fd, ObjectStore& objects, ResponsesJobs& jobs,
    std::unique_ptr<class ResponsesExecution> run, const StateAccess& access);

}  // namespace q4t::server
