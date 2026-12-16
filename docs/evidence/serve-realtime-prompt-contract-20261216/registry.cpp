#include <chrono>
#include <iostream>
#include <memory>
#include <string>

#include "q4t/server/prompt_registry.h"
#include "src/server/prompt_internal.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::responses_detail;
  using namespace std::chrono;
  const int result = MaybeRunObjectWorker(argc, argv);
  if (result >= 0) return result;
  if (argc != 2) return 2;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  ObjectStoreOptions options;
  options.directory = argv[1];
  std::unique_ptr<ObjectStore> store;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!q4t::io::ParseJson(line, &row, true)) return 3;
    const auto kind = row.GetString("kind");
    const auto* data = row.Find("value");
    if (!data) return 4;
    if (kind == "validate") {
      const auto reply = prompt_detail::ValidateDefinition(*data, config);
      std::cout << OutputJson(Object(
                       {{"ok", Boolean(reply.ok())},
                        {"param", String(reply.value.GetString("param"))},
                        {"message", String(reply.message)}}))
                << std::endl;
      continue;
    }
    if (row.GetBool("reopen")) store.reset();
    if (!store) store = std::make_unique<ObjectStore>(options);
    StateAccess access{row.GetString("scope", "client:primary"),
                       steady_clock::now() + seconds(5),
                       {}};
    auto reply = HandlePromptRequest(*store, kind, row.GetString("path"),
                                     data->IsNull() ? "" : OutputJson(*data),
                                     config, access);
    std::cout << OutputJson(Object({{"status", Number(reply.http_status)},
                                    {"code", String(reply.code)},
                                    {"result", reply.value}}))
              << std::endl;
  }
}
