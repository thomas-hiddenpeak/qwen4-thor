// Run the actual Chat input and audio preparation boundaries on the CPU.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/chat_audio_inputs.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/request_json.h"

int main() {
  using namespace q4t::server;
  const BinaryAccess access{"local",
                            std::chrono::steady_clock::time_point::max(), {}};
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json req;
    if (!q4t::io::ParseJson(line, &req, true, kApplicationJsonLimits)) return 1;
    std::string param;
    auto valid = ValidateChatContract(req, "qwen3.8-flash-next", true, &param,
                                      false, true, {}, false, true);
    if (!valid) {
      std::cout << "400 " << param << " " << valid.message() << '\n';
      continue;
    }
    ChatAudioInputs inputs;
    auto parsed = inputs.Prepare(req, access);
    if (!parsed.ok()) {
      std::cout << parsed.http_status << " " << parsed.value.GetString("param")
                << " " << parsed.message << '\n';
      continue;
    }
    size_t bytes = 0;
    for (const auto& input : inputs.Inputs()) bytes += input.source.bytes.size();
    std::cout << "200 " << inputs.Inputs().size() << " " << bytes << '\n';
  }
  return std::cin.eof() ? 0 : 1;
}
