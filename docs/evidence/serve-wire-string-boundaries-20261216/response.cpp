#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/responses_plan.h"

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.model_aliases = {std::string(256, 'x'), std::string()};
  for (int i = 0; i < 85; ++i) config.model_aliases.back() += "测";
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json body;
    if (!q4t::io::ParseJson(line, &body, true)) return 2;
    ChatPlanError error;
    ResponsesEnvelope envelope;
    const auto status =
        ParseResponsesEnvelope(body, config, &envelope, &error);
    std::cout << (status.ok() ? "accepted" : error.param) << '\n';
  }
}
