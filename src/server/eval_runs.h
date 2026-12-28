#pragma once

#include <span>

#include "q4t/server/application_routes.h"
#include "q4t/server/evals.h"

namespace q4t::server {
class ResponsesJobs;
class StoredWrite;
}
namespace q4t::server::eval_detail {
// Object-store reservations end at IPC decode. One HTTP view can retain
// resources from many separate reads until its final byte has been sent.
class ReadView {
 public:
  explicit ReadView(OptionalMemoryLease* memory) : memory_(memory) {}
  ObjectReply Index(size_t count, size_t id_bytes);
  ObjectReply Add(const io::Json& item, std::string_view report_base = {});

 private:
  ObjectReply Admit();
  OptionalMemoryLease* memory_;
  size_t max_id_ = 0;
  uint64_t index_ = 0;
  uint64_t tree_ = 8 * sizeof(io::Json);
  uint64_t wire_ = 384;
};

struct SamplingOwner;
bool ReplaysStoredTrajectory(const io::Json& source);
// Prepare a fresh sample only. A retry reuses its saved request and indexes.
ObjectReply AlignStoredChatSnapshots(const io::Json& source, io::Json* row);
std::string RenderRunReport(const io::Json& run);
void ProjectRun(io::Json* run, std::string_view base);
ObjectReply PublishStoredRun(ObjectStore& objects, const StateAccess& access,
                             const io::Json& config, const io::Json& query,
                             ObjectRequest run,
                             std::span<const ObjectRequest> parents);
ObjectReply RunRequest(ObjectStore& objects, const StateAccess& access,
                       const EvalRoute& route, std::string_view method,
                       std::string_view query, const std::string& body,
                       ResponsesJobs* jobs, std::string_view report_base,
                       ReadView& view, const io::Json& input,
                       const StoredWrite& write);
ObjectReply RemoveChildren(ObjectStore& objects, const StateAccess& access,
                           ObjectRequest* parent, io::Json* record,
                           ResponsesJobs* jobs);
ObjectReply ResumeRunDeletion(ObjectStore& objects, const StateAccess& access,
                              const io::Json& record, ResponsesJobs* jobs);
ObjectReply AdvanceRun(ObjectStore& objects, const StateAccess& access,
                       const io::Json& record, SamplingOwner* owner = nullptr);
}  // namespace q4t::server::eval_detail
