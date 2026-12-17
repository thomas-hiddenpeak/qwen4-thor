// Compare identical, small IPC frames under the same service ledger.
#include <atomic>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <thread>

#include "q4t/server/auxiliary_resources.h"
#include "src/server/eval_run_state.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
std::atomic<uint64_t> limit, observed, checks;
bool Observe(uint64_t bytes) {
  ++checks;
  observed = bytes;
  return bytes <= limit;
}
auto Deadline() { return std::chrono::steady_clock::now() + 15s; }
constexpr auto kDefinition = R"({
  "name":"Project record",
  "data_source_config":{"type":"custom","item_schema":{
    "type":"object","properties":{"count":{"type":"integer"}},"required":["count"]},
    "include_sample_schema":true},
  "testing_criteria":[{"name":"Count","type":"string_check","input":"{{sample.output_text}}",
    "operation":"eq","reference":"{{item.count}}"}]})";

ObjectReply Check(ObjectReply r) {
  if (!r.ok()) {
    std::fprintf(stderr, "setup %d %s %s\n", r.http_status, r.code.c_str(),
                 r.message.c_str());
    std::exit(3);
  }
  return r;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(argv[1]);
  if (std::filesystem::exists(options.directory)) return 2;
  ObjectStore store(options);
  auto access = [] { return StateAccess{"client:a", Deadline(), {}}; };
  const std::string root = "/v1/evals";
  auto post = [&](const std::string& path, const std::string& body) {
    return Check(HandleEval(store, access(), "POST", path, body)).value;
  };
  auto first = post(root, kDefinition);
  const auto eval = root + "/" + first.GetString("id");
  const auto runs = eval + "/runs";
  for (int i = 0; i < 8; ++i) post(root, kDefinition);
  auto source = [](int n, int width) {
    auto note = Array();
    note.array.resize(width, Number(0));
    auto rows = Array();
    for (int i = 0; i < n; ++i) {
      auto item = Object({{"count", Number(1)}, {"note", note}});
      auto sample = Object({{"output_text", String(i % 2 ? "2" : "1")}});
      rows.array.push_back(Object({{"item", item}, {"sample", sample}}));
    }
    auto source = Object({{"type", String("file_content")}, {"content", rows}});
    return OutputJson(Object({{"data_source", Object({
        {"type", String("jsonl")}, {"source", source}})}}));
  };
  for (int i = 0; i < 8; ++i) post(runs, source(1, 30));
  auto id = post(runs, source(8, 80)).GetString("id");
  const auto detail = runs + "/" + id;
  const auto outputs = detail + "/output_items";
  const auto original = eval_detail::Read(ObjectKind::kEvalRun, access(), id);
  for (int i = 0; i < 16; ++i) {
    auto run = Check(store.Execute(original, Deadline()));
    if (Field(Field(run.value, "data"), "resource").GetString("status") ==
        "completed")
      break;
    Check(eval_detail::AdvanceRun(store, access(), run.value));
  }
  auto all = Check(HandleEval(store, access(), "GET", outputs, ""));
  const auto& items = Field(all.value, "data").array;
  if (items.size() != 8) return 4;
  const auto item = outputs + "/" + items[0].GetString("id");
  const auto last = outputs + "?after=" + items[6].GetString("id");
  auto budget = OptionalMemoryBudget::Service(Observe);
  auto idle = [&] {
    for (int i = 0; i < 200; ++i) {
      const auto h = store.Health();
      if (!h.pending && !budget->Used() && h.state == "ready" &&
          h.workers_started == 1 && !h.workers_reaped && !h.controller_failures)
        return true;
      std::this_thread::sleep_for(5ms);
    }
    return false;
  };
  for (const auto& [name, path] :
       std::initializer_list<std::pair<std::string, std::string>>{
           {"defs", root}, {"first_def", root + "?limit=1"},
           {"def", eval}, {"runs", runs}, {"first_run", runs + "?limit=1"},
           {"filtered", runs + "?status=queued&limit=1"},
           {"run", detail}, {"report", detail + "/report"},
           {"outputs", outputs}, {"single", outputs + "?limit=1"},
           {"tail", last}, {"empty", outputs + "?limit=0"},
           {"failed", outputs + "?status=fail&order=desc&limit=1"},
           {"output", item}, {"foreign", outputs}}) {
    for (int high = 0; high <= 1; ++high) {
      if (!idle()) return 5;
      limit = high ? OptionalMemoryBudget::kMargin + (32U << 20) : 0;
      observed = checks = 0;
      auto owner = access();
      if (name == "foreign") owner.scope = "client:b";
      auto row = HandleEval(store, owner, "GET", path, "");
      if (!idle()) return 6;
      const auto* rows = row.value.GetArray("data");
      auto record = Object({{"case", String(name)}, {"high", Boolean(high)},
                            {"status", Number(row.http_status)},
                            {"code", String(row.code)},
                            {"rows", Number(rows ? rows->array.size() : 0)},
                            {"more", Boolean(row.value.GetBool("has_more"))},
                            {"checks", Number(checks.load())},
                            {"last_observation", Number(observed.load())},
                            {"released", Boolean(!budget->Used())}});
      std::puts(OutputJson(record).c_str());
    }
  }
}
