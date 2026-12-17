#include <chrono>
#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>

#include "q4t/server/evals.h"
#include "q4t/test.h"
#include "src/server/eval_grading.h"
#include "src/server/eval_model_grading.h"
#include "src/server/object_protocol.h"

namespace q4t::server {
namespace {
using namespace std::chrono_literals;
using namespace object_detail;

Q4T_TEST(offline_eval_role_handoff) {
  const auto* folder = std::getenv("Q4T_TEST_OUTPUT_DIR");
  const auto* action = std::getenv("HANDOFF_ACTION");
  const auto* writer = std::getenv("HANDOFF_WRITER");
  Q4T_CHECK(folder && action && writer);
  const bool create = std::string_view(action) == "create";
  const bool frozen = std::string_view(writer) == "primary";
  ObjectStoreOptions settings;
  settings.directory = std::string(folder) + "/store";
  ObjectStore objects(settings);
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 12s, {}};
  auto write = [&](const std::string& path, std::string body, const char* key,
                   bool foreign = false) {
    auto selected = access;
    if (foreign) selected.scope = "client:beta";
    if (!create || foreign) body.insert(1, R"("q4t_replay_only":true,)");
    return HandleEval(objects, selected, "POST", path, body, nullptr,
                      "https://internal.example", nullptr, {key});
  };
  const auto definition = write("/v1/evals", R"({
    "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
    "testing_criteria":[{"type":"score_model","name":"Unit","model":"cpu",
      "input":[{"role":"user","content":"Grade"}],
      "pass_threshold":0.50000000000000001},
      {"type":"score_model","name":"Exact","model":"cpu",
       "input":[{"role":"user","content":"Grade"}],
       "range":[1.00000000000000001,1.00000000000000002]}]})",
                                "project");
  Q4T_CHECK(definition.http_status == (create ? 201 : 200));
  const auto* public_rules = definition.value.GetArray("testing_criteria");
  Q4T_CHECK(public_rules && public_rules->array.size() == 2);
  Q4T_CHECK(!public_rules->array[0].Has("range"));
  const auto id = definition.value.GetString("id");
  const auto path = "/v1/evals/" + id + "/runs";
  const std::string input = R"({"data_source":{"type":"jsonl","source":{
    "type":"file_content","content":[{"item":{},
    "sample":{"output_text":"792"}}]}}})";
  const auto run = write(path, input, "submit");
  Q4T_CHECK(run.http_status == (create ? 201 : 200));
  const auto foreign = write(path, input, "submit", true);
  Q4T_CHECK(foreign.http_status == 409 &&
            foreign.code == "stored_write_outcome_unknown");
  const auto listed = HandleEval(objects, access, "GET", path, {});
  Q4T_CHECK(listed.ok() && listed.value.GetArray("data") &&
            listed.value.GetArray("data")->array.size() == 1);
  ObjectRequest get;
  get.kind = ObjectKind::kEvalRun;
  get.scope = access.scope;
  get.id = run.value.GetString("id");
  Q4T_CHECK(listed.value.GetArray("data")->array[0].GetString("id") == get.id);
  const auto raw = objects.Execute(get, access.deadline);
  Q4T_CHECK(raw.ok() && raw.value.Find("data"));
  const auto* saved = raw.value.Find("data")->GetArray("criteria");
  Q4T_CHECK(saved && saved->array.size() == 2);
  const auto& grader = saved->array.front();
  Q4T_CHECK(grader.Has("range") == frozen);
  const auto range = eval_detail::ParseScoreRange(grader);
  Q4T_CHECK(range && OutputJson(range->minimum) == "0" &&
            OutputJson(range->maximum) == "1");
  Q4T_CHECK(saved->array[1].Find("range") &&
            OutputJson(*saved->array[1].Find("range")) ==
                "[1.00000000000000001,1.00000000000000002]");
  Json half;
  Q4T_CHECK(io::ParseJson("0.5", &half, true));
  Q4T_CHECK(!eval_detail::PassingScore(grader, half));
  Q4T_CHECK(grader.Find("pass_threshold") &&
            eval_detail::PassingScore(grader, *grader.Find("pass_threshold")));
  std::cout << OutputJson(Object(
                   {{"definition", String(id)},
                    {"run", String(get.id)},
                    {"status", Number(run.http_status)},
                    {"other", Number(foreign.http_status)},
                    {"count", Number(1)},
                    {"stored", *saved},
                    {"effective", Array({range->minimum, range->maximum})},
                    {"half_passed",
                     Boolean(eval_detail::PassingScore(grader, half))}}))
            << '\n';
  return true;
}
}  // namespace
}  // namespace q4t::server
