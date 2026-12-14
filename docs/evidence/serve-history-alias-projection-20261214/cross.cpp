// Build once with each version. Producer and consumer never share a process.
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>

#include "eval_runs.h"
#include "eval_sampling.h"
#include "object_protocol.h"
#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/test.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using namespace std::chrono_literals;
constexpr std::string_view kCompletion = "chatcmpl_alias";
constexpr std::string_view kBytes = "frozen evidence shared by two user turns";

Q4T_TEST(history_files_cross_version) {
  const auto path = std::filesystem::path(std::getenv("Q4T_TEST_OUTPUT_DIR"));
  const bool writer = std::string_view(std::getenv("Q4T_DIRECTION")) == "write";
  ObjectStoreOptions options;
  options.directory = (path / "objects").string();
  ObjectStore store(options);
  InputSnapshotStore snapshots(store);
  StateAccess access{
      "client:alpha", std::chrono::steady_clock::now() + 15s, {}};
  BinaryAccess auth{access.scope, access.deadline, {}};
  const auto file = path / "run-id";
  if (writer) {
    Q4T_CHECK(!std::filesystem::exists(file));
    Json input, response;
    Q4T_CHECK(io::ParseJson(R"({"store":true,"messages":[
      {"role":"user","content":"Find the scope"},
      {"role":"assistant","content":null,"reasoning":null,"reasoning_content":"marker_one","tool_calls":[
        {"id":"first","type":"function","function":{"name":"read","arguments":"{}"}}]},
      {"role":"tool","tool_call_id":"first","content":"Record attached"},
      {"role":"user","content":[{"type":"file","file":{"file_id":"file_shared"}}]},
      {"role":"assistant","content":"Confirm","reasoning":null,"reasoning_content":"marker_two"},
      {"role":"user","content":[{"type":"file","file":{"file_id":"file_shared"}}]}
    ]})",
                            &input));
    Q4T_CHECK(io::ParseJson(
        R"({"id":"chatcmpl_alias","object":"chat.completion","model":"cpu",
      "created":1,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"ok"}}]})",
        &response));
    std::string digest;
    const auto& messages = input.GetArray("messages")->array;
    Q4T_CHECK(
        InputValueIdentity(messages[3].GetArray("content")->array[0], &digest));
    InputSnapshotRef original;
    InputSnapshotHold hold;
    Q4T_CHECK(snapshots
                  .Save(auth, digest, Object({{"origin", String("page")}}),
                        std::span(&kBytes, 1), {}, 900, &original, &hold)
                  .ok());
    auto bindings = Array();
    for (int i : {3, 5}) {
      auto message = messages[i];
      Set(&message, "id",
          String(StoredChatMessageId(std::string(kCompletion), i)));
      Json binding;
      Q4T_CHECK(
          BindInputSnapshot(message, "/content/0", original, &binding).ok());
      bindings.array.push_back(std::move(binding));
    }
    Q4T_CHECK(StoredChats(store).Save(input, response, access, bindings).ok());
    Q4T_CHECK(snapshots.Release(auth, &hold).ok());
    auto def = HandleEval(
        store, access, "POST", "/v1/evals",
        R"({"data_source_config":{"type":"logs"},"testing_criteria":[]})");
    Q4T_CHECK(def.ok());
    auto run = HandleEval(
        store, access, "POST",
        "/v1/evals/" + def.value.GetString("id") + "/runs",
        R"({"data_source":{"type":"completions","model":"cpu","source":{"type":"stored_completions"}}})");
    Q4T_CHECK(run.ok());
    Q4T_CHECK(StoredChats(store).Erase(std::string(kCompletion), access).ok());
    std::ofstream(file) << run.value.GetString("id");
  }
  std::string id;
  std::ifstream(file) >> id;
  Q4T_CHECK(!id.empty());
  BinaryStore binary(store);
  BinaryRead read;
  Q4T_CHECK(binary.Open(auth, ObjectKind::kEvalRun, id, 60, &read).ok());
  std::string bytes;
  Q4T_CHECK(binary.Read(auth, read, 0, &bytes).ok() &&
            binary.Close(auth, &read).ok());
  Json row, source;
  Q4T_CHECK(io::ParseJson(bytes, &row, true));
  Q4T_CHECK(io::ParseJson(
      R"({"type":"completions","model":"cpu","source":{"type":"stored_completions"}})",
      &source));
  auto raw = [&](const char* name, const Json& v) {
    std::ofstream(path / name) << OutputJson(v);
  };
  if (writer) {
    raw("producer.json", row);
    return true;
  }
  raw("consumer.json", row);
#ifdef Q4T_ALIAS_CANDIDATE
  Q4T_CHECK(eval_detail::AlignStoredChatSnapshots(source, &row).ok());
#endif
  Json request;
  Q4T_CHECK(eval_detail::SamplingRequest(source, row, {}, &request).ok());
  auto& items = Field(request, "input");
  Q4T_CHECK(items.array.size() == 8);
  Q4T_CHECK(items.array[1].GetString("type") == "reasoning" &&
            items.array[5].GetString("type") == "reasoning");
  auto& parts = Field(row, "frozen_response_parts").array;
  Q4T_CHECK(parts.size() == 2);
  // ResponsesExecution::Prepare assigns a fresh id to every replay item.
  for (size_t i = 0; i < items.array.size(); ++i)
    Set(&items.array[i], "id", String("item_replay_" + std::to_string(i)));
  auto bindings = Array();
  for (const auto& entry : parts) {
    const auto index = entry.GetInt("index");
    Q4T_CHECK(index == 4 || index == 7);
    auto binding = *entry.Find("binding");
    Q4T_CHECK(
        binding.GetString("item_id") ==
        StoredChatMessageId(std::string(kCompletion), index == 4 ? 3 : 5));
    Set(&binding, "item_id", *items.array[index].Find("id"));
    bindings.array.push_back(binding);
  }
  auto checked = Array();
  Q4T_CHECK(MergeInputSnapshots(bindings, items, &checked).ok());
  Q4T_CHECK(checked.array.size() == 2);
  auto altered = items;
  Set(&Field(altered.array[4], "content").array[0], "file_id",
      String("file_other"));
  Json rejected;
  Q4T_CHECK(!MergeInputSnapshots(bindings, altered, &rejected).ok());
  for (const auto& binding : checked.array) {
    InputSnapshotRef ref;
    Q4T_CHECK(ParseInputSnapshotReference(*binding.Find("snapshot"), &ref));
    InputSnapshot output;
    auto digest = binding.GetString("binding_sha256");
    Q4T_CHECK(snapshots.Read(auth, ref, digest, {}, &output).ok() &&
              output.parts.size() == 1 && output.parts.front() == kBytes);
    BinaryAccess foreign{"client:beta", auth.deadline, {}};
    Q4T_CHECK(snapshots.Read(foreign, ref, digest, {}, &output).http_status ==
              404);
  }
  raw("aligned.json", row);
  raw("request.json", request);
  return true;
}
}  // namespace
}  // namespace q4t::server
