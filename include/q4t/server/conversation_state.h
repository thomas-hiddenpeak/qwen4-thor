#pragma once

#include <functional>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "q4t/server/responses_state.h"
#include "q4t/server/stored_write.h"

namespace q4t::server {

class OptionalMemoryLease;

struct ItemViewOptions {
  int limit = 20;
  bool descending = true;
  std::string after;
  std::vector<std::string> include;
};

// Captured before the compact model step. Publication checks the same owner
// and revision and appends the sealed item together with its new inputs.
struct ConversationCompaction {
  std::string id, scope;
  int64_t revision = 0;
  size_t prefix_items = 0, new_items = 0;
  io::Json metadata, input;
  ItemViewOptions view;
  StoredWrite write;
  // The compact generation and its commit can run on different state handles.
  std::shared_ptr<OptionalMemoryLease> reservation;
};

enum class StoredItemView { kInputList, kConversation, kAgentSession };

struct ObjectMetadataLimits {
  size_t entries;
  size_t key_characters;
  size_t value_characters;
};

ObjectReply NormalizeObjectMetadata(const io::Json& metadata,
                                    ObjectMetadataLimits limits);
ObjectReply NormalizeConversationMetadata(const io::Json& metadata);

// Query values have already been decoded from HTTP (limit is a JSON number).
// Used by Conversations and Responses input-item views; does no storage work.
Status ParseItemViewOptions(const io::Json& query, ItemViewOptions* options,
                            ChatPlanError* error, bool pagination = true);
io::Json ProjectStoredItem(const io::Json& item, const ItemViewOptions& options,
                           StoredItemView view = StoredItemView::kInputList);
io::Json ProjectStoredItem(const io::Json& item, const ItemViewOptions& options,
                           StoredItemView view, const io::Json* web_content);
ObjectReply PageStoredItems(const io::Json& items,
                            const ItemViewOptions& options,
                            StoredItemView view = StoredItemView::kInputList);
// The hook sees just the selected range in storage order, before projection.
using StoredPageAdmission =
    std::function<ObjectReply(std::span<const io::Json>)>;
ObjectReply PageStoredItems(const io::Json& items,
                            const ItemViewOptions& options, StoredItemView view,
                            const io::Json* web_content,
                            const StoredPageAdmission& admit = {});

// Stores canonical, resolved items, not generation requests. The input adapter
// resolves references and supplies IDs/status before these methods are called.
// Shape validation deliberately does not demand a completed call/result pair.
class ConversationState {
 public:
  explicit ConversationState(ObjectStore& objects,
                             OptionalMemoryLease* write_memory = nullptr)
      : objects_(objects), write_memory_(write_memory) {}
  ObjectReply Create(const io::Json& metadata, const io::Json& items,
                     const StateAccess& access, const StoredWrite& write = {});
  ObjectReply Replay(const io::Json& receipt, const io::Json& metadata,
                     const ItemViewOptions* view, const StateAccess& access,
                     OptionalMemoryLease* memory);
  ObjectReply Retrieve(const std::string& id, const StateAccess& access);
  ObjectReply Update(const std::string& id, const io::Json& metadata,
                     const StateAccess& access,
                     OptionalMemoryLease* memory = nullptr,
                     bool sdk_retry = false, const StoredWrite& write = {});
  // Deleting a conversation leaves its independently stored items available.
  ObjectReply Erase(const std::string& id, const StateAccess& access);
  ObjectReply Append(const std::string& id, const io::Json& items,
                     const ItemViewOptions& options, const StateAccess& access,
                     const StoredWrite& write = {});
  ObjectReply PlanCompaction(const std::string& id, const io::Json& metadata,
                             const io::Json& raw, const io::Json& resolved,
                             const ItemViewOptions& view,
                             const StateAccess& access,
                             ConversationCompaction* plan,
                             const StoredWrite& write = {});
  ObjectReply CommitCompaction(const ConversationCompaction& plan,
                               const io::Json& resolved_input,
                               const io::Json& sealed_item,
                               const StateAccess& access);
  // The HTTP owner holds the read reservation through the last socket write.
  ObjectReply ListItems(const std::string& id, const ItemViewOptions& options,
                        const StateAccess& access,
                        OptionalMemoryLease* memory = nullptr);
  ObjectReply RetrieveItem(const std::string& id, const std::string& item_id,
                           const ItemViewOptions& options,
                           const StateAccess& access,
                           OptionalMemoryLease* memory = nullptr);
  // Removes membership from this conversation. Other histories and references
  // to the same item are independent and are not retroactively rewritten.
  ObjectReply EraseItem(const std::string& id, const std::string& item_id,
                        const StateAccess& access);

 private:
  ObjectReply Read(const std::string& id, const StateAccess& access);
  ObjectReply AppendAtRevision(const std::string& id, const io::Json& items,
                               const ItemViewOptions& options,
                               const StateAccess& access, int64_t revision,
                               const StoredWrite& write);
  ObjectReply Publish(const std::string& id, int64_t revision, io::Json data,
                      size_t added, const StateAccess& access,
                      const StoredWrite& write, const ItemViewOptions* view,
                      OptionalMemoryLease* memory);
  ObjectStore& objects_;
  OptionalMemoryLease* write_memory_;
};

}  // namespace q4t::server
