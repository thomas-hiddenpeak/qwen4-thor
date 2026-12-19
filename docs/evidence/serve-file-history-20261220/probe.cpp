// Invoke native handlers and prepare compaction without model execution.
#include <chrono>
#include <ctime>
#include <iostream>
#include <string>

#include "q4t/server/conversation_api.h"
#include "q4t/server/responses_compaction.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/io/base64.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/files.h"
#include "q4t/server/tool_result_schema.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;

ObjectReply Inspect(ObjectStore& store, const Json& task) {
  StateAccess access{
      task.GetString("scope"), std::chrono::steady_clock::now() + 5s, {}};
  const auto op = task.GetString("op");
  const auto* body = task.Find("body");
  BinaryAccess binary{access.scope, access.deadline, {}};
  if (op == "erase") return Files(store).Erase(binary, body->GetString("id"));
  if (op == "upload") {
    const auto name = body->GetString("name");
    std::string bytes;
    if ((name != "note.txt" && name != "color.png" && name != "brief.pdf") ||
        !q4t::io::DecodeBase64(body->GetString("data"), 1024 * 1024, &bytes))
      return Error(400, "fixture_error", "Bad input");
    FileUpload upload(store, binary, "multipart/form-data; boundary=fixture");
    const auto prefix =
        "--fixture\r\nContent-Disposition: form-data; "
        "name=\"purpose\"\r\n\r\nuser_data\r\n"
        "--fixture\r\nContent-Disposition: form-data; name=\"file\"; "
        "filename=\"" + name +
        "\"\r\nContent-Type: application/octet-stream\r\n\r\n";
    auto result = upload.Feed(prefix, access.deadline);
    if (result.ok()) result = upload.Feed(bytes, access.deadline);
    if (result.ok())
      result = upload.Feed("\r\n--fixture--\r\n", access.deadline);
    return result.ok() ? upload.Finish() : result;
  }
  if (op == "POST" || op == "GET") {
    return HandleConversationRequest(
        store, op, task.GetString("path"), body ? OutputJson(*body) : "",
        access, nullptr, nullptr, false, task.GetString("key"));
  }
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  config.allow_media = true;
  if (op == "compact") {
    ResponsesCompactionPlan plan;
    ChatPlanError error;
    auto valid =
        PlanResponsesCompaction(*body, ResponsesCompactionMode::kStandalone,
                                128, config, &plan, &error);
    if (!valid) {
      auto result = Error(error.http_status, error.code, valid.message());
      result.value = Object({{"param", String(error.param)}});
      return result;
    }
    ObjectReply reply;
    reply.value = Object({{"source", plan.source},
                          {"retained", plan.retained},
                          {"count", Number(plan.compacted_items)}});
    return reply;
  }
  if (op == "count") {
    config.count_input_only = true;
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan generation;
    auto result = PrepareResponsesTokenCount(*body, config, store, access,
                                             &envelope, &generation);
    if (result.ok()) result.value = generation.generation_request;
    return result;
  }
  ResponsesExecution run(store);
  auto reply = run.Prepare(*body, config, access, std::time(nullptr));
  if (reply.ok()) reply.value = run.Generation().generation_request;
  return reply;
}
}  // namespace

int main(int argc, char** argv) {
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunFilePdfWorker(argc, argv); code >= 0) return code;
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
    if (op != "POST" && op != "GET" && op != "prepare" && op != "compact" &&
        op != "count" && op != "upload" && op != "erase")
      return 4;
    if (op != "GET" && !task.Has("body")) return 5;
    const auto result = Inspect(store, task);
    std::cout << OutputJson(Object({{"status", Number(result.http_status)},
                                    {"code", String(result.code)},
                                    {"message", String(result.message)},
                                    {"value", result.value}}))
              << std::endl;
  }
}
