#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_plan.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true, kApplicationJsonLimits))
      return 3;
    const auto* input = request.Find("input");
    if (!input) return 4;
    for (const bool beta : {false, true}) {
      for (const bool count : {false, true}) {
        ChatPlanConfig config;
        config.model = "base";
        config.structured = true;
        config.count_input_only = count;
        config.responses_multi_agent = beta;
        ResponsesEnvelope envelope;
        ChatPlanError error;
        q4t::io::Json effective;
        auto status = ParseResponsesEnvelope(request, config, &envelope, &error);
        if (status)
          status = ValidateResponsesPreparation(envelope, *input, config,
                                                &effective, &error);
        if (status)
          std::cout << "OK\n";
        else
          std::cout << error.code << ' ' << error.param << ' '
                    << status.message() << '\n';
      }
    }
  }
}
