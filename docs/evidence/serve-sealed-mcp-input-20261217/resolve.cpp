// Exercise shared input resolution before compaction authentication.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_state.h"
#include "src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  ObjectStore storage(options);
  ResponsesState state(storage);
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json items;
    if (!q4t::io::ParseJson(line, &items, true, kApplicationJsonLimits))
      return 3;
    for (bool multi : {false, true}) {
      StateAccess access{"client:sealed", std::chrono::steady_clock::now() +
                                              std::chrono::seconds(5),
                         {}};
      const auto answer = state.ResolveItems(items, access, 4096, nullptr,
                                             nullptr, nullptr, multi);
      auto errors = Array();
      for (const auto& item : answer.value.array)
        if (item.GetString("type") == "mcp_call")
          if (const auto* field = item.Find("error"))
            errors.array.push_back(*field);
      std::cout << OutputJson(Object({
          {"status", Number(answer.http_status)},
          {"param", String(answer.value.GetString("param"))},
          {"code", String(answer.code)},
          {"errors", errors},
      })) << std::endl;
    }
  }
}
