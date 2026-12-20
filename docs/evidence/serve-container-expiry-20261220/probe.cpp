// Observe container metadata and workspace writes in a private object store.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/containers.h"
#include "q4t/server/object_store.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace std::chrono_literals;
  if (const int r = MaybeRunObjectWorker(argc, argv); r >= 0) return r;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore store(options);
  for (std::string raw; std::getline(std::cin, raw);) {
    StateAccess access{"client:expiry", std::chrono::steady_clock::now() + 25s,
                       {}};
    const auto count = [&] {
      ObjectRequest request;
      request.scope = access.scope;
      request.kind = ObjectKind::kToolRun;
      request.operation = ObjectOperation::kHealth;
      return store.Execute(request, access.deadline).value.GetInt("objects", -1);
    };
    const auto before = count();
    const auto result =
        HandleContainers(store, access, "POST", "/v1/containers", raw);
    const auto after = count();
    if (before < 0 || after < 0) return 3;
    std::cout << result.http_status << ' ' << after - before << ' ';
    if (!result.ok()) {
      std::cout << result.code << ' ' << result.value.GetString("param", "-")
                << '\n';
      continue;
    }
    const auto id = result.value.GetString("id");
    const auto found =
        HandleContainers(store, access, "GET", "/v1/containers/" + id, "");
    if (!found.ok() || found.value.GetString("id") != id) return 4;
    ObjectRequest row;
    row.id = "workspace_" + id;
    row.scope = access.scope;
    row.kind = ObjectKind::kToolRun;
    const auto work = store.Execute(row, access.deadline);
    if (!work.ok()) return 5;
    const auto* lifetime = found.value.Find("expires_after");
    if (!lifetime) return 6;
    std::cout << lifetime->GetInt("minutes", -1) << ' '
              << work.value.GetInt("expires_at") -
                     found.value.GetInt("last_active_at")
              << '\n';
  }
}
