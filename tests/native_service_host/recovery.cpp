// The differential driver can write only a disposable, fixed-UUID fixture.
// Faults are link-time substitutions. No switches enter the Guardian.
#include "native_recovery.h"
#include "q4t/service/guardian_journal.h"

#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <filesystem>
#include <iostream>
#include <memory>
#include <stdexcept>

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kService = "32345678-1234-5678-1234-567812345678";
std::string fault;
bool published = false;

Json Worker(const std::string& path, const Json& input) {
  JournalClient client;
  uint64_t sequence = 0;
  auto tick = [&] {
    for (int i = 0; i < 3000; ++i) {
      const auto status = client.Tick(Now());
      Check(status.ok(), status.message().c_str());
      client.PollMemory();
      if (client.State() == JournalState::kReady) return;
      usleep(1000);
    }
    throw std::runtime_error("slow test worker");
  };
  Check(client
            .Start("", "", path, kService, Now(), 2'000'000'000,
                   JournalDomain::kManagedCore, true, true)
            .ok(),
        "worker start");
  tick();
  const auto state = client.Snapshot();
  recovery::Validate(state, kService);
  for (int i = 0; i < 500 && !client.MemorySampleTime(); ++i) {
    client.PollMemory();
    usleep(1000);
  }
  Check(client.MemorySampleTime() > 0, "memory sample");
  auto send = [&] {
    Check(client
              .Submit(Text(input, "operation"), Member(input, "args"), Now(),
                      &sequence)
              .ok(),
          "worker send");
  };
  Json response;
  if (input.GetBool("stall")) {
    // Stop only the child of this test. It must never apply the next command.
    Check(SignalProcess(client.WorkerPidfd(), SIGSTOP).ok(), "stall worker");
    siginfo_t info{};
    Check(waitid(P_PIDFD, client.WorkerPidfd(), &info, WSTOPPED) == 0 &&
              info.si_code == CLD_STOPPED,
          "worker state");
    send();
    const auto start = Now();
    for (int i = 0; i < 100; ++i)
      Check(client.Tick(Now()).ok() && client.State() == JournalState::kBusy,
            "worker must be busy");
    Check(Now() - start < 500'000'000 &&
              !client.Tick(Now() + 2'000'000'000).ok() &&
              client.State() == JournalState::kFrozen && !client.TakeReply(),
          "expected frozen authority");
    response = String("frozen");
  } else {
    send();
    tick();
    auto reply = client.TakeReply();
    Check(reply && reply->sequence == 1 && sequence == 1 &&
              reply->revision == Integer(state, "revision") + 1,
          "worker receipt");
    response = Object({{"snapshot", state},
                       {"revision", Unsigned(reply->revision)},
                       {"result", reply->result},
                       {"id", String(reply->transaction_id)}});
  }
  client.BeginStop(Now(), 0);
  for (int i = 0; i < 2000 && !client.CleanupConfirmed(); ++i) {
    Check(client.Tick(Now()).ok(), "stop worker");
    usleep(1000);
  }
  bool empty = false;
  Check(client.CleanupConfirmed() && NoChildren(&empty).ok() && empty,
        "child leak");
  return response;
}

Json Run(const Json& input, std::unique_ptr<recovery::Writer>& writer) {
  const auto op = Text(input, "op");
  if (op == "validate") {
    recovery::Validate(Member(input, "state"), kService);
    return Boolean(true);
  }
  if (op == "transition")
    return recovery::Transition(Member(input, "state"),
                                Member(input, "request"),
                                {Text(input, "boot"), Integer(input, "ns")});
  const auto path = (std::filesystem::current_path() / "fixture").string();
  if (op == "inspect") return recovery::Inspect(path, kService);
  if (op == "worker") return Worker(path, input);
  if (op == "open") {
    writer = std::make_unique<recovery::Writer>(path, kService);
    return writer->Snapshot();
  }
  if (op == "close") {
    writer.reset();
    return Boolean(true);
  }
  Check(op == "apply" && writer, "expected open writer");
  fault = input.GetString("fault");
  published = false;
  return writer->Transact(Member(input, "request"),
                          {Text(input, "boot"), Integer(input, "ns")});
}
}  // namespace

extern "C" {
int __real_renameat(int, const char*, int, const char*);
int __wrap_renameat(int olddir, const char* from, int newdir, const char* to) {
  if (fault == "exit") _exit(89);
  if (fault == "rename") {
    errno = EIO;
    return -1;
  }
  const int result = __real_renameat(olddir, from, newdir, to);
  published = result == 0;
  return result;
}
int __real_fsync(int);
int __wrap_fsync(int fd) {
  if (fault == "sync" && published) {
    errno = EIO;
    return -1;
  }
  return __real_fsync(fd);
}
ssize_t __real_pwrite(int, const void*, size_t, off_t);
ssize_t __wrap_pwrite(int fd, const void* data, size_t length, off_t pos) {
  if (fault == "partial" && pos) {
    errno = ENOSPC;
    return -1;
  }
  if (fault == "short" || fault == "partial")
    length = std::min(length, size_t{17});
  return __real_pwrite(fd, data, length, pos);
}
}

int main(int argc, char** argv) {
  if (argc == 7 && std::string_view(argv[1]) == "--managed-journal")
    return RunJournal(argc, argv);
  if (argc != 1) return 2;
  std::unique_ptr<recovery::Writer> writer;
  for (std::string line; std::getline(std::cin, line);) {
    try {
      Json input;
      Check(w::Parse(line, &input).ok(), "bad test input");
      const auto result = Run(input, writer);
      std::cout << Encode(Object({{"result", result}})) << std::endl;
    } catch (const std::exception& ex) {
      std::cout << Encode(Object({{"error", String(ex.what())}})) << std::endl;
    }
  }
}
