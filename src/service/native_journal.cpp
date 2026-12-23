#include "native_state.h"

#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cstdlib>
#include <fstream>
#include <filesystem>

namespace q4t::service::native {
namespace {
// Keep telemetry best-effort. A full socket cannot block a durable stop.
void ObserveMemory(int fd) {
  std::array<uint64_t, 3> frame{Now(), 0, 0};
  std::ifstream info("/proc/meminfo");
  std::string key, unit;
  uint64_t size;
  while (info >> key >> size >> unit) {
    if (unit != "kB") return;
    if (key == "MemTotal:") frame[1] = size * 1024;
    if (key == "MemAvailable:") {
      frame[2] = size * 1024;
      if (frame[1] && frame[2] <= frame[1])
        send(fd, frame.data(), sizeof(frame), MSG_DONTWAIT | MSG_NOSIGNAL);
      return;
    }
  }
}
}  // namespace

int RunJournal(int argc, char** argv) {
  Check(argc == 7, "invalid native journal invocation");
  const int fd = Number(argv[2], 1'000'000);
  CheckPeer(fd, {static_cast<pid_t>(Number(argv[3], INT32_MAX)),
                 Number(argv[4], INT64_MAX)});
  const auto settings = Load(argv[5]);
  Check(settings.id == argv[6] &&
            std::filesystem::equivalent(settings.guardian, "/proc/self/exe"),
        "wrong journal owner");
  auto lock = Lock(settings, "writer.lock");
  auto state = ReadState(settings);
  const auto boot = SystemId("boot_id");
  const auto* observer = std::getenv("Q4T_GUARDIAN_MEMORY_FD");
  const int memory =
      observer ? static_cast<int>(Number(observer, 1'000'000)) : -1;
  uint64_t sequence = 0, next = 0;
  auto respond = [&](const char* key, const Json& payload) {
    Send(fd, w::Object({{"version", w::Unsigned(1)},
                        {"sequence", w::Unsigned(sequence)},
                        {"ok", w::Boolean(true)},
                        {key, payload}}));
  };
  respond("snapshot", state);
  for (;;) {
    if (memory >= 0 && Now() >= next) {
      ObserveMemory(memory);
      next = Now() + 100'000'000;
    }
    pollfd pfd{fd, POLLIN, 0};
    const int status = poll(&pfd, 1, 100);
    if (status == 0) continue;
    if (status < 0 || (pfd.revents & (POLLERR | POLLHUP | POLLNVAL))) return 0;
    const auto message = Receive(fd, 0);
    Check(w::HasKeys(message, {"version", "sequence", "request"}) &&
              Integer(message, "version") == 1 &&
              Integer(message, "sequence") == ++sequence,
          "invalid journal sequence");
    auto result = Apply(state, *message.Find("request"), Now(), boot);
    Persist(settings, state);
    respond("receipt", w::Object({{"revision", *state.Find("revision")},
                                  {"result", result}}));
  }
}
}  // namespace q4t::service::native
