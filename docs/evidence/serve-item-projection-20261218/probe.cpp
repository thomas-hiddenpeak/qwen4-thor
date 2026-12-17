#include "q4t/server/conversation_api.h"
#include "q4t/server/output_schema.h"

#include <chrono>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;

void Run(const std::string& dir) {
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(dir);
  ObjectStore objects(options);
  std::string input;
  unsigned index = 0;
  while (std::getline(std::cin, input)) {
    const auto pos = input.find('\t');
    if (pos == input.npos || ++index > 100) throw std::runtime_error("case");
    const auto scope = "client:sample" + std::to_string(index);
    auto submit = [&](const std::string& target, const std::string& body,
                      bool replay = false) {
      return HandleConversationRequest(
          objects, "POST", target, body,
          {scope, std::chrono::steady_clock::now() + 5s, {}}, nullptr,
          nullptr, replay, target.ends_with("conversations") ? "" : "key");
    };
    auto created = submit("/v1/conversations", "{}");
    if (!created.ok()) throw std::runtime_error("create");
    const auto path = "/v1/conversations/" + created.value.GetString("id") +
                      "/items" + input.substr(0, pos);
    const auto body = input.substr(pos + 1);
    auto result = submit(path, body);
    if (result.ok()) {
      auto recovered =
          submit(path, "{\"q4t_replay_only\":true," + body.substr(1), true);
      if (!recovered.ok() ||
          OutputJson(recovered.value) != OutputJson(result.value))
        throw std::runtime_error("receipt");
    }
    std::cout << result.http_status << '\t' << result.code << '\t'
              << OutputJson(result.value) << '\n';
  }
}
}  // namespace

int main(int argc, char** argv) {
  if (int code = q4t::server::MaybeRunObjectWorker(argc, argv); code >= 0)
    return code;
  if (argc != 2) return 2;
  Run(argv[1]);
}
