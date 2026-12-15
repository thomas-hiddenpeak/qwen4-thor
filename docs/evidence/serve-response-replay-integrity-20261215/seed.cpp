#include <chrono>
#include <iostream>

#include "q4t/server/object_store.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_api.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  options.directory = argv[1];
  ObjectStore objects(options);
  std::string row;
  while (std::getline(std::cin, row)) {
    ObjectRequest request;
    request.scope = "client:cpu-a";
    request.operation = ObjectOperation::kPut;
    if (!q4t::io::ParseJson(row, &request.data, true, kSchemaJsonLimits))
      return 2;
    request.id = request.data.Find("response")->GetString("id");
    const auto result = objects.Execute(
        request, std::chrono::steady_clock::now() + std::chrono::seconds(5));
    if (!result.ok() || result.commit_unknown) {
      std::cerr << result.code << "\n";
      return 3;
    }
    std::cout << request.id << "\n";
  }
  return 0;
}
