// Read the effective Chat plan in the same native libraries as the sealed role.
#include <iostream>
#include <string>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/http_response.h"

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.structured = true;
  config.token_vocab = 300000;
  std::string line;
  std::cout << std::boolalpha;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true)) return 1;
    ChatRequestPlan plan;
    ChatPlanError error;
    if (!PlanChatRequest(request, config, &plan, &error)) return 2;
    const auto& effective = plan.Request(request);
    ChatStorageOptions storage;
    std::string prompt;
    std::vector<VisionItem> media;
    if (!ParseChatStorageOptions(effective, &storage, &error.param) ||
        !PrepareChatPrompt(effective, plan.constraints, &prompt, &media,
                           &error.param)) {
      return 3;
    }
    const auto& sampling = plan.sampling;
    std::cout << R"({"frequency_penalty":)" << sampling.frequency_penalty
              << R"(,"presence_penalty":)" << sampling.presence_penalty
              << R"(,"n":)" << sampling.choices
              << R"(,"logprobs":)" << sampling.logprobs
              << R"(,"temperature":)" << sampling.temperature
              << R"(,"top_p":)" << sampling.top_p
              << R"(,"store":)" << storage.store
              << R"(,"stream":)" << effective.GetBool("stream", false)
              << R"(,"parallel_tool_calls":)" << plan.constraints.parallel
              << R"(,"prompt":")" << detail::JsonEscape(prompt)
              << R"(","logit_bias":{)";
    for (size_t i = 0; i < sampling.logit_bias.size(); ++i) {
      const auto& [token, bias] = sampling.logit_bias[i];
      if (i) std::cout << ',';
      std::cout << '"' << token << "\":" << bias;
    }
    std::cout << R"(},"stop":[)";
    for (size_t i = 0; i < plan.stops.size(); ++i) {
      if (i) std::cout << ',';
      std::cout << '"' << detail::JsonEscape(plan.stops[i]) << '"';
    }
    std::cout << "]}\n";
  }
  return std::cin.eof() ? 0 : 4;
}
