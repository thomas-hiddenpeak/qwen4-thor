// CPU-only Chat admission and prompt preparation. No model or tool execution.
#include <iostream>
#include <string>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/http_response.h"
#include "q4t/server/request_json.h"

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.structured = true;
  config.allow_media = true;
  config.token_vocab = 300000;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json input;
    if (!q4t::io::ParseJson(line, &input, true, kSchemaJsonLimits)) return 1;
    ChatRequestPlan plan;
    ChatPlanError error;
    auto status = PlanChatRequest(input, config, &plan, &error);
    std::string prompt;
    std::vector<VisionItem> media;
    if (status)
      status = PrepareChatPrompt(plan.Request(input), plan.constraints,
                                 &prompt, &media, &error.param, &error.code);
    if (!status) {
      std::cout << detail::ErrorJson(error.http_status, status.message(),
                                     error.code, error.param)
                << '\n';
      continue;
    }
    std::cout << R"({"media":)" << media.size() << "}\n";
  }
  return std::cin.eof() ? 0 : 2;
}
