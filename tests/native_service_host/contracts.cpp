#include "native_state.h"

#include <arpa/inet.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <filesystem>
#include <fstream>
#include <iostream>

#include "q4t/service/service_cli.h"

namespace {
namespace fs = std::filesystem;
using namespace q4t::service;
using namespace q4t::service::native;

OwnedFd Listen(int port) {
  OwnedFd sock(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  const int reuse = 1;
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  Check(sock.Get() >= 0 &&
            setsockopt(sock.Get(), SOL_SOCKET, SO_REUSEADDR, &reuse,
                       sizeof(reuse)) == 0 &&
            bind(sock.Get(), reinterpret_cast<sockaddr*>(&address),
                 sizeof(address)) == 0 &&
            listen(sock.Get(), 4) == 0,
        "fixture bind failure");
  return sock;
}
int FakeModel(int argc, char** argv) {
  Check(argc == 14 && std::string(argv[6]) == "--port" &&
            std::string(argv[5]) == "127.0.0.1",
        "unexpected model command");
  auto sock = Listen(Number(argv[7], 65535));
  for (;;) {
    OwnedFd client(accept(sock.Get(), nullptr, nullptr));
    char input[1024];
    if (read(client.Get(), input, sizeof(input)) <= 0) continue;
    std::string response =
        "HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
        "{\"status\":\"ready\",\"live\":true,\"ready\":true}";
    send(client.Get(), response.data(), response.size(), MSG_NOSIGNAL);
  }
}

void Ledger() {
  Settings cfg;
  cfg.id = SystemId("uuid");
  auto state = InitialState(cfg);
  std::string boot = SystemId("boot_id");
  auto now = Now();
  auto apply = [&](const std::string& op, Json args) {
    Json next = state;
    auto result =
        Apply(next,
              w::Object({{"id", w::String(SystemId("uuid"))},
                         {"operation", w::String(op)},
                         {"args", args},
                         {"expected_revision", *state.Find("revision")}}),
              now, boot);
    Validate(cfg, next);
    state = next;
    return result;
  };
  auto desired = [&](const char* value) {
    apply("desired", w::Object({{"state", w::String(value)}}));
  };
  auto authorize = [&] {
    auto proof = w::Object({{"device_usable", w::Boolean(false)},
                            {"cleanup_complete", w::Boolean(true)},
                            {"identity_valid", w::Boolean(true)},
                            {"resources_safe", w::Boolean(true)},
                            {"lease_continuous", w::Boolean(true)}});
    return apply("authorize", w::Object({{"role", w::String("controller")},
                                         {"proof", proof}}));
  };
  Check(!authorize().GetBool("allowed"), "stopped grant");
  for (int n = 1; n <= 4; ++n) {
    desired("RUNNING");
    auto result = authorize();
    Check(result.GetBool("allowed") &&
              Integer(*result.Find("grant"), "generation") ==
                  static_cast<uint64_t>(n) &&
              !authorize().GetBool("allowed"),
          "duplicate or missing authority");
    desired("STOPPED");
    apply("retired",
          w::Object({{"role", w::String("controller")},
                     {"ticket", *result.Find("grant")->Find("ticket")},
                     {"verified", w::Boolean(true)}}));
  }
  desired("RUNNING");
  Check(!authorize().GetBool("allowed"), "budget reset by stop");
  boot = SystemId("uuid");
  now += 86'400'000'000'000ULL;
  Check(!authorize().GetBool("allowed"), "budget reset by boot");
  now += 900'000'000'000ULL;
  Check(authorize().GetBool("allowed"), "expired circuit");
  std::cout << "PASS budgets, generation, clock and durable intent\n";
}
class Fixture {
 public:
  explicit Fixture(const fs::path& root) : root_(root), path_(root / "state") {
    fs::create_directory(root_);
    std::ofstream(root_ / "lease");
    std::ofstream(root_ / "config.json") << "{}";
    auto fd = Listen(0);
    sockaddr_in addr{};
    socklen_t size = sizeof(addr);
    Check(getsockname(fd.Get(), reinterpret_cast<sockaddr*>(&addr), &size) == 0,
          "no port");
    init_ = {"--model-dir",   root_,    "--lease",
             root_ / "lease", "--port", std::to_string(ntohs(addr.sin_port))};
    Run("init", true, init_);
  }
  ~Fixture() {
    if (live_) {
      try {
        Run("stop");
      } catch (...) {
      }
    }
  }
  pid_t Spawn(std::string op, const std::vector<std::string>& extra = {}) {
    std::vector<std::string> args = {"/proc/self/exe", "service", op, "--state",
                                     path_};
    args.insert(args.end(), extra.begin(), extra.end());
    std::vector<char*> ptrs;
    for (auto& s : args) ptrs.push_back(s.data());
    ptrs.push_back(nullptr);
    auto pid = fork();
    Check(pid >= 0, "fork failed");
    if (!pid) {
      int out = open((root_ / (op + ".out")).c_str(),
                     O_WRONLY | O_TRUNC | O_CREAT, 0600);
      if (out < 0 || dup2(out, 1) < 0) _exit(127);
      close(out);
      char* env[] = {nullptr};
      execve(ptrs[0], ptrs.data(), env);
      _exit(127);
    }
    return pid;
  }
  void Wait(pid_t pid, bool success) {
    int code;
    for (int i = 0; i < 220; ++i) {
      if (waitpid(pid, &code, WNOHANG) == pid) {
        Check(WIFEXITED(code) && WEXITSTATUS(code) == (success ? 0 : 1),
              "unexpected CLI exit");
        return;
      }
      usleep(50'000);
    }
    kill(pid, SIGTERM);
    waitpid(pid, &code, 0);
    throw std::runtime_error("CLI timeout");
  }
  Json Run(std::string op, bool success = true,
           const std::vector<std::string>& extra = {}) {
    if (op == "start" && success) live_ = true;
    Wait(Spawn(op, extra), success);
    if (!success) return {};
    if (op == "stop") live_ = false;
    std::ifstream in(root_ / (op + ".out"));
    std::string raw;
    Json response;
    Check(std::getline(in, raw) && w::Parse(raw, &response).ok(),
          "bad CLI JSON");
    return response;
  }
  template <typename Test>
  Json Until(Test test, int seconds = 10) {
    const auto end = Now() + seconds * 1'000'000'000ULL;
    do {
      usleep(150'000);
      auto reply = Run("status");
      if (test(reply)) return reply;
    } while (Now() < end);
    throw std::runtime_error("state timeout");
  }
  void Exercise() {
    Run("init", false, init_);
    Run("check");
    Run("stop");
    auto lock = Lock(Load(path_), "guardian.lock");
    Run("status", false);
    lock.Reset();
    // Foreground wait and an explicit stop may read the same receipt together.
    auto reader = Lock(Load(path_), "guardian.lock", true);
    Run("status");
    Run("start", false);
    reader.Reset();
    std::ofstream(root_ / "lease.recovery-required");
    Run("start", false);
    fs::remove(root_ / "lease.recovery-required");
    OwnedFd lease(open((root_ / "lease").c_str(), O_RDWR));
    Check(flock(lease.Get(), LOCK_EX | LOCK_NB) == 0, "lease retained");
    Run("start", false);
    lease.Reset();
    std::ofstream(root_ / "visibility") << "unknown";
    auto pending = Spawn("run");
    live_ = true;
    auto waiting = Until([](const Json& r) {
      return r.GetString("state") == "WAIT_DEPENDENCY";
    });
    Check(!waiting.GetBool("business_ready") &&
              Integer(waiting, "model_generation") == 0,
          "unknown cold state granted a model");
    Run("stop");
    Wait(pending, true);
    std::cout << "PASS lease, lock, cold refusal and startup stop\n";
    std::ofstream(root_ / "visibility") << "idle";
    auto started = Run("start");
    Check(
        started.GetBool("business_ready") && started.GetBool("daemon_detached"),
        "not ready");
    Run("start", false);
    auto first = Integer(started, "model_pid");
    std::ofstream(root_ / "visibility") << "unknown";
    auto degraded = Until(
        [](const Json& r) {
          return r.GetString("state") == "READY_DEGRADED" &&
                 r.Find("controller_health") &&
                 r.Find("controller_health")->GetString("observation") ==
                     "UNKNOWN";
        },
        15);
    Check(Integer(degraded, "model_pid") == first &&
              degraded.GetBool("business_ready"),
          "telemetry killed model");
    std::cout << "PASS daemon, single instance and telemetry loss\n";
    std::ofstream(root_ / "visibility") << "idle";
    OwnedFd pin;
    Check(OpenProcess({static_cast<pid_t>(first),
                       Integer(started, "model_start_ticks")},
                      &pin)
                  .ok() &&
              SignalProcess(pin.Get(), SIGKILL).ok(),
          "fault injection failed");
    auto recovered = Until(
        [](const Json& r) {
          return Integer(r, "model_generation") == 2 &&
                 r.GetBool("business_ready");
        },
        13);
    Check(Integer(recovered, "model_pid") != first, "old model still active");
    Check(OpenProcess({static_cast<pid_t>(Integer(recovered, "model_pid")),
                       Integer(recovered, "model_start_ticks")},
                      &pin)
                  .ok() &&
              SignalProcess(pin.Get(), SIGKILL).ok(),
          "second fault injection failed");
    Until([](const Json& r) { return r.GetString("state") == "QUARANTINED"; });
    auto stop = Run("stop");
    Check(stop.GetBool("stop_durable") && stop.GetBool("cleanup_confirmed") &&
              stop.GetString("quarantine") == "unknown_exit_repeated",
          "stop or quarantine lost");
    Run("start", false);
    std::cout << "PASS recovery, quarantine and clean stop\n";
    fs::rename(path_ / "native-ledger.json", path_ / "preserved");
    fs::create_symlink("preserved", path_ / "native-ledger.json");
    Run("status", false);
    fs::remove(path_ / "native-ledger.json");
    std::ofstream(path_ / "native-ledger.json") << "{}";
    fs::permissions(path_ / "native-ledger.json",
                    fs::perms::owner_read | fs::perms::owner_write);
    Run("start", false);
    std::cout << "PASS corrupt state and symlink refused\n";
  }
  void RunningFault() {
    auto started = Run("start");
    std::ofstream(root_ / "visibility") << "lost";
    auto state = Until(
        [](const Json& r) {
          return r.GetString("state") == "QUARANTINED" &&
                 r.Find("model_pid")->IsNull();
        },
        17);
    Check(Integer(state, "model_generation") ==
                  Integer(started, "model_generation") &&
              !state.GetBool("business_ready") &&
              Run("stop").GetString("quarantine") == "device_failure",
          "running GPU fault did not retire the process");
    std::cout << "PASS running device fault cleanup without replacement\n";
  }
  void DeviceFault() {
    std::ofstream(root_ / "visibility") << "lost";
    auto pending = Spawn("run");
    live_ = true;
    auto state = Until(
        [](const Json& r) { return r.GetString("state") == "QUARANTINED"; });
    Check(Integer(state, "model_generation") == 0 &&
              Run("stop").GetString("quarantine") == "device_failure",
          "lost GPU not protected");
    Wait(pending, true);
    std::cout << "PASS positive device failure\n";
  }

 private:
  fs::path root_, path_;
  std::vector<std::string> init_;
  bool live_ = false;
};
}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc > 1 && std::string(argv[1]) == "service")
      return RunService(argc, argv);
    if (argc > 1 && std::string(argv[1]) == "serve")
      return FakeModel(argc, argv);
    Check(argc == 1 && prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0,
          "test setup failed");
    std::cout << std::unitbuf;
    Ledger();
    auto root =
        fs::canonical("/proc/self/exe").parent_path() / SystemId("uuid");
    fs::create_directory(root);
    Fixture(root / "lifecycle").Exercise();
    Fixture(root / "device").DeviceFault();
    Fixture(root / "running").RunningFault();
    while (waitpid(-1, nullptr, WNOHANG) > 0) {
    }
    bool empty = false;
    Check(NoChildren(&empty).ok() && empty, "leaked child");
    fs::remove_all(root);
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << "\n";
    return 1;
  }
}
