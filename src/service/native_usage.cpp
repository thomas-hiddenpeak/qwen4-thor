#include "native_usage.h"
#include "native_limits.h"

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <cstring>

#include "q4t/server/client_rate_state.h"

namespace q4t::service::native {
namespace {
using w::Object;
using w::String;
using w::Unsigned;

server::ClientRateState Decode(const Json& value, const UsagePolicy& policy,
                               bool previous = false) {
  server::ClientRateState snapshot;
  Check(server::ParseClientRateState(Encode(value), &snapshot).ok() &&
            ((snapshot.policy_revision == policy.revision &&
              snapshot.policy_sha256 == policy.digest &&
              snapshot.clients.size() == policy.clients.size()) ||
             (previous && snapshot.policy_revision < policy.revision &&
              snapshot.clients.size() <= policy.clients.size())),
        "wrong usage policy");
  for (size_t i = 0; i < snapshot.clients.size(); ++i)
    Check(snapshot.clients[i].id == policy.clients[i], "wrong usage identity");
  return snapshot;
}

void ClearWindow(server::ClientRateUsage& usage) {
  usage.requests = 0;
  usage.tokens = 0;
}

// Use the existing private engine admin protocol. Authenticate the actual
// socket peer before sending any per-client data, even for a status retry.
Json Request(const Settings& settings, ProcessIdentity owner,
             uint64_t generation, const UsagePlan& plan, bool freeze) {
  auto socket_fd = OpenAdmin(settings, owner, generation);
  const int fd = socket_fd.Get();
  const auto receipt = Digest(plan.payload);
  if (freeze) {
    Send(fd, Object({{"op", String("usage_freeze")}}));
  } else {
    Send(fd, Object({{"op", String("usage_restore")},
                     {"bytes", Unsigned(plan.payload.size())},
                     {"sha256", String(receipt)}}));
    std::string_view data(plan.payload);
    while (!data.empty()) {
      const auto n = std::min<size_t>(data.size(), 16384);
      Check(send(fd, data.data(), n, MSG_NOSIGNAL | MSG_DONTWAIT) ==
                static_cast<ssize_t>(n),
            "usage write failed");
      data.remove_prefix(n);
    }
  }
  const auto reply = Receive(fd, 200);
  Check(w::HasKeys(reply, {"ok", "error", "usage"}) && reply.GetBool("ok") &&
            reply.Find("error")->IsString() && reply.GetString("error").empty(),
        "usage handoff pending");
  const auto& usage = *reply.Find("usage");
  Check(w::HasKeys(usage,
                   {"recovered", "frozen", "receipt_sha256", "snapshot"}) &&
            usage.GetBool("recovered") && usage.Find("frozen")->IsBool() &&
            usage.GetBool("frozen") == freeze &&
            Text(usage, "receipt_sha256") == receipt &&
            usage.Find("snapshot")->IsNull() != freeze,
        "usage receipt mismatch");
  return *usage.Find("snapshot");
}
}  // namespace

OwnedFd OpenAdmin(const Settings& settings, ProcessIdentity owner,
                  uint64_t generation) {
  const auto name = "q4t-client-policy-" + std::to_string(geteuid()) + "-" +
                    settings.id + "-" + std::to_string(generation);
  return OpenPrivateAdmin(name, owner);
}

OwnedFd OpenPrivateAdmin(const std::string& name, ProcessIdentity owner) {
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  Check(!name.empty() && name.find('\0') == name.npos &&
            name.size() < sizeof(address.sun_path),
        "bad administrator address");
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  OwnedFd socket_fd(
      socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0));
  const int fd = socket_fd.Get();
  ucred peer{};
  socklen_t length = sizeof(peer);
  ProcessRecord process;
  Check(fd >= 0 &&
            connect(fd, reinterpret_cast<sockaddr*>(&address),
                    offsetof(sockaddr_un, sun_path) + name.size() + 1) == 0 &&
            getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) == 0 &&
            length == sizeof(peer) && peer.uid == geteuid() &&
            peer.pid == owner.pid && ReadProcess(peer.pid, &process).ok() &&
            process.identity == owner,
        "usage peer unavailable");
  return socket_fd;
}

Json ObserveUsage(const Settings& s, ProcessIdentity owner,
                  uint64_t generation) {
  auto fd = OpenAdmin(s, owner, generation);
  Send(fd.Get(), Object({{"op", String("usage_status")}}));
  const auto reply = Receive(fd.Get(), 200);
  const auto* usage = reply.Find("usage");
  Check(reply.GetBool("ok") && usage && usage->Has("snapshot") &&
            usage->GetBool("recovered") &&
            AccessHash(Text(*usage, "receipt_sha256")),
        "live usage unavailable");
  return Object(
      {{"recovered", w::Boolean(true)},
       {"frozen", w::Boolean(usage->GetBool("frozen"))},
       {"receipt_sha256", *usage->Find("receipt_sha256")},
       {"sealed_snapshot", w::Boolean(!usage->Find("snapshot")->IsNull())}});
}

Json DescribeUsage(const Settings& s, const Json& status) {
  const auto* generations = status.Find("generations");
  const bool running = status.GetBool("live_control");
  Check(running || generations, "usage generations unavailable");
  const auto generation = running ? Integer(status, "model_generation")
                                  : Integer(*generations, "model");
  const auto expected = running && generation ? generation - 1 : generation;
  Json durable;
  std::string error;
  if (expected) {
    try {
      const auto record = ReadUsageRecord(s);
      const auto policy =
          s.managed_limits ? Meter(ReadLimits(s)) : ReadUsagePolicy(s);
      Check(record.Has("snapshot"), "usage snapshot missing");
      const auto snapshot =
          Decode(*record.Find("snapshot"), policy, s.managed_limits);
      Check(Integer(record, "generation") == expected &&
                Text(record, "service_id") == s.id &&
                Text(record, "policy_sha256") == s.policy_sha256 &&
                Text(record, "format") == "q4t-local-usage-v1" &&
                (snapshot.policy_revision == policy.revision ||
                 KnownLimits(s, snapshot.policy_revision,
                             snapshot.policy_sha256)),
            "unknown usage record");
      durable =
          Object({{"phase", String("sealed")},
                  {"generation", Unsigned(expected)},
                  {"snapshot_kind",
                   String(running ? "restore_source" : "closed_generation")},
                  {"policy_revision", Unsigned(snapshot.policy_revision)},
                  {"clients", Unsigned(snapshot.clients.size())},
                  {"same_boot", w::Boolean(Text(record, "boot_id") ==
                                           SystemId("boot_id"))}});
    } catch (const std::exception&) {
      error = "usage_state_unknown";
    }
  }
  return Object({{"durable", durable},
                 {"durable_error", String(error)},
                 {"model_actions", w::Boolean(false)}});
}

UsagePolicy ReadUsagePolicy(const Settings& settings) {
  if (settings.policy_path.empty()) return {};
  server::GatewayClientPolicy policy;
  Check(server::LoadGatewayClientPolicy(settings.policy_path, &policy).ok() &&
            policy.sha256 == settings.policy_sha256,
        "usage policy changed");
  UsagePolicy result{
      policy.version, policy.revision, server::ClientPolicyDigest(policy), {}};
  for (const auto& client : policy.clients) result.clients.push_back(client.id);
  return result;
}

UsagePlan PlanUsage(const Settings& settings, const UsagePolicy& policy,
                    uint64_t generation, const std::string& boot, uint64_t at) {
  if (!policy.Handoff() || generation <= 1) return {};
  try {
    const auto record = ReadUsageRecord(settings);
    Check(w::HasKeys(record, {"format", "service_id", "policy_sha256",
                              "generation", "boot_id", "snapshot"}) &&
              Text(record, "format") == "q4t-local-usage-v1" &&
              Text(record, "service_id") == settings.id &&
              Text(record, "policy_sha256") == settings.policy_sha256 &&
              Integer(record, "generation") == generation - 1,
          "not the immediate usage predecessor");
    auto snapshot =
        Decode(*record.Find("snapshot"), policy, settings.managed_limits);
    if (snapshot.policy_revision != policy.revision)
      Check(KnownLimits(settings, snapshot.policy_revision,
                        snapshot.policy_sha256),
            "unconfirmed previous usage policy");
    const auto previous = Text(record, "boot_id");
    const bool exact = previous == boot;
    if (exact) {
      Check(uint64_t(snapshot.captured_ns) <= at, "future usage snapshot");
    } else {
      // Totals carry over across boots, monotonic windows do not. The
      // controller waits a full minute before it can send this payload.
      Check(previous.size() == 36, "invalid usage boot");
      snapshot.captured_ns = at;
      for (auto& client : snapshot.clients) {
        client.window_started = client.batch_window_started = false;
        client.window_ns = client.batch_window_ns = 0;
        ClearWindow(client.usage);
        ClearWindow(client.batch_usage);
      }
    }
    auto bytes = server::EncodeClientRateState(snapshot);
    Check(!bytes.empty(), "invalid usage payload");
    return {std::move(bytes), exact};
  } catch (const std::exception&) {
    // Missing, unsafe or unreadable auxiliary state never shortens the gate.
    return {};
  }
}

bool RestoreUsage(const Settings& settings, ProcessIdentity owner,
                  uint64_t generation, const UsagePlan& plan) {
  try {
    Request(settings, owner, generation, plan, false);
    return true;
  } catch (const std::exception&) {
    return false;
  }
}

bool SealUsage(const Settings& settings, ProcessIdentity owner,
               const UsagePolicy& policy, uint64_t generation,
               const std::string& boot, const UsagePlan& plan,
               const UsagePolicy* in_flight) {
  try {
    const auto ledger = ReadState(settings);
    const auto& model = *ledger.Find("active")->Find("model");
    const auto* identity = model.Find("owner");
    if (Text(ledger, "desired") != "STOPPED" ||
        !ledger.Find("quarantine")->IsNull() || !identity ||
        Text(model, "phase") != "ready" ||
        Integer(model, "generation") != generation ||
        Integer(*identity, "pid") != uint64_t(owner.pid) ||
        Integer(*identity, "start_ticks") != owner.start_ticks ||
        Text(*identity, "boot_id") != boot)
      return false;
    auto value = Request(settings, owner, generation, plan, true);
    // A publish can commit before its response is lost. Only accept the
    // confirmed meter or the one outstanding proposal for this generation.
    // Decode still verifies the revision, digest, slot count and every ID.
    const bool updated = in_flight && in_flight->revision > policy.revision &&
                         value.GetString("policy_sha256") == in_flight->digest;
    const auto snapshot = Decode(value, updated ? *in_flight : policy);
    Check(uint64_t(snapshot.captured_ns) <= Now(), "future usage seal");
    WriteUsageRecord(settings,
                     Object({{"format", String("q4t-local-usage-v1")},
                             {"service_id", String(settings.id)},
                             {"policy_sha256", String(settings.policy_sha256)},
                             {"generation", Unsigned(generation)},
                             {"boot_id", String(boot)},
                             {"snapshot", std::move(value)}}));
    return true;
  } catch (const std::exception&) {
    return false;
  }
}
}  // namespace q4t::service::native
