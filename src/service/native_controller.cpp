#include "native_state.h"
#include "native_ingress.h"
#include "native_resource.h"
#include "native_access.h"
#include "native_usage.h"
#include "native_limits.h"
#include "native_policy_reader.h"
#include <optional>

#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sysexits.h>
#include <unistd.h>

#include <array>
#include <charconv>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <sstream>

namespace q4t::service::native {
namespace {
namespace fs = std::filesystem;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
#ifdef Q4T_NATIVE_HOST_FIXTURE
constexpr uint64_t kLoadWindow = 2 * kSecond;
#else
constexpr uint64_t kLoadWindow = 300 * kSecond;
#endif

volatile sig_atomic_t stop_usage = 0;

class UsageStop {
 public:
  void Arm() {
    struct sigaction action {};
    action.sa_handler = [](int) { stop_usage = 1; };
    sigemptyset(&action.sa_mask);
    Check(sigaction(SIGTERM, &action, &previous_) == 0,
          "cannot arm usage shutdown");
    armed_ = true;
  }
  ~UsageStop() {
    if (armed_) sigaction(SIGTERM, &previous_, nullptr);
  }

 private:
  bool armed_ = false;
  struct sigaction previous_ {};
};

std::string Required(const char* key) {
  const auto* value = std::getenv(key);
  Check(value && *value, "missing native control environment");
  return value;
}

class Channel {
 public:
  explicit Channel(const Settings& settings) : id_(settings.id) {
    Check(id_ == Required("Q4T_SERVICE_ID"), "controller identity mismatch");
    CheckPeer(
        fd_,
        {static_cast<pid_t>(Number(Required("Q4T_GUARDIAN_PID"), INT32_MAX)),
         Number(Required("Q4T_GUARDIAN_START"), INT64_MAX)});
    Event("ready");
  }
  uint64_t Generation() const { return generation_; }
  void Event(const std::string& event, const Json& value = {}) {
    auto frame = Object({{"version", Unsigned(1)},
                         {"service_id", String(id_)},
                         {"generation", Unsigned(generation_)},
                         {"sequence", Unsigned(++sequence_)},
                         {"event", String(event)}});
    if (!value.IsNull()) frame.object.emplace_back(event, value);
    Send(fd_, frame);
  }
  void Health(const char* phase, int visibility, const char* reason) {
    Event("health",
          Object({{"phase", String(phase)},
                  {"observation",
                   String(visibility == kUnknown       ? "UNKNOWN"
                          : visibility == kDeviceFault ? "DEVICE_FAILURE"
                                                       : "AVAILABLE")},
                  {"reason", String(reason)}}));
  }
  Json Transaction(const char* operation, const Json& args) {
    Event("transaction",
          Object({{"operation", String(operation)}, {"args", args}}));
    auto reply = Receive(fd_, 9000);
    Check(Integer(reply, "version") == 1 && Text(reply, "service_id") == id_ &&
              Integer(reply, "generation") == generation_ &&
              Integer(reply, "reply_to") == sequence_ && reply.Find("result") &&
              reply.Find("result")->IsObject(),
          "invalid transaction reply");
    if (!reply.GetBool("ok")) return Json{};
    return *reply.Find("result");
  }

 private:
  const std::string id_;
  const int fd_ = Number(Required("Q4T_CONTROL_FD"), 1'000'000);
  const uint64_t generation_ =
      Number(Required("Q4T_CONTROLLER_GENERATION"), INT64_MAX);
  uint64_t sequence_ = 0;
};

// At most one outstanding worker. A hung driver call cannot stall heartbeats
// or authorize a new grant. Never spawn replacements while cleanup is unknown.
class Observer {
 public:
  int Query(int lease, const std::string& path) {
    const bool fresh = job_.pidfd.Get() < 0;
    if (fresh) {
      if (!SpawnProcess({"/proc/self/exe", "--native-observe"},
                        {"Q4T_LEASE_FD=" + std::to_string(lease),
                         "Q4T_LEASE_PATH=" + path},
                        {lease}, &job_)
               .ok())
        return kUnknown;
    }
    pollfd pfd{job_.pidfd.Get(), POLLIN, 0};
    if (poll(&pfd, 1, 1500) != 1) {
      SignalProcess(job_.pidfd.Get(), SIGKILL);
      return kUnknown;
    }
    bool done = false;
    int code = 0;
    if (!ReapProcess(job_.pidfd.Get(), &done, &code).ok() || !done)
      return kUnknown;
    job_ = ChildProcess{};
    if (code == kDeviceFault) return kDeviceFault;
    // Never turn a late result from a killed/timed-out worker into a grant.
    return fresh && (code == kIdle || code == kBusy) ? code : kUnknown;
  }

 private:
  ChildProcess job_;
};

enum class Readiness {
  kUnknown,
  kReady,
  kClosed,
  kUnhealthy,
  kCapacityMismatch,
  kApplicationMismatch,
  kModelsMismatch,
  kPolicyMismatch
};
Readiness Ready(pid_t pid, uint64_t port, const Settings* expected = nullptr,
                std::string* protocol = nullptr) {
  if (!Listener(pid, port)) return Readiness::kUnknown;
  OwnedFd fd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  if (fd.Get() < 0 || (connect(fd.Get(), reinterpret_cast<sockaddr*>(&addr),
                               sizeof(addr)) != 0 &&
                       errno != EINPROGRESS))
    return Readiness::kUnknown;
  pollfd pfd{fd.Get(), POLLOUT, 0};
  const std::string_view get = expected
                                   ? "GET /v1/config HTTP/1.1\r\nHost: "
                                     "127.0.0.1\r\nConnection: close\r\n\r\n"
                                   : "GET /readyz HTTP/1.1\r\nHost: "
                                     "127.0.0.1\r\nConnection: close\r\n\r\n";
  if (poll(&pfd, 1, 200) != 1 ||
      send(fd.Get(), get.data(), get.size(), MSG_NOSIGNAL) !=
          static_cast<ssize_t>(get.size()))
    return Readiness::kUnknown;
  pfd.events = POLLIN;
  std::string response;
  const auto deadline = Now() + 500'000'000;
  // The configuration includes the effective per-slot capacity array. Fetch
  // it once per generation, independently of regular readiness polling.
  constexpr size_t kConfigBytes = 512 * 1024;
  const size_t limit = expected ? kConfigBytes : 8192;
  while (Now() < deadline && response.size() < limit &&
         poll(&pfd, 1, 100) == 1) {
    char buf[2048];
    const auto n = recv(fd.Get(), buf, sizeof(buf), 0);
    if (n <= 0) break;
    response.append(buf, n);
    const auto split = response.find("\r\n\r\n");
    Json body;
    if (split == std::string::npos) continue;
    if (expected) {
      if (!response.starts_with("HTTP/1.1 200 ") || response.size() > limit)
        return Readiness::kUnknown;
      constexpr std::string_view length = "\r\nContent-Length: ";
      const auto at = response.find(length);
      if (at >= split) return Readiness::kUnknown;
      const auto first = at + length.size();
      const auto end = response.find("\r\n", first);
      if (end > split || response.find(length, first) < split)
        return Readiness::kUnknown;
      size_t size = 0;
      const auto parsed =
          std::from_chars(response.data() + first, response.data() + end, size);
      if (parsed.ec != std::errc{} || parsed.ptr != response.data() + end ||
          size > limit - split - 4)
        return Readiness::kUnknown;
      if (response.size() < split + 4 + size) continue;
      if (response.size() != split + 4 + size || !Listener(pid, port))
        return Readiness::kUnknown;
      io::JsonParseLimits limits;
      limits.max_depth = 24;
      limits.max_values = 32768;
      limits.max_string_bytes = kConfigBytes;
      limits.reject_duplicate_keys = true;
      if (!io::ParseJson(response.substr(split + 4), &body, true, limits).ok())
        return Readiness::kUnknown;
      if (!expected->policy_path.empty() && !MatchesPolicy(*expected, body))
        return Readiness::kPolicyMismatch;
      if (!expected->models.IsNull() && !MatchesModels(expected->models, body))
        return Readiness::kModelsMismatch;
      if (!expected->application.IsNull() &&
          !MatchesApplication(expected->application, body))
        return Readiness::kApplicationMismatch;
      if (!expected->capacity.IsNull() &&
          !MatchesCapacity(expected->capacity, body))
        return Readiness::kCapacityMismatch;
      if (expected->operations) {
        if (!protocol || !Listener(pid, expected->port))
          return Readiness::kUnknown;
        *protocol = body.GetString("protocol_source_sha256");
        if (protocol->size() != 64 ||
            protocol->find_first_not_of("0123456789abcdef") !=
                std::string::npos)
          return Readiness::kPolicyMismatch;
      }
      return Readiness::kReady;
    }
    if (!w::Parse(response.substr(split + 4), &body).ok()) continue;
    if (response.starts_with("HTTP/1.1 200 ") && body.GetBool("ready") &&
        body.GetBool("live") && body.GetString("status") == "ready")
      return Readiness::kReady;
    if (response.starts_with("HTTP/1.1 503 ") && !body.GetBool("ready", true))
      return body.GetString("status") == "unhealthy" ? Readiness::kUnhealthy
                                                     : Readiness::kClosed;
    break;
  }
  return Readiness::kUnknown;
}

// EX_TEMPFAIL is authoritative for an unready engine. A missing, truncated
// or stale Q4TMEM01 must never raise the floor or bypass durable backoff.
uint64_t StartupFloor(int fd, const ProcessIdentity& child, uint64_t controller,
                      uint64_t generation, std::string_view boot,
                      std::string_view service) noexcept {
  std::array<char, 8 + 8 * 8 + 2 * 36> frame{};
  struct stat ns {};
  if (recv(fd, frame.data(), frame.size(), MSG_DONTWAIT | MSG_TRUNC) !=
          static_cast<ssize_t>(frame.size()) ||
      stat("/proc/self/ns/pid", &ns) != 0)
    return 0;
  const std::string_view bytes(frame.data(), frame.size());
  auto word = [&](size_t index) {
    uint64_t value = 0;
    for (size_t i = 0; i < 8; ++i)
      value |= uint64_t(static_cast<unsigned char>(frame[8 + index * 8 + i]))
               << (8 * i);
    return value;
  };
  if (bytes.substr(0, 8) != "Q4TMEM01" || word(0) != uint64_t(child.pid) ||
      word(1) != child.start_ticks || word(2) != ns.st_ino ||
      word(3) != controller || word(4) != generation ||
      bytes.substr(72, 36) != boot || bytes.substr(108) != service ||
      !word(5) || word(6) > word(5) || word(6) >= word(7))
    return 0;
  constexpr uint64_t mib = 1024 * 1024;
  return word(7) / mib + (word(7) % mib != 0);
}

[[noreturn]] void Quarantine(Channel& channel, const char* reason) {
  channel.Transaction("quarantine", Object({{"reason", String(reason)}}));
  for (;;) {
    channel.Health(
        "QUARANTINED",
        std::string_view(reason) == "device_failure" ? kDeviceFault : kUnknown,
        reason);
    sleep(1);
  }
}
}  // namespace

// The forked child has no CUDA context. It must be registered durably with
// its actual PID before the controller permits exec of the pinned model.
int RunModel(int argc, char** argv) {
  Check(argc == 9, "invalid model barrier");
  const auto settings = Load(argv[2]);
  const int fd = Number(argv[3], 1'000'000);
  const int lease = Number(argv[4], 1'000'000);
  const ProcessIdentity controller{
      static_cast<pid_t>(Number(argv[5], INT32_MAX)),
      Number(argv[6], INT64_MAX)};
  CheckPeer(fd, controller);
  auto permit = Receive(fd, 10'000);
  if (!settings.inventory.IsNull()) {
    Check(Text(permit, "inventory_sha256") == Digest(Encode(settings.inventory)),
          "invalid model inventory permit");
    std::erase_if(permit.object, [](const auto& item) {
      return item.first == "inventory_sha256";
    });
  }
  if (!settings.models.IsNull()) {
    Check(Text(permit, "models_sha256") == Digest(Encode(settings.models)),
          "invalid model profile permit");
    std::erase_if(permit.object, [](const auto& item) {
      return item.first == "models_sha256";
    });
  }
  std::string admission;
  if (!settings.resource.IsNull()) {
    admission = Text(permit, "resource_sha256");
    Check(AccessHash(admission), "invalid resource permit");
    std::erase_if(permit.object, [](const auto& item) {
      return item.first == "resource_sha256";
    });
  }
  if (!settings.application.IsNull()) {
    Check(Text(permit, "application_sha256") ==
              Digest(Encode(settings.application)),
          "invalid application permit");
    std::erase_if(permit.object, [](const auto& item) {
      return item.first == "application_sha256";
    });
  }
  if (!settings.policy_path.empty()) {
    Check(Text(permit, "client_policy_sha256") == settings.policy_sha256,
          "invalid client policy permit");
    std::erase_if(permit.object, [](const auto& item) {
      return item.first == "client_policy_sha256";
    });
  }
  bool bound = settings.capacity.IsNull()
                   ? w::HasKeys(permit, {"service_id", "ticket", "generation"})
                   : w::HasKeys(permit, {"service_id", "ticket", "generation",
                                         "capacity_sha256"}) &&
                         Text(permit, "capacity_sha256") ==
                             Digest(Encode(settings.capacity));
  Check(bound && Text(permit, "service_id") == settings.id &&
            Text(permit, "ticket") == argv[7] &&
            Integer(permit, "generation") == Number(argv[8], INT64_MAX),
        "invalid model permit");
  settings.Verify();
  auto args = ModelArguments(settings);
  std::vector<char*> pointers;
  for (auto& arg : args) pointers.push_back(arg.data());
  pointers.push_back(nullptr);
  std::vector<std::string> environment{
      "PATH=/nonexistent",
      "LANG=C.UTF-8",
      "HOME=" + settings.directory,
      "Q4T_MANAGED_STARTUP_STATUS=1",
      "Q4T_NATIVE_STARTUP_FD=" + std::string(argv[3]),
      "Q4T_PROGRESS_PARENT_START=" + std::string(argv[6]),
      "Q4T_CONTROLLER_GENERATION=" + Required("Q4T_CONTROLLER_GENERATION"),
      "Q4T_SERVICE_ID=" + settings.id,
      "Q4T_MODEL_GENERATION=" + std::string(argv[8])};
  if (ReadUsagePolicy(settings).Handoff()) {
    environment.insert(environment.end(),
                       {"Q4T_NATIVE_USAGE_HANDOFF=1",
                        "Q4T_POLICY_PARENT_PID=" + std::string(argv[5]),
                        "Q4T_POLICY_PARENT_START=" + std::string(argv[6])});
  }
  std::vector<char*> env;
  for (auto& item : environment) env.push_back(item.data());
  env.push_back(nullptr);
  CheckPeer(fd, controller);
  Check(fcntl(fd, F_SETFD, 0) == 0 &&
            CheckInheritedLease(lease, settings.lease).ok(),
        "GPU custody lost");
  if (!RecoveryClear(settings.lease)) {
    Send(fd, Object({{"recovery_pending", Boolean(true)}}));
    return 1;
  }
#ifdef Q4T_NATIVE_HOST_FIXTURE
  if (!admission.empty()) {
    extern void FixtureBeforeEntry(const std::string&);
    FixtureBeforeEntry(settings.directory);
  }
#endif
  try {
    resources::Admission(settings, admission);
  } catch (const std::exception&) {
    // No model has executed. Keep this grant spent and have the owner
    // retire it before checking the dependency again.
    Send(fd, Object({{"recovery_pending", Boolean(true)}}));
    return 1;
  }
  execve(settings.engine.c_str(), pointers.data(), env.data());
  return 1;
}

int RunController(const std::string& directory) {
  auto settings = Load(directory);
  Channel channel(settings);
  const int lease = Number(Required("Q4T_LEASE_FD"), 1'000'000);
  Check(Required("Q4T_LEASE_PATH") == settings.lease, "lease path changed");
  Observer observer;
  const auto boot = SystemId("boot_id");
  const auto* authorized = std::getenv("Q4T_RESOURCE_SHA256");
  const std::string resource = authorized ? authorized : "";
  Check(settings.resource.IsNull() == resource.empty(),
        "controller resource admission changed");
  auto admitted = [&] {
    try {
      resources::Admission(settings, resource);
      return true;
    } catch (const std::exception&) {
      channel.Health("WAIT_DEPENDENCY", kUnknown, "resource_admission");
      return false;
    }
  };
  for (;;) {
    if (stop_usage) return 0;
    UsagePolicy usage;
    try {
      settings.Verify();
      usage = ReadUsagePolicy(settings);
    } catch (const std::exception&) {
      Quarantine(channel, "identity_invalid");
    }
    if (!CheckInheritedLease(lease, settings.lease).ok())
      Quarantine(channel, "identity_invalid");
    if (!RecoveryClear(settings.lease)) {
      channel.Health("WAIT_DEPENDENCY", kUnknown, "gpu_recovery_required");
      sleep(1);
      continue;
    }
    if (!admitted()) {
      sleep(1);
      continue;
    }
    int visibility = observer.Query(lease, settings.lease);
    if (visibility == kDeviceFault) Quarantine(channel, "device_failure");
    if (visibility != kIdle) {
      channel.Health("WAIT_DEPENDENCY", visibility,
                     visibility == kBusy ? "device_busy" : "nvml_unavailable");
      sleep(3);
      continue;
    }
    if (!RecoveryClear(settings.lease)) continue;
    // Watch before sampling and fence writers until the model has recovered
    // usage under these limits. No later startup check reads the limits file.
    PolicyReader reader(true);
    OwnedFd fence;
    std::optional<Limits> pending;
    std::string token;
    if (settings.managed_limits) {
      try {
        fence = Lock(settings, "limits.lock", true);
      } catch (const std::exception&) {
        channel.Health("WAIT_DEPENDENCY", visibility, "waiting_for_grant");
        usleep(200'000);
        continue;
      }
      try {
        reader.Watch(settings);
        pending = ReadLimits(settings);
        usage = Meter(*pending);
        server::GatewayClientPolicy source;
        Check(server::LoadGatewayClientPolicy(settings.policy_path, &source)
                      .ok() &&
                  source.sha256 == settings.policy_sha256,
              "model identity changed");
        token = std::move(source.gateway_token);
      } catch (const std::exception&) {
        fence.Reset();
        Quarantine(channel, "identity_invalid");
      }
    }
    auto proof = Object({{"cleanup_complete", Boolean(true)},
                         {"resources_safe", Boolean(true)},
                         {"identity_valid", Boolean(true)},
                         {"lease_continuous", Boolean(true)},
                         {"device_usable", Boolean(true)}});
    auto result = channel.Transaction(
        "authorize", Object({{"role", String("model")}, {"proof", proof}}));
    if (!result.GetBool("allowed")) {
      fence.Reset();
      const auto delay = result.Has("retry_after_ns")
                             ? Integer(result, "retry_after_ns")
                             : 3 * kSecond;
      const auto end = Now() + std::min(delay, 24 * 3600 * kSecond);
      do {
        channel.Health("WAIT_DEPENDENCY", visibility,
                       result.GetString("reason") == "startup_memory_floor"
                           ? "startup_memory_floor"
                           : "waiting_for_grant");
        sleep(1);
      } while (Now() < end);
      continue;
    }
    Check(result.Has("grant"), "missing model grant");
    const auto& grant = *result.Find("grant");
    const auto ticket = Text(grant, "ticket");
    const auto generation = Integer(grant, "generation");
    const auto not_before = Integer(result, "quota_not_before_monotonic_ns");
    const auto plan = PlanUsage(settings, usage, generation, boot, Now());
    // A v2 policy needs its minute window before spawn. Recheck both
    // observations after waiting, retaining the same durable grant. No
    // model process or new model fault while headroom cannot be confirmed.
    bool refresh = false;
    for (;;) {
      if (stop_usage) return 0;
      if (!CheckInheritedLease(lease, settings.lease).ok())
        Quarantine(channel, "identity_invalid");
      if (!usage.Handoff() && Now() < not_before) {
        channel.Health("WAIT_DEPENDENCY", visibility, "quota_window");
      } else if (!RecoveryClear(settings.lease)) {
        channel.Health("WAIT_DEPENDENCY", kUnknown, "gpu_recovery_required");
      } else {
        if (!admitted()) {
          refresh = true;
          sleep(1);
          continue;
        }
        if (refresh) visibility = observer.Query(lease, settings.lease);
        if (visibility == kDeviceFault) Quarantine(channel, "device_failure");
        if (visibility != kIdle) {
          channel.Health(
              "WAIT_DEPENDENCY", visibility,
              visibility == kBusy ? "device_busy" : "nvml_unavailable");
        } else {
          const auto start = Now();
          const auto check = channel.Transaction(
              "launch_memory", Object({{"ticket", String(ticket)},
                                       {"generation", Unsigned(generation)}}));
          if (check.GetBool("allowed") && Now() - start < kSecond &&
              RecoveryClear(settings.lease))
            break;
          channel.Health("WAIT_DEPENDENCY", visibility, "launch_memory");
        }
      }
      refresh = true;
      sleep(1);
    }
    ChildProcess model;
    int pair[2];
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok() &&
              socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
          "cannot establish launch barrier");
    OwnedFd permit(pair[0]), worker(pair[1]);
    Check(SpawnProcess({"/proc/self/exe", "--native-model", settings.directory,
                        std::to_string(worker.Get()), std::to_string(lease),
                        std::to_string(self.identity.pid),
                        std::to_string(self.identity.start_ticks), ticket,
                        std::to_string(generation)},
                       {"Q4T_CONTROLLER_GENERATION=" +
                        std::to_string(channel.Generation())},
                       {lease, worker.Get()}, &model)
              .ok(),
          "model barrier failed");
    worker.Reset();
    const auto owner =
        Object({{"pid", Unsigned(model.identity.pid)},
                {"start_ticks", Unsigned(model.identity.start_ticks)},
                {"boot_id", String(boot)}});
    auto record = [&](const char* op) {
      const bool launch = std::string_view(op) == "spawned";
      const auto reply =
          channel.Transaction(op, Object({{"role", String("model")},
                                          {"ticket", String(ticket)},
                                          {launch ? "owner" : "verified",
                                           launch ? owner : Boolean(true)}}));
      Check(reply.GetBool("recorded"), "registration refused");
    };
    record("spawned");
    auto launch = Object({{"service_id", String(settings.id)},
                          {"ticket", String(ticket)},
                          {"generation", Unsigned(generation)}});
    if (!resource.empty())
      launch.object.emplace_back("resource_sha256", String(resource));
    if (!settings.inventory.IsNull())
      launch.object.emplace_back("inventory_sha256",
                                 String(Digest(Encode(settings.inventory))));
    if (!settings.models.IsNull())
      launch.object.emplace_back("models_sha256",
                                 String(Digest(Encode(settings.models))));
    if (!settings.application.IsNull())
      launch.object.emplace_back("application_sha256",
                                 String(Digest(Encode(settings.application))));
    if (!settings.capacity.IsNull())
      launch.object.emplace_back("capacity_sha256",
                                 String(Digest(Encode(settings.capacity))));
    if (!settings.policy_path.empty())
      launch.object.emplace_back("client_policy_sha256",
                                 String(settings.policy_sha256));
    Send(permit.Get(), launch);
    const auto load_until = Now() + kLoadWindow;
    bool ready = false;
    bool restored = !usage.Handoff();
    UsageStop planned_stop;
    uint64_t observe_at = Now() + 10 * kSecond;
    for (;;) {
      if (stop_usage) {
        // Only a durable STOPPED owner can seal. Keep within Guardian's
        // existing six-second grace, including retries for active requests.
        const auto end = Now() + 4 * kSecond;
        std::optional<UsagePolicy> in_flight;
        if (pending) in_flight = Meter(*pending);
        while (ready && Now() < end) {
          if (SealUsage(settings, model.identity, usage, generation, boot, plan,
                        in_flight ? &*in_flight : nullptr))
            break;
          usleep(50'000);
        }
        return 0;
      }
      bool done = false;
      int code = 0;
      Check(ReapProcess(model.pidfd.Get(), &done, &code).ok(),
            "model exit unknown");
      if (done) {
        if (!ready && code == EX_TEMPFAIL) {
          const auto floor =
              StartupFloor(permit.Get(), model.identity, channel.Generation(),
                           generation, boot, settings.id);
          const auto reply = channel.Transaction(
              "retired", Object({{"role", String("model")},
                                 {"ticket", String(ticket)},
                                 {"verified", Boolean(true)},
                                 {"startup_wait", String("memory")},
                                 {"startup_floor_mib", Unsigned(floor)}}));
          Check(reply.GetBool("recorded"), "startup deferral refused");
          channel.Health("WAIT_DEPENDENCY", visibility,
                         "startup_memory_insufficient");
          break;
        }
        char byte;
        if (!ready &&
            recv(permit.Get(), &byte, 1, MSG_DONTWAIT | MSG_PEEK) > 0 &&
            byte == '{' &&
            Receive(permit.Get(), 0).GetBool("recovery_pending")) {
          // Already issued grants remain spent. Do not charge an unexecuted
          // model as an unexplained exit or issue another grant while blocked.
          record("retired");
          break;
        }
        auto fault = channel.Transaction(
            "fault", Object({{"generation", Unsigned(generation)},
                             {"fingerprint",
                              String(Digest("exit-" + std::to_string(code)))},
                             {"unknown", Boolean(true)}}));
        Check(fault.Has("quarantine"), "model fault not committed");
        record("retired");
        fence.Reset();
        if (!fault.Find("quarantine")->IsNull()) {
          // A ready generation may still own the cooperative TERM handler.
          // Its model has exited, so there is no usage left to freeze.
          while (!stop_usage) {
            channel.Health("QUARANTINED", visibility, "repeated_model_fault");
            sleep(1);
          }
          return 0;
        }
        break;
      }
      if (!CheckInheritedLease(lease, settings.lease).ok()) {
        channel.Transaction("quarantine",
                            Object({{"reason", String("identity_invalid")}}));
        return 1;
      }
      if (!ready && Now() >= load_until) {
        // The timeout is a model incident. Root drains this generation and
        // enforces the same persistent recovery budgets before replacement.
        channel.Transaction(
            "fault", Object({{"generation", Unsigned(generation)},
                             {"fingerprint", String(Digest("startup_timeout"))},
                             {"unknown", Boolean(true)}}));
        return 1;
      }
      if (Now() >= observe_at) {
        visibility = observer.Query(lease, settings.lease);
        observe_at = Now() + (visibility == kUnknown ? 30 : 10) * kSecond;
        if (visibility == kDeviceFault) {
          // Commit the protection before leaving. The existing Guardian
          // then drains, escalates and reaps the entire controller subtree.
          channel.Transaction("quarantine",
                              Object({{"reason", String("device_failure")}}));
          return 1;
        }
      }
      // Resolve a lost reply before observing the next commit. Even if a
      // CLI has seen the newer model policy, stop needs this exact meter.
      if (ready && settings.managed_limits && !pending) {
        try {
          const auto bytes = reader.Poll(settings);
          if (!bytes.empty()) {
            auto latest = DecodeLimitsSnapshot(settings, bytes);
            if (latest.policy.revision > usage.revision)
              pending = std::move(latest);
          }
        } catch (const std::exception&) {
          // A malformed observation must not revoke the active snapshot.
        }
      }
      if (pending) {
        if (PublishLimits(settings, model.identity, generation, token, *pending,
                          !ready)) {
          usage = Meter(*pending);
          pending.reset();
        } else if (!ready) {
          channel.Health("STARTING", visibility, "client_usage_wait");
          usleep(150'000);
          continue;
        }
      }
      if (!restored) {
        const bool waiting = !plan.exact && Now() < not_before;
        if (waiting ||
            !RestoreUsage(settings, model.identity, generation, plan)) {
          channel.Health(waiting ? "WAIT_DEPENDENCY" : "STARTING", visibility,
                         waiting ? "quota_window" : "client_usage_wait");
          usleep(150'000);
          continue;
        }
        restored = true;
      }
      const auto port =
          settings.operations ? settings.operations : settings.port;
      std::string protocol;
      auto health = Ready(model.identity.pid, port);
      if (!ready && health == Readiness::kReady &&
          (!settings.capacity.IsNull() || !settings.policy_path.empty() ||
           !settings.application.IsNull() || !settings.models.IsNull())) {
        health = Ready(model.identity.pid, port, &settings, &protocol);
        if (health == Readiness::kCapacityMismatch ||
            health == Readiness::kModelsMismatch ||
            health == Readiness::kApplicationMismatch ||
            health == Readiness::kPolicyMismatch) {
          const char* reason = "capacity_mismatch";
          if (health == Readiness::kPolicyMismatch)
            reason = "client_policy_mismatch";
          if (health == Readiness::kApplicationMismatch)
            reason = "application_state_mismatch";
          if (health == Readiness::kModelsMismatch)
            reason = "model_profile_mismatch";
          channel.Transaction("quarantine",
                              Object({{"reason", String(reason)}}));
          return 1;
        }
      }
      if (health == Readiness::kUnhealthy) {
        channel.Transaction(
            "quarantine",
            Object({{"reason", String("reconciliation_required")}}));
        return 1;
      }
      const bool open = health == Readiness::kReady;
      if (!ready && open) {
        if (settings.operations) {
          Json binding;
          try {
            binding = ModelBinding(settings, protocol);
          } catch (const std::exception&) {
            channel.Transaction(
                "quarantine", Object({{"reason", String("identity_invalid")}}));
            return 1;
          }
          const auto reply = channel.Transaction(
              "bind", Object({{"role", String("model")},
                              {"ticket", String(ticket)},
                              {"binding", std::move(binding)}}));
          Check(reply.GetBool("stored"), "model binding refused");
        }
        if (usage.Handoff()) planned_stop.Arm();
        if (plan.exact)
          channel.Event(
              "quota_restored",
              Object({{"model_generation", Unsigned(generation)},
                      {"source_generation", Unsigned(generation - 1)},
                      {"boot_id", String(boot)},
                      {"receipt_sha256", String(Digest(plan.payload))}}));
        record("ready");
        ready = true;
        fence.Reset();
      } else if (ready) {
        channel.Event("admission",
                      Object({{"model_generation", Unsigned(generation)},
                              {"opened", Boolean(open)}}));
      }
      channel.Health(open    ? "READY"
                     : ready ? "WAIT_DEPENDENCY"
                             : "STARTING",
                     visibility,
                     visibility == kUnknown ? "nvml_unavailable"
                     : open                 ? "none"
                                            : "readiness_pending");
      usleep(ready ? 1'000'000 : 300'000);
    }
  }
}
}  // namespace q4t::service::native
