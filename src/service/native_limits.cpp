#include "native_limits.h"

#include <sys/socket.h>

#include <algorithm>
#include <set>

#include "q4t/server/server_options.h"

namespace q4t::service::native {
namespace {
using server::ClientPolicyDigest;
using server::GatewayClientPolicy;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;

const std::string kMasked(64, '0');
constexpr char kFormat[] = "q4t-native-limits-v1";
constexpr char kProposal[] = "q4t-client-limits-proposal-v1";
constexpr size_t kReceipts = 128;

struct Record {
  Limits limits;
  uint64_t initial_revision = 0;
  Json receipts;
  Record() { receipts.type = Json::Type::kArray; }
};

Json Fields(const GatewayClientPolicy& policy) {
  Json clients;
  clients.type = Json::Type::kArray;
  for (const auto& c : policy.clients) {
    Json row =
        Object({{"id", String(c.id)},
                {"max_inflight", Unsigned(c.max_inflight)},
                {"max_control_inflight", Unsigned(c.max_control_inflight)},
                {"max_prompt_tokens", Unsigned(c.max_prompt_tokens)},
                {"max_output_tokens", Unsigned(c.max_output_tokens)},
                {"max_body_bytes", Unsigned(c.max_body_bytes)},
                {"requests_per_minute", Unsigned(c.requests_per_minute)},
                {"tokens_per_minute", Unsigned(c.tokens_per_minute)}});
    if (policy.version >= 4)
      row.object.emplace_back("max_file_body_bytes",
                              Unsigned(c.max_file_body_bytes));
    clients.array.push_back(std::move(row));
  }
  return Object({{"version", Unsigned(policy.version)},
                 {"revision", Unsigned(policy.revision)},
                 {"gateway_token", String(kMasked)},
                 {"fair_queue", Boolean(policy.fair_queue)},
                 {"clients", std::move(clients)}});
}

uint32_t Inflight(const Settings& s) {
  return s.capacity.IsNull() ? server::TextAdmissionLimit(1)
                             : Integer(s.capacity, "max_inflight_requests");
}
uint32_t Queued(const Settings& s) {
  return s.capacity.IsNull() ? Inflight(s) - 1
                             : Integer(s.capacity, "max_queued_requests");
}

GatewayClientPolicy Parse(const Settings& s, const Json& value) {
  GatewayClientPolicy policy;
  Check(server::ParseGatewayClientPolicy(Encode(value), &policy).ok() &&
            policy.gateway_token == kMasked && policy.version >= 3,
        "invalid client limits");
  server::ClientAdmission validator;
  Check(validator.Configure(policy).ok() &&
            validator.FairCapacity(Inflight(s), Queued(s)),
        "client limits exceed fair capacity");
  return policy;
}

void Transition(const Settings& s, const GatewayClientPolicy& prior,
                const GatewayClientPolicy& next) {
  server::ClientAdmission validator;
  Check(
      validator.Configure(prior).ok() &&
          validator.Publish(next, prior.revision, Inflight(s), Queued(s)).ok(),
      "invalid limits transition");
}

Limits Decode(const Settings& s, const Json& value, const Json& bridge) {
  Limits result{value, bridge, Parse(s, value)};
  if (!bridge.IsNull()) {
    Check(w::HasKeys(bridge, {"aligned", "legacy"}), "invalid transition pair");
    const auto before = Parse(s, *bridge.Find("aligned"));
    const auto after = Parse(s, *bridge.Find("legacy"));
    Check(before.version == 4 && after.version == 3 &&
              before.revision + 1 == after.revision &&
              result.policy.version == 3 &&
              after.revision <= result.policy.revision,
          "invalid version transition");
    Transition(s, before, after);
    if (after.revision == result.policy.revision)
      Check(ClientPolicyDigest(after) == ClientPolicyDigest(result.policy),
            "transition changed");
    else
      Transition(s, after, result.policy);
  }
  return result;
}

Json Summary(const GatewayClientPolicy& policy) {
  size_t count = 0;
  for (const auto& c : policy.clients)
    count += c.requests_per_minute || c.tokens_per_minute;
  return Object({{"configured", Boolean(true)},
                 {"policy_version", Unsigned(policy.version)},
                 {"revision", Unsigned(policy.revision)},
                 {"sha256", String(ClientPolicyDigest(policy))},
                 {"clients", Unsigned(policy.clients.size())},
                 {"fair_queue", Boolean(policy.fair_queue)},
                 {"quota_clients", Unsigned(count)},
                 {"credential_values_redacted", Boolean(true)}});
}

void Commit(const Settings& s, const Record& record) {
  WriteLimitsRecord(
      s, Object({{"format", String(kFormat)},
                 {"service_id", String(s.id)},
                 {"state_identity", String(s.access_id)},
                 {"base_sha256", String(s.policy_sha256)},
                 {"initial_revision", Unsigned(record.initial_revision)},
                 {"policy", record.limits.value},
                 {"bridge", record.limits.bridge},
                 {"receipts", record.receipts}}));
}

Record LoadRecord(const Settings& s) {
  Check(s.managed_limits, "managed limits required");
  const auto envelope = ReadPrivate(s.directory + "/native-limits.json", true);
  Check(
      w::HasKeys(envelope, {"payload", "sha256"}) &&
          Digest(Encode(*envelope.Find("payload"))) == Text(envelope, "sha256"),
      "client limits integrity error");
  const auto& value = *envelope.Find("payload");
  Check(w::HasKeys(value,
                   {"format", "service_id", "state_identity", "base_sha256",
                    "initial_revision", "policy", "bridge", "receipts"}) &&
            Text(value, "format") == kFormat &&
            Text(value, "state_identity") == s.access_id &&
            Text(value, "service_id") == s.id &&
            Text(value, "base_sha256") == s.policy_sha256,
        "invalid limits identity");
  Record record;
  record.limits = Decode(s, *value.Find("policy"), *value.Find("bridge"));
  record.initial_revision = Integer(value, "initial_revision");
  record.receipts = *value.Find("receipts");
  const auto& rows = record.receipts.array;
  const auto& policy = record.limits.policy;
  Check(record.receipts.IsArray() &&
            policy.revision >= record.initial_revision &&
            rows.size() ==
                std::min<uint64_t>(kReceipts,
                                   policy.revision - record.initial_revision),
        "invalid limits receipt count");
  auto revision = policy.revision - rows.size();
  std::set<std::string> ids;
  for (const auto& row : rows) {
    Check(w::HasKeys(row,
                     {"id", "request_sha256", "revision", "policy_sha256"}) &&
              AccessUuid(Text(row, "id")) &&
              ids.insert(Text(row, "id")).second &&
              AccessHash(Text(row, "request_sha256")) &&
              AccessHash(Text(row, "policy_sha256")) &&
              Integer(row, "revision") == ++revision,
          "invalid limits receipt");
  }
  Check(rows.empty() ||
            Text(rows.back(), "policy_sha256") == ClientPolicyDigest(policy),
        "limits receipt mismatch");
  return record;
}

Json Receipt(Json row, bool replayed) {
  row.object.emplace_back("durable", Boolean(true));
  row.object.emplace_back("replayed", Boolean(replayed));
  return row;
}

Json Reply(int fd) {
  const auto reply = Receive(fd, 200);
  const auto* status = reply.Find("status");
  Check(reply.GetBool("ok") && status && status->GetBool("configured") &&
            status->GetBool("publisher_alive") && status->GetBool("mutable") &&
            status->GetBool("credential_values_redacted") &&
            status->GetString("profile") == "q4t-native-client-policy-v1",
        "client policy channel unavailable");
  return *status;
}

// A live writer may advance only from the current model's acknowledged
// predecessor. With the service stopped, startup installs the final snapshot
// while admission is still closed.
void RequireApplied(const Settings& s, const GatewayClientPolicy& policy) {
  const auto ledger = ReadState(s);
  const auto& model = *ledger.Find("active")->Find("model");
  if (Text(ledger, "desired") == "STOPPED" && model.IsNull()) return;
  Check(!model.IsNull() && Text(model, "phase") == "ready" &&
            Text(ledger, "desired") != "STOPPED" &&
            Text(ledger, "boot") == SystemId("boot_id"),
        "limits publication pending");
  const auto& identity = *model.Find("owner");
  const auto pid = Integer(identity, "pid");
  Check(pid >= 2 && pid <= INT32_MAX, "invalid model owner");
  const auto live =
      ObserveLimits(s, {pid_t(pid), Integer(identity, "start_ticks")},
                    Integer(model, "generation"));
  Check(Integer(live, "revision") == policy.revision &&
            Text(live, "content_sha256") == ClientPolicyDigest(policy),
        "limits publication pending");
}

Json Publish(const Settings& s, ProcessIdentity model, uint64_t generation,
             const std::string& token, const Json& policy,
             const Json& observed) {
  const auto revision = Integer(observed, "revision");
  const auto target = Integer(policy, "revision");
  const auto digest = ClientPolicyDigest(Parse(s, policy));
  if (revision == target) {
    Check(Text(observed, "content_sha256") == digest, "live limits mismatch");
    return observed;
  }
  Check(revision < target && Digest(token) == s.internal_key_hash,
        "unexpected limits source");
  Json payload = policy;
  for (auto& [key, value] : payload.object)
    if (key == "gateway_token") value = String(token);
  const auto raw = Encode(payload);
  auto fd = OpenAdmin(s, model, generation);
  Send(fd.Get(), Object({{"op", String("publish")},
                         {"bytes", Unsigned(raw.size())},
                         {"sha256", String(digest)},
                         {"expected_revision", Unsigned(revision)}}));
  std::string_view rest(raw);
  while (!rest.empty()) {
    const auto size = std::min<size_t>(rest.size(), 16384);
    Check(send(fd.Get(), rest.data(), size, MSG_DONTWAIT | MSG_NOSIGNAL) ==
              ssize_t(size),
          "cannot send limits");
    rest.remove_prefix(size);
  }
  const auto status = Reply(fd.Get());
  Check(Integer(status, "revision") == target &&
            Text(status, "content_sha256") == digest,
        "limits not applied");
  return status;
}
}  // namespace

void InitializeLimits(const Settings& s) {
  GatewayClientPolicy policy;
  Check(s.managed_limits &&
            server::LoadGatewayClientPolicy(s.policy_path, &policy).ok() &&
            policy.sha256 == s.policy_sha256 && policy.version >= 3,
        "invalid limits bootstrap");
  Record record;
  record.initial_revision = policy.revision;
  record.limits = Decode(s, Fields(policy), Json{});
  Commit(s, record);
}

Limits ReadLimits(const Settings& s) {
  auto lock = Lock(s, "limits.lock", true);
  return LoadRecord(s).limits;
}

std::string ReadLimitsSnapshot(const Settings& s) {
  const auto limits = ReadLimits(s);
  return Encode(Object({{"policy", limits.value}, {"bridge", limits.bridge}}));
}

Limits DecodeLimitsSnapshot(const Settings& s, const std::string& bytes) {
  Json value;
  Check(w::Parse(bytes, &value).ok() && w::HasKeys(value, {"policy", "bridge"}),
        "invalid limits snapshot");
  return Decode(s, *value.Find("policy"), *value.Find("bridge"));
}

void CheckLimitSlots(const Settings& s,
                     const std::vector<ingress::AccessClient>& clients,
                     bool publishing) {
  Check(s.managed_limits, "client membership requires managed limits");
  auto lock = Lock(s, "limits.lock", true);
  const auto limits = LoadRecord(s).limits;
  if (publishing) RequireApplied(s, limits.policy);
  Check(limits.policy.clients.size() >= clients.size(),
        "missing backend client");
  for (size_t i = 0; i < clients.size(); ++i)
    Check(limits.policy.clients[i].id == clients[i].id,
          "backend slot mismatch");
}

bool KnownLimits(const Settings& s, uint64_t revision,
                 const std::string& digest) {
  if (!s.managed_limits) return false;
  auto lock = Lock(s, "limits.lock", true);
  const auto record = LoadRecord(s);
  if (revision == record.initial_revision) {
    const auto base = ReadUsagePolicy(s);
    return base.revision == revision && base.digest == digest;
  }
  for (const auto& row : record.receipts.array)
    if (Integer(row, "revision") == revision)
      return Text(row, "policy_sha256") == digest;
  return false;
}

UsagePolicy Meter(const Limits& limits) {
  const auto& p = limits.policy;
  UsagePolicy result{p.version, p.revision, ClientPolicyDigest(p), {}};
  for (const auto& c : p.clients) result.clients.push_back(c.id);
  return result;
}

Json ProposeLimits(const Settings& s, const std::string& file,
                   const std::string& path, const std::string& request) {
  Check(AccessUuid(request), "invalid limits request");
  const auto input = ReadPrivate(file);
  const auto* clients = input.GetArray("clients");
  Check((w::HasKeys(input, {"version", "clients"}) ||
         w::HasKeys(input, {"version", "clients", "policy_version"})) &&
            Integer(input, "version") == 1 && clients,
        "invalid limits input");
  auto prior = ReadLimits(s);
  uint64_t version = prior.policy.version;
  if (input.Has("policy_version"))
    version = Integer(input, "policy_version");
  else
    for (const auto& row : clients->array)
      if (row.Has("max_file_body_bytes")) version = 4;
  auto candidate = Object({{"version", Unsigned(version)},
                           {"revision", Unsigned(prior.policy.revision + 1)},
                           {"gateway_token", String(kMasked)},
                           {"fair_queue", Boolean(prior.policy.fair_queue)},
                           {"clients", *clients}});
  auto policy = Parse(s, candidate);
  Transition(s, prior.policy, policy);
  auto proposal =
      Object({{"format", String(kProposal)},
              {"service_id", String(s.id)},
              {"state_identity", String(s.access_id)},
              {"request_id", String(request)},
              {"expected_revision", Unsigned(prior.policy.revision)},
              {"policy", Fields(policy)}});
  CreateProposal(path, Encode(proposal));
  return Object({{"proposed", Boolean(true)},
                 {"request_id", String(request)},
                 {"expected_revision", Unsigned(prior.policy.revision)},
                 {"candidate", Summary(policy)},
                 {"committed", Boolean(false)},
                 {"live_applied", Boolean(false)}});
}

Json ApplyLimits(const Settings& s, const std::string& path) {
  const auto proposal = ReadPrivate(path);
  Check(w::HasKeys(proposal, {"format", "service_id", "state_identity",
                              "request_id", "expected_revision", "policy"}) &&
            Text(proposal, "format") == kProposal &&
            Text(proposal, "service_id") == s.id &&
            Text(proposal, "state_identity") == s.access_id,
        "invalid limits proposal identity");
  auto next = Parse(s, *proposal.Find("policy"));
  const auto id = Text(proposal, "request_id");
  const auto expected = Integer(proposal, "expected_revision");
  Check(AccessUuid(id) && next.revision == expected + 1,
        "invalid limits request");
  const auto digest = ClientPolicyDigest(next);
  const auto request = Digest(std::to_string(expected) + "/" + digest);
  auto lock = Lock(s, "limits.lock");
  auto record = LoadRecord(s);
  auto& rows = record.receipts.array;
  for (const auto& row : rows)
    if (Text(row, "id") == id) {
      Check(Text(row, "request_sha256") == request,
            "limits idempotency conflict");
      return Receipt(row, true);
    }
  auto& current = record.limits;
  Check(current.policy.revision == expected, "limits revision conflict");
  Transition(s, current.policy, next);
  RequireApplied(s, current.policy);
  auto row = Object({{"id", String(id)},
                     {"request_sha256", String(request)},
                     {"revision", Unsigned(next.revision)},
                     {"policy_sha256", String(digest)}});
  if (rows.size() == kReceipts) rows.erase(rows.begin());
  rows.push_back(row);
  if (next.version == 4)
    current.bridge = {};
  else if (current.policy.version == 4)
    current.bridge =
        Object({{"aligned", current.value}, {"legacy", Fields(next)}});
  current.value = Fields(next);
  current.policy = std::move(next);
  Commit(s, record);
  return Receipt(row, false);
}

Json DescribeLimits(const Settings& s, const std::string& id) {
  Check(id.empty() || AccessUuid(id), "invalid limits request");
  Json receipt, durable;
  try {
    auto lock = Lock(s, "limits.lock", true);
    auto record = LoadRecord(s);
    durable = Summary(record.limits.policy);
    for (const auto& row : record.receipts.array)
      if (Text(row, "id") == id) receipt = row;
  } catch (const std::exception&) {
  }
  return Object({{"service_id", String(s.id)},
                 {"durable", durable},
                 {"durable_error",
                  String(durable.IsNull() ? "limits_state_unknown" : "")},
                 {"request_id", id.empty() ? Json{} : String(id)},
                 {"receipt_known", Boolean(!receipt.IsNull())},
                 {"receipt", receipt}});
}

Json ObserveLimits(const Settings& s, ProcessIdentity model,
                   uint64_t generation) {
  auto fd = OpenAdmin(s, model, generation);
  Send(fd.Get(), Object({{"op", String("status")}}));
  return Reply(fd.Get());
}

bool PublishLimits(const Settings& s, ProcessIdentity model,
                   uint64_t generation, const std::string& token,
                   const Limits& limits, bool startup) {
  try {
    auto status = ObserveLimits(s, model, generation);
    if (startup && !limits.bridge.IsNull()) {
      for (const auto* name : {"aligned", "legacy"}) {
        const auto& accepted = *limits.bridge.Find(name);
        if (Integer(status, "revision") < Integer(accepted, "revision"))
          status = Publish(s, model, generation, token, accepted, status);
      }
    }
    Publish(s, model, generation, token, limits.value, status);
    return true;
  } catch (const std::exception&) {
    return false;
  }
}
}  // namespace q4t::service::native
