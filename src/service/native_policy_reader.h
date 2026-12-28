#pragma once

#include <chrono>

#include "native_state.h"

namespace q4t::service::native {
// Independent leases, descriptors and retry budgets per publication stream.
class PolicyReader {
 public:
  explicit PolicyReader(bool limits) : limits_(limits) {}
  ~PolicyReader();
  void Watch(const Settings& settings);
  std::string Poll(const Settings& settings);

 private:
  using Clock = std::chrono::steady_clock;
  void Changes();
  void Start(const Settings& settings);
  bool Finish(std::string& output, int status);
  void Retry();
  const bool limits_;
  OwnedFd watch_, data_, process_;
  pid_t child_ = -1;
  bool pending_ = false, killed_ = false;
  unsigned failures_ = 0;
  Clock::time_point due_{}, deadline_{}, retry_{};
};
int PolicyReaderMain(char** argv, bool limits);
}  // namespace q4t::service::native
