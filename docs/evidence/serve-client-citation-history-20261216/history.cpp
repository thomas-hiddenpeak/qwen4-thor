// Read JSON requests from stdin and run the native Chat history checks.
#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/chat_tool_history.h"
#include "q4t/server/chat_template.h"
#include "q4t/server/legacy_tools.h"
#include "q4t/server/request_json.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true, kSchemaJsonLimits)) return 1;
    LegacyToolRequest normal;
    std::string param;
    auto status = NormalizeLegacyTools(request, &normal, &param);
    if (status) {
      const auto* messages = normal.request.GetArray("messages");
      if (!messages) return 2;
      status = ValidateChatMessageProfile(*messages, &param);
      if (status)
        status = PlanToolResultOrder(*messages, nullptr, {}, &param);
    }
    if (!status && param.empty()) return 3;
    std::cout << (status ? "ok" : param) << '\n';
  }
}
