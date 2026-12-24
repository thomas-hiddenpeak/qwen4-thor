// Single-threaded CPU controller. Model children run the actual admission
// and admin server with no listeners other than the private Unix socket.
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <atomic>
#include <cerrno>
#include <filesystem>
#include <iostream>
#include <memory>
#include <mutex>
#include <utility>

#include "native_managed_admission.h"
#include "native_recovery.h"
#include "native_usage_handoff.h"
#include "q4t/server/client_policy_admin.h"
#include "q4t/server/sequence_admission.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using namespace q4t::server;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kService = "abcdef12-4567-4890-abcd-0123456789ab";
std::string intercept;
int intercepted = 0;

int Backend(int fd, ProcessIdentity parent, const Json& input) {
  if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent.pid ||
      close_range(0, fd - 1, 0) || close_range(fd + 1, ~0u, 0))
    return 2;
  const auto set = [](const char* name, const std::string& value) {
    Check(setenv(name, value.c_str(), 1) == 0, "environment");
  };
  set("Q4T_POLICY_PARENT_PID", std::to_string(parent.pid));
  set("Q4T_POLICY_PARENT_START", std::to_string(parent.start_ticks));
  set("Q4T_SERVICE_ID", Text(input, "service"));
  set("Q4T_MODEL_GENERATION", std::to_string(Integer(input, "generation")));
  GatewayClientPolicy policy;
  ClientAdmission admission;
  Check(ParseGatewayClientPolicy(
            profiles::Canonical(Member(input, "policy")) + '\n', &policy)
                .ok() &&
            admission.Configure(policy).ok(),
        "policy");
  SequenceAdmissionQueue queue;
  if (policy.fair_queue) queue.ConfigureClients(policy.clients.size());
  std::mutex mutex;
  std::atomic<unsigned> publications{0};
  ClientPolicyStartup startup;
  auto admin = StartClientPolicyAdmin(
      admission, 256, 256,
      [&](GatewayClientPolicy candidate, uint64_t expected) {
        ++publications;
        return PublishClientPolicy(admission, queue, mutex,
                                   std::move(candidate), expected, 256, 256);
      },
      startup);
  Check(admin && startup.restore_required, "admin");
  Send(fd, Boolean(true));
  std::unique_ptr<ClientRateLease> lease;
  while (true) {
    auto command = Receive(fd, 30000);
    auto op = Text(command, "op");
    if (op == "exit") return 0;
    bool ok = true;
    const auto domain = command.GetBool("batch") ? ClientRateDomain::kBatch
                                                 : ClientRateDomain::kOnline;
    if (op == "reserve" && !lease) {
      auto pending = std::make_unique<ClientRateLease>(domain);
      const auto identity =
          admission.Authenticate(Text(command, "client"), policy.gateway_token);
      ok = pending->Reserve(admission, identity, 3, 5) ==
           ClientRateResult::kAllowed;
      if (ok) {
        pending->Start();
        lease = std::move(pending);
      }
    } else if (op == "settle" && lease) {
      lease->Completion(2);
      lease.reset();
    } else if (op == "remove_admin") {
      admin.reset();
    } else if (op != "status") {
      ok = false;
    }
    const auto current = admission.RateUsage(0, ClientClock::now(), domain);
    Send(fd, Object({{"ok", Boolean(ok)},
                     {"jobs", Boolean(startup.CanRecoverJobs(admission))},
                     {"frozen", Boolean(admission.RatesFrozen())},
                     {"receipt", String(admission.RateRestoreReceipt())},
                     {"revision", Unsigned(admission.Snapshot()->revision)},
                     {"publications", Unsigned(publications.load())},
                     {"requests", Unsigned(current.requests)},
                     {"tokens", Unsigned(current.tokens)}}));
  }
}

class Children {
 public:
  void Start(const Json& input) {
    int pair[2];
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok() &&
              socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
          "socket");
    OwnedFd parent(pair[0]), peer(pair[1]);
    auto pid = fork();
    if (pid == 0) {
      try {
        _exit(Backend(peer.Get(), self.identity, input));
      } catch (...) {
        _exit(3);
      }
    }
    Check(pid > 0, "fork");
    channels_.push_back(std::move(parent));
    pids_.push_back(pid);
    peer.Reset();
    Check(Receive(channels_.back().Get(), 3000).boolean, "backend failed");
  }
  ProcessIdentity Owner(size_t i) const {
    ProcessRecord row;
    Check(ReadProcess(pids_.at(i), &row).ok() && row.parent == getpid(),
          "child");
    return row.identity;
  }
  Json Request(size_t i, const Json& request) {
    const auto fd = channels_.at(i).Get();
    Send(fd, request);
    if (Text(request, "op") != "exit") return Receive(fd, 3000);
    int status = 0;
    Check(waitpid(pids_.at(i), &status, 0) == pids_.at(i) && status == 0,
          "wait");
    pids_.at(i) = -1;
    channels_.at(i).Reset();
    return Boolean(true);
  }
  void Close() {
    for (size_t i = 0; i < pids_.size(); ++i)
      if (pids_[i] > 0) Request(i, Object({{"op", String("exit")}}));
  }

 private:
  std::vector<OwnedFd> channels_;
  std::vector<pid_t> pids_;
};

class Fixture {
 public:
  Json Call(const Json& input) {
    const auto op = Text(input, "op");
    if (op == "start") {
      children_.Start(input);
      return Boolean(true);
    }
    if (op == "model")
      return children_.Request(Integer(input, "index"),
                               Member(input, "request"));
    if (op == "attach") {
      auto owner = children_.Owner(Integer(input, "index"));
      if (input.GetBool("wrong_birth")) ++owner.start_ticks;
      const auto now = Now() + offset_;
      if (input.Has("bootstrap")) {
        limits_.Attach(
            Integer(input, "generation"), owner,
            profiles::Canonical(Member(input, "bootstrap")) + '\n',
            now + Integer(input, "delay"), now,
            {input.Has("alignment") ? Member(input, "alignment") : Json{},
             input.Has("legacy") ? Member(input, "legacy") : Json{}});
        managed_ = true;
      } else {
        handoff_.Attach(Integer(input, "generation"), owner,
                        now + Integer(input, "delay"), now);
      }
      return Boolean(true);
    }
    if (op == "fault") {
      intercept = Text(input, "mode");
      intercepted = 0;
      return Boolean(true);
    }
    if (managed_) return Advance(limits_, op, input);
    return Advance(handoff_, op, input);
  }
  template <class Session>
  Json Advance(Session& session, const std::string& op, const Json& input) {
    if (op == "detach") return Boolean(session.Detach());
    if (op == "freeze") return Boolean(session.Freeze());
    Check(op == "step", "bad command");
    if (input.Has("advance")) offset_ += Integer(input, "advance");
    session.Step(Now() + offset_, !input.GetBool("parked"));
    return Object({{"current", Boolean(limits_.Current())},
                   {"ready", Boolean(session.Ready())},
                   {"exact", Boolean(session.Exact())},
                   {"sealed", Boolean(session.Sealed())},
                   {"intercepted", Unsigned(intercepted)}});
  }
  void Close() {
    for (int i = 0; i < 1000 && !handoff_.Detach(); ++i) usleep(1000);
    Check(handoff_.Detach(), "worker");
    for (int i = 0; i < 1000 && !limits_.Detach(); ++i) usleep(1000);
    Check(limits_.Detach(), "limits worker");
    children_.Close();
    bool empty = false;
    Check(NoChildren(&empty).ok() && empty, "unreaped test child");
  }

 private:
  Children children_;
  const std::string path_ =
      (std::filesystem::current_path() / "fixture").string();
  OwnedFd root_ = recovery::StateRoot(path_);
  managed_usage::Handoff handoff_{path_, kService, root_.Get()};
  managed_limits::Admission limits_{path_, kService, root_.Get()};
  bool managed_ = false;
  uint64_t offset_ = 0;
};
}  // namespace

// Intercept the controller's first completed reply only. The child runs
// the regular administrator, including its real accounting side effects.
extern "C" ssize_t __real_recvmsg(int, msghdr*, int);
extern "C" ssize_t __wrap_recvmsg(int fd, msghdr* message, int flags) {
  const auto n = __real_recvmsg(fd, message, flags);
  if (n <= 0 || intercept.empty()) return n;
  if (intercept == "policy-lost" || intercept == "policy-hash") {
    const auto bytes = static_cast<char*>(message->msg_iov[0].iov_base);
    const std::string_view raw(bytes, n);
    if (raw.find("\"status\":") == raw.npos ||
        raw.find("\"revision\":1,") == raw.npos)
      return n;
    if (intercept == "policy-lost")
      intercept = "lost";
    else {
      constexpr std::string_view field = "\"content_sha256\":\"";
      const auto at = raw.find(field);
      if (at == raw.npos || at + field.size() >= raw.size()) return n;
      auto& digit = bytes[at + field.size()];
      digit = digit == 'b' ? 'c' : 'b';
    }
  }
  ++intercepted;
  auto fault = std::exchange(intercept, {});
  if (fault == "lost" || fault == "silent") {
    // Withhold an accepted packet. The administrator leaves its connection
    // after replying, so simulate continued silence until the fd is closed.
    errno = fault == "silent" ? EAGAIN : ECONNRESET;
    return -1;
  }
  if (fault == "truncated") message->msg_flags |= MSG_CTRUNC;
  if (fault == "digest") {
    auto bytes = static_cast<char*>(message->msg_iov[0].iov_base);
    constexpr std::string_view field = "\"receipt_sha256\":\"";
    const auto at = std::string_view(bytes, n).find(field);
    if (at != field.npos && at + field.size() < size_t(n)) {
      char& first = bytes[at + field.size()];
      first = first == 'a' ? 'b' : 'a';
    }
  }
  return n;
}

int main() {
  Fixture fixture;
  for (std::string line; std::getline(std::cin, line);) {
    try {
      Json input;
      Check(w::Parse(line, &input).ok(), "bad input");
      const auto result = Encode(fixture.Call(input));
      std::cout << result << std::endl;
    } catch (...) {
      std::cout << "null" << std::endl;
    }
  }
  fixture.Close();
}
