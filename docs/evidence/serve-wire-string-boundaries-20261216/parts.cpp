// Exercise the production validators for Chat file metadata and list cursors.
#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/file_input.h"

int main() {
  using namespace q4t::server;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json fixture;
    if (!q4t::io::ParseJson(line, &fixture, true)) return 2;
    const auto* file = fixture.Find("part");
    FileInputSource source;
    const bool accepted =
        file ? ParseFileInputSource(*file, FileInputProfile::kChat, "part",
                                    &source).ok()
             : ValidApplicationId(fixture.GetString("after"));
    std::cout << std::boolalpha << accepted << '\n';
  }
}
