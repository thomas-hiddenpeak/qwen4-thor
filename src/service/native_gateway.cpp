#include "native_gateway.h"

#include <fcntl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <cstdlib>
#include <cstring>

namespace q4t::service::ingress {
namespace {
using native::Check;
using native::Integer;
using native::Text;
using wire::Object;
using wire::String;
using wire::Unsigned;
std::string Required(const char* name) {
  const char* value = getenv(name);
  Check(value && *value, "missing ingress environment");
  return value;
}

void Peer(int fd, const ProcessIdentity& guardian) {
  ucred peer{};
  socklen_t length = sizeof(peer);
  ProcessRecord process;
  Check(getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) == 0 &&
            length == sizeof(peer) && peer.uid == geteuid() &&
            peer.pid == getppid() && peer.pid == guardian.pid &&
            ReadProcess(peer.pid, &process).ok() &&
            process.identity == guardian,
        "unexpected ingress parent");
}
}  // namespace

ManagedGateway::ManagedGateway(const std::string& directory)
    : settings_(native::Load(directory)),
      guardian_{pid_t(native::Number(Required("Q4T_GUARDIAN_PID"), INT32_MAX)),
                native::Number(Required("Q4T_GUARDIAN_START"), INT64_MAX)},
      generation_(
          native::Number(Required("Q4T_GATEWAY_GENERATION"), INT64_MAX)),
      fd_(native::Number(Required("Q4T_CONTROL_FD"), 1000000)) {
  Peer(fd_, guardian_);
  Check(fd_ >= 3 && fcntl(fd_, F_SETFD, FD_CLOEXEC) == 0 && generation_ &&
            Required("Q4T_SERVICE_ID") == settings_.id &&
            native::Hash("/proc/" + std::to_string(guardian_.pid) + "/exe") ==
                settings_.guardian_hash,
        "unknown ingress supervisor");
  input_ = native::LoadIngress(settings_, guardian_, generation_);
  Check(native::Hash("/proc/self/exe") == input_.binary_sha256,
        "unexpected ingress program");
  input_.config.managed = this;
}

void ManagedGateway::Event(const char* name, uint64_t generation) {
  auto frame = Object({{"version", Unsigned(1)},
                       {"service_id", String(settings_.id)},
                       {"generation", Unsigned(generation_)},
                       {"sequence", Unsigned(++sequence_)},
                       {"event", String(name)}});
  if (generation)
    frame.object.emplace_back("model_generation", Unsigned(generation));
  native::Send(fd_, frame);
}

void ManagedGateway::Ready() { Event("ready"); }

io::Json ManagedGateway::Snapshot() const {
  const auto name = "q4t-" + std::to_string(geteuid()) + "-" + settings_.id;
  sockaddr_un addr{};
  addr.sun_family = AF_UNIX;
  Check(name.size() < sizeof(addr.sun_path), "invalid control address");
  std::memcpy(addr.sun_path + 1, name.data(), name.size());
  OwnedFd fd(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  Check(fd.Get() >= 0 &&
            connect(fd.Get(), reinterpret_cast<sockaddr*>(&addr),
                    offsetof(sockaddr_un, sun_path) + 1 + name.size()) == 0,
        "control unavailable");
  Peer(fd.Get(), guardian_);
  native::Send(fd.Get(), Object({{"version", Unsigned(1)},
                                 {"service_id", String(settings_.id)},
                                 {"op", String("binding")}}));
  auto state = native::Receive(fd.Get(), 400);
  Check(Integer(state, "version") == 1 &&
            Text(state, "service_id") == settings_.id &&
            Integer(state, "guardian_pid") == uint64_t(guardian_.pid) &&
            Integer(state, "guardian_start_ticks") == guardian_.start_ticks &&
            Integer(state, "gateway_generation") == generation_ &&
            Integer(state, "gateway_pid") == uint64_t(getpid()) &&
            state.GetBool("gateway_ready"),
        "wrong ingress owner");
  return state;
}

uint64_t ManagedGateway::Verify(const io::Json& state) const {
  Check(state.GetBool("model_ready") &&
            !state.GetBool("stop_requested", true) &&
            state.GetBool("model_admission_open") && state.Has("binding"),
        "model not ready");
  const auto& binding = *state.Find("binding");
  const auto generation = Integer(state, "model_generation");
  const auto token = Text(binding, "gateway_token");
  Check(generation && Integer(binding, "port") == settings_.port &&
            Integer(binding, "operations_port") == settings_.operations &&
            Text(binding, "client_policy_sha256") == settings_.policy_sha256 &&
            Text(binding, "binary_sha256") == settings_.engine_hash &&
            Text(binding, "protocol_sha256") ==
                Text(state, "model_protocol_sha256") &&
            (settings_.capacity.IsNull()
                 ? !binding.Has("capacity_sha256")
                 : Text(binding, "capacity_sha256") ==
                       native::Digest(native::Encode(settings_.capacity))) &&
            token.size() == 64,
        "model binding changed");
  const auto pid = Integer(state, "model_pid");
  ProcessRecord process;
  Check(
      pid >= 2 && pid <= INT32_MAX && ReadProcess(pid, &process).ok() &&
          process.identity.start_ticks == Integer(state, "model_start_ticks") &&
          native::Listener(pid, settings_.port) &&
          native::Listener(pid, settings_.operations),
      "model owner lost");
  return generation;
}

void ManagedGateway::Step(bool credentials_valid) {
  const auto now = Clock::now();
  if (now < next_) return;
  next_ = now + std::chrono::milliseconds(250);
  Event("heartbeat");
  uint64_t bind = 0;
  try {
    if (credentials_valid) {
      const auto state = Snapshot();
      const auto generation = Verify(state);
      if (verified_generation_ != generation) {
        Check(native::Hash("/proc/" +
                           std::to_string(Integer(state, "model_pid")) +
                           "/exe") == settings_.engine_hash,
              "unexpected model executable");
        verified_generation_ = generation;
      }
      if (Integer(state, "gateway_bound_model") == generation) return;
      bind = generation;
    }
  } catch (const std::exception&) {
    // A failed observation closes admission. Only the gateway is affected.
  }
  Event(bind ? "bound" : "unbound", bind);
}

Decision ManagedGateway::Admit(std::string_view client, bool control) const {
  try {
    const auto& config = input_.config;
    // The access snapshot checks added slots against the limits journal.
    // The engine still enforces its own published slot table.
    if (!settings_.managed_limits &&
        std::none_of(config.clients.begin(), config.clients.end(),
                     [&](const auto& entry) { return entry.id == client; }))
      return {};
    const auto state = Snapshot();
    if (!state.GetBool("business_ready")) {
      if (state.GetBool("stop_requested")) return {0, {}, "service_stopping"};
      if (state.GetString("state") == "QUARANTINED")
        return {0, {}, "service_quarantined"};
      if (Integer(state, "quota_wait_ms")) return {0, {}, "service_quota_wait"};
      return {0, {}, "service_recovering"};
    }
    const auto generation = Verify(state);
    if (Integer(state, "gateway_bound_model") != generation) return {};
    return {control ? config.operations : config.backend,
            Text(*state.Find("binding"), "gateway_token"),
            {},
            generation};
  } catch (const std::exception&) {
    return {};
  }
}
}  // namespace q4t::service::ingress
