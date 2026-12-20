// Feed canonicalized rows to the native selector and public binding checks.
// No schema, private program contract, store or model is required.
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
    auto reply = q4t::server::ResolveFunctionOutputIds(
        row.array[0].array, items, "items");
    if (reply.ok()) {
      auto all = row.array[0];
      all.array.insert(all.array.end(), items.begin(), items.end());
      q4t::io::Json bindings;
      reply = q4t::server::BindToolResultContracts({}, all, &bindings);
      if (!reply.ok()) return 3;
      reply = q4t::server::CheckConversationToolResults(
          row.array[0].array, items, bindings, {});
    }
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
