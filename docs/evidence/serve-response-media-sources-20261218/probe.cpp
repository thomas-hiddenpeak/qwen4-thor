#include <chrono>
#include <filesystem>
#include <iostream>
#include <string>

#include "q4t/server/conversation_api.h"
#include "q4t/server/object_store.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_input.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  if (argc != 2 || !std::filesystem::create_directory(argv[1])) return 2;
  ObjectStoreOptions options;
  options.directory = std::string(argv[1]) + "/store";
  options.restart_backoff_ms = 0;
  ObjectStore store(options);
  const StateAccess access{
      "client:fixture",
      std::chrono::steady_clock::now() + std::chrono::seconds(50), {}};
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson("{\"input\":[" + line + "]}", &request, true,
                            kApplicationJsonLimits))
      return 3;
    ChatPlanError error;
    ResponsesInputPlan plan;
    auto status = NormalizeResponsesInput(request, &plan, &error, false, true);
    auto result = HandleConversationRequest(store, "POST", "/v1/conversations",
                                            "{\"items\":[" + line + "]}",
                                            access);
    std::cout << (status ? "ok" : error.param) << '\t'
              << (result.ok() ? "ok" : result.code) << '\t'
              << result.value.GetString("param") << '\n';
  }
}
