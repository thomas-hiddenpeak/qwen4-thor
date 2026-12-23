// Independent CPU process. Delay waitpid confirmation for our own children
// without inducing an uninterruptible kernel wait on the host.
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstdio>
#include <filesystem>
#include <string_view>

#include "q4t/server/http_connection.h"
#include "q4t/server/live_worker.h"
#include "sip_child.h"

namespace {
using q4t::server::kRealtimeConnections;
using q4t::server::SipChild;
bool delay = false;

int Tasks() {
  int n = 0;
  for (const auto& entry :
       std::filesystem::directory_iterator("/proc/self/task"))
    if (entry.is_directory()) ++n;
  return n;
}

bool Start(SipChild& child, SipChild::Role role,
           const q4t::server::LiveWorkerReservation& charge = {}) {
  return child.Start("/proc/self/exe", {"--hold"}, -1, role, charge) &&
         child.Ready("READY");
}
}  // namespace

extern "C" pid_t __real_waitpid(pid_t, int*, int);
extern "C" pid_t __wrap_waitpid(pid_t pid, int* status, int flags) {
  if (delay && pid > 0 && flags == WNOHANG) return 0;
  return __real_waitpid(pid, status, flags);
}

int main(int argc, char** argv) {
  alarm(12);
  if (argc == 2 && std::string_view(argv[1]) == "--hold") {
    if (send(3, "READY", 5, MSG_NOSIGNAL) != 5) return 1;
    char byte;
    return recv(3, &byte, 1, 0) == 0 ? 0 : 1;
  }
  if (argc != 1 || Tasks() != 1) return 2;
  using q4t::server::OptionalMemoryBudget;
  using q4t::server::OptionalMemoryLease;
  constexpr auto pair = q4t::server::kSipSignalingAddressSpace +
                        q4t::server::kSipWebhookAddressSpace;
  auto budget = std::make_shared<OptionalMemoryBudget>([](uint64_t bytes) {
    return bytes <= pair + OptionalMemoryBudget::kMargin;
  });
  const auto dial = SipChild::Role::kOutbound;
  SipChild spare;
  signal(SIGCHLD, SIG_IGN);
  if (Start(spare, dial)) return 3;
  signal(SIGCHLD, SIG_DFL);
  for (int i = 0; i < 32; ++i)
    if (spare.Start("/proc/self/missing", {}, -1, dial,
                    OptionalMemoryLease::ReserveWorkers(budget, pair)) ||
        spare.Fd() >= 0 || budget->Used())
      return 4;

  auto reservation = OptionalMemoryLease::ReserveWorkers(budget, pair);
  SipChild publisher;
  if (!reservation || !Start(spare, SipChild::Role::kListener, reservation) ||
      !Start(publisher, SipChild::Role::kListener, reservation))
    return 16;
  reservation.reset();
  if (!publisher.Stop() || budget->Used() != pair) return 17;
  delay = true;
  if (spare.Stop() || budget->Used() != pair ||
      OptionalMemoryLease::ReserveWorkers(budget, 1))
    return 18;
  delay = false;
  SipChild::ReapRetired();
  if (budget->Used()) return 19;

  const pid_t other = fork();
  if (!other) _exit(23);
  if (other < 0) return 5;
  std::array<SipChild, kRealtimeConnections> active;
  for (auto& child : active)
    if (!Start(child, dial)) return 6;
  delay = true;
  for (auto& child : active)
    if (child.Stop() || Tasks() != 1) return 7;
  SipChild::ReapRetired();
  if (Start(spare, dial)) return 8;
  if (!Start(spare, SipChild::Role::kListener)) return 9;
  delay = false;
  if (!spare.Stop()) return 10;
  SipChild::ReapRetired();
  int status = 0;
  if (waitpid(other, &status, 0) != other || !WIFEXITED(status) ||
      WEXITSTATUS(status) != 23)
    return 11;
  if (waitpid(-1, &status, WNOHANG) != -1 || errno != ECHILD) return 12;
  for (auto& child : active)
    if (!Start(child, dial)) return 13;
  for (auto& child : active)
    if (!child.Stop()) return 14;
  if (waitpid(-1, &status, WNOHANG) != -1 || errno != ECHILD) return 15;
  std::puts("bounded wait, independent listener, recovered, no children");
}
