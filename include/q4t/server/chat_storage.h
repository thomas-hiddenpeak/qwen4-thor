#pragma once

#include "q4t/server/responses_state.h"
#include "q4t/server/stored_write.h"

namespace q4t::server {

class OptionalMemoryLease;

struct ChatStorageOptions {
  bool store = false;
  bool has_metadata = false;
  io::Json metadata;
};

Status ValidateChatMetadata(const io::Json& metadata,
                            std::string* error_param = nullptr);

Status ParseChatStorageOptions(const io::Json& request,
                               ChatStorageOptions* options,
                               std::string* error_param = nullptr);

struct ChatListOptions {
  int limit = 20;
  bool descending = false;
  std::string after;
  std::string model;
  io::Json metadata;
};

// After duplicate-ID checks, reserve the known history before generation.
// Reuse this lease through finalization and the last JSON or SSE write.
ObjectReply ReserveStoredChatInput(const io::Json& request,
                                   OptionalMemoryLease& memory);

// Retrying the initial POST repeats generation, even if only the final
// persistence step failed. Preserve the original error and completion ID.
void SendChatStorageError(int fd, int status, const std::string& message,
                          std::string_view code);

// The first attempt may have committed even if the SDK got no headers.
// Call after validation and before preparing files, search or generation.
bool RejectRetriedStoredChat(int fd, const io::Json& request);

// A keyed request claims its identity before any expensive preparation. The
// nonce is private and survives metadata updates, unlike a client-selected ID
// which can be reused after deletion. No incomplete Chat is ever published.
struct ChatCreationClaim {
  std::string scope;
  std::string completion_id;
  std::string nonce;
  // Minted by the server after admission, also for unkeyed Chat. This public
  // identity can appear before commit on SSE. It never authorizes a replay.
  std::string history_id = {};
};

// An empty successful result allows initial planning. A nonempty one is a
// completed answer for the original invocation, never a new generation.
ObjectReply LookupChatCreation(ObjectStore& objects, const StateAccess& access,
                               const std::string& body, std::string_view key,
                               bool sdk_retry, StoredWrite* write,
                               io::Json* stream_options,
                               OptionalMemoryLease* memory = nullptr,
                               std::string* history_id = nullptr);
ObjectReply ClaimChatCreation(ObjectStore& objects, const StateAccess& access,
                              const StoredWrite& write, const std::string& id,
                              ChatCreationClaim* claim);
void SendChatReplay(int fd, const io::Json& completion,
                    const io::Json& stream_options, const StateAccess& access,
                    std::string_view history_id = {});

// Stores only actual complete generation results and the original input
// messages. It never reserves an incomplete completion, executes a model/tool,
// or replays a write after an uncertain receipt. An uncertain final put is
// reconciled by retrieving its original ID, not by generating again.
class StoredChats {
 public:
  explicit StoredChats(ObjectStore& objects) : objects_(objects) {}
  ObjectReply Save(const io::Json& request, const io::Json& response,
                   const StateAccess& access,
                   const io::Json& input_snapshots = {},
                   OptionalMemoryLease* memory = nullptr,
                   const ChatCreationClaim& claim = {});
  ObjectReply Retrieve(const std::string& id, const StateAccess& access,
                       OptionalMemoryLease* page_memory = nullptr,
                       std::string_view creation_nonce = {},
                       std::string* history_id = nullptr,
                       std::string_view expected_history = {});
  ObjectReply Update(const std::string& id, const io::Json& metadata,
                     const StateAccess& access,
                     OptionalMemoryLease* memory = nullptr,
                     bool sdk_retry = false, const StoredWrite& key = {},
                     std::string_view expected_history = {});
  ObjectReply Erase(const std::string& id, const StateAccess& access,
                    std::string_view expected_history = {});
  ObjectReply List(const ChatListOptions& options, const StateAccess& access,
                   OptionalMemoryLease* page_memory = nullptr);
  ObjectReply Messages(const std::string& id, const ChatListOptions& options,
                       const StateAccess& access,
                       OptionalMemoryLease* page_memory = nullptr,
                       std::string* history_id = nullptr,
                       std::string_view expected_history = {});

 private:
  ObjectReply Read(const std::string& id, const StateAccess& access,
                   std::string_view expected_history);
  ObjectStore& objects_;
};

// Metadata is returned even when store=false, without touching storage.
ObjectReply FinalizeStoredChat(ObjectStore* objects, const io::Json& request,
                               const std::string& response,
                               const StateAccess& access,
                               const io::Json& input_snapshots = {},
                               OptionalMemoryLease* memory = nullptr,
                               const ChatCreationClaim& claim = {});
// HTTP callers retain the page reservation through encoding and transmission.
ObjectReply HandleStoredChatRequest(ObjectStore& objects,
                                    std::string_view method,
                                    std::string_view target,
                                    const std::string& body,
                                    const StateAccess& access,
                                    OptionalMemoryLease* page_memory = nullptr,
                                    bool sdk_retry = false,
                                    std::string_view key = {},
                                    std::string* history_id = nullptr);

// Creation, keyed replay and versioned reads share a history identifier.
// This is independent of the private creation receipt and public message IDs.
namespace detail {
enum class ResponseState;
struct WriteOptions;
bool BeginChatStream(int fd, ResponseState* state, const WriteOptions& options,
                     std::string_view history_id);
bool SendChatJson(int fd, const std::string& body, const WriteOptions& options,
                  std::string_view history_id, bool replay = false);
bool SendStoredChatPage(int fd, const std::string& body,
                        const StateAccess& access, std::string_view history_id);
}  // namespace detail

}  // namespace q4t::server
