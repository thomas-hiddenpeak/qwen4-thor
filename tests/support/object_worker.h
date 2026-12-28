#pragma once

#include <chrono>
#include <memory>
#include <stdexcept>
#include <thread>

#include "q4t/server/grammar_process.h"
#include "q4t/server/object_store.h"

namespace q4t::test {

// Independent fixtures share one application controller and worker slot.
// Acquiring the controller first ensures the previous controller has already
// published any child it could not reap during its bounded shutdown.
inline std::unique_ptr<server::ObjectStore> OpenFixtureObjectStore(
    const server::ObjectStoreOptions& options,
    std::chrono::steady_clock::time_point deadline =
        std::chrono::steady_clock::now() + std::chrono::seconds(3)) {
  using namespace std::chrono_literals;
  if (options.domain != server::ObjectStoreDomain::kApplication)
    throw std::invalid_argument("expected application object fixture");
  std::unique_ptr<server::ObjectStore> store;
  do {
    if (!store) {
      store = std::make_unique<server::ObjectStore>(options);
      if (store->Health().state == "controller_owned") store.reset();
    }
    if (store && !server::detail::IsolatedCleanupPending(
                     server::IsolatedWorkerDomain::kObjects))
      return store;
    std::this_thread::sleep_for(1ms);
  } while (std::chrono::steady_clock::now() < deadline);
  throw std::runtime_error("previous object fixture still owns its worker");
}

inline void WaitForRetiredObjectWorker(const server::ObjectStore& objects) {
  using namespace std::chrono_literals;
  const auto deadline = std::chrono::steady_clock::now() + 3s;
  do {
    server::detail::PollIsolatedWorkers(server::IsolatedWorkerDomain::kObjects);
    const auto health = objects.Health();
    if (!health.pending && health.workers_started > 0 &&
        health.workers_started == health.workers_reaped)
      return;
    std::this_thread::sleep_for(1ms);
  } while (std::chrono::steady_clock::now() < deadline);
  throw std::runtime_error("object worker was not reaped");
}

}  // namespace q4t::test
