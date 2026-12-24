#include "native_access.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <filesystem>
#include <set>

#include "native_ingress.h"
#include "native_limits.h"

namespace q4t::service::native {
namespace {
using ingress::AccessPolicy;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
namespace fs = std::filesystem;
constexpr size_t kReceipts = 128;
constexpr char kProposal[] = "q4t-client-access-proposal-v1";
constexpr char kStore[] = "q4t-native-access-v1";

struct Record {
  AccessPolicy policy;
  Json receipts;
  Record() { receipts.type = Json::Type::kArray; }
};

bool Hex(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); }

OwnedFd Parent(const fs::path& path) {
  const auto parent = path.parent_path();
  OwnedFd fd(
      open(parent.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC));
  struct stat st {};
  Check(fd.Get() >= 0 && parent == fs::canonical(parent) &&
            fstat(fd.Get(), &st) == 0 && st.st_uid == geteuid() &&
            (st.st_mode & 07777) == 0700,
        "need private access directory");
  return fd;
}

}  // namespace

Json ReadPrivate(const std::string& name, bool durable) {
  const auto path = fs::absolute(name).lexically_normal();
  auto parent = Parent(path);
  OwnedFd fd(openat(parent.Get(), path.filename().c_str(),
                    O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
  struct stat before {
  }, after{};
  Check(fd.Get() >= 0 && fstat(fd.Get(), &before) == 0 &&
            S_ISREG(before.st_mode) && before.st_nlink == 1 &&
            before.st_uid == geteuid() && (before.st_mode & 07777) == 0600 &&
            before.st_size > 0 &&
            size_t(before.st_size) <= ingress::kAccessPolicyBytes,
        "need private bounded access file");
  std::string bytes(before.st_size + 1, '\0');
  Check(read(fd.Get(), bytes.data(), bytes.size()) == before.st_size &&
            fstatat(parent.Get(), path.filename().c_str(), &after,
                    AT_SYMLINK_NOFOLLOW) == 0 &&
            after.st_dev == before.st_dev && after.st_ino == before.st_ino &&
            after.st_size == before.st_size && after.st_nlink == 1 &&
            after.st_ctim.tv_sec == before.st_ctim.tv_sec &&
            after.st_ctim.tv_nsec == before.st_ctim.tv_nsec,
        "access file changed");
  bytes.resize(before.st_size);
  Json value;
  const io::JsonParseLimits limits{
      .max_depth = 10,
      .max_values = 32768,
      .max_string_bytes = ingress::kAccessPolicyBytes,
      .reject_duplicate_keys = true};
  Check(io::ParseJson(bytes, &value, true, limits).ok(), "invalid access JSON");
  // Re-establish directory durability after an interrupted rename before
  // reporting a committed receipt or installing a recovered policy.
  if (durable)
    Check(fsync(fd.Get()) == 0 && fsync(parent.Get()) == 0,
          "access commit unconfirmed");
  return value;
}

void CreateProposal(const std::string& name, const std::string& raw) {
  const auto path = fs::absolute(name).lexically_normal();
  auto parent = Parent(path);
  OwnedFd fd(openat(parent.Get(), path.filename().c_str(),
                    O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                    0600));
  Check(fd.Get() >= 0 &&
            write(fd.Get(), raw.data(), raw.size()) == ssize_t(raw.size()) &&
            fsync(fd.Get()) == 0 && fsync(parent.Get()) == 0,
        "cannot create private proposal");
}

namespace {
// Policy history can exceed the Guardian IPC frame budget. Use the same
// validated access representation as the packaged ingress without enlarging
// the control protocol or exposing the history in CLI output.
std::string WithPolicy(const Json& head, const AccessPolicy& policy) {
  auto bytes = Encode(head);
  bytes.pop_back();
  bytes += ",\"policy\":" + EncodeAccess(policy) + "}";
  Check(bytes.size() <= ingress::kAccessPolicyBytes,
        "access document too large");
  return bytes;
}

Json Summary(const AccessPolicy& policy) {
  ingress::ClientAccess access;
  Check(access.Configure(policy).ok(), "invalid access policy");
  return access.Describe();
}

std::string Fingerprint(const Settings& s, const Record& record) {
  return Digest(s.id + "/" + s.access_id + "/" + s.ingress_sha256 + "/" +
                AccessPolicyDigest(record.policy) + "/" +
                Encode(record.receipts));
}

void Commit(const Settings& s, const Record& record) {
  auto head = Object({{"format", String(kStore)},
                      {"service_id", String(s.id)},
                      {"state_identity", String(s.access_id)},
                      {"receipts", record.receipts},
                      {"sha256", String(Fingerprint(s, record))}});
  WriteAccessRecord(s, WithPolicy(head, record.policy));
}

Record LoadRecord(const Settings& s) {
  Check(!s.access_id.empty(), "managed access required");
  const auto value = ReadPrivate(s.directory + "/native-access.json", true);
  Record record;
  Check(w::HasKeys(value, {"format", "service_id", "state_identity", "receipts",
                           "policy", "sha256"}) &&
            Text(value, "format") == kStore &&
            Text(value, "service_id") == s.id &&
            Text(value, "state_identity") == s.access_id &&
            ingress::ParseAccessValue(*value.Find("policy"), &record.policy)
                .ok() &&
            !record.policy.key_owners.contains(s.internal_key_hash),
        "invalid native access store");
  record.receipts = *value.Find("receipts");
  const auto& receipts = record.receipts.array;
  Check(record.receipts.IsArray() &&
            receipts.size() ==
                std::min<uint64_t>(kReceipts, record.policy.revision) &&
            Text(value, "sha256") == Fingerprint(s, record),
        "access store integrity error");
  std::set<std::string> seen;
  auto revision = record.policy.revision - receipts.size();
  for (const auto& row : receipts) {
    Check(w::HasKeys(row,
                     {"id", "request_sha256", "policy_sha256", "revision"}) &&
              AccessUuid(Text(row, "id")) &&
              seen.insert(Text(row, "id")).second &&
              AccessHash(Text(row, "request_sha256")) &&
              AccessHash(Text(row, "policy_sha256")) &&
              Integer(row, "revision") == ++revision,
          "invalid access receipt chain");
  }
  Check(receipts.empty() || Text(receipts.back(), "policy_sha256") ==
                                AccessPolicyDigest(record.policy),
        "access receipt mismatch");
  return record;
}

void Transition(const Settings& s, const AccessPolicy& prior,
                const AccessPolicy& next) {
  ingress::ClientAccess access;
  if (next.clients.size() > prior.clients.size())
    CheckLimitSlots(s, next.clients, true);
  Check(next.clients.size() >= prior.clients.size() &&
            !next.key_owners.contains(s.internal_key_hash) &&
            access.Configure(prior).ok() &&
            access.Replace(next, prior.revision).ok(),
        "credential transition rejected");
}

Json Receipt(Json row, bool replayed) {
  row.object.emplace_back("durable", Boolean(true));
  row.object.emplace_back("replayed", Boolean(replayed));
  return row;
}
}  // namespace

bool AccessUuid(std::string_view text) {
  if (text.size() != 36) return false;
  for (size_t i = 0; i < text.size(); ++i) {
    const bool dash = i == 8 || i == 13 || i == 18 || i == 23;
    if (dash ? text[i] != '-' : !Hex(text[i])) return false;
  }
  return true;
}

bool AccessHash(std::string_view text) {
  return text.size() == 64 && std::all_of(text.begin(), text.end(), Hex);
}

std::string EncodeAccess(const AccessPolicy& policy) {
  Check(ValidateAccessPolicy(policy).ok(), "invalid credential snapshot");
  Json clients;
  clients.type = Json::Type::kArray;
  for (const auto& client : policy.clients) {
    Json keys;
    keys.type = Json::Type::kArray;
    for (const auto& key : client.key_sha256) keys.array.push_back(String(key));
    clients.array.push_back(
        Object({{"id", String(client.id)}, {"key_sha256", keys}}));
  }
  auto bytes = Encode(Object({{"version", Unsigned(1)},
                              {"revision", Unsigned(policy.revision)},
                              {"clients", clients}}));
  bytes.pop_back();
  bytes += ",\"key_owners\":{";
  // Validated IDs and lowercase SHA-256 contain no JSON metacharacters.
  for (const auto& [hash, id] : policy.key_owners) {
    if (bytes.back() != '{') bytes += ',';
    bytes += "\"" + hash + "\":\"" + id + "\"";
  }
  return bytes + "}}";
}

void InitializeAccess(const Settings& s) {
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(),
        "cannot identify access initializer");
  auto input = LoadIngress(s, self.identity, 1);
  Record record;
  for (const auto& client : input.config.clients) {
    const auto hash = ingress::AccessKeyDigest(client.key);
    record.policy.clients.push_back({client.id, {hash}});
    record.policy.key_owners.emplace(hash, client.id);
  }
  Check(ValidateAccessPolicy(record.policy).ok(), "invalid bootstrap clients");
  Commit(s, record);
}

AccessPolicy ReadAccess(const Settings& s) {
  auto lock = Lock(s, "access.lock", true);
  return LoadRecord(s).policy;
}

Json DescribeAccess(const Settings& s, const std::string& request) {
  Check(request.empty() || AccessUuid(request), "invalid access request id");
  Json status =
      Object({{"service_id", String(s.id)},
              {"request_id", request.empty() ? Json{} : String(request)}});
  Json receipt, durable;
  try {
    auto lock = Lock(s, "access.lock", true);
    auto record = LoadRecord(s);
    durable = Summary(record.policy);
    for (const auto& row : record.receipts.array)
      if (Text(row, "id") == request) receipt = row;
  } catch (const std::exception&) {
    // Still query the live gateway when the durable state is unavailable.
  }
  status.object.emplace_back(
      "durable_error",
      String(durable.IsNull() ? "credential_state_unknown" : ""));
  status.object.emplace_back("durable", std::move(durable));
  status.object.emplace_back("receipt", std::move(receipt));
  return status;
}

Json ProposeAccess(const Settings& s, const std::string& keys,
                   const std::string& path, const std::string& request_id) {
  Check(AccessUuid(request_id), "invalid access request id");
  const auto input = ReadPrivate(keys);
  const auto prior = ReadAccess(s);
  const auto* rows = input.GetArray("clients");
  Check(w::HasKeys(input, {"version", "clients"}) &&
            Integer(input, "version") == 1 && rows &&
            rows->array.size() >= prior.clients.size() &&
            rows->array.size() <= ingress::kAccessClients,
        "need complete client slots");
  AccessPolicy next;
  next.revision = prior.revision + 1;
  next.key_owners = prior.key_owners;
  for (const auto& row : rows->array) {
    const auto* raw = row.GetArray("api_keys");
    Check(w::HasKeys(row, {"id", "api_keys"}) && raw &&
              raw->array.size() <= ingress::kAccessKeysPerClient,
          "invalid credential row");
    ingress::AccessClient client{Text(row, "id"), {}};
    for (const auto& key : raw->array) {
      Check(key.IsString(), "invalid credential type");
      const auto hash = ingress::AccessKeyDigest(key.str);
      Check(!hash.empty() && hash != s.internal_key_hash &&
                next.key_owners.emplace(hash, client.id).first->second ==
                    client.id,
            "credential key or ownership rejected");
      client.key_sha256.push_back(hash);
    }
    next.clients.push_back(std::move(client));
  }
  Transition(s, prior, next);
  const auto head = Object({{"format", String(kProposal)},
                            {"service_id", String(s.id)},
                            {"state_identity", String(s.access_id)},
                            {"request_id", String(request_id)},
                            {"expected_revision", Unsigned(prior.revision)}});
  CreateProposal(path, WithPolicy(head, next));
  return Object({{"proposed", Boolean(true)},
                 {"request_id", String(request_id)},
                 {"expected_revision", Unsigned(prior.revision)},
                 {"candidate", Summary(next)},
                 {"committed", Boolean(false)},
                 {"live_applied", Boolean(false)}});
}

Json ApplyAccess(const Settings& s, const std::string& path) {
  const auto proposal = ReadPrivate(path);
  AccessPolicy next;
  Check(w::HasKeys(proposal, {"format", "service_id", "state_identity",
                              "request_id", "expected_revision", "policy"}) &&
            Text(proposal, "format") == kProposal &&
            Text(proposal, "service_id") == s.id &&
            Text(proposal, "state_identity") == s.access_id &&
            ingress::ParseAccessValue(*proposal.Find("policy"), &next).ok(),
        "invalid credential proposal or identity");
  const auto id = Text(proposal, "request_id");
  const auto expected = Integer(proposal, "expected_revision");
  Check(AccessUuid(id) && next.revision == expected + 1,
        "invalid credential proposal revision");
  const auto request =
      Digest(std::to_string(expected) + "/" + EncodeAccess(next));
  auto lock = Lock(s, "access.lock");
  auto record = LoadRecord(s);
  auto& rows = record.receipts.array;
  for (const auto& row : rows) {
    if (Text(row, "id") != id) continue;
    Check(Text(row, "request_sha256") == request,
          "credential idempotency conflict");
    return Receipt(row, true);
  }
  Check(record.policy.revision == expected, "credential revision conflict");
  Transition(s, record.policy, next);
  auto row = Object({{"id", String(id)},
                     {"request_sha256", String(request)},
                     {"revision", Unsigned(next.revision)},
                     {"policy_sha256", String(AccessPolicyDigest(next))}});
  if (rows.size() == kReceipts) rows.erase(rows.begin());
  rows.push_back(row);
  record.policy = std::move(next);
  Commit(s, record);
  return Receipt(row, false);
}
}  // namespace q4t::service::native
