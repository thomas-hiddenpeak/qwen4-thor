// Exercise actual preparation, storage and paging in an isolated directory.
// The assistant response is a fixture. No listener, model or external URLs.
#include <chrono>
#include <ctime>
#include <iostream>
#include <string>

#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/file_webp.h"
#include "q4t/server/request_json.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;

Json Completion(const std::string& id) {
  auto message = Object({{"role", String("assistant")},
                         {"content", String("CPU storage fixture")}});
  return Object({{"object", String("chat.completion")},
                 {"id", String(id)},
                 {"model", String("qwen3.8-flash-next")},
                 {"created", Number(std::time(nullptr))},
                 {"choices", Array({Object({{"index", Number(0)},
                                             {"finish_reason", String("stop")},
                                             {"message", message}})})}});
}

void Check(const ObjectReply& reply) {
  if (!reply.ok())
    throw std::runtime_error(reply.code + " " + reply.message);
}
}  // namespace

int main(int argc, char** argv) {
  using namespace std::chrono_literals;
  if (int rc = MaybeRunObjectWorker(argc, argv); rc >= 0) return rc;
  if (int rc = MaybeRunFileWebpWorker(argc, argv); rc >= 0) return rc;
  if (argc != 3) return 2;
  const bool write = std::string(argv[1]) == "store";
  if (!write && std::string(argv[1]) != "read") return 2;
  ObjectStoreOptions options;
  options.directory = argv[2];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.allow_media = true;
  config.structured = true;
  config.token_vocab = 300000;
  for (std::string raw; std::getline(std::cin, raw);) {
    Json input;
    if (!q4t::io::ParseJson(raw, &input, true, kSchemaJsonLimits)) return 3;
    const auto id = input.GetString("id");
    const BinaryAccess access{
        "client:media", std::chrono::steady_clock::now() + 20s, {}};
    const StateAccess state{access.scope, access.deadline, {}};
    if (write) {
      const auto& request = *input.Find("request");
      ChatFileInputs files(&objects);
      ChatRequestPlan plan;
      const auto result = files.Prepare(request, config, access, &plan);
      std::string prompt, param, code;
      std::vector<VisionItem> media;
      if (!result.ok()) {
        if (result.http_status != 400) Check(result);
        code = result.code;
        param = result.value.GetString("param");
      } else if (PrepareChatPrompt(plan.Request(request), plan.constraints,
                                   &prompt, &media, &param, &code, nullptr,
                                   false, plan.async_tool_call_ids,
                                   plan.responses_tool_media, plan.HeaderTools(),
                                   plan.tool_call_formats,
                                   plan.prepared_source_data)) {
        if (media.size() != 1) return 4;
        Json bindings;
        Check(files.Persist(id, access, &bindings));
        Check(FinalizeStoredChat(&objects, request, OutputJson(Completion(id)),
                                 state, bindings));
        files.Published(access, false);
        code.clear();
      } else if (code.empty()) {
        return 5;
      }
      if (!code.empty()) {
        if (StoredChats(objects).Messages(id, {}, state).http_status != 404)
          return 6;
        std::cout << OutputJson(Object({{"error", String(code)},
                                        {"param", String(param)}})) << '\n';
        continue;
      }
    }
    auto page = StoredChats(objects).Messages(id, {}, state);
    Check(page);
    std::cout << OutputJson(page.value) << '\n';
  }
  return std::cin.eof() ? 0 : 7;
}
