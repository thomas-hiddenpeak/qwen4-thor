// Exercise production object storage without listening or loading a model.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/http_response.h"
#include "q4t/server/object_store.h"
#include "q4t/server/uploads.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace std::chrono_literals;
  if (const int r = MaybeRunObjectWorker(argc, argv); r >= 0) return r;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  Uploads uploads(objects);
  for (std::string line; std::getline(std::cin, line);) {
    q4t::io::Json input;
    if (!q4t::io::ParseJson(line, &input, true)) return 3;
    BinaryAccess access{"client:precision",
                        std::chrono::steady_clock::now() + 30s, {}};
    auto result = uploads.Create(access, input);
    if (result.ok()) {
      const auto id = result.value.GetString("id");
      auto found = uploads.Retrieve(access, id);
      if (!found.ok() || found.value.GetString("id") != id ||
          found.value.GetString("status") != "pending")
        return 4;
    }
    std::cout << result.http_status << ' '
              << (result.ok() ? "pending" : result.code) << ' '
              << (result.ok() ? std::to_string(result.value.GetInt("bytes"))
                              : result.value.GetString("param"))
              << '\n';
  }
}
