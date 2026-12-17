// Only the tool delta is synthetic. Exercise the handlers and disk worker.
#include <chrono>
#include <ctime>
#include <iostream>
#include <string>

#include "q4t/server/conversation_api.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/tool_result_schema.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
ObjectReply Invoke(ObjectStore& objects, const Json& task) {
  StateAccess access{task.GetString("scope", "client:fixture"),
                     std::chrono::steady_clock::now() + 5s,
                     {}};
  const auto op = task.GetString("op");
  if (op == "read") {
    ObjectRequest get;
    get.kind = task.GetBool("item") ? ObjectKind::kConversationItem
                                    : ObjectKind::kConversation;
    get.id = task.GetString("id");
    get.scope = access.scope;
    return objects.Execute(get, access.deadline, access.cancelled);
  }
  const auto* body = task.Find("body");
  if (op != "emit" && op != "resume")
    return HandleConversationRequest(
        objects, op, task.GetString("path"), body ? OutputJson(*body) : "",
        access, nullptr, nullptr, false, task.GetString("key"));
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  ResponsesExecution run(objects);
  auto result =
      run.Prepare(*body, config, access, std::time(nullptr), op == "resume");
  if (!result.ok() || op == "resume") return result;
  std::string wire;
  result = run.Begin(&wire);
  if (!result.ok()) return result;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {0, "call_lookup",
                ResponsesToolModelName("project", "lookup", "function"), "{}",
                false};
  if (!run.Append(delta, "null", &wire)) throw std::runtime_error("delta");
  result = run.Finish(false, 1, {8, 0, 3, 0}, std::time(nullptr), &wire);
  if (!result.ok()) return result;
  return ResponsesState(objects).Retrieve(run.Id(), access);
}
}  // namespace
int main(int argc, char** argv) {
  const int validator = MaybeRunToolResultWorker(argc, argv);
  if (validator >= 0) return validator;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json task;
    if (!q4t::io::ParseJson(line, &task, true)) return 3;
    auto result = Invoke(objects, task);
    std::cout << OutputJson(Object({{"status", Number(result.http_status)},
                                    {"code", String(result.code)},
                                    {"message", String(result.message)},
                                    {"value", result.value}}))
              << std::endl;
  }
}
