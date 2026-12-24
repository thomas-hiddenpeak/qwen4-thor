#pragma once

#include <chrono>
#include "native_access.h"

namespace q4t::service::ingress {

// The live gateway never waits on the policy directory. Only a successfully
// reaped child can supply a new snapshot and it cannot update credentials.
class AccessReader {
 public:
  ~AccessReader();
  void Initialize(const native::Settings& settings, AccessPolicy bootstrap,
                  ClientAccess& access);
  void Step(const native::Settings& settings, ClientAccess& access);

 private:
  using Clock = std::chrono::steady_clock;
  void Changes();
  void Start(const native::Settings& settings);
  bool Finish(ClientAccess& access, int status);
  void Retry();

  OwnedFd watch_, data_, process_;
  pid_t child_ = -1;
  bool pending_ = false, killed_ = false;
  unsigned failures_ = 0;
  Clock::time_point due_{}, deadline_{}, retry_{};
};

int AccessReaderMain(char** argv);
}  // namespace q4t::service::ingress
