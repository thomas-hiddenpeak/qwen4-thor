#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/realtime_chat_plan.h"
#include "q4t/server/realtime_prompt_settings.h"
#include "src/server/object_protocol.h"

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
  ObjectStore store(options);
  PromptRegistry registry(store);
  RealtimePromptSettings settings(DefaultRealtimeChatSettings(config, ""));
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!q4t::io::ParseJson(line, &row, true)) return 3;
    StateAccess access{row.GetString("scope", "client:primary"),
                       steady_clock::now() + seconds(5),
                       {}};
    const auto* body = row.Find("body");
    if (!body) return 4;
    const auto action = row.GetString("action");
    ObjectReply reply;
    Json active;
    if (action == "register") {
      reply = registry.Create(*body, config, access);
    } else if (action == "responses") {
      ResponsesEnvelope envelope;
      ChatPlanError error;
      if (!ParseResponsesEnvelope(*body, config, &envelope, &error)) {
        reply = object_detail::Error(400, "invalid_request", error.param);
      } else if (body->Find("prompt") && !body->Find("prompt")->IsNull()) {
        reply = registry.Expand(*body, config, access);
        if (reply.ok()) active = *reply.value.Find("prompt");
      }
    } else if (action == "realtime") {
      reply = settings.Update(
          *body,
          [&](const Json& ref, size_t max, PromptSnapshot* snapshot) {
            return ResolveRealtimePrompt(&store, ref, access, max, snapshot);
          },
          {});
      if (settings.Current().prompt)
        active = settings.Current().prompt->reference;
    } else {
      return 5;
    }
    if (action == "register") active = reply.value;
    std::cout << OutputJson(Object({{"ok", Boolean(reply.ok())},
                                    {"code", String(reply.code)},
                                    {"status", Number(reply.http_status)},
                                    {"active", active}}))
              << std::endl;
  }
}
