// Use the real managed journals and Linux processes. The private test root
// cannot select an external executable, read models or acquire a GPU lease.
#include "native_access.h"
#include "native_custody.h"
#include "native_deployment.h"
#include "native_recovery.h"

#include <fcntl.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <cstdarg>
#include <filesystem>
#include <iostream>

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kId = "00000000-0000-0000-0000-000000000001";
unsigned outer_writes = 0, core_writes = 0;
unsigned fail_outer = 0, fail_core = 0;
bool fail_pin = false, fail_fork = false, crash_before_rename = false;
unsigned denied = 0;
std::string unreadable;
std::string Directory() {
  return (std::filesystem::current_path() / "fixture").string();
}
Json Descriptor() {
  return Object({{"version", Unsigned(1)},
                 {"service_id", String(kId)},
                 {"package", String(Directory() + "/package")},
                 {"manifest_sha256", String(std::string(64, 'c'))}});
}

void ExerciseCore(bool permanent) {
  recovery::Writer writer(Directory(), kId);
  const auto boot = SystemId("boot_id");
  auto submit = [&](const std::string& op, const Json& args) {
    return writer.Transact(
        Object({{"id", String(SystemId("uuid"))},
                {"operation", String(op)},
                {"args", args},
                {"expected_revision",
                 Member(writer.ManagedSnapshot(), "revision")}}),
        {boot, Now()});
  };
  auto truth = Boolean(true);
  const auto proof = Object({{"cleanup_complete", truth},
                             {"resources_safe", truth},
                             {"identity_valid", truth},
                             {"lease_continuous", truth},
                             {"device_usable", truth}});
  for (auto role : {"controller", "model", "gateway"}) {
    const auto reply =
        submit("authorize", Object({{"role", String(role)}, {"proof", proof}}));
    auto result = Member(reply, "result");
    Check(result.GetBool("allowed"), "fixture grant");
    if (std::string_view(role) == "gateway") continue;
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok(), "root info");
    auto owner = Object({{"pid", Unsigned(getpid())},
                         {"start_ticks", Unsigned(self.identity.start_ticks)},
                         {"boot_id", String(boot)}});
    submit("spawned",
           Object({{"role", String(role)},
                   {"owner", owner},
                   {"ticket", Member(Member(result, "grant"), "ticket")}}));
  }
  if (permanent) {
    submit("fault",
           Object({{"generation",
                    Member(Member(writer.Snapshot(), "generations"), "model")},
                   {"fingerprint", String(std::string(64, 'c'))},
                   {"unknown", Boolean(false)}}));
    submit("quarantine", Object({{"reason", String("device_failure")}}));
    submit("desired", Object({{"state", String("STOPPED")}}));
  }
}

void Orphan(int fd, bool short_lived) {
  const auto middle = fork();
  Check(middle >= 0, "fork");
  if (middle > 0) return;
  if (setsid() < 0) _exit(7);
  const auto leaf = fork();
  if (leaf < 0) _exit(8);
  if (leaf > 0) _exit(0);
  if (setsid() < 0 || signal(SIGTERM, SIG_IGN) == SIG_ERR) _exit(9);
  Send(fd, Object({{"orphan", Unsigned(getpid())}}));
  usleep(short_lived ? 400'000 : 7'000'000);
  _exit(0);
}

int Root(char** argv) {
  alarm(10);
  const int instance = Number(argv[2], INT32_MAX);
  const int fd = Number(argv[3], INT32_MAX);
  ProcessRecord parent;
  Check(ReadProcess(getppid(), &parent).ok(), "missing test owner");
  CheckPeer(fd, parent.identity);
  Check(CheckInheritedLease(instance, Directory() + "/guardian.lock").ok(),
        "missing continuous instance");
  Json input;
  try {
    input = Receive(fd, 5000);
  } catch (const std::exception&) {
    return 18;
  }
  const auto mode = Text(input, "mode");
  ExerciseCore(mode == "protected");
  if (mode == "orphan" || mode == "timeout")
    Orphan(fd, mode == "timeout");
  else
    Send(fd, Object({{"root", Unsigned(getpid())}}));
  for (;;) {
    const auto operation = Text(Receive(fd, 5000), "op");
    if (operation == "done") return 17;
    Check(operation == "ping", "unexpected control");
    Send(fd, Boolean(true));
  }
}

Json Evaluate(std::unique_ptr<outer::Tree>& tree, const Json& input) {
  const auto op = Text(input, "op");
  if (op == "deployment") {
    auto dir = recovery::StateRoot(Directory());
    deployment::View read(Directory(), dir.Get(), kId, Directory() + "/package",
                          Text(input, "manifest"),
                          deployment::Mode::kPublished);
    if (input.GetBool("hold")) {
      std::cout << "true" << std::endl;
      std::string command;
      Check(bool(std::getline(std::cin, command)), "interrupted view");
    }
    return read.Verify();
  }
  if (op == "start" || op == "existing" || op == "acquire") {
    if (op == "existing") {
      const auto child = fork();
      Check(child >= 0, "fork contender");
      if (!child) {
        alarm(5);
        pause();
        _exit(7);
      }
      bool refused = false;
      try {
        outer::Tree conflict(Directory(), Descriptor());
      } catch (...) {
        refused = true;
      }
      int status = 0;
      Check(kill(child, SIGTERM) == 0 && waitpid(child, &status, 0) == child &&
                WIFSIGNALED(status) && WTERMSIG(status) == SIGTERM,
            "contender harmed");
      return Boolean(refused);
    }
    if (!tree)
      tree = std::make_unique<outer::Tree>(
          Directory(),
          input.Has("registered") ? Member(input, "registered") : Descriptor(),
          !input.Has("registered")   ? deployment::Mode::kOriginal
          : input.GetBool("private") ? deployment::Mode::kDeploymentOnly
                                     : deployment::Mode::kPublished);
    if (op == "acquire") return Boolean(true);
    fail_outer = input.GetInt("fail");
    fail_pin = input.GetBool("fail_pin");
    fail_fork = input.GetBool("fail_fork");
    std::string why;
    try {
      why = tree->Start(Integer(input, "revision"));
    } catch (const outer::Tree::DispatchFailed&) {
      if (!input.GetBool("capture")) throw;
      return String(tree->Identity().pid < 0 ? "no-child" : "unpinned");
    }
    if (!why.empty()) return String(why);
    if (input.GetBool("withhold")) {
      Check(!shutdown(tree->Channel(), SHUT_RDWR), "close bootstrap");
      return String(tree->Recorded() ? "pinned" : "unrecorded");
    }
    Send(tree->Channel(), input);
    return Object({{"pid", Unsigned(tree->Identity().pid)},
                   {"recorded", Boolean(tree->Recorded())},
                   {"ready", Receive(tree->Channel(), 3000)}});
  }
  Check(tree != nullptr, "missing tree");
  if (op == "hide") {
    const auto pid = input.GetBool("self_stat") ? getpid() : getppid();
    unreadable = input.GetBool("self_stat") || input.GetBool("parent")
                     ? "/proc/" + std::to_string(pid) + "/stat"
                     : "";
    return Unsigned(denied);
  }
  if (op == "release") {
    tree.reset();
    return Boolean(true);
  }
  if (op == "ping" || op == "done") {
    Send(tree->Channel(), input);
    return op == "done" ? Boolean(true) : Receive(tree->Channel(), 1000);
  }
  if (op == "stop") {
    fail_core = input.GetInt("fail");
    return Boolean(tree->RequestStop());
  }
  if (op == "rearm") {
    tree->Rearm(Integer(input, "revision"));
    return Boolean(true);
  }
  if (op == "exit") return Boolean(tree->Exited());
  if (op == "poll-retire") {
    fail_core = input.GetInt("fail");
    const auto status =
        tree->PollRetire(input.GetBool("stop"), input.GetBool("sent"));
    using Cleanup = outer::Tree::Cleanup;
    return String(status == Cleanup::kConfirmed ? "confirmed"
                  : status == Cleanup::kPending ? "pending"
                                                : "protected");
  }
  if (op == "poll-drain") {
    const auto status =
        tree->PollDrain(true, Integer(input, "term"), Integer(input, "kill"));
    using Cleanup = outer::Tree::Cleanup;
    return String(status == Cleanup::kConfirmed ? "confirmed"
                  : status == Cleanup::kPending ? "pending"
                                                : "protected");
  }
  if (op == "drain")
    return Boolean(tree->Drain(Integer(input, "term"), Integer(input, "kill")));
  if (op == "retire") {
    fail_core = input.GetInt("fail");
    return tree->Reconcile(true);
  }
  if (op == "contend") {
    outer::Tree conflict(Directory(), Descriptor());
    return Boolean(true);
  }
  if (op == "copied") {
    const auto child = fork();
    Check(child >= 0, "fork");
    if (!child) {
      try {
        tree->Reconcile(true);
        _exit(1);
      } catch (...) {
        _exit(0);
      }
    }
    int status = 0;
    Check(waitpid(child, &status, 0) == child, "child wait");
    return Boolean(status == 0);
  }
  throw std::runtime_error("unknown fixture action");
}
}  // namespace

extern "C" pid_t __real_fork();
extern "C" pid_t __wrap_fork() {
  if (fail_fork) {
    fail_fork = false;
    errno = EAGAIN;
    return -1;
  }
  const auto child = __real_fork();
  if (fail_pin && child > 0)
    unreadable = "/proc/" + std::to_string(child) + "/stat";
  return child;
}

extern "C" int __real_open(const char*, int, ...);
extern "C" int __wrap_open(const char* path, int flags, ...) {
  if (path == unreadable) {
    ++denied;
    errno = EACCES;
    return -1;
  }
  if (flags & O_CREAT || (flags & O_TMPFILE) == O_TMPFILE) {
    va_list args;
    va_start(args, flags);
    auto mode = va_arg(args, int);
    va_end(args);
    return __real_open(path, flags, mode);
  }
  return __real_open(path, flags);
}

extern "C" int __real_renameat(int, const char*, int, const char*);
extern "C" int __wrap_renameat(int from, const char* old, int to,
                               const char* name) {
  if ((std::string_view(name) == "policy.json" &&
       ++outer_writes == fail_outer) ||
      (std::string_view(name) == "ledger.json" && ++core_writes == fail_core)) {
    if (crash_before_rename) _exit(75);
    errno = EIO;
    return -1;
  }
  return __real_renameat(from, old, to, name);
}
int main(int argc, char** argv) {
  if (argc == 4 && std::string_view(argv[1]) == "--managed-root")
    return Root(argv);
  if (argc == 6 && std::string_view(argv[1]) == "--previous-boot") {
    // Disposable test publication only. Simulate loss of the writer at an
    // exact rename boundary without any hook in the production executable.
    const auto path = Directory();
    if (!path.contains("/.q4t-work/") ||
        !std::filesystem::exists(path + "/test-only"))
      return 2;
    fail_core = Number(argv[4], 3);
    fail_outer = Number(argv[5], 2);
    crash_before_rename = true;
    outer::Tree tree(path, ReadPrivate(path + "/service.json"));
    tree.Recover(Number(argv[2], INT64_MAX), Number(argv[3], INT64_MAX), false);
    return 3;
  }
  if (argc != 1) return 2;
  std::unique_ptr<outer::Tree> tree;
  for (std::string line; std::getline(std::cin, line);) {
    try {
      Json input;
      Check(w::Parse(line, &input).ok(), "invalid input");
      auto result = Evaluate(tree, input);
      std::cout << Encode(result) << std::endl;
    } catch (const std::exception& e) {
      std::cout << Encode(Object({{"error", String(e.what())}})) << std::endl;
    }
  }
}
