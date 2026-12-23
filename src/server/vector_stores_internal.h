#pragma once

#include <span>

#include "object_protocol.h"
#include "q4t/server/vector_stores.h"
#include "stored_read.h"

namespace q4t::server::vector_store_detail {
using namespace object_detail;
inline constexpr std::string_view kStore = "q4t.vector_store.v1";
inline constexpr std::string_view kMember = "q4t.vector_store_file.v1";
ObjectReply Invalid(std::string message, std::string param = {});
ObjectReply Corrupt();
ObjectReply Expired();
ObjectReply Result(Json value);
bool Retry(const ObjectReply& reply);
bool Live(const Json& data);
ObjectRequest Write(const BinaryAccess& access, ObjectKind kind,
                    const std::string& id, int64_t revision, Json data,
                    int64_t mutate_before = 0);
const Json* Edge(const Json& data, const std::string& file_id);
bool ValidateStore(const Json& record);
int64_t SearchRevision(const Json& record);
bool ValidateMember(const Json& record, const Json& store);
Json PublicStore(const Json& data);
void Summarize(Json* data);
void Activity(Json* data);
ObjectReply Fields(const Json& request, bool creating);
ObjectReply PrepareMember(ObjectStore& objects, const BinaryAccess& access,
                          const std::string& id, const Json& request,
                          int64_t created_at, Json* data, Json* edge);
ObjectReply MatchClaim(const Json& data, const VectorIngestionClaim& claim,
                       bool require_live);
// A single high-water reservation spans all stores in one query. Temporary
// index buffers and parent rows can be reused. The candidate set survives
// until ranking, even when every individual IPC reply is small.
class ReadBudget {
 public:
  explicit ReadBudget(OptionalMemoryLease* memory)
      : memory_(responses_detail::ReadLease(local_, memory)) {}
  ObjectReply Parent(const Json& store);
  ObjectReply Snapshot(uint64_t metadata, uint64_t payload);
  ObjectReply Chunks(const VectorIndex& index, const Json& attributes);
  ObjectReply Content(const Json& text);
  ObjectReply Search(const VectorSearchPlan& plan,
                     std::span<const VectorSearchChunk> chunks);

 private:
  ObjectReply Admit(uint64_t transient);
  std::optional<OptionalMemoryLease> local_;
  OptionalMemoryLease* memory_;
  uint64_t retained_ = 0;
  uint64_t parent_ = 0;
  uint64_t index_ = 0;
};

// A page can combine many individually small object replies. Account for
// the parent across child reads and the selected public rows across IPC.
class PageBudget {
 public:
  explicit PageBudget(OptionalMemoryLease* memory)
      : memory_(responses_detail::ReadLease(local_, memory)) {}
  ObjectReply RetainParent(const Json& parent);
  ObjectReply Add(const Json& item);

 private:
  ObjectReply Admit();
  std::optional<OptionalMemoryLease> local_;
  OptionalMemoryLease* memory_;
  responses_detail::ReadFootprint cost_{8 * sizeof(Json), 384};
};

// Selected rows borrow from the validated, immutable snapshot.
ObjectReply SelectFilePage(std::span<const Json> rows, const Json& page,
                           std::vector<const Json*>* selected, bool* more);
ObjectReply FilePage(Json items, bool more);
}  // namespace q4t::server::vector_store_detail
