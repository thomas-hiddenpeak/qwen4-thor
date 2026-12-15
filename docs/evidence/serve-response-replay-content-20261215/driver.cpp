#include <chrono>
#include <iostream>
#include <string>
#include <vector>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_api.h"
#include "src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  using Clock = std::chrono::steady_clock;
  using namespace std::chrono_literals;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  options.directory = argv[1];
  struct Case {
    std::string scope;
    std::string target;
    int64_t last;
  };
  std::vector<Case> cases;
  {
    ObjectStore objects(options);
    std::string line;
    while (std::getline(std::cin, line)) {
      ObjectRequest put;
      put.operation = ObjectOperation::kPut;
      put.scope = "client:cpu-" + std::to_string(cases.size());
      if (!q4t::io::ParseJson(line, &put.data, true, kSchemaJsonLimits))
        return 2;
      put.id = put.data.Find("response")->GetString("id");
      const auto count = put.data.GetArray("events")->array.size();
      cases.push_back({put.scope, "/v1/responses/" + put.id,
                       static_cast<int64_t>(count) - 1});
      const auto result = objects.Execute(put, Clock::now() + 5s);
      if (!result.ok() || result.commit_unknown) {
        std::cerr << result.code << '\n';
        return 3;
      }
    }
  }
  ObjectStore objects(options);
  for (const auto& c : cases) {
    const std::string query = "?stream=true&include_obfuscation=false";
    const std::string include =
        "&include[]=message.output_text.logprobs"
        "&include[]=file_search_call.results"
        "&include[]=web_search_call.action.sources"
        "&include[]=code_interpreter_call.outputs"
        "&include[]=reasoning.encrypted_content";
    for (const auto& view : {"get", "full", "include", "last", "empty",
                             "foreign"}) {
      std::string target = c.target;
      const std::string_view mode = view;
      if (mode != "get") target += query;
      if (mode == "include") target += include;
      if (mode == "last" || mode == "empty")
        target += "&starting_after=" + std::to_string(c.last - (mode == "last"));
      ResponsesReadPlan plan;
      auto parsed = PlanResponsesRead("GET", target, "", &plan);
      if (!parsed.ok()) {
        std::cerr << parsed.code << " " << parsed.message << '\n';
        return 4;
      }
      StateAccess access{mode == "foreign" ? "client:other" : c.scope,
                         Clock::now() + 5s, {}};
      ResponsesReplay replay;
      auto result = ReadResponsesState(objects, plan, access, &replay);
      std::cout << OutputJson(Object({
          {"view", String(view)}, {"http", Number(result.http_status)},
          {"code", String(result.code)}, {"value", std::move(result.value)},
          {"terminal", Boolean(replay.terminal)},
          {"cursor", Number(replay.last_sequence)},
          {"wire", String(std::move(replay.wire))}})) << '\n';
    }
  }
}
