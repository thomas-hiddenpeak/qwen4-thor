// Feed canonicalized history and incoming items directly to the native binder.
// This exercises the target selector only, with no store or model state.
#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/tool_result_contracts.h"

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json row;
    if (!q4t::io::ParseJson(line, &row, true) || !row.IsArray() ||
        row.array.size() != 2 || !row.array[0].IsArray() ||
        !row.array[1].IsArray())
      return 1;
    auto& items = row.array[1].array;
    if (items.empty()) return 1;
    const auto reply = q4t::server::ResolveFunctionOutputIds(
        row.array[0].array, items, "items");
    if (reply.ok()) {
      std::cout << "ok";
      for (const auto& item : items) {
        if (item.GetString("type") == "function_call_output")
          std::cout << ' ' << item.GetString("call_id");
      }
      std::cout << '\n';
    } else {
      std::cout << reply.http_status << ' ' << reply.code << ' '
                << reply.value.GetString("param") << '\n';
    }
  }
  return std::cin.eof() && std::cout.good() ? 0 : 2;
}
