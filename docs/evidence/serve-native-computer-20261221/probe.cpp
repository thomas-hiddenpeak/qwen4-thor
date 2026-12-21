#include <iostream>
#include <string>

#include "q4t/server/output_schema.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_input.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true, kApplicationJsonLimits))
      return 3;
    for (const auto use :
         {ResponsesToolUse::kGeneration, ResponsesToolUse::kRegistration,
          ResponsesToolUse::kInputCount}) {
      ChatPlanError error;
      q4t::io::Json tools, choice;
      auto status = NormalizeResponsesTools(request, &tools, &choice, &error,
                                            nullptr, nullptr, nullptr, use);
      if (status)
        std::cout << "OK " << OutputJson(choice) << ' ' << tools.array.size()
                  << '\n';
      else
        std::cout << error.param << ' ' << status.message() << '\n';
    }
    ChatPlanError error;
    ResponsesInputPlan input;
    auto status =
        NormalizeResponsesInput(request, &input, &error, false, true, true);
    if (!status)
      std::cout << error.param << ' ' << status.message() << '\n';
    else
      std::cout << "INPUT " << input.messages.array.size() << '\n';
  }
}
