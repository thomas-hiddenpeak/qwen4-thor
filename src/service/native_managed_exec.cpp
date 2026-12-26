#include "native_managed_session.h"

#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>

#include <filesystem>

#include "native_access.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Member;
using profiles::Sha;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "invalid managed model permit";

std::string Image(int fd) { return "/proc/self/fd/" + std::to_string(fd); }

void CheckImage(int fd, const std::string& hash) {
  struct stat st {};
  Check(fd >= 3 && !fstat(fd, &st) && S_ISREG(st.st_mode) &&
            (st.st_mode & 0111) && !(st.st_mode & 0022) &&
            Hash(Image(fd)) == hash,
        kBad);
}

void CheckPolicy(const std::vector<std::string>& args,
                 const std::string& hash) {
  Check(args.size() >= 4 && args.size() <= 256 && args[1] == "serve", kBad);
  size_t size = 0, found = 0;
  for (size_t i = 0; i < args.size(); ++i) {
    const auto& arg = args[i];
    size += arg.size() + 1;
    Check(arg.size() <= 4096 && !arg.contains('\0') && size <= 65536, kBad);
    if (arg != "--client-policy-file") continue;
    server::GatewayClientPolicy policy;
    Check(!found++ && i + 1 < args.size() &&
              server::LoadGatewayClientPolicy(args[i + 1], &policy).ok() &&
              policy.sha256 == hash && policy.version >= 3 && !policy.revision,
          kBad);
  }
  Check(found == 1, kBad);
}

void Lease(int fd, const std::string& path) {
  Check(CheckInheritedLease(fd, path).ok() && RecoveryClear(path), kBad);
}
}  // namespace

OwnedFd SpawnBarrier(const Launch& request, const gateway::Plan& plan,
                  const std::string& ticket, uint64_t controller,
                  uint64_t generation, int lease, const std::string& path,
                  const std::function<void(ProcessIdentity)>& register_owner,
                  ChildProcess* child) {
  const auto& args = request.args;
  const auto hash = Digest(request.policy);
  CheckPolicy(args, hash);
  OwnedFd engine(
      open(args[0].c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
  CheckImage(engine.Get(), plan.engine);
  ProcessRecord self;
  int pair[2];
  Check(ReadProcess(getpid(), &self).ok() &&
            socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
        kBad);
  OwnedFd authority(pair[0]), worker(pair[1]);
  Json list;
  list.type = Json::Type::kArray;
  for (const auto& arg : args) list.array.push_back(String(arg));
  const auto permit = Object({{"version", Unsigned(1)},
                              {"service", String(plan.service)},
                              {"state", String(plan.state)},
                              {"ticket", String(ticket)},
                              {"controller", Unsigned(controller)},
                              {"generation", Unsigned(generation)},
                              {"lease", String(path)},
                              {"policy_sha256", String(hash)},
                              {"engine_sha256", String(plan.engine)},
                              {"args", std::move(list)}});
  const auto fingerprint = Digest(Encode(permit));
  Lease(lease, path);
  Check(SpawnProcess({"/proc/self/exe", "--managed-exec",
                      std::to_string(worker.Get()), std::to_string(lease),
                      std::to_string(engine.Get()), std::to_string(getpid()),
                      std::to_string(self.identity.start_ticks), fingerprint},
                     {}, {worker.Get(), lease, engine.Get()}, child)
            .ok(),
        kBad);
  worker.Reset();
  // The only sender for this packet is the registering controller.
  // Any exception closes its end and the child exits before exec.
  register_owner(child->identity);
  Lease(lease, path);
  Send(authority.Get(), permit);
  // The sole permit is consumed before exec. Disable the authorization
  // direction permanently. Only observations can return on this socket.
  if (shutdown(authority.Get(), SHUT_WR)) return {};
  return authority;
}

int ExecModel(int argc, char** argv) {
  Check(argc == 8, kBad);
  const int channel = Number(argv[2], 1'000'000);
  const int lease = Number(argv[3], 1'000'000);
  const int engine = Number(argv[4], 1'000'000);
  const ProcessIdentity parent{pid_t(Number(argv[5], INT32_MAX)),
                               Number(argv[6], INT64_MAX)};
  int type = 0;
  socklen_t size = sizeof(type);
  Check(channel >= 3 && lease >= 3 && engine >= 3 && channel != lease &&
            channel != engine && lease != engine && AccessHash(argv[7]) &&
            !getsockopt(channel, SOL_SOCKET, SO_TYPE, &type, &size) &&
            type == SOCK_SEQPACKET,
        kBad);
  CheckPeer(channel, parent);
  const auto permit = Receive(channel, 9000);
  Check(Digest(Encode(permit)) == argv[7] &&
            w::HasKeys(permit, {"version", "service", "state", "ticket",
                                "controller", "generation", "lease",
                                "policy_sha256", "engine_sha256", "args"}) &&
            Integer(permit, "version") == 1 &&
            AccessUuid(Text(permit, "ticket")) &&
            AccessUuid(Text(permit, "service")) &&
            Integer(permit, "generation") && Integer(permit, "controller"),
        kBad);
  const auto& list = Member(permit, "args");
  Check(list.IsArray(), kBad);
  std::vector<std::string> args;
  for (const auto& arg : list.array) {
    Check(arg.IsString(), kBad);
    args.push_back(arg.str);
  }
  const auto state = Text(permit, "state");
  const auto id = Text(permit, "service");
  std::vector<std::string> env{
      "PATH=/nonexistent",
      "HOME=" + state,
      "LANG=C.UTF-8",
      "Q4T_MANAGED_STARTUP_STATUS=1",
      "Q4T_SERVICE_ID=" + id,
      "Q4T_MODEL_GENERATION=" + std::to_string(Integer(permit, "generation")),
      "Q4T_CONTROLLER_GENERATION=" +
          std::to_string(Integer(permit, "controller")),
      "Q4T_POLICY_PARENT_PID=" + std::to_string(parent.pid),
      "Q4T_POLICY_PARENT_START=" + std::to_string(parent.start_ticks),
      "Q4T_MANAGED_CLIENT_TICKET_KEY_FILE=" + state + "/chatkit-signing-" + id +
          ".key"};
  const bool observe = shutdown(channel, SHUT_RD) == 0 &&
                       fcntl(channel, F_SETFD, 0) == 0;
  if (observe) {
    env.push_back("Q4T_PROGRESS_FD=" + std::to_string(channel));
    env.push_back("Q4T_PROGRESS_PARENT_START=" + std::to_string(parent.start_ticks));
  }
  std::vector<char*> cmd, values;
  for (auto& arg : args) cmd.push_back(arg.data());
  cmd.push_back(nullptr);
  for (auto& value : env) values.push_back(value.data());
  values.push_back(nullptr);
  CheckImage(engine, Sha(permit, "engine_sha256"));
  CheckPolicy(args, Sha(permit, "policy_sha256"));
  Check((observe || !fcntl(channel, F_SETFD, FD_CLOEXEC)) &&
            !fcntl(engine, F_SETFD, FD_CLOEXEC),
        kBad);
  CheckPeer(channel, parent);
  Lease(lease, Text(permit, "lease"));
  execveat(engine, "", cmd.data(), values.data(), AT_EMPTY_PATH);
  return 1;
}
}  // namespace q4t::service::native::managed
