#include "q4t/server/stored_write.h"

#include <utility>

#include "object_protocol.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_state.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr int64_t kReceiptSeconds = 24 * 60 * 60;
constexpr char kFormat[] = "q4t.stored.write.v1";

ObjectReply InvalidReceipt() {
  return Error(503, "stored_write_receipt_invalid",
               "Stored write receipt is inconsistent");
}
}  // namespace

ObjectReply StoredWrite::Prepare(std::string_view key, std::string_view target,
                                 const Json& input) {
  *this = {};
  if (key.empty()) return {};
  std::string identity;
  auto status = InputValueIdentity(input, &identity, 400000);
  if (!status) return Error(400, "invalid_request", status.message());
  // All four operations share one key space per authenticated owner.
  // Include the item projection query, since it affects what is returned.
  request_sha256_ = Digest(Digest(target) + identity);
  key_id_ = "storedkey_" + Digest(key);
  return {};
}

std::optional<ObjectReply> StoredWrite::Find(ObjectStore& objects,
                                             const StateAccess& access,
                                             std::string_view id) const {
  if (!Enabled()) return std::nullopt;
  ObjectRequest request;
  request.scope = access.scope;
  request.kind = ObjectKind::kToolRun;
  request.id = key_id_;
  auto result = objects.Execute(request, access.deadline, access.cancelled);
  if (result.http_status == 404) return std::nullopt;
  if (!result.ok()) return result;
  const auto* data = result.value.Find("data");
  if (!data || data->GetString("format") != kFormat ||
      !ValidId(data->GetString("resource_id")) ||
      data->GetString("request_sha256").size() != 64 ||
      !data->GetArray("item_ids") ||
      data->GetArray("item_ids")->array.size() > 20)
    return InvalidReceipt();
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
                                ObjectRequest write) const {
  if (!Enabled())
    return objects.Execute(write, access.deadline, access.cancelled);
  auto marker = Receipt(access, write.id);
  const ObjectRequest mutations[] = {std::move(write), std::move(marker)};
  auto result =
      objects.ExecuteBatch(mutations, access.deadline, access.cancelled);
  if (!result.ok()) return result;
  const auto* values = result.value.GetArray("data");
  if (!values || values->array.size() != 2)
    return Error(503, "stored_write_receipt_invalid",
                 "Invalid metadata transaction receipt", true);
  auto first = std::move(Field(result.value, "data").array.front());
  result.value = std::move(first);
  return result;
}
}  // namespace q4t::server
