#include "q4t/server/stored_write.h"

#include <ctime>
#include <unordered_set>
#include <utility>

#include "file_write.h"
#include "object_protocol.h"
#include "q4t/server/files.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_state.h"
#include "q4t/server/uploads.h"
#include "stored_read.h"

namespace q4t::server {
namespace {
using namespace object_detail;

ObjectReply InvalidReceipt() {
  return Error(503, "stored_write_receipt_invalid",
               "Stored write receipt is inconsistent");
}

ObjectReply ReadReceipt(ObjectStore& objects, const StateAccess& access,
                        const std::string& key_id) {
  ObjectRequest request;
  request.scope = access.scope;
  request.kind = ObjectKind::kToolRun;
  request.id = key_id;
  return objects.Execute(request, access.deadline, access.cancelled);
}

std::string KeyId(std::string_view key) {
  return "storedkey_" + Digest(key);
}

StateAccess State(const BinaryAccess& access) {
  return {access.scope, access.deadline, access.cancelled};
}
}  // namespace

bool StoredWrite::ValidReceipt(const Json& data) {
  const auto* ids = data.GetArray("item_ids");
  const auto* hash = data.Find("request_sha256");
  if (!data.IsObject() || data.object.size() != 4 ||
      data.GetString("format") != kFormat ||
      !ValidId(data.GetString("resource_id")) || !hash || !hash->IsString() ||
      hash->str.size() != 64 ||
      hash->str.find_first_not_of("0123456789abcdef") != std::string::npos ||
      !ids || ids->array.size() > 20)
    return false;
  std::unordered_set<std::string_view> unique;
  for (const auto& item : ids->array)
    if (!item.IsString() || !ValidId(item.str) ||
        !unique.insert(item.str).second)
      return false;
  return true;
}

ObjectReply StoredWrite::Prepare(std::string_view key, std::string_view target,
                                 Json& input) {
  *this = {};
  // A body field also fails closed on older engines and when an intermediary
  // strips the key. The original request identity excludes this flag alone.
  if (const auto* flag = input.Find("q4t_replay_only")) {
    if (!flag->IsBool() || !flag->boolean || key.empty()) {
      auto error = Error(400, "invalid_request",
                         "q4t_replay_only requires true and Idempotency-Key");
      error.value = Object({{"param", String("q4t_replay_only")}});
      return error;
    }
    replay_only_ = true;
    std::erase_if(input.object, [](const auto& field) {
      return field.first == "q4t_replay_only";
    });
  }
  if (key.empty()) return {};
  std::string identity;
  auto status = InputValueIdentity(input, &identity, 400000);
  if (!status) return Error(400, "invalid_request", status.message());
  // All operations share one key space per authenticated owner.
  // Include the item projection query, since it affects what is returned.
  request_sha256_ = Digest(Digest(target) + identity);
  key_id_ = KeyId(key);
  return {};
}

ObjectReply StoredWrite::PinFile(ObjectStore& objects,
                                 const BinaryAccess& access,
                                 const std::string& id, BinaryRead* read,
                                 int pin_seconds) const {
  // Pinning an immutable File also changes its revision. Concurrent readers
  // can collide before the winner even reaches the receipt transaction.
  // Retry only the rejected pin, within the original request deadline.
  constexpr int kMaxAttempts = 8;
  for (int attempt = 1;; ++attempt) {
    auto result = Files(objects).Open(access, id, read, nullptr,
                                      kBinaryMaxBytes, pin_seconds);
    if (!Enabled() || result.code != "object_revision_conflict" ||
        result.commit_unknown || !read || !read->id.empty() ||
        attempt == kMaxAttempts)
      return result;
  }
}

std::optional<ObjectReply> StoredWrite::Find(ObjectStore& objects,
                                             const StateAccess& access,
                                             std::string_view id) const {
  if (!Enabled()) return std::nullopt;
  auto result = ReadReceipt(objects, access, key_id_);
  if (result.http_status == 404) {
    if (replay_only_) return responses_detail::StoredWriteReplay();
    return std::nullopt;
  }
  if (!result.ok()) return result;
  const auto* data = result.value.Find("data");
  const auto created = result.value.GetInt("created_at");
  const auto expires = result.value.GetInt("expires_at");
  if (!data || !ValidReceipt(*data) || created <= 0 || expires <= created ||
      expires - created > kReceiptSeconds)
    return InvalidReceipt();
  // An unrelated unknown record can defer physical collection for this owner.
  if (expires <= std::time(nullptr))
    return responses_detail::StoredWriteReplay();
  if (data->GetString("request_sha256") != request_sha256_)
    return Error(409, "idempotency_key_conflict",
                 "This key already identifies a different stored write");
  if (!id.empty() && data->GetString("resource_id") != id)
    return InvalidReceipt();
  auto receipt = std::move(Field(result.value, "data"));
  result.value = std::move(receipt);
  return result;
}

ObjectRequest StoredWrite::Receipt(const StateAccess& access,
                                   const std::string& id,
                                   std::span<const Json> items) const {
  auto ids = Array();
  for (const auto& item : items)
    ids.array.emplace_back(String(item.GetString("id")));
  ObjectRequest record;
  record.operation = ObjectOperation::kPut;
  record.kind = ObjectKind::kToolRun;
  record.scope = access.scope;
  record.id = key_id_;
  record.ttl_seconds = kReceiptSeconds;
  record.data = Object({{"format", String(kFormat)},
                        {"request_sha256", String(request_sha256_)},
                        {"resource_id", String(id)},
                        {"item_ids", std::move(ids)}});
  return record;
}

ObjectReply StoredWrite::Commit(ObjectStore& objects, const StateAccess& access,
                                ObjectRequest write,
                                std::span<const Json> items) const {
  if (replay_only_) return responses_detail::StoredWriteReplay();
  if (!Enabled())
    return objects.Execute(write, access.deadline, access.cancelled);
  auto marker = Receipt(access, write.id, items);
  const ObjectRequest mutations[] = {std::move(write), std::move(marker)};
  auto result =
      objects.ExecuteBatch(mutations, access.deadline, access.cancelled);
  if (!result.ok()) return result;
  const auto* values = result.value.GetArray("data");
  if (!values || values->array.size() != 2)
    return Error(503, "stored_write_receipt_invalid",
                 "Invalid stored write transaction receipt", true);
  auto first = std::move(Field(result.value, "data").array.front());
  result.value = std::move(first);
  return result;
}

ObjectReply FileWrite::BeginMultipart(uint64_t max_bytes) {
  hash_.emplace(max_bytes);
  if (lookup_) return {};
  auto receipt = ReadReceipt(objects_, State(access_), KeyId(key_));
  if (receipt.http_status == 404) return {};
  if (!receipt.ok()) return receipt;
  // This is only a staging decision. Re-read the receipt and check its
  // owner, expiration and full request identity after the last byte.
  lookup_ = true;
  return {};
}

Status FileWrite::Add(std::string_view data) {
  return hash_->Add({reinterpret_cast<const uint8_t*>(data.data()),
                     data.size()});
}

ObjectReply FileWrite::Bind(std::string_view path, Json& fields) {
  if (key_.empty()) return responses_detail::StoredWriteReplay();
  path_ = path;
  if (hash_) {
    Set(&fields, "bytes", Number(hash_->bytes()));
    Set(&fields, "sha256", String(trace::HexDigest(hash_->Snapshot())));
  }
  return write_.Prepare(key_, path, fields);
}

std::optional<ObjectReply> FileWrite::Replay() const {
  auto prior = write_.Find(objects_, State(access_));
  if (!prior && lookup_) return responses_detail::StoredWriteReplay();
  if (!prior || !prior->ok()) return prior;
  const auto* items = prior->value.GetArray("item_ids");
  if (!items || !items->array.empty()) return InvalidReceipt();
  const auto id = prior->value.GetString("resource_id");
  ObjectReply result;
  if (path_ == "/v1/files") {
    if (!id.starts_with("file_") || id.size() != 37) return InvalidReceipt();
    result = Files(objects_).Retrieve(access_, id);
  } else if (path_ == "/v1/uploads") {
    if (!id.starts_with("upload_") || id.size() != 39) return InvalidReceipt();
    result = Uploads(objects_).Retrieve(access_, id);
  } else {
    if (!path_.starts_with("/v1/uploads/") || !path_.ends_with("/parts") ||
        !id.starts_with("part_") || id.size() != 37)
      return InvalidReceipt();
    const auto upload = path_.substr(12, path_.size() - 12 - 6);
    result = Uploads(objects_).RetrievePart(access_, upload, id);
  }
  if (result.http_status == 404)
    return Error(409, "stored_result_unavailable",
                 "The original file or upload is no longer available");
  return result;
}

ObjectRequest FileWrite::Receipt(const std::string& id) const {
  return write_.Receipt(State(access_), id);
}

ObjectReply FileWrite::Commit(ObjectRequest root) const {
  if (lookup_) return responses_detail::StoredWriteReplay();
  return write_.Commit(objects_, State(access_), std::move(root));
}
}  // namespace q4t::server
