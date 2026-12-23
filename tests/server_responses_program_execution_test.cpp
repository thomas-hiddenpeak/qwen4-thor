#include "q4t/server/responses_execution.h"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <stdexcept>

#include "../src/server/chat_model_step.h"
#include "../src/server/object_protocol.h"
#include "../src/server/program_shell.h"
#include "q4t/io/base64.h"
#include "q4t/server/containers.h"
#include "q4t/server/files.h"
#include "q4t/server/agent_registration.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/batch_preparation.h"
#include "q4t/server/batch_validation.h"
#include "q4t/server/chat_protocol_identity.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/prompt_registry.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("fixture");
  return value;
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%d %s %s: %s\n", result.http_status,
                 result.code.c_str(), result.value.GetString("param").c_str(),
                 result.message.c_str());
  return result.ok();
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    auto* root = std::getenv("Q4T_TEST_OUTPUT_DIR");
    if (!root) throw std::runtime_error("fixture root");
    auto path = (std::filesystem::path(root) / "program-api-XXXXXX").string();
    if (!mkdtemp(path.data())) throw std::runtime_error("fixture directory");
    options.directory = path + "/objects";
    options.restart_backoff_ms = 0;
  }
};
StateAccess Access() { return {"client:program-api", Clock::now() + 10s, {}}; }
ChatPlanConfig Config() {
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  return config;
}
Json Request() {
  return Parse(R"({"input":"Read the project value and double it",
    "reasoning":{"effort":"none"},"max_output_tokens":128,
    "tools":[{"type":"programmatic_tool_calling"},
     {"type":"function","name":"read","allowed_callers":["programmatic"],
      "parameters":{"type":"object","properties":{"path":{"type":"string"}},
        "required":["path"],"additionalProperties":false},"strict":true,
      "output_schema":{"type":"object","properties":{"value":{"type":"integer"}},
        "required":["value"],"additionalProperties":false}}]})");
}
ResponseDelta Code(std::string code, size_t index = 0) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {index, "generated_program_" + std::to_string(index),
                kResponsesProgramModelName,
                OutputJson(Object({{"code", String(std::move(code))}})), false};
  return delta;
}
ResponseDelta Text(std::string text) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = std::move(text);
  return delta;
}
bool Silent(const std::string&) { return true; }
Json Pending(ObjectStore& objects, Json request = Request(),
             std::string code =
                 "const r = await tools.read({path:'docs/MODEL.md'}); "
                 "text(r.value * 2);") {
  ResponsesExecution run(objects);
  if (!Ok(run.Prepare(request, Config(), Access(), 42)))
    throw std::runtime_error("prepare program API");
  std::string wire;
  bool waiting = false;
  if (!Ok(run.Begin(&wire)) || !run.Append(Code(std::move(code)), {}, &wire) ||
      !Ok(run.RunPrograms(1, &waiting, Silent)) || !waiting ||
      !Ok(run.Finish(false, 1, {11, 0, 19, 0}, 44, &wire)))
    throw std::runtime_error("execute program API");
  return run.PublicResponse();
}
Json Result(const Json& response, std::string output = "{\"value\":21}") {
  const auto& call = response.GetArray("output")->array.at(1);
  return Object({{"type", String("function_call_output")},
                 {"call_id", *call.Find("call_id")},
                 {"caller", *call.Find("caller")},
                 {"output", String(std::move(output))}});
}

Json HostedRequest(const Json& environment) {
  auto request = Request();
  Field(request, "tools").array[1] =
      Object({{"type", String("shell")},
              {"environment", environment},
              {"allowed_callers", Array({String("programmatic")})}});
  Set(&request, "stream", Boolean(true));
  return request;
}
bool HasHostedShell() {
  return std::filesystem::exists(
      std::filesystem::read_symlink("/proc/self/exe").parent_path() /
      "hosted-shell/shell.js");
}

Json AgentRequest() {
  return Parse(R"({"agent":{"model":"cpu","tools":[
    {"type":"programmatic_tool_calling"},
    {"type":"function","name":"read","description":"Read a project record",
     "parameters":{"type":"object","properties":{"path":{"type":"string"}}}}]},
    "environment":{"type":"none"},"input":"Read the project record."})");
}
bool StartBackground(ResponsesExecution& run, std::string* wire) {
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 10s));
  return Ok(run.Begin(wire)) && Ok(run.StartRunning(wire));
}
Json AgentResult(const AgentSessionView& view, size_t index) {
  const auto& action =
      view.session.GetArray("required_actions")->array.at(index);
  return Object(
      {{"events",
        Array({Object({{"type", String("agent.session.input.tool_result")},
                       {"turn_id", *view.turn.Find("id")},
                       {"call_id", *action.Find("call_id")},
                       {"success", Boolean(true)},
                       {"output", String("{\"value\":21}")}})})}});
}
}  // namespace

Q4T_TEST(agent_program_tools_disabled_explicit_and_omitted_settings) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  for (const int enabled : {-1, 0, 1}) {
    auto start = AgentRequest();
    auto& tools = Field(Field(start, "agent"), "tools").array;
    if (enabled >= 0) Set(&tools.front(), "enabled", Boolean(enabled));
    auto saved = HandleAgentRegistration(store, "POST", "/v1/agents",
                                         OutputJson(*start.Find("agent")),
                                         Config(), Access());
    Q4T_CHECK(Ok(saved));
    const auto& published = saved.value.GetArray("tools")->array;
    Q4T_CHECK(published.front().GetBool("enabled") == (enabled != 0) &&
              !published.back().Has("allowed_callers"));
    std::erase_if(start.object,
                  [](const auto& p) { return p.first == "agent"; });
    Set(&start, "agent_id", *saved.value.Find("id"));
    ResponsesExecution run(store);
    Q4T_CHECK(Ok(PrepareAgentSessionExecution(store, start, Config(), Access(),
                                              std::time(nullptr), run)));
    const auto generated = OutputJson(run.Generation().generation_request);
    Q4T_CHECK((generated.find(kResponsesProgramModelName) != generated.npos) ==
              (enabled != 0));
    const auto& declarations = run.Envelope().request.GetArray("tools")->array;
    Q4T_CHECK(declarations.size() == (enabled ? 2u : 1u) &&
              ResponsesToolAllows(declarations.back(), "direct") &&
              ResponsesToolAllows(declarations.back(), "programmatic") ==
                  (enabled != 0));
  }
  return true;
}

Q4T_TEST(agent_program_tools_check_new_dispatch_against_updated_schema) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto pending = Pending(store);
  const auto& output = *pending.GetArray("output");
  StateCipher cipher(store);
  std::vector<ResponsesProgramState> programs;
  Q4T_CHECK(Ok(OpenResponsesPrograms(cipher, output, Config(), Access(),
                                     &programs)) &&
            programs.size() == 1);
  const auto dispatch = Array({output.array.at(1)});
  auto tools = *Request().GetArray("tools");
  const auto check = [&] {
    return ValidateApplicationProgramCalls(programs.front(), tools, dispatch,
                                           Access());
  };
  Q4T_CHECK(Ok(check()));
  auto& path = Field(
      Field(Field(tools.array.back(), "parameters"), "properties"), "path");
  Set(&path, "enum", Array({String("docs/MODEL.md")}));
  Q4T_CHECK(Ok(check()));
  Set(&path, "enum", Array({String("docs/STATUS.md")}));
  Q4T_CHECK(check().code == "program_tool_denied");
  tools.array.pop_back();
  Q4T_CHECK(check().code == "program_tool_denied");
  return true;
}

Q4T_TEST(agent_program_tools_resume_by_owned_call_and_expose_sdk_children) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  auto session = PrepareAgentSessionExecution(
      store, AgentRequest(), Config(), Access(), std::time(nullptr), run);
  Q4T_CHECK(Ok(session));
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(StartBackground(run, &wire) &&
            run.Append(Code("const r=await tools.read({path:'docs/MODEL.md'});"
                            "text(r.value*2)"),
                       {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && waiting &&
            Ok(run.Finish(false, 1, {7, 0, 8, 0}, std::time(nullptr), &wire)));
  const auto id = session.value.GetString("id");
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
            view.session.GetString("status") == "requires_action" &&
            view.session.GetArray("required_actions")->array.size() == 1);
  auto supplied = AgentResult(view, 0);
  auto peer = Access();
  peer.scope += "-peer";
  bool replay = false;
  ResponsesExecution resumed(store);
  Q4T_CHECK(PrepareAgentSessionEvents(store, id, supplied, "result", Config(),
                                      peer, resumed, &replay)
                .http_status == 404);
  // An ordinary Responses request in the same authenticated project also
  // cannot consume an application's program, even with its exact child.
  const auto pending = run.PublicResponse();
  auto raw = Request();
  Set(&raw, "previous_response_id", *pending.Find("id"));
  Set(&raw, "input", Array({Result(pending)}));
  ResponsesExecution other(store);
  Q4T_CHECK(other.Prepare(raw, Config(), Access(), std::time(nullptr)).code ==
            "program_scope_mismatch");
  const auto disabled = Parse(R"({"agent":{"tools":[
    {"type":"programmatic_tool_calling","enabled":false}]}})");
  Q4T_CHECK(Ok(UpdateAgentSession(store, id, disabled, Config(), Access())));
  Q4T_CHECK(
      Ok(PrepareAgentSessionEvents(store, id, supplied, "result", Config(),
                                   Access(), resumed, &replay)) &&
      !replay && resumed.PendingProgramResume());
  Q4T_CHECK(StartBackground(resumed, &wire) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting);
  const auto native = resumed.PublicResponse();
  Q4T_CHECK(native.GetArray("output")->array.size() == 1 &&
            native.GetArray("output")->array.front().GetString("result") ==
                "42");
  ResponsesGenerationPlan next;
  Q4T_CHECK(
      Ok(resumed.ContinueFileSearch(0, Config(), {}, &next)) &&
      resumed.Append(Text("42"), {}, &wire) &&
      Ok(resumed.Finish(false, 0, {12, 0, 1, 0}, std::time(nullptr), &wire)));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
            view.turn.GetString("status") == "completed" &&
            view.items.array.size() == 4 &&
            view.items.array[1].GetString("type") == "function_call" &&
            view.items.array[2].GetString("type") == "function_call_output");
  AgentEventCursor cursor;
  Json events;
  bool settled = false;
  size_t children = 0;
  for (int batch = 0; batch < 8 && !settled; ++batch) {
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &events,
                                          &settled)));
    for (const auto& event : events.array) {
      ChatPlanError error;
      Q4T_CHECK(ValidateAgentSession(event, AgentSessionShape::kEvent, &error));
      const auto* item = event.Find("item");
      if (!item) continue;
      Q4T_CHECK(item->GetString("type") != "program" &&
                item->GetString("type") != "program_output" &&
                !item->Has("caller"));
      if (item->GetString("type") == "function_call" &&
          event.GetString("type") == "agent.session.turn.item.added") {
        Q4T_CHECK(event.GetInt("output_index", -1) == 0);
        ++children;
      }
    }
  }
  Q4T_CHECK(settled && children == 1);
  return true;
}

Q4T_TEST(
    agent_program_tools_cancel_retains_real_partial_result_without_replay) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  const auto session = PrepareAgentSessionExecution(
      store, AgentRequest(), Config(), Access(), std::time(nullptr), run);
  Q4T_CHECK(Ok(session));
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(StartBackground(run, &wire) &&
            run.Append(Code("const a=await Promise.all([tools.read({path:'a'}),"
                            "tools.read({path:'b'})]);text(a)"),
                       {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && waiting &&
            Ok(run.Finish(false, 1, {8, 0, 4, 0}, std::time(nullptr), &wire)));
  const auto id = session.value.GetString("id");
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
            view.session.GetArray("required_actions")->array.size() == 2);
  ResponsesExecution partial(store);
  bool replay = false;
  Q4T_CHECK(
      Ok(PrepareAgentSessionEvents(store, id, AgentResult(view, 1), "partial",
                                   Config(), Access(), partial, &replay)) &&
      !partial.Prepared());
  const auto cancel =
      Parse(R"({"events":[{"type":"agent.session.input.cancel"}]})");
  Q4T_CHECK(Ok(
      CancelAgentSessionTurn(store, nullptr, id, cancel, "cancel", Access())));
  const auto follow = Parse(R"({"events":[{"type":"agent.session.input.message",
    "input":[{"role":"user","content":[{"type":"input_text","text":"new question"}]}]}]})");
  ResponsesExecution next(store);
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, follow, "new", Config(),
                                         Access(), next, &replay)) &&
            !next.PendingProgramResume() && StartBackground(next, &wire));
  auto row = ResponsesState(store).ReadRecord(next.Id(), Access());
  Q4T_CHECK(Ok(row));
  const auto& history = row.value.GetArray("history")->array;
  size_t results = 0, ended = 0;
  for (const auto& item : history) {
    if (item.GetString("type") == "function_call_output") {
      Q4T_CHECK(item.Find("caller") &&
                item.Find("caller")->GetString("type") == "program" &&
                item.GetString("output") == "{\"value\":21}");
      ++results;
    } else if (item.GetString("type") == "program_output") {
      Q4T_CHECK(item.GetString("status") == "incomplete");
      ++ended;
    }
  }
  Q4T_CHECK(
      results == 1 && ended == 1 &&
      next.Append(Text("new answer"), {}, &wire) &&
      Ok(next.Finish(false, 0, {10, 0, 2, 0}, std::time(nullptr), &wire)));
  return true;
}

Q4T_TEST(
    responses_program_api_routes_and_choice_preserve_only_authorized_calls) {
  auto request = Request();
  Set(&request, "tool_choice",
      Object({{"type", String("programmatic_tool_calling")}}));
  Json tools, choice, effective;
  ChatPlanError error;
  Q4T_CHECK(
      NormalizeResponsesTools(request, &tools, &choice, &error, &effective));
  Q4T_CHECK(tools.array.size() == 1 &&
            tools.array[0].Find("function")->GetString("name") ==
                kResponsesProgramModelName &&
            choice.Find("function")->GetString("name") ==
                kResponsesProgramModelName &&
            effective.array.size() == 2);
  Set(&request, "tool_choice", Parse(R"({"type":"function","name":"read"})"));
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  Set(&Field(request, "tools").array[1], "allowed_callers",
      Parse(R"(["direct","programmatic"])"));
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error) &&
            tools.array.size() == 2);
  auto& definitions = Field(request, "tools").array;
  definitions.push_back(definitions.front());
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  return true;
}

Q4T_TEST(
    responses_program_api_direct_output_cannot_bypass_program_only_policy) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  auto direct = Code("unused");
  direct.call.name = "read";
  direct.call.arguments = "{\"path\":\"docs/MODEL.md\"}";
  Q4T_CHECK(!run.Append(direct, {}, &wire) && wire.empty());
  ResponsesExecution::ObserveError(&run, 502, "Invalid direct route",
                                   "invalid_tool");
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_program_api_resume_errors_address_submitted_results) {
  bool matched = true;
  for (const bool shared : {false, true}) {
    Fixture f;
    Json pending;
    auto req = Request();
    {
      ObjectStore objects(f.options);
      if (shared) {
        auto created =
            ConversationState(objects).Create(Object(), Array(), Access());
        Q4T_CHECK(Ok(created));
        Set(&req, "conversation", *created.value.Find("id"));
      }
      pending = Pending(objects, req);
    }
    ObjectStore objects(f.options);
    if (!shared) Set(&req, "previous_response_id", *pending.Find("id"));
    const auto history = [&] {
      return shared ? ConversationState(objects).ListItems(
                          req.GetString("conversation"), {}, Access())
                    : ResponsesState(objects).Retrieve(pending.GetString("id"),
                                                       Access());
    };
    auto before = history();
    Q4T_CHECK(Ok(before));
    // A new definition cannot replace the live program's original contract.
    Set(&Field(req, "tools").array[1], "output_schema", Object());
    for (bool schema : {true, false}) {
      auto result =
          Result(pending, schema ? R"({"value":"wrong"})" : R"({"value":21})");
      if (!schema)
        Set(&Field(result, "caller"), "caller_id", String("unrelated"));
      Set(&req, "input", Array({result}));
      ResponsesExecution rejected(objects);
      const auto error = rejected.Prepare(req, Config(), Access(), 45);
      auto count = req;
      std::erase_if(count.object, [](const auto& p) {
        return p.first == "max_output_tokens";
      });
      auto config = Config();
      config.count_input_only = true;
      ResponsesEnvelope envelope;
      ResponsesGenerationPlan generation;
      const auto counted = PrepareResponsesTokenCount(
          count, config, objects, Access(), &envelope, &generation);
      for (const auto* failure : {&error, &counted}) {
        Q4T_CHECK(failure->http_status == 400 && !failure->commit_unknown);
        Q4T_CHECK(failure->code ==
                  (schema ? "invalid_tool_output" : "invalid_program_state"));
        const auto path = failure->value.GetString("param");
        if (path != (schema ? "input[0].output" : "input[0]")) {
          std::fprintf(stderr, "%s %s %s %s\n",
                       shared ? "conversation" : "previous",
                       failure == &error ? "create" : "count",
                       failure->code.c_str(), path.c_str());
          matched = false;
        }
      }
      Q4T_CHECK(!rejected.Prepared());
      auto after = history();
      Q4T_CHECK(Ok(after) &&
                OutputJson(before.value) == OutputJson(after.value));
    }
    Set(&req, "input", Array({Result(pending)}));
    ResponsesExecution resumed(objects);
    std::string wire;
    bool waiting;
    Q4T_CHECK(Ok(resumed.Prepare(req, Config(), Access(), 46)) &&
              Ok(resumed.Begin(&wire)) &&
              Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
              Ok(resumed.Finish(false, 0, {}, 47, &wire)));
    const auto response = resumed.PublicResponse();
    const auto& output = response.GetArray("output")->array;
    Q4T_CHECK(output.size() == 1 && output.front().GetString("result") == "42");
  }
  Q4T_CHECK(matched);
  return true;
}

Json VideoChildParts() {
  std::ifstream video(std::filesystem::path(__FILE__).parent_path() /
                          "fixtures/file_video/vp9.webm",
                      std::ios::binary);
  if (!video) throw std::runtime_error("video fixture missing");
  std::string bytes(std::istreambuf_iterator<char>(video), {}), encoded;
  if (!q4t::io::EncodeBase64(bytes, 1024 * 1024, &encoded))
    throw std::runtime_error("invalid video fixture");
  auto parts = Parse(R"([
      {"type":"input_file","filename":"readme.txt","file_data":"dGhvcjQy"},
      {"type":"input_file","filename":"clip.webm"},
      {"type":"input_text","text":"end"}])");
  Set(&parts.array[1], "file_data", String(encoded));
  return parts;
}

std::string UploadProgramText(ObjectStore& objects, std::string_view tenant) {
  const BinaryAccess access{std::string(tenant), Access().deadline, {}};
  FileUpload upload(objects, access, "multipart/form-data; boundary=program");
  const std::string body =
      "--program\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
      "user_data\r\n--program\r\nContent-Disposition: form-data; "
      "name=\"file\"; filename=\"result.txt\"\r\n\r\n"
      "project-query-42\r\n--program--\r\n";
  if (!upload.Feed(body, access.deadline).ok())
    throw std::runtime_error("program result upload");
  const auto reply = upload.Finish();
  if (!reply.ok()) throw std::runtime_error(reply.message);
  return reply.value.GetString("id");
}

Q4T_TEST(responses_program_api_new_file_after_inline_replay) {
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  config.allow_media = true;
  const auto file = UploadProgramText(objects, Access().scope);
  const auto foreign = UploadProgramText(objects, "client:foreign-program");
  for (bool video : {false, true}) {
    auto req = Request();
    Set(&req, "store", Boolean(false));
    const auto first = Pending(
        objects, req,
        "const r=await tools.read({path:'intro'});"
        "const s=await tools.read({path:'next'});"
        "text([r.length,s[0].text.includes('project-query-42')].join('/'));");
    auto items = Array(
        {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
    for (const auto& item : first.GetArray("output")->array)
      items.array.push_back(item);
    auto result = Result(first);
    const std::string url =
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAA"
        "KEAPFkHeRLAAAAAElFTkSuQmCC";
    Set(&result, "output",
        video ? VideoChildParts()
              : Array({Object({{"type", String("input_image")},
                               {"image_url", String(url)},
                               {"detail", String("auto")}})}));
    items.array.push_back(result);
    Set(&req, "input", items);
    ResponsesExecution second(objects);
    std::string wire;
    bool waiting = false;
    Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
              Ok(second.Begin(&wire)) &&
              Ok(second.RunPrograms(0, &waiting, Silent)) && waiting &&
              Ok(second.Finish(false, 0, {}, 46, &wire)));
    const auto response = second.PublicResponse();
    const auto& call = response.GetArray("output")->array.at(0);
    items.array.push_back(call);
    Set(&result, "call_id", *call.Find("call_id"));
    Set(&result, "output",
        Array({Object(
            {{"type", String("input_file")}, {"file_id", String(file)}})}));
    items.array.push_back(result);
    Set(&req, "input", items);
    auto count_req = req;
    std::erase_if(count_req.object, [](const auto& field) {
      return field.first == "max_output_tokens" || field.first == "store";
    });
    // Exactly one charge for each original byte across both phases.
    auto budget = std::make_shared<FileExpansionOptions>();
    if (video) {
      budget->max_source_bytes =
          6 + 996 + std::string_view("project-query-42").size();
      budget->max_files = 3;
    }
    auto bounded = config;
    bounded.file_inputs = budget;
    auto counting = bounded;
    counting.count_input_only = true;
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan tally;
    const auto count = PrepareResponsesTokenCount(count_req, counting, objects,
                                                  Access(), &envelope, &tally);
    ResponsesExecution third(objects);
    const auto prepare = third.Prepare(req, bounded, Access(), 47);
    Q4T_CHECK(Ok(prepare) && Ok(count));
    Q4T_CHECK(
        OutputJson(tally.input.items.array.back()).find("project-query-42") !=
        std::string::npos);
    if (video) {
      const auto denied = [&](const Json& history, int status,
                              std::string_view param) {
        auto source = count_req;
        Set(&source, "input", history);
        ResponsesGenerationPlan ignored;
        const auto counted = PrepareResponsesTokenCount(
            source, counting, objects, Access(), &envelope, &ignored);
        Set(&source, "store", Boolean(false));
        ResponsesExecution invalid(objects);
        const auto failed = invalid.Prepare(source, bounded, Access(), 47);
        for (const auto* error : {&failed, &counted}) {
          if (error->http_status != status || error->commit_unknown ||
              error->value.GetString("param") != param) {
            Ok(*error);
            return false;
          }
        }
        return !invalid.Prepared();
      };
      constexpr std::string_view current = "input[5].output[0].file_id";
      --budget->max_source_bytes;
      Q4T_CHECK(denied(items, 413, current));
      ++budget->max_source_bytes;
      for (const auto& id : {foreign, std::string("file_absent")}) {
        auto bad = items;
        Set(&Field(bad.array.back(), "output").array.front(), "file_id",
            String(id));
        Q4T_CHECK(denied(bad, 404, current));
        // Wrong earlier context must fail before the file lookup.
        Set(&Field(bad.array[3], "output").array.back(), "text",
            String("changed"));
        Q4T_CHECK(denied(bad, 400, "input[4]"));
      }
    }
    Q4T_CHECK(Ok(third.Begin(&wire)) &&
              Ok(third.RunPrograms(0, &waiting, Silent)) && !waiting &&
              Ok(third.Finish(false, 0, {}, 48, &wire)));
    const auto last = third.PublicResponse();
    const auto& final = last.GetArray("output")->array;
    // Video expands into metadata then frames between the TXT and tail text.
    Q4T_CHECK(final.size() == 1 && final.front().GetString("result") ==
                                       (video ? "4/true" : "1/true"));
  }
  return true;
}

Q4T_TEST(responses_program_api_history_budgets_use_consistent_forms) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto first =
      Pending(objects, Request(),
              "const r=await tools.read({path:'one'});"
              "const s=await tools.read({path:'two'});text('ok');");
  const auto part = [](size_t bytes, char ch) {
    std::string encoded;
    if (!q4t::io::EncodeBase64(std::string(bytes, ch), 4 << 20, &encoded))
      throw std::runtime_error("program budget fixture");
    return Object({{"type", String("input_file")},
                   {"filename", String("result.txt")},
                   {"file_data", String(std::move(encoded))}});
  };
  auto req = Request();
  Set(&req, "previous_response_id", *first.Find("id"));
  auto result = Result(first);
  Set(&result, "output", Array({part(1638400, '\\')}));
  Set(&req, "input", Array({result}));
  ResponsesExecution second(objects);
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(Ok(second.Prepare(req, Config(), Access(), 45)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.RunPrograms(0, &waiting, Silent)) && waiting &&
            Ok(second.Finish(false, 0, {}, 46, &wire)));
  const auto response = second.PublicResponse();
  const auto& call = response.GetArray("output")->array.at(0);
  Set(&req, "previous_response_id", *response.Find("id"));
  Set(&result, "call_id", *call.Find("call_id"));
  std::erase_if(req.object, [](const auto& field) {
    return field.first == "max_output_tokens";
  });
  for (bool over : {false, true}) {
    Set(&result, "output", Array({part(over ? 2 << 20 : 1572864, 'a')}));
    Set(&req, "input", Array({result}));
    ResponsesExecution third(objects);
    const auto prepare = third.Prepare(req, Config(), Access(), 47);
    auto counting = Config();
    counting.count_input_only = true;
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan tally;
    const auto count = PrepareResponsesTokenCount(req, counting, objects,
                                                  Access(), &envelope, &tally);
    if (over) {
      Q4T_CHECK(!third.Prepared() && prepare.code == "invalid_program_state" &&
                count.code == "invalid_program_state");
    } else {
      Q4T_CHECK(Ok(prepare) && Ok(count));
    }
  }
  return true;
}

Q4T_TEST(responses_program_api_stateless_video_result_binds_child) {
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  config.allow_media = true;
  auto req = Request();
  Set(&req, "store", Boolean(false));
  const auto first = Pending(
      objects, req,
      "const r=await tools.read({path:'docs/MODEL.md'});"
      "const v=r.find(p=>p.type==='input_video_frames');"
      "let s;try{s=await tools.read({path:'x'.repeat(131061)});}catch(e){"
      "s=await tools.read({path:'again'});}"
      "text([v.video_frames.length,r[r.length-1].text,s.value].join('/'));");
  auto items = Array(
      {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
  for (const auto& item : first.GetArray("output")->array)
    items.array.push_back(item);
  auto output = Result(first);
  Set(&output, "output", VideoChildParts());
  items.array.push_back(output);
  Set(&req, "input", items);
  ResponsesExecution second(objects);
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.RunPrograms(0, &waiting, Silent)) && waiting &&
            Ok(second.Finish(false, 0, {}, 46, &wire)));
  const auto response = second.PublicResponse();
  const auto& calls = response.GetArray("output")->array;
  Q4T_CHECK(calls.size() == 1 && calls.front().GetString("name") == "read");
  // The complete JSON argument string, including {"path":""}, is 128 KiB.
  Q4T_CHECK(calls.front().GetString("arguments").size() == 131072);
  items.array.push_back(calls.front());
  auto answer = Result(first);
  Set(&answer, "call_id", *calls.front().Find("call_id"));
  items.array.push_back(answer);
  Set(&req, "input", items);
  const auto count = [&](Json request, ResponsesGenerationPlan* generation) {
    std::erase_if(request.object, [](const auto& field) {
      return field.first == "max_output_tokens" || field.first == "store";
    });
    auto counting = config;
    counting.count_input_only = true;
    ResponsesEnvelope envelope;
    return PrepareResponsesTokenCount(request, counting, objects, Access(),
                                      &envelope, generation);
  };
  ResponsesGenerationPlan tally;
  const auto counted = count(req, &tally);
  ResponsesExecution third(objects);
  const auto prepared = third.Prepare(req, config, Access(), 47);
  const bool admitted = Ok(prepared);
  Q4T_CHECK(Ok(counted) && admitted);
  const auto& parts = tally.input.items.array.at(3).GetArray("output")->array;
  const auto frame = std::ranges::find_if(parts, [](const auto& part) {
    return part.GetString("type") == "input_video_frames";
  });
  Q4T_CHECK(frame != parts.end() &&
            frame->GetArray("video_frames")->array.size() == 6);
  const auto rejected = [&](const Json& input, int status,
                            std::string_view code, std::string_view path) {
    auto bad = req;
    Set(&bad, "input", input);
    ResponsesGenerationPlan ignored;
    const auto count_error = count(bad, &ignored);
    ResponsesExecution invalid(objects);
    const auto create_error = invalid.Prepare(bad, config, Access(), 47);
    for (const auto* error : {&count_error, &create_error}) {
      if (error->http_status != status || error->commit_unknown ||
          (!code.empty() && error->code != code) ||
          !error->value.GetString("param").starts_with(path)) {
        Ok(*error);
        return false;
      }
    }
    return !invalid.Prepared();
  };
  auto changed = items;
  Set(&Field(changed.array[3], "output").array.back(), "text",
      String("changed"));
  Q4T_CHECK(rejected(changed, 400, "invalid_program_state", "input[4]"));
  changed = items;
  Set(&changed.array[4], "arguments", String(R"({"path":"other"})"));
  // Token counting does not run the program. The VM checks the actual
  // arguments before it can emit any new invocation or terminal output.
  auto altered = req;
  Set(&altered, "input", changed);
  ResponsesExecution mismatch(objects);
  std::string buffer;
  Q4T_CHECK(Ok(mismatch.Prepare(altered, config, Access(), 47)) &&
            Ok(mismatch.Begin(&buffer)));
  bool published = false;
  const auto refused = mismatch.RunPrograms(0, &waiting, [&](const auto&) {
    published = true;
    return true;
  });
  Q4T_CHECK(refused.http_status == 400 &&
            refused.code == "invalid_program_state" && !published);
  const auto too_large =
      OutputJson(Object({{"path", String(std::string(131062, 'x'))}}));
  Q4T_CHECK(too_large.size() == 131073);
  Set(&changed.array[4], "arguments", String(too_large));
  Q4T_CHECK(
      rejected(changed, 400, "invalid_program_state", "input[4].arguments"));
  changed = items;
  auto wrong_id = changed.array[4].GetString("call_id");
  wrong_id.back() = wrong_id.back() == '0' ? '1' : '0';
  Set(&changed.array[4], "call_id", String(wrong_id));
  Set(&changed.array[5], "call_id", String(wrong_id));
  Q4T_CHECK(rejected(changed, 400, "invalid_program_state", "input[4]"));
  changed = items;
  Field(changed.array[3], "output").array[1] = *frame;
  Q4T_CHECK(rejected(changed, 400, "", "input[3]"));
  // No new acquisition is authorized while proving the prior context.
  std::string shortcut;
  Q4T_CHECK(q4t::io::EncodeBase64(
      R"({"url":"https://docs.google.com/document/d/sample/edit"})", 1024,
      &shortcut));
  for (
      const auto& source :
      {Parse(
           R"({"type":"input_file","file_url":"https://example.invalid/sample.webm"})"),
       Parse(
           R"({"type":"input_image","image_url":"https://example.invalid/sample.png","detail":"auto"})"),
       Parse(R"({"type":"input_file","file_id":"file_example"})"),
       Object({{"type", String("input_file")},
               {"filename", String("link.gdoc")},
               {"file_data", String(shortcut)}})}) {
    changed = items;
    Field(changed.array[3], "output").array[0] = source;
    Q4T_CHECK(
        rejected(changed, 400, "invalid_program_state", "input[3].output[0]"));
  }
  auto budget = std::make_shared<FileExpansionOptions>();
  budget->max_source_bytes = 256;
  config.file_inputs = budget;
  Q4T_CHECK(rejected(items, 413, "file_input_capacity_exceeded",
                     "input[3].output[1]"));
  config.file_inputs.reset();
  Q4T_CHECK(Ok(third.Begin(&wire)) &&
            Ok(third.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(third.Finish(false, 0, {}, 48, &wire)));
  const auto last = third.PublicResponse();
  const auto& final = last.GetArray("output")->array;
  Q4T_CHECK(final.size() == 1 &&
            final.front().GetString("result") == "6/end/21");
  for (const auto* value : {&first, &response, &last})
    Q4T_CHECK(ResponsesState(objects)
                  .Retrieve(value->GetString("id"), Access())
                  .http_status == 404);
  return true;
}

namespace {
// Project rows from the rev794 combined delivery receipt. The summary and
// usage in these tests are explicit step fixtures, not inference evidence.
constexpr auto kProgramCsv =
    "metric,methods\nrequired,231\ndeclared,219\nexact,217\n";
constexpr auto kProgramSheet =
    R"({"summary":"fixture rev794","headers":["metric","methods"]})";
constexpr auto kProgramReadsSheet =
    "const r=await tools.read({path:'release.csv'});"
    "const t=JSON.parse(r[0].text.split('\\n')[1]).sheets[0];"
    "const a=t.augmentation;"
    "const s=await tools.read({path:t.rows[2][0]});"
    "text([t.rows[2][1],a.summary,a.headers.join('-'),s.value].join('/'));";

Json SheetResult(const Json& first) {
  auto item = Result(first);
  std::string encoded;
  if (!q4t::io::EncodeBase64(kProgramCsv, 1024, &encoded))
    throw std::runtime_error("CSV encoding failed");
  Set(&item, "output",
      Array({Object({{"type", String("input_file")},
                     {"filename", String("release.csv")},
                     {"file_data", String(encoded)}})}));
  return item;
}

Json SheetAnswer(const Json& first, const Json& second) {
  auto item = Result(first);
  Set(&item, "call_id",
      *second.GetArray("output")->array.at(0).Find("call_id"));
  return item;
}

Json SheetCount(Json req) {
  std::erase_if(req.object, [](const auto& field) {
    return field.first == "max_output_tokens" || field.first == "store";
  });
  return req;
}

bool FinishSheetProgram(ResponsesExecution& run, bool suspended,
                        Json* response) {
  std::string wire;
  bool waiting = false;
  if (!run.Begun() && !Ok(run.Begin(&wire))) return false;
  if (!Ok(run.RunPrograms(0, &waiting, Silent)) || waiting != suspended ||
      !Ok(run.Finish(false, 0, {}, 49, &wire)))
    return false;
  *response = run.PublicResponse();
  const auto& items = response->GetArray("output")->array;
  if (items.size() != 1) return false;
  const auto& item = items.front();
  return suspended ? item.GetString("arguments") == R"({"path":"declared"})"
                   : item.GetString("result") ==
                         "219/fixture rev794/metric-methods/21";
}
}  // namespace

Q4T_TEST(responses_program_api_sheet_checkpoint_continuation) {
  Fixture f;
  auto config = Config();
  auto limits = std::make_shared<FileExpansionOptions>();
  limits->summary_output_tokens = 64;
  limits->total_summary_output_tokens = 64;
  config.file_inputs = limits;
  Json first, second;
  std::string id, raw;
  {
    ObjectStore objects(f.options);
    first = Pending(objects, Request(), kProgramReadsSheet);
    auto req = Request();
    Set(&req, "previous_response_id", *first.Find("id"));
    Set(&req, "background", Boolean(true));
    Set(&req, "input", Array({SheetResult(first)}));
    ResponsesExecution queued(objects);
    std::string wire;
    Q4T_CHECK(Ok(queued.Prepare(req, config, Access(), 45, true)) &&
              queued.PendingFileSheets() && !queued.GenerationReady() &&
              queued.FileOutputBudget() == 64 && Ok(queued.Begin(&wire)));
    id = queued.Id();
    const auto record = ResponsesState(objects).ReadRecord(id, Access());
    Q4T_CHECK(Ok(record) && record.value.GetArray("input_snapshots"));
    raw = OutputJson(*record.value.GetArray("input_snapshots"));
  }
  {
    ObjectStore objects(f.options);
    ResponsesExecution resumed(objects);
    std::string wire;
    Q4T_CHECK(Ok(resumed.RestoreQueued(id, config, Access())) &&
              resumed.PendingFileSheets() && !resumed.GenerationReady() &&
              Ok(resumed.StartRunning(&wire)));
    FileSheetStep step;
    Q4T_CHECK(Ok(resumed.NextFileSheet(config, &step)));
    Q4T_CHECK(step.request.GetInt("max_completion_tokens") == 64 &&
              OutputJson(step.request).find("declared") != std::string::npos);
    const auto complete = [&](const std::string& text, uint64_t tokens) {
      return resumed.CompleteFileSheet(step, text, "stop", 237, tokens, config);
    };
    Q4T_CHECK(complete(R"({"summary":"bad","headers":["only"]})", 17).code ==
              "file_augmentation_invalid");
    Q4T_CHECK(complete(kProgramSheet, 65).code ==
              "file_augmentation_incomplete");
    Q4T_CHECK(!resumed.GenerationReady() && resumed.PendingFileSheets());
    Q4T_CHECK(Ok(complete(kProgramSheet, 22)) && resumed.GenerationReady() &&
              !resumed.PendingFileSheets() && resumed.FileOutputBudget() == 0);
    const auto* usage = resumed.FileUsage();
    Q4T_CHECK(usage->model_steps == 1 && usage->model_input_tokens == 237 &&
              usage->model_output_tokens == 22);
    auto saved = ResponsesState(objects).ReadRecord(id, Access());
    Q4T_CHECK(Ok(saved) &&
              OutputJson(*saved.value.GetArray("input_snapshots")) != raw);
    Q4T_CHECK(FinishSheetProgram(resumed, true, &second));
  }
  ObjectStore objects(f.options);
  auto req = Request();
  Set(&req, "previous_response_id", *second.Find("id"));
  auto answer = SheetAnswer(first, second);
  Set(&req, "input", Array({answer}));
  auto counting = config;
  counting.count_input_only = true;
  ResponsesGenerationPlan tally;
  ResponsesEnvelope envelope;
  FileExpansionUsage usage;
  uint64_t budget = 123;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(SheetCount(req), counting, objects,
                                          Access(), &envelope, &tally, {},
                                          &usage, nullptr, false, &budget)));
  Q4T_CHECK(!budget && !usage.model_steps && !usage.model_input_tokens &&
            !usage.model_output_tokens &&
            OutputJson(tally.input.items).find("fixture rev794") !=
                std::string::npos);
  ResponsesExecution next(objects);
  Q4T_CHECK(Ok(next.Prepare(req, config, Access(), 47)) &&
            next.GenerationReady() && !next.PendingFileSheets() &&
            !next.FileUsage()->model_steps);
  Json frozen;
  Q4T_CHECK(Ok(next.FreezeInputs(&frozen)));
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreInputs(frozen, config, Access(), 48)) &&
            !restored.PendingFileSheets() &&
            !restored.FileUsage()->model_steps);
  Json final;
  Q4T_CHECK(FinishSheetProgram(restored, false, &final));
  return true;
}

Q4T_TEST(responses_program_api_sheet_stateless_continuation) {
  Fixture f;
  ObjectStore objects(f.options);
  auto req = Request();
  Set(&req, "store", Boolean(false));
  auto first = Pending(objects, req, kProgramReadsSheet);
  auto items = Array(
      {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
  for (const auto& item : first.GetArray("output")->array)
    items.array.push_back(item);
  items.array.push_back(SheetResult(first));
  Set(&req, "input", items);
  auto config = Config();
  auto limits = std::make_shared<FileExpansionOptions>();
  limits->summary_output_tokens = 64;
  limits->total_summary_output_tokens = 64;
  limits->max_files = 1;
  limits->max_source_bytes = std::string_view(kProgramCsv).size();
  config.file_inputs = limits;
  ResponsesExecution second(objects);
  FileSheetStep step;
  std::string wire;
  Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
            Ok(second.NextFileSheet(config, &step)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                        config)));
  Json intermediate;
  Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
  items.array.push_back(intermediate.GetArray("output")->array.at(0));
  items.array.push_back(SheetAnswer(first, intermediate));
  Set(&req, "input", items);
  ResponsesExecution third(objects);
  const auto prepared = third.Prepare(req, config, Access(), 47);
  auto counting = config;
  counting.count_input_only = true;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan tally;
  FileExpansionUsage usage;
  uint64_t budget = 0;
  int invocations = 0;
  const auto count = [&](std::string_view output) {
    return PrepareResponsesTokenCount(
        SheetCount(req), counting, objects, Access(), &envelope, &tally,
        [&](FileExpansion& files) {
          ++invocations;
          FileSheetStep work;
          auto opened = files.NextSheet(config, &work);
          if (!opened.ok()) return opened;
          return files.CompleteSheet(work, output, "stop", 237, 22);
        },
        &usage, nullptr, false, &budget);
  };
  Q4T_CHECK(Ok(prepared) && third.PendingProgramReplay() && !third.Prepared() &&
            !third.GenerationReady());
  // Validation freezes private row data only. Execution must still prove
  // the old call before it can begin, publish or claim a later tool.
  const auto access = Access();
  BatchInputRow row;
  row.line = 1;
  row.custom_id = "sheet";
  row.body = req;
  BatchPreparedInput batch;
  const auto validation = BatchPreparation(objects).Prepare(
      {access.scope, access.deadline, access.cancelled}, "batch_sheet",
      "/v1/responses", row, config, &batch);
  auto different = Access();
  different.scope = "client:other";
  ResponsesExecution clean(objects);
  Json other_inputs;
  Q4T_CHECK(Ok(clean.Prepare(Request(), config, different, 40)) &&
            Ok(clean.FreezeInputs(&other_inputs)));
  const auto original_id = third.Id();
  const auto frozen_restore =
      third.RestoreInputs(other_inputs, config, different, 47);
  ResponsesExecution pending(objects);
  Q4T_CHECK(Ok(pending.Prepare(req, config, Access(), 47)) &&
            pending.PendingProgramReplay());
  const auto queued_restore =
      pending.RestoreQueued("resp_missing", config, different);
  Q4T_CHECK(Ok(validation) && !validation.commit_unknown);
  const BinaryAccess storage{access.scope, access.deadline, access.cancelled};
  BatchTokenCodec codec;
  int encoded = 0;
  codec.encode = [&](auto, auto*) {
    ++encoded;
    return q4t::Status{};
  };
  codec.decode = [](const auto&, auto*) { return q4t::Status{}; };
  for (int mode : {0, 1, 2}) {
    if (mode) {
      batch = {};
      Set(&row.body, "background", Boolean(mode == 2));
      if (mode == 2) Set(&row.body, "store", Boolean(true));
      Q4T_CHECK(Ok(BatchPreparation(objects).Prepare(
          storage, "batch_sheet", "/v1/responses", row, config, &batch)));
    }
    auto checkpoint =
        batch.inline_input.IsNull()
            ? Object(
                  {{"input_snapshots",
                    Array({Object(
                        {{"snapshot", InputSnapshotReference(batch.reference)},
                         {"binding_sha256", String(batch.binding_sha256)}})})}})
            : Object({{"prepared_inline", batch.inline_input}});
    auto altered = row;
    altered.custom_id = "other";
    Json input;
    Q4T_CHECK(!BatchPreparation(objects)
                   .Read(storage, "batch_sheet", "/v1/responses", altered,
                         checkpoint, &input)
                   .ok());
    Q4T_CHECK(Ok(BatchPreparation(objects).Read(
        storage, "batch_sheet", "/v1/responses", row, checkpoint, &input)));
    BatchInputBudget estimate;
    BatchRateBudget reserve;
    Q4T_CHECK(Ok(MeasureBatchInput(objects, "/v1/responses", row, input, config,
                                   storage, codec, &estimate, &reserve)) &&
              !estimate.exact && !reserve.input_exact &&
              reserve.preparation_output == 64 && encoded == 0);
    // No client limit was supplied. Later results and tools are still
    // hidden behind the first pending proof, so a bound on the currently
    // visible sheet alone is insufficient.
    auto multi = config;
    auto expanded = std::make_shared<FileExpansionOptions>(*limits);
    expanded->max_files = 32;
    expanded->max_source_bytes = kFileInputBytes;
    expanded->total_summary_output_tokens = 8192;
    expanded->extraction.document.max_sheets = 190;
    multi.file_inputs = expanded;
    BatchRateBudget local;
    Q4T_CHECK(Ok(MeasureBatchInput(objects, "/v1/responses", row, input, multi,
                                   storage, codec, &estimate, &local)) &&
              !local.input_exact && local.preparation_output == 8192 &&
              local.prompt_capacity >=
                  (expanded->extraction.document.max_sheets + 6) *
                      multi.max_len &&
              local.Total() <= kBatchTokenLimit && encoded == 0);
    expanded->extraction.document.max_sheets = 7;
    BatchRateBudget smaller;
    Q4T_CHECK(Ok(MeasureBatchInput(objects, "/v1/responses", row, input, multi,
                                   storage, codec, &estimate, &smaller)) &&
              local.prompt_capacity ==
                  smaller.prompt_capacity + (190 - 7) * multi.max_len &&
              encoded == 0);
    ResponsesExecution execution(objects);
    auto other_body = row.body;
    Set(&other_body, "temperature", Number(1));
    ResponsesExecution other(objects);
    Q4T_CHECK(
        !other.RestoreInputs(input, config, access, 48, nullptr, &other_body)
             .ok());
    ResponsesExecution no_source(objects), foreign_row(objects),
        changed_policy(objects);
    auto wrong_options = input;
    Set(&Field(wrong_options, "options"), "tools", Array());
    Q4T_CHECK(
        !no_source.RestoreInputs(input, config, access, 48).ok() &&
        !foreign_row
             .RestoreInputs(input, config, different, 48, nullptr, &row.body)
             .ok() &&
        changed_policy
                .RestoreInputs(wrong_options, config, access, 48, nullptr,
                               &row.body)
                .code == "response_prepared_policy_changed" &&
        !changed_policy.PendingProgramReplay() && !changed_policy.Prepared() &&
        !changed_policy.Begin(&wire).ok());
    Q4T_CHECK(Ok(execution.RestoreInputs(input, config, access, 48, nullptr,
                                         &row.body)) &&
              !execution.Prepared() && execution.PendingProgramReplay() &&
              execution.BindRateDomain(ClientRateDomain::kBatch) &&
              !execution.Begin(&wire).ok() && wire.empty() &&
              Ok(execution.NextFileSheet(config, &step)));
    auto reply = execution.CompleteFileSheet(step, kProgramSheet, "stop", 237,
                                             22, config);
    Q4T_CHECK(Ok(reply) && execution.Prepared() &&
              execution.GenerationReady() && !execution.Begun() &&
              execution.FileUsage()->model_steps == 1);
    if (mode != 2) {
      Json final;
      Q4T_CHECK(FinishSheetProgram(execution, false, &final));
    } else {
      Q4T_CHECK(!execution.Begin(&wire).ok() && wire.empty());
    }
    BatchPreparation(objects).Published(storage, &batch, false);
  }
  Q4T_CHECK(!frozen_restore.ok() && !queued_restore.ok() &&
            third.Id() == original_id && third.Scope() == access.scope &&
            pending.Scope() == access.scope && pending.PendingProgramReplay());
  Q4T_CHECK(Ok(pending.NextFileSheet(config, &step)) &&
            Ok(pending.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                         config)) &&
            pending.GenerationReady());
  Json frozen;
  Q4T_CHECK(!third.Begin(&wire).ok() && wire.empty() &&
            !third.FreezeInputs(&frozen).ok());
  Q4T_CHECK(Ok(count(kProgramSheet)) && invocations == 1 && budget == 64 &&
            usage.model_steps == 1 && usage.model_input_tokens == 237 &&
            usage.model_output_tokens == 22 && usage.files == 1 &&
            usage.source_bytes == limits->max_source_bytes);
  Q4T_CHECK(
      Ok(third.NextFileSheet(config, &step)) &&
      Ok(third.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                 config)) &&
      third.Prepared() && third.GenerationReady() &&
      !third.PendingProgramReplay() && !third.PendingFileSheets() &&
      third.FileUsage()->model_steps == 1 &&
      third.FileUsage()->model_output_tokens == 22 &&
      third.FileUsage()->source_bytes == limits->max_source_bytes &&
      !third.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22, config)
           .ok());
  Json final;
  Q4T_CHECK(FinishSheetProgram(third, false, &final));
  for (const auto* value : {&first, &intermediate, &final})
    Q4T_CHECK(ResponsesState(objects)
                  .Retrieve(value->GetString("id"), Access())
                  .http_status == 404);

  // Even a well-formed new summary cannot replace what the next call saw.
  constexpr auto changed =
      R"({"summary":"different","headers":["metric","methods"]})";
  const auto mismatch = count(changed);
  Q4T_CHECK(
      mismatch.http_status == 400 && mismatch.code == "invalid_program_state" &&
      mismatch.value.GetString("param") == "input[4]" && invocations == 2);
  // The exact original prompt, including the summary token budget, is
  // authenticated even if the text returned by the model is identical.
  counting.file_inputs.reset();
  const auto policy_change = count(kProgramSheet);
  Q4T_CHECK(policy_change.http_status == 400 &&
            policy_change.code == mismatch.code && invocations == 3);
  counting.file_inputs = limits;
  auto submitted = req;
  Set(&submitted, "store", Boolean(true));
  // A new file must not be opened, nor a public write begun, on a mismatch.
  Field(submitted, "input")
      .array.push_back(Parse(
          R"({"role":"user","content":[{"type":"input_file","file_id":"file_missing"}]})"));
  ResponsesExecution invalid(objects);
  Q4T_CHECK(Ok(invalid.Prepare(submitted, config, Access(), 47)) &&
            Ok(invalid.NextFileSheet(config, &step)));
  const auto rejected =
      invalid.CompleteFileSheet(step, changed, "stop", 237, 22, config);
  Q4T_CHECK(
      rejected.http_status == 400 && rejected.code == mismatch.code &&
      rejected.value.GetString("param") == "input[4]" &&
      !invalid.PendingProgramReplay() && !invalid.Prepared() &&
      !invalid.Begin(&wire).ok() && !invalid.FreezeInputs(&frozen).ok() &&
      ResponsesState(objects).Retrieve(invalid.Id(), Access()).http_status ==
          404);
  auto other = Access();
  other.scope = "client:other";
  ResponsesExecution foreign(objects);
  Q4T_CHECK(!foreign.Prepare(req, config, other, 47).ok() &&
            !foreign.PendingProgramReplay());
  auto altered = items;
  Field(altered.array[3], "output").array.front() =
      Parse(R"({"type":"input_file","file_id":"file_missing"})");
  Set(&req, "input", altered);
  const auto missing = count(kProgramSheet);
  Q4T_CHECK(missing.http_status == 400 && invocations == 3 &&
            missing.code == "invalid_program_state" &&
            missing.value.GetString("param") == "input[3].output[0].file_id");
  auto wrong = items.array[4].GetString("call_id");
  wrong.back() = wrong.back() == 'a' ? 'b' : 'a';
  Set(&items.array[4], "call_id", String(wrong));
  Set(&items.array[5], "call_id", String(wrong));
  Set(&req, "input", items);
  const auto forged = count(kProgramSheet);
  Q4T_CHECK(forged.http_status == 400 && forged.code == mismatch.code &&
            forged.value.GetString("param") == "input[4]");
  return true;
}

Q4T_TEST(responses_program_api_batch_sheet_prompt_origin) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto config = Config();
  auto req = Request();
  Set(&req, "store", Boolean(false));
  const auto first = Pending(objects, req, kProgramReadsSheet);
  auto items = Array(
      {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
  for (const auto& item : first.GetArray("output")->array)
    items.array.push_back(item);
  items.array.push_back(SheetResult(first));
  Set(&req, "input", items);
  ResponsesExecution second(objects);
  FileSheetStep step;
  std::string wire;
  Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
            Ok(second.NextFileSheet(config, &step)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                        config)));
  Json intermediate;
  Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
  items.array.push_back(intermediate.GetArray("output")->array.at(0));
  items.array.push_back(SheetAnswer(first, intermediate));
  const BinaryAccess access{Access().scope, Access().deadline, {}};
  PromptRegistry prompts(objects);
  for (int prefix : {0, 1, 5}) {
    auto head = items;
    head.array.resize(prefix);
    auto tail = items;
    tail.array.erase(tail.array.begin(), tail.array.begin() + prefix);
    auto definition =
        prefix ? Object({{"input", head}})
               : Object({{"instructions", String("Read the release record.")}});
    const auto prompt = prompts.Create(
        Object({{"request", definition}, {"variables", Object()}}), config,
        Access());
    Q4T_CHECK(Ok(prompt));
    Set(&req, "prompt", Object({{"id", *prompt.value.Find("id")}}));
    Set(&req, "input", tail);
    Set(&req, "background", Boolean(prefix == 1));
    Set(&req, "store", Boolean(true));
    BatchInputRow row;
    row.line = 1;
    row.custom_id = "where";
    row.body = req;
    auto oversized = row;
    Set(&Field(oversized.body, "input").array.back(), "output",
        Array({Object({{"type", String("input_file")},
                       {"file_id", String("file_future")}})}));
    auto reduced = config;
    auto limits = std::make_shared<FileExpansionOptions>();
    limits->max_files = 1;
    reduced.file_inputs = limits;
    BatchPreparedInput refused;
    const auto rejection = BatchPreparation(objects).Prepare(
        access, "batch_prompt", "/v1/responses", oversized, reduced, &refused);
    Q4T_CHECK(rejection.http_status == 413 &&
              rejection.code == "file_input_capacity_exceeded" &&
              rejection.value.GetString("param") ==
                  "input[" + std::to_string(5 - prefix) +
                      "].output[0].file_id");
    BatchPreparedInput batch;
    Q4T_CHECK(Ok(BatchPreparation(objects).Prepare(
        access, "batch_prompt", "/v1/responses", row, config, &batch)));
    auto checkpoint =
        batch.inline_input.IsNull()
            ? Object(
                  {{"input_snapshots",
                    Array({Object(
                        {{"snapshot", InputSnapshotReference(batch.reference)},
                         {"binding_sha256", String(batch.binding_sha256)}})})}})
            : Object({{"prepared_inline", batch.inline_input}});
    Json input;
    ResponsesExecution restored(objects);
    Q4T_CHECK(Ok(BatchPreparation(objects).Read(access, "batch_prompt",
                                                "/v1/responses", row,
                                                checkpoint, &input)) &&
              Ok(restored.RestoreInputs(input, config, Access(), 48, nullptr,
                                        &row.body)) &&
              Ok(restored.NextFileSheet(config, &step)));
    constexpr auto changed =
        R"({"summary":"different","headers":["metric","methods"]})";
    auto result =
        restored.CompleteFileSheet(step, changed, "stop", 237, 22, config);
    const auto expected = prefix == 5 ? "prompt"
                          : prefix    ? "input[3]"
                                      : "input[4]";
    if (result.value.GetString("param") != expected) Ok(result);
    Q4T_CHECK(result.http_status == 400 &&
              result.code == "invalid_program_state" &&
              result.value.GetString("param") == expected);
    BatchPreparation(objects).Published(access, &batch, false);
  }
  return true;
}

Q4T_TEST(responses_program_api_batch_remote_after_proof) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto config = Config();
  config.allow_media = true;
  auto options = std::make_shared<FileExpansionOptions>();
  // No network IO. Reaching the unchanged destination check proves that a
  // known-good history got past replay. The real fetch uses the Thor fixture.
  options->fetch.public_networks = false;
  options->fetch.allowed_hosts = {"files.invalid"};
  config.file_inputs = options;
  const BinaryAccess access{Access().scope, Access().deadline, {}};
  auto req = Request();
  Set(&req, "store", Boolean(false));
  Set(&req, "model", String(config.model));
  const auto first = Pending(objects, req, kProgramReadsSheet);
  auto items = Array(
      {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
  for (const auto& item : first.GetArray("output")->array)
    items.array.push_back(item);
  items.array.push_back(SheetResult(first));
  Set(&req, "input", items);
  ResponsesExecution second(objects);
  std::string wire, shortcut;
  FileSheetStep step;
  Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
            Ok(second.NextFileSheet(config, &step)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                        config)));
  Json intermediate;
  Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
  items.array.push_back(intermediate.GetArray("output")->array.at(0));
  items.array.push_back(SheetAnswer(first, intermediate));
  Set(&req, "input", items);
  Json finished;
  ResponsesExecution terminal(objects);
  Q4T_CHECK(Ok(terminal.Prepare(req, config, Access(), 46)) &&
            Ok(terminal.NextFileSheet(config, &step)) &&
            Ok(terminal.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                          config)) &&
            FinishSheetProgram(terminal, false, &finished));
  const auto other = Pending(objects);
  Q4T_CHECK(q4t::io::EncodeBase64(
      R"({"url":"https://docs.google.com/document/d/fixture/edit"})", 1024,
      &shortcut));
  for (const auto& part :
       {Object({{"type", String("input_file")},
                {"file_url", String("https://denied.invalid/doc.txt")}}),
        Object({{"type", String("input_image")},
                {"image_url", String("https://denied.invalid/image.png")}}),
        Object({{"type", String("input_file")},
                {"filename", String("test.gdoc")},
                {"file_data", String(shortcut)}})}) {
    Set(&items.array.back(), "output", Array({part}));
    Set(&req, "input", items);
    const auto field = part.Has("file_url")    ? "file_url"
                       : part.Has("image_url") ? "image_url"
                                               : "file_data";
    const auto param = std::string("input[5].output[0].") + field;
    BatchInputRow row;
    row.line = 1;
    row.custom_id = "network";
    row.body = req;
    BatchPreparedInput batch;
    Q4T_CHECK(Ok(BatchPreparation(objects).Prepare(
        access, "batch_network", "/v1/responses", row, config, &batch)));
    const auto checkpoint = [](const BatchPreparedInput& value) {
      return value.inline_input.IsNull()
                 ? Object({{"input_snapshots",
                            Array({Object({{"snapshot", InputSnapshotReference(
                                                            value.reference)},
                                           {"binding_sha256",
                                            String(value.binding_sha256)}})})}})
                 : Object({{"prepared_inline", value.inline_input}});
    };
    Json frozen;
    Q4T_CHECK(Ok(BatchPreparation(objects).Read(access, "batch_network",
                                                "/v1/responses", row,
                                                checkpoint(batch), &frozen)));
    for (int mode : {0, 1, 2, 3}) {
      auto copy = frozen;
      if (mode == 1)
        std::erase_if(copy.object, [](const auto& f) {
          return f.first == "batch_fetch_sha256";
        });
      auto current = config;
      if (mode == 2) {
        auto changed = std::make_shared<FileExpansionOptions>(*options);
        changed->fetch.max_redirects = 0;
        current.file_inputs = changed;
      }
      ResponsesExecution execution(objects);
      Q4T_CHECK(Ok(execution.RestoreInputs(copy, current, Access(), 46, nullptr,
                                           &row.body)) &&
                execution.PendingProgramReplay() &&
                Ok(execution.NextFileSheet(current, &step)));
      const auto proof = execution.CompleteFileSheet(
          step,
          mode == 0
              ? R"({"summary":"different","headers":["metric","methods"]})"
              : kProgramSheet,
          "stop", 237, 22, current);
      Q4T_CHECK(!execution.Prepared() && !execution.Begun());
      if (mode == 3) {
        if (proof.http_status != 403) Ok(proof);
        Q4T_CHECK(proof.http_status == 403 &&
                  proof.code == "file_fetch_target_denied" &&
                  proof.value.GetString("param") == param);
      } else {
        Q4T_CHECK(
            proof.http_status == 400 && proof.code == "invalid_program_state" &&
            proof.value.GetString("param") == (mode == 0 ? "input[4]" : param));
      }
    }
    auto prior = items;
    Set(&prior.array[3], "output", Array({part}));
    Set(&row.body, "input", prior);
    BatchPreparedInput invalid;
    const auto rejected = BatchPreparation(objects).Prepare(
        access, "batch_network", "/v1/responses", row, config, &invalid);
    Q4T_CHECK(rejected.http_status == 400 &&
              rejected.code == "invalid_program_state" &&
              rejected.value.GetString("param") ==
                  std::string("input[3].output[0].") + field);
    BatchPreparation(objects).Published(access, &batch, false);
    // This last result has no later child to bind it. A terminal program
    // must never authorize downloading it, even next to a live program.
    for (int mode : {0, 1, 2, 3, 4}) {
      auto closed = items;
      // Exercise a real authenticated fixture whose continuation expired
      // before the row was restored. Terminal history remains readable.
      if (mode >= 3) {
        auto& parent = closed.array[1];
        const StateCipherBinding binding{
            config.model,
            Digest(std::string(identity::kTemplateReference) + ':' +
                   identity::kRenderer),
            "responses.program.v1", parent.GetString("id")};
        StateCipher cipher(objects);
        std::string plain, sealed;
        Q4T_CHECK(Ok(cipher.Open(parent.GetString("fingerprint"), binding,
                                 Access(), &plain)));
        auto payload = Parse(plain);
        Set(&payload, "expires_at", Number(1));
        Q4T_CHECK(
            Ok(cipher.Seal(OutputJson(payload), binding, Access(), &sealed)));
        Set(&parent, "fingerprint", String(sealed));
      }
      if (mode != 3) {
        closed.array.push_back(finished.GetArray("output")->array.at(0));
        if (mode == 1)
          Set(&closed.array.back(), "status", String("incomplete"));
        closed.array.push_back(Object(
            {{"role", String("user")}, {"content", String("Continue")}}));
      }
      if (mode == 2) {
        for (const auto& value : other.GetArray("output")->array)
          closed.array.push_back(value);
        closed.array.push_back(Result(other));
      }
      Set(&row.body, "input", closed);
      BatchPreparedInput old;
      Q4T_CHECK(Ok(BatchPreparation(objects).Prepare(
          access, "batch_ended", "/v1/responses", row, config, &old)));
      Json saved;
      Q4T_CHECK(Ok(BatchPreparation(objects).Read(access, "batch_ended",
                                                  "/v1/responses", row,
                                                  checkpoint(old), &saved)));
      ResponsesExecution restored(objects);
      Q4T_CHECK(Ok(restored.RestoreInputs(saved, config, Access(), 46, nullptr,
                                          &row.body)) &&
                restored.PendingProgramReplay() &&
                Ok(restored.NextFileSheet(config, &step)));
      const auto result = restored.CompleteFileSheet(step, kProgramSheet,
                                                     "stop", 237, 22, config);
      const auto expected = mode == 3 ? "input[1].fingerprint" : param;
      if (result.http_status != 400 ||
          result.value.GetString("param") != expected)
        Ok(result);
      Q4T_CHECK(result.http_status == 400 &&
                result.code == "invalid_program_state" &&
                result.value.GetString("param") == expected);
      BatchPreparation(objects).Published(access, &old, false);
    }
  }
  return true;
}

Q4T_TEST(responses_program_api_batch_file_after_proof) {
  Fixture f;
  auto config = Config();
  config.allow_media = true;
  const auto binary = [] {
    return BinaryAccess{Access().scope, Access().deadline, {}};
  };
  auto req = Request();
  Set(&req, "store", Boolean(false));
  Set(&req, "model", String(config.model));
  std::string id, file, wire;
  {
    ObjectStore objects(f.options);
    file = UploadProgramText(objects, Access().scope);
    std::string program = kProgramReadsSheet;
    program.replace(program.find("s.value"), 7,
                    "s[0].text.includes('project-query-42')?21:0");
    const auto first = Pending(objects, req, program);
    auto items = Array(
        {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
    for (const auto& item : first.GetArray("output")->array)
      items.array.push_back(item);
    items.array.push_back(SheetResult(first));
    Set(&req, "input", items);
    ResponsesExecution second(objects);
    FileSheetStep step;
    Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
              Ok(second.NextFileSheet(config, &step)) &&
              Ok(second.Begin(&wire)) &&
              Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                          config)));
    Json intermediate;
    Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
    items.array.push_back(intermediate.GetArray("output")->array.at(0));
    auto result = SheetAnswer(first, intermediate);
    Set(&result, "output",
        Array({Object(
            {{"type", String("input_file")}, {"file_id", String(file)}})}));
    items.array.push_back(result);
    Set(&req, "input", items);
    const auto foreign = UploadProgramText(objects, "client:foreign-program");
    for (const auto& target : {std::string("file_missing"), foreign, file}) {
      BatchInputRow invalid;
      invalid.line = 1;
      invalid.custom_id = "file";
      invalid.body = req;
      auto& part = Field(Field(invalid.body, "input").array.back(), "output")
                       .array.front();
      Set(&part, "file_id", String(target));
      auto limited = config;
      auto limits = std::make_shared<FileExpansionOptions>();
      limits->max_source_bytes = std::string_view(kProgramCsv).size() + 15;
      limited.file_inputs = limits;
      BatchPreparedInput rejected;
      const auto error = BatchPreparation(objects).Prepare(
          binary(), "batch_file", "/v1/responses", invalid, limited, &rejected);
      const int expected = target == file ? 413 : 404;
      if (error.http_status != expected) Ok(error);
      Q4T_CHECK(error.http_status == expected && !error.commit_unknown &&
                error.value.GetString("param") ==
                    "input[5].output[0].file_id" &&
                rejected.reference.id.empty() && rejected.hold.id.empty());
    }
    auto& files = Field(Field(req, "input").array.back(), "output").array;
    files.push_back(files.front());
    const auto row = Object({{"custom_id", String("file")},
                             {"method", String("POST")},
                             {"url", String("/v1/responses")},
                             {"body", req}});
    FileUpload upload(objects, binary(), "multipart/form-data; boundary=proof");
    const auto data =
        "--proof\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
        "batch\r\n--proof\r\nContent-Disposition: form-data; "
        "name=\"file\"; filename=\"row.jsonl\"\r\n\r\n" +
        OutputJson(row) + "\n\r\n--proof--\r\n";
    Q4T_CHECK(Ok(upload.Feed(data, Access().deadline)));
    const auto source = upload.Finish();
    Q4T_CHECK(Ok(source));
    auto batch = BatchState(objects).Create(
        binary(), {source.value.GetString("id"), "/v1/responses", Object()});
    Q4T_CHECK(Ok(batch));
    id = batch.value.GetString("id");
    BatchValidation validation(objects, id, config);
    for (int i = 0; i < 8 && !validation.Complete(); ++i)
      Q4T_CHECK(Ok(validation.Step(binary())));
    Q4T_CHECK(validation.Complete() &&
              Ok(Files(objects).Erase(binary(), file)));
  }
  ObjectStore objects(f.options);
  Q4T_CHECK(Files(objects).Retrieve(binary(), file).http_status == 404);
  BatchState state(objects);
  const auto checkpoint = state.Row(binary(), id, 0);
  BatchInputRow input;
  Json frozen;
  Q4T_CHECK(
      Ok(checkpoint) && Ok(state.ReadInputRow(binary(), id, 0, &input)) &&
      Ok(BatchPreparation(objects).Read(binary(), id, "/v1/responses", input,
                                        checkpoint.value, &frozen)));
  const auto* sources = frozen.GetArray("batch_sources");
  Q4T_CHECK(sources && sources->array.size() == 2 &&
            frozen.GetArray("input_snapshots")->array.empty() &&
            OutputJson(frozen).contains(file) &&
            !OutputJson(frozen).contains("cHJvamVjdC1xdWVyeS00Mg=="));
  ObjectRequest read;
  read.kind = ObjectKind::kInputSnapshot;
  read.scope = binary().scope;
  read.id = sources->array.front().Find("snapshot")->GetString("id");
  const auto pinned = [&] { return objects.Execute(read, binary().deadline); };
  const auto initial = pinned();
  Q4T_CHECK(Ok(initial) &&
            initial.value.Find("data")->GetString("batch_file_id") == file);
  for (size_t allowed : {1, 2}) {
    auto reduced = config;
    auto limits = std::make_shared<FileExpansionOptions>();
    limits->max_files = allowed;
    reduced.file_inputs = limits;
    ResponsesExecution denied(objects);
    const auto failure = denied.RestoreInputs(frozen, reduced, Access(), 46,
                                              nullptr, &input.body);
    if (failure.http_status != 413) Ok(failure);
    Q4T_CHECK(failure.http_status == 413 &&
              failure.code == "file_input_capacity_exceeded" &&
              failure.value.GetString("param") ==
                  "input[5].output[" + std::to_string(allowed - 1) +
                      "].file_id" &&
              !denied.PendingProgramReplay() && !denied.Prepared());
    if (allowed == 1) {
      reduced.max_len = 4096;
      const auto recount = [&](const auto&, const BatchInputRow& row,
                               const Json& prepared, const auto& policy,
                               const auto&, BatchInputBudget*) {
        return ResponsesExecution(objects).RestoreInputs(
            prepared, policy, Access(), 46, nullptr, &row.body);
      };
      Q4T_CHECK(Ok(RecountBatchInput(objects, binary(), id, reduced, recount)));
      const auto root = state.Load(binary(), id);
      Q4T_CHECK(Ok(root) && root.value.Find("data")->GetInt(
                                "enqueued_input_tokens") == reduced.max_len);
    }
  }
  auto duplicate = frozen;
  Field(duplicate, "batch_sources").array.push_back(sources->array.front());
  Q4T_CHECK(
      ResponsesExecution(objects)
          .RestoreInputs(duplicate, config, Access(), 46, nullptr, &input.body)
          .http_status == 503);
  auto cancelled = Access();
  cancelled.cancelled = [] { return true; };
  Q4T_CHECK(
      ResponsesExecution(objects)
          .RestoreInputs(frozen, config, cancelled, 46, nullptr, &input.body)
          .http_status == 499);
  for (int mode : {0, 1, 2, 3}) {
    auto copy = frozen;
    if (mode == 1)
      Set(&Field(copy, "batch_sources").array.front(), "binding_sha256",
          String(std::string(64, '0')));
    if (mode == 2)
      std::erase_if(copy.object, [](const auto& field) {
        return field.first == "batch_sources";
      });
    ResponsesExecution queued(objects);
    FileSheetStep step;
    Q4T_CHECK(Ok(queued.RestoreInputs(copy, config, Access(), 46, nullptr,
                                      &input.body)) &&
              queued.PendingProgramReplay() && !queued.Prepared() &&
              Ok(queued.NextFileSheet(config, &step)));
    Q4T_CHECK(pinned().value.GetInt("revision") ==
              initial.value.GetInt("revision"));
    const auto proof = queued.CompleteFileSheet(
        step,
        mode == 0 ? R"({"summary":"changed","headers":["metric","methods"]})"
                  : kProgramSheet,
        "stop", 237, 22, config);
    if (mode == 0) {
      Q4T_CHECK(proof.code == "invalid_program_state" && !queued.Prepared() &&
                proof.value.GetString("param") == "input[4]");
      continue;
    }
    if (mode < 3) {
      Q4T_CHECK(proof.http_status == (mode == 1 ? 503 : 400) &&
                proof.value.GetString("param") ==
                    "input[5].output[0].file_id" &&
                !queued.Prepared());
      continue;
    }
    Q4T_CHECK(Ok(proof) && queued.Prepared() && queued.GenerationReady() &&
              queued.FileUsage()->files == 3 &&
              queued.FileUsage()->source_bytes ==
                  std::string_view(kProgramCsv).size() + 32);
    Json answer;
    Q4T_CHECK(FinishSheetProgram(queued, false, &answer));
  }
  BatchRowResult skipped;
  skipped.error = Error(499, "batch_cancelled", "Not started");
  Q4T_CHECK(pinned().value.GetInt("revision") ==
                initial.value.GetInt("revision") + 1 &&
            Ok(state.Cancel(binary(), id)) &&
            state.FinishCancelled(binary(), id).http_status == 409 &&
            Ok(state.BeginFinalization(binary(), id, "cancelled")) &&
            Ok(state.FinishRow(binary(), id, 0, input.custom_id, skipped)));
  const auto final = state.Finalize(binary(), id);
  const auto root = state.Load(binary(), id);
  Q4T_CHECK(Ok(final) && final.value.GetString("status") == "cancelled" &&
            final.value.Find("usage") &&
            final.value.Find("usage")->GetInt("total_tokens") == 0 &&
            Ok(root) && root.value.Find("data")->GetBool("resources_released"));
  return true;
}

Q4T_TEST(responses_program_api_batch_program_sheet_recovery) {
  Fixture f;
  auto config = Config();
  auto req = Request();
  Set(&req, "store", Boolean(false));
  Set(&req, "model", String(config.model));
  const auto binary = [] {
    return BinaryAccess{Access().scope, Access().deadline, {}};
  };
  BatchResponseLink link;
  link.index = 0;
  link.scope = Access().scope;
  std::string wire;
  {
    ObjectStore objects(f.options);
    const auto first = Pending(objects, req, kProgramReadsSheet);
    auto items = Array(
        {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
    for (const auto& item : first.GetArray("output")->array)
      items.array.push_back(item);
    items.array.push_back(SheetResult(first));
    Set(&req, "input", items);
    ResponsesExecution second(objects);
    FileSheetStep step;
    Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
              Ok(second.NextFileSheet(config, &step)) &&
              Ok(second.Begin(&wire)) &&
              Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                          config)));
    Json intermediate;
    Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
    items.array.push_back(intermediate.GetArray("output")->array.at(0));
    items.array.push_back(SheetAnswer(first, intermediate));
    Set(&req, "input", items);
    Set(&req, "store", Boolean(true));
    Set(&req, "background", Boolean(true));
    const auto row = Object({{"custom_id", String("sheet")},
                             {"method", String("POST")},
                             {"url", String("/v1/responses")},
                             {"body", req}});
    FileUpload upload(objects, binary(), "multipart/form-data; boundary=proof");
    const auto data =
        "--proof\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
        "batch\r\n--proof\r\nContent-Disposition: form-data; "
        "name=\"file\"; filename=\"row.jsonl\"\r\n\r\n" +
        OutputJson(row) + "\n\r\n--proof--\r\n";
    Q4T_CHECK(Ok(upload.Feed(data, Access().deadline)));
    const auto file = upload.Finish();
    Q4T_CHECK(Ok(file));
    auto batch = BatchState(objects).Create(
        binary(), {file.value.GetString("id"), "/v1/responses", Object()});
    Q4T_CHECK(Ok(batch));
    link.batch_id = batch.value.GetString("id");
    BatchValidation validation(objects, link.batch_id, config);
    for (int i = 0; i < 8 && !validation.Complete(); ++i)
      Q4T_CHECK(Ok(validation.Step(binary())));
    Q4T_CHECK(validation.Complete());
  }
  GatewayClientPolicy policy;
  const std::string secret(64, 'a');
  Q4T_CHECK(ParseGatewayClientPolicy(
      R"({"version":1,"gateway_token":")" + secret +
          R"(","clients":[{"id":"program-api","max_inflight":2,"max_control_inflight":1,"max_prompt_tokens":4096,"max_output_tokens":512,"max_body_bytes":1048576}]})",
      &policy));
  policy.version = 2;
  policy.clients.front().requests_per_minute = 1;
  policy.clients.front().tokens_per_minute = 20000;
  ClientAdmission admission;
  Q4T_CHECK(admission.Configure(std::move(policy)));
  auto alpha = admission.Authenticate("program-api", secret);
  config.client_limits = alpha.Limits();
  const auto domain = ClientRateDomain::kBatch;
  const auto usage = [&] {
    return admission.RateUsage(0, ClientClock::now(), domain);
  };
  {
    ObjectStore objects(f.options);
    BatchState state(objects);
    const auto checkpoint = state.Row(binary(), link.batch_id, 0);
    BatchInputRow input;
    Json frozen;
    Q4T_CHECK(Ok(checkpoint) &&
              Ok(state.ReadInputRow(binary(), link.batch_id, 0, &input)) &&
              Ok(BatchPreparation(objects).Read(binary(), link.batch_id,
                                                "/v1/responses", input,
                                                checkpoint.value, &frozen)));
    link.response_id = frozen.GetString("id");
    link.request_id = "req_" + NewObjectId(ObjectKind::kToolRun);
    Q4T_CHECK(
        Ok(state.StartRow(binary(), link.batch_id, 0, link.request_id, &link)));
    ResponsesExecution queued(objects);
    FileSheetStep step;
    Q4T_CHECK(Ok(queued.RestoreInputs(frozen, config, Access(), 46, &link,
                                      &input.body)) &&
              queued.PendingProgramReplay() && !queued.Prepared() &&
              !queued.BindRateDomain(ClientRateDomain::kOnline) &&
              Ok(queued.NextFileSheet(config, &step)));
    ClientRateLease rate(domain);
    const auto capacity = queued.FileOutputBudget();
    Q4T_CHECK(rate.PrechargeBatch(admission, alpha, 4096, 128,
                                  ClientClock::now(), 0,
                                  capacity) == ClientRateResult::kAllowed);
    const auto reserved = usage().reserved;
    ModelPreparation cost(admission, alpha, rate, 0, 0, capacity);
    Q4T_CHECK(Ok(cost.ReservePrompt(237)) && cost.StartStep());
    cost.ObserveOutput(22);
    cost.CloseStep();
    Q4T_CHECK(Ok(queued.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                          config)));
    ClientRateLease unrelated(domain);
    Q4T_CHECK(!queued.TransferBatchSheetRate(unrelated, alpha) &&
              queued.TransferBatchSheetRate(rate, alpha) &&
              !queued.TransferBatchSheetRate(rate, alpha) &&
              usage().requests == 1 && usage().tokens == 259 &&
              usage().reserved == reserved - 259 && Ok(queued.Begin(&wire)));
    Q4T_CHECK(queued.BindAcceptedSheetRate(rate, alpha) &&
              rate.Reserve(admission, alpha, 10, 10) ==
                  ClientRateResult::kAllowed);
    rate.Settle();
    Q4T_CHECK(!usage().reserved && usage().tokens == 259 &&
              admission.RateUsage(0).admitted == 0);
  }
  ObjectStore objects(f.options);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(link.response_id, config, Access())) &&
            restored.RateDomain() == domain && restored.GenerationReady() &&
            !restored.PendingModelPreparation() &&
            restored.AcceptedSheetUsage().input == 237 &&
            !restored.BindRateDomain(ClientRateDomain::kOnline));
  auto tight = *config.client_limits;
  tight.max_prompt_tokens = 237;
  config.client_limits = &tight;
  BatchTokenCodec codec;
  int encoded = 0;
  codec.encode = [&](auto, auto*) {
    ++encoded;
    return q4t::Status{};
  };
  codec.decode = [](const auto&, auto*) { return q4t::Status{}; };
  BatchRateBudget budget;
  Q4T_CHECK(MeasureBatchResponseRate(restored, config, binary(), codec, &budget)
                    .code == "client_prompt_limit_exceeded" &&
            encoded == 0 && Ok(restored.Cancel()));
  const auto snapshot = restored.PublicResponse();
  Q4T_CHECK(snapshot.GetString("status") == "cancelled" &&
            snapshot.Find("usage") &&
            snapshot.Find("usage")->GetInt("total_tokens") == 259);
  return true;
}

Q4T_TEST(responses_program_api_background_sheet_transfer) {
  std::atomic<int> active{1};
  RequestRegistry registry;
  auto control = registry.Register("sheet", "token", Access().deadline);
  Q4T_CHECK(control);
  int calls = 0;
  const auto verify = [&]() -> ObjectReply {
    ++calls;
    if (active.load() != 1) return Error(500, "missing_slot", "missing slot");
    return {};
  };
  const auto full = VerifyBackgroundHistory(active, 1, *control, {}, verify);
  Q4T_CHECK(full.http_status == 503 && full.code == "capacity_exhausted" &&
            calls == 0 && active.load() == 1);
  registry.Remove(control);
  active.store(0);
  RequestControl expired("late", "token", Clock::now());
  const auto late = VerifyBackgroundHistory(active, 1, expired, {}, verify);
  Q4T_CHECK(late.http_status == 408 &&
            late.code == "request_deadline_exceeded" && calls == 0 &&
            active.load() == 0);
  control = registry.Register("sheet", "token", Access().deadline);
  Q4T_CHECK(control);
  bool accepted = false;
  // The registry accepts cancellation after the last control poll, just
  // before the serialized transfer. The peer itself stays connected.
  const auto interrupted = VerifyBackgroundHistory(
      active, 1, *control,
      [&] {
        if (calls == 1) accepted = registry.Cancel("sheet", "token");
        return false;
      },
      verify);
  Q4T_CHECK(accepted && interrupted.http_status == 499 &&
            interrupted.code == "request_cancelled" && !control->Finish() &&
            active.load() == 0 && calls == 1);
  registry.Remove(control);
  control = registry.Register("sheet", "token", Access().deadline);
  Q4T_CHECK(control);
  Q4T_CHECK(Ok(VerifyBackgroundHistory(active, 1, *control, {}, verify)) &&
            !registry.Cancel("sheet", "token") && active.load() == 0 &&
            calls == 2);
  registry.Remove(control);
  return true;
}

Q4T_TEST(responses_program_api_background_sheet_admission) {
  Fixture f;
  auto config = Config();
  auto req = Request();
  Set(&req, "store", Boolean(false));
  std::string wire, id, cancelled, expired;
  {
    ObjectStore objects(f.options);
    const auto first = Pending(objects, req, kProgramReadsSheet);
    auto items = Array(
        {Object({{"role", String("user")}, {"content", *req.Find("input")}})});
    for (const auto& item : first.GetArray("output")->array)
      items.array.push_back(item);
    items.array.push_back(SheetResult(first));
    Set(&req, "input", items);
    ResponsesExecution second(objects);
    FileSheetStep step;
    Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
              Ok(second.NextFileSheet(config, &step)) &&
              Ok(second.Begin(&wire)) &&
              Ok(second.CompleteFileSheet(step, kProgramSheet, "stop", 237, 22,
                                          config)));
    Json intermediate;
    Q4T_CHECK(FinishSheetProgram(second, true, &intermediate));
    items.array.push_back(intermediate.GetArray("output")->array.at(0));
    items.array.push_back(SheetAnswer(first, intermediate));
    Set(&req, "input", items);
    Set(&req, "store", Boolean(true));
    Set(&req, "background", Boolean(true));
    ResponsesExecution offline(objects);
    const auto denied = offline.Prepare(req, config, Access(), 47, true);
    Q4T_CHECK(denied.http_status == 400 &&
              denied.code == "invalid_program_state" &&
              !offline.PendingProgramReplay() && !offline.Prepared());
    const auto online = [&](ResponsesExecution& run) {
      return run.Prepare(req, config, Access(), 47, true, nullptr, nullptr,
                         nullptr, {}, {}, true);
    };
    for (const auto expected : {499, 408, 400}) {
      ResponsesExecution rejected(objects);
      Q4T_CHECK(Ok(online(rejected)) && rejected.PendingProgramReplay());
      if (expected == 499)
        rejected.BindCancellation(Access().deadline, [] { return true; });
      if (expected == 408) rejected.BindCancellation(Clock::now(), {});
      auto failure = rejected.NextFileSheet(config, &step);
      if (expected == 400) {
        Q4T_CHECK(Ok(failure));
        failure = rejected.CompleteFileSheet(
            step, R"({"summary":"different","headers":["metric","methods"]})",
            "stop", 237, 22, config);
        Q4T_CHECK(failure.code == "invalid_program_state" &&
                  failure.value.GetString("param") == "input[4]");
      }
      Q4T_CHECK(failure.http_status == expected && !rejected.Prepared() &&
                !rejected.Begin(&wire).ok() && wire.empty() &&
                ResponsesState(objects)
                        .ReadRecord(rejected.Id(), Access())
                        .http_status == 404);
    }
    for (auto* result : {&id, &cancelled, &expired}) {
      ResponsesExecution queued(objects);
      Q4T_CHECK(Ok(online(queued)) && queued.PendingProgramReplay() &&
                !queued.Prepared());
      Q4T_CHECK(!queued.Begin(&wire).ok() && wire.empty());
      Q4T_CHECK(Ok(queued.NextFileSheet(config, &step)) &&
                Ok(queued.CompleteFileSheet(step, kProgramSheet, "stop", 237,
                                            22, config)) &&
                queued.Prepared() && queued.GenerationReady() &&
                Ok(queued.Begin(&wire)));
      *result = queued.Id();
      Q4T_CHECK(queued.PublicResponse().GetString("status") == "queued");
    }
  }
  ObjectStore objects(f.options);
  const auto usage = [](const Json& answer) {
    const auto* used = answer.Find("usage");
    return used && used->GetInt("input_tokens") == 237 &&
           used->GetInt("output_tokens") == 22;
  };
  ResponsesState state(objects);
  const auto failed = state.Interrupt(expired, Access(), "deadline_exceeded",
                                      "Queued response expired");
  const auto record = state.ReadRecord(expired, Access());
  const auto* events = record.value.GetArray("events");
  Q4T_CHECK(Ok(failed) && failed.value.GetString("status") == "failed" &&
            usage(failed.value) && Ok(record) && events &&
            !events->array.empty());
  const auto& last = events->array.back();
  Q4T_CHECK(last.GetString("type") == "response.failed" &&
            last.Find("response") && usage(*last.Find("response")) &&
            usage(state.Retrieve(expired, Access()).value) &&
            usage(state.Interrupt(expired, Access(), "retry", "retry").value));
  ResponsesExecution resume(objects);
  Q4T_CHECK(Ok(resume.RestoreQueued(id, config, Access())) &&
            resume.GenerationReady() && !resume.PendingModelPreparation() &&
            resume.FileUsage()->model_steps == 1 &&
            Ok(resume.StartRunning(&wire)));
  GatewayClientPolicy policy;
  const std::string secret(64, 'a');
  Q4T_CHECK(ParseGatewayClientPolicy(
      R"({"version":1,"gateway_token":")" + secret +
          R"(","clients":[{"id":"program-api","max_inflight":2,"max_control_inflight":1,"max_prompt_tokens":256,"max_output_tokens":64,"max_body_bytes":1024},{"id":"beta","max_inflight":2,"max_control_inflight":1,"max_prompt_tokens":256,"max_output_tokens":64,"max_body_bytes":1024}]})",
      &policy));
  policy.version = 2;
  policy.fair_queue = true;
  for (auto& client : policy.clients) {
    client.requests_per_minute = 1;
    client.tokens_per_minute = 1024;
  }
  ClientAdmission admission;
  Q4T_CHECK(admission.Configure(std::move(policy)));
  const auto alpha = admission.Authenticate("program-api", secret);
  const auto beta = admission.Authenticate("beta", secret);
  const auto now = ClientClock::now();
  ClientRateLease prior, lease, another;
  Q4T_CHECK(prior.Reserve(admission, alpha, 237, 0, now, 0, 64) ==
            ClientRateResult::kAllowed);
  prior.Start();
  prior.Completion(22);
  prior.Settle(now);
  const auto cost = admission.RateUsage(0, now);
  Q4T_CHECK(cost.requests == 1 && cost.tokens == 259 && !cost.reserved);
  ClientRateLease batch(ClientRateDomain::kBatch);
  Q4T_CHECK(!resume.BindAcceptedSheetRate(lease, beta) &&
            !resume.BindAcceptedSheetRate(batch, alpha) &&
            !resume.BindAcceptedSheetRate(prior, alpha) &&
            resume.BindAcceptedSheetRate(lease, alpha) &&
            !resume.BindAcceptedSheetRate(another, alpha));
  ModelPreparation additional(admission, alpha, lease, 10, 0, 64);
  const auto too_many = additional.ReservePrompt(30);
  Q4T_CHECK(too_many.http_status == 400 &&
            too_many.code == "client_prompt_limit_exceeded" &&
            !admission.RateUsage(0, now).reserved);
  Q4T_CHECK(lease.Reserve(admission, alpha, 10, 10, now) ==
            ClientRateResult::kAllowed);
  lease.Start();
  Q4T_CHECK(lease.ExtendPrompt(admission, alpha, 10, now) ==
                ClientRateResult::kInvalid &&
            lease.ReplacePendingPrompt(admission, alpha, 10, now) ==
                ClientRateResult::kInvalid &&
            lease.ReplacePendingPrompt(admission, alpha, 9, now) ==
                ClientRateResult::kAllowed);
  lease.Completion(3);
  lease.Settle(now);
  const auto total = admission.RateUsage(0, now);
  Q4T_CHECK(total.requests == 1 && total.admitted == 1 && total.tokens == 272 &&
            !total.reserved &&
            another.Reserve(admission, alpha, 1, 1, now) ==
                ClientRateResult::kRpm);
  Json final;
  Q4T_CHECK(FinishSheetProgram(resume, false, &final) && usage(final));
  ResponsesExecution stop(objects);
  Q4T_CHECK(Ok(stop.RestoreQueued(cancelled, config, Access())) &&
            Ok(stop.Cancel()) && usage(stop.PublicResponse()));
  return true;
}

Q4T_TEST(responses_program_api_video_child_result_reaches_program_once) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto pending =
      Pending(objects, Request(),
              "const r=await tools.read({path:'docs/MODEL.md'});"
              "const v=r.find(p=>p.type==='input_video_frames');"
              "text([r[0].text.includes('thor42'),v.video_frames.length,"
              "v.video_timestamps[5],r[r.length-1].text].join('/'));");
  auto config = Config();
  config.allow_media = true;
  auto request = Request();
  Set(&request, "previous_response_id", *pending.Find("id"));
  auto parts = VideoChildParts();
  auto result = Result(pending);
  Set(&result, "output", parts);
  Set(&request, "input", Array({result}));
  auto api_count = request;
  std::erase_if(api_count.object, [](const auto& pair) {
    return pair.first == "max_output_tokens";
  });
  auto counting = config;
  counting.count_input_only = true;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan counted;
  auto count = PrepareResponsesTokenCount(api_count, counting, objects,
                                          Access(), &envelope, &counted);
  ResponsesExecution resumed(objects);
  const bool prepared = Ok(resumed.Prepare(request, config, Access(), 45));
  Q4T_CHECK(Ok(count) && prepared);
  const auto& expanded =
      counted.input.items.array.back().GetArray("output")->array;
  const auto frame = std::ranges::find_if(expanded, [](const auto& part) {
    return part.GetString("type") == "input_video_frames";
  });
  Q4T_CHECK(frame != expanded.end() &&
            frame->GetArray("video_frames")->array.size() == 6);
  auto forged = request;
  Set(&Field(forged, "input").array.back(), "output", Array({*frame}));
  ResponsesExecution denied(objects);
  Q4T_CHECK(denied.Prepare(forged, config, Access(), 45).http_status == 400 &&
            !denied.Prepared());
  Set(&api_count, "input", *forged.GetArray("input"));
  ResponsesGenerationPlan ignored;
  Q4T_CHECK(PrepareResponsesTokenCount(api_count, counting, objects, Access(),
                                       &envelope, &ignored)
                .http_status == 400);
  for (const bool bad_type : {true, false}) {
    auto broken = request;
    auto& clip = Field(Field(broken, "input").array.front(), "output").array[1];
    if (bad_type) {
      Set(&clip, "type", String("unknown_media"));
    } else {
      Set(&clip, "file_data", String("!"));
    }
    ResponsesExecution invalid(objects);
    const auto rejected = invalid.Prepare(broken, config, Access(), 45);
    Q4T_CHECK(rejected.http_status == 400 && !invalid.Prepared());
    Q4T_CHECK(
        rejected.value.GetString("param").starts_with("input[0].output[1]"));
  }
  auto limited = config;
  auto budget = std::make_shared<FileExpansionOptions>();
  budget->max_files = 1;
  limited.file_inputs = budget;
  ResponsesExecution over(objects);
  Q4T_CHECK(over.Prepare(request, limited, Access(), 45).http_status == 413 &&
            !over.Prepared());
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting);
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(resumed.ContinueFileSearch(0, config, {}, &next)));
  Q4T_CHECK(Ok(resumed.Finish(false, 0, {}, 46, &wire)));
  const auto response = resumed.PublicResponse();
  const auto& output = response.GetArray("output")->array;
  Q4T_CHECK(output.size() == 1 &&
            output.front().GetString("result") == "true/6/2.5/end");
  // A reduced budget can reject replay. The caller did not submit the
  // stored video's internal part path in this request.
  auto next_request = Request();
  Set(&next_request, "previous_response_id", *response.Find("id"));
  budget->max_files = 32;
  budget->max_source_bytes = 256;
  ResponsesExecution blocked(objects);
  const auto failed = blocked.Prepare(next_request, limited, Access(), 47);
  std::erase_if(next_request.object, [](const auto& field) {
    return field.first == "max_output_tokens";
  });
  limited.count_input_only = true;
  const auto count_failed = PrepareResponsesTokenCount(
      next_request, limited, objects, Access(), &envelope, &ignored);
  // Escaping the document as text and then serializing the entire history
  // expands a small inline source beyond the program worker's 8 MiB limit.
  std::string encoded;
  Q4T_CHECK(
      q4t::io::EncodeBase64(std::string(2 << 20, '\\'), 4 << 20, &encoded));
  Set(&parts.array.front(), "file_data", String(std::move(encoded)));
  Set(&result, "output", std::move(parts));
  Set(&request, "input", Array({result}));
  Set(&api_count, "input", Array({result}));
  ResponsesExecution oversized(objects);
  const auto prepare = oversized.Prepare(request, config, Access(), 48);
  const auto tally = PrepareResponsesTokenCount(api_count, counting, objects,
                                                Access(), &envelope, &ignored);
  for (const auto* error : {&prepare, &tally}) {
    Q4T_CHECK(error->http_status == 400 &&
              error->code == "invalid_program_state" && !error->commit_unknown);
  }
  Q4T_CHECK(!oversized.Prepared());
  for (const auto* error : {&failed, &count_failed}) {
    Q4T_CHECK(error->http_status == 413 &&
              error->code == "file_input_capacity_exceeded");
    Q4T_CHECK(error->value.GetString("param") == "previous_response_id");
  }
  // Capacity errors from scanning an entire item have no part index.
  budget->max_source_bytes = kFileInputBytes;
  budget->max_files = 1;
  ResponsesExecution too_many(objects);
  limited.count_input_only = false;
  const auto scan = too_many.Prepare(next_request, limited, Access(), 49);
  Q4T_CHECK(scan.http_status == 413);
  Q4T_CHECK(scan.value.GetString("param") == "previous_response_id");
  budget->max_files = 32;
  budget->max_rendered_bytes = 1024;
  limited.count_input_only = true;
  const auto render = PrepareResponsesTokenCount(
      next_request, limited, objects, Access(), &envelope, &ignored);
  Q4T_CHECK(render.http_status == 413 &&
            render.value.GetString("param") == "previous_response_id");
  return true;
}

Q4T_TEST(responses_program_api_video_result_binds_the_next_child) {
  Fixture f;
  auto config = Config();
  config.allow_media = true;
  Json first, branches = Array();
  {
    ObjectStore objects(f.options);
    // Preserve an unrelated snapshot on a different input item.
    auto initial = Request();
    Set(&initial, "input", Parse(R"([{"role":"user","content":[
      {"type":"input_file","filename":"intro.txt","file_data":"aGVsbG8="},
      {"type":"input_text","text":"Lookup video"}]}])"));
    first = Pending(
        objects, initial,
        "const r=await tools.read({path:'docs/MODEL.md'});"
        "const v=r.find(p=>p.type==='input_video_frames');"
        "const s=await tools.read({path:'next'});"
        "text([v.video_frames.length,r[r.length-1].text,s.value].join('/'));");
    for (const auto* label : {"left", "right"}) {
      auto parts = VideoChildParts();
      Set(&parts.array.back(), "text", String(label));
      auto output = Result(first);
      Set(&output, "output", std::move(parts));
      auto req = Request();
      Set(&req, "previous_response_id", *first.Find("id"));
      Set(&req, "input", Array({output}));
      ResponsesExecution second(objects);
      std::string wire;
      bool waiting = false;
      Q4T_CHECK(Ok(second.Prepare(req, config, Access(), 45)) &&
                Ok(second.Begin(&wire)) &&
                Ok(second.RunPrograms(0, &waiting, Silent)) && waiting &&
                Ok(second.Finish(false, 0, {}, 46, &wire)));
      auto response = second.PublicResponse();
      const auto& items = response.GetArray("output")->array;
      Q4T_CHECK(items.size() == 1 &&
                items.front().GetString("arguments") == R"({"path":"next"})");
      branches.array.push_back(std::move(response));
    }
  }
  ObjectStore objects(f.options);
  const auto id = [&](size_t i) {
    return branches.array[i].GetArray("output")->array.front().GetString(
        "call_id");
  };
  Q4T_CHECK(!id(0).empty() && id(0) != id(1));
  auto req = Request();
  Set(&req, "previous_response_id", *branches.array.front().Find("id"));
  auto result = Result(first);
  Set(&result, "call_id", String(id(1)));
  Set(&req, "input", Array({result}));
  ResponsesExecution wrong(objects);
  const auto rejected = wrong.Prepare(req, config, Access(), 47);
  Q4T_CHECK(rejected.http_status == 400 && !wrong.Prepared());
  Set(&result, "call_id", String(id(0)));
  Set(&req, "input", Array({result}));
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(req, config, Access(), 47)));
  Json frozen;
  Q4T_CHECK(Ok(resumed.FreezeInputs(&frozen)));
  ResponsesExecution restored(objects);
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(Ok(restored.RestoreInputs(frozen, config, Access(), 48)) &&
            Ok(restored.Begin(&wire)) &&
            Ok(restored.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(restored.Finish(false, 0, {}, 49, &wire)));
  const auto response = restored.PublicResponse();
  const auto& output = response.GetArray("output")->array;
  Q4T_CHECK(output.size() == 1 &&
            output.front().GetString("result") == "6/left/21");
  return true;
}

Q4T_TEST(responses_program_api_stored_resume_sse_and_final_answer) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto pending = Pending(objects);
  Q4T_CHECK(pending.GetArray("output")->array.size() == 2);
  auto request = Request();
  Set(&request, "previous_response_id", *pending.Find("id"));
  auto unbound = Result(pending);
  std::erase_if(unbound.object,
                [](const auto& field) { return field.first == "caller"; });
  Set(&request, "input", Array({unbound}));
  ResponsesExecution unaffiliated(objects);
  Q4T_CHECK(unaffiliated.Prepare(request, Config(), Access(), 45).code ==
            "invalid_program_state");
  Set(&request, "input", Array({Result(pending)}));
  Set(&request, "stream", Boolean(true));
  Set(&request, "stream_options",
      Object({{"include_obfuscation", Boolean(false)}}));
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 45)) &&
            resumed.PendingProgramResume());
  std::string wire, full;
  Q4T_CHECK(Ok(resumed.Begin(&wire)));
  full += wire;
  bool waiting;
  Q4T_CHECK(Ok(resumed.RunPrograms(0, &waiting,
                                   [&](const std::string& part) {
                                     full += part;
                                     return true;
                                   })) &&
            !waiting && !resumed.PendingProgramResume());
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(resumed.ContinueFileSearch(0, Config(), {}, &next)));
  const auto text = OutputJson(next.input.messages);
  Q4T_CHECK(text.find("42") != std::string::npos &&
            text.find("fingerprint") == std::string::npos &&
            text.find("value\\\":21") == std::string::npos);
  Q4T_CHECK(
      resumed.Append(Text("The project value doubled is 42."), {}, &wire));
  full += wire;
  Q4T_CHECK(Ok(resumed.Finish(false, 0, {19, 0, 9, 0}, 46, &wire)));
  full += wire;
  const auto response = resumed.PublicResponse();
  Q4T_CHECK(response.GetArray("output")->array[0].GetString("type") ==
                "program_output" &&
            response.GetArray("output")->array[0].GetString("result") == "42");
  auto get =
      ResponsesState(objects).Retrieve(response.GetString("id"), Access());
  Q4T_CHECK(Ok(get) &&
            get.value.GetArray("output")->array[0].GetString("result") == "42");
  const auto root = std::filesystem::path(std::getenv("Q4T_TEST_OUTPUT_DIR")) /
                    "program-api-wire";
  std::filesystem::create_directories(root);
  std::ofstream(root / "pending.json") << OutputJson(pending) << '\n';
  std::ofstream(root / "response.json") << OutputJson(response) << '\n';
  std::ofstream(root / "response.wire") << resumed.PublicWire(full);
  // A completed program must not impose its worker budget on an ordinary
  // new user turn. Only the expanded form of this message is over 8 MiB.
  std::string encoded;
  Q4T_CHECK(
      q4t::io::EncodeBase64(std::string(2 << 20, '\\'), 4 << 20, &encoded));
  auto plain = Parse(R"({"input":[{"role":"user","content":[
    {"type":"input_file","filename":"notes.txt"}]}]})");
  Set(&Field(Field(plain, "input").array.front(), "content").array.front(),
      "file_data", String(std::move(encoded)));
  Set(&plain, "previous_response_id", *response.Find("id"));
  ResponsesExecution normal(objects);
  Q4T_CHECK(Ok(normal.Prepare(plain, Config(), Access(), 47)));
  Q4T_CHECK(!normal.PendingProgramResume());
  return true;
}

Q4T_TEST(
    responses_program_api_stateless_and_changed_schema_keep_original_authority) {
  Fixture f;
  ObjectStore objects(f.options);
  auto first = Request();
  Set(&first, "store", Boolean(false));
  const auto pending = Pending(objects, first);
  auto history = Array(
      {Object({{"role", String("user")}, {"content", *first.Find("input")}})});
  for (const auto& item : pending.GetArray("output")->array)
    history.array.push_back(item);
  history.array.push_back(Result(pending, "{\"value\":\"wrong\"}"));
  auto request = Request();
  Set(&Field(request, "tools").array[1], "output_schema", Object());
  Set(&request, "input", history);
  ResponsesExecution rejected(objects);
  const auto invalid = rejected.Prepare(request, Config(), Access(), 45);
  Q4T_CHECK(invalid.code == "invalid_tool_output" &&
            invalid.value.GetString("param") == "input[3].output");
  Set(&history.array.back(), "output", String("{\"value\":5}"));
  Set(&request, "input", history);
  ResponsesExecution valid(objects);
  Q4T_CHECK(Ok(valid.Prepare(request, Config(), Access(), 46)));
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(valid.Begin(&wire)) &&
            Ok(valid.RunPrograms(0, &waiting, Silent)) && !waiting);
  Q4T_CHECK(valid.Output().Snapshot().GetArray("output")->array[0].GetString(
                "result") == "10");
  Q4T_CHECK(Ok(valid.Finish(false, 0, {}, 47, &wire)));
  Set(&history.array[1], "code", String("text('forged')"));
  Set(&request, "input", history);
  ResponsesExecution forged(objects);
  Q4T_CHECK(!forged.Prepare(request, Config(), Access(), 48).ok());
  return true;
}

Q4T_TEST(responses_program_api_truncated_code_never_dispatches) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) &&
            run.Append(Code("await tools.read({path:'x'});"), {}, &wire));
  bool waiting;
  Q4T_CHECK(run.RunPrograms(0, &waiting, Silent).code == "program_incomplete");
  Q4T_CHECK(run.Output().Snapshot().GetArray("output")->array.empty() &&
            !run.PendingPrograms());
  Q4T_CHECK(!run.RunPrograms(1, &waiting, Silent).ok());
  ResponsesExecution::ObserveError(&run, 502, "Truncated",
                                   "program_incomplete");
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_program_api_forced_choice_keeps_its_scope_after_execution) {
  Fixture f;
  ObjectStore objects(f.options);
  using Choice = OutputConstraints::ToolChoice;
  const auto program = Object({{"type", String("programmatic_tool_calling")}});
  const auto mixed = Parse(R"({"type":"allowed_tools","mode":"required",
    "tools":[{"type":"programmatic_tool_calling"},
             {"type":"function","name":"read"}]})");
  bool matched = true;
  for (const auto& selection : {program, mixed, String("auto"),
                                String("required")}) {
    for (int limit : {1, 2}) {
      auto request = Request();
      Set(&Field(request, "tools").array[1], "allowed_callers",
          Parse(R"(["direct","programmatic"])"));
      Set(&request, "tool_choice", selection);
      Set(&request, "max_tool_calls", Number(limit));
      const bool forced =
          selection.GetString("type") == "programmatic_tool_calling";
      ResponsesExecution run(objects);
      Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
      const auto& initial = run.Generation().chat.constraints;
      Q4T_CHECK(initial.AllowsTool(kResponsesProgramModelName) &&
                initial.AllowsTool("read") == !forced);
      std::string wire;
      bool waiting;
      Q4T_CHECK(Ok(run.Begin(&wire)) &&
                run.Append(Code("text(6*7);"), {}, &wire) &&
                Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
      ResponsesGenerationPlan next;
      Q4T_CHECK(Ok(run.ContinueFileSearch(12, Config(), {}, &next)));
      const auto& rules = next.chat.constraints;
      const auto visible = ConstraintTemplateRequest(
          next.chat.Request(next.generation_request), rules);
      Q4T_CHECK(visible.GetArray("tools"));
      const auto rendered = OutputJson(*visible.Find("tools"));
      std::printf("choice=%s limit=%d direct=%d rendered=%d active=%d\n",
                  OutputJson(selection).c_str(), limit,
                  rules.AllowsTool("read"),
                  rendered.find("\"name\":\"read\"") != std::string::npos,
                  rules.AllowsTool(kResponsesProgramModelName));
      matched &= rules.AllowsTool("read") == !forced &&
                 (rules.choice == Choice::kNone ||
                  rules.choice == Choice::kAuto) &&
                 (rendered.find("\"name\":\"read\"") != std::string::npos) ==
                     !forced;
      if (limit == 2)
        Q4T_CHECK(rules.AllowsTool(kResponsesProgramModelName));
      else if (forced)
        matched &= rules.choice == Choice::kNone;
      Q4T_CHECK(run.Append(Text("42"), {}, &wire) &&
                Ok(run.Finish(false, 1, {5, 0, 13, 0}, 44, &wire)));
      Q4T_CHECK(OutputJson(*run.PublicResponse().Find("tool_choice")) ==
                OutputJson(selection));
    }
  }
  return matched;
}

Q4T_TEST(responses_program_api_no_tool_program_continues_under_shared_budget) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Request();
  Set(&request, "max_tool_calls", Number(1));
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(run.Begin(&wire)) && run.Append(Code("text(6*7);"), {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(12, Config(), {}, &next)));
  Q4T_CHECK(next.generation_request.GetInt("max_completion_tokens") == 116 &&
            next.generation_request.GetArray("tools")->array.empty());
  Q4T_CHECK(run.Append(Text("42"), {}, &wire) &&
            Ok(run.Finish(false, 1, {5, 0, 13, 0}, 44, &wire)));
  const auto response = run.PublicResponse();
  Q4T_CHECK(response.GetArray("output")->array.size() == 3 &&
            response.GetArray("output")->array[1].GetString("result") == "42");
  return true;
}

Q4T_TEST(responses_program_api_frozen_queue_preserves_program_result_contract) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto pending = Pending(objects);
  auto request = Request();
  Set(&request, "previous_response_id", *pending.Find("id"));
  Set(&request, "input", Array({Result(pending)}));
  ResponsesExecution prepare(objects);
  Q4T_CHECK(Ok(prepare.Prepare(request, Config(), Access(), 45)));
  Json frozen;
  Q4T_CHECK(Ok(prepare.FreezeInputs(&frozen)));
  ResponsesExecution restore(objects);
  Q4T_CHECK(Ok(restore.RestoreInputs(frozen, Config(), Access(), 46)) &&
            restore.PendingProgramResume());
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(restore.Begin(&wire)) &&
            Ok(restore.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(restore.Finish(false, 0, {}, 47, &wire)));
  Q4T_CHECK(restore.PublicResponse().GetArray("output")->array[0].GetString(
                "result") == "42");
  return true;
}

Q4T_TEST(responses_program_api_output_review_holds_client_dispatch) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.HoldUnreviewedOutput()));
  Q4T_CHECK(run.Append(Code("text(await tools.read({path:'docs/MODEL.md'}));"),
                       {}, &wire));
  bool waiting;
  std::string published;
  Q4T_CHECK(Ok(run.RunPrograms(1, &waiting,
                               [&](const std::string& part) {
                                 published += part;
                                 return true;
                               })) &&
            waiting && published.empty());
  auto get = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(get) && get.value.GetArray("output")->array.empty());
  run.DiscardUnreviewedOutput();
  Q4T_CHECK(Ok(run.Finish(true, 0, {}, 44, &wire, true)));
  Q4T_CHECK(run.PublicResponse().GetArray("output")->array.empty());
  return true;
}

Q4T_TEST(responses_program_api_serial_promise_all_keeps_sealed_policy) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Request();
  Set(&request, "parallel_tool_calls", Boolean(false));
  const auto first =
      Pending(objects, request,
              "const r = await Promise.all([tools.read({path:'a'}), "
              "tools.read({path:'b'})]); text(r[0].value+r[1].value);");
  Q4T_CHECK(first.GetArray("output")->array.size() == 2);
  Set(&request, "previous_response_id", *first.Find("id"));
  Set(&request, "parallel_tool_calls", Boolean(true));
  Set(&request, "input", Array({Result(first, "{\"value\":3}")}));
  ResponsesExecution second(objects);
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(second.Prepare(request, Config(), Access(), 45)) &&
            Ok(second.Begin(&wire)) &&
            Ok(second.RunPrograms(0, &waiting, Silent)) && waiting &&
            Ok(second.Finish(false, 0, {}, 46, &wire)));
  const auto output = second.PublicResponse();
  Q4T_CHECK(output.GetArray("output")->array.size() == 1);
  const auto& call = output.GetArray("output")->array[0];
  Q4T_CHECK(call.GetString("arguments") == "{\"path\":\"b\"}");
  auto result = Result(first, "{\"value\":4}");
  Set(&result, "call_id", *call.Find("call_id"));
  Set(&request, "input", Array({result}));
  Set(&request, "previous_response_id", *output.Find("id"));
  ResponsesExecution third(objects);
  Q4T_CHECK(Ok(third.Prepare(request, Config(), Access(), 47)) &&
            Ok(third.Begin(&wire)) &&
            Ok(third.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(third.Finish(false, 0, {}, 48, &wire)));
  Q4T_CHECK(third.PublicResponse().GetArray("output")->array[0].GetString(
                "result") == "7");
  return true;
}

Q4T_TEST(
    responses_program_api_conversation_restart_and_compaction_keep_authority) {
  Fixture f;
  Json pending, conversation;
  {
    ObjectStore objects(f.options);
    auto created =
        ConversationState(objects).Create(Object(), Array(), Access());
    Q4T_CHECK(Ok(created));
    conversation = *created.value.Find("id");
    auto request = Request();
    Set(&request, "conversation", conversation);
    pending = Pending(objects, request);
  }
  ObjectStore restarted(f.options);
  auto request = Request();
  Set(&request, "conversation", conversation);
  Set(&request, "input", Array({Result(pending)}));
  ResponsesExecution resumed(restarted);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 45)));
  const auto history = resumed.Generation().input.items;
  ResponsesCompactionPlan compact;
  ChatPlanError error;
  Q4T_CHECK(PlanResponsesCompaction(history,
                                    ResponsesCompactionMode::kStandalone, 128,
                                    Config(), &compact, &error));
  const auto retained = OutputJson(compact.retained);
  Q4T_CHECK(retained.find(pending.GetArray("output")->array[0].GetString(
                "fingerprint")) != std::string::npos &&
            retained.find("value\\\":21") != std::string::npos);
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(resumed.Finish(false, 0, {}, 47, &wire)));
  Q4T_CHECK(resumed.PublicResponse().GetArray("output")->array[0].GetString(
                "result") == "42");
  return true;
}

Q4T_TEST(responses_program_api_inline_document_and_video_are_frozen) {
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  config.allow_media = true;
  auto request = Request();
  auto path = std::filesystem::path(__FILE__).parent_path() /
              "fixtures/file_video/vp9.webm";
  std::ifstream input(path, std::ios::binary);
  Q4T_CHECK(input);
  std::string data;
  const std::string bytes(std::istreambuf_iterator<char>(input), {});
  Q4T_CHECK(q4t::io::EncodeBase64(bytes, 65536, &data));
  ResponsesExecution run(objects);
  std::string wire;
  bool waiting;
  auto code = "file('data:text/plain;base64,dGhvcjQy');"
              "file('data:video/webm;base64," + data + "');";
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)) &&
            Ok(run.Begin(&wire)) && run.Append(Code(code), {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
  const auto output = *run.PublicResponse().GetArray("output");
  Json parts;
  Q4T_CHECK(output.array.size() == 2);
  const auto result = output.array.back().GetString("result");
  Q4T_CHECK(DecodeResponsesProgramOutput(result, &parts) &&
            parts.array.size() >= 2);
  const auto& video = parts.array.back();
  Q4T_CHECK(OutputJson(parts).find("thor42") != std::string::npos &&
            OutputJson(parts).find(data) == std::string::npos &&
            video.GetString("type") == "input_video_frames" &&
            video.GetArray("video_frames")->array.size() == 6 &&
            video.GetArray("video_timestamps")->array.at(5).number == 2.5);
  ModerationContent review;
  ChatPlanError error;
  Q4T_CHECK(CollectModerationOutput(output, &review, &error) &&
            review.images.array.size() == 1 &&
            review.images.array[0].GetString("type") == "video_frames");
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(0, config, {}, &next)));
  std::string prompt;
  std::vector<VisionItem> media;
  Q4T_CHECK(PrepareChatPrompt(next.generation_request, {}, &prompt, &media,
                              &error.param, &error.code, nullptr, false,
                              next.input.async_tool_call_ids, true) &&
            media.size() == 1 && media[0].kind == VisionItem::kVideo &&
            media[0].frames.size() == 6 &&
            prompt.find("thor42") != prompt.npos);
  Q4T_CHECK(Ok(run.Finish(false, 1, {}, 44, &wire)));
  Set(&request, "previous_response_id", *run.PublicResponse().Find("id"));
  Set(&request, "input", String("Describe that recording"));
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.Prepare(request, config, Access(), 45)) &&
            !restored.PendingProgramResume());
  Json frozen;
  Q4T_CHECK(Ok(restored.FreezeInputs(&frozen)));
  ResponsesExecution queued(objects);
  Q4T_CHECK(Ok(queued.RestoreInputs(frozen, config, Access(), 46)));
  media.clear();
  Q4T_CHECK(PrepareChatPrompt(queued.Generation().generation_request, {},
                              &prompt, &media, &error.param, &error.code,
                              nullptr, false, {}, true) &&
            media.size() == 1 && media[0].frames.size() == 6 &&
            prompt.find("thor42") != prompt.npos);
  return true;
}

Q4T_TEST(responses_program_api_inline_files_reject_external_and_over_budget) {
  Fixture f;
  ObjectStore objects(f.options);
  for (const auto* source :
       {"file:///etc/passwd", "file_123", "https://example.invalid/file",
        "data:video/webm;base64,eA==", "data:text/plain;base64,!",
        "data:text/plain;base64,dGhvcjQy"}) {
    auto config = Config();
    config.allow_media = true;
    auto options = std::make_shared<FileExpansionOptions>();
    options->max_source_bytes = 5;
    config.file_inputs = options;
    ResponsesExecution run(objects);
    std::string wire;
    bool waiting;
    auto code = std::string("text('prefix');file('") + source + "');";
    Q4T_CHECK(Ok(run.Prepare(Request(), config, Access(), 42)) &&
              Ok(run.Begin(&wire)) && run.Append(Code(code), {}, &wire));
    auto result = run.RunPrograms(1, &waiting, Silent);
    Q4T_CHECK(!result.ok() &&
              run.Output().Snapshot().GetArray("output")->array.empty());
    if (std::string_view(source).ends_with("dGhvcjQy"))
      Q4T_CHECK(result.http_status == 413);
    if (!std::string_view(source).starts_with("data:"))
      Q4T_CHECK(result.http_status == 502 &&
                result.code == "program_output_invalid");
    ResponsesExecution::ObserveError(&run, 502, "Invalid file",
                                     "program_output_invalid");
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  return true;
}

Q4T_TEST(responses_program_api_media_is_prepared_reviewed_and_replayable) {
  Fixture f;
  ObjectStore objects(f.options);
  const std::string url =
      "data:image/png;base64,"
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAA"
      "KEAPFkHeRLAAAAAElFTkSuQmCC";
  auto config = Config();
  config.allow_media = true;
  auto request = Request();
  ResponsesExecution run(objects);
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)) &&
            Ok(run.Begin(&wire)) &&
            run.Append(Code("text('actual pixels'); image('" + url + "');"), {},
                       &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
  ModerationContent content;
  ChatPlanError error;
  Q4T_CHECK(CollectModerationOutput(*run.PublicResponse().GetArray("output"),
                                    &content, &error));
  Q4T_CHECK(content.images.array.size() == 1 && content.text &&
            OutputJson(content.records).find("fingerprint") ==
                std::string::npos);
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(0, config, {}, &next)));
  std::string prompt;
  std::vector<VisionItem> media;
  Q4T_CHECK(PrepareChatPrompt(next.generation_request, {}, &prompt, &media,
                              &error.param, &error.code, nullptr, false,
                              next.input.async_tool_call_ids, true) &&
            media.size() == 1);
  Q4T_CHECK(Ok(run.Finish(false, 1, {}, 44, &wire)));
  const auto response = run.PublicResponse();
  // An encoded program result has no public content array.
  auto replay = Request();
  auto items = Array(
      {Object({{"role", String("user")}, {"content", *replay.Find("input")}})});
  for (const auto& item : response.GetArray("output")->array)
    items.array.push_back(item);
  Set(&replay, "input", items);
  auto disabled = config;
  disabled.allow_media = false;
  ResponsesExecution denied(objects);
  const auto explicit_error = denied.Prepare(replay, disabled, Access(), 45);
  Q4T_CHECK(explicit_error.http_status == 400 && !denied.Prepared());
  const auto field = explicit_error.value.GetString("param");
  if (field != "input[2].result")
    std::fprintf(stderr, "Program image error field: %s\n", field.c_str());
  Q4T_CHECK(field == "input[2].result");
  auto counting = disabled;
  counting.count_input_only = true;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan generation;
  std::erase_if(replay.object, [](const auto& part) {
    return part.first == "max_output_tokens";
  });
  const auto count_error = PrepareResponsesTokenCount(
      replay, counting, objects, Access(), &envelope, &generation);
  Q4T_CHECK(count_error.http_status == 400 &&
            count_error.value.GetString("param") == field);
  Set(&request, "previous_response_id", *response.Find("id"));
  Set(&request, "input", String("Describe that image"));
  ResponsesExecution prior(objects);
  const auto inherited_error = prior.Prepare(request, disabled, Access(), 45);
  Q4T_CHECK(inherited_error.http_status == 400 &&
            inherited_error.value.GetString("param") == "previous_response_id");
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.Prepare(request, config, Access(), 45)) &&
            !restored.PendingProgramResume());
  Json frozen;
  Q4T_CHECK(Ok(restored.FreezeInputs(&frozen)));
  ResponsesExecution queued(objects);
  Q4T_CHECK(Ok(queued.RestoreInputs(frozen, config, Access(), 46)));
  Q4T_CHECK(queued.FileUsage() && queued.FileUsage()->images == 1);
  Q4T_CHECK(Ok(queued.Begin(&wire)) &&
            Ok(queued.Finish(false, 0, {}, 47, &wire)));
  return true;
}

Q4T_TEST(
    responses_program_api_media_budget_and_bad_pixels_fail_before_publish) {
  Fixture f;
  ObjectStore objects(f.options);
  for (const auto* source :
       {"data:image/png;base64,eA==", "file:///etc/passwd"}) {
    ResponsesExecution run(objects);
    auto config = Config();
    config.allow_media = true;
    Q4T_CHECK(Ok(run.Prepare(Request(), config, Access(), 42)));
    std::string wire;
    bool waiting;
    Q4T_CHECK(
        Ok(run.Begin(&wire)) &&
        run.Append(Code(std::string("image('") + source + "');"), {}, &wire));
    Q4T_CHECK(!run.RunPrograms(1, &waiting, Silent).ok() &&
              run.Output().Snapshot().GetArray("output")->array.empty());
    ResponsesExecution::ObserveError(&run, 502, "Invalid image",
                                     "program_output_invalid");
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  Json decoded;
  std::string encoded;
  const auto literal = String("q4t_program_content_v1\n[]");
  Q4T_CHECK(EncodeResponsesProgramOutput(literal, &encoded) &&
            DecodeResponsesProgramOutput(encoded, &decoded) &&
            decoded.array[0].GetString("text") == literal.str);
  Q4T_CHECK(
      !DecodeResponsesProgramOutput("q4t_program_content_v1\n{}", &decoded));
  return true;
}

Q4T_TEST(responses_program_api_async_children_allow_one_independent_answer) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Request();
  Set(&Field(request, "tools").array[1], "async", Boolean(true));
  ResponsesExecution run(objects);
  std::string wire;
  bool waiting, answer;
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)) &&
            Ok(run.Begin(&wire)) &&
            run.Append(
                Code("text((await tools.read({path:'docs/MODEL.md'})).value);"),
                {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && waiting);
  ResponsesGenerationPlan next;
  Q4T_CHECK(
      Ok(run.ContinueAsyncTools(1, 9, Config(), {}, &next, &answer, &wire)) &&
      answer);
  Q4T_CHECK(next.generation_request.GetString("tool_choice") == "none" &&
            next.generation_request.GetInt("max_completion_tokens") == 119);
  Q4T_CHECK(
      Ok(run.ContinueAsyncTools(1, 9, Config(), {}, &next, &answer, &wire)) &&
      !answer);
  Q4T_CHECK(run.Append(Text("The document lookup is pending."), {}, &wire) &&
            Ok(run.Finish(false, 1, {}, 44, &wire)));
  auto pending = run.PublicResponse();
  Q4T_CHECK(pending.GetArray("output")->array[1].GetBool("async"));
  Set(&request, "previous_response_id", *pending.Find("id"));
  Set(&request, "input", Array({Result(pending)}));
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 45)) &&
            Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(resumed.Finish(false, 0, {}, 46, &wire)));
  Q4T_CHECK(resumed.PublicResponse().GetArray("output")->array[0].GetString(
                "result") == "21");
  // A synchronous direct sibling still blocks an independent answer.
  auto sync = Field(request, "tools").array[1];
  Set(&sync, "name", String("read_sync"));
  Set(&sync, "async", Boolean(false));
  Set(&sync, "allowed_callers", Parse(R"(["direct"])"));
  Field(request, "tools").array.push_back(sync);
  std::erase_if(request.object, [](const auto& field) {
    return field.first == "previous_response_id";
  });
  Set(&request, "input", String("parallel work"));
  ResponsesExecution mixed(objects);
  Q4T_CHECK(Ok(mixed.Prepare(request, Config(), Access(), 47)) &&
            Ok(mixed.Begin(&wire)));
  auto direct = Code("unused", 0);
  direct.call.name = "read_sync";
  direct.call.arguments = "{\"path\":\"direct\"}";
  Q4T_CHECK(mixed.Append(direct, {}, &wire));
  Q4T_CHECK(
      mixed.Append(Code("await tools.read({path:'nested'});", 1), {}, &wire) &&
      Ok(mixed.RunPrograms(2, &waiting, Silent)) && waiting);
  Q4T_CHECK(
      Ok(mixed.ContinueAsyncTools(2, 7, Config(), {}, &next, &answer, &wire)) &&
      !answer);
  Q4T_CHECK(Ok(mixed.Finish(false, 2, {}, 48, &wire)));
  return true;
}

Q4T_TEST(responses_program_api_sync_child_blocks_direct_async_answer) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Request();
  auto direct_tool = Field(request, "tools").array[1];
  Set(&direct_tool, "name", String("read_async"));
  Set(&direct_tool, "async", Boolean(true));
  Set(&direct_tool, "allowed_callers", Parse(R"(["direct"])"));
  Field(request, "tools").array.push_back(direct_tool);
  ResponsesExecution run(objects);
  std::string wire;
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)) &&
            Ok(run.Begin(&wire)));
  auto direct = Code("unused", 0);
  direct.call.name = "read_async";
  direct.call.arguments = "{\"path\":\"direct\"}";
  Q4T_CHECK(
      run.Append(direct, {}, &wire) &&
      run.Append(Code("await tools.read({path:'nested'});", 1), {}, &wire));
  bool waiting, answer;
  Q4T_CHECK(Ok(run.RunPrograms(2, &waiting, Silent)) && waiting &&
            run.HasAsyncTools());
  const auto before = OutputJson(run.Output().Snapshot());
  ResponsesGenerationPlan next;
  Q4T_CHECK(
      Ok(run.ContinueAsyncTools(2, 9, Config(), {}, &next, &answer, &wire)) &&
      !answer && wire.empty());
  Q4T_CHECK(OutputJson(run.Output().Snapshot()) == before);
  Q4T_CHECK(Ok(run.Finish(false, 2, {}, 44, &wire)));
  return true;
}

Q4T_TEST(
    responses_program_api_discovery_loads_namespace_authority_at_position) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Request();
  auto tool = Field(request, "tools").array[1];
  Set(&tool, "defer_loading", Boolean(true));
  const auto namespaced = Object({{"type", String("namespace")},
                                  {"name", String("docs")},
                                  {"description", String("documents")},
                                  {"tools", Array({tool})}});
  Field(request, "tools").array[1] = namespaced;
  Field(request, "tools")
      .array.push_back(Parse(R"({"type":"tool_search","execution":"server"})"));
  ResponsesExecution hidden(objects);
  Q4T_CHECK(Ok(hidden.Prepare(request, Config(), Access(), 42)));
  const auto before = OutputJson(hidden.Generation().generation_request);
  Q4T_CHECK(before.find("Authorized definitions: []") != std::string::npos);
  Set(&request, "input",
      Array({Object({{"role", String("user")},
                     {"content", String("read project")}}),
             Object({{"type", String("additional_tools")},
                     {"role", String("developer")},
                     {"tools", Array({namespaced})}})}));
  auto pending =
      Pending(objects, request,
              "text((await tools.docs.read({path:'docs/MODEL.md'})).value);");
  Q4T_CHECK(pending.GetArray("output")->array[1].GetString("namespace") ==
            "docs");
  Set(&request, "previous_response_id", *pending.Find("id"));
  Set(&request, "input", Array({Result(pending)}));
  ResponsesExecution resumed(objects);
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 45)) &&
            Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(resumed.Finish(false, 0, {}, 46, &wire)));
  Q4T_CHECK(resumed.PublicResponse().GetArray("output")->array[0].GetString(
                "result") == "21");
  return true;
}

Q4T_TEST(responses_program_api_count_authenticates_without_running_program) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto pending = Pending(objects);
  auto request = Request();
  std::erase_if(request.object, [](const auto& field) {
    return field.first == "max_output_tokens";
  });
  Set(&request, "previous_response_id", *pending.Find("id"));
  Set(&request, "input", Array());
  auto config = Config();
  config.count_input_only = true;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan generation;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(request, config, objects, Access(),
                                          &envelope, &generation)));
  Q4T_CHECK(generation.input.items.array.size() == 3 &&
            generation.input.items.array.back().GetString("type") ==
                "function_call");
  std::erase_if(request.object, [](const auto& field) {
    return field.first == "previous_response_id";
  });
  Set(&request, "input", *pending.GetArray("output"));
  Set(&Field(request, "input").array[0], "code", String("text('changed')"));
  Q4T_CHECK(PrepareResponsesTokenCount(request, config, objects, Access(),
                                       &envelope, &generation)
                .http_status == 400);
  return true;
}

Q4T_TEST(responses_program_api_media_quota_cannot_refill_between_programs) {
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  config.allow_media = true;
  FileExpansionOptions limits;
  limits.max_files = 1;
  config.file_inputs = std::make_shared<FileExpansionOptions>(limits);
  const std::string code =
      "image('data:image/png;base64,"
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAA"
      "KEAPFkHeRLAAAAAElFTkSuQmCC');";
  ResponsesExecution run(objects);
  std::string wire;
  bool waiting;
  Q4T_CHECK(Ok(run.Prepare(Request(), config, Access(), 42)) &&
            Ok(run.Begin(&wire)) && run.Append(Code(code), {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
  const auto first = OutputJson(run.Output().Snapshot());
  Q4T_CHECK(run.Append(Code(code), {}, &wire));
  const auto failure = run.RunPrograms(1, &waiting, Silent);
  Q4T_CHECK(failure.http_status == 413 &&
            failure.code == "file_input_capacity_exceeded" &&
            OutputJson(run.Output().Snapshot()) == first);
  ResponsesExecution::ObserveError(&run, 413, "Media budget", failure.code);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_program_hosted_shell_replay_and_tenant_authority) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  for (const bool automatic : {true, false}) {
    auto env = Parse(R"({"type":"container_auto"})");
    if (!automatic) {
      auto container =
          HandleContainers(objects, Access(), "POST", "/v1/containers",
                           R"({"name":"program-files"})");
      Q4T_CHECK(Ok(container));
      env = Object({{"type", String("container_reference")},
                    {"container_id", *container.value.Find("id")}});
    }
    auto request = HostedRequest(env);
    Set(&request, "max_tool_calls", Number(3));
    ResponsesExecution run(objects);
    auto prepared = run.Prepare(request, Config(), Access(), 42);
    if (!HasHostedShell()) {
      Q4T_CHECK(prepared.http_status == 503);
      continue;
    }
    Q4T_CHECK(Ok(prepared));
    std::string wire, frames;
    bool waiting = false;
    Q4T_CHECK(
        Ok(run.Begin(&wire)) &&
        run.Append(Code("const a=await tools.shell({commands:['printf X >> "
                        "count; cat count']});"
                        "const b=await tools.shell({commands:['cat count']});"
                        "text(a.output[0].stdout+'|'+b.output[0].stdout);"),
                   {}, &wire));
    Q4T_CHECK(Ok(run.RunPrograms(1, &waiting,
                                 [&](const auto& part) {
                                   frames += part;
                                   return true;
                                 })) &&
              !waiting);
    Q4T_CHECK(Ok(run.Finish(false, 1, {}, 43, &wire)));
    auto history = *run.PublicResponse().GetArray("output");
    Q4T_CHECK(history.array.size() == 6 &&
              history.array.front().GetString("type") == "program" &&
              history.array.back().GetString("result") == "X|X" &&
              frames.find("response.shell_call_output_content.delta") !=
                  frames.npos);
    const auto id =
        history.array[1].Find("environment")->GetString("container_id");
    Q4T_CHECK(
        id == history.array[3].Find("environment")->GetString("container_id") &&
        (automatic || id == env.GetString("container_id")));
    for (const int i : {1, 3}) {
      const auto& call = history.array[i];
      const auto& output = history.array[i + 1];
      Q4T_CHECK(call.GetString("type") == "shell_call" &&
                output.GetString("type") == "shell_call_output" &&
                call.GetString("call_id") == output.GetString("call_id") &&
                output.Find("caller")->GetString("caller_id") ==
                    history.array.front().GetString("call_id"));
    }
    // A new execution object uses only the public historical prefix.
    for (size_t count : {1, 2, 3}) {
      auto prefix = history;
      prefix.array.resize(count);
      Set(&request, "input", std::move(prefix));
      ResponsesExecution resumed(objects);
      Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 44)) &&
                Ok(resumed.Begin(&wire)) &&
                Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
                Ok(resumed.Finish(false, 0, {}, 45, &wire)));
      const auto items = *resumed.PublicResponse().GetArray("output");
      Q4T_CHECK(items.array.size() == history.array.size() - count);
      for (size_t i = 0; i < items.array.size(); ++i)
        Q4T_CHECK(
            SameProgramShellValue(items.array[i], history.array[count + i]));
    }
    auto inspect = ExecuteContainerShell(objects, Access(), id,
                                         Array({String("cat count")}), 32);
    Q4T_CHECK(Ok(inspect) &&
              inspect.value.GetArray("output")->array[0].GetString("stdout") ==
                  "X");
    Set(&request, "input", history);
    ResponsesExecution original(objects);
    Q4T_CHECK(Ok(original.Prepare(request, Config(), Access(), 45)));
    auto skipped = Array({history.array.front(), history.array.back()});
    Set(&request, "input", skipped);
    ResponsesExecution missing(objects);
    Q4T_CHECK(missing.Prepare(request, Config(), Access(), 45).code ==
              "invalid_program_state");
    auto answer = history;
    Set(&answer.array.back(), "result", String("altered"));
    Set(&request, "input", answer);
    ResponsesExecution substituted(objects);
    Q4T_CHECK(substituted.Prepare(request, Config(), Access(), 45).code ==
              "invalid_program_state");
    Set(&request, "input", history);
    auto other = Access();
    other.scope = "client:other";
    ResponsesExecution outsider(objects);
    Q4T_CHECK(!outsider.Prepare(request, Config(), other, 45).ok());
    auto changed = history;
    Set(&Field(changed.array[2], "output").array[0], "stdout", String("false"));
    Set(&request, "input", changed);
    ResponsesExecution forged(objects);
    Q4T_CHECK(forged.Prepare(request, Config(), Access(), 45).code ==
              "invalid_program_state");
  }
  return true;
}

Q4T_TEST(responses_program_hosted_shell_binds_only_the_committed_file_version) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto request = HostedRequest(Parse(R"({"type":"container_auto"})"));
  Set(&request, "max_tool_calls", Number(2));
  ResponsesExecution first(objects);
  auto prepared = first.Prepare(request, Config(), Access(), 42);
  if (!HasHostedShell()) {
    Q4T_CHECK(prepared.http_status == 503);
    return true;
  }
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(
      Ok(prepared) && Ok(first.Begin(&wire)) &&
      first.Append(Code("const r=await tools.shell({commands:['printf X "
                        ">> count; cat count']});text(r.output[0].stdout);"),
                   {}, &wire) &&
      Ok(first.RunPrograms(1, &waiting, Silent)) && !waiting);
  auto history = *first.PublicResponse().GetArray("output");
  Q4T_CHECK(history.array.size() == 4 &&
            history.array.back().GetString("result") == "X");
  const auto& shell = history.array[1];
  const auto owner = shell.Find("environment")->GetString("container_id");
  const auto id = shell.GetString("call_id");
  auto read = ReadProgramShell(objects, Access(), id);
  Q4T_CHECK(Ok(read));
  const auto* files = read.value.Find("data")->GetArray("generated_files");
  Q4T_CHECK(files && files->array.size() == 1 &&
            files->array[0].GetString("blob_sha256").size() == 64);
  const auto file = files->array[0].GetString("id");
  auto answer = [&](ResponsesExecution& run, bool cite) {
    ResponsesGenerationPlan next;
    Q4T_CHECK(Ok(run.ContinueFileSearch(12, Config(), {}, &next)) &&
              run.Append(Text("证😀(sandbox:/mnt/data/count)"), {}, &wire) &&
              run.CiteContainerFiles(&wire));
    Q4T_CHECK((wire.find("response.output_text.annotation.added") !=
               wire.npos) == cite &&
              Ok(run.Finish(false, 1, {}, 46, &wire)));
    const auto response = run.PublicResponse();
    Q4T_CHECK(OutputJson(response).find("blob_sha256") == std::string::npos &&
              OutputJson(response).find("generated_files") ==
                  std::string::npos);
    const auto& refs = response.GetArray("output")
                           ->array.back()
                           .GetArray("content")
                           ->array[0]
                           .GetArray("annotations")
                           ->array;
    Q4T_CHECK(refs.size() == (cite ? 1U : 0U));
    if (cite) {
      Q4T_CHECK(refs[0].GetString("container_id") == owner &&
                refs[0].GetString("file_id") == file &&
                refs[0].GetInt("start_index") == 3 &&
                refs[0].GetInt("end_index") == 26);
    }
    return true;
  };
  auto replay = [&](size_t count, bool cite) {
    auto prefix = history;
    prefix.array.resize(count);
    Set(&request, "input", std::move(prefix));
    ResponsesExecution resumed(objects);
    Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 44)) &&
              Ok(resumed.Begin(&wire)) &&
              Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting);
    return answer(resumed, cite);
  };
  Q4T_CHECK(answer(first, true) && replay(1, true) && replay(2, true));
  auto inspect = [&](const std::string& command, const std::string& expected) {
    auto result = ExecuteContainerShell(objects, Access(), owner,
                                        Array({String(command)}), 32);
    Q4T_CHECK(Ok(result) && result.value.GetArray("output")->array[0].GetString(
                                "stdout") == expected);
    return true;
  };
  Q4T_CHECK(inspect("cat count", "X"));
  ObjectRequest write;
  write.kind = ObjectKind::kToolRun;
  write.operation = ObjectOperation::kPut;
  write.scope = Access().scope;
  write.id = "program_shell_" + Digest(id);
  write.expected_revision = read.value.GetInt("revision");
  write.expires_at = read.value.GetInt("expires_at");
  write.data = *read.value.Find("data");
  // A legacy receipt can supply stdout but never evidence of a file.
  std::erase_if(write.data.object, [](const auto& entry) {
    return entry.first == "generated_files";
  });
  auto legacy = objects.Execute(write, Access().deadline);
  Q4T_CHECK(Ok(legacy) && replay(1, false) && inspect("cat count", "X"));
  write.expected_revision = legacy.value.GetInt("revision");
  Set(&write.data, "generated_files", String("corrupt"));
  auto malformed = objects.Execute(write, Access().deadline);
  Q4T_CHECK(Ok(malformed) && ReadProgramShell(objects, Access(), id).code ==
                                 "program_shell_state_invalid");
  write.expected_revision = malformed.value.GetInt("revision");
  write.data = *read.value.Find("data");
  Q4T_CHECK(Ok(objects.Execute(write, Access().deadline)));
  // An overwrite preserves both ID and byte count. Replay must not rerun
  // the append or point to different bytes under that ID.
  Q4T_CHECK(inspect("printf Y > count; cat count", "Y"));
  const auto path = "/v1/containers/" + owner + "/files/" + file;
  auto same = HandleContainers(objects, Access(), "GET", path, "");
  Q4T_CHECK(Ok(same) && same.value.GetInt("bytes") == 1 && replay(2, false) &&
            inspect("cat count", "Y") &&
            Ok(HandleContainers(objects, Access(), "DELETE", path, "")) &&
            replay(1, false));
  return true;
}

Q4T_TEST(responses_program_hosted_shell_cancel_fences_files_and_receipt) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const auto env = Parse(R"({"type":"container_auto"})");
  auto request = HostedRequest(env);
  ResponsesExecution run(objects);
  auto prepared = run.Prepare(request, Config(), Access(), 42);
  if (!HasHostedShell()) {
    Q4T_CHECK(prepared.http_status == 503);
    return true;
  }
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(Ok(prepared) && Ok(run.Begin(&wire)) &&
            run.Append(Code("const a=await tools.shell({commands:['printf Y >> "
                            "count; printf progress; sleep 0.15; cat count']});"
                            "text(a.output[0].stdout);"),
                       {}, &wire));
  auto cancel = run.RunPrograms(1, &waiting, [&](const auto& part) {
    return part.find("response.shell_call_output_content.delta") == part.npos;
  });
  Q4T_CHECK(cancel.http_status == 499);
  auto prefix = *run.PublicResponse().GetArray("output");
  Q4T_CHECK(prefix.array.size() == 3);
  prefix.array.resize(2);
  auto call = prefix.array[1];
  const auto id = call.Find("environment")->GetString("container_id");
  auto read = ReadProgramShell(objects, Access(), call.GetString("call_id"));
  Q4T_CHECK(Ok(read) &&
            read.value.Find("data")->GetString("state") == "interrupted");
  auto files = HandleContainers(objects, Access(), "GET",
                                "/v1/containers/" + id + "/files", "");
  Q4T_CHECK(Ok(files) && files.value.GetArray("data")->array.empty());
  const auto intent = *read.value.Find("data")->Find("intent");
  const auto expires = read.value.GetInt("expires_at");
  ProgramWorkspaceClaim first, competitor;
  Q4T_CHECK(Ok(ClaimProgramWorkspace(objects, Access(), intent, expires, &first)));
  Q4T_CHECK(
      ClaimProgramWorkspace(objects, Access(), intent, expires, &competitor).code ==
      "program_shell_in_progress");
  ReleaseProgramWorkspace(objects, first);
  auto stale = ExecuteContainerShell(objects, Access(), id,
                                     Array({String("printf wrong > stale")}),
                                     32, {}, {}, {}, {}, &first.write);
  Q4T_CHECK(stale.http_status == 409);
  files = HandleContainers(objects, Access(), "GET",
                           "/v1/containers/" + id + "/files", "");
  Q4T_CHECK(Ok(files) && files.value.GetArray("data")->array.empty());
  Set(&request, "input", prefix);
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 43)) &&
            Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(resumed.Finish(false, 0, {}, 44, &wire)));
  const auto items = *resumed.PublicResponse().GetArray("output");
  Q4T_CHECK(items.array.size() == 2 &&
            items.array.front().GetString("call_id") ==
                call.GetString("call_id") &&
            items.array.back().GetString("result") == "progressY");
  ReleaseProgramWorkspace(objects, first);
  ProgramWorkspaceClaim done;
  Q4T_CHECK(
      Ok(ClaimProgramWorkspace(objects, Access(), intent, expires, &done)) &&
      done.replay.GetArray("output") &&
      done.replay.GetArray("output")->array.size() == 1 &&
      done.replay.GetArray("output")->array[0].GetString("stdout") ==
          "progressY" &&
      done.replay.GetArray("generated_files") &&
      done.replay.GetArray("generated_files")->array.size() == 1);
  Q4T_CHECK(Ok(HandleContainers(objects, Access(), "DELETE",
                                "/v1/containers/" + id, "")));
  Q4T_CHECK(OpenProgramShellContainer(objects, Access(), env, id, expires)
                .http_status == 404);
  return true;
}

Q4T_TEST(responses_program_hosted_shell_parallel_calls_and_budget) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto request = HostedRequest(Parse(R"({"type":"container_auto"})"));
  auto direct = request;
  Set(&direct, "tool_choice", Object({{"type", String("shell")}}));
  ResponsesExecution unauthorized(objects);
  Q4T_CHECK(!unauthorized.Prepare(direct, Config(), Access(), 42).ok());
  ResponsesExecution limited(objects);
  Set(&request, "max_tool_calls", Number(1));
  const auto prepared = limited.Prepare(request, Config(), Access(), 42);
  if (!HasHostedShell()) {
    Q4T_CHECK(prepared.http_status == 503);
    return true;
  }
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(
      Ok(prepared) && Ok(limited.Begin(&wire)) &&
      limited.Append(
          Code("await tools.shell({commands:['printf forbidden > early']});"),
          {}, &wire));
  Q4T_CHECK(limited.RunPrograms(1, &waiting, Silent).code ==
            "native_tool_limit_exceeded");
  const auto empty =
      HandleContainers(objects, Access(), "GET", "/v1/containers", "");
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty());
  Set(&request, "max_tool_calls", Number(3));
  ResponsesExecution parallel(objects);
  Q4T_CHECK(
      Ok(parallel.Prepare(request, Config(), Access(), 43)) &&
      Ok(parallel.Begin(&wire)) &&
      parallel.Append(
          Code(
              "const r=await Promise.all([tools.shell({commands:['printf A']}),"
              "tools.shell({commands:['printf B']})]);"
              "text(r.map(x=>x.output[0].stdout).join(''));"),
          {}, &wire) &&
      Ok(parallel.RunPrograms(1, &waiting, Silent)) && !waiting &&
      Ok(parallel.Finish(false, 1, {}, 44, &wire)));
  auto history = *parallel.PublicResponse().GetArray("output");
  Q4T_CHECK(history.array.size() == 6 &&
            history.array.back().GetString("result") == "AB");
  const auto second = history.array[3];
  const auto outcome = history.array[4];
  history.array.resize(3);
  Set(&request, "input", history);
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 45)) &&
            Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
            Ok(resumed.Finish(false, 0, {}, 46, &wire)));
  const auto tail = *resumed.PublicResponse().GetArray("output");
  Q4T_CHECK(tail.array.size() == 3 &&
            SameProgramShellValue(tail.array[0], second) &&
            SameProgramShellValue(tail.array[1], outcome) &&
            tail.array[2].GetString("result") == "AB");
  return true;
}

Q4T_TEST(responses_program_python_receipt_rebinds_real_container_and_output) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  for (const bool automatic : {true, false}) {
    Json container = Parse(R"({"type":"auto"})");
    if (!automatic) {
      auto created =
          HandleContainers(objects, Access(), "POST", "/v1/containers",
                           R"({"name":"program-python"})");
      Q4T_CHECK(Ok(created));
      container = *created.value.Find("id");
    }
    auto request = Request();
    Field(request, "tools").array[1] =
        Object({{"type", String("code_interpreter")},
                {"container", container},
                {"allowed_callers", Array({String("programmatic")})}});
    Set(&request, "include", Array({String("code_interpreter_call.outputs")}));
    Set(&request, "stream", Boolean(true));
    Set(&request, "max_tool_calls", Number(2));
    ResponsesExecution run(objects);
    std::string wire, events;
    bool waiting = false;
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)) &&
              Ok(run.Begin(&wire)));
    Q4T_CHECK(run.Append(Code(R"JS(const r = await tools.code_interpreter({
      code: "with open('/mnt/data/count', 'a') as f: f.write('X')\nprint(open('/mnt/data/count').read())"
    }); text(r.logs.trim());)JS"),
                         {}, &wire));
    bool observed_running = false;
    const auto observe = [&](const std::string& chunk) {
      events += chunk;
      if (chunk.find("response.code_interpreter_call.interpreting") ==
          chunk.npos)
        return true;
      auto record = ResponsesState(objects).Retrieve(run.Id(), Access());
      const auto* items = record.value.GetArray("output");
      if (!record.ok() || !items || items->array.size() != 2) return true;
      const auto& child = items->array.back();
      auto claim = ReadProgramPython(objects, Access(), child.GetString("id"));
      observed_running =
          claim.ok() &&
          claim.value.Find("data")->GetString("state") == "running" &&
          child.GetString("status") == "interpreting" &&
          child.Find("outputs") && child.Find("outputs")->IsNull() &&
          chunk.find("response.code_interpreter_call.completed") == chunk.npos;
      return true;
    };
    Q4T_CHECK(Ok(run.RunPrograms(1, &waiting, observe)) && !waiting);
    Q4T_CHECK(observed_running);
    Q4T_CHECK(Ok(run.Finish(false, 1, {}, 43, &wire)));
    const auto history = *run.PublicResponse().GetArray("output");
    Q4T_CHECK(history.array.size() == 3 &&
              history.array[0].GetString("type") == "program" &&
              history.array[2].GetString("result") == "X");
    const auto& item = history.array[1];
    const auto id = item.GetString("id");
    const auto workspace = item.GetString("container_id");
    Q4T_CHECK(item.GetString("type") == "code_interpreter_call" &&
              id.starts_with("ci_p_") && !item.Has("caller") &&
              !item.Has("call_id") && item.GetString("status") == "completed" &&
              item.GetArray("outputs")->array[0].GetString("logs") == "X\n" &&
              (automatic || container.str == workspace) &&
              events.find("response.code_interpreter_call.interpreting") !=
                  events.npos &&
              events.find("response.code_interpreter_call.completed") !=
                  events.npos);
    auto receipt = ReadProgramPython(objects, Access(), id);
    Q4T_CHECK(Ok(receipt) &&
              receipt.value.Find("data")->GetString("state") == "completed");

    for (size_t count : {1, 2}) {
      auto prefix = history;
      prefix.array.resize(count);
      if (count == 2) Set(&prefix.array[1], "outputs", Json{});
      Set(&request, "input", prefix);
      ResponsesExecution resumed(objects);
      Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 44)) &&
                Ok(resumed.Begin(&wire)) &&
                Ok(resumed.RunPrograms(0, &waiting, Silent)) && !waiting &&
                Ok(resumed.Finish(false, 0, {}, 45, &wire)));
      const auto tail = *resumed.PublicResponse().GetArray("output");
      Q4T_CHECK(tail.array.size() == history.array.size() - count);
      for (size_t i = 0; i < tail.array.size(); ++i)
        Q4T_CHECK(
            SameProgramShellValue(tail.array[i], history.array[count + i]));
    }
    auto inspect = ExecuteContainerPython(
        objects, Access(), workspace, "print(open('/mnt/data/count').read())");
    Q4T_CHECK(Ok(inspect) && inspect.value.GetString("logs") == "X\n");
    for (const auto field : {"code", "container_id", "outputs", "status"}) {
      auto altered = history;
      Set(&altered.array[1], field, String("altered"));
      Set(&request, "input", std::move(altered));
      ResponsesExecution denied(objects);
      Q4T_CHECK(!denied.Prepare(request, Config(), Access(), 45).ok());
    }
    Set(&request, "input",
        Array({history.array.front(), history.array.back()}));
    ResponsesExecution missing(objects);
    Q4T_CHECK(missing.Prepare(request, Config(), Access(), 45).code ==
              "invalid_program_state");
    auto other = Access();
    other.scope = "client:other";
    Q4T_CHECK(ReadProgramPython(objects, other, id).http_status == 404);
    Set(&request, "input", Array({history.array.front()}));
    Set(&Field(request, "tools").array[1], "allowed_callers",
        Array({String("direct")}));
    ResponsesExecution revoked(objects);
    Q4T_CHECK(Ok(revoked.Prepare(request, Config(), Access(), 46)) &&
              Ok(revoked.Begin(&wire)));
    Q4T_CHECK(revoked.RunPrograms(0, &waiting, Silent).code ==
              "program_python_denied");
  }
  return true;
}

Q4T_TEST(
    responses_program_python_interruption_preserves_progress_and_next_turn) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  for (const bool cancel : {true, false}) {
    auto request = Request();
    Field(request, "tools").array[1] = Parse(
        R"({"type":"code_interpreter","container":{"type":"auto"},"allowed_callers":["programmatic"]})");
    Set(&request, "background", Boolean(true));
    ResponsesExecution run(objects);
    std::string wire;
    bool waiting = false;
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 10, true)) &&
              Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)) &&
              run.Append(Code(R"JS(const r=await tools.code_interpreter({
                code:"open('once','a').write('X')\nprint(open('once').read())"
              });text(r.logs.trim());)JS"),
                         {}, &wire));
    Json progress;
    const auto stop = [&](const std::string& chunk) {
      if (chunk.find("response.code_interpreter_call.interpreting") ==
          chunk.npos)
        return true;
      progress = *run.PublicResponse().GetArray("output");
      return false;
    };
    Q4T_CHECK(run.RunPrograms(1, &waiting, stop).http_status == 499);
    Q4T_CHECK(progress.IsArray() && progress.array.size() == 2);
    const auto& child = progress.array.back();
    const auto id = child.GetString("id");
    const auto files =
        "/v1/containers/" + child.GetString("container_id") + "/files";
    auto receipt = ReadProgramPython(objects, Access(), id);
    Q4T_CHECK(Ok(receipt) &&
              receipt.value.Find("data")->GetString("state") == "interrupted");

    Set(&request, "background", Boolean(false));
    Set(&request, "input", progress);
    ResponsesExecution pending(objects);
    Q4T_CHECK(pending.Prepare(request, Config(), Access(), 11).code ==
              "program_python_not_completed");
    Set(&Field(request, "input").array.back(), "code", String("print(0)"));
    ResponsesExecution altered(objects);
    Q4T_CHECK(altered.Prepare(request, Config(), Access(), 11).code ==
              "invalid_program_state");

    ResponsesState state(objects);
    auto ended = cancel ? run.Cancel()
                        : state.Interrupt(run.Id(), Access(), "worker_lost",
                                          "The worker stopped.");
    Q4T_CHECK(Ok(ended));
    auto original = state.Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(original) && original.value.GetString("status") ==
                                  (cancel ? "cancelled" : "failed"));
    const auto& interrupted = original.value.GetArray("output")->array.back();
    Q4T_CHECK(interrupted.GetString("id") == id &&
              interrupted.GetString("status") == "incomplete" &&
              interrupted.Find("outputs") &&
              interrupted.Find("outputs")->IsNull());
    Set(&request, "previous_response_id", String(run.Id()));
    Set(&request, "input", String("Reply to the new question."));
    ResponsesExecution next(objects);
    Q4T_CHECK(Ok(next.Prepare(request, Config(), Access(), 12)) &&
              !next.PendingProgramResume() && Ok(next.Begin(&wire)) &&
              next.Append(Text("new reply"), {}, &wire) &&
              Ok(next.Finish(false, 0, {}, 13, &wire)));
    auto empty = HandleContainers(objects, Access(), "GET", files, "");
    Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty());

    // An explicit retry of the sealed program can acquire the same child.
    auto retry_request = Request();
    Set(&retry_request, "tools", *request.Find("tools"));
    Set(&retry_request, "input", Array({progress.array.front()}));
    ResponsesExecution retry(objects);
    Q4T_CHECK(Ok(retry.Prepare(retry_request, Config(), Access(), 14)) &&
              Ok(retry.Begin(&wire)) &&
              Ok(retry.RunPrograms(0, &waiting, Silent)) && !waiting &&
              Ok(retry.Finish(false, 0, {}, 15, &wire)));
    const auto tail = *retry.PublicResponse().GetArray("output");
    Q4T_CHECK(tail.array.size() == 2 && tail.array[0].GetString("id") == id &&
              tail.array[1].GetString("result") == "X");
    auto reread = state.Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(reread) &&
              SameProgramShellValue(original.value, reread.value));
  }
  return true;
}

Q4T_TEST(responses_program_python_budget_cancellation_and_atomic_writeback) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto created = HandleContainers(objects, Access(), "POST", "/v1/containers",
                                  R"({"name":"private-project"})");
  Q4T_CHECK(Ok(created));
  const auto container = created.value.GetString("id");
  auto request = Request();
  Field(request, "tools").array[1] =
      Object({{"type", String("code_interpreter")},
              {"container", String(container)},
              {"allowed_callers", Array({String("programmatic")})}});
  const auto source =
      "const x=await tools.code_interpreter({code:\"with open('record','a') as "
      "f: f.write('A')\\nprint(42)\"}); text(x.logs.trim());";
  Set(&request, "max_tool_calls", Number(1));
  ResponsesExecution bounded(objects);
  bool waiting = false;
  std::string wire;
  Q4T_CHECK(Ok(bounded.Prepare(request, Config(), Access(), 10)) &&
            Ok(bounded.Begin(&wire)) &&
            bounded.Append(Code(source), {}, &wire));
  Q4T_CHECK(bounded.RunPrograms(1, &waiting, Silent).code ==
            "native_tool_limit_exceeded");
  const auto program = bounded.PublicResponse().GetArray("output")->array.at(0);
  StateCipher cipher(objects);
  std::vector<ResponsesProgramState> opened;
  Q4T_CHECK(
      Ok(OpenResponsesPrograms(cipher, Array({program}), Config(), Access(),
                               &opened, nullptr, {}, &objects)));
  Json emitted;
  Q4T_CHECK(Ok(AdvanceResponsesProgram(opened.at(0), Access(), &emitted)) &&
            emitted.array.size() == 1);
  const auto& intent = emitted.array.at(0);
  Q4T_CHECK(intent.GetString("type") == kProgramPythonIntent);
  const auto expires = opened[0].worker_input.GetInt("expires_at");
  ProgramWorkspaceClaim first, other;
  Q4T_CHECK(
      Ok(ClaimProgramWorkspace(objects, Access(), intent, expires, &first)));
  Q4T_CHECK(
      ClaimProgramWorkspace(objects, Access(), intent, expires, &other).code ==
      "program_python_in_progress");
  auto cancelled = Access();
  cancelled.cancelled = [] { return true; };
  Q4T_CHECK(!ExecuteContainerPython(objects, cancelled, container,
                                    intent.GetString("code"), &first.write)
                 .ok());
  ReleaseProgramWorkspace(objects, first);
  auto stale = ExecuteContainerPython(objects, Access(), container,
                                      intent.GetString("code"), &first.write);
  Q4T_CHECK(stale.http_status == 409);
  auto files = HandleContainers(objects, Access(), "GET",
                                "/v1/containers/" + container + "/files", "");
  Q4T_CHECK(Ok(files) && files.value.GetArray("data")->array.empty());
  Q4T_CHECK(
      Ok(ClaimProgramWorkspace(objects, Access(), intent, expires, &other)));
  Q4T_CHECK(Ok(ExecuteContainerPython(objects, Access(), container,
                                      intent.GetString("code"), &other.write)));
  ProgramWorkspaceClaim replay;
  Q4T_CHECK(
      Ok(ClaimProgramWorkspace(objects, Access(), intent, expires, &replay)) &&
      replay.replay.GetString("logs") == "42\n");
  auto changed = intent;
  Set(&changed, "code", String("print(7)"));
  Q4T_CHECK(ClaimProgramWorkspace(objects, Access(), changed, expires, &replay)
                .http_status == 409);
  ReleaseProgramWorkspace(objects, first);
  auto final = ReadProgramPython(objects, Access(), intent.GetString("id"));
  auto value = ExecuteContainerPython(objects, Access(), container,
                                      "print(open('record').read())");
  Q4T_CHECK(Ok(final) &&
            final.value.Find("data")->GetString("state") == "completed" &&
            Ok(value) && value.value.GetString("logs") == "A\n");
  return true;
}

Q4T_TEST(responses_program_python_keeps_parallel_results_and_real_errors) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto request = Request();
  Field(request, "tools").array[1] = Parse(
      R"({"type":"code_interpreter","container":{"type":"auto"},"allowed_callers":["programmatic"]})");
  Set(&request, "include", Array({String("code_interpreter_call.outputs")}));
  Set(&request, "max_tool_calls", Number(3));
  const auto code =
      "const [a,b]=await "
      "Promise.all([tools.code_interpreter({code:'print(24)'}),"
      "tools.code_interpreter({code:\"raise ValueError('project sample')\"})]);"
      "text(a.logs.trim()+' '+b.error);";
  ResponsesExecution run(objects);
  std::string wire;
  bool wait = false;
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 1)) &&
            Ok(run.Begin(&wire)) && run.Append(Code(code), {}, &wire) &&
            Ok(run.RunPrograms(1, &wait, Silent)) && !wait &&
            Ok(run.Finish(false, 1, {}, 2, &wire)));
  const auto history = *run.PublicResponse().GetArray("output");
  Q4T_CHECK(history.array.size() == 4 &&
            history.array[1].GetString("status") == "completed" &&
            history.array[2].GetString("status") == "failed" &&
            history.array[3].GetString("result") == "24 true");
  Q4T_CHECK(history.array[1].GetString("container_id") ==
                history.array[2].GetString("container_id") &&
            history.array[1].GetString("id") !=
                history.array[2].GetString("id"));
  auto head = history;
  head.array.resize(2);
  Set(&request, "input", head);
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.Prepare(request, Config(), Access(), 3)) &&
            Ok(resumed.Begin(&wire)) &&
            Ok(resumed.RunPrograms(0, &wait, Silent)) && !wait &&
            Ok(resumed.Finish(false, 0, {}, 4, &wire)));
  auto tail = *resumed.PublicResponse().GetArray("output");
  Q4T_CHECK(tail.array.size() == 2 &&
            SameProgramShellValue(tail.array[0], history.array[2]) &&
            SameProgramShellValue(tail.array[1], history.array[3]));
  auto swapped = history;
  std::swap(swapped.array[1], swapped.array[2]);
  Set(&request, "input", swapped);
  ResponsesExecution reordered(objects);
  Q4T_CHECK(reordered.Prepare(request, Config(), Access(), 5).code ==
            "invalid_program_state");
  return true;
}
