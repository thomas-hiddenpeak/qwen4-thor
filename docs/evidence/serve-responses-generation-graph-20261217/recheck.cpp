// Check an inline request through the production planners without a model.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/chat_plan.h"
#include "q4t/server/http_response.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/server/tool_result_schema.h"
#include "src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  using namespace std::chrono_literals;
  const int validator = MaybeRunToolResultWorker(argc, argv);
  if (validator >= 0) return validator;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore store(options);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!q4t::io::ParseJson(line, &row, true, kSchemaJsonLimits)) return 3;
    const auto& request = *row.Find("body");
    StateAccess access{"client:local",
                       std::chrono::steady_clock::now() + 10s, {}};
    ChatPlanConfig config;
    config.model = "qwen3.8-flash-next";
    config.max_len = 8192;
    config.token_vocab = 300000;
    config.structured = true;
    config.responses_multi_agent = row.GetBool("beta");
    config.count_input_only = row.GetBool("count");
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan generation;
    ObjectReply reply;
    if (config.count_input_only) {
      reply = PrepareResponsesTokenCount(request, config, store, access,
                                         &envelope, &generation);
    } else {
      ResponsesExecution execution(store);
      reply = execution.Prepare(request, config, access, std::time(nullptr));
      execution.CloseUnfinished();
    }
    if (reply.commit_unknown) return 4;
    std::cout << OutputJson(Object({
        {"accepted", Boolean(reply.ok())},
        {"status", Number(reply.http_status)},
        {"code", String(reply.code)},
        {"param", String(reply.value.GetString("param"))},
        {"message", String(reply.message)}})) << "\n";
  }
}
