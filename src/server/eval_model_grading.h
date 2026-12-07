#pragma once

#include <optional>

#include "eval_sampling.h"

namespace q4t::server::eval_detail {
struct ScoreRange {
  io::Json minimum;
  io::Json maximum;

  bool Contains(const io::Json* score) const;
};
std::optional<ScoreRange> ParseScoreRange(const io::Json& criterion);
// A run stores the effective ranges so another worker can resume it without
// consulting the issuing server's defaults. Keep the public criteria intact.
ObjectReply ValidateModelCriteria(const io::Json& criteria,
                                  io::Json* run_criteria = nullptr);
bool PassingModelScore(const io::Json& criterion, const io::Json& score);
io::Json FailedModelGrade(const io::Json& criterion, const ObjectReply& error);
bool CosineCriterion(const io::Json& criterion);
bool ModelCriterion(const io::Json& criterion);
void RecordModelUsage(io::Json* resource, const io::Json& sample);
// Advances one model criterion. HTTP 202 means resume from the durable run;
// HTTP 200 means all model grades are available for the final row transaction.
ObjectReply AdvanceModelGrade(ObjectStore& objects, const StateAccess& access,
                              SamplingOwner* owner, ObjectRequest& write,
                              io::Json& resource, const io::Json& row,
                              ObjectRequest* consumed);
void ClearModelGrades(io::Json& data);
}  // namespace q4t::server::eval_detail
