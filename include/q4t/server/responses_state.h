#pragma once

#include <chrono>
#include <functional>
#include <optional>
#include <string>
#include <memory>

#include "q4t/server/client_policy.h"
#include "q4t/server/batch_response_link.h"
#include "q4t/server/object_store.h"
#include "q4t/server/responses_plan.h"

namespace q4t::server {
struct ResponsesWebSocketHistory;
class StoredWrite;
namespace environment_detail { class WorkspaceCopies; }
namespace chatkit_detail { struct RetryHistory; }

// Request-local authority. Never derived from user/metadata/opaque item IDs.
struct StateAccess {
  std::string scope;
  std::chrono::steady_clock::time_point deadline;
  std::function<bool()> cancelled;
};

// Only for a drained owner whose cancellation write was refused locally.
// Recover the committed prefix at this revision. No request, output, tools
// or credentials survive here. Usage is the native counter object or null.
struct DeferredResponseCancel {
  int64_t revision = 0;
  io::Json usage;
  bool eval_shutdown = false;
};

struct ResponseStatePlan {
  std::string id;
  std::string scope;  // Bound at resolution; never retarget a prepared plan.
  bool store = true;
  bool ephemeral = false;  // Background store=false is retained for polling.
  // Only the initial HTTP owner publishes the key. Restored jobs have
  // already published it atomically with their first stored revision.
  std::shared_ptr<const StoredWrite> creation_write;
  int64_t execution_deadline_at = 0;  // Unix seconds; restart cannot reset it.
  io::Json execution_owner;
  bool multi_agent_beta = false;
  std::optional<BatchResponseLink> batch_parent = {};
  // The first durable queue receipt publishes the session CAS in the same
  // transaction. Later checkpoints retain just the ID in the private record.
  std::string agent_session_id;
  std::string assistant_thread_id, assistant_run_id;
  bool assistant_prompt_exhausted = false;
  int64_t assistant_started_at = 0, assistant_finished_at = 0;
  std::vector<ObjectRequest> assistant_writes;
  // Recorded with the native item checkpoint. Session subagent resources use
  // the actual dispatch time even when queried after a process replacement.
  io::Json agent_item_times;
  io::Json agent_claim_times;
  // Keyed by the dispatch item, alongside its original claim timestamp.
  // Older claims have no recorded child cache selection.
  io::Json agent_claim_cache_ttls;
  io::Json agent_tree;
  int64_t agent_turn_started_at = 0;
  int64_t agent_turn_finished_at = 0;
  std::optional<ObjectRequest> agent_session_write;
  std::string eval_run_id;
  bool eval_shutdown = false;
  std::string chatkit_thread_id;
  bool chatkit_time_awareness = false;
  // Session that admitted the turn, including when another session created
  // the thread. Its encrypted deployment snapshot authorizes MCP execution.
  std::string chatkit_mcp_session_id;
  io::Json chatkit_item_times;  // First journal observation, by output item ID.
  std::optional<ObjectRequest> chatkit_thread_write;
  // Couples one Eval row's pending sample to the first durable response.
  std::optional<ObjectRequest> eval_sampling_write;
  std::optional<ObjectRequest> agent_environment_write;
  std::optional<ObjectRequest> automation_delivery_write;
  std::shared_ptr<environment_detail::WorkspaceCopies> workspace_copies;
  ClientRateDomain rate_domain = ClientRateDomain::kOnline;
  io::Json history;    // Full authorized input for this generation.
  io::Json own_input;  // New input, without inherited context/instructions.
  io::Json input_snapshots;  // Private exact-part bindings, never API items.
  io::Json tool_contracts;   // Private invocation-time result schemas.
  std::string shell_authority;  // Sealed to this response and tenant.
  io::Json mcp_catalogs;     // Newly fetched owned catalogs, never credentials.
  io::Json web_content;     // Private acquired passages, bound to exact items.
  io::Json request;
  std::string conversation_id;
  int64_t conversation_revision = 0;
  io::Json conversation;
  int64_t response_revision = 0;
  bool finished = false;
};

// Private continuation of a cancelled Agent step. The retained response must
// belong to this same session. Only saved client results enter model history.
struct CancelledAgentHistory {
  std::string session_id;
  io::Json results;
};
ObjectReply AppendCancelledAgentHistory(const CancelledAgentHistory& prior,
                                        const io::Json& record,
                                        io::Json* history);

// JSON object order is not identity; exact numbers and array order remain so.
ObjectReply CompareStoredItem(const io::Json& stored, const io::Json& incoming);
ObjectReply CompareStoredItem(const io::Json& stored, const io::Json& incoming,
                              const io::Json* web_content);

// State operations do no model work and retain no request callbacks. Generation
// still must run the full Responses planner after resolving history/media.
class ResponsesState {
 public:
  explicit ResponsesState(ObjectStore& objects,
                          ResponsesWebSocketHistory* socket = nullptr)
      : objects_(objects), socket_(socket) {}
  // Shape-check all input before any storage access, resolve owned references,
  // and populate canonical item metadata. No tool execution or generation.
  ObjectReply ResolveItems(const io::Json& input, const StateAccess& access,
                           size_t maximum = 4096,
                           io::Json* input_snapshots = nullptr,
                           io::Json* tool_contracts = nullptr,
                           io::Json* web_content = nullptr,
                           bool multi_agent = false);
  ObjectReply Resolve(const ResponsesEnvelope& envelope,
                      const StateAccess& access, ResponseStatePlan* plan,
                      const CancelledAgentHistory* cancelled = nullptr,
                      std::string_view agent_session = {},
                      std::string_view chatkit_thread = {},
                      const chatkit_detail::RetryHistory* retry = nullptr);
  // Loads authoritative inputs and revision, without rerunning resolution or
  // any tool/model. The result is the internal stored record, never an API
  // body.
  ObjectReply LoadPlan(const std::string& id, const StateAccess& access,
                       ResponseStatePlan* plan,
                       bool restore_conversation = false);
  // Only after the owner process is known gone or its execution owner has
  // explicitly confirmed model/grammar cleanup: reconcile a checked revision.
  // Never use this to race a live execution.
  // No executed work is replayed and no conversation items are appended.
  ObjectReply Interrupt(const std::string& id, const StateAccess& access,
                        std::string_view code, std::string_view message,
                        const DeferredResponseCancel* cancel = nullptr);
  ObjectReply Begin(const io::Json& snapshot, const StateAccess& access,
                    ResponseStatePlan* plan);
  ObjectReply Begin(const io::Json& snapshot, const io::Json& events,
                    const StateAccess& access, ResponseStatePlan* plan);
  ObjectReply Checkpoint(const io::Json& snapshot, const io::Json& events,
                         const StateAccess& access, ResponseStatePlan* plan,
                         const ObjectRequest* automation = nullptr);
  // The caller supplies actual generated items and original ordered events.
  // A completed stored response is acknowledged only after the atomic receipt.
  ObjectReply Finish(const io::Json& snapshot, const io::Json& events,
                     const StateAccess& access, ResponseStatePlan* plan);
  // Only after a known quota/size rejection, use the active record's reserved
  // space to retain an honest failure without partial output/events. No retry
  // after an unknown commit, no completed response, no conversation append.
  ObjectReply FailWithinReservation(const io::Json& snapshot,
                                    const StateAccess& access,
                                    ResponseStatePlan* plan);
  ObjectReply Retrieve(std::string id, const StateAccess& access,
                       io::Json* chatkit_item_times = nullptr);
  // Internal authorized state, including history/events; never send this
  // record directly over HTTP. The API must project the public resource.
  ObjectReply ReadRecord(const std::string& id, const StateAccess& access);
  ObjectReply Erase(std::string id, const StateAccess& access);

 private:
  ObjectReply Get(ObjectKind kind, const std::string& id,
                  const StateAccess& access);
  ObjectStore& objects_;
  ResponsesWebSocketHistory* socket_;
};

}  // namespace q4t::server
