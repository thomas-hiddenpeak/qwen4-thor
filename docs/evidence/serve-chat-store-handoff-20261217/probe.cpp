// In-process route and real store worker. No listener or model.
#include <chrono>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>

#include "q4t/server/chat_storage.h"
#include "q4t/server/output_schema.h"

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;
using q4t::io::Json;

void Run(const std::filesystem::path& store) {
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(store);
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  StoredChats chats(objects);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json args;
    if (!q4t::io::ParseJson(line, &args, true))
      throw std::runtime_error("Invalid fixture input");
    const StateAccess access = {
        args.GetString("owner"), std::chrono::steady_clock::now() + 5s, {}};
    const auto method = args.GetString("method");
    std::string tag;
    ObjectReply result;
    if (method == "SAVE") {
      const Json* prompt = args.Find("prompt");
      const Json* output = args.Find("completion");
      if (!prompt || !output)
        throw std::runtime_error("Missing fixture messages");
      result = chats.Save(*prompt, *output, access);
    } else {
      const auto target = args.GetString("target");
      const auto body = args.GetString("body");
      const auto key = args.GetString("key");
#ifdef Q4T_HISTORY_BINDING
      result = HandleStoredChatRequest(objects, method, target, body, access,
                                       nullptr, false, key, &tag);
#else
      result = HandleStoredChatRequest(objects, method, target, body, access,
                                       nullptr, false, key);
#endif
    }
    std::cout << result.http_status << '\t' << result.code << '\t' << tag
              << '\t' << OutputJson(result.value) << '\n';
  }
}
}  // namespace

int main(int argc, char** argv) {
  if (int status = q4t::server::MaybeRunObjectWorker(argc, argv); status >= 0)
    return status;
  if (argc != 2) return 2;
  Run(argv[1]);
}
