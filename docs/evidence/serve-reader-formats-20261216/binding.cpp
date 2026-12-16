#include <iostream>
#include <string>

#include "src/server/schema_string.h"

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json row;
    if (!q4t::io::ParseJson(line, &row, true)) return 2;
    const auto* schema = row.Find("schema");
    const auto* value = row.Find("value");
    if (!schema || !value || !value->IsString()) return 3;
    bool accepted = false;
    size_t work = 8 << 20;
    auto status = q4t::server::CheckSchemaString(*schema, value->str,
                                                 &work, &accepted);
    if (!status) {
      std::cerr << status.message() << '\n';
      return 4;
    }
    std::cout << accepted << '\n';
  }
}
