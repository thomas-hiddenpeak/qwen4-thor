#pragma once

#include "eval_runs.h"
#include "q4t/server/responses_jobs.h"

namespace q4t::server::eval_detail {
struct SamplingOwner {
  ClientAdmission& clients;
  ClientIdentity client;
  ResponsesJobs& jobs;
  const ChatPlanConfig& config;
  std::function<ObjectReply(const io::Json&)> embed = {};
};
ObjectReply ProjectEvalSample(const io::Json& response, const io::Json& request,
                              io::Json* sample);
ObjectReply SamplingRequest(const io::Json& source, const io::Json& row,
                            const ChatPlanConfig& config, io::Json* request);
// 202 means the row is durably coupled to a pending native model response.
ObjectReply SampleRow(ObjectStore& objects, const StateAccess& access,
                      SamplingOwner& owner, ObjectRequest& write,
                      const io::Json& source, io::Json* row,
                      ObjectRequest* consumed, bool sampling_source = false);
void ClearSampling(io::Json& data);
ObjectReply ReleaseSampling(ObjectStore& objects, const StateAccess& access,
                            ResponsesJobs* jobs, ObjectRequest& parent);
}  // namespace q4t::server::eval_detail
