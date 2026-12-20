#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_input.h"
#include "q4t/server/output_schema.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true, kApplicationJsonLimits))
      return 3;
    ChatPlanError error;
    ResponsesInputPlan plan;
    auto status = NormalizeResponsesInput(request, &plan, &error, false, true,
                                          true);
    if (!status) {
      std::cout << error.param << ' ' << status.message() << '\n';
    } else {
      std::cout << OutputJson(plan.messages) << '\n';
    }
  }
}
