#include "q4t/server/evals.h"
#include "q4t/server/eval_dispatcher.h"
#include "q4t/model/embedding_config.h"

#include <array>
#include <atomic>
#include <barrier>
#include <cmath>
#include <cstdlib>
#include <stdexcept>
#include <thread>
#include <filesystem>

#include "../src/server/eval_grading.h"
#include "../src/server/eval_meteor.h"
#include "../src/server/eval_runs.h"
#include "../src/server/eval_sampling.h"
#include "../src/server/eval_trajectory.h"
#include "../src/server/eval_tool_credentials.h"
#include "../src/server/object_protocol.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/file_input.h"
#include "q4t/server/http_request.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/files.h"
#include "q4t/test.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using namespace std::chrono_literals;

struct Fixture {
  std::filesystem::path directory;
  ObjectStoreOptions options;
  Fixture() {
    const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto base = std::filesystem::absolute(output ? output : ".q4t-work/evals");
    std::filesystem::create_directories(base);
    auto pattern = (base / "eval-XXXXXX").string();
    if (!mkdtemp(pattern.data())) throw std::runtime_error("Eval fixture");
    directory = pattern;
    options.directory = (directory / "objects").string();
  }
  ~Fixture() { std::filesystem::remove_all(directory); }
};

ObjectReply Request(ObjectStore& store, std::string_view method,
                    std::string path, std::string body = {},
                    std::string scope = "client:alpha") {
  StateAccess access{
      std::move(scope), std::chrono::steady_clock::now() + 10s, {}};
  return HandleEval(store, access, method, path, body);
}

const char* kDefinition = R"({
  "name":"Scope report",
  "data_source_config":{"type":"custom","item_schema":{
    "type":"object","properties":{"count":{"type":"integer"}},"required":["count"]},
    "include_sample_schema":true},
  "testing_criteria":[{"name":"Count check","type":"string_check","input":"{{sample.output_text}}",
    "operation":"eq","reference":"{{item.count}}"}],
  "metadata":{"project":"q4t"}})";

ObjectReply FilteredRun(ObjectStore& store, const std::string& path, bool chat,
                        const std::string& fields) {
  const auto type = chat ? "completions" : "responses";
  const auto source = chat ? "stored_completions" : "responses";
  return Request(store, "POST", path,
                 R"({"data_source":{"type":")" + std::string(type) +
                     R"(","model":"cpu","source":{"type":")" + source +
                     R"(",)" + fields + "}}}");
}

ObjectReply WriteEval(ObjectStore& store, const std::string& path,
                      const std::string& body, EvalWriteOptions options,
                      std::string owner = "client:alpha") {
  StateAccess access{std::move(owner), std::chrono::steady_clock::now() + 10s,
                     {}};
  return HandleEval(store, access, "POST", path, body, nullptr,
                    "https://internal.example", nullptr, options);
}

std::string LookupEval(std::string body) {
  return body.insert(1, R"("q4t_replay_only":true,)");
}

Q4T_TEST(evals_receipts_bind_the_owner_operation_and_current_definition) {
  Fixture f;
  const std::string root = "/v1/evals";
  const std::string update = R"({"name":"v1","metadata":{"note":"one"}})";
  std::string path;
  {
    ObjectStore store(f.options);
    auto lookup = LookupEval(kDefinition);
    Q4T_CHECK(WriteEval(store, root, lookup, {}).http_status == 400);
    Q4T_CHECK(WriteEval(store, root, R"({"q4t_replay_only":false})", {"bad"})
                  .http_status == 400);
    Q4T_CHECK(WriteEval(store, root, lookup, {"first"}).code ==
              "stored_write_outcome_unknown");
    Q4T_CHECK(WriteEval(store, root, kDefinition, {"", true}).code ==
              "stored_write_outcome_unknown");
    auto saved = WriteEval(store, root, kDefinition, {"first"});
    Q4T_CHECK(saved.http_status == 201);
    path = root + "/" + saved.value.GetString("id");
    auto foreign = WriteEval(store, root, lookup, {"first"}, "client:b");
    Q4T_CHECK(foreign.code == "stored_write_outcome_unknown");
    auto other = WriteEval(store, root, kDefinition, {"first"}, "client:b");
    Q4T_CHECK(other.http_status == 201 &&
              other.value.GetString("id") != saved.value.GetString("id"));
    Q4T_CHECK(WriteEval(store, path, update, {"first"}).code ==
              "idempotency_key_conflict");
    Q4T_CHECK(WriteEval(store, path, update, {"edit"}).ok());
    Q4T_CHECK(WriteEval(store, path, R"({"name":"other"})", {"edit"}).code ==
              "idempotency_key_conflict");
    Q4T_CHECK(WriteEval(store, path, R"({"name":"v2"})", {"next"}).ok());
  }
  ObjectStore store(f.options);
  const auto late = WriteEval(store, path, LookupEval(update), {"edit"});
  Q4T_CHECK(late.ok() && late.value.GetString("name") == "v2");
  auto retry = WriteEval(store, root, kDefinition, {"first", true});
  Q4T_CHECK(retry.http_status == 200 && retry.value.GetString("name") == "v2");
  Q4T_CHECK(Request(store, "GET", root).value.GetArray("data")->array.size() ==
            1);
  Q4T_CHECK(Request(store, "DELETE", path).ok());
  Q4T_CHECK(WriteEval(store, root, kDefinition, {"first"}).code ==
            "stored_result_unavailable");
  Q4T_CHECK(WriteEval(store, path, LookupEval(update), {"edit"}).code ==
            "stored_result_unavailable");
  Q4T_CHECK(Request(store, "GET", root).value.GetArray("data")->array.empty());
  return true;
}

Q4T_TEST(evals_run_receipt_is_atomic_with_concurrent_publication) {
  Fixture f;
  ObjectStore store(f.options);
  auto def = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(def.ok());
  const auto runs = "/v1/evals/" + def.value.GetString("id") + "/runs";
  const std::string body = R"({"data_source":{"type":"jsonl","source":{
    "type":"file_content","content":[{"item":{"count":1},
    "sample":{"output_text":"1"}}]}}})";
  Q4T_CHECK(WriteEval(store, runs, body, {"run", false, false}).code ==
            "eval_worker_unavailable");
  Q4T_CHECK(WriteEval(store, runs, body, {"run", true}).code ==
            "stored_write_outcome_unknown");
  std::array<ObjectReply, 6> replies;
  std::barrier start(replies.size());
  std::vector<std::jthread> clients;
  for (auto& row : replies)
    clients.emplace_back([&start, &row, &store, &runs, &body] {
      start.arrive_and_wait();
      row = WriteEval(store, runs, body, {"run"});
    });
  clients.clear();
  int created = 0;
  const auto id = replies[0].value.GetString("id");
  for (const auto& row : replies) {
    Q4T_CHECK(row.ok() && row.value.GetString("id") == id && !id.empty());
    created += row.http_status == 201;
  }
  Q4T_CHECK(created == 1);
  Q4T_CHECK(Request(store, "GET", runs).value.GetArray("data")->array.size() ==
            1);
  const auto path = runs + "/" + id;
  Q4T_CHECK(Request(store, "POST", path + "/cancel", "{}").ok());
  auto read = WriteEval(store, runs, LookupEval(body), {"run", true, false});
  Q4T_CHECK(read.http_status == 200 && read.value.GetString("id") == id &&
            read.value.GetString("status") == "canceled" &&
            read.value.GetString("report_url") ==
                "https://internal.example" + path + "/report");
  Q4T_CHECK(Request(store, "DELETE", path).ok());
  Q4T_CHECK(WriteEval(store, runs, body, {"run"}).code ==
            "stored_result_unavailable");
  Q4T_CHECK(Request(store, "GET", runs).value.GetArray("data")->array.empty());
  return true;
}

Q4T_TEST(evals_stored_run_receipt_is_atomic_with_snapshot_publication) {
  Fixture f;
  ObjectStore store(f.options);
  auto def = Request(store, "POST", "/v1/evals",
                     R"({"data_source_config":{"type":"logs"},
                         "testing_criteria":[]})");
  Q4T_CHECK(def.ok());
  const auto runs = "/v1/evals/" + def.value.GetString("id") + "/runs";
  for (bool chat : {true, false}) {
    const auto* key = chat ? "stored-chat" : "stored-responses";
    const std::string body =
        chat ? R"({"data_source":{"type":"completions","model":"cpu",
               "source":{"type":"stored_completions","limit":0}}})"
             : R"({"data_source":{"type":"responses","model":"cpu",
               "source":{"type":"responses","top_p":0.75}}})";
    auto saved = WriteEval(store, runs, body, {key});
    Q4T_CHECK(saved.http_status == 201);
    auto replay = WriteEval(store, runs, LookupEval(body), {key, false, false});
    Q4T_CHECK(replay.http_status == 200 &&
              replay.value.GetString("id") == saved.value.GetString("id"));
    Q4T_CHECK(WriteEval(store, runs, LookupEval(body), {key}, "client:b")
                  .code == "stored_write_outcome_unknown");
  }
  Q4T_CHECK(Request(store, "GET", runs).value.GetArray("data")->array.size() ==
            2);
  return true;
}

Q4T_TEST(evals_page_preserves_the_claim_during_http_encoding) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  for (int i = 0; i < 9; ++i)
    Q4T_CHECK(Request(store, "POST", "/v1/evals", kDefinition).ok());
  StateAccess access{"client:alpha", std::chrono::steady_clock::now() + 10s,
                     {}};
  OptionalMemoryBudget denied([](uint64_t) { return false; });
  {
    OptionalMemoryLease lease(denied);
    auto short_page = HandleEval(store, access, "GET", "/v1/evals?limit=1", "",
                                 nullptr, {}, &lease);
    Q4T_CHECK(short_page.ok() && short_page.value.GetBool("has_more") &&
              denied.Used() == 0);
    auto full = HandleEval(store, access, "GET", "/v1/evals", "", nullptr,
                           {}, &lease);
    Q4T_CHECK(full.http_status == 503 &&
              full.code == "eval_read_memory_exhausted" &&
              !full.value.Has("data"));
  }
  Q4T_CHECK(denied.Used() == 0);
  OptionalMemoryBudget available([](uint64_t) { return true; });
  {
    OptionalMemoryLease lease(available);
    auto full = HandleEval(store, access, "GET", "/v1/evals", "", nullptr,
                           {}, &lease);
    Q4T_CHECK(full.ok() && full.value.GetArray("data")->array.size() == 9);
    const auto reserved = available.Used();
    Q4T_CHECK(reserved > 0 && !OutputJson(full.value).empty() &&
              available.Used() == reserved);
  }
  Q4T_CHECK(available.Used() == 0);
  return true;
}

Q4T_TEST(evals_invalid_stored_bounds_never_publish_an_unfiltered_run) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto eval = Request(objects, "POST", "/v1/evals",
                      R"({"data_source_config":{"type":"logs"},
                          "testing_criteria":[]})");
  Q4T_CHECK(eval.ok());
  const auto path = "/v1/evals/" + eval.value.GetString("id") + "/runs";
  for (bool chat : {true, false}) {
    for (const std::string key : {"limit", "created_before", "created_after"}) {
      if (!chat && key == "limit") continue;
      for (const auto* value :
           {"-0.25", "0.5", "1.00000000000000001", "9223372036854775808",
            "-9223372036854775809", "1e300"}) {
        auto invalid =
            FilteredRun(objects, path, chat, '"' + key + "\":" + value);
        Q4T_CHECK(invalid.http_status == 400 &&
                  invalid.value.GetString("param") ==
                      "data_source.source." + key);
      }
    }
  }
  Q4T_CHECK(FilteredRun(objects, path, true, R"("limit":-1)").http_status ==
            400);
  const auto runs = Request(objects, "GET", path);
  Q4T_CHECK(runs.ok() && runs.value.GetArray("data")->array.empty());
  for (
      auto fields :
      {R"("limit":null,"created_after":null,"created_before":null)",
       R"("limit":-0.0,"created_before":0e4)",
       R"("limit":9223372036854775807,"created_before":9.223372036854775807e18,"created_after":-9223372036854775808)"}) {
    Q4T_CHECK(FilteredRun(objects, path, true, fields).http_status == 201);
  }
  return true;
}

Q4T_TEST(evals_stored_completion_snapshot_filters_and_survives_source_deletion) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  StateAccess alpha{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  StateAccess beta{"client:beta", alpha.deadline, {}};
  auto definition = Request(store, "POST", "/v1/evals",
      R"({"data_source_config":{"type":"logs","metadata":{"project":"q4t"}},"testing_criteria":[]})");
  Q4T_CHECK(definition.ok());
  const auto path = "/v1/evals/" + definition.value.GetString("id") + "/runs";
  auto save = [&](const StateAccess& access, std::string id, std::string project,
                  std::string version) {
    auto input = Object({{"store", Boolean(true)},
                         {"metadata", Object({{"project", String(project)},
                                              {"version", String(version)}})},
                         {"messages", Array({Object({{"role", String("user")},
                                                      {"content", String("Read project")}})})}});
    auto chat = Object({{"object", String("chat.completion")}, {"id", String(id)},
                        {"model", String("cpu")}, {"created", Number(std::time(nullptr))},
                        {"choices", Array({Object({{"finish_reason", String("stop")},
                           {"message", Object({{"role", String("assistant")},
                                               {"content", String(id)}})}})})}});
    return StoredChats(store).Save(input, chat, access);
  };
  Q4T_CHECK(save(alpha, "chatcmpl_original", "q4t", "new").ok());
  Q4T_CHECK(save(beta, "chatcmpl_foreign", "q4t", "new").ok());
  Q4T_CHECK(save(alpha, "chatcmpl_old", "q4t", "old").ok());
  Q4T_CHECK(save(alpha, "chatcmpl_elsewhere", "different", "new").ok());
  auto run = Request(store, "POST", path, R"({"data_source":{"type":"completions","model":"cpu",
      "source":{"type":"stored_completions","metadata":{"version":"new"},"model":"cpu","limit":2}}})");
  Q4T_CHECK(run.ok());
  Q4T_CHECK(StoredChats(store).Erase("chatcmpl_original", alpha).ok());
  BinaryAccess auth{alpha.scope, alpha.deadline, {}};
  BinaryRead read;
  BinaryStore binary(store);
  Q4T_CHECK(binary.Open(auth, ObjectKind::kEvalRun, run.value.GetString("id"), 60, &read).ok());
  Q4T_CHECK(read.manifest.chunks.size() == 1);
  std::string bytes;
  Q4T_CHECK(binary.Read(auth, read, 0, &bytes).ok());
  Q4T_CHECK(binary.Close(auth, &read).ok());
  Json row;
  Q4T_CHECK(io::ParseJson(bytes, &row, true));
  const auto& item = *row.Find("item");
  Q4T_CHECK(item.GetString("output_text") == "chatcmpl_original");
  Q4T_CHECK(item.GetArray("input_trajectory")->array[0].GetString("content") == "Read project");
  Q4T_CHECK(item.Find("metadata")->GetString("project") == "q4t");
  Q4T_CHECK(bytes.find("chatcmpl_foreign") == std::string::npos);
  Q4T_CHECK(Request(store, "DELETE", path + "/" + run.value.GetString("id")).ok());
  return true;
}

Q4T_TEST(
    evals_chat_image_projection_preserves_source_detail_and_cache_boundary) {
  for (
      const auto* input :
      {R"({"type":"image_url","image_url":{"url":"https://media.example/chart.png","detail":"high"}})",
       R"({"type":"image_url","image_url":"https://media.example/chart.png"})"}) {
    Json chat, mapped;
    Q4T_CHECK(io::ParseJson(input, &chat));
    auto boundary = Object({{"mode", String("explicit")}});
    Set(&chat, "prompt_cache_breakpoint", boundary);
    Q4T_CHECK(ProjectChatMediaPart(chat, &mapped).ok());
    FileInputSource a, b;
    Q4T_CHECK(
        ParseImageInputSource(chat, FileInputProfile::kChat, "image", &a).ok());
    Q4T_CHECK(
        ParseImageInputSource(mapped, FileInputProfile::kResponses, "image", &b)
            .ok() &&
        a.value == b.value && a.kind == b.kind && a.detail == b.detail &&
        a.cache_breakpoint == b.cache_breakpoint);
    Q4T_CHECK(mapped.GetString("type") == "input_image" &&
              OutputJson(*mapped.Find("prompt_cache_breakpoint")) ==
                  OutputJson(boundary));
  }
  return true;
}

static bool CheckStoredToolHistory(bool null_alias) {
  Fixture fixture;
  InputSnapshotRef alias;
  std::string projected_digest;
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  BinaryAccess auth{access.scope, access.deadline, {}};
  {
    ObjectStore store(fixture.options);
    InputSnapshotStore snapshots(store);
    Json input, response;
    Q4T_CHECK(io::ParseJson(R"({"store":true,"messages":[
      {"role":"user","content":"Look up the records"},
      {"role":"assistant","content":null,"reasoning_content":"Read the source","tool_calls":[
        {"id":"call_one","type":"function","function":{"name":"read","arguments":"{}"}}]},
      {"role":"tool","tool_call_id":"call_one","content":"Document found"},
      {"role":"user","content":[{"type":"file","file":{"file_id":"file_original"}},
        {"type":"text","text":"Read the total"}]}]})",
                            &input));
    Q4T_CHECK(io::ParseJson(
        R"({"id":"chatcmpl_pdf","object":"chat.completion","model":"cpu",
      "created":1,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"157"}}]})",
        &response));
    if (null_alias)
      Set(&Field(input, "messages").array[1], "reasoning", Json());
    auto message = input.GetArray("messages")->array.back();
    Set(&message, "id", String(StoredChatMessageId("chatcmpl_pdf", 3)));
    const auto& part = message.GetArray("content")->array[0];
    std::string source_digest;
    Q4T_CHECK(InputValueIdentity(part, &source_digest));
    Json projected;
    Q4T_CHECK(ProjectChatMediaPart(part, &projected).ok() &&
              InputValueIdentity(projected, &projected_digest));
    Q4T_CHECK(source_digest != projected_digest);
    const std::string_view bytes = "immutable extracted page 157";
    InputSnapshotRef original;
    InputSnapshotHold hold;
    Q4T_CHECK(snapshots
                  .Save(auth, source_digest,
                        Object({{"origin", String("page")}}),
                        std::span(&bytes, 1), {}, 60, &original, &hold)
                  .ok());
    Json binding;
    Q4T_CHECK(
        BindInputSnapshot(message, "/content/0", original, &binding).ok());
    Q4T_CHECK(StoredChats(store)
                  .Save(input, response, access, Array({binding}))
                  .ok());
    Q4T_CHECK(snapshots.Release(auth, &hold).ok());
    auto def = Request(
        store, "POST", "/v1/evals",
        R"({"data_source_config":{"type":"logs"},"testing_criteria":[]})");
    Q4T_CHECK(def.ok());
    const auto runs = "/v1/evals/" + def.value.GetString("id") + "/runs";
    auto run = Request(
        store, "POST", runs,
        R"({"data_source":{"type":"completions","model":"cpu","source":{"type":"stored_completions"}}})");
    if (!run.ok())
      std::fprintf(stderr, "stored Chat projection: %s %s\n", run.code.c_str(),
                   run.message.c_str());
    Q4T_CHECK(run.ok() &&
              StoredChats(store).Erase("chatcmpl_pdf", access).ok());
    BinaryRead read;
    BinaryStore binary(store);
    Q4T_CHECK(binary
                  .Open(auth, ObjectKind::kEvalRun, run.value.GetString("id"),
                        60, &read)
                  .ok());
    std::string text;
    Q4T_CHECK(binary.Read(auth, read, 0, &text).ok() &&
              binary.Close(auth, &read).ok());
    Json row;
    Q4T_CHECK(io::ParseJson(text, &row, true));
    const auto* private_parts = row.GetArray("frozen_response_parts");
    Q4T_CHECK(private_parts && private_parts->array.size() == 1);
    const auto& indexed = private_parts->array.front();
    Q4T_CHECK(indexed.GetInt("index") == 4);
    const auto& source = *run.value.Find("data_source");
    const auto& history = Field(Field(row, "item"), "input_trajectory");
    Q4T_CHECK(!history.array[1].Has("reasoning") &&
              history.array[1].GetString("reasoning_content") ==
                  "Read the source");
    if (null_alias) {
      // Simulate a dataset frozen by an older sampler before the stored
      // completion was erased. Its file followed one fewer reasoning item.
      auto prior = row;
      auto& messages = Field(Field(prior, "item"), "input_trajectory").array;
      Set(&messages[1], "reasoning", Json());
      auto& saved = Field(prior, "frozen_response_parts").array.front();
      Set(&saved, "index", Number(3));
      const auto legacy = prior;
      Q4T_CHECK(eval_detail::AlignStoredChatSnapshots(source, &prior).ok());
      Q4T_CHECK(OutputJson(*prior.Find("frozen_response_parts")) ==
                OutputJson(*private_parts));
      Q4T_CHECK(eval_detail::AlignStoredChatSnapshots(source, &prior).ok());
      Json sampling;
      Q4T_CHECK(
          eval_detail::SamplingRequest(source, prior, {}, &sampling).ok());
      const auto* items = sampling.GetArray("input");
      Q4T_CHECK(items && items->array.size() == 5 &&
                items->array[1].GetString("type") == "reasoning" &&
                items->array[4].GetString("role") == "user");
      for (const auto* fault : {"index", "message", "completion"}) {
        auto broken = legacy;
        auto& part = Field(broken, "frozen_response_parts").array.front();
        if (std::string_view(fault) == "index")
          Set(&part, "index", Number(2));
        else if (std::string_view(fault) == "message")
          Set(&Field(part, "binding"), "item_id",
              String(StoredChatMessageId("chatcmpl_pdf", 0)));
        else
          Set(&Field(broken, "item"), "id", String("chatcmpl_other"));
        auto before = OutputJson(broken);
        Q4T_CHECK(!eval_detail::AlignStoredChatSnapshots(source, &broken).ok());
        Q4T_CHECK(before == OutputJson(broken));
      }
    }
    const auto& mapped = *indexed.Find("binding");
    Q4T_CHECK(mapped.GetString("binding_sha256") == projected_digest &&
              ParseInputSnapshotReference(*mapped.Find("snapshot"), &alias) &&
              alias.id != original.id);
    auto fetch = [&](const InputSnapshotRef& root) {
      ObjectRequest get;
      get.scope = auth.scope;
      get.kind = ObjectKind::kInputSnapshot;
      get.id = root.id;
      return store.Execute(get, auth.deadline);
    };
    const auto old = fetch(original), copy = fetch(alias);
    Q4T_CHECK(old.ok() && copy.ok());
    auto& old_root = *old.value.Find("data");
    auto& new_root = *copy.value.Find("data");
    Q4T_CHECK(OutputJson(*old_root.Find("blob")) ==
                  OutputJson(*new_root.Find("blob")) &&
              new_root.GetArray("input_snapshots")
                      ->array[0]
                      .Find("snapshot")
                      ->GetString("id") == original.id);
    auto other = part;
    Set(&Field(other, "file"), "file_id", String("file_other"));
    InputSnapshotRef invalid;
    InputSnapshotHold invalid_hold;
    Q4T_CHECK(
        !snapshots
             .ProjectChat(auth, original, other, 60, &invalid, &invalid_hold)
             .ok() &&
        invalid.id.empty() && invalid_hold.id.empty());
  }
  ObjectStore reopened(fixture.options);
  InputSnapshotStore snapshots(reopened);
  InputSnapshot output;
  Q4T_CHECK(snapshots.Read(auth, alias, projected_digest, {}, &output).ok() &&
            output.parts.size() == 1 &&
            output.parts.front() == "immutable extracted page 157");
  BinaryAccess foreign{"client:beta", auth.deadline, {}};
  Q4T_CHECK(snapshots.Read(foreign, alias, projected_digest, {}, &output)
                .http_status == 404);
  return true;
}

Q4T_TEST(evals_stored_chat_projects_snapshots_after_expanded_tool_history) {
  return CheckStoredToolHistory(false);
}

Q4T_TEST(evals_stored_chat_snapshot_alias_survives_upgrade_and_rollback) {
  return CheckStoredToolHistory(true);
}

Q4T_TEST(evals_stored_response_filters_preserve_decimal_identity) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 15s, {}};
  ChatPlanConfig config;
  config.model = "cpu";
  const auto created = std::time(nullptr);
  Json input;
  Q4T_CHECK(io::ParseJson(R"({"input":"Read source","store":true,
      "temperature":0.50000000000000001,"top_p":0.75000000000000001})",
                          &input, true));
  ResponsesExecution original(objects);
  Q4T_CHECK(original.Prepare(input, config, access, created, true).ok());
  std::string wire;
  Q4T_CHECK(original.Begin(&wire).ok());
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "157";
  Q4T_CHECK(original.Append(delta, "null", &wire));
  Q4T_CHECK(original.Finish(false, 0, {5, 0, 1, 0}, created, &wire).ok());
  auto eval = Request(objects, "POST", "/v1/evals",
                      R"({"data_source_config":{"type":"logs"},
                          "testing_criteria":[]})");
  Q4T_CHECK(eval.ok());
  const auto path = "/v1/evals/" + eval.value.GetString("id") + "/runs";
  BinaryAccess auth{access.scope, access.deadline, {}};
  BinaryStore blobs(objects);
  auto selected = [&](const std::string& fields) -> int {
    auto run = FilteredRun(objects, path, false, fields);
    if (run.http_status != 201) return -1;
    BinaryRead read;
    if (!blobs
             .Open(auth, ObjectKind::kEvalRun, run.value.GetString("id"), 60,
                   &read)
             .ok())
      return -1;
    const auto count = read.manifest.chunks.size();
    return blobs.Close(auth, &read).ok() ? static_cast<int>(count) : -1;
  };
  Q4T_CHECK(selected(R"("temperature":0.5)") == 0);
  Q4T_CHECK(selected(R"("top_p":0.75)") == 0);
  Q4T_CHECK(selected(R"("temperature":50000000000000001e-17,
      "top_p":0.750000000000000010)") == 1);
  Q4T_CHECK(selected(R"("temperature":null,"top_p":null)") == 1);
  Q4T_CHECK(selected(R"("created_before":)" + std::to_string(created) +
                     R"(.0,"created_after":)" + std::to_string(created)) == 1);
  Q4T_CHECK(selected(R"("created_before":)" + std::to_string(created - 1)) ==
            0);
  Q4T_CHECK(selected(R"("created_after":)" + std::to_string(created + 1)) == 0);
  return true;
}

Q4T_TEST(evals_stored_response_can_replay_its_input_after_source_erasure) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StateAccess access{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  ChatPlanConfig config;
  config.model = "cpu";
  ResponsesExecution original(objects);
  auto input = Object({{"input", String("Read source")}, {"store", Boolean(true)},
                       {"metadata", Object({{"source", String("log")}})}});
  Q4T_CHECK(original.Prepare(input, config, access, std::time(nullptr), true).ok());
  std::string wire;
  Q4T_CHECK(original.Begin(&wire).ok());
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "157";
  Q4T_CHECK(original.Append(delta, "null", &wire));
  Q4T_CHECK(original.Finish(false, 0, {5,0,1,0}, std::time(nullptr), &wire).ok());
  auto def = Request(objects, "POST", "/v1/evals",
      R"({"data_source_config":{"type":"logs","metadata":{"source":"log"}},"testing_criteria":[]})");
  Q4T_CHECK(def.ok());
  const auto base = "/v1/evals/" + def.value.GetString("id") + "/runs";
  auto run = Request(objects, "POST", base, R"({"data_source":{"type":"responses","model":"cpu",
    "source":{"type":"responses","model":"cpu","metadata":{"source":"log"}}}})");
  Q4T_CHECK(run.ok());
  Q4T_CHECK(ResponsesState(objects).Erase(original.Id(), access).ok());
  BinaryAccess auth{access.scope,access.deadline,{}};
  BinaryRead read;
  BinaryStore store(objects);
  Q4T_CHECK(store.Open(auth,ObjectKind::kEvalRun,run.value.GetString("id"),60,&read).ok());
  Q4T_CHECK(read.manifest.chunks.size()==1);
  std::string bytes;
  Q4T_CHECK(store.Read(auth,read,0,&bytes).ok());
  Q4T_CHECK(store.Close(auth,&read).ok());
  Json row, request;
  Q4T_CHECK(io::ParseJson(bytes,&row,true));
  Q4T_CHECK(row.Find("item")->GetString("output_text")=="157");
  Q4T_CHECK(eval_detail::SamplingRequest(*run.value.Find("data_source"),row,config,&request).ok());
  const auto& message = request.GetArray("input")->array.front();
  Q4T_CHECK(!message.Has("id") && !message.Has("status"));
  ResponsesExecution replay(objects);
  Q4T_CHECK(replay.Prepare(request,config,access,std::time(nullptr),true).ok());
  return true;
}

Q4T_TEST(evals_history_alias_preserves_text_tool_order_and_positions) {
  for (const auto* fields :
       {R"("reasoning":null,"reasoning_content":"trace_17")",
        R"("reasoning":"trace_17","reasoning_content":null)",
        R"("reasoning":"trace_17","reasoning_content":"trace_17")",
        R"("reasoning":"trace_17")", R"("reasoning_content":"trace_17")"}) {
    Json input;
    const auto body = std::string(R"([{"role":"assistant","content":null,)") +
                      fields +
                      R"(,"tool_calls":[{"id":"a","type":"function","function":{
          "name":"read","arguments":"{}"}}]},
          {"role":"tool","tool_call_id":"a","content":"ok"},
          {"role":"user","content":"Next"}])";
    Q4T_CHECK(io::ParseJson(body, &input, true));
    std::vector<size_t> positions;
    Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&input, &positions).ok());
    Q4T_CHECK(positions == std::vector<size_t>({0, 2, 3}));
    Q4T_CHECK(input.array.size() == 4);
    const auto& item = input.array[0];
    Q4T_CHECK(item.GetString("type") == "reasoning" &&
              item.GetArray("content")->array.size() == 1 &&
              item.GetArray("content")->array[0].GetString("text") ==
                  "trace_17");
    Q4T_CHECK(input.array[1].GetString("call_id") == "a" &&
              input.array[2].GetString("output") == "ok");
  }
  return true;
}

Q4T_TEST(evals_history_alias_rejects_conflicts_and_wrong_types) {
  for (const auto* fields : {R"("reasoning":"a","reasoning_content":"b")",
                             R"("reasoning":false,"reasoning_content":null)",
                             R"("reasoning":"a","reasoning_content":[])"}) {
    Json input;
    Q4T_CHECK(io::ParseJson(
        std::string(R"([{"role":"assistant","content":"ok",)") + fields + "}]",
        &input, true));
    auto result = eval_detail::NormalizeEvalTrajectory(&input);
    Q4T_CHECK(result.http_status == 400);
  }
  return true;
}

Q4T_TEST(evals_history_alias_empty_and_absent_text_do_not_shift_turns) {
  Json input;
  Q4T_CHECK(io::ParseJson(R"([
    {"role":"assistant","content":"a","reasoning":null,"reasoning_content":null},
    {"role":"assistant","content":"b","reasoning":"","reasoning_content":null},
    {"role":"user","content":"next"}
  ])",
                          &input));
  std::vector<size_t> positions;
  Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&input, &positions).ok());
  Q4T_CHECK(input.array.size() == 3 &&
            positions == std::vector<size_t>({0, 1, 2}));
  Set(&input.array.back(), "reasoning", String("spoof"));
  Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&input).http_status == 400);
  return true;
}

Q4T_TEST(evals_tool_trajectory_preserves_calls_results_and_legacy_order) {
  Json input;
  Q4T_CHECK(io::ParseJson(R"([
    {"role":"user","content":[{"type":"text","text":"Read the project"}]},
    {"role":"assistant","content":null,"reasoning_content":"Check both sources","tool_calls":[
      {"id":"a","type":"function","function":{"name":"read_scope","arguments":"{\"path\":\"scope\"}"}},
      {"id":"b","type":"custom","custom":{"name":"receipt","input":"original bytes"}}]},
    {"role":"tool","tool_call_id":"b","content":"complete"},
    {"role":"tool","tool_call_id":"a","content":"157"},
    {"role":"user","content":"Which count did the tool return?"}
  ])", &input));
  Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&input).ok());
  Q4T_CHECK(input.array.size() == 7);
  Q4T_CHECK(input.array[0].GetArray("content")->array[0].GetString("type") == "input_text");
  Q4T_CHECK(input.array[1].GetArray("content")->array[0].GetString("text") == "Check both sources");
  Q4T_CHECK(input.array[2].GetString("arguments") == R"({"path":"scope"})" &&
            input.array[2].GetString("call_id") == "a");
  Q4T_CHECK(input.array[3].GetString("type") == "custom_tool_call" &&
            input.array[3].GetString("input") == "original bytes");
  Q4T_CHECK(input.array[4].GetString("type") == "custom_tool_call_output" &&
            input.array[4].GetString("call_id") == "b");
  Q4T_CHECK(input.array[5].GetString("output") == "157" &&
            input.array[5].GetString("call_id") == "a");
  Json historical;
  Q4T_CHECK(io::ParseJson(R"([{"role":"assistant","content":null,"function_call":{
    "name":"read_scope","arguments":"{}"}},{"role":"function","name":"read_scope","content":"157"}])",
    &historical));
  Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&historical).ok() &&
            historical.array.size() == 2 && !historical.array[0].GetString("call_id").empty() &&
            historical.array[0].GetString("call_id") == historical.array[1].GetString("call_id"));
  auto orphan = Array({Object({{"role", String("tool")}, {"tool_call_id", String("other")},
                                {"content", String("157")}})});
  Q4T_CHECK(eval_detail::NormalizeEvalTrajectory(&orphan).http_status == 400);
  return true;
}

Q4T_TEST(evals_grader_tool_variables_match_chat_choices_and_array_paths) {
  Json response;
  Q4T_CHECK(io::ParseJson(R"({"model":"cpu","status":"completed","output":[
    {"type":"function_call","id":"fc_private","call_id":"call_public","name":"read","arguments":"{}"},
    {"type":"custom_tool_call","call_id":"call_custom","name":"copy","input":"a b"}]})",
    &response));
  Json sample;
  Q4T_CHECK(eval_detail::ProjectEvalSample(response, Object(), &sample).ok());
  auto row = Object({{"sample", sample}});
  auto lookup = [&](const char* path) { return eval_detail::ResolveVariable(path, row); };
  const auto* function = lookup("sample.output_tools[0].function");
  const auto* custom = lookup("sample.choices[0].message.tool_calls.1.custom");
  Q4T_CHECK(function && function->GetString("name") == "read" &&
            function->GetString("arguments") == "{}" && custom && custom->GetString("input") == "a b");
  Q4T_CHECK(lookup("sample.output_tools[0].id")->str == "call_public" &&
            lookup("sample.choices[0].message.content")->IsNull() &&
            lookup("sample.choices.0.finish_reason")->str == "tool_calls");
  for (const auto path : {"sample.output_tools[-1]", "sample.output_tools[]",
                          "sample.output_tools[9]", "sample.output_tools[0]tail"})
    Q4T_CHECK(!lookup(path));
  Q4T_CHECK(io::ParseJson(R"({"status":"completed","output":[{"type":"message","role":"assistant",
    "content":[{"type":"output_text","text":"{}"}]}]})", &response));
  Q4T_CHECK(eval_detail::ProjectEvalSample(response, Object(), &sample).ok() && !sample.Has("output_json"));
  auto structured = Object({{"text", Object({{"format", Object({{"type", String("json_object")}})}})}});
  Q4T_CHECK(eval_detail::ProjectEvalSample(response, structured, &sample).ok() && sample.Find("output_json")->IsObject());
  return true;
}

const char* kPrivateSamplingRun =
    R"({"data_source":{"type":"responses","model":"cpu",
    "input_messages":{"type":"template","template":[{"role":"user","content":"Read receipt"}]},
    "sampling_params":{"tools":[{"type":"code_interpreter","container":{"type":"auto",
      "network_policy":{"type":"allowlist","allowed_domains":["receipt.test"],
      "domain_secrets":[{"name":"RECEIPT_KEY","domain":"receipt.test",
      "value":"test-only-private-eval-marker"}]}}}]},
    "source":{"type":"file_content","content":[{"item":{"count":157}}]}}})";

Q4T_TEST(evals_sampling_container_credentials_stay_private_across_reads) {
  Fixture f;
  ObjectStore store(f.options);
  auto definition = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(definition.ok());
  const auto base = "/v1/evals/" + definition.value.GetString("id") + "/runs";

  auto created = Request(store, "POST", base, kPrivateSamplingRun);
  Q4T_CHECK(created.ok());
  const auto clean = [](const Json& item) {
    auto text = OutputJson(item);
    return text.find("receipt.test") != text.npos &&
           text.find("test-only-private-eval-marker") == text.npos &&
           text.find("RECEIPT_KEY") == text.npos;
  };
  Q4T_CHECK(clean(created.value));
  auto path = base + "/" + created.value.GetString("id");
  for (const auto& result :
       {Request(store, "GET", path), Request(store, "GET", base)})
    Q4T_CHECK(result.ok() && clean(result.value));
  ObjectRequest record;
  record.kind = ObjectKind::kEvalRun;
  record.scope = "client:alpha";
  record.id = created.value.GetString("id");
  auto read = store.Execute(record, std::chrono::steady_clock::now() + 3s);
  Q4T_CHECK(read.ok() && clean(read.value));
  return Request(store, "GET", path, "", "client:other").http_status == 404;
}

Q4T_TEST(evals_private_sampling_binds_original_run_tenant_and_declarations) {
  Fixture f;
  ObjectStore store(f.options);
  StateAccess owner{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  auto definition = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(definition.ok());
  const auto base = "/v1/evals/" + definition.value.GetString("id") + "/runs";
  auto created = Request(store, "POST", base, kPrivateSamplingRun);
  Q4T_CHECK(created.ok());
  auto get = eval_detail::Read(ObjectKind::kEvalRun, owner,
                               created.value.GetString("id"));
  auto initial = store.Execute(get, owner.deadline);
  Q4T_CHECK(initial.ok());
  auto run = eval_detail::Update(ObjectKind::kEvalRun, owner, initial.value);
  const auto public_source = *run.data.Find("resource")->Find("data_source");
  auto opened = public_source;
  Q4T_CHECK(eval_detail::BindEvalSamplingTools(store, owner, run, opened).ok());
  const auto original = OutputJson(opened);
  Q4T_CHECK(original.find("test-only-private-eval-marker") != original.npos);
  Json sample;
  auto req =
      Object({{"tools", *opened.Find("sampling_params")->Find("tools")}});
  Q4T_CHECK(eval_detail::ProjectEvalSample(Object({{"output", Array()}}), req,
                                           &sample)
                .ok());
  Q4T_CHECK(OutputJson(*sample.Find("input_tools")) ==
            OutputJson(*public_source.Find("sampling_params")->Find("tools")));
  auto wrong = public_source;
  Set(&Field(wrong, "sampling_params"), "tools", Array());
  Q4T_CHECK(!eval_detail::BindEvalSamplingTools(store, owner, run, wrong).ok());
  wrong = public_source;
  auto other = owner;
  other.scope = "client:other";
  Q4T_CHECK(!eval_detail::BindEvalSamplingTools(store, other, run, wrong).ok());
  auto different = run;
  different.id = NewObjectId(ObjectKind::kEvalRun);
  Q4T_CHECK(
      !eval_detail::BindEvalSamplingTools(store, owner, different, wrong).ok());
  // Seed an old authenticated record and use its actual read and CAS paths.
  eval_detail::RetireEvalToolCredentials(run.data);
  Set(&Field(run.data, "resource"), "data_source", opened);
  Q4T_CHECK(store.Execute(run, owner.deadline).ok());
  const auto path = base + "/" + get.id;
  auto visible = Request(store, "GET", path);
  Q4T_CHECK(visible.ok() &&
            OutputJson(visible.value).find("test-only-private") ==
                std::string::npos);
  auto legacy = store.Execute(get, owner.deadline);
  Q4T_CHECK(legacy.value.GetInt("revision") == run.expected_revision + 1);
  Q4T_CHECK(eval_detail::AdvanceRun(store, owner, legacy.value).ok());
  auto migrated = store.Execute(get, owner.deadline);
  Q4T_CHECK(migrated.ok() &&
            OutputJson(migrated.value).find("test-only-private") ==
                std::string::npos);
  run = eval_detail::Update(ObjectKind::kEvalRun, owner, migrated.value);
  opened = public_source;
  Q4T_CHECK(
      eval_detail::BindEvalSamplingTools(store, owner, run, opened).ok() &&
      OutputJson(opened) == original);
  Q4T_CHECK(Request(store, "POST", path + "/cancel").ok());
  return !store.Execute(get, owner.deadline)
              .value.Find("data")
              ->Has("sampling_tool_credentials");
}

Q4T_TEST(
    evals_legacy_credentials_retired_during_interrupted_deletion_and_cleanup) {
  Fixture f;
  ObjectStore store(f.options);
  StateAccess owner{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  auto def = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(def.ok());
  auto base = "/v1/evals/" + def.value.GetString("id") + "/runs";
  Json input;
  Q4T_CHECK(io::ParseJson(kPrivateSamplingRun, &input, true));
  for (bool removing : {false, true}) {
    auto made = Request(store, "POST", base, kPrivateSamplingRun);
    Q4T_CHECK(made.ok());
    const auto id = made.value.GetString("id");
    auto get = eval_detail::Read(ObjectKind::kEvalRun, owner, id);
    auto read = store.Execute(get, owner.deadline);
    Q4T_CHECK(read.ok());
    auto write = eval_detail::Update(ObjectKind::kEvalRun, owner, read.value);
    eval_detail::RetireEvalToolCredentials(write.data);
    Set(&Field(write.data, "resource"), "data_source",
        *input.Find("data_source"));
    Set(&write.data, "pending_input", Object());
    auto child = eval_detail::Read(ObjectKind::kResponse, owner,
                                   NewObjectId(ObjectKind::kResponse));
    child.operation = ObjectOperation::kPut;
    child.data =
        Object({{"eval_run_id", String(id)},
                {"response", Object({{"id", String(child.id)},
                                     {"status", String("in_progress")}})}});
    if (removing) {
      Q4T_CHECK(store.Execute(child, owner.deadline).ok());
      Set(&write.data, "pending_response", String(child.id));
    } else {
      Set(&Field(write.data, "resource"), "status", String("canceled"));
    }
    Q4T_CHECK(store.Execute(write, owner.deadline).ok());
    if (removing) {
      Q4T_CHECK(Request(store, "DELETE", base + "/" + id).http_status == 503);
    } else {
      Q4T_CHECK(eval_detail::AdvanceRun(
                    store, owner, store.Execute(get, owner.deadline).value)
                    .ok());
    }
    auto fenced = store.Execute(get, owner.deadline);
    Q4T_CHECK(fenced.ok() &&
              OutputJson(fenced.value).find("test-only-private") ==
                  std::string::npos);
    Q4T_CHECK(fenced.value.Find("data")->GetBool("deleting") == removing);
  }
  return true;
}

std::atomic<uint64_t> sampling_room;
bool HasSamplingMemory(uint64_t bytes) {
  return bytes <= OptionalMemoryBudget::kMargin + sampling_room.load();
}

Q4T_TEST(evals_sampling_claim_admission_precedes_parent_and_child_commit) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  GatewayClientPolicy policy;
  policy.version = 1;
  policy.gateway_token = std::string(64, 'a');
  policy.sha256 = std::string(64, 'b');
  policy.clients.push_back({"alpha", 2, 1, 4096, 64, 1048576});
  ClientAdmission clients;
  Q4T_CHECK(clients.Configure(std::move(policy)));
  ChatPlanConfig config;
  config.model = "cpu";
  config.default_max_tokens = 32;
  auto client = clients.RecoveryIdentity(0);
  const std::string scope = "client:alpha";
  StateAccess access{scope, std::chrono::steady_clock::now() + 20s, {}};
  auto def = Request(objects, "POST", "/v1/evals", kDefinition, scope);
  Q4T_CHECK(def.ok());
  const auto path = "/v1/evals/" + def.value.GetString("id") + "/runs";
  // This column is in the durable row but never substituted into the prompt.
  constexpr size_t padding = 128 << 10;
  const std::string body =
      R"({"data_source":{"type":"completions","model":"cpu",)"
      R"("input_messages":{"type":"template","template":[{"role":"user",)"
      R"("content":"Report {{item.count}}"}]},"sampling_params":{)"
      R"("temperature":0,"reasoning_effort":"none"},"source":{)"
      R"("type":"file_content","content":[{"item":{"count":157,"note":")" +
      std::string(padding, 'x') + R"("}}]}}})";
  auto run = Request(objects, "POST", path, body, scope);
  Q4T_CHECK(run.ok());
  const auto id = run.value.GetString("id");
  const auto get = eval_detail::Read(ObjectKind::kEvalRun, access, id);
  auto read = [&] { return objects.Execute(get, access.deadline); };
  std::atomic<int> calls{0};
  auto execute = [&](auto& job) {
    ++calls;
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "157";
    std::string wire;
    if (!job.run->Append(delta, "null", &wire) ||
        !job.run->Finish(false, 0, {5, 0, 2, 0}, std::time(nullptr), &wire).ok())
      throw std::runtime_error("Evaluation sampling fixture");
  };
  ResponsesJobsOptions options;
  sampling_room = padding;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasSamplingMemory);
  options.input_memory = budget;
  ResponsesJobs jobs(objects, options, execute);
  eval_detail::SamplingOwner owner{clients, client, jobs, config};
  auto advance = [&] {
    return eval_detail::AdvanceRun(objects, access, read().value, &owner);
  };
  Q4T_CHECK(advance().ok());
  const auto previous = read();
  Q4T_CHECK(previous.ok() &&
            !previous.value.Find("data")->Has("pending_response"));
  {
    options.max_input_bytes = padding;
    ResponsesJobs small(objects, options, execute);
    eval_detail::SamplingOwner limited{clients, client, small, config};
    auto other = Request(objects, "POST", path, body, scope);
    Q4T_CHECK(other.ok());
    const auto other_id = other.value.GetString("id");
    auto check = eval_detail::Read(ObjectKind::kEvalRun, access, other_id);
    for (int i = 0; i < 2; ++i) {
      const auto row = objects.Execute(check, access.deadline);
      Q4T_CHECK(row.ok() &&
                eval_detail::AdvanceRun(objects, access, row.value, &limited)
                    .ok());
    }
    auto failed = Request(objects, "GET", path + "/" + other_id, {}, scope);
    Q4T_CHECK(failed.ok() && failed.value.GetString("status") == "failed" &&
              failed.value.Find("error") &&
              failed.value.Find("error")->GetString("code") ==
                  "eval_sample_too_large");
    Q4T_CHECK(!small.Health().input_memory_rejections && !small.Health().owned);
  }
  auto denied = advance();
  Q4T_CHECK(denied.http_status == 503 &&
            denied.code == "background_input_memory_exhausted" &&
            jobs.Health().input_memory_rejections == 1);
  Q4T_CHECK(!calls && !jobs.Health().owned && !budget->Used() &&
            !clients.Usage(0).data_active &&
            OutputJson(read().value) == OutputJson(previous.value));
  sampling_room = 8ULL << 20;
  Q4T_CHECK(advance().http_status == 202);
  for (int i = 0; jobs.Health().owned && i < 2000; ++i)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(!jobs.Health().owned && calls == 1);
  Q4T_CHECK(advance().ok() && advance().ok());
  auto info = Request(objects, "GET", path + "/" + id, {}, scope);
  Q4T_CHECK(info.ok() && info.value.GetString("status") == "completed" &&
            info.value.Find("result_counts")->GetInt("passed") == 1);
  jobs.RequestStop();
  jobs.Join();
  Q4T_CHECK(calls == 1 && !budget->Used() && !clients.Usage(0).data_active);
  return true;
}

Q4T_TEST(evals_model_samples_bind_one_worker_and_release_parent_and_child) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ClientAdmission clients;
  ChatPlanConfig config;
  config.model = "cpu";
  config.default_max_tokens = 32;
  auto client = clients.RecoveryIdentity(0);
  const std::string scope = "local:anonymous";
  StateAccess access{scope, std::chrono::steady_clock::now() + 20s, {}};
  std::atomic<int> calls{0};
  std::atomic<bool> deliver{false};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ++calls;
    while (!deliver && !job.control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (job.control->Cancelled()) return;
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "157";
    std::string wire;
    if (!job.run->Append(delta, "null", &wire) ||
        !job.run->Finish(false, 0, {5, 0, 2, 0}, std::time(nullptr), &wire).ok())
      throw std::runtime_error("Evaluation sampling fixture");
  });
  eval_detail::SamplingOwner owner{clients, client, jobs, config};
  auto def = Request(objects, "POST", "/v1/evals", kDefinition, scope);
  Q4T_CHECK(def.ok());
  const auto base = "/v1/evals/" + def.value.GetString("id") + "/runs";
  const std::string body = R"({"data_source":{"type":"completions","model":"cpu",
    "input_messages":{"type":"template","template":[{"role":"user","content":"Report {{item.count}}"}]},
    "sampling_params":{"temperature":0,"reasoning_effort":"none"},
    "source":{"type":"file_content","content":[{"item":{"count":157}}]}}})";
  for (const int mode : {0, 1, 2}) {
    const bool cancel = mode == 1;
    const bool private_tools = mode == 2;
    deliver = false;
    auto run = Request(objects, "POST", base,
                       private_tools ? kPrivateSamplingRun : body, scope);
    Q4T_CHECK(run.ok());
    const auto& part = *run.value.Find("data_source")->Find("input_messages")->GetArray("template")->array[0].Find("content");
    Q4T_CHECK(part.GetString("type") == "input_text" &&
              part.GetString("text") ==
                  (private_tools ? "Read receipt" : "Report {{item.count}}"));
    const auto id = run.value.GetString("id");
    const auto path = base + "/" + id;
    ObjectRequest get;
    get.kind = ObjectKind::kEvalRun;
    get.scope = scope;
    get.id = id;
    auto read = [&] { return objects.Execute(get, access.deadline); };
    auto advance = [&] {
      return eval_detail::AdvanceRun(objects, access, read().value, &owner);
    };
    Q4T_CHECK(advance().ok());
    const auto previous = read();
    auto claim = eval_detail::AdvanceRun(objects, access, previous.value, &owner);
    Q4T_CHECK(claim.http_status == 202);
    const auto claimed = read();
    auto data = *claimed.value.Find("data");
    const auto child = data.GetString("pending_response");
    Q4T_CHECK(!child.empty());
    const auto& input = *data.Find("sampling_request");
    Q4T_CHECK(input.GetInt("max_output_tokens") == 32 &&
              input.GetInt("seed", -1) >= 0 &&
              input.GetArray("input")->array[0].GetString("content") ==
                  (private_tools ? "Read receipt" : "Report 157"));
    if (private_tools) {
      Q4T_CHECK(OutputJson(data).find("test-only-private") ==
                std::string::npos);
      auto child_record = ResponsesState(objects).ReadRecord(child, access);
      Q4T_CHECK(child_record.ok() &&
                !child_record.value.GetString("shell_authority").empty());
      Q4T_CHECK(OutputJson(child_record.value).find("test-only-private") ==
                std::string::npos);
    }
    Q4T_CHECK(advance().http_status == 202);
    auto stale = eval_detail::AdvanceRun(objects, access, previous.value, &owner);
    Q4T_CHECK(stale.http_status == 409);
    for (int i = 0; calls < mode + 1 && i < 1000; ++i)
      std::this_thread::sleep_for(1ms);
    Q4T_CHECK(calls == mode + 1);
    if (cancel) {
      // Simulate cancellation while the model owner is unavailable. A later
      // dispatcher observes the durable fence and releases the original child.
      auto unavailable = HandleEval(objects, access, "POST", path + "/cancel", {});
      Q4T_CHECK(unavailable.http_status == 503);
      auto fenced = Request(objects, "GET", path, {}, scope);
      Q4T_CHECK(fenced.ok() && fenced.value.GetString("status") == "canceled");
      Q4T_CHECK(advance().ok());
      Q4T_CHECK(Request(objects, "POST", path + "/cancel", {}, scope).ok());
    } else {
      deliver = true;
      for (int i = 0; jobs.Health().owned && i < 2000; ++i)
        std::this_thread::sleep_for(1ms);
      Q4T_CHECK(!jobs.Health().owned);
      Q4T_CHECK(ResponsesState(objects).Erase(child, access).http_status == 409);
      Q4T_CHECK(advance().ok());
      Q4T_CHECK(advance().ok());
      auto result = Request(objects, "GET", path, {}, scope);
      Q4T_CHECK(result.ok() && result.value.GetString("status") == "completed");
      Q4T_CHECK(result.value.Find("result_counts")->GetInt("passed") == 1);
      auto usage = result.value.GetArray("per_model_usage")->array.front();
      Q4T_CHECK(usage.GetInt("invocation_count") == 1 &&
                usage.GetInt("completion_tokens") == 2 &&
                usage.GetInt("total_tokens") == 7);
      auto outputs = Request(objects, "GET", path + "/output_items", {}, scope);
      Q4T_CHECK(outputs.ok() && outputs.value.GetArray("data")->array.size() == 1);
      const auto& sample = *outputs.value.GetArray("data")->array[0].Find("sample");
      if (private_tools) {
        Q4T_CHECK(!sample.Has("input_tools") &&
                  OutputJson(outputs.value).find("test-only-private") ==
                      std::string::npos);
        Q4T_CHECK(input.GetArray("tools")
                      ->array.front()
                      .Find("container")
                      ->Find("network_policy")
                      ->GetArray("allowed_domains")
                      ->array.front()
                      .str == "receipt.test");
      }
      Q4T_CHECK(sample.GetInt("seed") == input.GetInt("seed") &&
                sample.GetInt("max_completion_tokens") == 32);
    }
    if (private_tools)
      Q4T_CHECK(!read().value.Find("data")->Has("sampling_tool_credentials"));
    Q4T_CHECK(!read().value.Find("data")->Has("pending_response"));
    Q4T_CHECK(ResponsesState(objects).Retrieve(child, access).http_status == 404);
    Q4T_CHECK(Request(objects, "DELETE", path, {}, scope).ok());
  }
  return true;
}

Q4T_TEST(
    evals_python_grades_use_isolated_worker_and_preserve_invalid_outcomes) {
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 12s, {}};
  auto row = Object({{"item", Object({{"expected", String("157")}})},
                     {"sample", Object({{"output_text", String("157")}})}});
  auto grade = [&](std::string source) {
    auto python = Object({{"type", String("python")},
                          {"name", String("project")},
                          {"source", String(source)},
                          {"pass_threshold", Number(0)}});
    return eval_detail::GradePython(python, row, access);
  };
  auto passed = grade(
      "def grade(sample,item):\n print('unrelated output')\n return 0.75 if "
      "sample['output_text']==item['expected'] else 0.25");
  Q4T_CHECK(passed.ok() && passed.value.GetBool("passed") &&
            passed.value.GetNumber("score") == 0.75 &&
            !passed.value.Has("error"));
  for (const auto* source :
       {"def grade(sample,item):\n return float('nan')",
        "def grade(sample,item):\n raise ValueError('bad row')",
        "def grade(sample,item):\n return '1'"}) {
    auto invalid = grade(source);
    Q4T_CHECK(invalid.ok() && invalid.value.GetNumber("score") == 0 &&
              !invalid.value.GetBool("passed") &&
              invalid.value.Find("error")->GetString("code") ==
                  "invalid_python_grade");
  }
  return true;
}

Q4T_TEST(evals_interrupted_text_replays_once_with_original_input_and_seed) {
  for (const std::string mode : {"resume", "exhaust", "explicit", "tools", "cancel_parent", "drain_race"}) {
    Fixture fixture;
    ClientAdmission clients;
    auto identity = clients.RecoveryIdentity(0);
    ChatPlanConfig config;
    config.model = "cpu";
    config.structured = true;
    config.default_max_tokens = 32;
    StateAccess access{"local:anonymous",
                       std::chrono::steady_clock::now() + 10s, {}};
    ObjectRequest parent;
    parent.kind = ObjectKind::kEvalRun;
    parent.scope = access.scope;
    std::string path, first_id, frozen;
    std::atomic<unsigned> calls{0};
    for (unsigned attempt = 0; attempt < 2; ++attempt) {
      ObjectStore objects(fixture.options);
      ResponsesJobs jobs(objects, {}, [&](auto& job) {
        ++calls;
        if (!attempt && mode == "drain_race") {
          ResponsesExecution::ObserveError(job.run.get(), 503,
              "client minute quota unavailable", "service_draining");
          return;
        }
        if (!attempt || mode == "exhaust") {
          while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
          return;
        }
        ResponseDelta delta;
        delta.kind = ResponseDelta::Kind::kContent;
        delta.text = "157";
        std::string wire;
        if (!job.run->Append(delta, "null", &wire) ||
            !job.run->Finish(false, 0, {5, 0, 2, 0}, std::time(nullptr),
                             &wire).ok())
          throw std::runtime_error("Evaluation retry fixture");
      });
      eval_detail::SamplingOwner owner{clients, identity, jobs, config};
      auto read = [&] { return objects.Execute(parent, access.deadline); };
      auto step = [&] {
        return eval_detail::AdvanceRun(objects, access, read().value, &owner);
      };
      if (!attempt) {
        auto def = Request(objects, "POST", "/v1/evals", kDefinition, access.scope);
        Q4T_CHECK(def.ok());
        const auto collection = "/v1/evals/" + def.value.GetString("id") + "/runs";
        std::string params = mode == "tools" ?
            R"("tools":[{"type":"function","function":{"name":"lookup","parameters":{"type":"object","properties":{}}}}],)" : "";
        auto run = Request(objects, "POST", collection,
            R"({"data_source":{"type":"completions","model":"cpu","input_messages":{"type":"template","template":[{"role":"user","content":"Report {{item.count}}"}]},"sampling_params":{)" +
            params + R"("temperature":0},"source":{"type":"file_content","content":[{"item":{"count":157}}]}}})",
            access.scope);
        Q4T_CHECK(run.ok());
        parent.id = run.value.GetString("id");
        path = collection + "/" + parent.id;
        Q4T_CHECK(step().ok());
      }
      const auto submitted = step();
      Q4T_CHECK(submitted.http_status == 202);
      const auto claimed = read();
      const auto& data = *claimed.value.Find("data");
      const auto child = data.GetString("pending_response");
      const auto* request = data.Find("sampling_request");
      Q4T_CHECK(!child.empty() && request);
      if (!attempt) {
        first_id = child;
        frozen = EncodeSchemaJson(*request);
      } else {
        Q4T_CHECK(first_id != child && EncodeSchemaJson(*request) == frozen &&
                  data.GetInt("interruption_retries") == 1);
      }
      for (int i = 0; calls != attempt + 1 && i < 1000; ++i)
        std::this_thread::sleep_for(1ms);
      Q4T_CHECK(calls == attempt + 1);
      if (mode == "explicit") Q4T_CHECK(jobs.Cancel(child, access).ok());
      if ((attempt && mode == "resume") || mode == "drain_race")
        for (int i = 0; jobs.Health().owned && i < 2000; ++i)
          std::this_thread::sleep_for(1ms);
      jobs.RequestStop();
      jobs.Join();
      Q4T_CHECK(step().ok());
      const auto saved = read();
      const auto& state = *saved.value.Find("data");
      if (mode == "explicit" || mode == "tools" || (attempt && mode == "exhaust")) {
        Q4T_CHECK(state.Find("resource")->GetString("status") == "failed");
        Q4T_CHECK(step().ok() && calls == attempt + 1);
        break;
      }
      if (!attempt) {
        Q4T_CHECK(!state.Has("pending_response") && state.Has("pending_input") &&
                  state.GetInt("row") == 0 && state.GetInt("interruption_retries") == 1);
        Q4T_CHECK(ResponsesState(objects).Retrieve(child, access).http_status == 404);
        if (mode == "cancel_parent") {
          auto stopped = Request(objects, "POST", path + "/cancel", {}, access.scope);
          Q4T_CHECK(stopped.ok() && stopped.value.GetString("status") == "canceled" &&
                    !read().value.Find("data")->Has("pending_input"));
          Q4T_CHECK(step().ok() && calls == 1);
          break;
        }
      } else {
        Q4T_CHECK(step().ok());
        auto result = Request(objects, "GET", path, {}, access.scope);
        Q4T_CHECK(result.ok() && result.value.GetString("status") == "completed" &&
                  result.value.Find("result_counts")->GetInt("passed") == 1);
      }
    }
  }
  return true;
}

Q4T_TEST(evals_frozen_service_preserves_queued_model_job_and_accepts_cancel) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  GatewayClientPolicy policy;
  policy.version = 3;
  policy.gateway_token = std::string(64, 'a');
  policy.sha256 = std::string(64, 'b');
  policy.clients.push_back({"alpha", 2, 1, 1024, 64, 65536, 30, 6000});
  ClientAdmission retiring;
  Q4T_CHECK(retiring.Configure(policy) && retiring.EnableRateRecovery() &&
            retiring.RestoreRates(nullptr, std::string(64, '1')));
  ChatPlanConfig config;
  config.model = "cpu";
  ResponsesJobs jobs(objects, {}, [](auto&) { throw std::logic_error("unexpected model callback"); });
  auto alpha = retiring.RecoveryIdentity(0);
  eval_detail::SamplingOwner owner{retiring, alpha, jobs, config};
  StateAccess access{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  auto def = Request(objects, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(def.ok());
  auto path = "/v1/evals/" + def.value.GetString("id") + "/runs";
  auto run = Request(objects, "POST", path, R"({"data_source":{"type":"completions","model":"cpu",
    "source":{"type":"file_content","content":[{"item":{"count":157}}]}}})");
  Q4T_CHECK(run.ok());
  ObjectRequest get;
  get.kind = ObjectKind::kEvalRun;
  get.scope = access.scope;
  get.id = run.value.GetString("id");
  auto old = objects.Execute(get, access.deadline);
  ClientRateState checkpoint;
  Q4T_CHECK(retiring.FreezeRates(&checkpoint));
  for (int i = 0; i < 3; ++i)
    Q4T_CHECK(eval_detail::AdvanceRun(objects, access, old.value, &owner).http_status == 202);
  auto current = objects.Execute(get, access.deadline);
  Q4T_CHECK(EncodeSchemaJson(current.value) == EncodeSchemaJson(old.value) &&
            jobs.Health().owned == 0);
  const auto detail = path + "/" + get.id;
  Q4T_CHECK(IsCancellationRequest("POST", detail));
  Q4T_CHECK(!IsCancellationRequest("GET", detail));
  Q4T_CHECK(Request(objects, "POST", detail, "{}", "client:peer").http_status == 404);
  Q4T_CHECK(Request(objects, "POST", detail, R"({"status":"canceled"})").http_status == 400);
  Q4T_CHECK(Request(objects, "POST", detail + "?bad=1").http_status == 400);
  Q4T_CHECK(Request(objects, "GET", detail).value.GetString("status") == "queued");
  auto canceled = Request(objects, "POST", detail, "{}");
  Q4T_CHECK(canceled.ok() && canceled.value.GetString("status") == "canceled");
  auto repeated = Request(objects, "POST", detail + "/cancel");
  Q4T_CHECK(repeated.ok() && repeated.value.GetString("id") == get.id &&
            repeated.value.GetString("status") == "canceled");
  return true;
}

Q4T_TEST(evals_concurrent_cancel_routes_return_the_same_owned_run) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto definition = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(definition.ok());
  const auto runs =
      "/v1/evals/" + definition.value.GetString("id") + "/runs";
  auto run = Request(store, "POST", runs, R"({"data_source":{"type":"jsonl",
    "source":{"type":"file_content","content":[
      {"item":{"count":1},"sample":{"output_text":"1"}}]}}})");
  Q4T_CHECK(run.ok());
  const auto id = run.value.GetString("id");
  const auto detail = runs + "/" + id;
  std::array<ObjectReply, 4> replies;
  std::barrier start(replies.size());
  std::vector<std::jthread> clients;
  for (size_t i = 0; i < replies.size(); ++i) {
    clients.emplace_back([&, i] {
      start.arrive_and_wait();
      replies[i] = Request(store, "POST", i % 2 ? detail + "/cancel" : detail);
    });
  }
  clients.clear();  // Join all writers before inspecting their responses.
  for (const auto& reply : replies) {
    Q4T_CHECK(reply.http_status == 200 && reply.ok());
    Q4T_CHECK(reply.value.GetString("id") == id);
    Q4T_CHECK(reply.value.GetString("status") == "canceled");
  }
  Q4T_CHECK(Request(store, "POST", detail, {}, "client:beta").http_status ==
            404);
  Q4T_CHECK(Request(store, "GET", detail).value.GetString("status") ==
            "canceled");
  return true;
}

Q4T_TEST(evals_model_graders_resume_without_replacing_the_original_sample) {
  Fixture f;
  std::string eval, id;
  std::atomic<int> calls{0};
  std::atomic<bool> saw_unit_range{false}, saw_custom_range{false};
  for (int phase = 0; phase < 2; ++phase) {
    ObjectStore store(f.options);
    ClientAdmission clients;
    ChatPlanConfig config;
    config.model = "cpu";
    config.structured = true;
    auto identity = clients.RecoveryIdentity(0);
    StateAccess auth{
        "local:anonymous", std::chrono::steady_clock::now() + 10s, {}};
    ResponsesJobs jobs(store, {}, [&](auto& job) {
      const auto* format =
          job.run->Envelope().options.Find("text")->Find("format");
      ++calls;
      ResponseDelta delta;
      delta.kind = ResponseDelta::Kind::kContent;
      if (format->GetString("name") == "eval_label") {
        delta.text = R"({"label":"right"})";
      } else {
        const auto& score =
            *format->Find("schema")->Find("properties")->Find("result");
        const auto low = score.GetNumber("minimum", -100);
        const auto high = score.GetNumber("maximum", 100);
        if (low == 0 && high == 1) saw_unit_range = true;
        if (low == -3.5 && high == 2) saw_custom_range = true;
        delta.text = low == -3.5 ? R"({"result":2,"steps":[]})"
                                 : R"({"result":0.75,"steps":[]})";
      }
      std::string wire;
      if (!job.run->Append(delta, "null", &wire) ||
          !job.run->Finish(false, 0, {4, 0, 2, 0}, std::time(nullptr), &wire)
               .ok())
        throw std::runtime_error("Model grader fixture");
    });
    eval_detail::SamplingOwner owner{clients, identity, jobs, config};
    if (!phase) {
      auto definition = Request(store, "POST", "/v1/evals", R"({
        "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
        "testing_criteria":[{"type":"label_model","model":"cpu","name":"Classify",
          "input":[{"role":"user","content":"Read {{sample.output_text}}"}],
          "labels":["right","wrong"],"passing_labels":["right"]},
          {"type":"score_model","model":"cpu","name":"Rate",
          "input":[{"role":"user","content":"Rate {{sample.output_text}}"}],
          "pass_threshold":0.75000000000000001,"sampling_params":{"max_completions_tokens":48,"seed":15}},
          {"type":"score_model","model":"cpu","name":"Signed scale",
          "input":[{"role":"user","content":"Rate {{sample.output_text}}"}],
          "range":[-3.5,2],"pass_threshold":1}]})",
                                auth.scope);
      Q4T_CHECK(definition.ok());
      eval = "/v1/evals/" + definition.value.GetString("id") + "/runs";
      auto run = Request(store, "POST", eval,
                         R"({"data_source":{"type":"jsonl","source":{
        "type":"file_content","content":[{"item":{},"sample":{"output_text":"157"}}]}}})",
                         auth.scope);
      Q4T_CHECK(run.ok());
      id = run.value.GetString("id");
    }
    ObjectRequest get;
    get.kind = ObjectKind::kEvalRun;
    get.id = id;
    get.scope = auth.scope;
    bool reached = false;
    for (int step = 0; step < 1600 && !reached; ++step) {
      auto record = store.Execute(get, auth.deadline);
      Q4T_CHECK(record.ok());
      const auto& data = *record.value.Find("data");
      if (!phase) {
        const auto* grades = data.Find("model_results");
        reached = grades && grades->Has("0") && !data.Has("pending_response");
      } else {
        reached = data.Find("resource")->GetString("status") == "completed";
      }
      if (!reached) {
        auto advanced =
            eval_detail::AdvanceRun(store, auth, record.value, &owner);
        Q4T_CHECK(advanced.ok());
        std::this_thread::sleep_for(1ms);
      }
    }
    Q4T_CHECK(reached && calls == (phase ? 3 : 1));
    if (phase) {
      Q4T_CHECK(saw_unit_range && saw_custom_range);
      const auto path = eval + "/" + id;
      const auto final = Request(store, "GET", path, {}, auth.scope);
      Q4T_CHECK(final.ok() &&
                final.value.Find("result_counts")->GetInt("failed") == 1);
      const auto& usage = final.value.GetArray("per_model_usage")->array[0];
      Q4T_CHECK(usage.GetInt("invocation_count") == 3 &&
                usage.GetInt("total_tokens") == 18);
      auto page = Request(store, "GET", path + "/output_items", {}, auth.scope);
      Q4T_CHECK(page.ok() && page.value.GetArray("data")->array.size() == 1);
      const auto& row = page.value.GetArray("data")->array[0];
      Q4T_CHECK(row.Find("sample")->GetArray("output")->array[0].GetString(
                    "content") == "157");
      const auto& scores = row.GetArray("results")->array;
      Q4T_CHECK(scores.size() == 3 && scores[0].GetInt("score") == 1 &&
                scores[0].Find("sample")->GetString("label") == "right" &&
                scores[1].GetNumber("score") == 0.75 &&
                !scores[1].GetBool("passed") &&
                scores[2].GetNumber("score") == 2 &&
                scores[2].GetBool("passed"));
    }
  }
  return true;
}

Q4T_TEST(evals_label_selection_is_checked_before_saving_or_starting_a_run) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  Json input;
  Q4T_CHECK(io::ParseJson(R"({
    "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
    "testing_criteria":[{"type":"string_check","name":"Copy","input":"a",
      "operation":"eq","reference":"a"},{"type":"label_model","name":"Review",
      "model":"cpu","input":[{"role":"user","content":"Classify"}]}]})",
                          &input));
  auto& grader = Field(input, "testing_criteria").array[1];
  const auto labels = Array({String("review"), String("OK"), String("通过")});
  struct Example {
    Json labels;
    Json passing;
    const char* field;
  };
  for (const auto& example :
       {Example{Array(), Array(), "labels"},
        Example{labels, Array({String("OK"), String("ok")}),
                "passing_labels"}}) {
    Set(&grader, "labels", example.labels);
    Set(&grader, "passing_labels", example.passing);
    auto reply = Request(store, "POST", "/v1/evals", OutputJson(input));
    Q4T_CHECK(reply.http_status == 400 && reply.code == "invalid_request" &&
              reply.value.GetString("param") ==
                  std::string("testing_criteria[1].") + example.field);
  }
  const auto empty = Request(store, "GET", "/v1/evals");
  Q4T_CHECK(empty.ok() && empty.value.GetArray("data")->array.empty());
  Set(&grader, "labels", labels);
  std::string id;
  for (const auto& passing : {Array(), Array({String("通过"), String("OK")})}) {
    Set(&grader, "passing_labels", passing);
    const auto reply = Request(store, "POST", "/v1/evals", OutputJson(input));
    Q4T_CHECK(reply.http_status == 201);
    id = reply.value.GetString("id");
    auto detail = Request(store, "GET", "/v1/evals/" + id);
    Q4T_CHECK(detail.ok() &&
              OutputJson(*detail.value.Find("testing_criteria")) ==
                  OutputJson(*input.Find("testing_criteria")));
  }

  ObjectRequest get;
  get.kind = ObjectKind::kEval;
  get.scope = "client:alpha";
  get.id = id;
  const auto deadline = std::chrono::steady_clock::now() + 10s;
  const auto row = store.Execute(get, deadline);
  Q4T_CHECK(row.ok());
  auto legacy = get;
  legacy.operation = ObjectOperation::kPut;
  legacy.expected_revision = row.value.GetInt("revision");
  legacy.data = *row.value.Find("data");
  auto& saved = Field(Field(legacy.data, "resource"), "testing_criteria");
  Set(&saved.array[1], "passing_labels", Array({String("unknown")}));
  Q4T_CHECK(store.Execute(legacy, deadline).ok());
  const auto before = store.Execute(get, deadline);
  const auto path = "/v1/evals/" + id;
  const auto body = R"({"data_source":{"type":"jsonl","source":{
    "type":"file_content","content":[{"item":{},"sample":{"output_text":"OK"}}]}}})";
  Q4T_CHECK(
      Request(store, "POST", path + "/runs", body, "client:beta").http_status ==
      404);
  auto rejected = Request(store, "POST", path + "/runs", body);
  Q4T_CHECK(rejected.http_status == 400 && rejected.code == "invalid_request" &&
            rejected.value.GetString("param") ==
                "testing_criteria[1].passing_labels");
  auto after = store.Execute(get, deadline);
  Q4T_CHECK(before.ok() && after.ok() &&
            OutputJson(before.value) == OutputJson(after.value));
  auto runs = Request(store, "GET", path + "/runs");
  Q4T_CHECK(runs.ok() && runs.value.GetArray("data")->array.empty());
  Q4T_CHECK(Request(store, "GET", path).ok());
  return true;
}

Q4T_TEST(evals_score_range_rejects_invalid_definitions_before_storage) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  Json input;
  Q4T_CHECK(io::ParseJson(R"({
    "data_source_config":{"type":"logs"},
    "testing_criteria":[{"type":"string_check","name":"Copy","input":"a",
      "operation":"eq","reference":"a"},{"type":"score_model","name":"Score",
      "model":"cpu","input":[{"role":"user","content":"Rate the sample"}]}]
  })",
                          &input));
  auto& criterion = Field(input, "testing_criteria").array[1];
  for (const auto& range :
       {Array(), Array({Number(0)}), Array({Number(0), Number(1), Number(2)}),
        Array({Number(1), Number(-1)})}) {
    Set(&criterion, "range", range);
    const auto invalid = Request(store, "POST", "/v1/evals", OutputJson(input));
    Q4T_CHECK(invalid.http_status == 400 &&
              invalid.value.GetString("param") == "testing_criteria[1].range");
  }
  const auto empty = Request(store, "GET", "/v1/evals");
  Q4T_CHECK(empty.ok() && empty.value.GetArray("data")->array.empty());
  Json singleton;
  Q4T_CHECK(io::ParseJson("[-0.5,-0.5]", &singleton, true));
  Set(&criterion, "range", singleton);
  const auto valid = Request(store, "POST", "/v1/evals", OutputJson(input));
  Q4T_CHECK(valid.http_status == 201);
  const auto reopened =
      Request(store, "GET", "/v1/evals/" + valid.value.GetString("id"));
  Q4T_CHECK(reopened.ok() &&
            OutputJson(*reopened.value.Find("testing_criteria")) ==
                OutputJson(*input.Find("testing_criteria")));
  return true;
}

Q4T_TEST(evals_run_rejects_an_inverted_range_saved_by_an_older_server) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto created = Request(store, "POST", "/v1/evals", R"({
    "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
    "testing_criteria":[{"type":"string_check","name":"Copy","input":"a",
      "operation":"eq","reference":"a"},{"type":"score_model","name":"Score",
      "model":"cpu","input":[{"role":"user","content":"Grade"}]}]})");
  Q4T_CHECK(created.http_status == 201);
  ObjectRequest get;
  get.kind = ObjectKind::kEval;
  get.scope = "client:alpha";
  get.id = created.value.GetString("id");
  const auto deadline = std::chrono::steady_clock::now() + 10s;
  auto original = store.Execute(get, deadline);
  Q4T_CHECK(original.ok());
  auto legacy = get;
  legacy.operation = ObjectOperation::kPut;
  legacy.expected_revision = original.value.GetInt("revision");
  legacy.data = *original.value.Find("data");
  auto& resource = Field(legacy.data, "resource");
  auto& criterion = Field(resource, "testing_criteria").array[1];
  Set(&criterion, "range", Array({Number(2), Number(-1)}));
  Q4T_CHECK(store.Execute(legacy, deadline).ok());
  const auto before = store.Execute(get, deadline);
  const auto path = "/v1/evals/" + get.id;
  const auto body = R"({"data_source":{"type":"jsonl","source":{
    "type":"file_content","content":[{"item":{},"sample":{"output_text":"700"}}]}}})";
  Q4T_CHECK(
      Request(store, "POST", path + "/runs", body, "client:beta").http_status ==
      404);
  const auto rejected = Request(store, "POST", path + "/runs", body);
  Q4T_CHECK(rejected.http_status == 400 && rejected.code == "invalid_request" &&
            rejected.value.GetString("param") == "testing_criteria[1].range");
  const auto after = store.Execute(get, deadline);
  Q4T_CHECK(before.ok() && after.ok() &&
            before.value.GetInt("revision") == after.value.GetInt("revision"));
  const auto runs = Request(store, "GET", path + "/runs");
  Q4T_CHECK(runs.ok() && runs.value.GetArray("data")->array.empty());
  Q4T_CHECK(Request(store, "GET", path).ok());
  Q4T_CHECK(Request(store, "DELETE", path).ok());
  return true;
}

Q4T_TEST(evals_run_freezes_effective_score_ranges_and_preserves_definition) {
  Fixture fixture;
  ObjectRequest get;
  get.kind = ObjectKind::kEvalRun;
  get.scope = "client:alpha";
  std::string path;
  Json criteria;
  {
    ObjectStore store(fixture.options);
    const auto eval = Request(store, "POST", "/v1/evals", R"({
      "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
      "testing_criteria":[{"type":"score_model","name":"Unit","model":"cpu",
        "input":[{"role":"user","content":"Grade"}]},
        {"type":"score_model","name":"Exact","model":"cpu",
        "input":[{"role":"user","content":"Grade"}],
        "range":[1.00000000000000001,1.00000000000000002]},
        {"type":"string_check","name":"Copy","input":"a","operation":"eq",
        "reference":"a"}]})");
    Q4T_CHECK(eval.http_status == 201);
    path = "/v1/evals/" + eval.value.GetString("id");
    criteria = *eval.value.Find("testing_criteria");
    auto run = Request(store, "POST", path + "/runs", R"({
      "data_source":{"type":"jsonl","source":{"type":"file_content",
      "content":[{"item":{},"sample":{"output_text":"700"}}]}}})");
    Q4T_CHECK(run.http_status == 201);
    get.id = run.value.GetString("id");
  }
  ObjectStore store(fixture.options);
  const auto public_eval = Request(store, "GET", path);
  Q4T_CHECK(public_eval.ok() && !criteria.array[0].Has("range") &&
            OutputJson(*public_eval.value.Find("testing_criteria")) ==
                OutputJson(criteria));
  const auto row = store.Execute(get, std::chrono::steady_clock::now() + 10s);
  Q4T_CHECK(row.ok());
  const auto* saved = row.value.Find("data")->GetArray("criteria");
  Q4T_CHECK(saved && saved->array.size() == 3);
  Set(&criteria.array[0], "range", Array({Number(0), Number(1)}));
  Q4T_CHECK(OutputJson(*saved) == OutputJson(criteria));
  Q4T_CHECK(OutputJson(*saved->array[1].Find("range")) ==
            "[1.00000000000000001,1.00000000000000002]");
  return true;
}

Q4T_TEST(evals_restore_checks_an_unpublished_model_score_without_resampling) {
  StateAccess auth{"client:alpha", std::chrono::steady_clock::now() + 15s, {}};
  struct Case {
    const char* spelling;
    bool outside;
    bool passes;
  };
  for (const auto& [spelling, outside, passes] :
       {Case{"-0.125", true, false}, Case{"0", false, false},
        Case{"0.49999999999999999", false, false}, Case{"0.5", false, true},
        Case{"1", false, true}, Case{"1.00000000000000001", true, false}}) {
    Json score;
    Q4T_CHECK(io::ParseJson(spelling, &score, true));
    Fixture fixture;
    std::string path;
    ObjectRequest get;
    get.kind = ObjectKind::kEvalRun;
    get.scope = auth.scope;
    {
      ObjectStore store(fixture.options);
      const auto eval = Request(store, "POST", "/v1/evals", R"({
        "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
        "testing_criteria":[{"type":"score_model","model":"cpu","name":"Score",
          "input":[{"role":"user","content":"Rate the sample"}]}]})");
      Q4T_CHECK(eval.ok());
      const auto runs = "/v1/evals/" + eval.value.GetString("id") + "/runs";
      const auto run = Request(store, "POST", runs, R"({"data_source":{
        "type":"jsonl","source":{"type":"file_content","content":[
        {"item":{},"sample":{"output_text":"157"}}]}}})");
      Q4T_CHECK(run.ok());
      get.id = run.value.GetString("id");
      path = runs + "/" + get.id;
      auto row = store.Execute(get, auth.deadline);
      Q4T_CHECK(row.ok() &&
                eval_detail::AdvanceRun(store, auth, row.value).ok());
      row = store.Execute(get, auth.deadline);
      Q4T_CHECK(row.ok());
      auto checkpoint = get;
      checkpoint.operation = ObjectOperation::kPut;
      checkpoint.expected_revision = row.value.GetInt("revision");
      checkpoint.data = *row.value.Find("data");
      Set(&checkpoint.data, "grading_row",
          Object({{"item", Object()},
                  {"sample", Object({{"output_text", String("157")}})}}));
      auto grade =
          Object({{"name", String("Score")},
                  {"type", String("score_model")},
                  {"score", score},
                  {"passed", Boolean(score.number >= 0.5)},
                  {"sample", Object({{"result", score}, {"steps", Array()}})}});
      Set(&checkpoint.data, "model_results", Object({{"0", std::move(grade)}}));
      Q4T_CHECK(store.Execute(checkpoint, auth.deadline).ok());
    }
    ObjectStore store(fixture.options);
    for (int step = 0; step < 2; ++step) {
      auto row = store.Execute(get, auth.deadline);
      Q4T_CHECK(row.ok() &&
                eval_detail::AdvanceRun(store, auth, row.value).ok());
    }
    const auto run = Request(store, "GET", path);
    const auto page = Request(store, "GET", path + "/output_items");
    Q4T_CHECK(run.ok() && run.value.GetString("status") == "completed" &&
              page.ok() && page.value.GetArray("data")->array.size() == 1);
    const auto& row = page.value.GetArray("data")->array.front();
    const auto& counts = *run.value.Find("result_counts");
    Q4T_CHECK(counts.GetInt("errored") == 0 &&
              counts.GetInt("failed") == !passes);
    const auto& results = row.GetArray("results")->array;
    Q4T_CHECK(results.size() == 1);
    if (outside) {
      Q4T_CHECK(row.GetString("status") == "fail" &&
                !results.front().GetBool("passed") &&
                results.front().GetNumber("score", -1) == 0 &&
                results.front().Has("error") &&
                results.front().Find("error")->GetString("code") ==
                    "invalid_request");
    } else {
      Q4T_CHECK(row.GetString("status") == (passes ? "pass" : "fail") &&
                !results.front().Has("error") &&
                results.front().GetNumber("score", -1) == score.number);
    }
  }
  return true;
}

Q4T_TEST(evals_python_compares_the_returned_decimal_and_defaults_to_half) {
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  auto grader =
      Object({{"type", String("python")},
              {"name", String("Python")},
              {"source", String("def grade(sample,item):\n return 0.5")}});
  auto grade = [&] {
    return eval_detail::GradePython(grader, Object({{"item", Object()}}),
                                    access);
  };
  const auto implicit = grade();
  Q4T_CHECK(implicit.ok() && implicit.value.GetBool("passed"));
  for (const auto* text :
       {"5e-1", "0.49999999999999999", "0.50000000000000001"}) {
    Json threshold;
    Q4T_CHECK(io::ParseJson(text, &threshold, true));
    Set(&grader, "pass_threshold", threshold);
    const auto result = grade();
    Q4T_CHECK(result.ok() && result.value.GetNumber("score") == 0.5 &&
              result.value.GetBool("passed") ==
                  (threshold.str != "0.50000000000000001"));
  }
  return true;
}

Q4T_TEST(evals_similarity_compares_the_decimal_score_including_meteor) {
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  for (const auto* metric : {"fuzzy_match", "rouge_l", "meteor"}) {
    const bool meteor = std::string_view(metric) == "meteor";
    const bool fuzzy = std::string_view(metric) == "fuzzy_match";
    const std::string score = meteor ? "0.9375" : "0.5";
    for (bool above : {false, true}) {
      Json threshold;
      Q4T_CHECK(io::ParseJson(score + (above ? "00000000000000001" : "0"),
                              &threshold, true));
      auto criterion = Object({{"type", String("text_similarity")},
                               {"name", String(metric)},
                               {"evaluation_metric", String(metric)},
                               {"input", String(meteor  ? "blue car"
                                                : fuzzy ? "ab"
                                                        : "a b")},
                               {"reference", String(meteor  ? "blue auto"
                                                    : fuzzy ? "ac"
                                                            : "a c")},
                               {"pass_threshold", threshold}});
      size_t bytes = 65536, work = 65536;
      auto result = eval_detail::GradeSimilarity(criterion, Object(), &bytes,
                                                 &work, access);
      Q4T_CHECK(result.ok() &&
                OutputJson(*result.value.Find("score")) == score &&
                result.value.GetBool("passed") == !above);
    }
  }
  return true;
}

Q4T_TEST(evals_meteor_native_lexicon_lowercase_and_stems) {
  Q4T_CHECK(meteor::Lower(U"İ ΟΣ ΟΣ\u0301Ι ẞ") == U"i\u0307 ος οσ\u0301ι ß");
  Q4T_CHECK(meteor::Stem(U"dying") == U"die");
  Q4T_CHECK(meteor::Stem(U"skies") == U"sky");
  Q4T_CHECK(meteor::Stem(U"relational") == U"relat");
  Q4T_CHECK(meteor::Stem(U"hopping") == U"hop");
  Q4T_CHECK(meteor::Stem(U"buzzing") == U"buzz");
  Q4T_CHECK(meteor::Stem(U"a*ding") == U"ad");
  Q4T_CHECK(meteor::Stem(U"a*ded") == U"ad");
  Q4T_CHECK(meteor::Stem(U"b*ding") == U"b*ding");
  Q4T_CHECK(meteor::Grade("a*ding", "ad", 139).score == 0.5);
  Q4T_CHECK(meteor::Stem(U"running") == U"run");
  Q4T_CHECK(meteor::Grade("project plan 231", "project design 231", 2048)
                .score == 0.9814814814814815);
  Q4T_CHECK(meteor::Grade("project paths 231", "231 project paths", 2048)
                .score == 0.8518518518518519);
  Q4T_CHECK(meteor::Grade("a b a", "a a b", 2048).score == 0.5);
  return true;
}

Q4T_TEST(evals_meteor_native_cost_limits_and_invalid_utf8) {
  auto grade = meteor::Grade("Σ\x1c猫", "σ 猫", 274);
  Q4T_CHECK(!grade.over_budget && grade.work == 274 && grade.score == 0.9375);
  grade = meteor::Grade("Σ\x1c猫", "σ 猫", 273);
  Q4T_CHECK(grade.over_budget && grade.work == 0);
  Q4T_CHECK(meteor::Grade("", "", 0).score == 0);
  Q4T_CHECK(!meteor::Grade(std::string(256, 'x'), "", 512).over_budget);
  Q4T_CHECK(meteor::Grade(std::string(257, 'x'), "", 512).over_budget);
  std::string words;
  for (int i = 0; i < 65536; ++i) words += "a ";
  Q4T_CHECK(!meteor::Grade(words, "", 1 << 23).over_budget);
  Q4T_CHECK(meteor::Grade(words + "a", "", 1 << 23).over_budget);
  try {
    (void)meteor::Grade("\xf4\x90\x80\x80", "", 1000);
    return false;
  } catch (const std::invalid_argument&) {
    return true;
  }
}

Q4T_TEST(evals_meteor_uses_scoped_lexical_worker_and_row_budget) {
  auto compare = [](std::string candidate, std::string reference, size_t& work,
                    bool cancelled = false) {
    auto grader = Object({{"name", String("lexical")},
                          {"evaluation_metric", String("meteor")},
                          {"input", String(std::move(candidate))},
                          {"reference", String(std::move(reference))}});
    size_t bytes = 65536;
    return eval_detail::GradeSimilarity(
        grader, Object(), &bytes, &work,
        {"alpha", std::chrono::steady_clock::now() + std::chrono::seconds(10),
         [cancelled] { return cancelled; }});
  };
  size_t work = 65536;
  auto result = compare("blue car", "blue auto", work);
  Q4T_CHECK(result.ok());
  Q4T_CHECK(result.value.GetNumber("score") == 0.9375);
  Q4T_CHECK(work < 65536);
  result = compare("a*ded", "ad", work);
  Q4T_CHECK(result.ok() && result.value.GetNumber("score") == 0.5);
  result = compare("green river", "blue auto", work);
  Q4T_CHECK(result.ok() && result.value.GetNumber("score") == 0);
  result = compare("blue car", "blue auto", work, true);
  Q4T_CHECK(result.http_status == 499);
  work = 1;
  Q4T_CHECK(compare("blue car", "blue auto", work).http_status == 413 &&
            work == 1);
  return true;
}

Q4T_TEST(evals_text_similarity_matches_independent_lexical_oracles) {
  const auto row =
      Object({{"item", Object({{"reference", String("a b a b b c d")}})},
              {"sample", Object({{"output_text", String("a b a b c d")}})}});
  auto grade = [&](std::string metric, std::string input, std::string reference,
                   size_t work = 8 * 1024 * 1024) {
    size_t bytes = 1 << 20;
    auto threshold = Number(0);
    threshold.str.clear();
    threshold.number = 0.5;
    return eval_detail::GradeSimilarity(
        Object({{"name", String("comparison")},
                {"evaluation_metric", String(metric)},
                {"input", String(input)},
                {"reference", String(reference)},
                {"pass_threshold", std::move(threshold)}}),
        row, &bytes, &work, {});
  };
  // RapidFuzz normalized Indel, NLTK sentence BLEU/GLEU and Google rouge-score.
  for (const auto& [metric, expected] : std::array{
           std::pair{"fuzzy_match", 0.9166666666666665},
           std::pair{"bleu", 0.5985529678206387},
           std::pair{"gleu", 0.6818181818181818},
           std::pair{"rouge_1", 0.923076923076923},
           std::pair{"rouge_2", 0.9090909090909091},
           std::pair{"rouge_3", 0.6666666666666665},
           std::pair{"rouge_4", 0.28571428571428575}, std::pair{"rouge_5", 0.0},
           std::pair{"rouge_l", 0.923076923076923}}) {
    auto result = grade(metric, "{{sample.output_text}}", "{{item.reference}}");
    Q4T_CHECK(result.ok() &&
              std::abs(result.value.GetNumber("score") - expected) < 1e-12);
    Q4T_CHECK(result.value.GetBool("passed") == (expected >= 0.5));
  }
  Q4T_CHECK(
      std::abs(
          grade("fuzzy_match", "🍎甲乙", "🍎乙甲").value.GetNumber("score") -
          2.0 / 3.0) < 1e-12);
  Q4T_CHECK(grade("fuzzy_match", "", "").value.GetNumber("score") == 1.0);
  Q4T_CHECK(grade("rouge_l", "", "").value.GetNumber("score") == 0);
  Q4T_CHECK(
      grade("rouge_1", "RED, blue!", "red BLUE").value.GetNumber("score") == 1);
  Q4T_CHECK(grade("fuzzy_match", std::string(4096, 'x'), std::string(4096, 'y'),
                  16384)
                .http_status == 413);
  Q4T_CHECK(grade("fuzzy_match", "{{item.missing}}", "text").http_status ==
            400);
  return true;
}

Q4T_TEST(evals_string_grader_resolves_dataset_once_and_folds_unicode) {
  const auto row = Object(
      {{"sample", Object({{"output_text", String("Straße 157")}})},
       {"item", Object({{"stats", Array({Number(157)})},
                        {"literal", String("{{sample.output_text}}")}})}});
  auto check = [&](std::string operation, std::string input,
                   std::string reference, bool expected) {
    size_t remaining = 4096;
    auto result =
        eval_detail::GradeString(Object({{"name", String("Check")},
                                         {"input", String(input)},
                                         {"operation", String(operation)},
                                         {"reference", String(reference)}}),
                                 row, &remaining);
    return result.ok() && result.value.GetBool("passed") == expected &&
           result.value.GetInt("score") == (expected ? 1 : 0);
  };
  Q4T_CHECK(check("eq", "{{ item.stats.0 }}", "157", true));
  Q4T_CHECK(check("ne", "{{item.literal}}", "{{sample.output_text}}", true));
  Q4T_CHECK(check("like", "{{sample.output_text}}", "STRASSE", false));
  Q4T_CHECK(check("ilike", "{{sample.output_text}}", "STRASSE {{item.stats.0}}",
                  true));
  Q4T_CHECK(check("like", "100% reviewed", "%", true));
  Q4T_CHECK(check("eq", "x ", "x", false));
  Q4T_CHECK(check("like", "x", "", true));
  return true;
}

Q4T_TEST(evals_text_budget_and_missing_fields_never_publish_partial_text) {
  auto row = Object({{"item", Object({{"text", String("1234")}})}});
  for (const std::string name :
       {"{{item.missing}}", "{{other}}", "{{item.text", "{{item..text}}"}) {
    size_t budget = 128;
    std::string out = "previous";
    auto r = eval_detail::RenderText(name, row, "reference", &budget, &out);
    Q4T_CHECK(r.http_status == 400 &&
              r.value.GetString("param") == "reference");
    Q4T_CHECK(out == "previous");
  }
  size_t budget = 4;
  std::string out;
  auto full =
      eval_detail::RenderText("{{item.text}}", row, "input", &budget, &out);
  Q4T_CHECK(full.ok() && budget == 0 && out == "1234");
  auto overflow = eval_detail::RenderText("x", row, "input", &budget, &out);
  Q4T_CHECK(overflow.http_status == 413 && out == "1234");
  return true;
}

Q4T_TEST(evals_cosine_scores_the_actual_trained_pair_and_counts_usage) {
  auto criterion = Object({{"name", String("Meaning")},
                           {"input", String("{{sample.output_text}}")},
                           {"reference", String("{{item.reference}}")},
                           {"pass_threshold", Number(1)}});
  const auto row =
      Object({{"item", Object({{"reference", String("reference")}})},
              {"sample", Object({{"output_text", String("candidate")}})}});
  auto coords = Array();
  coords.array.resize(model::EmbeddingConfig::kHidden, Number(0));
  auto a = coords, b = coords;
  a.array[0] = Number(1);
  b.array[0] = Number(3);
  b.array[1] = Number(4);
  Json grade, resource = Object();
  const auto embed = [&](const Json& input) {
    ObjectReply result;
    if (input.array.size() != 2 || input.array[0].str != "candidate" ||
        input.array[1].str != "reference")
      return Error(400, "unexpected_pair", "Invalid pair");
    result.value =
        Object({{"object", String("list")},
                {"model", String(model::EmbeddingConfig::kModelId)},
                {"data", Array({Object({{"object", String("embedding")},
                                        {"index", Number(0)},
                                        {"embedding", a}}),
                                Object({{"object", String("embedding")},
                                        {"index", Number(1)},
                                        {"embedding", b}})})},
                {"usage", Object({{"prompt_tokens", Number(9)},
                                  {"total_tokens", Number(9)}})}});
    return result;
  };
  Q4T_CHECK(
      eval_detail::GradeCosine(criterion, row, embed, &grade, &resource).ok());
  Json wire;
  Q4T_CHECK(io::ParseJson(OutputJson(grade), &wire) &&
            !wire.GetBool("passed") &&
            std::abs(wire.GetNumber("score") - 0.6) < 1e-12);
  Json threshold;
  Q4T_CHECK(io::ParseJson("0.60000000000000001", &threshold, true));
  Set(&criterion, "pass_threshold", threshold);
  auto independent = Object();
  Q4T_CHECK(
      eval_detail::GradeCosine(criterion, row, embed, &grade, &independent)
          .ok() &&
      !grade.GetBool("passed"));
  Set(&criterion, "pass_threshold", Number(1));
  const auto& usage = resource.GetArray("per_model_usage")->array.front();
  Q4T_CHECK(usage.GetString("model_name") == model::EmbeddingConfig::kModelId &&
            usage.GetInt("invocation_count") == 1 &&
            usage.GetInt("total_tokens") == 9);
  a = b;
  Q4T_CHECK(
      eval_detail::GradeCosine(criterion, row, embed, &grade, &resource).ok() &&
      grade.GetNumber("score") == 1.0 && grade.GetBool("passed"));
  b.array[0] = Number(-3);
  b.array[1] = Number(-4);
  Q4T_CHECK(
      eval_detail::GradeCosine(criterion, row, embed, &grade, &resource).ok() &&
      grade.GetNumber("score") == 0.0 && !grade.GetBool("passed"));
  b = coords;
  Q4T_CHECK(
      eval_detail::GradeCosine(criterion, row, embed, &grade, &resource).code ==
      "eval_embedding_invalid");
  Q4T_CHECK(eval_detail::GradeCosine(criterion, row, {}, &grade, &resource)
                .http_status == 422);
  return true;
}

constexpr char kCosineDefinition[] = R"({
  "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
  "testing_criteria":[{"type":"text_similarity","name":"Semantic",
    "evaluation_metric":"cosine","pass_threshold":1,"input":"{{sample.output_text}}",
    "reference":"{{item.reference}}"}]})";
constexpr char kCosineRows[] = R"({"data_source":{"type":"jsonl","source":{
  "type":"file_content","content":[{"item":{"reference":"Project scope"},
  "sample":{"output_text":"Project scope"}}]}}})";

bool CheckPendingCosine(std::string score, std::string status) {
  StateAccess auth{"client:alpha", std::chrono::steady_clock::now() + 15s, {}};
  Fixture fixture;
  ObjectRequest get;
  get.kind = ObjectKind::kEvalRun;
  get.scope = auth.scope;
  std::string path;
  {
    ObjectStore store(fixture.options);
    auto definition = Request(store, "POST", "/v1/evals", R"({
      "data_source_config":{"type":"custom","item_schema":{"type":"object"}},
      "testing_criteria":[{"type":"text_similarity","name":"Semantic",
        "evaluation_metric":"cosine","pass_threshold":0.50000000000000001,
        "input":"{{sample.output_text}}","reference":"{{item.reference}}"}]})");
    Q4T_CHECK(definition.ok());
    auto runs = "/v1/evals/" + definition.value.GetString("id") + "/runs";
    auto run = Request(store, "POST", runs, kCosineRows);
    Q4T_CHECK(run.ok());
    get.id = run.value.GetString("id");
    path = runs + "/" + get.id;
    for (int step = 0; step < 2; ++step) {
      auto record = store.Execute(get, auth.deadline);
      Q4T_CHECK(record.ok() &&
                eval_detail::AdvanceRun(store, auth, record.value).ok());
    }
    auto record = store.Execute(get, auth.deadline);
    Q4T_CHECK(record.ok());
    auto saved = get;
    saved.operation = ObjectOperation::kPut;
    saved.expected_revision = record.value.GetInt("revision");
    saved.data = *record.value.Find("data");
    Json grade;
    Q4T_CHECK(io::ParseJson(R"({"type":"text_similarity","name":"Semantic",
      "score":)" + score + R"(,"passed":true})",
                            &grade, true));
    Set(&Field(saved.data, "model_results"), "0", std::move(grade));
    Q4T_CHECK(store.Execute(saved, auth.deadline).ok());
  }
  // Reopen with no sampling owner. A duplicate embedding would fail.
  ObjectStore store(fixture.options);
  for (int step = 0; step < 2; ++step) {
    auto record = store.Execute(get, auth.deadline);
    Q4T_CHECK(record.ok() &&
              eval_detail::AdvanceRun(store, auth, record.value).ok());
  }
  const auto run = Request(store, "GET", path);
  const auto page = Request(store, "GET", path + "/output_items");
  Q4T_CHECK(run.ok() && run.value.GetString("status") == "completed" &&
            page.ok() && page.value.GetArray("data")->array.size() == 1);
  const auto& row = page.value.GetArray("data")->array.front();
  const auto& counts = *run.value.Find("result_counts");
  const auto& totals =
      run.value.GetArray("per_testing_criteria_results")->array.front();
  const bool invalid = status == "error";
  const bool pass = status == "pass";
  const bool fail = status == "fail";
  Q4T_CHECK(
      counts.GetInt("total") == 1 && counts.GetInt("failed") == fail &&
      counts.GetInt("passed") == pass && counts.GetInt("errored") == invalid &&
      totals.GetInt("failed") == fail && totals.GetInt("passed") == pass &&
      row.GetString("status") == status);
  const auto& results = row.GetArray("results")->array;
  if (invalid) {
    Q4T_CHECK(results.empty() && row.Find("sample")->Find("error")->GetString(
                                     "code") == "eval_embedding_invalid");
  } else {
    Q4T_CHECK(results.size() == 1 &&
              results.front().GetBool("passed") == pass &&
              OutputJson(*results.front().Find("score")) == score);
  }
  return true;
}

Q4T_TEST(evals_pending_cosine_uses_frozen_threshold_without_reembedding) {
  Q4T_CHECK(CheckPendingCosine("0.5", "fail"));
  Q4T_CHECK(CheckPendingCosine("0.50000000000000001", "pass"));
  Q4T_CHECK(CheckPendingCosine("1.00000000000000001", "error"));
  Q4T_CHECK(CheckPendingCosine("null", "error"));
  return true;
}

Q4T_TEST(evals_rejects_uncomparable_threshold_before_saving) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto result = Request(store, "POST", "/v1/evals", R"({
    "data_source_config":{"type":"logs"},
    "testing_criteria":[{"type":"text_similarity","name":"Match",
      "evaluation_metric":"fuzzy_match","pass_threshold":0e1000001,
      "input":"a","reference":"a"}]})");
  Q4T_CHECK(result.http_status == 400 &&
            result.value.GetString("param") ==
                "testing_criteria[0].pass_threshold");
  const auto page = Request(store, "GET", "/v1/evals");
  Q4T_CHECK(page.ok() && page.value.GetArray("data")->array.empty());
  return true;
}

Q4T_TEST(evals_cosine_dispatcher_cancels_only_the_matching_project_and_run) {
  Fixture f;
  ObjectStore store(f.options);
  ClientAdmission clients;
  const std::string scope = "local:anonymous";
  const auto definition =
      Request(store, "POST", "/v1/evals", kCosineDefinition, scope);
  Q4T_CHECK(definition.ok());
  const auto eval = definition.value.GetString("id");
  const auto runs = "/v1/evals/" + eval + "/runs";
  const auto created = Request(store, "POST", runs, kCosineRows, scope);
  Q4T_CHECK(created.ok());
  const auto run = created.value.GetString("id");
  ResponsesJobs jobs(store, {}, [](auto&) {});
  std::atomic<std::shared_ptr<RequestControl>> active;
  std::atomic<int> calls{0};
  EvalDispatcher dispatcher(
      store, clients, {}, [&] { return &jobs; },
      [&](const Json&, const auto&, auto&, const auto& control) {
        ++calls;
        active.store(control);
        while (!control->Cancelled()) std::this_thread::sleep_for(1ms);
        return Error(409, "eval_canceled", "Embedding canceled");
      },
      5s);
  const auto end = std::chrono::steady_clock::now() + 4s;
  while (!active.load() && std::chrono::steady_clock::now() < end)
    std::this_thread::sleep_for(1ms);
  auto owned = active.load();
  Q4T_CHECK(owned && !owned->Cancelled());
  dispatcher.CancelEmbedding("client:beta", eval, run);
  dispatcher.CancelEmbedding(scope, eval, "other");
  Q4T_CHECK(!owned->Cancelled());
  auto canceled =
      Request(store, "POST", runs + "/" + run + "/cancel", {}, scope);
  Q4T_CHECK(canceled.ok());
  dispatcher.CancelEmbedding(scope, eval, run);
  Q4T_CHECK(owned->Cancelled());
  dispatcher.RequestStop();
  dispatcher.Join();
  const auto final = Request(store, "GET", runs + "/" + run, {}, scope);
  Q4T_CHECK(final.ok() && final.value.GetString("status") == "canceled" &&
            final.value.Find("result_counts")->GetInt("total") == 0 &&
            calls == 1);
  return true;
}

Q4T_TEST(evals_cosine_recovers_checkpoint_and_counts_missing_model_as_error) {
  Fixture f;
  ObjectRequest read;
  read.kind = ObjectKind::kEvalRun;
  read.scope = "local:anonymous";
  std::string runs;
  int calls = 0;
  for (int phase = 0; phase < 4; ++phase) {
    ObjectStore store(f.options);
    ClientAdmission clients;
    ChatPlanConfig config;
    StateAccess auth{read.scope, std::chrono::steady_clock::now() + 5s, {}};
    ResponsesJobs jobs(store, {}, [](auto&) {});
    eval_detail::SamplingOwner owner{clients, clients.RecoveryIdentity(0), jobs,
                                     config};
    if (phase == 0) {
      auto def =
          Request(store, "POST", "/v1/evals", kCosineDefinition, read.scope);
      Q4T_CHECK(def.ok());
      runs = "/v1/evals/" + def.value.GetString("id") + "/runs";
      owner.embed = [&](const Json&) {
        ++calls;
        auto vector = Array();
        vector.array.resize(model::EmbeddingConfig::kHidden, Number(1));
        auto data = Array();
        for (int i = 0; i < 2; ++i)
          data.array.push_back(Object({{"object", String("embedding")},
                                       {"index", Number(i)},
                                       {"embedding", vector}}));
        ObjectReply result;
        result.value =
            Object({{"object", String("list")},
                    {"model", String(model::EmbeddingConfig::kModelId)},
                    {"data", data},
                    {"usage", Object({{"total_tokens", Number(7)},
                                      {"prompt_tokens", Number(7)}})}});
        return result;
      };
    }
    if (phase == 3)
      owner.embed = [](const Json&) {
        return Error(409, "deadline_exceeded", "Embedding deadline elapsed");
      };
    if (phase != 1) {
      auto run = Request(store, "POST", runs, kCosineRows, read.scope);
      Q4T_CHECK(run.ok());
      read.id = run.value.GetString("id");
    }
    bool reached = false;
    for (int step = 0; step < 10 && !reached; ++step) {
      auto record = store.Execute(read, auth.deadline);
      Q4T_CHECK(record.ok());
      const auto& data = *record.value.Find("data");
      const auto* grades = data.Find("model_results");
      reached = !phase
                    ? grades && grades->Has("0")
                    : data.Find("resource")->GetString("status") == "completed";
      if (!reached)
        Q4T_CHECK(
            eval_detail::AdvanceRun(store, auth, record.value, &owner).ok());
    }
    Q4T_CHECK(reached && calls == 1);
    if (!phase) continue;
    const auto path = runs + "/" + read.id;
    auto final = Request(store, "GET", path, {}, read.scope);
    Q4T_CHECK(final.ok());
    const auto& counts = *final.value.Find("result_counts");
    const auto* usage = final.value.Find("per_model_usage");
    Q4T_CHECK(usage);
    Q4T_CHECK(counts.GetInt("total") == 1 && counts.GetInt("failed") == 0);
    if (phase == 1) {
      Q4T_CHECK(counts.GetInt("passed") == 1 && usage->IsArray() &&
                usage->array.size() == 1 &&
                usage->array[0].GetInt("invocation_count") == 1 &&
                usage->array[0].GetInt("total_tokens") == 7);
    } else {
      auto page = Request(store, "GET", path + "/output_items", {}, read.scope);
      Q4T_CHECK(page.ok() && counts.GetInt("errored") == 1 && usage->IsNull());
      const auto& output = page.value.GetArray("data")->array.front();
      Q4T_CHECK(output.GetString("status") == "error" &&
                output.GetArray("results")->array.empty() &&
                output.Find("sample")->Find("error")->GetString("code") ==
                    (phase == 2 ? "eval_embedding_model_unconfigured"
                                : "deadline_exceeded"));
    }
  }
  return true;
}

Q4T_TEST(evals_report_origin_follows_the_authenticated_request) {
  HttpRequestHeaders h;
  h.host = "localhost:8100";
  h.forwarded_host = "scope.example:8443";
  h.forwarded_proto = "https";
  h.forwarded_prefix = "/tenant/api";
  Q4T_CHECK(EvalReportBase(h, false, {}, {}) == "http://localhost:8100");
  Q4T_CHECK(EvalReportBase(h, true, {}, {}) ==
            "https://scope.example:8443/tenant/api");
  Q4T_CHECK(EvalReportBase(h, false, {}, "https://public.example/service") ==
            "https://public.example/service");
  h.forwarded_prefix = "/tenant/../other";
  Q4T_CHECK(EvalReportBase(h, true, {}, {}).empty());
  h = {};
  Q4T_CHECK(EvalReportBase(h, false, "[::1]:8123", {}) == "http://[::1]:8123");
  for (const auto* host : {"host/other", "user@host", "host:70000",
                           "localhost?query", "host#fragment"}) {
    h.host = host;
    Q4T_CHECK(EvalReportBase(h, false, {}, {}).empty());
  }
  return true;
}

Q4T_TEST(evals_report_bounds_large_unicode_names_and_many_criteria) {
  auto grades = Array();
  for (int i = 0; i < 101; ++i)
    grades.array.push_back(Object({{"testing_criteria", String("Grade " +
        std::to_string(i))}, {"passed", Number(i)}, {"failed", Number(0)}}));
  auto report = eval_detail::RenderRunReport(Object({
      {"id", String("evalrun_r")}, {"eval_id", String("eval_e")},
      {"name", String(std::string(1023, 'a') + "演示")},
      {"per_testing_criteria_results", std::move(grades)}}));
  Q4T_CHECK(report.find(std::string(1023, 'a') + "…</h2>") != report.npos);
  Q4T_CHECK(report.find("Grade 99</th>") != report.npos);
  Q4T_CHECK(report.find("Grade 100</th>") == report.npos);
  Q4T_CHECK(report.find("Showing the first 100") != report.npos);
  return true;
}

Q4T_TEST(evals_runs_persist_real_pass_fail_outputs_and_filter_by_parent) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto definition = Request(store, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(definition.ok());
  const auto eval = "/v1/evals/" + definition.value.GetString("id");
  const auto collection = eval + "/runs";
  const std::string body =
      R"({"name":"Project <draft> & review","data_source":{"type":"jsonl","source":{
    "type":"file_content","content":[{"item":{"count":157},"sample":{"output_text":"157"}},
    {"item":{"count":88},"sample":{"output_text":"87"}}]}}})";
  auto created = Request(store, "POST", collection, body);
  if (!created.ok())
    std::fprintf(stderr, "eval run create %d %s: %s (%s)\n", created.http_status,
                 created.code.c_str(), created.message.c_str(),
                 created.value.GetString("param").c_str());
  Q4T_CHECK(created.ok() && created.http_status == 201);
  const auto id = created.value.GetString("id");
  const auto path = collection + "/" + id;
  Q4T_CHECK(created.value.GetString("status") == "queued");
  Q4T_CHECK(Request(store, "GET", path, {}, "client:beta").http_status == 404);
  Q4T_CHECK(Request(store, "GET", path + "/report", {}, "client:beta")
                .http_status == 404);
  Q4T_CHECK(Request(store, "POST", path + "/report", "{}").http_status == 405);
  Q4T_CHECK(Request(store, "GET", path + "/report?limit=1").http_status == 400);
  const auto before = Request(store, "GET", collection + "?status=queued");
  Q4T_CHECK(before.ok() && before.value.GetArray("data")->array.size() == 1);
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  auto listed = HandleEval(store, access, "GET", collection, {}, nullptr,
                           "https://first.example/prefix");
  Q4T_CHECK(listed.ok() && listed.value.GetArray("data")->array[0]
      .GetString("report_url") == "https://first.example/prefix" + path + "/report");
  auto redirected = HandleEval(store, access, "GET", path, {}, nullptr,
                               "https://second.example");
  Q4T_CHECK(redirected.value.GetString("report_url") ==
            "https://second.example" + path + "/report");
  ObjectRequest read;
  read.kind = ObjectKind::kEvalRun;
  read.scope = access.scope;
  read.id = id;
  // rev480 stored a relative JSON collection in the durable run. Opening
  // that record through a new frontend must only project the public view.
  auto old = store.Execute(read, access.deadline);
  Q4T_CHECK(old.ok());
  auto previous = read;
  previous.operation = ObjectOperation::kPut;
  previous.expected_revision = old.value.GetInt("revision");
  previous.expires_at = old.value.GetInt("expires_at");
  previous.data = *old.value.Find("data");
  Set(&Field(previous.data, "resource"), "report_url", String(path + "/output_items"));
  Q4T_CHECK(store.Execute(previous, access.deadline).ok());
  auto historical = HandleEval(store, access, "GET", path, {}, nullptr, "https://old.example");
  Q4T_CHECK(historical.ok() && historical.value.GetString("report_url") ==
            "https://old.example" + path + "/report");
  auto stored = store.Execute(read, access.deadline);
  Q4T_CHECK(stored.value.Find("data")->Find("resource")->GetString("report_url") ==
            path + "/output_items");
  for (int turn = 0; turn < 4; ++turn) {
    auto record = store.Execute(read, access.deadline);
    Q4T_CHECK(record.ok());
    auto step = eval_detail::AdvanceRun(store, access, record.value);
    Q4T_CHECK(step.ok());
    if (turn == 1) {
      auto stale = eval_detail::AdvanceRun(store, access, record.value);
      Q4T_CHECK(stale.http_status == 409);
    }
  }
  auto final = Request(store, "GET", path);
  Q4T_CHECK(final.ok() && final.value.GetString("status") == "completed");
  const auto& counts = Field(final.value, "result_counts");
  Q4T_CHECK(counts.GetInt("passed") == 1 && counts.GetInt("failed") == 1 &&
            counts.GetInt("total") == 2 && counts.GetInt("errored") == 0);
  auto report = Request(store, "GET", path + "/report");
  Q4T_CHECK(report.ok() && report.value.IsString() &&
            report.value.str.find("Project &lt;draft&gt; &amp; review") !=
                std::string::npos &&
            report.value.str.find("Count check</th><td>1</td><td>1") !=
                std::string::npos);
  auto outputs = Request(store, "GET", path + "/output_items?limit=1");
  Q4T_CHECK(outputs.ok() && outputs.value.GetBool("has_more"));
  const auto first = outputs.value.GetString("last_id");
  auto item = Request(store, "GET", path + "/output_items/" + first);
  Q4T_CHECK(item.ok() && item.value.GetString("status") == "pass" &&
            item.value.Find("datasource_item")->GetInt("count") == 157);
  auto fails = Request(store, "GET",
                       path + "/output_items?after=" + first + "&status=fail");
  Q4T_CHECK(fails.ok() && fails.value.GetArray("data")->array.size() == 1);
  const auto& failed = fails.value.GetArray("data")->array[0];
  Q4T_CHECK(failed.GetInt("datasource_item_id") == 1 &&
            failed.GetArray("results")->array[0].GetInt("score") == 0);
  Q4T_CHECK(Request(store, "POST", path + "/cancel").http_status == 409);
  auto another = Request(store, "POST", collection, body);
  Q4T_CHECK(another.ok());
  auto second = collection + "/" + another.value.GetString("id");
  Q4T_CHECK(
      Request(store, "GET", second + "/output_items/" + first).http_status ==
      404);
  Q4T_CHECK(Request(store, "GET", second + "/output_items?after=" + first)
                .http_status == 400);
  auto cancel = Request(store, "POST", second + "/cancel");
  Q4T_CHECK(cancel.ok() && cancel.value.GetString("status") == "canceled");
  Q4T_CHECK(Request(store, "POST", second + "/cancel").ok());
  auto gone = Request(store, "DELETE", path);
  Q4T_CHECK(gone.ok() && gone.value.GetString("run_id") == id);
  Q4T_CHECK(Request(store, "GET", path).http_status == 404);
  read.kind = ObjectKind::kEvalOutput;
  read.id = first;
  Q4T_CHECK(store.Execute(read, access.deadline).http_status == 404);
  Q4T_CHECK(Request(store, "DELETE", eval).ok());
  read.kind = ObjectKind::kEvalRun;
  read.id = another.value.GetString("id");
  Q4T_CHECK(store.Execute(read, access.deadline).http_status == 404);
  return true;
}

Q4T_TEST(evals_lookup_does_not_reopen_the_original_input_file) {
  Fixture fixture;
  std::string runs, body, id;
  {
    ObjectStore store(fixture.options);
    auto def = Request(store, "POST", "/v1/evals", kDefinition);
    Q4T_CHECK(def.ok());
    runs = "/v1/evals/" + def.value.GetString("id") + "/runs";
    BinaryAccess access{"client:alpha", std::chrono::steady_clock::now() + 10s,
                        {}};
    FileUpload upload(store, access, "multipart/form-data; boundary=f");
    const std::string wire =
        "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nevals"
        "\r\n--f\r\nContent-Disposition: form-data; name=\"file\"; "
        "filename=\"records.jsonl\"\r\n\r\n"
        "{\"item\":{\"count\":1},\"sample\":{\"output_text\":\"1\"}}\r\n"
        "--f--\r\n";
    Q4T_CHECK(upload.Feed(wire, access.deadline).ok());
    auto done = upload.Finish();
    Q4T_CHECK(done.ok());
    const auto file = done.value.GetString("id");
    body = R"({"data_source":{"type":"jsonl","source":{"type":"file_id",)"
           R"("id":")" + file + R"("}}})";
    std::array<ObjectReply, 4> replies;
    std::barrier start(replies.size());
    std::vector<std::jthread> clients;
    for (auto& row : replies) {
      clients.emplace_back([&start, &row, &store, &runs, &body] {
        start.arrive_and_wait();
        row = WriteEval(store, runs, body, {"from-file"});
      });
    }
    clients.clear();
    id = replies.front().value.GetString("id");
    int created = 0;
    for (const auto& row : replies) {
      Q4T_CHECK(row.ok() && row.value.GetString("id") == id && !id.empty());
      created += row.http_status == 201;
    }
    Q4T_CHECK(created == 1);
    Q4T_CHECK(Files(store).Erase(access, file).ok());
  }
  ObjectStore reopened(fixture.options);
  Q4T_CHECK(WriteEval(reopened, runs, body, {"new"}).http_status == 404);
  auto result = WriteEval(reopened, runs, LookupEval(body), {"from-file"});
  Q4T_CHECK(result.http_status == 200 && result.value.GetString("id") == id);
  Q4T_CHECK(WriteEval(reopened, runs, LookupEval(body), {"new"}).code ==
            "stored_write_outcome_unknown");
  return true;
}

Q4T_TEST(evals_file_run_keeps_its_input_after_file_deletion_and_reopen) {
  Fixture fixture;
  std::string eval, run, id, file;
  auto deadline = [] { return std::chrono::steady_clock::now() + 10s; };
  {
    ObjectStore store(fixture.options);
    auto def = Request(store, "POST", "/v1/evals", kDefinition);
    Q4T_CHECK(def.ok());
    eval = "/v1/evals/" + def.value.GetString("id");
    BinaryAccess access{"client:alpha", deadline(), {}};
    FileUpload upload(store, access, "multipart/form-data; boundary=f");
    const std::string wire =
        "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nevals"
        "\r\n--f\r\nContent-Disposition: form-data; name=\"file\"; "
        "filename=\"records.jsonl\"\r\n\r\n"
        "{\"item\":{\"count\":157},\"sample\":{\"output_text\":\"157\"}}\r\n"
        "{\"item\":{\"count\":88},\"sample\":{\"output_text\":\"88\"}}\r\n--f--"
        "\r\n";
    Q4T_CHECK(upload.Feed(wire, deadline()).ok());
    auto done = upload.Finish();
    Q4T_CHECK(done.ok());
    file = done.value.GetString("id");
    auto body = OutputJson(
        Object({{"data_source",
                 Object({{"type", String("jsonl")},
                         {"source", Object({{"type", String("file_id")},
                                            {"id", String(file)}})}})}}));
    auto foreign =
        Request(store, "POST", "/v1/evals", kDefinition, "client:beta");
    Q4T_CHECK(foreign.ok());
    const auto foreign_path =
        "/v1/evals/" + foreign.value.GetString("id") + "/runs";
    Q4T_CHECK(
        Request(store, "POST", foreign_path, body, "client:beta").http_status ==
        404);
    auto created = Request(store, "POST", eval + "/runs", body);
    Q4T_CHECK(created.ok());
    id = created.value.GetString("id");
    run = eval + "/runs/" + id;
    Q4T_CHECK(Files(store).Erase(access, file).ok());
    auto edit =
        Request(store, "POST", eval, R"({"metadata":{"review":"complete"}})");
    Q4T_CHECK(edit.ok());
    Q4T_CHECK(Request(store, "GET", eval + "/runs")
                  .value.GetArray("data")
                  ->array.size() == 1);
  }
  ObjectStore reopened(fixture.options);
  ObjectRequest read;
  read.scope = "client:alpha";
  read.kind = ObjectKind::kEvalRun;
  read.id = id;
  StateAccess access{read.scope, deadline(), {}};
  for (int step = 0; step < 4; ++step) {
    auto record = reopened.Execute(read, deadline());
    Q4T_CHECK(record.ok());
    auto result = eval_detail::AdvanceRun(reopened, access, record.value);
    Q4T_CHECK(result.ok());
  }
  auto finished = Request(reopened, "GET", run);
  Q4T_CHECK(finished.ok() && finished.value.GetString("status") == "completed");
  Q4T_CHECK(finished.value.Find("result_counts")->GetInt("passed") == 2);
  auto removed = Request(reopened, "DELETE", eval);
  Q4T_CHECK(removed.ok() &&
            reopened.Execute(read, deadline()).http_status == 404);
  return true;
}

Q4T_TEST(evals_definitions_reopen_isolate_update_and_delete) {
  Fixture fixture;
  std::string path;
  {
    ObjectStore objects(fixture.options);
    auto created = Request(objects, "POST", "/v1/evals", kDefinition);
    Q4T_CHECK(created.ok() && created.http_status == 201);
    const auto id = created.value.GetString("id");
    Q4T_CHECK(id.starts_with("eval_"));
    path = "/v1/evals/" + id;
    const auto& source = Field(created.value, "data_source_config");
    const auto* schema = source.Find("schema");
    Q4T_CHECK(schema && schema->GetArray("required")->array.size() == 2);
    Q4T_CHECK(schema->Find("properties")
                  ->Find("item")
                  ->Find("properties")
                  ->Has("count"));
    Q4T_CHECK(schema->Find("properties")
                  ->Find("sample")
                  ->Find("properties")
                  ->Has("choices"));
  }
  ObjectStore objects(fixture.options);
  auto prior = Request(objects, "GET", path);
  Q4T_CHECK(prior.ok() && prior.value.GetString("name") == "Scope report");
  for (const char* verb : {"GET", "POST", "DELETE"})
    Q4T_CHECK(Request(objects, verb, path,
                      std::string_view(verb) == "POST" ? "{}" : "",
                      "client:other")
                  .http_status == 404);
  auto updated = Request(objects, "POST", path,
                         R"({"name":"Published scope","metadata":null})");
  Q4T_CHECK(updated.ok() && updated.value.Find("metadata")->IsNull());
  Q4T_CHECK(updated.value.GetInt("created_at") ==
            prior.value.GetInt("created_at"));
  Q4T_CHECK(OutputJson(*updated.value.Find("testing_criteria")) ==
            OutputJson(*prior.value.Find("testing_criteria")));
  auto removed = Request(objects, "DELETE", path);
  Q4T_CHECK(removed.ok() && removed.value.GetBool("deleted") &&
            removed.value.GetString("eval_id") == prior.value.GetString("id"));
  Q4T_CHECK(Request(objects, "GET", path).http_status == 404);
  return true;
}

Q4T_TEST(evals_list_orders_by_actual_update_and_scopes_cursors) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto a = Request(objects, "POST", "/v1/evals", kDefinition);
  auto b = Request(objects, "POST", "/v1/evals", kDefinition);
  Q4T_CHECK(a.ok() && b.ok());
  const auto first = a.value.GetString("id"), second = b.value.GetString("id");
  Q4T_CHECK(
      Request(objects, "POST", "/v1/evals/" + first, R"({"name":"new"})").ok());
  auto page = Request(objects, "GET", "/v1/evals?limit=1");
  Q4T_CHECK(page.ok() && page.value.GetString("first_id") == first &&
            page.value.GetBool("has_more"));
  const auto explicit_page =
      Request(objects, "GET", "/v1/evals?limit=1&order=asc&order_by=created_at");
  Q4T_CHECK(explicit_page.ok() &&
            OutputJson(page.value) == OutputJson(explicit_page.value));
  page = Request(objects, "GET", "/v1/evals?order_by=updated_at&limit=1");
  Q4T_CHECK(page.ok() && page.value.GetString("last_id") == second &&
            page.value.GetBool("has_more"));
  page =
      Request(objects, "GET", "/v1/evals?order_by=updated_at&after=" + second);
  Q4T_CHECK(page.ok() && page.value.GetString("first_id") == first &&
            !page.value.GetBool("has_more"));
  page = Request(objects, "GET", "/v1/evals?order=desc&order_by=updated_at");
  Q4T_CHECK(page.ok() && page.value.GetString("first_id") == first);
  page = Request(objects, "GET", "/v1/evals", "", "client:empty");
  Q4T_CHECK(page.ok() && page.value.GetArray("data")->array.empty() &&
            page.value.Find("last_id")->IsString());
  Q4T_CHECK(
      Request(objects, "GET", "/v1/evals?after=" + first, "", "client:empty")
          .http_status == 400);
  return true;
}

Q4T_TEST(evals_definitions_validate_http_grader_schema_and_sources) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  for (
      const char* body :
      {R"({"data_source_config":{"type":"custom"},"testing_criteria":[]})",
       R"({"data_source_config":{"type":"custom","item_schema":{"type":"invalid"}},"testing_criteria":[]})",
       R"({"data_source_config":{"type":"logs"},"testing_criteria":[{"type":"string_check"}]})",
       R"({"data_source_config":{"type":"logs","metadata":{"x":12}},"testing_criteria":[]})",
       R"({"data_source_config":{"type":"logs"},"testing_criteria":[],"extra":true})"})
    Q4T_CHECK(Request(objects, "POST", "/v1/evals", body).http_status == 400);
  for (const char* type : {"logs", "stored_completions"}) {
    auto body = Object(
        {{"data_source_config",
          Object({{"type", String(type)},
                  {"metadata", Object({{"project", String("scope")}})}})},
         {"testing_criteria", Array()}});
    auto created = Request(objects, "POST", "/v1/evals", OutputJson(body));
    Q4T_CHECK(created.ok());
    const auto& config = Field(created.value, "data_source_config");
    Q4T_CHECK(config.GetString("type") == type &&
              config.Find("schema")->Find("properties")->Has("sample"));
    Q4T_CHECK(config.Find("metadata")->GetString("project") == "scope");
  }
  for (const char* query : {"limit=-1", "order_by=invented", "after=x&after=y",
                            "limit=3.1", "unexpected=1"})
    Q4T_CHECK(Request(objects, "GET", std::string("/v1/evals?") + query)
                  .http_status == 400);
  Q4T_CHECK(Request(objects, "DELETE", "/v1/evals").http_status == 405);
  Q4T_CHECK(!IsEvalTarget("/v1/evals/eval_one/another") &&
            !IsEvalTarget("/v1/evals/eval_one#bad"));
  Q4T_CHECK(IsEvalObservation("GET", "/v1/evals") &&
            !IsEvalObservation("POST", "/v1/evals"));
  return true;
}
}  // namespace
}  // namespace q4t::server
