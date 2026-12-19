// Compare the same SDK history item at input and conversation boundaries.
#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/responses_item_shape.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json item;
    if (!q4t::io::ParseJson(line, &item, true)) return 1;
    auto check = [&](ResponsesItemShape shape, bool agent) {
      ChatPlanError error;
      auto valid = ValidateResponsesItemShape(item, shape, &error, "item", agent);
      if (valid) return std::string("ok");
      return std::to_string(error.http_status) + "/" + error.code + "/" +
             error.param;
    };
    std::cout << check(ResponsesItemShape::kInput, false) << '\t'
              << check(ResponsesItemShape::kInput, true) << '\t'
              << check(ResponsesItemShape::kConversation, false) << '\n';
  }
  return !std::cin.eof() || !std::cout;
}
