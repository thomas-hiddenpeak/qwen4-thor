#pragma once

#include "eval_run_state.h"

namespace q4t::server::eval_detail {
// Only the sampling tool declarations and the projected sample carry these
// fields. User datasets, templates and grader results are application data.
void CleanEvalResource(Json& resource);
ObjectReply ProtectEvalRun(ObjectStore& objects, const StateAccess& access,
                           ObjectRequest& run);
ObjectReply BindEvalSamplingTools(ObjectStore& objects,
                                  const StateAccess& access,
                                  const ObjectRequest& run, Json& source);
void RetireEvalToolCredentials(Json& data);
}  // namespace q4t::server::eval_detail
