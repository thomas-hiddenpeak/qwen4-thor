// CPU-only probe. Capture the native parser's message and delta fields.
#include <iostream>
#include <string>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/chat_response_parser.h"

int main() {
  using q4t::server::ChatResponseParser;
  using q4t::server::ResponseDelta;
  for (std::string line; std::getline(std::cin, line);) {
    q4t::io::Json input;
    if (!q4t::io::ParseJson(line, &input).ok()) return 1;
    const auto* request = input.Find("request");
    const auto* chunks = input.GetArray("chunks");
    if (!request || !chunks) return 2;
    ChatResponseParser parser;
    if (!parser.Init(*request, input.GetString("prefix"), "raw", true).ok())
      return 3;
    std::vector<ResponseDelta> parts;
    for (const auto& chunk : chunks->array) {
      if (!chunk.IsString() || !parser.Append(chunk.str, &parts).ok()) return 4;
    }
    if (!parser.Finish(input.GetBool("length", false), &parts).ok()) return 5;
    std::cout << R"({"message":)" << parser.MessageJson() << R"(,"deltas":[)";
    bool first = true;
    for (const auto& part : parts) {
      if (!first) std::cout << ',';
      std::cout << part.ToJson();
      first = false;
    }
    std::cout << "]}\n";
  }
}
