// Use the native in-process transport fixture and an isolated object worker.
#include <chrono>
#include <filesystem>
#include <iostream>
#include <string>

#include "q4t/server/conversation_api.h"
#include "q4t/server/object_store.h"
#include "q4t/server/request_json.h"
#include "q4t/server/tool_result_schema.h"
#include "src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace object_detail;
  using namespace std::chrono_literals;
  if (int s = MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  if (int s = MaybeRunToolResultWorker(argc, argv); s >= 0) return s;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  auto home = std::filesystem::absolute(argv[1]);
  if (!std::filesystem::create_directory(home)) return 2;
  options.directory = (home / "store").string();
  options.restart_backoff_ms = 0;
  ObjectStore store(options);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!q4t::io::ParseJson(line, &row, true, kApplicationJsonLimits))
      return 3;
    const StateAccess access{row.GetString("scope"),
                             std::chrono::steady_clock::now() + 4s, {}};
    const auto reply = HandleConversationRequest(
        store, row.GetString("method"), row.GetString("target"),
        row.GetString("body"), access, nullptr, nullptr, false,
        row.GetString("key"));
    std::cout << reply.http_status << " " << reply.code << " "
              << OutputJson(reply.value) << std::endl;
  }
}
