#include "hosted_shell_fixture.h"
#include "q4t/server/responses_api.h"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <thread>

#include "../src/server/responses_json.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/containers.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/http_request.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_python.h"
#include "q4t/server/responses_web_search.h"
#include "q4t/server/speech_output.h"
#include "q4t/server/stored_write.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
namespace fs = std::filesystem;
Json Parse(const std::string& text) {
  Json result;
  if (!q4t::io::ParseJson(text, &result, true))
    throw std::runtime_error("Response API fixture JSON");
  return result;
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s: %s\n", result.code.c_str(),
                 result.message.c_str());
  return result.ok();
}
StateAccess Access() { return {"client:cpu-a", Clock::now() + 5s, {}}; }
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto root = fs::absolute(output ? output : ".q4t-work/response-api");
    fs::create_directories(root);
    auto name = (root / "api-XXXXXX").string();
    if (!mkdtemp(name.data())) throw std::runtime_error("Response API fixture");
    options.directory = name + "/objects";
  }
};
bool Begin(ResponsesExecution* run, std::string* wire,
           const std::string& extra = "") {
  ChatPlanConfig config;
  config.model = "cpu";
  return Ok(run->Prepare(
             Parse(
                 R"({"input":"first question","reasoning":{"effort":"none"},)"
                 R"("stream":true,"stream_options":{"include_obfuscation":false})" +
                 extra + "}"),
             config, Access(), 42)) &&
         Ok(run->Begin(wire));
}
bool Finish(ResponsesExecution* run, std::string* wire) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "actual response";
  std::string part;
  if (!run->Append(delta, "null", &part)) return false;
  *wire += part;
  if (!Ok(run->Finish(false, 0, {5, 0, 2, 0}, 43, &part))) return false;
  *wire += part;
  return true;
}

Q4T_TEST(responses_api_cancel_route_and_owner_boundary) {
  ResponsesReadPlan plan;
  const auto path = "/v1/responses/resp_1/cancel";
  Q4T_CHECK(Ok(PlanResponsesRead("POST", path, "", &plan)));
  Q4T_CHECK(plan.operation == ResponsesReadPlan::Operation::kCancel);
  Q4T_CHECK(ResponsesMethodAllowed("POST", path));
  Q4T_CHECK(!ResponsesMethodAllowed("GET", path));
  Q4T_CHECK(PlanResponsesRead("GET", path, "", &plan).http_status == 405);
  Q4T_CHECK(PlanResponsesRead("POST", path, "{}", &plan).http_status == 400);
  Q4T_CHECK(PlanResponsesRead("POST", std::string(path) + "?x=1", "", &plan)
                .http_status == 400);
  Q4T_CHECK(ClassifyHttpConnection("POST", path) ==
            HttpConnectionClass::kControl);
  Q4T_CHECK(ClassifyHttpConnection("GET", "/v1/responses/resp_1?stream=true") ==
            HttpConnectionClass::kObservation);
  Q4T_CHECK(ClassifyHttpConnection("DELETE", "/v1/responses/resp_1") ==
            HttpConnectionClass::kObservation);
  Q4T_CHECK(ClassifyHttpConnection("GET", path) ==
            HttpConnectionClass::kBusiness);
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesReplay replay;
  Q4T_CHECK(Ok(PlanResponsesRead("POST", path, "", &plan)));
  Q4T_CHECK(ReadResponsesState(objects, plan, Access(), &replay).code ==
            "response_executor_required");
  Q4T_CHECK(!std::filesystem::exists(f.options.directory));
  return true;
}
ObjectReply Read(ObjectStore& objects, std::string method, std::string target,
                 ResponsesReplay* replay = nullptr,
                 StateAccess access = Access()) {
  ResponsesReadPlan plan;
  auto result = PlanResponsesRead(method, target, "", &plan);
  if (!result.ok()) return result;
  ResponsesReplay local;
  return ReadResponsesState(objects, plan, access, replay ? replay : &local);
}

Q4T_TEST(responses_hosted_shell_streams_real_commands_and_resumes) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  auto request = Parse(R"({"input":"inspect data","store":true,"stream":true,
      "stream_options":{"include_obfuscation":false},
      "tools":[{"type":"shell"}],"tool_choice":{"type":"shell"}})");
  ResponsesExecution run(objects);
  auto prepared = run.Prepare(request, config, Access(), 42);
  if (!prepared.ok()) {
    Q4T_CHECK(!HasHostedShell() && prepared.http_status == 503 &&
              prepared.value.GetString("param") == "tools[0].environment");
    return true;
  }
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_check", kShellToolName, R"json({
    "commands":["printf abc; printf SECRET > data; v=$(printf HIDDEN); sleep 0.32; printf xyz; exit 7",
                "cat data | wc -c; printf ok >&2","printf '上海🚀abcd'"],
    "max_output_length":5})json"};
  Q4T_CHECK(run.Append(delta, "null", &wire) && run.PendingShell());
  std::string frames;
  Clock::time_point first, last;
  Q4T_CHECK(Ok(run.RunShell(1, [&](const std::string& part) {
    frames += part;
    if (part.find(R"("stdout":"abc")") != part.npos) first = Clock::now();
    if (part.find("response.shell_call_output_content.done") != part.npos &&
        last == Clock::time_point{})
      last = Clock::now();
    return true;
  })));
  Q4T_CHECK(first != Clock::time_point{} && last - first >= 200ms);
  Q4T_CHECK(!run.PendingShell());
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(20, config, {}, &next)));
  Q4T_CHECK(Finish(&run, &wire));
  auto response = Read(objects, "GET", "/v1/responses/" + run.Id());
  Q4T_CHECK(Ok(response));
  const auto& items = response.value.GetArray("output")->array;
  Q4T_CHECK(items.size() == 3 && items[0].GetString("type") == "shell_call" &&
            items[1].GetString("type") == "shell_call_output" &&
            items[0].GetString("call_id") == items[1].GetString("call_id") &&
            items[0].Find("environment")->GetString("type") ==
                "container_reference" &&
            items[0].GetString("status") == "completed" &&
            items[1].GetString("status") == "completed" &&
            items[1].GetInt("max_output_length") == 5);
  const auto& rows = items[1].GetArray("output")->array;
  Q4T_CHECK(rows.size() == 3 && rows[0].GetString("stdout") == "abcxy" &&
            rows[0].Find("outcome")->GetInt("exit_code") == 7 &&
            rows[1].GetString("stdout") == "6\n" &&
            rows[1].GetString("stderr") == "ok" &&
            rows[2].GetString("stdout") == "上海🚀ab");
  const auto container =
      items[0].Find("environment")->GetString("container_id");
  auto commands =
      Parse(R"(["printf partial; printf dirty > temp; sleep 1; printf late",
                           "printf 'next command'"])");
  auto partial = ExecuteContainerShell(
      objects, Access(), container, commands, 300, {},
      [](size_t, const Json&) { return true; }, 12, 90);
  Q4T_CHECK(Ok(partial));
  const auto& timed = partial.value.GetArray("output")->array;
  Q4T_CHECK(timed.size() == 2 && timed[0].GetString("stdout") == "partial" &&
            timed[0].Find("outcome")->GetString("type") == "timeout" &&
            timed[1].GetString("stdout") == "next command" &&
            timed[1].Find("outcome")->GetInt("exit_code", -1) == 0);
  auto persisted =
      ExecuteContainerShell(objects, Access(), container,
                            Parse(R"(["cat data; test ! -e temp"])"), 100);
  Q4T_CHECK(Ok(persisted));
  const auto& stored = persisted.value.GetArray("output")->array.front();
  Q4T_CHECK(stored.GetString("stdout") == "SECRET" &&
            stored.Find("outcome")->GetInt("exit_code", -1) == 0);
  auto foreign = Access();
  foreign.scope = "client:other";
  Q4T_CHECK(ExecuteContainerShell(objects, foreign, container, commands, 50)
                .http_status == 404);
  return true;
}

Q4T_TEST(responses_hosted_shell_cites_only_scoped_files_in_stored_output) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  auto request = Parse(R"({"input":"make a report","store":true,"stream":true,
      "tools":[{"type":"shell"}],"tool_choice":{"type":"shell"}})");
  ResponsesExecution run(objects);
  auto prepared = run.Prepare(request, config, Access(), 42);
  if (!prepared.ok()) {
    Q4T_CHECK(!HasHostedShell() && prepared.http_status == 503);
    return true;
  }
  std::string wire;
  ResponseDelta call;
  call.kind = ResponseDelta::Kind::kTool;
  call.call = {0, "call_file", kShellToolName,
               R"({"commands":["printf report > '报告 a.txt'"]})"};
  Q4T_CHECK(Ok(run.Begin(&wire)) && run.Append(call, "null", &wire) &&
            Ok(run.RunShell(1, [](const auto&) { return true; })));
  ResponsesGenerationPlan next;
  ResponseDelta text;
  text.kind = ResponseDelta::Kind::kContent;
  text.text = "证😀(sandbox:/mnt/data/报告%20a.txt) (sandbox:/mnt/data/none)";
  Q4T_CHECK(Ok(run.ContinueFileSearch(20, config, {}, &next)) &&
            run.Append(text, "null", &wire) && run.CiteContainerFiles(&wire) &&
            wire.find("response.output_text.annotation.added") != wire.npos &&
            wire.find("blob_sha256") == wire.npos &&
            run.CiteContainerFiles(&wire) && wire.empty() &&
            Ok(run.Finish(false, 0, {5, 0, 2, 0}, 43, &wire)));
  auto stored = Read(objects, "GET", "/v1/responses/" + run.Id());
  Q4T_CHECK(Ok(stored));
  const auto& items = stored.value.GetArray("output")->array;
  const auto& refs =
      items.back().GetArray("content")->array[0].GetArray("annotations")->array;
  const auto owner =
      items.front().Find("environment")->GetString("container_id");
  Q4T_CHECK(refs.size() == 1 && refs[0].GetString("container_id") == owner &&
            refs[0].GetString("filename") == "报告 a.txt" &&
            refs[0].GetInt("start_index") == 3);
  const auto path =
      "/v1/containers/" + owner + "/files/" + refs[0].GetString("file_id");
  auto file = HandleContainers(objects, Access(), "GET", path, "");
  auto other = Access();
  other.scope = "client:other";
  Q4T_CHECK(Ok(file) && file.value.GetString("source") == "assistant" &&
            file.value.GetString("path") == "/mnt/data/报告 a.txt" &&
            HandleContainers(objects, other, "GET", path, "").http_status ==
                404);
  return true;
}

Q4T_TEST(responses_interpreter_outputs_follow_each_readers_include) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  const auto check_call = [&](bool include, bool failed) {
    ResponsesExecution run(objects);
    auto request = Parse(R"({"input":"calculate","stream":true,"store":true,
      "tools":[{"type":"code_interpreter","container":{"type":"auto"}}],
      "tool_choice":{"type":"code_interpreter"}})");
    if (include)
      request.object.emplace_back(
          "include", Parse(R"(["code_interpreter_call.outputs"])"));
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    ResponseDelta call;
    call.kind = ResponseDelta::Kind::kTool;
    call.call = {0, "call_calc", kPythonToolName,
                 failed ? R"({"code":"1 / 0"})"
                        : R"json({"code":"print(6 * 7)"})json"};
    Q4T_CHECK(run.Append(call, "null", &wire));
    std::string item_events;
    bool stored_running = false;
    Q4T_CHECK(Ok(run.RunPython(1, [&](const std::string& part) {
      item_events += run.PublicWire(part);
      if (part.find("response.code_interpreter_call.interpreting") !=
          part.npos) {
        auto saved = Read(objects, "GET", "/v1/responses/" + run.Id());
        const auto* output = saved.value.GetArray("output");
        stored_running =
            saved.ok() && output && output->array.size() == 1 &&
            output->array[0].GetString("status") == "interpreting" &&
            output->array[0].Find("outputs") &&
            output->array[0].Find("outputs")->IsNull();
      }
      return true;
    })));
    Q4T_CHECK(stored_running);
    ResponsesGenerationPlan next;
    Q4T_CHECK(Ok(run.ContinueFileSearch(20, config, {}, &next)));
    ResponseDelta text;
    text.kind = ResponseDelta::Kind::kContent;
    text.text = "calculated";
    Q4T_CHECK(run.Append(text, "null", &wire));
    Q4T_CHECK(Ok(run.Finish(false, 0, {12, 0, 4, 0}, 43, &wire)));
    const auto& canonical =
        run.Output().Snapshot().GetArray("output")->array[0];
    const auto* logs = canonical.GetArray("outputs");
    Q4T_CHECK(logs && logs->array.size() == 1);
    Q4T_CHECK(canonical.GetString("status") ==
              (failed ? "failed" : "completed"));
    const auto content = logs->array[0].GetString("logs");
    Q4T_CHECK(failed ? content.find("ZeroDivisionError") != content.npos
                     : content == "42\n");
    const auto log_field = failed ? "ZeroDivisionError" : R"("logs":"42\n")";
    Q4T_CHECK((item_events.find(log_field) != item_events.npos) == include);
    Q4T_CHECK((run.PublicWire(wire).find(log_field) != wire.npos) == include);
    const auto live = Parse(run.ResultJson());
    Q4T_CHECK(OutputJson(live) == OutputJson(run.PublicResponse()));
    const auto path = "/v1/responses/" + run.Id();
    for (bool read_logs : {false, true}) {
      const std::string query =
          read_logs ? "?include[]=code_interpreter_call.outputs" : "";
      auto get = Read(objects, "GET", path + query);
      Q4T_CHECK(Ok(get));
      const auto& stored = get.value.GetArray("output")->array[0];
      const auto* values = stored.Find("outputs");
      Q4T_CHECK(stored.GetString("id") == canonical.GetString("id") &&
                stored.GetString("code") == canonical.GetString("code") &&
                stored.GetString("status") == canonical.GetString("status") &&
                values &&
                (read_logs ? OutputJson(*values) == OutputJson(*logs)
                           : values->IsNull()));
      if (read_logs == include)
        Q4T_CHECK(OutputJson(live.GetArray("output")->array[0]) ==
                  OutputJson(stored));
      ResponsesReplay replay;
      const auto stream =
          path + query + (read_logs ? "&" : "?") + "stream=true";
      Q4T_CHECK(Ok(Read(objects, "GET", stream, &replay)));
      Q4T_CHECK(replay.terminal &&
                (replay.wire.find(log_field) != replay.wire.npos) == read_logs);
    }
    return true;
  };
  for (bool include : {false, true}) {
    Q4T_CHECK(check_call(include, false));
    Q4T_CHECK(check_call(include, true));
  }
  return true;
}

bool InterruptedDirectPython(bool cancel) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ResponsesExecution run(objects);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  auto request = Parse(R"({"input":"calculate","stream":true,"background":true,
    "include":["code_interpreter_call.outputs"],
    "tools":[{"type":"code_interpreter","container":{"type":"auto"}}],
    "tool_choice":{"type":"code_interpreter"}})");
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42, true)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  bool cancelled = false;
  run.BindCancellation(Clock::now() + 5s, [&] { return cancelled; });
  ResponseDelta call;
  call.kind = ResponseDelta::Kind::kTool;
  call.call = {0, "call_calc", kPythonToolName,
               R"json({"code":"print(42)"})json"};
  Q4T_CHECK(run.Append(call, "null", &wire));

  std::string item_id;
  std::string live;
  const auto result = run.RunPython(1, [&](const std::string& part) {
    live += run.PublicWire(part);
    if (part.find("response.code_interpreter_call.interpreting") == part.npos)
      return true;
    const auto& output = run.Output().Snapshot().GetArray("output")->array;
    Q4T_CHECK(output.size() == 1);
    item_id = output.front().GetString("id");
    if (cancel)
      cancelled = true;
    else
      Q4T_CHECK(Ok(HandleContainers(
          objects, Access(), "DELETE",
          "/v1/containers/" + output.front().GetString("container_id"), "")));
    return true;
  });
  Q4T_CHECK(!item_id.empty());
  Q4T_CHECK(result.http_status == (cancel ? 499 : 404));
  if (cancel) {
    Q4T_CHECK(Ok(run.Cancel()));
  } else {
    live += ResponsesExecution::RenderStreamError(
        &run, result.http_status, result.ClientMessage(), result.code, "");
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  const auto path =
      "/v1/responses/" + run.Id() + "?include[]=code_interpreter_call.outputs";
  const auto saved = Read(objects, "GET", path);
  Q4T_CHECK(Ok(saved));
  Q4T_CHECK(saved.value.GetString("status") ==
            (cancel ? "cancelled" : "failed"));
  if (!cancel) {
    const auto* error = saved.value.Find("error");
    Q4T_CHECK(error && error->GetString("code") == "server_error" &&
              error->GetString("type") == result.code);
  }
  const auto& items = saved.value.GetArray("output")->array;
  Q4T_CHECK(items.size() == 1 && items.front().GetString("id") == item_id);
  Q4T_CHECK(items.front().GetString("status") == "incomplete");
  Q4T_CHECK(items.front().Find("outputs") &&
            items.front().Find("outputs")->IsNull());
  ResponsesReplay replay;
  Q4T_CHECK(Ok(Read(objects, "GET", path + "&stream=true", &replay)));
  Q4T_CHECK(replay.terminal);
  for (const auto* events : {&live, &replay.wire}) {
    Q4T_CHECK(events->find("response.code_interpreter_call.interpreting") !=
              events->npos);
    Q4T_CHECK(events->find("response.code_interpreter_call.completed") ==
              events->npos);
    Q4T_CHECK(events->find("response.output_item.done") == events->npos);
  }
  return true;
}

Q4T_TEST(responses_direct_python_cancel_keeps_unfinished_item) {
  return InterruptedDirectPython(true);
}

Q4T_TEST(responses_direct_python_missing_workspace_preserves_failure) {
  return InterruptedDirectPython(false);
}

std::string Receive(int fd) {
  std::string wire;
  char bytes[4096];
  for (ssize_t n; (n = read(fd, bytes, sizeof(bytes))) > 0;)
    wire.append(bytes, n);
  return wire;
}
}  // namespace

Q4T_TEST(responses_api_query_contract_and_routes_before_storage) {
  struct Bad {
    const char* method;
    const char* path;
    int code;
  };
  const Bad cases[] = {
      {"GET", "/v1/responses", 405},
      {"POST", "/v1/responses/resp_1", 405},
      {"DELETE", "/v1/responses/resp_1/input_items", 405},
      {"GET", "/v1/responses/..", 400},
      {"GET", "/v1/responses/resp_1/missing", 404},
      {"GET", "/v1/responses-extra", 404},
      {"GET", "/v1/responses/resp_1?stream=1", 400},
      {"GET", "/v1/responses/resp_1?stream=false&stream=true", 400},
      {"GET", "/v1/responses/resp_1?starting_after=3", 400},
      {"GET", "/v1/responses/resp_1?stream=true&starting_after=-1", 400},
      {"GET", "/v1/responses/resp_1?stream=true&starting_after=1.0", 400},
      {"GET",
       "/v1/responses/resp_1?stream=true&starting_after=9007199254740992", 400},
      {"GET", "/v1/responses/resp_1?include_obfuscation=null", 400},
      {"GET", "/v1/responses/resp_1?include[]=invalid", 400},
      {"GET", "/v1/responses/resp_1?include%5B%5D=%00", 400},
      {"GET",
       "/v1/responses/"
       "resp_1?include[]=message.output_text.logprobs&include=message.output_"
       "text.logprobs",
       400},
      {"GET", "/v1/responses/resp_1?limit=2", 400},
      {"GET", "/v1/responses/resp_1/input_items?stream=true", 400},
      {"GET", "/v1/responses/resp_1/input_items?limit=0", 400},
      {"DELETE", "/v1/responses/resp_1?stream=false", 400},
  };
  for (const auto& test : cases) {
    ResponsesReadPlan plan;
    const auto result = PlanResponsesRead(test.method, test.path, "", &plan);
    if (result.http_status != test.code)
      std::fprintf(stderr, "%s: %d %s\n", test.path, result.http_status,
                   result.message.c_str());
    Q4T_CHECK(result.http_status == test.code);
  }
  Q4T_CHECK(ResponsesMethodAllowed("POST", "/v1/responses"));
  Q4T_CHECK(ResponsesMethodAllowed("GET", "/v1/responses/resp_1?stream=true"));
  Q4T_CHECK(ResponsesMethodAllowed("GET", "/v1/responses/resp_1/input_items"));
  Q4T_CHECK(
      !ResponsesMethodAllowed("POST", "/v1/responses/resp_1/input_items"));
  Q4T_CHECK(!ResponsesMethodAllowed("GET", "/v1/responses/../input_items"));
  ResponsesReadPlan plan;
  Q4T_CHECK(PlanResponsesRead("GET", "/v1/responses/resp_1", "{}", &plan)
                .http_status == 400);
  return true;
}

Q4T_TEST(responses_creation_retry_checks_original_envelope_before_state) {
  ChatPlanConfig config;
  config.model = "cpu";
  for (const char* body : {
           R"({"input":"Q"})",
           R"({"input":"Q","store":null,"stream":true})",
           R"({"input":"Q","store":true,"background":true})",
           R"({"input":"Q","store":false,"background":true})",
           R"({"input":"Q","store":false,"conversation":"conv_missing"})",
           R"({"input":"Q","store":false,"previous_response_id":"resp_x"})",
           R"({"input":"Q","store":false,"prompt":{"id":"pmpt_missing"}})",
           R"({"input":"Q","store":false,"tools":[{"type":"web_search"}]})"}) {
    const auto reply = CheckResponseCreationRetry(body, config);
    Q4T_CHECK(reply.http_status == 409 && !reply.commit_unknown &&
              reply.ClientCode() == "response_creation_outcome_unknown" &&
              !reply.value.Has("response_id"));
  }
  for (const char* body : {
           R"({"input":"Q","store":false})",
           R"({"input":"Q","store":false,"stream":true,"tools":[]})",
           R"({"store":false,"background":null,"conversation":null})"})
    Q4T_CHECK(CheckResponseCreationRetry(body, config).ok());
  const auto invalid = CheckResponseCreationRetry(
      R"({"input":"Q","store":1})", config);
  Q4T_CHECK(invalid.http_status == 400 &&
            invalid.value.GetString("param") == "store");
  Q4T_CHECK(CheckResponseCreationRetry(R"({"model":"absent"})", config)
                .http_status == 404);
  Q4T_CHECK(CheckResponseCreationRetry(R"({"store":true,"store":false})",
                                       config)
                .ClientCode() == "invalid_json");
  return true;
}

Q4T_TEST(responses_creation_receipt_reopens_and_never_recreates_deleted) {
  Fixture f;
  ChatPlanConfig config;
  config.model = "cpu";
  const std::string body =
      R"({"input":"first question","reasoning":{"effort":"none"},)"
      R"("stream":true,"stream_options":{"include_obfuscation":false},)"
      R"("include":["message.output_text.logprobs"]})";
  const auto lookup =
      body.substr(0, body.size() - 1) + R"(,"q4t_replay_only":true})";
  std::string id, target, wire;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    auto write = std::make_shared<StoredWrite>();
    Q4T_CHECK(Ok(PlanResponseCreationReceipt(objects, Access(), body, config,
                                            "key", false, write.get(),
                                            &target)));
    Q4T_CHECK(target.empty() && write->Enabled());
    Q4T_CHECK(Ok(run.Prepare(Parse(body), config, Access(), 42)));
    run.SetCreationWrite(std::move(write));
    Q4T_CHECK(Ok(run.Begin(&wire)) && Finish(&run, &wire));
    id = run.Id();
  }
  ObjectStore reopened(f.options);
  auto plan = [&](const std::string& data, bool retry = false,
                  StateAccess access = Access(), const char* key = "key") {
    StoredWrite write;
    return PlanResponseCreationReceipt(reopened, access, data, config, key,
                                       retry, &write, &target);
  };
  const auto root = "/v1/responses/" + id;
  for (const bool retry : {true, false}) {
    for (const auto& input : {lookup, body}) {
      Q4T_CHECK(Ok(plan(input, retry)));
      Q4T_CHECK(target == root + "?stream=true&include_obfuscation=false"
                                 "&include[]=message.output_text.logprobs");
      ResponsesReplay replay;
      Q4T_CHECK(Ok(Read(reopened, "GET", target, &replay)));
      Q4T_CHECK(replay.terminal && replay.wire == wire);
    }
  }
  auto other = Access();
  other.scope = "client:cpu-b";
  Q4T_CHECK(plan(lookup, false, other).code == "stored_write_outcome_unknown");
  Q4T_CHECK(target.empty());
  Q4T_CHECK(plan(body, true, Access(), "new").code ==
            "stored_write_outcome_unknown");
  Q4T_CHECK(plan(R"({"input":"changed"})").code ==
            "idempotency_key_conflict");
  config.responses_multi_agent = true;
  Q4T_CHECK(plan(lookup).code == "idempotency_key_conflict");
  config.responses_multi_agent = false;
  Q4T_CHECK(plan(R"({"input":"Q","store":false})").value.GetString("param") ==
            "store");
  Q4T_CHECK(plan(R"({"q4t_replay_only":false})").http_status == 400);
  Q4T_CHECK(plan(lookup, false, Access(), "").http_status == 400);
  Q4T_CHECK(Ok(Read(reopened, "DELETE", root)));
  Q4T_CHECK(Ok(plan(body)) && !target.empty());
  Q4T_CHECK(Read(reopened, "GET", target).http_status == 404);
  return true;
}

Q4T_TEST(responses_creation_receipt_atomic_admission_and_race) {
  Fixture f;
  ChatPlanConfig config;
  config.model = "cpu";
  const std::string body = R"({"input":"Q","stream":true})";
  auto prepare = [&](ObjectStore& objects, ResponsesExecution& run) {
    auto write = std::make_shared<StoredWrite>();
    std::string target;
    if (!Ok(PlanResponseCreationReceipt(objects, Access(), body, config, "key",
                                        false, write.get(), &target)) ||
        !target.empty() || !Ok(run.Prepare(Parse(body), config, Access(), 42)))
      return false;
    run.SetCreationWrite(std::move(write));
    return true;
  };
  f.options.max_client_objects = 1;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    std::string wire;
    Q4T_CHECK(prepare(objects, run));
    Q4T_CHECK(run.Begin(&wire).code == "object_quota_exceeded" && wire.empty());
    Q4T_CHECK(Read(objects, "GET", "/v1/responses/" + run.Id()).http_status ==
              404);
  }
  // A completed turn publishes input and output items in addition to the
  // initial Response and its receipt. Leave room for both contenders to begin.
  f.options.max_client_objects = 4;
  ObjectStore objects(f.options);
  ResponsesExecution a(objects), b(objects);
  Q4T_CHECK(prepare(objects, a) && prepare(objects, b) && a.Id() != b.Id());
  std::string first, second;
  ObjectReply x;
  std::thread contender([&] { x = a.Begin(&first); });
  auto y = b.Begin(&second);
  contender.join();
  Q4T_CHECK(x.ok() != y.ok());
  Q4T_CHECK((x.ok() ? y : x).code == "object_revision_conflict");
  Q4T_CHECK((x.ok() ? second : first).empty());
  auto& winner = x.ok() ? a : b;
  auto& loser = x.ok() ? b : a;
  Q4T_CHECK(Finish(&winner, x.ok() ? &first : &second));
  Q4T_CHECK(Read(objects, "GET", "/v1/responses/" + loser.Id()).http_status ==
            404);
  StoredWrite write;
  std::string target;
  Q4T_CHECK(Ok(PlanResponseCreationReceipt(objects, Access(), body, config,
                                          "key", true, &write, &target)));
  Q4T_CHECK(target == "/v1/responses/" + winner.Id() + "?stream=true");
  return true;
}

Q4T_TEST(responses_creation_receipt_survives_lost_worker_ack) {
  Fixture f;
  ChatPlanConfig config;
  config.model = "cpu";
  const std::string body = R"({"input":"Q"})";
  std::string id, target;
  {
    ObjectWorkerEntryForTesting("--q4t-object-worker-application-lost-ack");
    ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
    ObjectStore objects(f.options);
    auto write = std::make_shared<StoredWrite>();
    Q4T_CHECK(Ok(PlanResponseCreationReceipt(objects, Access(), body, config,
                                            "key", false, write.get(),
                                            &target)));
    ResponsesExecution run(objects);
    auto access = Access();
    access.deadline = Clock::now() + 1500ms;
    Q4T_CHECK(Ok(run.Prepare(Parse(body), config, access, 42)));
    run.SetCreationWrite(std::move(write));
    id = run.Id();
    std::string wire;
    const auto reply = run.Begin(&wire);
    Q4T_CHECK(!reply.ok() && reply.commit_unknown && wire.empty());
    const auto deadline = Access().deadline;
    while (objects.Health().pending ||
           detail::IsolatedCleanupPending(IsolatedWorkerDomain::kObjects)) {
      Q4T_CHECK(Clock::now() < deadline);
      std::this_thread::sleep_for(1ms);
    }
  }
  ObjectStore reopened(f.options);
  StoredWrite write;
  Q4T_CHECK(Ok(PlanResponseCreationReceipt(reopened, Access(), body, config,
                                          "key", true, &write, &target)));
  Q4T_CHECK(target == "/v1/responses/" + id + "?stream=false");
  const auto result = Read(reopened, "GET", target);
  Q4T_CHECK(Ok(result) && result.value.GetString("id") == id &&
            result.value.GetString("status") == "in_progress");
  return true;
}

Q4T_TEST(responses_beta_selector_preserves_commands_and_read_options) {
  for (const std::string path : {"/v1/responses", "/v1/responses/compact",
                                 "/v1/responses/input_tokens"}) {
    for (const auto* query : {"?beta=true", "?%62eta=tr%75e"}) {
      auto target = path + query;
      NormalizeResponsesPostTarget("POST", target);
      Q4T_CHECK(target == path);
    }
    for (const auto* query : {"?", "?beta=false", "?beta=true&beta=true",
                              "?beta=true&", "?beta=true&stream=true",
                              "?beta=true#fragment", "?beta=true%00"}) {
      auto target = path + query;
      NormalizeResponsesPostTarget("POST", target);
      Q4T_CHECK(target == path + query);
    }
  }
  for (const std::string path : {"/v1/embeddings", "/v1/responses-extra",
                                 "/v1/responses/resp_a/cancel"}) {
    auto target = path + "?beta=true";
    NormalizeResponsesPostTarget("POST", target);
    Q4T_CHECK(target == path + "?beta=true");
  }
  ResponsesReadPlan plan;
  const std::string root = "/v1/responses/resp_a";
  Q4T_CHECK(Ok(PlanResponsesRead("GET", root + "?starting_after=3&beta=true"
                                      "&stream=true", "", &plan)));
  Q4T_CHECK(plan.stream && plan.starting_after == 3 && plan.id == "resp_a");
  Q4T_CHECK(
      Ok(PlanResponsesRead("POST", root + "/cancel?beta=true", "", &plan)));
  Q4T_CHECK(plan.operation == ResponsesReadPlan::Operation::kCancel);
  Q4T_CHECK(Ok(PlanResponsesRead("DELETE", root + "?beta=true", "", &plan)));
  Q4T_CHECK(plan.operation == ResponsesReadPlan::Operation::kDelete);
  for (const auto* query : {"beta=false", "beta=true&%62eta=true",
                            "beta=true&bad=1", "beta=true&"}) {
    Q4T_CHECK(PlanResponsesRead("DELETE", root + "?" + query, "", &plan)
                  .http_status == 400);
  }
  return true;
}

Q4T_TEST(responses_api_body_capacity_is_charged_before_reading) {
  int fd[2];
  Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
  const std::string header =
      "POST /v1/responses HTTP/1.1\r\nHost: local\r\n"
      "Content-Length: 8192\r\n\r\n";
  Q4T_CHECK(send(fd[0], header.data(), header.size(), MSG_NOSIGNAL) > 0);
  HttpBodyBudget budget(8192);
  HttpBodyLease occupied(budget), lease(budget);
  Q4T_CHECK(occupied.Acquire(1));
  HttpRequestHeaders headers;
  std::string method, target, body;
  int status = 0;
  const bool ok = ReadHttpRequest(fd[1], &method, &target, &body, 500, &lease,
                                  &status, &headers);
  close(fd[0]);
  close(fd[1]);
  Q4T_CHECK(!ok && status == 503 && budget.Used() == 1);
  Q4T_CHECK(headers.failure == HttpReceiveFailure::kBodyCapacity);
  Q4T_CHECK(ClassifyHttpConnection("POST", target) ==
            HttpConnectionClass::kBusiness);
  return true;
}

Q4T_TEST(responses_api_history_pagination_and_scope_survive_worker_restart) {
  Fixture fixture;
  std::string id;
  {
    ObjectStore store(fixture.options);
    ResponsesExecution first(store);
    std::string wire;
    Q4T_CHECK(Begin(&first, &wire) && Finish(&first, &wire));
    ResponsesExecution second(store);
    Q4T_CHECK(Begin(&second, &wire,
                    ",\"previous_response_id\":\"" + first.Id() + '"'));
    Q4T_CHECK(Finish(&second, &wire));
    id = second.Id();
  }
  ObjectStore reopened(fixture.options);
  const auto root = "/v1/responses/" + id;
  const auto restored = Read(reopened, "GET", root);
  Q4T_CHECK(Ok(restored) && restored.value.GetString("id") == id);
  auto page = Read(reopened, "GET", root + "/input_items?order=asc&limit=1");
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  auto beta_page =
      Read(reopened, "GET", root + "/input_items?beta=true&order=asc&limit=1");
  Q4T_CHECK(Ok(beta_page) && beta_page.value.GetString("last_id") ==
                                 page.value.GetString("last_id"));
  Q4T_CHECK(page.value.GetArray("data")->array[0].GetString("role") == "user");
  auto next = Read(reopened, "GET",
                   root + "/input_items?order=asc&limit=1&after=" +
                       page.value.GetString("last_id"));
  Q4T_CHECK(Ok(next) && next.value.GetArray("data")->array[0].GetString(
                            "role") == "assistant");
  const auto last = Read(reopened, "GET",
                         root + "/input_items?order=asc&limit=1&after=" +
                             next.value.GetString("last_id"));
  Q4T_CHECK(Ok(last) && !last.value.GetBool("has_more"));
  auto stranger = Access();
  stranger.scope = "client:cpu-b";
  Q4T_CHECK(Read(reopened, "GET", root, nullptr, stranger).http_status == 404);
  Q4T_CHECK(Read(reopened, "DELETE", root, nullptr, stranger).http_status ==
            404);
  Q4T_CHECK(Read(reopened, "GET", root + "/input_items", nullptr, stranger)
                .http_status == 404);
  Q4T_CHECK(
      Read(reopened, "GET", root + "/input_items?after=unknown").http_status ==
      400);
  const auto deleted = Read(reopened, "DELETE", root);
  Q4T_CHECK(Ok(deleted) &&
            deleted.value.GetString("object") == "response.deleted");
  Q4T_CHECK(Read(reopened, "GET", root).http_status == 404);
  return true;
}

Q4T_TEST(responses_api_replay_completes_http_chunks_before_connection_reuse) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string generated;
  Q4T_CHECK(Begin(&run, &generated));
  Q4T_CHECK(run.AppendSummary("Actual summary", &generated));
  Q4T_CHECK(Finish(&run, &generated));
  const auto root = "/v1/responses/" + run.Id();
  for (const bool empty : {false, true}) {
    const auto target =
        root + "?stream=true&include_obfuscation=false" +
        (empty ? "&starting_after=" + std::to_string(*run.Sequence() - 1) : "");
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    {
      detail::HttpResponseContext http(fd[0]);
      http.SetKeepAlive(true);
      ServeResponsesState(fd[0], store, "GET", target, "", Access());
      Q4T_CHECK(http.FinishResponse());
      Q4T_CHECK(!http.FinishResponse());
    }
    {
      detail::HttpResponseContext http(fd[0]);
      http.SetKeepAlive(true);
      Q4T_CHECK(detail::SendSimple(fd[0], 200, "OK", "{}", "application/json"));
      Q4T_CHECK(http.FinishResponse());
    }
    shutdown(fd[0], SHUT_WR);
    const auto wire = Receive(fd[1]);
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(wire.find("Transfer-Encoding: chunked\r\n") != wire.npos);
    const auto boundary = wire.find("0\r\n\r\nHTTP/1.1 200 OK");
    Q4T_CHECK(boundary != wire.npos && wire.ends_with("{}"));
    Q4T_CHECK((wire.find("response.completed") != wire.npos) == !empty);
    Q4T_CHECK((wire.find("reasoning_summary_text.done") != wire.npos) ==
              !empty);
  }
  return true;
}

Q4T_TEST(responses_computer_resume_and_safety_checks_use_stored_call) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ResponsesExecution run(objects);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  auto request = Parse(R"({"input":"propose an action","stream":true,
    "reasoning":{"effort":"none"},"stream_options":{"include_obfuscation":false},
    "tools":[{"type":"computer"}],"tool_choice":{"type":"computer"}})");
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  std::string wire, part;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_ui", "q4t_builtin_computer",
                R"({"actions":[{"type":"move","x":5,"y":8}]})"};
  Q4T_CHECK(run.Append(delta, {}, &part));
  wire += part;
  Q4T_CHECK(Ok(run.Finish(false, 1, {8, 0, 5, 0}, 43, &part)));
  wire += part;
  ResponsesReplay replay;
  const auto target = "/v1/responses/" + run.Id() +
                      "?stream=true&include_obfuscation=false";
  Q4T_CHECK(Ok(Read(objects, "GET", target, &replay)));
  Q4T_CHECK(replay.terminal && replay.wire == run.PublicWire(wire));
  const auto done = replay.wire.find("event: response.output_item.done");
  Q4T_CHECK(done != replay.wire.npos);
  const auto expected = replay.wire.substr(done);
  Q4T_CHECK(Ok(Read(objects, "GET", target + "&starting_after=2", &replay)));
  Q4T_CHECK(replay.wire == expected);
  auto follow = Parse(R"({"input":[{"type":"computer_call_output",
    "call_id":"call_ui","output":{"type":"computer_screenshot",
    "file_id":"file_unavailable"}}]})");
  responses_detail::Set(&follow, "previous_response_id",
                        responses_detail::String(run.Id()));
  ResponsesExecution rejected(objects);
  auto error = rejected.Prepare(follow, config, Access(), 44);
  Q4T_CHECK(error.http_status == 400 &&
            error.value.GetString("param") ==
                "input[0].acknowledged_safety_checks");
  const auto action = run.Output().Snapshot().GetArray("output")->array.at(0);
  const auto result = follow.GetArray("input")->array.at(0);
  auto explicit_input = Parse(R"({"input":[],"store":false})");
  for (int change = 0; change < 4; ++change) {
    auto proposed = action;
    if (change == 1)
      responses_detail::Set(&proposed, "pending_safety_checks", Parse("[]"));
    if (change == 2)
      responses_detail::Set(&proposed, "actions",
                            Parse(R"([{"type":"screenshot"}])"));
    if (change == 3) {
      proposed = Parse(R"({"type":"item_reference"})");
      responses_detail::Set(&proposed, "id", *action.Find("id"));
    }
    responses_detail::Set(&explicit_input, "input",
                          responses_detail::Array({proposed, result}));
    ResponsesExecution retry(objects);
    auto check = retry.Prepare(explicit_input, config, Access(), 45);
    if (change == 1 || change == 2) {
      Q4T_CHECK(check.http_status == 409 &&
                check.code == "item_identity_conflict");
    } else {
      Q4T_CHECK(check.http_status == 400 &&
                check.value.GetString("param") ==
                    "input[1].acknowledged_safety_checks");
    }
  }
  return true;
}

Q4T_TEST(responses_api_replay_uses_original_sequence_and_obfuscation_choice) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire) && Finish(&run, &wire));
  const auto root = "/v1/responses/" + run.Id();
  ResponsesReplay replay;
  Q4T_CHECK(Ok(Read(store, "GET",
                    root + "?stream=true&include_obfuscation=false&include[]="
                           "message.output_text.logprobs",
                    &replay)));
  Q4T_CHECK(replay.terminal && replay.wire == wire);
  const auto final = replay.last_sequence;
  Q4T_CHECK(final > 3);
  const auto first_end = wire.find("\r\n\r\n") + 4;
  Q4T_CHECK(Ok(Read(store, "GET",
                    root + "?stream=true&include_obfuscation=false&starting_"
                           "after=0&include[]=message.output_text.logprobs",
                    &replay)));
  Q4T_CHECK(replay.wire == wire.substr(first_end));
  Q4T_CHECK(Ok(Read(store, "GET", root + "?stream=true", &replay)));
  Q4T_CHECK(replay.wire.find("\"obfuscation\"") != replay.wire.npos);
  // Reprojection follows the same delta-only padding contract as live SSE.
  // Stored original events above must remain byte-identical when unprojected.
  size_t offset = 0;
  while ((offset = replay.wire.find("data: ", offset)) != std::string::npos) {
    offset += 6;
    const auto end = replay.wire.find("\r\n\r\n", offset);
    const auto event = Parse(replay.wire.substr(offset, end - offset));
    Q4T_CHECK(event.Has("obfuscation") ==
              event.GetString("type").ends_with(".delta"));
    offset = end + 4;
  }
  Q4T_CHECK(Ok(Read(
      store, "GET",
      root + "?stream=true&starting_after=" + std::to_string(final), &replay)));
  Q4T_CHECK(replay.terminal && replay.wire.empty());
  Q4T_CHECK(
      Read(store, "GET",
           root + "?stream=true&starting_after=" + std::to_string(final + 1),
           &replay)
          .http_status == 400);
  Q4T_CHECK(replay.wire.find("[DONE]") == replay.wire.npos);
  return true;
}

Q4T_TEST(
    responses_api_include_projects_without_changing_retained_probabilities) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(
      Begin(&run, &wire,
            R"(,"include":["message.output_text.logprobs"],"top_logprobs":1)"));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "x";
  Q4T_CHECK(run.Append(
      delta,
      R"({"content":[{"token":"x","bytes":[120],"logprob":-0.5,"top_logprobs":[{"token":"x","bytes":[120],"logprob":-0.5}]}]})",
      &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {5, 0, 1, 0}, 43, &wire)));
  const auto root = "/v1/responses/" + run.Id();
  auto hidden = Read(store, "GET", root);
  Q4T_CHECK(Ok(hidden) &&
            OutputJson(hidden.value).find("\"logprob\":") == std::string::npos);
  const auto& part = hidden.value.GetArray("output")
                         ->array.back()
                         .GetArray("content")
                         ->array.front();
  Q4T_CHECK(part.GetArray("logprobs") &&
            part.GetArray("logprobs")->array.empty());
  auto visible =
      Read(store, "GET", root + "?include%5B%5D=message.output_text.logprobs");
  Q4T_CHECK(Ok(visible) && OutputJson(visible.value).find("\"logprob\":-0.5") !=
                               std::string::npos);
  ResponsesReplay replay;
  Q4T_CHECK(Ok(Read(store, "GET", root + "?stream=true", &replay)));
  Q4T_CHECK(replay.wire.find("\"logprob\":") == replay.wire.npos);
  size_t offset = 0, text_events = 0;
  while ((offset = replay.wire.find("\r\ndata: ", offset)) != replay.wire.npos) {
    offset += 8;
    const auto end = replay.wire.find("\r\n\r\n", offset);
    Q4T_CHECK(end != replay.wire.npos);
    const auto event = Parse(replay.wire.substr(offset, end - offset));
    if (const auto* part = event.Find("part");
        part && part->GetString("type") == "output_text")
      Q4T_CHECK(part->GetArray("logprobs") &&
                part->GetArray("logprobs")->array.empty());
    if (event.GetString("type") == "response.output_text.delta" ||
        event.GetString("type") == "response.output_text.done") {
      Q4T_CHECK(event.GetArray("logprobs") &&
                event.GetArray("logprobs")->array.empty());
      ++text_events;
    }
    offset = end;
  }
  Q4T_CHECK(text_events == 2);
  Q4T_CHECK(
      OutputJson(ResponsesState(store).Retrieve(run.Id(), Access()).value) ==
      run.Output().Json());
  return true;
}

Q4T_TEST(
    responses_api_subscriber_timeout_never_cancels_generation_or_fakes_terminal) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire));
  const auto root = "/v1/responses/" + run.Id();
  Q4T_CHECK(Read(store, "DELETE", root).http_status == 409);
  int fd[2];
  Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
  auto access = Access();
  access.deadline = Clock::now() + 40ms;
  {
    detail::HttpResponseContext http(fd[0]);
    ServeResponsesState(fd[0], store, "GET", root + "?stream=true", "", access);
    Q4T_CHECK(!http.ResponsesSequence());
  }
  shutdown(fd[0], SHUT_WR);
  const auto received = Receive(fd[1]);
  close(fd[0]);
  close(fd[1]);
  Q4T_CHECK(received.find("event: error") != received.npos);
  Q4T_CHECK(received.find("response_stream_timeout") != received.npos);
  Q4T_CHECK(received.find("response.failed") == received.npos &&
            received.find("[DONE]") == received.npos);
  Q4T_CHECK(Read(store, "GET", root).value.GetString("status") ==
            "in_progress");
  Q4T_CHECK(Finish(&run, &wire));
  Q4T_CHECK(Read(store, "GET", root).value.GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_api_missing_or_corrupt_event_journal_is_not_reconstructed) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire) && Finish(&run, &wire));
  ObjectRequest request;
  request.id = run.Id();
  request.scope = Access().scope;
  auto stored = store.Execute(request, Clock::now() + 5s);
  Q4T_CHECK(Ok(stored));
  request.operation = ObjectOperation::kPut;
  request.expected_revision = stored.value.GetInt("revision");
  request.data = *stored.value.Find("data");
  for (auto& [name, value] : request.data.object)
    if (name == "events") value = Parse("[]");
  Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
  const auto root = "/v1/responses/" + run.Id();
  Q4T_CHECK(Read(store, "GET", root + "?stream=true").code ==
            "response_events_unavailable");
  Q4T_CHECK(Read(store, "GET", root).value.GetString("status") == "completed");
  ++request.expected_revision;
  request.data = *stored.value.Find("data");
  for (auto& [name, value] : request.data.object)
    if (name == "events")
      for (auto& [field, content] : value.array.front().object)
        if (field == "sequence_number") content = Parse("9");
  Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
  Q4T_CHECK(Read(store, "GET", root + "?stream=true").code ==
            "response_state_invalid");
  return true;
}

namespace {
using responses_detail::Field;
using responses_detail::Number;
using responses_detail::String;

// Force an independent read of the persisted journal. Only the event copy is
// damaged. The ordinary GET must still expose the original durable result.
bool CheckJournal(const ObjectStoreOptions& options, const std::string& id,
                  const Json& original, const Json& events, bool valid) {
  const auto root = "/v1/responses/" + id;
  {
    ObjectStore writer(options);
    ObjectRequest request;
    request.scope = Access().scope;
    request.id = id;
    auto row = writer.Execute(request, Clock::now() + 5s);
    Q4T_CHECK(Ok(row));
    request.expected_revision = row.value.GetInt("revision");
    request.operation = ObjectOperation::kPut;
    request.data = *row.value.Find("data");
    Field(request.data, "events") = events;
    Q4T_CHECK(Ok(writer.Execute(request, Clock::now() + 5s)));
  }
  ObjectStore reader(options);
  const auto saved = Read(reader, "GET", root);
  Q4T_CHECK(Ok(saved) && OutputJson(saved.value) == OutputJson(original));
  const auto last = static_cast<int64_t>(events.array.size()) - 1;
  for (const auto after : {int64_t{-1}, last - 1, last}) {
    auto path = root + "?stream=true";
    if (after >= 0) path += "&starting_after=" + std::to_string(after);
    ResponsesReplay replay;
    auto result = Read(reader, "GET", path, &replay);
    if (valid) {
      Q4T_CHECK(Ok(result) && replay.terminal && replay.last_sequence == last &&
                replay.wire.empty() == (last == after));
    } else {
      Q4T_CHECK(result.http_status == 503 &&
                result.code == "response_state_invalid");
      Q4T_CHECK(replay.wire.empty() && !replay.terminal &&
                replay.last_sequence == after);
    }
  }
  return true;
}

bool CheckToolJournal(const auto& mutate, bool valid = false) {
  Fixture fixture;
  Json saved, events;
  std::string id;
  {
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    std::string wire;
    Q4T_CHECK(Begin(&run, &wire,
                    R"(,"tools":[{"type":"function","name":"lookup",)"
                    R"("strict":false,"parameters":{"type":"object"}}])"));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {0, "call_doc", "lookup", R"({"doc":)"};
    Q4T_CHECK(run.Append(delta, {}, &wire));
    delta.tool_start = false;
    delta.call.arguments = R"("STATUS"})";
    Q4T_CHECK(run.Append(delta, {}, &wire));
    Q4T_CHECK(Ok(run.Finish(false, 1, {8, 0, 5, 0}, 43, &wire)));
    id = run.Id();
    auto record = ResponsesState(store).ReadRecord(id, Access());
    auto response = Read(store, "GET", "/v1/responses/" + id);
    Q4T_CHECK(Ok(record) && Ok(response));
    saved = std::move(response.value);
    events = *record.value.GetArray("events");
  }
  Q4T_CHECK(events.array.size() > 3);
  mutate(events.array);
  return CheckJournal(fixture.options, id, saved, events, valid);
}

// Use the native producer here. Host-managed calls have no argument stream,
// and an approved MCP continuation may start with all arguments present.
bool CheckProducedJournal(const auto& produce, const auto& mutate,
                          bool valid = false, bool interrupted = false) {
  Fixture fixture;
  ResponsesOutput output;
  const std::string id = "resp_native";
  std::string wire, part;
  auto options = Parse(R"({"model":"test","tools":[],"tool_choice":"auto"})");
  Q4T_CHECK(output.Init(options, id, 42, false));
  Q4T_CHECK(output.Start(&wire));
  Q4T_CHECK(produce(output, wire));
  Q4T_CHECK(output.Finish(interrupted, 0, {10, 0, 3, 0}, 43, &part));
  wire += part;
  auto events = responses_detail::Array();
  for (size_t offset = 0; offset < wire.size();) {
    const auto end = wire.find("\r\n\r\n", offset);
    const auto data = wire.find("\r\ndata: ", offset);
    Q4T_CHECK(end != wire.npos && data < end);
    events.array.push_back(Parse(wire.substr(data + 8, end - data - 8)));
    offset = end + 4;
  }
  Json saved;
  {
    ObjectStore store(fixture.options);
    ObjectRequest put;
    put.id = id;
    put.scope = Access().scope;
    put.operation = ObjectOperation::kPut;
    put.data = Parse(R"({"request":{"stream":true},"history":[]})");
    Field(put.data, "response") = output.Snapshot();
    Field(put.data, "events") = events;
    Q4T_CHECK(Ok(store.Execute(put, Clock::now() + 5s)));
    auto result = Read(store, "GET", "/v1/responses/" + id);
    Q4T_CHECK(Ok(result));
    saved = std::move(result.value);
  }
  mutate(events.array);
  return CheckJournal(fixture.options, id, saved, events, valid);
}

bool ProduceManaged(ResponsesOutput& output, std::string& wire) {
  auto items = Parse(R"([
    {"type":"function_call","name":"multi_agent_close_subagent",
     "id":"agentop_root_1","call_id":"call_1","status":"completed",
     "arguments":"{}"},
    {"type":"function_call_output","name":"multi_agent_close_subagent",
     "id":"agentop_root_2","call_id":"call_1","status":"completed",
     "output":"{}"},
    {"type":"function_call","name":"read_skill_file",
     "id":"agentskill_1","call_id":"call_2","status":"completed",
     "arguments":"{\"skill\":0}"},
    {"type":"function_call_output","name":"read_skill_file",
     "id":"agentskill_2","call_id":"call_2","status":"completed",
     "output":"{}"}])");
  for (const auto& item : items.array) {
    std::string part;
    Q4T_CHECK(output.AppendAgentItem(item, &part));
    wire += part;
  }
  return true;
}

bool ProduceMcp(ResponsesOutput& output, std::string& wire, bool interrupted) {
  std::string part;
  size_t index;
  auto item = Parse(R"({"type":"mcp_call","id":"mcp_1","server_label":"docs",
    "name":"read","status":"in_progress","arguments":"{}",
    "approval_request_id":"mcpr_1","error":null,"output":null})");
  Q4T_CHECK(output.StartMcpItem(item, &index, &part));
  wire += part;
  if (interrupted) return true;
  Q4T_CHECK(output.CompleteMcpArguments(index, &part));
  wire += part;
  Q4T_CHECK(output.CallingMcp(index));
  Field(item, "output") = String("found");
  Field(item, "status") = String("completed");
  Q4T_CHECK(output.CompleteMcpItem(index, item, &part));
  wire += part;
  return true;
}

bool ProduceApproved(ResponsesOutput& output, std::string& wire) {
  return ProduceMcp(output, wire, false);
}

bool ProducePython(ResponsesOutput& output, std::string& wire) {
  std::string part;
  size_t index;
  Q4T_CHECK(output.StartPython("cntr_1", "print(42)", &index, &part));
  wire += part;
  Q4T_CHECK(output.EndPython(index, "42", false, nullptr, &part));
  wire += part;
  return true;
}

bool ProduceCommands(ResponsesOutput& output, std::string& wire) {
  std::string part;
  size_t index;
  auto call = Parse(R"({"type":"shell_call","id":"sh_1","call_id":"call_1",
    "environment":{"type":"container_reference","container_id":"cntr_1"},
    "caller":{"type":"direct"},"action":{"commands":["first","second"],
    "timeout_ms":null,"max_output_length":null}})");
  auto result = Parse(R"({"type":"shell_call_output","id":"sho_1",
    "call_id":"call_1","caller":{"type":"direct"},"output":[],
    "max_output_length":null})");
  Q4T_CHECK(output.StartShell(call, result, true, &index, &part));
  wire += part;
  const auto row = Parse(R"({"stdout":"AB","stderr":"C",
    "outcome":{"type":"exit","exit_code":0}})");
  for (auto fragment :
       {R"({"stdout":"A","stderr":"C"})", R"({"stdout":"B"})"}) {
    Q4T_CHECK(output.ShellOutput(index, 0, 2, Parse(fragment), false, &part));
    wire += part;
  }
  // A recovered row can be published atomically, without any data deltas.
  for (int i : {0, 1}) {
    Q4T_CHECK(output.ShellOutput(index, i, 2, row, true, &part));
    wire += part;
  }
  Q4T_CHECK(output.EndShell(index, 2, &part));
  wire += part;
  return true;
}

Json& JournalEvent(std::vector<Json>& events, std::string_view name) {
  for (auto& event : events)
    if (event.GetString("type") == name) return event;
  throw std::runtime_error("Missing producer event");
}

bool ProduceContent(ResponsesOutput& output, std::string& wire) {
  std::string part;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kReasoning;
  delta.text = "plan";
  Q4T_CHECK(output.Append(delta, {}, &part));
  wire += part;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "A";
  Q4T_CHECK(output.Append(delta,
                          R"({"content":[{"token":"A","bytes":[65],)"
                          R"("logprob":-1,"top_logprobs":[{"token":"B",)"
                          R"("bytes":[66],"logprob":-2}]}]})",
                          &part));
  wire += part;
  delta.text = "好";
  Q4T_CHECK(output.Append(delta, {}, &part));
  wire += part;
  Q4T_CHECK(output.AppendSummary("summary", &part));
  wire += part;
  return true;
}

bool ProduceAgentAnswer(ResponsesOutput& output, std::string& wire) {
  std::string part;
  auto answer = Parse(R"({"id":"msg_agent","type":"message",
    "role":"assistant","agent":{"agent_name":"reader"},"status":"completed",
    "content":[{"type":"refusal","refusal":"private"}]})");
  Q4T_CHECK(output.AppendAgentItem(answer, &part));
  wire += part;
  return true;
}

bool ProducePcm(ResponsesOutput& output, std::string& wire, bool partial) {
  Q4T_CHECK(ProduceContent(output, wire));
  std::string part;
  for (auto chunk : {"a", "bcde", "fgh"}) {
    Q4T_CHECK(output.AppendAudio(chunk, &part));
    wire += part;
  }
  if (partial) return true;
  SpeechEncodingReceipt receipt;
  receipt.input_samples = receipt.output_samples = 4;
  receipt.bytes = 8;
  receipt.sha256 =
      "9c56cc51b374c3ba189210d5b6d4bf57790d351c96c47c02190ecf1e430635ab";
  Q4T_CHECK(output.CompleteAudio("A好", receipt, &part));
  wire += part;
  return true;
}

bool ProduceSpeech(ResponsesOutput& output, std::string& wire) {
  return ProducePcm(output, wire, false);
}
}  // namespace

Q4T_TEST(responses_replay_preserves_multibyte_text_and_partial_summary) {
  return CheckProducedJournal(ProduceContent, [](auto&) {}, true, true);
}

Q4T_TEST(responses_replay_binds_content_delta_before_resume) {
  return CheckProducedJournal(ProduceContent, [](auto& events) {
    Field(JournalEvent(events, "response.output_text.delta"), "delta") =
        String("B");
  });
}

Q4T_TEST(responses_replay_checks_projected_top_probabilities) {
  return CheckProducedJournal(ProduceContent, [](auto& events) {
    auto& done = JournalEvent(events, "response.output_text.done");
    auto& score = Field(done, "logprobs").array.at(0);
    Field(Field(score, "top_logprobs").array.at(0), "token") = String("C");
  });
}

Q4T_TEST(responses_replay_binds_turn_receipt_before_cursor) {
  return CheckProducedJournal(ProduceContent, [](auto& events) {
    auto& created = JournalEvent(events, "response.created");
    Field(Field(created, "response"), "input_transformations") =
        Parse(R"([{"id":"rs_unrelated","action":"removed",
                   "type":"reasoning","reason":"turn_boundary"}])");
  });
}

Q4T_TEST(responses_replay_separates_reasoning_and_summary) {
  return CheckProducedJournal(ProduceContent, [](auto& events) {
    Field(JournalEvent(events, "response.reasoning_summary_text.delta"),
          "output_index") = Number(0);
  });
}

Q4T_TEST(responses_replay_checks_partial_summary_status) {
  return CheckProducedJournal(
      ProduceContent,
      [](auto& events) {
        Field(JournalEvent(events, "response.reasoning_summary_part.done"),
              "status") = String("completed");
      },
      false, true);
}

Q4T_TEST(responses_replay_preserves_agent_refusal) {
  return CheckProducedJournal(ProduceAgentAnswer, [](auto&) {}, true);
}

Q4T_TEST(responses_replay_checks_speaker_on_each_part) {
  return CheckProducedJournal(ProduceAgentAnswer, [](auto& events) {
    auto& frame = JournalEvent(events, "response.refusal.delta");
    Field(Field(frame, "agent"), "agent_name") = String("other");
  });
}

Q4T_TEST(responses_replay_binds_refusal_value) {
  return CheckProducedJournal(ProduceAgentAnswer, [](auto& events) {
    Field(JournalEvent(events, "response.refusal.done"), "refusal") =
        String("changed");
  });
}

Q4T_TEST(responses_replay_preserves_padded_audio_end) {
  return CheckProducedJournal(ProduceSpeech, [](auto&) {}, true);
}

Q4T_TEST(responses_replay_preserves_incomplete_pcm_prefix) {
  return CheckProducedJournal(
      [](auto& output, auto& wire) { return ProducePcm(output, wire, true); },
      [](auto&) {}, true, true);
}

Q4T_TEST(responses_replay_checks_pcm_fragment) {
  return CheckProducedJournal(ProduceSpeech, [](auto& events) {
    Field(JournalEvent(events, "response.audio.delta"), "delta") =
        String("AAAA");
  });
}

Q4T_TEST(responses_replay_checks_transcript_after_pcm) {
  return CheckProducedJournal(ProduceSpeech, [](auto& events) {
    Field(JournalEvent(events, "response.audio.transcript.delta"), "delta") =
        String("B好");
  });
}

Q4T_TEST(responses_replay_managed_function_pairs_are_atomic) {
  return CheckProducedJournal(ProduceManaged, [](auto&) {}, true);
}

Q4T_TEST(responses_replay_rejects_changed_managed_call) {
  return CheckProducedJournal(ProduceManaged, [](auto& events) {
    Field(Field(events.at(2), "item"), "arguments") = String(R"({"x":1})");
  });
}

Q4T_TEST(responses_replay_accepts_approved_mcp_without_delta) {
  return CheckProducedJournal(ProduceApproved, [](auto&) {}, true);
}

Q4T_TEST(responses_replay_accepts_interrupted_mcp_without_success) {
  return CheckProducedJournal(
      [](auto& output, auto& wire) { return ProduceMcp(output, wire, true); },
      [](auto&) {}, true, true);
}

Q4T_TEST(responses_replay_checks_mcp_approval_link) {
  return CheckProducedJournal(ProduceApproved, [](auto& events) {
    Field(Field(events.at(2), "item"), "approval_request_id") =
        String("mcpr_other");
  });
}

Q4T_TEST(responses_replay_checks_mcp_arguments_before_receipt) {
  return CheckProducedJournal(ProduceApproved, [](auto& events) {
    Field(events.at(4), "arguments") = String(R"({"x":1})");
  });
}

Q4T_TEST(responses_replay_cannot_swap_code_interpreter_container) {
  return CheckProducedJournal(ProducePython, [](auto& events) {
    Field(Field(events.at(2), "item"), "container_id") = String("cntr_2");
  });
}

Q4T_TEST(responses_replay_cannot_swap_interpreter_code) {
  return CheckProducedJournal(ProducePython, [](auto& events) {
    Field(events.at(4), "delta") = String("pass");
  });
}

Q4T_TEST(responses_replay_keeps_ordered_shell_commands_and_recovered_rows) {
  return CheckProducedJournal(ProduceCommands, [](auto&) {}, true);
}

Q4T_TEST(responses_replay_cannot_switch_command_index) {
  return CheckProducedJournal(ProduceCommands, [](auto& events) {
    Field(events.at(4), "command_index") = Number(1);
  });
}

Q4T_TEST(responses_replay_checks_shell_output_channels) {
  return CheckProducedJournal(ProduceCommands, [](auto& events) {
    for (auto& event : events)
      if (event.GetString("type") == "response.shell_call_output_content.delta")
        Field(Field(event, "delta"), "stderr") = String("X");
  });
}

Q4T_TEST(responses_replay_binds_arguments_to_stored_tool) {
  return CheckToolJournal([](auto& events) {
    auto& response = Field(events.back(), "response");
    auto& call = Field(response, "output").array.at(0);
    Field(call, "arguments") = String(R"({"doc":"OTHER"})");
  });
}

Q4T_TEST(responses_replay_requires_matching_argument_fragments) {
  return CheckToolJournal([](auto& events) {
    for (auto& event : events) {
      if (event.GetString("type") == "response.function_call_arguments.delta")
        Field(event, "delta") = String("other");
    }
  });
}

Q4T_TEST(responses_replay_rejects_switched_argument_item) {
  return CheckToolJournal([](auto& events) {
    for (auto& event : events) {
      if (event.GetString("type") == "response.function_call_arguments.done")
        Field(event, "item_id") = String("fc_other");
    }
  });
}

Q4T_TEST(responses_replay_binds_tool_done_before_terminal) {
  return CheckToolJournal([](auto& events) {
    for (auto& event : events) {
      if (event.GetString("type") == "response.output_item.done")
        Field(Field(event, "item"), "call_id") = String("call_other");
    }
  });
}

Q4T_TEST(responses_replay_detects_missing_argument_completion) {
  return CheckToolJournal([](auto& events) {
    std::erase_if(events, [](const auto& e) {
      return e.GetString("type") == "response.function_call_arguments.done";
    });
    for (size_t i = 0; i < events.size(); ++i)
      Field(events[i], "sequence_number") = Number(i);
  });
}

Q4T_TEST(responses_replay_requires_initial_progress_identity) {
  return CheckToolJournal([](auto& events) {
    Field(events.front(), "type") = String("response.output_text.delta");
    std::erase_if(events.front().object,
                  [](const auto& field) { return field.first == "response"; });
  });
}

Q4T_TEST(responses_replay_checks_progress_before_resume_position) {
  return CheckToolJournal([](auto& events) {
    Field(Field(events.at(1), "response"), "id") = String("resp_other");
  });
}

Q4T_TEST(responses_replay_cannot_publish_tools_in_initial_progress) {
  return CheckToolJournal([](auto& events) {
    Field(Field(events.at(1), "response"), "output") =
        Field(Field(events.back(), "response"), "output");
  });
}

Q4T_TEST(responses_replay_rejects_mismatched_progress_model) {
  return CheckToolJournal([](auto& events) {
    Field(Field(events.front(), "response"), "model") = String("other");
  });
}

Q4T_TEST(responses_replay_rejects_early_terminal_with_valid_sequence) {
  return CheckToolJournal([](auto& events) {
    events.at(1) = events.back();
    Field(events.at(1), "sequence_number") = Number(1);
  });
}

Q4T_TEST(responses_replay_preserves_reordered_terminal_object) {
  return CheckToolJournal(
      [](auto& events) {
        auto& fields = Field(events.back(), "response").object;
        std::swap(fields.front(), fields.back());
      },
      true);
}

Q4T_TEST(responses_cancelled_journal_cannot_replay_success) {
  Fixture fixture;
  Json saved, events;
  std::string id;
  {
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    ChatPlanConfig config;
    config.model = "cpu";
    const auto request =
        Parse(R"({"input":"cancel","background":true,"stream":true})");
    std::string wire;
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42, true)));
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)) &&
              Ok(run.Cancel()));
    id = run.Id();
    auto record = ResponsesState(store).ReadRecord(id, Access());
    auto response = Read(store, "GET", "/v1/responses/" + id);
    Q4T_CHECK(Ok(record) && Ok(response));
    saved = std::move(response.value);
    events = *record.value.GetArray("events");
  }
  Q4T_CHECK(saved.GetString("status") == "cancelled");
  Q4T_CHECK(CheckJournal(fixture.options, id, saved, events, true));
  auto event = events.array.back();
  Field(event, "type") = String("response.completed");
  Field(event, "sequence_number") = Number(events.array.size());
  Field(Field(event, "response"), "status") = String("completed");
  events.array.push_back(std::move(event));
  return CheckJournal(fixture.options, id, saved, events, false);
}

// HTTP/SDK fixture: protocol/state are production code; generated tokens are
// synthetic CPU input. This is not model, production auth or GPU acceptance.
int ResponsesApiFixture(int argc, char** argv) {
  if (argc != 3 || std::string_view(argv[1]) != "--responses-api-fixture")
    return -1;
  try {
    const auto directory = fs::absolute(argv[2]);
    fs::create_directories(directory);
    ObjectStoreOptions options;
    options.directory = (directory / "objects").string();
    ObjectStore objects(options);
    const int listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (listener < 0) return 1;
    ScopeExit close_listener([&] { close(listener); });
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(listener, reinterpret_cast<sockaddr*>(&address),
             sizeof(address)) ||
        listen(listener, 8))
      return 1;
    socklen_t size = sizeof(address);
    if (getsockname(listener, reinterpret_cast<sockaddr*>(&address), &size))
      return 1;
    {
      std::ofstream ready(directory / "ready.json");
      ready << "{\"port\":" << ntohs(address.sin_port)
            << ",\"pid\":" << getpid() << "}\n";
    }
    HttpBodyBudget budget(kAggregateChatBodyBytes);
    for (int count = 0; count < 100; ++count) {
      pollfd pending{listener, POLLIN, 0};
      if (poll(&pending, 1, 15000) != 1) return 2;
      const int fd = accept4(listener, nullptr, nullptr, SOCK_CLOEXEC);
      if (fd < 0) return 1;
      ScopeExit close_peer([&] { close(fd); });
      detail::HttpResponseContext http(fd);
      std::string method, target, body;
      HttpRequestHeaders headers;
      HttpBodyLease lease(budget);
      int failure = 400;
      if (!ReadHttpRequest(fd, &method, &target, &body, 5000, &lease, &failure,
                           &headers)) {
        detail::SendError(fd, failure, "Fixture transport rejected request");
        continue;
      }
      if (headers.authorization != "Bearer cpu-a" &&
          headers.authorization != "Bearer cpu-b") {
        detail::SendError(fd, 401, "Fixture authentication failed");
        continue;
      }
      if (target == "/__fixture/stop" && method == "POST") {
        detail::SendSimple(fd, 200, "OK", "{}", "application/json");
        return 0;
      }
      const auto profile = headers.ResponsesProfile();
      http.SetResponsesView(profile.view, profile.stream_output_text);
      StateAccess access{headers.authorization == "Bearer cpu-a"
                             ? "client:cpu-a"
                             : "client:cpu-b",
                         Clock::now() + 5s,
                         {}};
      if (target != "/v1/responses" || method != "POST") {
        ServeResponsesState(fd, objects, method, target, body, access);
        continue;
      }
      ResponsesExecution run(objects);
      ChatPlanConfig config;
      config.model = "cpu";
      auto result = run.Prepare(Parse(body), config, access, 42);
      std::string wire, delta;
      if (result.ok()) result = run.Begin(&wire);
      if (result.ok()) {
        ResponseDelta content;
        content.kind = ResponseDelta::Kind::kContent;
        content.text = "CPU fixture answer";
        if (!run.Append(content, "null", &delta)) return 1;
        wire += delta;
        result = run.Finish(false, 0, {5, 0, 2, 0}, 43, &delta);
        wire += delta;
      }
      if (!result.ok()) {
        detail::SendError(fd, result.http_status, result.message, {},
                          result.code, result.value.GetString("param"));
        run.CloseUnfinished();
        continue;
      }
      if (run.Envelope().stream) {
        if (detail::BeginStreamingResponse(fd, http.State()))
          detail::WriteAll(fd, run.PublicWire(wire));
      } else {
        detail::SendSimple(fd, 200, "OK", run.Output().Json(),
                           "application/json");
      }
    }
  } catch (const std::exception& error) {
    std::fprintf(stderr, "Response API fixture: %s\n", error.what());
    return 1;
  }
  return 2;
}

Q4T_TEST(responses_parallel_function_names_match_live_and_retained_events) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  detail::HttpResponseContext context(detail::HttpResponseContext::Detached{});
  context.SetResponsesView(ClassifyResponsesVersion(
      ResponsesSdkLanguage::kPython, "2.8.1"));
  ResponsesExecution run(objects);
  std::string wire, part;
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  const auto request = Parse(R"({"input":"call both functions","stream":true,
    "reasoning":{"effort":"none"},"stream_options":{"include_obfuscation":false},
    "tools":[{"type":"function","name":"first","strict":false,
    "parameters":{"type":"object","properties":{}}},{"type":"function",
    "name":"second","strict":false,"parameters":{"type":"object","properties":{}}}]})");
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_first", "first", "{}"};
  Q4T_CHECK(run.Append(delta, {}, &part));
  wire += part;
  delta.call = {1, "call_second", "second", "{}"};
  Q4T_CHECK(run.Append(delta, {}, &part));
  wire += part;
  Q4T_CHECK(Ok(run.Finish(false, 2, {8, 0, 5, 0}, 43, &part)));
  wire += part;
  const auto live = run.PublicWire(wire);
  std::string_view marker = "event: response.function_call_arguments.done\r\ndata: ";
  size_t start = 0;
  for (const auto& item : run.Output().Snapshot().GetArray("output")->array) {
    auto pos = live.find(marker, start);
    Q4T_CHECK(pos != live.npos);
    pos += marker.size();
    const auto end = live.find("\r\n\r\n", pos);
    Q4T_CHECK(end != live.npos);
    const auto event = Parse(live.substr(pos, end - pos));
    Q4T_CHECK(item.GetString("name") == event.GetString("name") &&
              item.GetString("id") == event.GetString("item_id"));
    start = end;
  }
  Q4T_CHECK(run.Output().Snapshot().GetArray("output")->array.size() == 2);
  ResponsesReplay replay;
  const auto path = "/v1/responses/" + run.Output().Snapshot().GetString("id") +
                    "?stream=true&include_obfuscation=false";
  Q4T_CHECK(Ok(Read(objects, "GET", path, &replay)) && replay.wire == live);
  context.SetResponsesView(ClassifyResponsesVersion(
      ResponsesSdkLanguage::kPython, "3.55.1"));
  Q4T_CHECK(run.PublicWire(wire) == wire && wire != live);
  Q4T_CHECK(Ok(Read(objects, "GET", path, &replay)));
  // The current reader also receives the current cache-retention spelling.
  // Compare the two function completion frames across both readers' views.
  start = 0;
  size_t retained_start = 0;
  for (size_t i = 0; i < 2; ++i) {
    const auto pos = wire.find(marker, start);
    const auto retained = replay.wire.find(marker, retained_start);
    Q4T_CHECK(pos != wire.npos && retained != replay.wire.npos);
    start = wire.find("\r\n\r\n", pos);
    retained_start = replay.wire.find("\r\n\r\n", retained);
    Q4T_CHECK(start != wire.npos && retained_start != replay.wire.npos);
    const auto frame = wire.substr(pos, start - pos);
    Q4T_CHECK(frame == replay.wire.substr(retained, retained_start - retained));
    Q4T_CHECK(!Parse(frame.substr(marker.size())).Has("name"));
  }
  return true;
}

Q4T_TEST(responses_legacy_stream_text_is_rendered_for_each_reader) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  detail::HttpResponseContext context(detail::HttpResponseContext::Detached{});
  const auto old =
      ClassifyResponsesClient(ResponsesSdkLanguage::kJavaScript, "6.34.0");
  context.SetResponsesView(old.view, old.stream_output_text);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire) && Finish(&run, &wire));
  const auto path = "/v1/responses/" + run.Id();
  const auto stream = path + "?stream=true&include_obfuscation=false";
  const auto rendered = run.PublicWire(wire);
  const std::string key = "\"output_text\":\"actual response\"";
  const auto terminal = wire.find("event: response.completed\r\n");
  Q4T_CHECK(terminal != wire.npos && wire.find(key) == wire.npos);
  Q4T_CHECK(rendered.substr(0, terminal) == wire.substr(0, terminal));
  Q4T_CHECK(rendered.find(key, terminal) != rendered.npos);
  ResponsesReplay replay;
  Q4T_CHECK(Ok(Read(store, "GET", stream, &replay)) && replay.wire == rendered);
  const auto json = Read(store, "GET", path);
  Q4T_CHECK(Ok(json) && !json.value.Has("output_text"));
  context.SetResponsesView(ResponsesSdkView::kCurrent);
  Q4T_CHECK(run.PublicWire(wire) == wire);
  Q4T_CHECK(Ok(Read(store, "GET", stream, &replay)));
  // 6.34 has a second independent presentation difference. Modern readers
  // receive the underscored retention spelling in response-bearing events.
  std::string modern = wire;
  constexpr std::string_view old_cache =
      R"("prompt_cache_retention":"in-memory")";
  constexpr std::string_view new_cache =
      R"("prompt_cache_retention":"in_memory")";
  for (auto pos = modern.find(old_cache); pos != modern.npos;
       pos = modern.find(old_cache, pos + new_cache.size())) {
    modern.replace(pos, old_cache.size(), new_cache);
  }
  Q4T_CHECK(replay.wire == modern);
  return true;
}

Q4T_TEST(responses_legacy_stream_text_uses_only_message_text_parts) {
  detail::HttpResponseContext context(detail::HttpResponseContext::Detached{});
  context.SetResponsesView(ResponsesSdkView::kCurrent, true);
  const auto response = Parse(R"({"output":[
    {"type":"reasoning","content":[{"type":"output_text","text":"hidden"}]},
    {"type":"message","content":[{"type":"output_text","text":"甲"},
      {"type":"refusal","refusal":"secret"},{"type":"output_text","text":" "}]},
    {"type":"function_call","arguments":"hidden"},
    {"type":"message","content":[{"type":"output_text","text":"🌙"}]}]})");
  for (const auto type : {"response.completed", "response.incomplete",
                          "response.failed", "response.created"}) {
    auto event = Parse(std::string("{\"type\":\"") + type +
                       "\",\"response\":" + OutputJson(response) + "}");
    ProjectStreamOutputText(&event);
    const auto& view = *event.Find("response");
    if (std::string_view(type) == "response.created") {
      Q4T_CHECK(!view.Has("output_text"));
    } else {
      Q4T_CHECK(view.GetString("output_text") == "甲 🌙");
    }
    Q4T_CHECK(OutputJson(*view.Find("output")) ==
              OutputJson(*response.Find("output")));
  }
  auto empty =
      Parse(R"({"type":"response.completed","response":{"output":[]}})");
  ProjectStreamOutputText(&empty);
  Q4T_CHECK(
      empty.Find("response")->GetString("output_text", "missing").empty());
  return true;
}

Q4T_TEST(responses_legacy_aggregate_accepts_large_logprob_frames) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  detail::HttpResponseContext context(detail::HttpResponseContext::Detached{});
  const auto profile =
      ClassifyResponsesClient(ResponsesSdkLanguage::kJavaScript, "6.34.0");
  context.SetResponsesView(profile.view, profile.stream_output_text);
  const std::string text(3900, 'x');
  constexpr std::string_view token =
      R"({"token":"x","bytes":[120],"logprob":-0.1,)"
      R"("top_logprobs":[{"token":"x","bytes":[120],"logprob":-0.1}]})";
  std::string scores;
  for (size_t i = 0; i < text.size(); ++i) {
    if (i) scores.push_back(',');
    scores += token;
  }
  const auto earlier =
      "event: response.output_text.done\r\ndata: " +
      std::string(R"({"type":"response.output_text.done","text":")") + text +
      R"(","logprobs":[)" + scores + "]}\r\n\r\n";
  const auto last =
      "event: response.completed\r\ndata: " +
      std::string(
          R"({"type":"response.completed","response":{"output":[{"type":"message",)"
          R"("content":[{"type":"output_text","text":")") +
      text + R"(","logprobs":[)" + scores + "]}]}]}}\r\n\r\n";
  const auto rendered = run.PublicWire(earlier + last);
  Q4T_CHECK(rendered.starts_with(earlier));
  Q4T_CHECK(rendered.find("\"output_text\":\"" + text + "\"", earlier.size()) !=
            rendered.npos);
  Q4T_CHECK(rendered.find(scores, earlier.size()) != rendered.npos);
  return true;
}

Q4T_TEST(responses_read_repeated_include_projects_once_on_stored_routes) {
  std::string query;
  for (int i = 0; i < 12; ++i)
    query += "include%5B%5D=message.output_text.logprobs&";
  for (const std::string path :
       {"/v1/responses/resp_1?stream=true&",
        "/v1/responses/resp_1/input_items?beta=true&"}) {
    ResponsesReadPlan plan;
    Q4T_CHECK(PlanResponsesRead(
                  "GET",
                  path + query + "include%5B%5D=reasoning.encrypted_content",
                  "", &plan)
                  .ok());
    Q4T_CHECK(plan.view.include.size() == 2);
    Q4T_CHECK(plan.view.include[0] == "message.output_text.logprobs");
    Q4T_CHECK(plan.view.include[1] == "reasoning.encrypted_content");
    Q4T_CHECK(PlanResponsesRead("GET", path + query + "include%5B%5D=unknown",
                                "", &plan)
                  .http_status == 400);
  }
  return true;
}

Q4T_TEST(responses_read_reserves_only_the_selected_input_range) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  auto request = Parse(R"({"input":[{"role":"user","content":"small"},
                           {"role":"user","content":[]}],"store":true})");
  auto& parts = Field(Field(request, "input").array.back(), "content");
  parts.array.assign(175, Parse(R"({"type":"input_text","text":"x"})"));
  ChatPlanConfig config;
  config.model = "cpu";
  std::string wire;
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  Q4T_CHECK(Ok(run.Begin(&wire)) && Finish(&run, &wire));
  const auto record = ResponsesState(store).ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(record) && OutputJson(record.value).size() < 65536);
  ResponsesReadPlan plan;
  plan.operation = ResponsesReadPlan::Operation::kInputItems;
  plan.id = run.Id();
  plan.view.limit = 1;
  ResponsesReplay replay;
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget(
      [](uint64_t bytes) { return bytes <= available; });
  const auto get = [&](OptionalMemoryLease& lease) {
    return ReadResponsesState(store, plan, Access(), &replay, &lease);
  };
  OptionalMemoryLease denied(budget);
  plan.view.descending = false;
  const auto first = get(denied);
  Q4T_CHECK(Ok(first) && first.value.GetBool("has_more") && !budget.Used());
  plan.view.after = "unknown";
  Q4T_CHECK(get(denied).http_status == 400);
  plan.view.after = first.value.GetString("last_id");
  const auto rejected = get(denied);
  Q4T_CHECK(rejected.http_status == 503 && rejected.value.IsNull() &&
            rejected.code == "response_read_memory_exhausted" &&
            !rejected.commit_unknown && !budget.Used());
  plan.view.descending = true;
  plan.view.after.clear();
  Q4T_CHECK(get(denied).code == rejected.code);
  std::string last;
  {
    available = 4ULL << 30;
    OptionalMemoryLease active(budget);
    const auto held = get(active);
    Q4T_CHECK(Ok(held) && budget.Used() > 65536);
    last = held.value.GetString("last_id");
    available = OptionalMemoryBudget::kMargin + budget.Used();
    Q4T_CHECK(get(denied).code == rejected.code);
    plan.view.after = last;
    Q4T_CHECK(OutputJson(get(denied).value.GetArray("data")->array.front()) ==
              OutputJson(first.value.GetArray("data")->array.front()));
  }
  Q4T_CHECK(!budget.Used());
  plan.view.after.clear();
  const auto retried = get(denied);
  Q4T_CHECK(Ok(retried) && retried.value.GetString("last_id") == last);
  return true;
}

Q4T_TEST(responses_read_charges_delta_padding_only_after_resume_position) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "x";
  for (size_t i = 0; i < 160; ++i) Q4T_CHECK(run.Append(delta, "null", &wire));
  Q4T_CHECK(Finish(&run, &wire));
  ResponsesReadPlan plan;
  plan.id = run.Id();
  plan.stream = true;
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease lease(budget);
  ResponsesReplay replay;
  const auto get = [&] {
    return ReadResponsesState(store, plan, Access(), &replay, &lease);
  };
  plan.obfuscation = false;
  Q4T_CHECK(Ok(get()) && replay.terminal && !replay.wire.empty() &&
            replay.wire.size() < 65536);
  const auto last = replay.last_sequence;
  plan.obfuscation = true;
  Q4T_CHECK(get().code == "response_read_memory_exhausted");
  Q4T_CHECK(replay.wire.empty() && !replay.terminal &&
            replay.last_sequence == -1 && !budget.Used());
  plan.starting_after = last - 1;
  Q4T_CHECK(Ok(get()) && replay.terminal && replay.last_sequence == last &&
            replay.wire.starts_with("event: response.completed\r\n"));
  plan.starting_after = last;
  Q4T_CHECK(Ok(get()) && replay.terminal && replay.wire.empty());
  ++plan.starting_after;
  Q4T_CHECK(get().http_status == 400 && replay.wire.empty());
  return true;
}

Q4T_TEST(responses_read_charges_repeated_image_sources_only_when_included) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  std::string wire;
  Q4T_CHECK(Begin(&run, &wire) && Finish(&run, &wire));
  ObjectRequest request;
  request.scope = Access().scope;
  request.id = run.Id();
  auto row = store.Execute(request, Clock::now() + 5s);
  Q4T_CHECK(Ok(row));
  request.operation = ObjectOperation::kPut;
  request.expected_revision = row.value.GetInt("revision");
  request.data = *row.value.Find("data");
  auto item = Parse(R"({"type":"web_search_call","id":"ws_test",
       "status":"completed","action":{"type":"search","query":"test"}})");
  WebExecutionResult web;
  web.sources.emplace_back();
  auto& page = web.sources.front();
  page.url = "https://example.com/" + std::string(1200, 'x');
  page.source_sha256 = std::string(64, 'a');
  web.context = Parse(R"({"results":[{"images":[]}]})");
  auto& result = Field(web.context, "results").array.front();
  Field(result, "url") = String(page.url);
  Field(result, "source_sha256") = String(page.source_sha256);
  Field(result, "images")
      .array.assign(60, Parse(R"({"url":"https://example.com/image"})"));
  Q4T_CHECK(Ok(BindWebContext(item, web, &Field(request.data, "web_content"))));
  Field(request.data, "history").array.push_back(std::move(item));
  Q4T_CHECK(OutputJson(request.data).size() < 65536);
  Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
  ResponsesReadPlan plan;
  plan.id = run.Id();
  plan.operation = ResponsesReadPlan::Operation::kInputItems;
  ResponsesReplay replay;
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease lease(budget);
  Q4T_CHECK(Ok(ReadResponsesState(store, plan, Access(), &replay, &lease)));
  plan.view.include.push_back("web_search_call.results");
  Q4T_CHECK(ReadResponsesState(store, plan, Access(), &replay, &lease).code ==
            "response_read_memory_exhausted");
  const auto allowed = ReadResponsesState(store, plan, Access(), &replay);
  Q4T_CHECK(Ok(allowed) && OutputJson(allowed.value).size() > 65536);
  return true;
}
