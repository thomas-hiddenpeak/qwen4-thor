#include "q4t/server/tool_result_contracts.h"
#include "q4t/server/tool_result_schema.h"

#include <cstdlib>
#include <filesystem>
#include <memory>

#include "../src/server/object_protocol.h"
#include "q4t/server/conversation_api.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/server/schema_graph.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
Json Parse(const std::string& text) {
  Json result;
  if (!q4t::io::ParseJson(text, &result, true))
    throw std::runtime_error("fixture JSON");
  return result;
}
StateAccess Access() {
  return {"client:tool-contracts", Clock::now() + 5s, {}};
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%d %s %s: %s\n", result.http_status,
                 result.code.c_str(), result.value.GetString("param").c_str(),
                 result.message.c_str());
  return result.ok();
}
ObjectReply Validate(const Json& schema, const std::string& value) {
  return ValidateToolResultSchemas(
      Array({Object({{"schema", schema},
                     {"output", String(value)},
                     {"param", String("input[2].output")}})}),
      {"client:tool-contracts", Clock::now() + 5s, {}});
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const auto* root = std::getenv("Q4T_TEST_OUTPUT_DIR");
    if (!root) throw std::runtime_error("Missing tool fixture output");
    auto directory =
        (std::filesystem::path(root) / "tool-result-XXXXXX").string();
    if (!mkdtemp(directory.data()))
      throw std::runtime_error("Tool fixture directory");
    options.directory = directory + "/objects";
    options.restart_backoff_ms = 0;
  }
};
ChatPlanConfig Config() {
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  return config;
}
Json Request() {
  return Parse(R"({"input":"query","reasoning":{"effort":"none"},
    "tools":[{"type":"namespace","name":"project","description":"Records",
      "tools":[{"type":"function","name":"lookup","output_schema":{
        "type":"array","items":{"type":"integer","minimum":0},"minItems":1}}]}]})");
}
bool Emit(ResponsesExecution* run) {
  std::string wire;
  if (!Ok(run->Begin(&wire))) return false;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {0, "call_lookup",
                ResponsesToolModelName("project", "lookup", "function"), "{}",
                false};
  return run->Append(delta, "null", &wire) &&
         Ok(run->Finish(false, 1, {8, 0, 3, 0}, 43, &wire));
}
Json Follow(std::string value) {
  auto result = Request();
  Set(&result, "input",
      Array({Object({{"type", String("function_call_output")},
                     {"call_id", String("call_lookup")},
                     {"output", String(std::move(value))}})}));
  // A changed definition must not replace an outstanding invocation's schema.
  auto& tool = Field(Field(result, "tools").array[0], "tools").array[0];
  Set(&tool, "output_schema", Parse(R"({"type":"string"})"));
  return result;
}
}  // namespace

Q4T_TEST(tool_result_schema_json_roots_open_objects_and_exact_numbers) {
  for (const auto& [schema, value] :
       std::vector<std::pair<std::string, std::string>>{
           {"{}", "null"},
           {R"({"type":"array"})", "[1,true]"},
           {R"({"type":"object"})", R"({"extra":1})"},
           {R"({"type":"object","additionalProperties":{"type":"integer"}})",
            R"({"a":2})"},
           {R"({"type":"integer","minimum":9007199254740993})",
            "9007199254740993"},
           {R"({"anyOf":[{"type":"null"},{"type":"string"}]})", "null"},
           {R"({"type":"array","items":true})", "[1,{}]"}}) {
    Q4T_CHECK(Ok(Validate(Parse(schema), value)));
  }
  for (const auto& [schema, value] :
       std::vector<std::pair<std::string, std::string>>{
           {R"({"type":"integer","minimum":9007199254740993})",
            "9007199254740992"},
           {R"({"required":["id"]})", "{}"},
           {R"({"type":"object","additionalProperties":false})", R"({"x":1})"},
           {R"({"items":false})", "[1]"},
           {"{}", R"({"x":1,"x":2})"}}) {
    auto result = Validate(Parse(schema), value);
    Q4T_CHECK(result.http_status == 400 &&
              result.code == "invalid_tool_output" &&
              result.value.GetString("param") == "input[2].output");
  }
  return true;
}

Q4T_TEST(tool_result_schema_formats_patterns_and_definition_errors) {
  Q4T_CHECK(Ok(Validate(Parse(R"({"format":"date"})"), "\"2024-02-29\"")));
  Q4T_CHECK(
      Validate(Parse(R"({"format":"date"})"), "\"2023-02-29\"").http_status ==
      400);
  auto checks =
      Array({Object({{"schema", Parse(R"({"type":"string","pattern":"["})")},
                     {"param", String("tools[0].output_schema")}})});
  auto result =
      ValidateToolResultSchemas(checks, {"client:test", Clock::now() + 5s, {}});
#ifdef Q4T_ENABLE_XGRAMMAR
  Q4T_CHECK(result.http_status == 400 &&
            result.code == "invalid_tool_output_schema");
  Q4T_CHECK(Ok(Validate(Parse(R"({"pattern":"^rev[0-9]+$"})"), "\"rev94\"")));
  Q4T_CHECK(Validate(Parse(R"({"pattern":"^rev[0-9]+$"})"), "\"revXX\"")
                .http_status == 400);
#else
  Q4T_CHECK(result.http_status == 503 &&
            result.code == "tool_result_validation_unavailable");
#endif
  Q4T_CHECK(result.value.GetString("param") == "tools[0].output_schema");
  return true;
}

Q4T_TEST(tool_result_schema_worker_cancel_deadline_and_independent_slot) {
  auto checks =
      Array({Object({{"schema", Object()}, {"output", String("1")}})});
  Q4T_CHECK(ValidateToolResultSchemas(
                checks, {"client:test", Clock::now() + 1s, [] { return true; }})
                .http_status == 499);
  Q4T_CHECK(
      ValidateToolResultSchemas(checks, {"client:test", Clock::now() - 1s, {}})
          .http_status == 408);
  GrammarControl control;
  control.domain = IsolatedWorkerDomain::kGrammar;
  std::unique_ptr<detail::GrammarProcess> occupied;
  Q4T_CHECK(detail::GrammarProcess::Start("--tool-result-worker", control,
                                          &occupied));
  Q4T_CHECK(Ok(Validate(Object(), "true")));
  occupied.reset();
  auto counts = std::make_shared<GrammarWorkerCounters>();
  bool cancel = false;
  control.counters = counts;
  control.worker_started = [&] { cancel = true; };
  auto result = ValidateToolResultSchemas(
      checks, {"client:test", Clock::now() + 1s, [&] { return cancel; }},
      control);
  Q4T_CHECK(result.http_status == 499 && counts->started == 1 &&
            counts->active == 0 && counts->reaped == 1);
  Q4T_CHECK(Ok(Validate(Object(), "1")));
  return true;
}

Q4T_TEST(tool_result_schema_does_not_relax_generation_contract) {
  const auto schema = Parse(R"({"type":"object"})");
  OutputSchemaGraph generation, tool;
  std::string param;
  Q4T_CHECK(!generation.Init(schema, false, &param) &&
            param == "schema.additionalProperties");
  Q4T_CHECK(tool.Init(schema, false, &param, "schema",
                      OutputSchemaPurpose::kToolResult));
  Q4T_CHECK(tool.Check(Parse(R"({"open":42})")));
  return true;
}

Q4T_TEST(
    tool_result_invocation_schema_survives_restart_changed_tools_and_refs) {
  Fixture f;
  std::string response_id, item_id;
  Json call;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
    response_id = run.Id();
    const auto stored = ResponsesState(objects).Retrieve(response_id, Access());
    Q4T_CHECK(Ok(stored));
    call = stored.value.GetArray("output")->array[0];
    item_id = call.GetString("id");
  }
  ObjectStore objects(f.options);
  for (bool valid : {false, true}) {
    ResponsesExecution run(objects);
    auto request = Follow(valid ? "[1]" : "\"changed\"");
    Set(&request, "previous_response_id", String(response_id));
    const auto reply = run.Prepare(request, Config(), Access(), 44);
    Q4T_CHECK(valid ? Ok(reply) : reply.code == "invalid_tool_output");
  }
  for (bool reference : {false, true}) {
    ResponsesExecution run(objects);
    auto request = Follow("\"bypass\"");
    auto& input = Field(request, "input").array;
    input.insert(input.begin(),
                 reference ? Object({{"id", String(item_id)}}) : call);
    Q4T_CHECK(run.Prepare(request, Config(), Access(), 44).code ==
              "invalid_tool_output");
  }
  return true;
}

Q4T_TEST(tool_result_replacement_matches_public_slot_at_invocation) {
  auto request = Request();
  auto& ns = Field(request, "tools").array.front();
  auto& children = Field(ns, "tools").array;
  auto sibling = children.front();
  Set(&sibling, "name", String("other"));
  children.push_back(sibling);
  auto items = Parse(R"([
    {"id":"first","type":"function_call","name":"lookup","call_id":"a",
     "namespace":"project","arguments":"{}"},
    {"type":"additional_tools","role":"developer","tools":[
      {"type":"namespace","name":"project","description":"new",
       "tools":[{"type":"custom","name":"lookup"}]}]},
    {"id":"next","type":"function_call","name":"lookup","call_id":"b",
     "namespace":"project","arguments":"{}"},
    {"id":"other","type":"function_call","name":"other","call_id":"c",
     "namespace":"project","arguments":"{}"},
    {"type":"tool_search_output","status":"completed","tools":[
      {"type":"namespace","name":"project","description":"last","tools":[
        {"type":"function","name":"lookup","output_schema":{"type":"integer"}}
      ]}]},
    {"id":"last","type":"function_call","name":"lookup","call_id":"d",
     "namespace":"project","arguments":"{}"}
  ])");
  Json contracts;
  Q4T_CHECK(Ok(BindToolResultContracts(request, items, &contracts)));
  Q4T_CHECK(contracts.array.size() == 4);
  const auto& calls = contracts.array;
  Q4T_CHECK(calls[0].Find("schema")->GetString("type") == "array");
  Q4T_CHECK(calls[1].Find("schema")->IsNull());
  Q4T_CHECK(calls[2].Find("schema")->GetString("type") == "array");
  Q4T_CHECK(calls[3].Find("schema")->GetString("type") == "integer");
  // Even an unbound invocation must not acquire a later declaration.
  auto before = OutputJson(contracts);
  Q4T_CHECK(Ok(BindToolResultContracts(Object(), items, &contracts)));
  Q4T_CHECK(OutputJson(contracts) == before);
  return true;
}

Q4T_TEST(tool_result_custom_history_never_inherits_same_name_function) {
  auto request = Parse(R"({"tools":[
    {"type":"function","name":"lookup","output_schema":{"type":"integer"}}
  ]})");
  auto items = Parse(R"([
    {"id":"c","type":"custom_tool_call","name":"lookup","call_id":"c",
     "input":"text"},
    {"type":"custom_tool_call_output","call_id":"c","output":"raw"},
    {"id":"f","type":"function_call","name":"lookup","call_id":"f",
     "arguments":"{}"},
    {"type":"function_call_output","call_id":"f","output":"7"}
  ])");
  Json contracts;
  Q4T_CHECK(Ok(BindToolResultContracts(request, items, &contracts)));
  Q4T_CHECK(Ok(CheckToolResultContracts(request, items, contracts, Access())));
  Set(&items.array.back(), "output", String("raw"));
  auto reply = CheckToolResultContracts(request, items, contracts, Access());
  Q4T_CHECK(reply.code == "invalid_tool_output" &&
            reply.value.GetString("param") == "input[3].output");
  return true;
}

Q4T_TEST(tool_result_optional_id_preserves_owner_schema_and_frozen_inputs) {
  Fixture f;
  std::string id;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
    id = run.Id();
  }
  ObjectStore objects(f.options);
  auto request = Follow("[1]");
  Set(&request, "previous_response_id", String(id));
  Set(&request, "background", Boolean(true));
  auto& output = Field(request, "input").array[0];
  Set(&output, "call_id", Json());
  Set(&output, "name", Json());
  Set(&output, "namespace", Json());
  auto other = Access();
  other.scope = "client:other";
  ResponsesExecution foreign(objects);
  Q4T_CHECK(foreign.Prepare(request, Config(), other, 44, true).http_status ==
            404);
  ResponsesExecution next(objects);
  Q4T_CHECK(Ok(next.Prepare(request, Config(), Access(), 44, true)));
  Json inputs;
  Q4T_CHECK(Ok(next.FreezeInputs(&inputs)));
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreInputs(inputs, Config(), Access(), 45)));
  Q4T_CHECK(output.Find("call_id")->IsNull());
  Set(&output, "output", String("\"changed\""));
  ResponsesExecution invalid(objects);
  Q4T_CHECK(invalid.Prepare(request, Config(), Access(), 44, true).code ==
            "invalid_tool_output");
  Set(&output, "name", String("wrong"));
  ResponsesExecution missing(objects);
  auto reply = missing.Prepare(request, Config(), Access(), 44, true);
  Q4T_CHECK(reply.http_status == 400 &&
            reply.value.GetString("param") == "input[0].call_id");
  return true;
}

Q4T_TEST(tool_result_error_param_indexes_the_submitted_input) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
  auto request = Follow("[]");
  Set(&request, "previous_response_id", String(run.Id()));
  auto config = Config();
  config.count_input_only = true;
  auto check = [&](const char* code, const char* path) {
    ResponsesExecution execution(objects);
    auto create = execution.Prepare(request, Config(), Access(), 43);
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan plan;
    auto count = PrepareResponsesTokenCount(request, config, objects, Access(),
                                            &envelope, &plan);
    for (const auto* error : {&create, &count}) {
      Q4T_CHECK(error->http_status == 400 && error->code == code);
      Q4T_CHECK(error->value.GetString("param") == path);
    }
    return true;
  };
  auto& input = Field(request, "input").array;
  Set(&input[0], "call_id", Json());
  Q4T_CHECK(check("invalid_tool_output", "input[0].output"));
  Set(&input[0], "call_id", String("wrong"));
  Q4T_CHECK(check("invalid_request", "input[0].call_id"));
  Set(&input[0], "call_id", String("call_lookup"));
  Set(&input[0], "name", String("other"));
  Q4T_CHECK(check("invalid_request", "input[0].name"));
  Set(&input[0], "name", String("lookup"));
  input.insert(input.begin(), Parse(R"({"role":"user","content":"next"})"));
  Q4T_CHECK(check("invalid_tool_output", "input[1].output"));
  auto item = ResponsesState(objects).ResolveItems(Array({input[1]}), Access());
  Q4T_CHECK(Ok(item) && Ok(ConversationState(objects).Create(
                            Object(), item.value, Access())));
  input[1] = Object({{"id", *item.value.array[0].Find("id")}});
  Q4T_CHECK(check("invalid_tool_output", "input[1]"));
  return true;
}

Q4T_TEST(tool_result_optional_id_persists_once_in_conversation) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesState responses(objects);
  ConversationState conversations(objects);
  auto call = responses.ResolveItems(
      Parse(R"([{"type":"function_call","call_id":"c","arguments":"{}",
                 "name":"read","namespace":"project"}])"),
      Access());
  Q4T_CHECK(Ok(call));
  auto conversation = conversations.Create(Object(), call.value, Access());
  Q4T_CHECK(Ok(conversation));
  auto id = conversation.value.GetString("id");
  auto raw = Parse(R"([{"type":"function_call_output","id":"fco_one",
      "name":"read","namespace":null,"output":"value"}])");
  auto input = responses.ResolveItems(raw, Access());
  Q4T_CHECK(Ok(input));
  auto result = conversations.Append(id, input.value, {}, Access());
  Q4T_CHECK(Ok(result));
  auto saved = conversations.RetrieveItem(id, "fco_one", {}, Access());
  Q4T_CHECK(Ok(saved) && saved.value.GetString("call_id") == "c");
  auto copy = responses.ResolveItems(raw, Access());
  Q4T_CHECK(Ok(copy) && copy.value.array[0].GetString("call_id") == "c");
  Set(&raw.array[0], "output", String("changed"));
  Q4T_CHECK(!responses.ResolveItems(raw, Access()).ok());
  Set(&input.value.array[0], "id", String("fco_two"));
  auto duplicate = conversations.Append(id, input.value, {}, Access());
  Q4T_CHECK(duplicate.http_status == 400 &&
            duplicate.value.GetString("param") == "items[0].call_id");
  auto list = conversations.ListItems(id, {}, Access());
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 2);
  return true;
}

Q4T_TEST(tool_result_contract_conversation_copy_and_frozen_queue_keep_schema) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
  auto response = ResponsesState(objects).Retrieve(run.Id(), Access());
  auto call = response.value.GetArray("output")->array[0];
  auto conversation =
      ConversationState(objects).Create(Object(), Array({call}), Access());
  Q4T_CHECK(Ok(conversation));
  auto invalid = Follow("\"bad\"");
  Set(&invalid, "conversation", String(conversation.value.GetString("id")));
  ResponsesExecution rejected(objects);
  Q4T_CHECK(rejected.Prepare(invalid, Config(), Access(), 44).code ==
            "invalid_tool_output");
  auto request = Follow("[4]");
  Set(&request, "previous_response_id", String(run.Id()));
  Set(&request, "background", Boolean(true));
  ResponsesExecution next(objects);
  Q4T_CHECK(Ok(next.Prepare(request, Config(), Access(), 44, true)));
  Json inputs;
  Q4T_CHECK(Ok(next.FreezeInputs(&inputs)) &&
            inputs.GetArray("tool_contracts") &&
            inputs.GetArray("tool_contracts")->array.size() == 1);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreInputs(inputs, Config(), Access(), 45)));
  return true;
}

Q4T_TEST(tool_result_schema_content_array_and_legacy_unbound_are_independent) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
  auto request = Follow("unused");
  Set(&Field(request, "input").array[0], "output",
      Parse(R"([{"type":"input_text","text":"Not JSON"}])"));
  Set(&request, "previous_response_id", String(run.Id()));
  ResponsesExecution next(objects);
  Q4T_CHECK(Ok(next.Prepare(request, Config(), Access(), 44)));
  auto old = Request();
  auto& tool = Field(Field(old, "tools").array[0], "tools").array[0];
  std::erase_if(tool.object, [](const auto& field) {
    return field.first == "output_schema";
  });
  ResponsesExecution legacy(objects);
  Q4T_CHECK(Ok(legacy.Prepare(old, Config(), Access(), 42)) && Emit(&legacy));
  auto follow = Follow("Not JSON");
  Set(&follow, "previous_response_id", String(legacy.Id()));
  ResponsesExecution unbound(objects);
  Q4T_CHECK(Ok(unbound.Prepare(follow, Config(), Access(), 44)));
  return true;
}

namespace {
constexpr auto kConversations = "/v1/conversations";
ObjectReply PostItems(ObjectStore& objects, const std::string& path,
                      const Json& items, std::string_view key = {},
                      bool replay = false) {
  auto body = Object({{"items", items}});
  if (replay) Set(&body, "q4t_replay_only", Boolean(true));
  return HandleConversationRequest(objects, "POST", path, OutputJson(body),
                                   Access(), nullptr, nullptr, false, key);
}
Json LookupItems() {
  return Parse(R"([
    {"type":"additional_tools","role":"developer","tools":[
      {"type":"function","name":"lookup","output_schema":{"type":"integer"}}]},
    {"type":"function_call","name":"lookup","call_id":"c","arguments":"{}"},
    {"type":"function_call_output","call_id":"c","output":"7"}
  ])");
}
}  // namespace

Q4T_TEST(tool_result_conversation_rejects_batch_before_items_and_receipt) {
  Fixture f;
  ObjectStore objects(f.options);
  auto items = LookupItems();
  Set(&items.array[1], "id", String("fc_batch"));
  Set(&items.array[2], "id", String("fco_batch"));
  Set(&items.array[2], "output", String("false"));
  auto rejected = PostItems(objects, kConversations, items, "batch");
  Q4T_CHECK(rejected.http_status == 400 &&
            rejected.code == "invalid_tool_output" &&
            rejected.value.GetString("param") == "items[2].output");
  Q4T_CHECK(PostItems(objects, kConversations, items, "batch", true).code ==
            "stored_write_outcome_unknown");
  for (const auto* id : {"fc_batch", "fco_batch"})
    Q4T_CHECK(ResponsesState(objects)
                  .ResolveItems(Array({Object({{"id", String(id)}})}), Access())
                  .http_status == 404);
  Set(&items.array[2], "output", String("7"));
  auto saved = PostItems(objects, kConversations, items, "batch");
  auto replay = PostItems(objects, kConversations, items, "batch", true);
  Q4T_CHECK(Ok(saved) && Ok(replay) &&
            saved.value.GetString("id") == replay.value.GetString("id"));
  return true;
}

Q4T_TEST(tool_result_conversation_original_schema_and_referenced_errors) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Request(), Config(), Access(), 42)) && Emit(&run));
  auto response = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(response));
  auto call = response.value.GetArray("output")->array[0];
  auto created = PostItems(objects, kConversations,
                           Array({Object({{"id", *call.Find("id")}})}));
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  const auto path = "/v1/conversations/" + id + "/items";
  auto output = Follow("\"wrong\"").GetArray("input")->array[0];
  Set(&output, "id", String("fco_fragment"));
  // Storing an isolated fragment is legal. Its reference in this conversation
  // must honor the actual invocation without exposing private result fields.
  Q4T_CHECK(Ok(PostItems(objects, kConversations, Array({output}))));
  auto ref = Object({{"id", String("fco_fragment")}});
  for (const auto& type : {Json(), String("item_reference")}) {
    Set(&ref, "type", type);
    auto reply = PostItems(objects, path, Array({ref}));
    Q4T_CHECK(reply.code == "invalid_tool_output" &&
              reply.value.GetString("param") == "items[0]");
  }
  Set(&output, "call_id", Json());
  Set(&output, "id", String("fco_valid"));
  auto reply = PostItems(objects, path, Array({output}), "correct");
  Q4T_CHECK(reply.code == "invalid_tool_output" &&
            reply.value.GetString("param") == "items[0].output");
  Set(&output, "output", String("[792]"));
  Q4T_CHECK(Ok(PostItems(objects, path, Array({output}), "correct")));
  Q4T_CHECK(Ok(PostItems(objects, path, Array({output}), "correct", true)));
  auto list = ConversationState(objects).ListItems(id, {}, Access());
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 2);
  auto request = Request();
  Set(&request, "conversation", String(id));
  ResponsesExecution next(objects);
  Q4T_CHECK(Ok(next.Prepare(request, Config(), Access(), 44, true)));
  return true;
}

Q4T_TEST(tool_result_conversation_discovery_and_invocation_identity) {
  Fixture f;
  ObjectStore objects(f.options);
  auto items = LookupItems();
  for (auto [key, value] : std::vector<std::pair<std::string, Json>>{
           {"name", String("other")},
           {"namespace", String("other")},
           {"caller", Parse(R"({"type":"program","caller_id":"p"})")},
           {"type", String("custom_tool_call_output")}}) {
    auto copy = items;
    Set(&copy.array.back(), key, value);
    auto reply = PostItems(objects, kConversations, copy);
    Q4T_CHECK(reply.http_status == 400 && reply.code == "invalid_request" &&
              reply.value.GetString("param") ==
                  "items[2]." + (key == "type" ? "call_id" : key));
  }
  for (auto index : {1, 2}) {
    auto copy = items;
    copy.array.insert(copy.array.begin() + 2, items.array[index]);
    auto reply = PostItems(objects, kConversations, copy);
    Q4T_CHECK(reply.code == "invalid_request" &&
              reply.value.GetString("param") == "items[3].call_id");
  }
  auto declaration = items.array.front();
  auto& tool = Field(declaration, "tools").array[0];
  Set(&tool, "output_schema", Parse(R"({"type":"broken"})"));
  auto invalid = PostItems(objects, kConversations, Array({declaration}));
  Q4T_CHECK(invalid.code == "invalid_tool_output_schema" &&
            invalid.value.GetString("param") ==
                "items[0].tools[0].output_schema.type");
  Set(&tool, "output_schema", Parse(R"({"type":"string"})"));
  auto search = Parse(R"({"type":"tool_search_output","call_id":"search",
    "execution":"client","status":"completed"})");
  Set(&search, "tools", *items.array[0].Find("tools"));
  auto saved = PostItems(objects, kConversations,
                         Array({search, items.array[1], declaration}));
  Q4T_CHECK(Ok(saved));
  auto path = "/v1/conversations/" + saved.value.GetString("id") + "/items";
  auto output = items.array[2];
  Set(&output, "output", String("\"new\""));
  Q4T_CHECK(PostItems(objects, path, Array({output})).code ==
            "invalid_tool_output");
  Q4T_CHECK(Ok(PostItems(objects, path, Array({items.array[2]}))));
  Q4T_CHECK(PostItems(objects, path, Array({items.array[2]})).code ==
            "invalid_request");
  return true;
}

Q4T_TEST(tool_result_replaced_declaration_still_checked_before_storage) {
  Fixture f;
  ObjectStore objects(f.options);
  auto items = Parse(R"([
    {"type":"additional_tools","role":"developer","tools":[
      {"type":"function","name":"read","output_schema":{"type":"bad"}},
      {"type":"custom","name":"read"}]}
  ])");
  auto reply = PostItems(objects, kConversations, items);
  Q4T_CHECK(reply.http_status == 400 &&
            reply.code == "invalid_tool_output_schema" &&
            reply.value.GetString("param").starts_with(
                "items[0].tools[0].output_schema"));
  return true;
}

Q4T_TEST(tool_result_conversation_validator_failure_is_local) {
  Fixture f;
  ObjectStore objects(f.options);
  auto items = LookupItems();
  auto saved = PostItems(objects, kConversations,
                         Array({items.array[0], items.array[1]}));
  Q4T_CHECK(Ok(saved));
  auto path = "/v1/conversations/" + saved.value.GetString("id") + "/items";
  GrammarControl control;
  control.domain = IsolatedWorkerDomain::kToolResults;
  std::unique_ptr<detail::GrammarProcess> occupied;
  Q4T_CHECK(detail::GrammarProcess::Start("--tool-result-worker", control,
                                          &occupied));
  auto reply = PostItems(objects, path, Array({items.array[2]}));
  Q4T_CHECK(reply.http_status == 503 &&
            reply.code.starts_with("tool_result_validation_"));
  Q4T_CHECK(Ok(PostItems(objects, kConversations,
                         Parse(R"([{"role":"user","content":"ok"}])"))));
  auto output = items.array[2];
  Set(&output, "output", Parse(R"([{"type":"input_text","text":"no JSON"}])"));
  Q4T_CHECK(Ok(PostItems(objects, path, Array({output}))));
  occupied.reset();
  Q4T_CHECK(Ok(PostItems(objects, kConversations, items)));
  return true;
}
