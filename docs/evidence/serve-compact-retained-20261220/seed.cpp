#include <cassert>
#include <ctime>
#include <iostream>
#include "q4t/server/responses_execution.h"
#include "q4t/server/object_store.h"
#include "q4t/server/responses_reasoning.h"
#include "src/server/object_protocol.h"
using namespace q4t::server;
using namespace q4t::server::object_detail;

int main(int argc, char** argv) {
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  if (argc < 3) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  ObjectStore store(options);
  StateAccess access{"client:alpha", std::chrono::steady_clock::now() +
                                         std::chrono::seconds(10), {}};
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.structured = true;
  ResponsesState state(store);
  const auto checked = [](ObjectReply reply) {
    if (!reply.ok()) throw std::runtime_error(reply.code + reply.message);
    return reply.value;
  };
  const auto mode = std::string(argv[2]);
  if (mode == "check") {
    if (argc != 4) return 2;
    auto saved = checked(state.ReadRecord(argv[3], access));
    const auto item = saved.GetArray("own_input")->array.at(1);
    auto ref = Array({Object({{"type", String("item_reference")},
                              {"id", *item.Find("id")}})});
    auto resolved = checked(state.ResolveItems(ref, access));
    std::cout << OutputJson(Object({
        {"own_input", item}, {"history", saved.GetArray("history")->array.at(1)},
        {"reference", resolved.array.front()}})) << '\n';
    return 0;
  }
  if (mode != "failed" && mode != "cancelled") return 2;
  bool cancel = mode == "cancelled";
  Json request;
  if (!q4t::io::ParseJson(R"({"input":"Read the project handoff.",
        "reasoning":{"effort":"none"},"max_output_tokens":64,
        "tools":[{"type":"namespace","name":"project","description":"Records",
        "tools":[{"type":"custom","name":"lookup","async":true}]}]})",
      &request, true)) return 3;
  if (cancel) Set(&request, "background", Boolean(true));
  std::string wire;
  ResponsesExecution source(store);
  checked(source.Prepare(request, config, access, std::time(nullptr), cancel));
  checked(source.Begin(&wire));
  if (cancel) checked(source.StartRunning(&wire));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {0, "late_"+mode, ResponsesToolModelName("project", "lookup", "custom"),
                "read docs/MODEL.md", true};
  if (!source.Append(delta, "null", &wire)) return 4;
  checked(cancel ? source.Cancel() : source.CloseUnfinished());
  auto saved = checked(state.ReadRecord(source.Id(), access));
  const auto& response = *saved.Find("response");
  const auto call = response.GetArray("output")->array.front();
  auto ref = Array({Object({{"type", String("item_reference")},
                            {"id", *call.Find("id")}})});
  if (state.ResolveItems(ref, access).http_status != 404) return 5;
  std::cout << OutputJson(Object({{"id", String(source.Id())}, {"call", call},
                                  {"status", *response.Find("status")}})) << '\n';
  return 0;
}
