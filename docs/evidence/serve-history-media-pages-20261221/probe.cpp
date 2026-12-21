// In-process readback and continuation, using a synthetic response text only.
#include <chrono>
#include <ctime>
#include <iostream>
#include <stdexcept>
#include <string>

#include "q4t/server/conversation_api.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/responses_api.h"
#include "q4t/server/responses_state.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/server/tool_result_schema.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;

ObjectReply Inspect(ObjectStore& store, const Json& task) {
  StateAccess access{task.GetString("scope", "client:fixture"),
                     std::chrono::steady_clock::now() + 5s,
                     {}};
  const auto op = task.GetString("op");
  const auto* body = task.Find("body");
  if (op == "POST" || op == "GET") {
    return HandleConversationRequest(store, op, task.GetString("path"),
                                     body ? OutputJson(*body) : "", access);
  }
  if (op == "resolve") {
    auto items = ResponsesState(store).ResolveItems(*body, access);
    if (!items.ok()) return items;
    ItemViewOptions view;
    view.descending = false;
    view.include.push_back("message.input_image.image_url");
    return PageStoredItems(items.value, view, StoredItemView::kInputList);
  }
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  if (op == "count") {
    config.count_input_only = true;
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan generation;
    auto result = PrepareResponsesTokenCount(*body, config, store, access,
                                             &envelope, &generation);
    if (result.ok()) result.value = generation.input.items;
    return result;
  }
  ResponsesExecution run(store);
  auto reply = run.Prepare(*body, config, access, std::time(nullptr));
  if (!reply.ok()) return reply;
  if (op == "prepare") {
    reply.value = run.Generation().input.items;
    return reply;
  }
  std::string wire;
  reply = run.Begin(&wire);
  if (!reply.ok()) return reply;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "ok";
  if (!run.Append(delta, "null", &wire)) throw std::runtime_error("append");
  reply = run.Finish(false, 0, {8, 0, 1, 0}, std::time(nullptr), &wire);
  if (!reply.ok()) return reply;
  ResponsesReadPlan plan;
  const auto path = "/v1/responses/" + run.Id() + "/input_items?order=asc";
  reply = PlanResponsesRead("GET", path, "", &plan);
  if (!reply.ok()) return reply;
  ResponsesReplay replay;
  return ReadResponsesState(store, plan, access, &replay);
}
}  // namespace

int main(int argc, char** argv) {
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore store(options);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json task;
    if (!q4t::io::ParseJson(line, &task, true)) return 3;
    const auto op = task.GetString("op");
    if (op != "POST" && op != "GET" && op != "prepare" && op != "page" &&
        op != "count" && op != "resolve")
      return 4;
    if (op != "GET" && !task.Has("body")) return 5;
    const auto result = Inspect(store, task);
    std::cout << OutputJson(Object({{"status", Number(result.http_status)},
                                    {"code", String(result.code)},
                                    {"value", result.value}}))
              << std::endl;
  }
}
