// CPU fixture. Only the backend decision is synthetic. The production HTTP
// gateway runs as a real, disposable child of this single-threaded parent.
#include <poll.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <filesystem>
#include <iostream>
#include <memory>
#include <string_view>

#include "native_managed_gateway.h"
#include "native_recovery.h"
#include "native_usage.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::Unsigned;
constexpr auto kService = "abcdef12-4567-4890-abcd-0123456789ab";
bool lose = false, truncate_frame = false, hold = false, stale = false;
uint64_t dropped = 0, truncated = 0, held = 0, delayed = 0;
uint64_t stale_until = 0;
int retained_fd = -1;
std::string previous;

class Fixture {
 public:
  explicit Fixture(std::string executable)
      : executable_(std::move(executable)) {}
  ~Fixture() {
    if (pidfd_.Get() >= 0) SignalProcess(pidfd_.Get(), SIGKILL);
  }

  void Start() {
    const auto parent = getpid();
    pid_ = fork();
    if (pid_ == 0) {
      if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent ||
          close_range(3, ~0u, 0))
        _exit(125);
      execl(executable_.c_str(), executable_.c_str(), "--config",
            "ingress.json", nullptr);
      _exit(126);
    }
    ProcessRecord owner;
    Check(pid_ > 1 && ReadProcess(pid_, &owner).ok(), "child identity");
    pidfd_ = PinChild(owner.identity);
    gateway_->Attach(owner.identity);
  }

  void Stop() {
    if (pidfd_.Get() < 0) return;
    Check(SignalProcess(pidfd_.Get(), SIGTERM).ok(), "stop test ingress");
    int status = 0;
    Check(waitpid(pid_, &status, 0) == pid_ && status == 0, "exit");
    Check(!gateway_->Installed(), "dead gateway remained usable");
    pidfd_.Reset();
    pid_ = -1;
    for (int i = 0; i < 2000 && !gateway_->Detach(); ++i) usleep(1000);
    bool empty = false;
    Check(gateway_->Detach() && NoChildren(&empty).ok() && empty,
          "pending test children");
  }

  Json Call(const Json& input) {
    const auto op = Text(input, "op");
    if (op == "init") {
      data_ = Integer(input, "backend");
      control_ = Integer(input, "operations");
      gateway_ = std::make_unique<managed_access::Gateway>(
          path_, kService, root_.Get(), Text(input, "address"),
          managed_access::Parse(Member(input, "bootstrap")));
      Start();
    } else if (op == "restart") {
      Stop();
      Start();
    } else if (op == "lose") {
      lose = true;
    } else if (op == "hold") {
      hold = input.GetBool("active");
    } else if (op == "stale") {
      stale = true;
      stale_until = input.GetBool("across") ? 1 : 0;
    } else if (op == "truncate") {
      truncate_frame = true;
    } else if (op == "grant") {
      allow_ = input.GetBool("business");
      extra_ = input.GetBool("extra");
    } else if (op == "park") {
      parked_ = input.GetBool("parked");
    } else {
      Check(op == "status", "command");
    }
    return Object({{"pid", Unsigned(pid_)},
                   {"current", Boolean(gateway_->Current())},
                   {"installed", Boolean(gateway_->Installed())},
                   {"dropped", Unsigned(dropped)},
                   {"held", Unsigned(held)},
                   {"delayed", Unsigned(delayed)},
                   {"truncated", Unsigned(truncated)},
                   {"decisions", Unsigned(decisions_)}});
  }

  void Step() {
    if (!gateway_) return;
    gateway_->Step(
        Now(),
        [this](const std::string& id, bool control) {
          ++decisions_;
          if (!allow_ ||
              (id != "alpha" && id != "beta" && !(extra_ && id == "gamma")))
            return ingress::Decision{};
          return ingress::Decision{control ? control_ : data_,
                                   std::string(64, 'e'), ""};
        },
        !parked_);
  }

 private:
  std::string executable_;
  std::string path_ = (std::filesystem::current_path() / "state").string();
  OwnedFd root_ = recovery::StateRoot(path_), pidfd_;
  std::unique_ptr<managed_access::Gateway> gateway_;
  int data_ = 0, control_ = 0;
  pid_t pid_ = -1;
  bool allow_ = true, extra_ = false, parked_ = true;
  uint64_t decisions_ = 0;
};
}  // namespace

extern "C" ssize_t __real_recvmsg(int, msghdr*, int);
extern "C" ssize_t __wrap_recvmsg(int fd, msghdr* msg, int flags) {
  if (fd == retained_fd && msg->msg_iovlen == 1 &&
      msg->msg_iov[0].iov_len == 4096) {
    if (q4t::service::native::Now() < stale_until + 100'000'000) {
      errno = EAGAIN;
      return -1;
    }
    retained_fd = -1;
    ++delayed;
    return previous.copy(static_cast<char*>(msg->msg_iov[0].iov_base),
                         previous.size());
  }
  const auto n = __real_recvmsg(fd, msg, flags);
  if (n <= 0 || msg->msg_iovlen != 1 || size_t(n) > msg->msg_iov[0].iov_len)
    return n;
  if (truncate_frame && msg->msg_iov[0].iov_len == 16384) {
    truncate_frame = false;
    ++truncated;
    msg->msg_flags |= MSG_TRUNC;
  }
  auto raw = std::string_view(static_cast<char*>(msg->msg_iov[0].iov_base), n);
  if (msg->msg_iov[0].iov_len == 4096 &&
      raw.find("\"configured\":true") != raw.npos) {
    if (raw.find("\"revision\":0,") != raw.npos) previous = raw;
    if (hold) {
      ++held;
      errno = ECONNRESET;
      return -1;
    }
    if (stale && !previous.empty()) {
      const auto t = q4t::service::native::Now();
      if (stale_until == 1) stale_until = t + 3'000'000'000;
      if (stale_until && t + 900'000'000 >= stale_until) {
        // Hold the last pre-deadline observation until after the boundary.
        stale = false;
        retained_fd = fd;
        errno = EAGAIN;
        return -1;
      }
      if (!stale_until) {
        stale = false;
        ++delayed;
      }
      return previous.copy(static_cast<char*>(msg->msg_iov[0].iov_base),
                           previous.size());
    }
  }
  if (lose && raw.find("\"configured\":true") != raw.npos &&
      raw.find("\"revision\":1,") != raw.npos) {
    ++dropped;
    lose = false;
    errno = ECONNRESET;
    return -1;
  }
  return n;
}

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  try {
    Fixture test(argv[1]);
    while (true) {
      pollfd p{STDIN_FILENO, POLLIN, 0};
      const int ready = poll(&p, 1, 4);
      if (ready < 0 && errno == EINTR) continue;
      if (ready < 0) return 3;
      if (ready) {
        std::string line;
        if (!std::getline(std::cin, line)) break;
        Json input;
        Check(w::Parse(line, &input).ok(), "bad command");
        std::cout << Encode(test.Call(input)) << std::endl;
      }
      test.Step();
    }
    test.Stop();
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
