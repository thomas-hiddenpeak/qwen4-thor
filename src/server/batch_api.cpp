#include "q4t/server/batch_api.h"

#include "object_protocol.h"
#include "q4t/server/application_query.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_state.h"
#include "q4t/server/stored_write.h"
#include "stored_read.h"

namespace q4t::server {
namespace {
using namespace object_detail;
ObjectReply Invalid(std::string message, std::string param) {
  auto reply = Error(400, "invalid_request", std::move(message));
  reply.value = Object({{"param", String(std::move(param))}});
  return reply;
}
}  // namespace

ObjectReply HandleBatchRequest(ObjectStore& objects, BatchJobs* jobs,
                               std::string_view method, std::string_view target,
                               const std::string& body,
                               const ClientIdentity& client,
                               const BinaryAccess& access, bool sdk_retry,
                               std::string_view write_key) {
  constexpr std::string_view root = "/v1/batches";
  if (!IsBatchTarget(target) || target.find('#') != target.npos)
    return Error(404, "route_not_found", "Batch route not found");
  const auto split = target.find('?');
  auto path = target.substr(0, split);
  const bool collection = path == root;
  bool cancel = false;
  std::string id;
  if (!collection) {
    path.remove_prefix(root.size() + 1);
    const auto slash = path.find('/');
    id = path.substr(0, slash);
    if (!ValidApplicationId(id) ||
        (slash != path.npos && path.substr(slash) != "/cancel"))
      return Error(404, "route_not_found", "Batch route not found");
    cancel = slash != path.npos;
  }
  if (!BatchMethodAllowed(method, target)) {
    auto reply = Error(405, "method_not_allowed", "Method not allowed");
    reply.value = Object({{"param", String("method")},
                          {"allow", String(collection ? "GET, POST"
                                           : cancel   ? "POST"
                                                      : "GET")}});
    return reply;
  }
  if (!client.Allowed())
    return Error(503, "object_scope_unavailable",
                 "Authenticated application state unavailable");
  const auto scope = client.Scoped() ? "client:" + std::string(client.Id())
                                     : "local:anonymous";
  if (access.scope != scope)
    return Error(403, "object_scope_mismatch", "Batch client changed");
  auto query = ParseApplicationQuery(
      split == target.npos ? "" : target.substr(split + 1));
  if (!query.ok()) return query;
  if (!(collection && method == "GET") && !query.value.object.empty())
    return Invalid("Query not allowed here", "query");
  if (method == "GET" && !body.empty())
    return Invalid("Body not allowed here", "body");
  BatchState batches(objects);
  if (method == "GET")
    return collection ? batches.List(access, query.value)
                      : batches.Retrieve(access, id);
  Json request = Object();
  if (!(cancel && body.empty())) {
    const auto parsed = io::ParseJson(body, &request, true, kRequestJsonLimits);
    if (!parsed) return Invalid(parsed.message(), "body");
  }
  if (cancel) {
    std::string param;
    const auto checked = InputFields(request, {}, &param);
    if (!checked) return Invalid(checked.message(), param);
    // Cancellation remains available during auxiliary executor degradation.
    return jobs ? jobs->Cancel(access, id) : batches.Cancel(access, id);
  }
  StoredWrite write;
  auto prepared = write.Prepare(write_key, root, request);
  if (!prepared.ok()) return prepared;
  // A lookup must work after deletion of the original input File, while
  // the queue is full, and when only the durable store is available.
  auto lookup = [&]() -> std::optional<ObjectReply> {
    auto receipt = write.Find(
        objects, {access.scope, access.deadline, access.cancelled});
    if (!receipt || !receipt->ok()) return receipt;
    const auto id = receipt->value.GetString("resource_id");
    const auto* items = receipt->value.GetArray("item_ids");
    if (!items || !items->array.empty() || !id.starts_with("batch_") ||
        id.size() != 38 || !ValidApplicationId(id))
      return Error(503, "stored_write_receipt_invalid",
                   "Stored Batch receipt is inconsistent");
    auto result = batches.Retrieve(access, id);
    if (result.http_status == 404)
      return Error(409, "stored_result_unavailable",
                   "The original Batch is no longer available");
    return result;
  };
  if (auto prior = lookup()) return std::move(*prior);
  if (sdk_retry) return responses_detail::StoredWriteReplay();
  BatchCreate options;
  const auto parsed = ParseBatchCreate(request, &options);
  if (!parsed.ok()) return parsed;
  if (!jobs)
    return Error(503, "batch_executor_unavailable",
                 "Batch executor unavailable");
  auto result = jobs->Submit(access, options, client, &write);
  // Submit has already released a losing reservation. Never enqueue again
  // or free the original owner's slot on an indeterminate commit.
  if (write.Enabled() && !result.ok() && !result.commit_unknown &&
      (result.code == "object_revision_conflict" ||
       result.code == "batch_job_capacity")) {
    if (auto prior = lookup()) return std::move(*prior);
  }
  return result;
}
}  // namespace q4t::server
