// Exercise the file-local validator with the original JSON number spelling.
#include <iostream>
#include <string>

#include "src/server/chat_template.cpp"

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json message;
    q4t::io::JsonParseLimits limits;
    limits.reject_duplicate_keys = true;
    limits.allow_exact_number_text = true;
    if (!q4t::io::ParseJson(line, &message, true, limits)) return 1;
    std::string param;
    auto result = q4t::server::ValidateAnnotations(message, "message", &param);
    std::cout << (result ? "accept" : param) << '\n';
  }
  return std::cin.bad() ? 1 : 0;
}
