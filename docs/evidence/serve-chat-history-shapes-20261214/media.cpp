// Probe only Chat admission before media preparation. No model or codec.
#include <iostream>
#include <string>

#include "q4t/server/chat_plan.h"
#include "q4t/server/request_json.h"

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.allow_media = true;
  config.preparing_file_inputs = true;
  config.preparing_audio_inputs = true;
  config.native_asr_enabled = true;
  config.structured = true;
  for (std::string line; std::getline(std::cin, line);) {
    q4t::io::Json input;
    if (!q4t::io::ParseJson(line, &input, true, kSchemaJsonLimits)) return 2;
    ChatRequestPlan plan;
    ChatPlanError error;
    const auto status = PlanChatRequest(input, config, &plan, &error);
    if (status) {
      std::cout << "accepted\n";
    } else {
      std::cout << "rejected " << error.param << '\n';
    }
  }
}
