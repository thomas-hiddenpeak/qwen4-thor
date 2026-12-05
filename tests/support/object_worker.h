#pragma once

#include <chrono>
#include <stdexcept>
#include <thread>

#include "q4t/server/grammar_process.h"
#include "q4t/server/object_store.h"

namespace q4t::test {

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
