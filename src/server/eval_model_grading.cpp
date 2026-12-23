#include "eval_model_grading.h"

#include <algorithm>
#include <string_view>
#include <vector>

#include "eval_grading.h"
#include "eval_run_state.h"
#include "q4t/server/schema_decimal.h"

namespace q4t::server::eval_detail {
namespace {
using namespace object_detail;

bool AtMost(std::string_view low, std::string_view high) {
  SchemaDecimal a, b;
  return SchemaDecimal::Parse(low, &a) && SchemaDecimal::Parse(high, &b) &&
         a.Compare(b) <= 0;
}

Json RecordSchema(Json properties, Json required) {
  return Object({{"type", String("object")},
                 {"properties", std::move(properties)},
                 {"required", std::move(required)},
                 {"additionalProperties", Boolean(false)}});
}

ObjectReply ValidateLabels(const Json& grader, const std::string& field) {
  const auto* labels = grader.GetArray("labels");
  if (!labels || labels->array.empty())
    return BadInput(field + ".labels", "Expected at least one label");
  const auto* passing = grader.GetArray("passing_labels");
  if (!passing)
    return BadInput(field + ".passing_labels", "Expected an array of labels");
  std::vector<std::string_view> choices;
  choices.reserve(labels->array.size());
  for (const auto& label : labels->array) {
    if (!label.IsString())
      return BadInput(field + ".labels", "Expected string labels");
    choices.push_back(label.str);
  }
  std::sort(choices.begin(), choices.end());
  for (const auto& value : passing->array) {
    if (!value.IsString() ||
        !std::binary_search(choices.begin(), choices.end(), value.str))
      return BadInput(field + ".passing_labels",
                      "Passing label is outside the declared labels");
  }
  return {};
}

ObjectReply GraderSource(const Json& criterion, const ScoreRange& range,
                         Json* source) {
  const bool label = criterion.GetString("type") == "label_model";
  const auto* input = criterion.GetArray("input");
  if (!input) return InvalidRecord();
  auto messages = *input, options = Object(), schema = Object();
  const auto* params = criterion.Find("sampling_params");
  if (params)
    for (const auto& [key, value] : params->object)
      Set(&options,
          key == "max_completions_tokens" ? "max_completion_tokens" : key,
          value);
  if (label) {
    auto valid = ValidateLabels(criterion, "testing_criteria");
    if (!valid.ok()) return valid;
    const auto* labels = criterion.GetArray("labels");
    schema = RecordSchema(Object({{"label", Object({{"type", String("string")},
                                                    {"enum", *labels}})}}),
                          Array({String("label")}));
  } else {
    auto score = Object({{"type", String("number")},
                         {"minimum", range.minimum},
                         {"maximum", range.maximum}});
    auto text = Object({{"type", String("string")}});
    auto step =
        RecordSchema(Object({{"description", text}, {"conclusion", text}}),
                     Array({String("description"), String("conclusion")}));
    schema =
        RecordSchema(Object({{"result", std::move(score)},
                             {"steps", Object({{"type", String("array")},
                                               {"items", std::move(step)}})}}),
                     Array({String("result"), String("steps")}));
  }
  auto format = Object({{"type", String("json_schema")},
                        {"name", String(label ? "eval_label" : "eval_score")},
                        {"schema", std::move(schema)},
                        {"strict", Boolean(true)}});
  Set(&options, "text", Object({{"format", std::move(format)}}));
  const char* instruction =
      label ? "Classify the sample according to the provided grading "
              "instructions. Return a JSON object containing the chosen label."
            : "Grade the sample according to the provided grading "
              "instructions. Return a JSON object with a numeric result and a "
              "list of grading steps.";
  messages.array.insert(messages.array.begin(),
                        Object({{"role", String("developer")},
                                {"content", String(instruction)}}));
  *source =
      Object({{"type", String("responses")},
              {"model", String(criterion.GetString("model"))},
              {"input_messages", Object({{"type", String("template")},
                                         {"template", std::move(messages)}})},
              {"sampling_params", std::move(options)}});
  return {};
}

ObjectReply ReadGrade(const Json& criterion, const ScoreRange& range,
                      const Json& sample, Json* out) {
  const auto* value = sample.Find("output_json");
  if (!value || !value->IsObject() ||
      sample.GetString("finish_reason") != "stop")
    return BadInput(
        "sample", "Grading model did not produce a complete structured result");
  const auto type = criterion.GetString("type");
  Json score;
  bool passed = false;
  if (type == "label_model") {
    const auto* chosen = value->Find("label");
    if (!chosen || !chosen->IsString())
      return BadInput("sample", "Missing grader label");
    auto contains = [&](const char* key) {
      const auto* labels = criterion.GetArray(key);
      return labels &&
             std::any_of(labels->array.begin(), labels->array.end(),
                         [&](const Json& v) { return v.str == chosen->str; });
    };
    if (!contains("labels"))
      return BadInput("sample", "Grading model returned an unknown label");
    passed = contains("passing_labels");
    score = Number(passed ? 1 : 0);
  } else {
    const auto* actual = value->Find("result");
    if (!range.Contains(actual) || !value->GetArray("steps"))
      return BadInput("sample", "Invalid model grader score");
    score = *actual;
    passed = PassingScore(criterion, score);
  }
  *out = Object({{"type", String(type)},
                 {"name", String(criterion.GetString("name"))},
                 {"score", std::move(score)},
                 {"passed", Boolean(passed)},
                 {"sample", *value}});
  return {};
}
}  // namespace

bool ScoreRange::Contains(const io::Json* score) const {
  if (!score || !score->IsNumber()) return false;
  const auto actual = OutputJson(*score);
  return AtMost(OutputJson(minimum), actual) &&
         AtMost(actual, OutputJson(maximum));
}

std::optional<ScoreRange> ParseScoreRange(const io::Json& criterion) {
  const auto* range = criterion.Find("range");
  if (!range)
    return ScoreRange{object_detail::Number(0), object_detail::Number(1)};
  if (!range->IsArray() || range->array.size() != 2) return std::nullopt;
  const auto& low = range->array[0];
  const auto& high = range->array[1];
  if (!low.IsNumber() || !high.IsNumber() ||
      !AtMost(OutputJson(low), OutputJson(high)))
    return std::nullopt;
  return ScoreRange{low, high};
}

ObjectReply ValidateModelCriteria(const io::Json& criteria,
                                  io::Json* run_criteria) {
  if (run_criteria) *run_criteria = criteria;
  for (size_t i = 0; i < criteria.array.size(); ++i) {
    const auto& grader = criteria.array[i];
    const auto type = grader.GetString("type");
    if (const auto* threshold = grader.Find("pass_threshold")) {
      SchemaDecimal decimal;
      if (!threshold->IsNumber() ||
          !SchemaDecimal::Parse(OutputJson(*threshold), &decimal))
        return BadInput(
            "testing_criteria[" + std::to_string(i) + "].pass_threshold",
            "Expected a supported finite decimal threshold");
    }
    if (type == "label_model") {
      auto valid =
          ValidateLabels(grader, "testing_criteria[" + std::to_string(i) + "]");
      if (!valid.ok()) return valid;
    }
    if (type != "score_model") continue;
    const auto range = ParseScoreRange(grader);
    if (!range)
      return BadInput("testing_criteria[" + std::to_string(i) + "].range",
                      "Expected two ordered, finite score endpoints");
    if (run_criteria && !grader.Has("range"))
      object_detail::Set(
          &run_criteria->array[i], "range",
          object_detail::Array({range->minimum, range->maximum}));
  }
  return {};
}

bool PassingScore(const io::Json& criterion, const io::Json& score) {
  const auto* threshold = criterion.Find("pass_threshold");
  // Similarity requires an explicit threshold on the wire. Preserve the
  // internal zero default for legacy callers and the half-point default for
  // Python and model graders.
  const auto fallback =
      criterion.GetString("type") == "text_similarity" ? "0" : "0.5";
  return AtMost(threshold ? OutputJson(*threshold) : fallback,
                OutputJson(score));
}

io::Json FailedModelGrade(const io::Json& criterion, const ObjectReply& error) {
  using namespace object_detail;
  return Object({{"name", String(criterion.GetString("name"))},
                 {"type", String(criterion.GetString("type"))},
                 {"score", Number(0)},
                 {"passed", Boolean(false)},
                 {"error", Object({{"code", String(error.code)},
                                   {"message", String(error.message)}})}});
}

bool CosineCriterion(const Json& criterion) {
  return criterion.GetString("type") == "text_similarity" &&
         criterion.GetString("evaluation_metric") == "cosine";
}

bool ModelCriterion(const Json& criterion) {
  const auto type = criterion.GetString("type");
  return type == "label_model" || type == "score_model" ||
         CosineCriterion(criterion);
}

void RecordModelUsage(Json* resource, const Json& sample) {
  auto& usage = Field(*resource, "per_model_usage");
  if (usage.IsNull()) usage = Array();
  const auto name = sample.GetString("model");
  auto used = std::find_if(
      usage.array.begin(), usage.array.end(),
      [&](const Json& v) { return v.GetString("model_name") == name; });
  if (used == usage.array.end()) {
    usage.array.push_back(Object({{"model_name", String(name)}}));
    used = std::prev(usage.array.end());
  }
  Set(&*used, "invocation_count", Number(used->GetInt("invocation_count") + 1));
  const auto& actual = *sample.Find("usage");
  for (const auto* key :
       {"prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens"})
    Set(&*used, key, Number(used->GetInt(key) + actual.GetInt(key)));
}

void ClearModelGrades(Json& data) {
  std::erase_if(data.object, [](const auto& f) {
    return f.first == "grading_row" || f.first == "model_results";
  });
}

ObjectReply AdvanceModelGrade(ObjectStore& objects, const StateAccess& access,
                              SamplingOwner* owner, ObjectRequest& write,
                              Json& resource, const Json& row,
                              ObjectRequest* consumed) {
  const auto* criteria = write.data.GetArray("criteria");
  if (!criteria) return InvalidRecord();
  auto* saved = write.data.Find("model_results");
  if (!saved) {
    if (std::none_of(criteria->array.begin(), criteria->array.end(),
                     ModelCriterion))
      return {};
    Set(&write.data, "grading_row", row);
    Set(&write.data, "model_results", Object());
  } else {
    if (!saved->IsObject()) return InvalidRecord();
    size_t index = 0;
    while (index < criteria->array.size() &&
           (!ModelCriterion(criteria->array[index]) ||
            saved->Has(std::to_string(index))))
      ++index;
    if (index == criteria->array.size()) return {};
    if (!owner)
      return Error(503, "eval_sample_unavailable",
                   "Model grader owner is unavailable");
    const auto criterion = criteria->array[index];
    Json source, jury = row, grade;
    ObjectReply result;
    const bool cosine = CosineCriterion(criterion);
    const auto range = ParseScoreRange(criterion);
    if (cosine) {
      result = GradeCosine(criterion, row, owner->embed, &grade, &resource);
    } else if (!range) {
      result = BadInput("testing_criteria.range",
                        "Expected two ordered, finite score endpoints");
    } else {
      result = GraderSource(criterion, *range, &source);
      if (result.ok())
        result =
            SampleRow(objects, access, *owner, write, source, &jury, consumed);
    }
    const bool terminal_embedding_error =
        cosine && (result.code == "eval_embedding_invalid" ||
                   result.code == "deadline_exceeded");
    if (!result.ok() && !terminal_embedding_error &&
        (result.commit_unknown || result.http_status == 409 ||
         result.http_status == 429 || result.http_status == 499 ||
         result.http_status >= 500))
      return result;
    if (result.ok() && result.http_status == 202) return result;
    if (result.ok() && !cosine) {
      const auto& sample = *jury.Find("sample");
      RecordModelUsage(&resource, sample);
      result = ReadGrade(criterion, *range, sample, &grade);
    }
    if (!result.ok()) grade = FailedModelGrade(criterion, result);
    Set(&Field(write.data, "model_results"), std::to_string(index),
        std::move(grade));
  }
  Set(&write.data, "resource", resource);
  // The row checkpoint consumes only this exact private child. Retrying an
  // uncertain receipt always reads the parent before requesting inference.
  ClearSampling(write.data);
  std::vector<ObjectRequest> changes{write};
  if (!consumed->id.empty()) changes.push_back(*consumed);
  auto checkpoint =
      objects.ExecuteBatch(changes, access.deadline, access.cancelled);
  if (checkpoint.ok()) checkpoint.http_status = 202;
  return checkpoint;
}
}  // namespace q4t::server::eval_detail
