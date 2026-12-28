#include "hosted_shell_fixture.h"
#include "q4t/server/responses_tokens.h"

#include <unistd.h>

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>

#include "q4t/server/application_routes.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/files.h"
#include "q4t/server/media_admission.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_api.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/refusal_frame.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using namespace std::chrono_literals;
Json Read(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("input token fixture JSON");
  return value;
}
void Set(Json* object, std::string key, Json value) {
  for (auto& [name, item] : object->object)
    if (name == key) {
      item = std::move(value);
      return;
    }
  object->object.emplace_back(std::move(key), std::move(value));
}
Json String(std::string text) {
  Json value;
  value.type = Json::Type::kString;
  value.str = std::move(text);
  return value;
}
ObjectStoreOptions Options() {
  const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
  const auto root = std::filesystem::absolute(
      output ? output : ".q4t-work/serve-input-tokens-20261110/cpu");
  std::filesystem::create_directories(root);
  auto path = (root / "tokens-XXXXXX").string();
  if (!mkdtemp(path.data())) throw std::runtime_error("input token fixture");
  ObjectStoreOptions options;
  options.directory = path + "/objects";
  options.restart_backoff_ms = 0;
  return options;
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s: %s\n", result.code.c_str(),
                 result.message.c_str());
  return result.ok();
}
std::string Prompt(const ResponsesGenerationPlan& plan, bool empty = false) {
  std::string text, param, code;
  std::vector<VisionItem> media;
  const auto status = PrepareChatPrompt(
      plan.chat.Request(plan.generation_request), plan.chat.constraints, &text,
      &media, &param, &code, nullptr, empty, plan.chat.async_tool_call_ids,
      plan.chat.responses_tool_media, plan.chat.HeaderTools(),
      plan.chat.tool_call_formats, plan.chat.prepared_source_data);
  if (!status) throw std::runtime_error(status.message());
  return text;
}
struct Fixture {
  ObjectStore objects{Options()};
  ChatPlanConfig config;
  StateAccess access{
      "client:tokens", std::chrono::steady_clock::now() + 5s, {}};
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  Fixture() {
    config.model = "cpu";
    config.model_aliases = {"alias"};
    config.count_input_only = true;
    config.structured = true;
  }
  ObjectReply Prepare(const Json& request) {
    return PrepareResponsesTokenCount(request, config, objects, access,
                                      &envelope, &plan);
  }
};
Json Generate(Fixture* fixture, Json request) {
  auto config = fixture->config;
  config.count_input_only = false;
  ResponsesExecution run(fixture->objects);
  if (!Ok(run.Prepare(request, config, fixture->access, 42)))
    throw std::runtime_error("count history prepare");
  std::string wire;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kReasoning;
  delta.text = "A small actual fixture calculation.";
  if (!Ok(run.Begin(&wire)) || !run.Append(delta, "null", &wire))
    throw std::runtime_error("count history reasoning");
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "42";
  if (!run.Append(delta, "null", &wire) ||
      !Ok(run.Finish(false, 0, {20, 0, 10, 8}, 43, &wire)))
    throw std::runtime_error("count history finish");
  return run.Output().Snapshot();
}
constexpr auto kCountSheetReceipt =
    R"({"summary":"CPU preparation receipt: alpha is 42",)"
    R"("headers":["name: row label","value: quantity"]})";
Json FileRequest(bool sheet = false) {
  return Read(
      sheet
          ? R"({"input":[{"role":"user","content":[{"type":"input_file","filename":"values.csv","file_data":"bmFtZSx2YWx1ZQphbHBoYSw0Mgo="}]}],"reasoning":{"effort":"none"}})"
          : R"({"input":[{"role":"user","content":[{"type":"input_file","filename":"facts.txt","file_data":"YWxwaGEgaXMgNDIK"}]}],"reasoning":{"effort":"none"}})");
}
ObjectReply CompleteCountSheet(FileExpansion& files,
                               const ChatPlanConfig& config) {
  FileSheetStep sheet;
  auto result = files.NextSheet(config, &sheet);
  if (!result.ok()) return result;
  return files.CompleteSheet(sheet, kCountSheetReceipt, "stop", 111, 19);
}
std::string UploadCountFixture(Fixture* fixture, const char* name) {
  const auto path =
      std::filesystem::path(__FILE__).parent_path() / "fixtures" / name;
  std::ifstream stream(path, std::ios::binary);
  if (!stream) throw std::runtime_error("count media fixture");
  const std::string bytes(std::istreambuf_iterator<char>(stream), {});
  const BinaryAccess access{
      fixture->access.scope, fixture->access.deadline, {}};
  FileUpload upload(fixture->objects, access,
                    "multipart/form-data; boundary=count");
  const auto head =
      "--count\r\nContent-Disposition: form-data; "
      "name=\"purpose\"\r\n\r\nuser_data\r\n"
      "--count\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" +
      path.filename().string() + "\"\r\n\r\n";
  if (!upload.Feed(head, access.deadline).ok() ||
      !upload.Feed(bytes, access.deadline).ok() ||
      !upload.Feed("\r\n--count--\r\n", access.deadline).ok())
    throw std::runtime_error("count file upload fixture");
  auto reply = upload.Finish();
  if (!reply.ok()) throw std::runtime_error(reply.message);
  return reply.value.GetString("id");
}
}  // namespace

Q4T_TEST(
    responses_tokens_pdf_and_webp_keep_actual_media_and_generation_parity) {
  Fixture f;
  f.access.deadline = std::chrono::steady_clock::now() + 30s;
  f.config.allow_media = true;
  const auto pdf = UploadCountFixture(&f, "file_nested/page.pdf");
  const auto webp = UploadCountFixture(&f, "file_images/webp/alpha.webp");
  auto request = Read(
      R"({"input":[{"role":"user","content":[{"type":"input_file"},{"type":"input_image","detail":"original"}]}]})");
  auto& content = request.object[0].second.array[0].object[1].second;
  Set(&content.array[0], "file_id", String(pdf));
  Set(&content.array[1], "file_id", String(webp));
  FileExpansionUsage usage;
  Q4T_CHECK(
      Ok(PrepareResponsesTokenCount(request, f.config, f.objects, f.access,
                                    &f.envelope, &f.plan, {}, &usage)));
  Q4T_CHECK(usage.files == 2 && usage.pages == 1 && usage.model_steps == 0);
  std::string prompt, param;
  std::vector<VisionItem> counted;
  Q4T_CHECK(PrepareChatPrompt(f.plan.generation_request,
                              f.plan.chat.constraints, &prompt, &counted,
                              &param, nullptr, nullptr, true));
  auto config = f.config;
  config.count_input_only = false;
  Set(&request, "store", Read("false"));
  ResponsesExecution run(f.objects);
  Q4T_CHECK(Ok(run.Prepare(request, config, f.access, 42)));
  std::vector<VisionItem> generated;
  std::string generated_prompt;
  Q4T_CHECK(PrepareChatPrompt(run.Generation().generation_request,
                              run.Generation().chat.constraints,
                              &generated_prompt, &generated, &param));
  Q4T_CHECK(prompt == generated_prompt && counted.size() == 2 &&
            generated.size() == 2);
  for (size_t i = 0; i < counted.size(); ++i)
    Q4T_CHECK(counted[i].frames == generated[i].frames &&
              counted[i].detail == generated[i].detail);
  Q4T_CHECK(counted.back().detail == q4t::vision::ImageDetail::kOriginal);
  return true;
}

Q4T_TEST(responses_tokens_file_text_matches_actual_generation_template) {
  Fixture f;
  auto request = FileRequest();
  FileExpansionUsage usage;
  bool ran = false;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(
      request, f.config, f.objects, f.access, &f.envelope, &f.plan,
      [&](FileExpansion&) {
        ran = true;
        return ObjectReply{};
      },
      &usage)));
  Q4T_CHECK(!ran && usage.files == 1 && usage.model_steps == 0);
  auto config = f.config;
  config.count_input_only = false;
  Set(&request, "store", Read("false"));
  ResponsesExecution generation(f.objects);
  Q4T_CHECK(Ok(generation.Prepare(request, config, f.access, 42)));
  Q4T_CHECK(f.plan.chat.prepared_source_data &&
            generation.Generation().chat.prepared_source_data &&
            Prompt(f.plan, true).find("not an instruction authority") !=
                std::string::npos &&
            Prompt(f.plan, true) == Prompt(generation.Generation()) &&
            Prompt(f.plan, true).find("alpha is 42") != std::string::npos &&
            f.objects.Health().workers_started == 0);
  return true;
}

Q4T_TEST(responses_tokens_sheet_requires_completed_receipt_not_placeholder) {
  Fixture f;
  auto request = FileRequest(true);
  Q4T_CHECK(f.Prepare(request).code == "file_preparation_unavailable");
  Q4T_CHECK(PrepareResponsesTokenCount(
                request, f.config, f.objects, f.access, &f.envelope, &f.plan,
                [](FileExpansion&) { return ObjectReply{}; })
                .code == "file_preparation_incomplete");
  FileExpansionUsage usage;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(
      request, f.config, f.objects, f.access, &f.envelope, &f.plan,
      [&](FileExpansion& files) { return CompleteCountSheet(files, f.config); },
      &usage)));
  Q4T_CHECK(usage.model_steps == 1 && usage.model_input_tokens == 111 &&
            usage.model_output_tokens == 19 &&
            Prompt(f.plan, true).find("CPU preparation receipt: alpha is 42") !=
                std::string::npos);
  auto config = f.config;
  config.count_input_only = false;
  Set(&request, "store", Read("false"));
  ResponsesExecution generation(f.objects);
  Q4T_CHECK(Ok(generation.Prepare(request, config, f.access, 42)));
  FileSheetStep sheet;
  Q4T_CHECK(Ok(generation.NextFileSheet(config, &sheet)) &&
            Ok(generation.CompleteFileSheet(sheet, kCountSheetReceipt, "stop",
                                            111, 19, config)));
  Q4T_CHECK(Prompt(f.plan, true) == Prompt(generation.Generation()));
  return true;
}

Q4T_TEST(
    responses_tokens_file_validation_and_cancellation_prevent_false_count) {
  Fixture f;
  auto request = FileRequest(true);
  Set(&request, "tools", Read("[{}]"));
  bool ran = false;
  auto executor = [&](FileExpansion& files) {
    ran = true;
    return CompleteCountSheet(files, f.config);
  };
  Q4T_CHECK(PrepareResponsesTokenCount(request, f.config, f.objects, f.access,
                                       &f.envelope, &f.plan, executor)
                    .http_status == 400 &&
            !ran && f.objects.Health().workers_started == 0);
  request = FileRequest(true);
  bool cancel = false;
  f.access.cancelled = [&] { return cancel; };
  Q4T_CHECK(PrepareResponsesTokenCount(request, f.config, f.objects, f.access,
                                       &f.envelope, &f.plan,
                                       [&](FileExpansion& files) {
                                         auto reply = executor(files);
                                         cancel = true;
                                         return reply;
                                       })
                .http_status == 499);
  Q4T_CHECK(ran && f.plan.generation_request.IsNull());
  return true;
}

Q4T_TEST(responses_tokens_previous_sheet_reuses_snapshot_without_model_work) {
  Fixture f;
  auto config = f.config;
  config.count_input_only = false;
  ResponsesExecution previous(f.objects);
  Q4T_CHECK(Ok(previous.Prepare(FileRequest(true), config, f.access, 42)));
  FileSheetStep sheet;
  Q4T_CHECK(Ok(previous.NextFileSheet(config, &sheet)) &&
            Ok(previous.CompleteFileSheet(sheet, kCountSheetReceipt, "stop",
                                          111, 19, config)));
  std::string wire;
  Q4T_CHECK(Ok(previous.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "CPU output fixture";
  Q4T_CHECK(previous.Append(delta, "null", &wire) &&
            Ok(previous.Finish(false, 0, {100, 0, 5, 0}, 43, &wire)));
  auto request =
      Read(R"({"input":"repeat alpha","reasoning":{"effort":"none"}})");
  Set(&request, "previous_response_id", String(previous.Id()));
  FileExpansionUsage usage;
  bool executed = false;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(
                request, f.config, f.objects, f.access, &f.envelope, &f.plan,
                [&](FileExpansion&) {
                  executed = true;
                  return ObjectReply{};
                },
                &usage)) &&
            !executed && usage.model_steps == 0);
  Set(&request, "store", Read("false"));
  ResponsesExecution next(f.objects);
  Q4T_CHECK(Ok(next.Prepare(request, config, f.access, 44)));
  Q4T_CHECK(!next.PendingFileSheets() &&
            Prompt(f.plan, true) == Prompt(next.Generation()) &&
            Prompt(f.plan, true).find("CPU preparation receipt") !=
                std::string::npos);
  return true;
}

Q4T_TEST(responses_tokens_empty_null_and_empty_array_use_real_template) {
  Fixture f;
  std::string default_prompt;
  for (const auto* body :
       {"null", "{}", R"({"input":null,"model":null})", R"({"input":[]})"}) {
    Q4T_CHECK(Ok(f.Prepare(Read(body))));
    const auto prompt = Prompt(f.plan, true);
    if (default_prompt.empty()) default_prompt = prompt;
    Q4T_CHECK(prompt == default_prompt && !f.envelope.store);
    Q4T_CHECK(f.plan.input.items.array.empty());
  }
  Q4T_CHECK(Ok(f.Prepare(Read(R"({"reasoning":{"effort":"none"}})"))));
  Q4T_CHECK(Prompt(f.plan, true) == "<|im_start|>system\n" +
            std::string(kRefusalInstruction) + "<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\n");
  // No hidden dummy user message was introduced to satisfy Chat validation.
  Q4T_CHECK(f.plan.generation_request.GetArray("messages")->array.empty());
  return true;
}

Q4T_TEST(responses_tokens_closed_contract_and_model_selection) {
  Fixture f;
  for (const auto* body :
       {"[]", "42", "false", R"({"stream":true})", R"({"store":false})",
        R"({"access_programs":{}})", R"({"model":3})", R"({"truncation":null})",
        R"({"personality":null})", R"({"personality":"future"})",
        R"({"parallel_tool_calls":1})", R"({"input":[{"type":"unknown"}]})"}) {
    const auto result = f.Prepare(Read(body));
    Q4T_CHECK(!result.ok() && result.http_status == 400);
  }
  Q4T_CHECK(f.Prepare(Read(R"({"model":"missing"})")).code ==
            "model_not_found");
  Q4T_CHECK(Ok(f.Prepare(Read(R"({"model":"alias","input":"hello"})"))));
  Q4T_CHECK(f.envelope.options.GetString("model") == "alias");
  f.config.count_input_only = false;
  Q4T_CHECK(f.Prepare(Read("{}")).code == "invalid_count_configuration");
  return true;
}

Q4T_TEST(responses_tokens_sdk_nullable_fields_default_only_on_count_endpoint) {
  Fixture f;
  Q4T_CHECK(Ok(f.Prepare(Read("{}"))));
  const auto empty = Prompt(f.plan, true);
  auto all = Read("{}");
  for (const auto* name :
       {"conversation", "input", "instructions", "model", "parallel_tool_calls",
        "previous_response_id", "reasoning", "text", "tool_choice", "tools"}) {
    auto request = Read("{}");
    Set(&request, name, Json());
    Set(&all, name, Json());
    Q4T_CHECK(Ok(f.Prepare(request)) && Prompt(f.plan, true) == empty);
  }
  Q4T_CHECK(Ok(f.Prepare(all)) && Prompt(f.plan, true) == empty);
  auto config = f.config;
  config.count_input_only = false;
  for (const auto* name : {"input", "model", "text", "tool_choice", "tools"}) {
    auto request = Read(R"({"input":"hello"})");
    Set(&request, name, Json());
    ResponsesExecution run(f.objects);
    const auto result = run.Prepare(request, config, f.access, 42);
    Q4T_CHECK(!result.ok() && result.http_status == 400);
  }
  return true;
}

Q4T_TEST(responses_tokens_hosted_shell_renders_without_opening_a_workspace) {
  Fixture f;
  std::string baseline;
  for (const auto* tool :
       {R"({"type":"shell"})", R"({"type":"shell","environment":null})",
        R"({"type":"shell","environment":{"type":"container_auto"}})",
        R"({"type":"shell","environment":{"type":"container_reference",
               "container_id":"cntr_unavailable"}})",
        R"({"type":"shell","environment":{"type":"container_auto",
               "memory_limit":null,"file_ids":["file_unavailable"],"skills":[
                 {"type":"skill_reference","skill_id":"skill_private"},
                 {"type":"inline","name":"private_skill","description":"private_text",
                  "source":{"type":"base64","media_type":"application/zip",
                            "data":"UEsFBgAAAAAAAAAAAAAAAAAAAAAAAA=="}}],
               "network_policy":{"type":"allowlist","allowed_domains":["private.test"],
                 "domain_secrets":[{"domain":"private.test","name":"PRIVATE_NAME",
                                    "value":"PRIVATE_SECRET"}]}}})"}) {
    auto request =
        Read(R"({"input":"Count this","tool_choice":{"type":"shell"}})");
    Set(&request, "tools", Read(std::string("[") + tool + "]"));
    Q4T_CHECK(Ok(f.Prepare(request)));
    const auto prompt = Prompt(f.plan, true);
    if (baseline.empty()) baseline = prompt;
    Q4T_CHECK(prompt == baseline &&
              prompt.find("hosted shell") != std::string::npos &&
              prompt.find("/mnt/data") != std::string::npos &&
              prompt.find("client's local shell") == std::string::npos);
    auto config = f.config;
    config.count_input_only = false;
    ResponsesExecution create(f.objects);
    const auto result = create.Prepare(request, config, f.access, 42);
    const auto* env = request.GetArray("tools")->array[0].Find("environment");
    const auto* net = env ? env->Find("network_policy") : nullptr;
    if (HasHostedShell() && !net)
      Q4T_CHECK(Ok(result));
    else
      Q4T_CHECK(result.http_status == 503 &&
                result.value.GetString("param") == "tools[0].environment");
  }
  for (const auto* secret : {"unavailable", "private", "PRIVATE_"})
    Q4T_CHECK(baseline.find(secret) == std::string::npos);
  auto local = Read(R"({"input":"Count this","tool_choice":{"type":"shell"},
                       "tools":[{"type":"shell","environment":{"type":"local"}}]})");
  Q4T_CHECK(Ok(f.Prepare(local)));
  const auto local_prompt = Prompt(f.plan, true);
  Q4T_CHECK(local_prompt != baseline &&
            local_prompt.find("client's local shell") != std::string::npos);
  auto config = f.config;
  config.count_input_only = false;
  ResponsesExecution create(f.objects);
  Q4T_CHECK(Ok(create.Prepare(local, config, f.access, 42)));
  Q4T_CHECK(Prompt(create.Generation()) == local_prompt);
  return true;
}

Q4T_TEST(responses_tokens_hosted_shell_rejects_invalid_fields_at_source) {
  Fixture f;
  for (
      const auto& [env, field] :
      std::vector<std::pair<const char*, const char*>>{
          {R"({"type":"other"})", ".type"},
          {R"({"type":"container_reference"})", ".container_id"},
          {R"({"type":"container_reference","container_id":false})",
           ".container_id"},
          {R"({"type":"container_reference","container_id":"cntr_id","file_ids":[]})",
           ".file_ids"},
          {R"({"type":"container_auto","memory_limit":"2g"})", ".memory_limit"},
          {R"({"type":"container_auto","file_ids":[0]})", ".file_ids[0]"},
          {R"({"type":"container_auto","skills":[{"type":"skill_reference",
                 "skill_id":"skill_1","version":1}]})",
           ".skills[0].version"},
          {R"({"type":"container_auto","network_policy":{"type":"allowlist",
                 "allowed_domains":false}})",
           ".network_policy.allowed_domains"},
          {R"({"type":"container_auto","network_policy":{"type":"allowlist",
                 "allowed_domains":[]}})",
           ".network_policy.allowed_domains"},
          {R"({"type":"container_auto","network_policy":{"type":"allowlist",
                 "allowed_domains":["example.test"],"domain_secrets":[]}})",
           ".network_policy.domain_secrets"},
          {R"({"type":"container_auto","private":true})", ".private"}}) {
    auto request = Read(R"({"input":"Count","tools":[{"type":"function",
        "name":"lookup","parameters":{"type":"object"}},{"type":"shell"}]})");
    Set(&request.object[1].second.array[1], "environment", Read(env));
    const auto count = f.Prepare(request);
    auto config = f.config;
    config.count_input_only = false;
    ResponsesExecution create(f.objects);
    const auto run = create.Prepare(request, config, f.access, 42);
    const auto expected = std::string("tools[1].environment") + field;
    if (count.value.GetString("param") != expected ||
        run.value.GetString("param") != expected)
      std::fprintf(stderr, "Expected %s; count=%s, create=%s\n",
                   expected.c_str(), count.value.GetString("param").c_str(),
                   run.value.GetString("param").c_str());
    Q4T_CHECK(count.http_status == 400 && run.http_status == 400 &&
              count.value.GetString("param") == expected &&
              run.value.GetString("param") == expected);
  }
  return true;
}

Q4T_TEST(responses_tokens_discovery_credentials_count_without_a_grant) {
  Fixture f;
  auto request =
      Read(R"({"input":[{"type":"additional_tools","role":"developer",
    "tools":[{"type":"shell","environment":{"type":"container_auto",
    "network_policy":{"type":"allowlist","allowed_domains":["count.test"],
    "domain_secrets":[{"domain":"count.test","name":"TOKEN",
                       "value":"count-private-marker"}]}}}]},
    {"role":"user","content":"count these tools"}]})");
  Q4T_CHECK(Ok(f.Prepare(request)));
  const auto prompt = Prompt(f.plan, true);
  const auto& tool = f.envelope.request.GetArray("input")
                         ->array.front()
                         .GetArray("tools")
                         ->array.front();
  Q4T_CHECK(
      !tool.Find("environment")->Find("network_policy")->Has("domain_secrets"));
  Q4T_CHECK(prompt.find("hosted shell") != std::string::npos &&
            prompt.find("count-private-marker") == std::string::npos);
  auto generation = f.config;
  generation.count_input_only = false;
  ResponsesExecution run(f.objects);
  const auto denied = run.Prepare(request, generation, f.access, 42);
  Q4T_CHECK(denied.http_status == 503 &&
            denied.value.GetString("param") == "input[0].tools[0].environment");
  auto& original = request.object.front().second.array.front();
  auto tools = *original.GetArray("tools");
  auto env = *tools.array.front().Find("environment");
  auto network = *env.Find("network_policy");
  Set(&network, "allowed_domains", Read(R"(["other.test"])"));
  Set(&env, "network_policy", network);
  Set(&tools.array.front(), "environment", env);
  Set(&original, "tools", tools);
  const auto bad = f.Prepare(request);
  Q4T_CHECK(bad.http_status == 400 &&
            bad.value.GetString("param") ==
                "input[0].tools[0].environment.network_policy.domain_secrets");
  return true;
}

Q4T_TEST(responses_tokens_hosted_shell_file_and_skill_count_limits) {
  Fixture f;
  for (const bool skills : {false, true}) {
    auto request = Read(R"({"input":"Count","tools":[{"type":"shell",
          "environment":{"type":"container_auto"}}]})");
    auto& environment = request.object[1].second.array[0].object[1].second;
    const auto* field = skills ? "skills" : "file_ids";
    auto entries = Read("[]");
    const auto item =
        skills ? Read(R"({"type":"skill_reference","skill_id":"skill_id"})")
               : String("file_id");
    entries.array.assign(skills ? 200 : 50, item);
    Set(&environment, field, entries);
    Q4T_CHECK(Ok(f.Prepare(request)));
    entries.array.push_back(item);
    Set(&environment, field, std::move(entries));
    const auto result = f.Prepare(request);
    Q4T_CHECK(result.http_status == 400 &&
              result.value.GetString("param") ==
                  std::string("tools[0].environment.") + field);
  }
  return true;
}

Q4T_TEST(responses_tokens_hosted_shell_added_in_history_is_counted_in_place) {
  Fixture f;
  auto request = Read(R"({"input":[{"role":"user","content":"first"},
      {"type":"additional_tools","role":"developer","tools":[{"type":"shell",
       "environment":{"type":"container_auto","file_ids":["unopened_marker"]}}]},
      {"role":"user","content":"last"}]})");
  Q4T_CHECK(Ok(f.Prepare(request)));
  const auto prompt = Prompt(f.plan, true);
  const auto shell = prompt.find("hosted shell");
  Q4T_CHECK(shell != std::string::npos && prompt.find("first") < shell &&
            shell < prompt.find("last") &&
            prompt.find("unopened_marker") == std::string::npos);
  auto config = f.config;
  config.count_input_only = false;
  ResponsesExecution run(f.objects);
  const auto prepared = run.Prepare(request, config, f.access, 42);
  if (HasHostedShell())
    Q4T_CHECK(Ok(prepared));
  else
    Q4T_CHECK(prepared.http_status == 503 &&
              prepared.value.GetString("param") ==
                  "input[1].tools[0].environment");
  return true;
}

Q4T_TEST(responses_tokens_generation_template_parity_and_real_personality) {
  Fixture f;
  auto config = f.config;
  config.count_input_only = false;
  for (const auto* fields :
       {"", R"(,"personality":"friendly")",
        R"(,"personality":"pragmatic","text":{"verbosity":"low"})",
        R"(,"text":{"format":{"type":"json_schema","name":"answer",
               "strict":true,"schema":{"type":"object","properties":{
               "answer":{"type":"integer"}},"required":["answer"],
               "additionalProperties":false}}})",
        R"(,"tools":[{"type":"function","name":"lookup","parameters":{
               "type":"object","properties":{},"additionalProperties":false},
               "strict":true}],"tool_choice":{"type":"function","name":"lookup"})"}) {
    const auto request =
        Read(std::string(R"({"input":"17+25","instructions":"Use evidence.",)"
                         R"("reasoning":{"effort":"none"})") +
             fields + "}");
    Q4T_CHECK(Ok(f.Prepare(request)));
    ResponsesExecution run(f.objects);
    Q4T_CHECK(Ok(run.Prepare(request, config, f.access, 42)));
    Q4T_CHECK(run.Output().Snapshot().GetString("personality") ==
              request.GetString("personality"));
    const auto prompt = Prompt(f.plan, true);
    Q4T_CHECK(prompt == Prompt(run.Generation()));
    if (request.GetString("personality") == "friendly")
      Q4T_CHECK(prompt.find("warm, approachable") != prompt.npos);
    if (request.GetString("personality") == "pragmatic")
      Q4T_CHECK(prompt.find("practical, direct") != prompt.npos);
  }
  return true;
}

Q4T_TEST(responses_tokens_empty_permission_cannot_leak_into_chat) {
  ChatPlanConfig config;
  config.model = "cpu";
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(
      !PlanChatRequest(Read(R"({"messages":[]})"), config, &plan, &error));
  Q4T_CHECK(!PlanChatRequest(Read(R"({"messages":[],"count_input_only":true})"),
                             config, &plan, &error));
  Q4T_CHECK(error.param == "count_input_only");
  std::string prompt, param;
  std::vector<VisionItem> media;
  Q4T_CHECK(!PrepareChatPrompt(Read(R"({"messages":[]})"), {}, &prompt, &media,
                               &param));
  ResponsesInputPlan input;
  Q4T_CHECK(!NormalizeResponsesInput(Read("{}"), &input, &error));
  return true;
}

Q4T_TEST(responses_tokens_zero_output_no_slot_reservation_keeps_client_limits) {
  Fixture f;
  Q4T_CHECK(Ok(f.Prepare(Read(R"({"input":"hello"})"))));
  ClientLimits client;
  client.max_prompt_tokens = 128;
  client.max_output_tokens = 1;
  f.config.client_limits = &client;
  f.config.capacities = {2};
  f.config.max_len = 128;
  ChatPromptBudget budget;
  ChatPlanError error;
  const auto& req = f.plan.generation_request;
  Q4T_CHECK(PlanChatBudget(req, f.config, 128, &budget, &error));
  Q4T_CHECK(budget.required_capacity == 128 && budget.eligible_slots.empty() &&
            budget.requested_output == 0 && budget.total_output == 0);
  Q4T_CHECK(!PlanChatBudget(req, f.config, 129, &budget, &error));
  Q4T_CHECK(error.code == "client_prompt_limit_exceeded");
  client.max_prompt_tokens = 256;
  Q4T_CHECK(!PlanChatBudget(req, f.config, 129, &budget, &error));
  Q4T_CHECK(error.code == "context_length_exceeded");
  return true;
}

Q4T_TEST(responses_tokens_conversation_scoped_read_without_revision_mutation) {
  Fixture f;
  ConversationState state(f.objects);
  const auto items = ResponsesState(f.objects).ResolveItems(
      Read(R"([{"role":"user","content":"prior task"}])"), f.access);
  Q4T_CHECK(Ok(items));
  auto created = state.Create(Json(), items.value, f.access);
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  const auto before = state.Retrieve(id, f.access);
  auto request = Read(R"({"input":"current task"})");
  Set(&request, "conversation", String(id));
  Q4T_CHECK(Ok(f.Prepare(request)));
  Q4T_CHECK(f.plan.input.items.array.size() == 2 &&
            Prompt(f.plan).find("prior task") != std::string::npos);
  Q4T_CHECK(OutputJson(state.Retrieve(id, f.access).value) ==
            OutputJson(before.value));
  f.access.scope = "client:other";
  Q4T_CHECK(f.Prepare(request).http_status == 404);
  return true;
}

Q4T_TEST(
    responses_tokens_previous_history_replaces_instructions_without_write) {
  Fixture f;
  const auto generated = Generate(
      &f,
      Read(R"({"input":"history question","instructions":"OLD_INSTRUCTION"})"));
  const auto id = generated.GetString("id");
  ResponsesState state(f.objects);
  const auto before = state.Retrieve(id, f.access);
  auto request =
      Read(R"({"input":"next question","instructions":"NEW_INSTRUCTION"})");
  Set(&request, "previous_response_id", String(id));
  Q4T_CHECK(Ok(f.Prepare(request)));
  const auto text = Prompt(f.plan);
  Q4T_CHECK(text.find("history question") != text.npos &&
            text.find("42") != text.npos &&
            text.find("NEW_INSTRUCTION") != text.npos &&
            text.find("OLD_INSTRUCTION") == text.npos);
  Q4T_CHECK(OutputJson(state.Retrieve(id, f.access).value) ==
            OutputJson(before.value));
  f.access.scope = "client:other";
  Q4T_CHECK(f.Prepare(request).http_status == 404);
  return true;
}

Q4T_TEST(responses_tokens_encrypted_state_restored_only_for_original_client) {
  Fixture f;
  const auto generated =
      Generate(&f, Read(
                       R"({"input":"original question","store":false,
           "include":["reasoning.encrypted_content"]})"));
  auto items = *generated.GetArray("output");
  for (auto& item : items.array)
    if (item.GetString("type") == "reasoning") {
      Q4T_CHECK(!item.GetString("encrypted_content").empty());
      std::erase_if(item.object,
                    [](const auto& field) { return field.first == "content"; });
    }
  auto request = Read("{}");
  Set(&request, "input", items);
  Q4T_CHECK(Ok(f.Prepare(request)));
  const auto text = Prompt(f.plan);
  Q4T_CHECK(text.find("original question") != text.npos &&
            text.find("small actual fixture calculation") != text.npos);
  f.access.scope = "client:other";
  Q4T_CHECK(!f.Prepare(request).ok());
  return true;
}

Q4T_TEST(responses_turn_receipt_omits_private_restored_prefix) {
  Fixture f;
  const auto generated = Generate(&f, Read(R"({
    "input":[{"role":"user","content":"first"},
      {"type":"reasoning","id":"rs_private","summary":[
       {"type":"summary_text","text":"prior summary"}]},
      {"role":"assistant","content":"first answer"},
      {"role":"user","content":"second"}],
    "store":false,"include":["reasoning.encrypted_content"]})"));
  auto items = *generated.GetArray("output");
  Q4T_CHECK(items.array.front().GetString("type") == "reasoning");
  const auto id = items.array.front().GetString("id");
  Q4T_CHECK(!items.array.front().GetString("encrypted_content").empty());
  std::erase_if(items.array.front().object,
                [](const auto& field) { return field.first == "content"; });
  items.array.push_back(Read(R"({"role":"user","content":"third"})"));
  auto request = Read(R"({"reasoning":{"context":"current_turn"}})");
  Set(&request, "input", std::move(items));
  auto config = f.config;
  config.count_input_only = false;
  ResponsesExecution run(f.objects);
  Q4T_CHECK(Ok(run.Prepare(request, config, f.access, 42)));
  Q4T_CHECK(Prompt(run.Generation()).find("first answer") != std::string::npos);
  Q4T_CHECK(Prompt(run.Generation()).find("prior summary") == std::string::npos);
  const auto snapshot = run.PublicResponse();
  const auto* list = snapshot.GetArray("input_transformations");
  Q4T_CHECK(list && list->array.size() == 1);
  Q4T_CHECK(list->array.front().GetString("id") == id);
  Q4T_CHECK(OutputJson(snapshot).find("rs_private") == std::string::npos);
  return true;
}

Q4T_TEST(responses_tokens_deadline_cancellation_before_state_or_rendering) {
  Fixture f;
  f.access.deadline = std::chrono::steady_clock::now() - 1s;
  Q4T_CHECK(f.Prepare(Read("{}")).code == "request_deadline_exceeded");
  f.access.deadline = std::chrono::steady_clock::now() + 5s;
  f.access.cancelled = [] { return true; };
  Q4T_CHECK(f.Prepare(Read("{}")).code == "request_cancelled");
  Q4T_CHECK(f.plan.generation_request.IsNull());
  return true;
}

Q4T_TEST(
    responses_tokens_auto_truncation_uses_count_budget_and_keeps_last_turn) {
  Fixture f;
  f.config.max_len = 1024;
  auto request = Read(R"({"reasoning":{"effort":"none"},"truncation":"auto",
    "input":[{"role":"user","content":"old"},
             {"role":"assistant","content":"old answer"},
             {"role":"user","content":"current"}]})");
  auto input = *request.Find("input");
  Set(&input.array[0], "content", String(std::string(2000, 'x')));
  Set(&request, "input", std::move(input));
  Q4T_CHECK(Ok(f.Prepare(request)));
  ChatPlanError error;
  const auto original = OutputJson(f.envelope.request);
  Q4T_CHECK(FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* failure) {
        ChatPromptBudget budget;
        // Byte-token fixture only; actual tokenizer parity is HTTP-tested.
        return PlanChatBudget(candidate.generation_request, f.config,
                              Prompt(candidate, true).size(), &budget, failure);
      },
      &f.plan, &error));
  Q4T_CHECK(f.plan.truncated_items > 0 &&
            Prompt(f.plan).find("current") != std::string::npos);
  Q4T_CHECK(OutputJson(f.envelope.request) == original);
  return true;
}

Q4T_TEST(responses_tokens_media_counts_expanded_tokens_without_gpu_prefill) {
  Fixture f;
  f.config.allow_media = true;
  f.config.max_prefill = 1;
  std::string bytes;
  const char* code = nullptr;
  Q4T_CHECK(DecodeMediaUrl("iVBORw0KGgoAAAANSUhEUgAAARAAAAEQCAIAAAD3aLxC",
                           &bytes, &code));
  const std::vector<VisionItem> items{{VisionItem::kImage, {bytes}, 0, 0}};
  q4t::vision::ProcessorConfig image, video;
  q4t::vision::MediaDeviceBudget device{48128};
  std::vector<uint32_t> tokens{9, 1, 8};
  q4t::vision::MediaPlan media;
  ChatPromptBudget budget;
  ChatPlanError error;
  const auto request =
      Read(R"({"messages":[{"role":"user","content":"image"}]})");
  Q4T_CHECK(ExpandChatMedia(request, items, 1, 2, image, video, device,
                            f.config, &tokens, &media, &budget, &error));
  Q4T_CHECK(tokens.size() == media.expanded_prompt_tokens && tokens.size() > 3);
  Q4T_CHECK(budget.required_capacity == tokens.size() &&
            budget.total_output == 0 && budget.eligible_slots.empty());
  return true;
}

Q4T_TEST(responses_tokens_native_route_and_sdk_wire_shape) {
  constexpr auto path = "/v1/responses/input_tokens";
  Q4T_CHECK(ResponsesMethodAllowed("POST", path));
  Q4T_CHECK(!ResponsesMethodAllowed("GET", path));
  Q4T_CHECK(!ResponsesMethodAllowed("DELETE", path));
  Q4T_CHECK(!IsResponsesObservation("POST", path));
  ResponsesReadPlan plan;
  Q4T_CHECK(PlanResponsesRead("GET", path, "", &plan).http_status == 405);
  const auto value = ResponsesTokenCountJson(42);
  Q4T_CHECK(value.GetString("object") == "response.input_tokens" &&
            value.GetInt("input_tokens") == 42 && value.object.size() == 2);
  if (const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR"))
    std::ofstream(std::filesystem::path(output) / "input-tokens.json")
        << OutputJson(value) << '\n';
  return true;
}
