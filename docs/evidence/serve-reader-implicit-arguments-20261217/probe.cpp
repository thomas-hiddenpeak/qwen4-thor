// Apply the native Responses defaults and check the proposed argument value.
#include <iostream>
#include <string>

#include "q4t/server/chat_plan.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_input.h"
#include "q4t/server/schema_graph.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row, tools, choice, active;
    if (!q4t::io::ParseJson(line, &row, true, kSchemaJsonLimits)) return 2;
    ChatPlanError error;
    const auto status = NormalizeResponsesTools(
        *row.Find("request"), &tools, &choice, &error, nullptr, nullptr,
        &active, ResponsesToolUse::kInputCount);
    if (!status) {
      std::cerr << row.GetString("name") << ": " << error.param << " "
                << status.message() << "\n";
      return 3;
    }
    const Json* function = nullptr;
    for (const auto& tool : tools.array) {
      if (const auto* f = tool.Find("function")) {
        if (function) return 4;
        function = f;
      }
    }
    if (!function) return 5;
    const bool strict = function->GetBool("strict");
    const auto* schema = function->Find("parameters");
    if (!schema) return 6;
    bool accepted = true;
    if (strict) {
      OutputSchemaGraph graph;
      if (!graph.Init(*schema, true, &error.param)) return 7;
      accepted = graph.Check(*row.Find("value")).ok();
    }
    std::cout << OutputJson(Object({{"name", String(row.GetString("name"))},
                                    {"strict", Boolean(strict)},
                                    {"parameters", *schema},
                                    {"accepted", Boolean(accepted)}}))
              << '\n';
  }
}
