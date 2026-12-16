// Differential for the two native contracts. A completed identified call may
// carry a previous tool error as opaque text. Only parse executable arguments.
#include "q4t/server/chat_tool_history.h"
#include "q4t/server/request_json.h"

#include <iostream>
#include <string>

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json messages;
    if (!q4t::io::ParseJson(line, &messages, true, kSchemaJsonLimits) ||
        !messages.IsArray() || messages.array.empty())
      return 2;
    const auto* calls = messages.array[0].GetArray("tool_calls");
    if (!calls || calls->array.size() != 1) return 3;
    const auto& call = calls->array[0];
    const auto& fn = call.Has("function") ? *call.Find("function") : call;
    q4t::io::Json value;
    const bool executable = q4t::io::ParseJson(fn.GetString("arguments"),
                                               &value, true, kSchemaJsonLimits)
                            && value.IsObject();
    std::cout << (PlanToolResultOrder(messages) ? "keep" : "reject") << " "
              << (executable ? "object" : "invalid") << '\n';
  }
}
