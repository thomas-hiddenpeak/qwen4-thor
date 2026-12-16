#include "q4t/server/chat_storage.h"

#include <algorithm>
#include <array>
#include <ctime>
#include <optional>
#include <span>

#include "object_protocol.h"
#include "q4t/server/application_query.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/http_request.h"
#include "q4t/server/http_response.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_execution.h"
#include "stored_read.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr std::string_view kRoot = "/v1/chat/completions";

ObjectReply Invalid(std::string message, std::string param) {
  auto result = Error(400, "invalid_request", std::move(message));
  result.value = Object({{"param", String(std::move(param))}});
  return result;
}
ObjectReply Result(Json value) {
  ObjectReply result;
  result.value = std::move(value);
  return result;
}
ObjectReply StateError() {
  return Error(503, "chat_state_invalid", "Stored completion is inconsistent");
}
ObjectRequest Request(ObjectOperation operation, const std::string& id,
                      const StateAccess& access) {
  ObjectRequest request;
  request.operation = operation;
  request.kind = ObjectKind::kChat;
  request.id = id;
  request.scope = access.scope;
  return request;
}
Json Page(Json values, bool more) {
  auto first = values.array.empty()
                   ? Json()
                   : String(values.array.front().GetString("id"));
  auto last = values.array.empty()
                  ? Json()
                  : String(values.array.back().GetString("id"));
  // A JSON initializer list copies every element, including both versions
  // of the media. Move the array into the envelope instead.
  auto page = Object({{"object", String("list")},
                      {"data", Json()},
                      {"first_id", std::move(first)},
                      {"last_id", std::move(last)},
                      {"has_more", Boolean(more)}});
  Set(&page, "data", std::move(values));
  return page;
}
// Raw image bytes were validated at admission. Recognize their base64 magic
// prefixes to expose a usable data URI without decoding or fetching at read.
std::string_view InlineImageMime(std::string_view url) {
  if (url.starts_with("iVBORw0KGgo")) return "image/png";
  if (url.starts_with("/9j/")) return "image/jpeg";
  if (url.starts_with("R0lGOD")) return "image/gif";
  if (url.starts_with("UklGR")) return "image/webp";
  return {};
}

bool NeedsPartProjection(const Json& part) {
  if (!part.Has("type") || part.Has("video_frames")) return true;
  const auto* image = part.Find("image_url");
  if (!image) return false;
  const auto* url = image->Find("url");
  return image->IsString() || (url && !InlineImageMime(url->str).empty());
}

Json StoredImageUrl(Json image) {
  if (image.IsString()) image = Object({{"url", std::move(image)}});
  auto& url = Field(image, "url").str;
  const auto mime = InlineImageMime(url);
  if (!mime.empty()) url.insert(0, "data:" + std::string(mime) + ";base64,");
  return image;
}

Json StoredText(const Json& parts) {
  std::string text;
  bool has_text = false;
  for (const auto& part : parts.array) {
    const auto* value = part.Find("text");
    if (!value || !value->IsString()) continue;
    text += value->str;
    has_text = true;
  }
  return has_text ? String(std::move(text)) : Json();
}

ObjectReply SavePressure() {
  return Error(503, "chat_save_memory_exhausted",
               "Insufficient memory to save the Chat completion");
}

// A short wire input can contain thousands of nodes. Each stored row also
// holds a generated ID, extra fields and the concatenated text of its parts.
// Measure the original public input, never the expanded model prompt.
ReadFootprint SaveInputCost(const Json& request) {
  ReadFootprint cost;
  if (const auto* metadata = request.Find("metadata")) cost.Add(*metadata);
  if (const auto* rows = request.GetArray("messages")) {
    cost.Add(*rows);
    cost.tree += rows->array.size() * (8 * sizeof(Json) + 128);
    cost.wire += rows->array.size() * 160;
    for (const auto& row : rows->array) {
      const auto* parts = row.GetArray("content");
      if (!parts) continue;
      for (const auto& part : parts->array) {
        const auto* text = part.Find("text");
        if (!text || !text->IsString()) continue;
        cost.tree += 2 * text->str.size();
        cost.wire += MeasureInputJson(*text).encoded;
      }
    }
  } else if (const auto* prompt = request.Find("prompt")) {
    cost.Add(*prompt);
  }
  return cost;
}

const Json* RefusalPart(const Json& part, bool assistant) {
  if (!assistant || part.GetString("type") != "refusal") return nullptr;
  const auto* value = part.Find("refusal");
  return value && value->IsString() ? value : nullptr;
}

bool NeedsProjection(const Json& parts, bool assistant) {
  return std::any_of(
      parts.array.begin(), parts.array.end(), [assistant](const Json& part) {
        return RefusalPart(part, assistant) || NeedsPartProjection(part);
      });
}

// A short object IPC reply can grow past the small-read exemption when
// we keep the original parts alongside their SDK-compatible projection.
// Count only the requested slice, before making any of those copies.
bool ReservePage(std::span<const Json> rows, OptionalMemoryLease& lease) {
  // List envelope and two bounded message IDs. The source is a single
  // object-store frame (<=64 MiB), with at most 100 rows in this slice.
  uint64_t wire = 384, tree = rows.size() * sizeof(Json);
  for (const auto& row : rows) {
    const auto raw = MeasureInputJson(row);
    wire += raw.encoded + 1;
    tree += raw.capacity;
    const auto* parts = row.GetArray("content_parts");
    if (!parts ||
        !NeedsProjection(*parts, row.GetString("role") == "assistant"))
      continue;
    const auto copy = MeasureInputJson(*parts);
    // Retain the original and budget the visible parts, including an
    // image wrapper and an optional data URI prefix per expanded frame.
    size_t entries = 0;
    for (const auto& part : parts->array) {
      const auto* frames = part.GetArray("video_frames");
      entries += frames ? frames->array.size() : 1;
    }
    wire += copy.encoded + 64 + 96 * entries;
    tree += copy.capacity + (entries * 8 + 4) * sizeof(Json);
  }
  // Allow for escaping, string growth, nested serialization temporaries
  // and the fixed-length HTTP response. This is an admission estimate.
  return wire <= (64U << 10) || lease.Acquire(tree + 6 * wire);
}

// The object worker accounts for one IPC reply at a time. The HTTP response
// outlives it and can contain selected completions from many such replies.
class CompletionRead {
 public:
  explicit CompletionRead(OptionalMemoryLease* lease) : lease_(lease) {
    if (!lease_) {
      if (auto budget = OptionalMemoryBudget::Service())
        lease_ = &local_.emplace(budget);
    }
  }

  bool Admit(uint64_t wire, uint64_t tree) {
    constexpr uint64_t kSmall = 64U << 10;
    return !lease_ || (wire <= kSmall && tree <= kSmall) ||
           lease_->GrowGuardedTo(tree + 6 * wire);
  }

 private:
  std::optional<OptionalMemoryLease> local_;
  OptionalMemoryLease* lease_;
};

ObjectReply CompletionPressure() {
  return Error(503, "chat_page_memory_exhausted",
               "Insufficient memory to prepare stored completions");
}

// Project on read so existing records keep their IDs and original disk bytes.
// A video has no stored-message wire type. Its frames appear in source order;
// original_content_parts retains grouping, timestamps and source spellings.
Json PublicStoredMessage(Json message) {
  const auto* parts = message.GetArray("content_parts");
  const bool assistant = message.GetString("role") == "assistant";
  if (!parts || !NeedsProjection(*parts, assistant)) return message;
  auto original = std::move(Field(message, "content_parts"));
  auto projected = Array();
  Json refusals;
  for (const auto& part : original.array) {
    if (const auto* value = RefusalPart(part, assistant)) {
      refusals.type = Json::Type::kString;
      refusals.str += value->str;
      continue;
    }
    if (const auto* frames = part.GetArray("video_frames")) {
      for (const auto& frame : frames->array)
        projected.array.push_back(
            Object({{"type", String("image_url")},
                    {"image_url", StoredImageUrl(frame)}}));
      if (const auto* marker = part.Find("prompt_cache_breakpoint");
          marker && !frames->array.empty())
        Set(&projected.array.back(), "prompt_cache_breakpoint", *marker);
      continue;
    }
    auto& item = projected.array.emplace_back(part);
    if (const auto* image = part.Find("image_url")) {
      Set(&item, "type", String("image_url"));
      Set(&item, "image_url", StoredImageUrl(*image));
    } else if (!part.Has("type") && part.Has("text")) {
      Set(&item, "type", String("text"));
    }
  }
  if (refusals.IsString()) {
    const auto* field = message.Find("refusal");
    if (!field || field->IsNull())
      Set(&message, "refusal", std::move(refusals));
    if (projected.array.empty()) projected = {};
  }
  Set(&message, "content", StoredText(original));
  Set(&message, "content_parts", std::move(projected));
  Set(&message, "original_content_parts", std::move(original));
  return message;
}
bool ValidOptions(const ChatListOptions& options, bool messages) {
  std::string param;
  return options.limit >= 1 && options.limit <= 100 &&
         (options.after.empty() || ValidId(options.after)) &&
         ValidateChatMetadata(options.metadata, &param).ok() &&
         (!messages || (options.model.empty() && options.metadata.IsNull()));
}
const Json* Completion(const Json& record) {
  const auto* data = record.Find("data");
  const auto* response = data ? data->Find("response") : nullptr;
  const auto* messages = data ? data->Find("messages") : nullptr;
  return data && data->GetInt("version") == 1 && response &&
                 response->GetString("object") == "chat.completion" &&
                 response->GetString("id") == record.GetString("id") &&
                 response->GetInt("created") == record.GetInt("created_at") &&
                 response->GetArray("choices") && messages &&
                 messages->IsArray()
             ? response
             : nullptr;
}
bool Matches(const Json& response, const ChatListOptions& options) {
  if (!options.model.empty() && response.GetString("model") != options.model)
    return false;
  const auto* metadata = response.Find("metadata");
  for (const auto& [key, expected] : options.metadata.object) {
    const auto* actual = metadata ? metadata->Find(key) : nullptr;
    if (!actual || !actual->IsString() || actual->str != expected.str)
      return false;
  }
  return true;
}
ObjectReply ParseOptions(const Json& query, bool messages,
                         ChatListOptions* options) {
  *options = {};
  Json metadata = Object();
  bool null_metadata = false;
  for (const auto& [key, value] : query.object) {
    if (key == "limit") {
      if (!IsInputInteger(value) || value.number < 1 || value.number > 100)
        return Invalid("limit must be in [1,100]", "limit");
      options->limit = value.AsInt();
    } else if (key == "after") {
      if (!value.IsString() || !ValidId(value.str))
        return Invalid("Invalid completion/message cursor", "after");
      options->after = value.str;
    } else if (key == "order") {
      if (!value.IsString() || (value.str != "asc" && value.str != "desc"))
        return Invalid("order must be asc or desc", "order");
      options->descending = value.str == "desc";
    } else if (!messages && key == "model") {
      if (!value.IsString() || value.str.empty())
        return Invalid("model requires a nonempty string", "model");
      options->model = value.str;
    } else if (!messages && key == "metadata") {
      // The official SDK serializes nullable query metadata as metadata=.
      if (!value.IsString() || !value.str.empty())
        return Invalid("metadata requires nested keys or an empty value",
                       "metadata");
      null_metadata = true;
    } else if (!messages && key.starts_with("metadata[") &&
               key.ends_with(']')) {
      Set(&metadata, key.substr(9, key.size() - 10), value);
    } else {
      return Invalid("Unsupported query field", key);
    }
  }
  if (null_metadata && !metadata.object.empty())
    return Invalid("Mixed null and object metadata encodings", "metadata");
  if (!metadata.object.empty()) options->metadata = std::move(metadata);
  std::string param;
  auto status = ValidateChatMetadata(options->metadata, &param);
  return status ? ObjectReply() : Invalid(status.message(), param);
}
}  // namespace

ObjectReply ReserveStoredChatInput(const Json& request,
                                   OptionalMemoryLease& memory) {
  if (!request.GetBool("store")) return {};
  const auto bytes = SaveInputCost(request).GuardedBytes();
  if (bytes && !memory.GrowGuardedTo(bytes)) return SavePressure();
  return {};
}

void SendChatStorageError(int fd, int status, const std::string& message,
                          std::string_view code) {
  const bool retryable =
      status == 408 || status == 409 || status == 429 || status >= 500;
  detail::SendError(fd, status, message,
                    {.suppress_automatic_retry = retryable}, code, "store");
}

bool RejectRetriedStoredChat(int fd, const Json& request) {
  const auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->ChatCreationRetry() || !request.GetBool("store"))
    return false;
  SendChatStorageError(fd, 409,
                       "Stored Chat may already have run. Check the original "
                       "completion by ID before resubmitting.",
                       "stored_chat_outcome_unknown");
  return true;
}

ObjectReply StoredChats::Save(const Json& request, const Json& response,
                              const StateAccess& access,
                              const Json& input_snapshots,
                              OptionalMemoryLease* memory) {
  ChatStorageOptions options;
  std::string param;
  auto status = ParseChatStorageOptions(request, &options, &param);
  if (status) status = ValidateSafetyIdentifier(request, &param);
  if (!status) return Invalid(status.message(), param);
  if (const auto* tier = request.Find("service_tier");
      tier && !tier->IsNull() &&
      (!tier->IsString() || !ValidServiceTier(tier->str)))
    return Invalid("invalid service tier preference", "service_tier");
  if (!options.store)
    return Invalid("Persistent completion requires store=true", "store");
  const auto* messages = request.Find("messages");
  const auto* prompt = request.Find("prompt");
  const auto id = response.GetString("id");
  const auto* created = response.Find("created");
  const auto* choices = response.GetArray("choices");
  if (!ValidId(id) || response.GetString("object") != "chat.completion" ||
      !created || !IsInputInteger(*created) || created->number <= 0 ||
      created->number > std::time(nullptr) || !choices ||
      choices->array.empty() ||
      (messages ? !messages->IsArray() || messages->array.size() > 4096
                : !prompt || !prompt->IsString()))
    return Invalid("Invalid generated completion or input messages", "store");
  for (const auto& choice : choices->array) {
    const auto finish = choice.GetString("finish_reason");
    const auto* message = choice.Find("message");
    if (!message || !message->IsObject() ||
        (finish != "stop" && finish != "length" && finish != "tool_calls" &&
         finish != "function_call" && finish != "content_filter"))
      return Invalid("Only complete generated choices can be stored", "store");
  }
  std::optional<OptionalMemoryLease> local;
  if (auto* lease = ReadLease(local, memory)) {
    auto cost = SaveInputCost(request);
    cost.Add(response);
    cost.Add(input_snapshots);
    const auto bytes = cost.GuardedBytes();
    // Headroom can fall during decoding, even without a larger claim.
    if (bytes && (!lease->GrowGuardedTo(bytes) ||
                  !lease->CheckRemaining(bytes)))
      return SavePressure();
  }
  Json prompt_messages;
  if (!messages) {
    prompt_messages = Array(
        {Object({{"role", String("user")}, {"content", *prompt}})});
    messages = &prompt_messages;
  }
  Json stored_messages = Array(), original_items = Array();
  stored_messages.array.reserve(messages->array.size());
  const bool bind = input_snapshots.IsArray() && !input_snapshots.array.empty();
  if (bind) original_items.array.reserve(messages->array.size());
  for (size_t index = 0; index < messages->array.size(); ++index) {
    auto message = messages->array[index];
    if (!message.IsObject())
      return Invalid("Invalid input message", "messages");
    Set(&message, "id", String(StoredChatMessageId(id, index)));
    if (bind) original_items.array.push_back(message);
    if (!message.Has("name")) Set(&message, "name", Json());
    const auto* content = message.Find("content");
    if (content && content->IsArray()) {
      auto parts = std::move(Field(message, "content"));
      Set(&message, "content", StoredText(parts));
      Set(&message, "content_parts", std::move(parts));
    } else {
      if (!content) Set(&message, "content", Json());
      Set(&message, "content_parts", Json());
    }
    stored_messages.array.push_back(std::move(message));
  }
  auto resource = response;
  Set(&resource, "metadata", options.metadata);
  auto write = Request(ObjectOperation::kPut, id, access);
  write.created_at = created->AsInt();
  write.data = Object({{"version", Number(1)}});
  Set(&write.data, "response", resource);
  Set(&write.data, "messages", std::move(stored_messages));
  Json attribution =
      Object({{"requested_service_tier",
               String(request.GetString("service_tier", "auto"))}});
  const auto safety = SafetyIdentifierDigest(request, access.scope);
  if (!safety.empty())
    Set(&attribution, "safety_identifier_sha256", String(safety));
  Set(&write.data, "request_attribution", std::move(attribution));
  if (!input_snapshots.IsNull()) {
    Json verified;
    auto checked =
        MergeInputSnapshots(input_snapshots, original_items, &verified);
    if (!checked.ok()) return checked;
    Set(&write.data, "input_snapshots", std::move(verified));
  }
  auto result = objects_.Execute(write, access.deadline, access.cancelled);
  if (!result.ok()) return result;
  result.value = std::move(resource);
  return result;
}

ObjectReply StoredChats::Read(const std::string& id,
                              const StateAccess& access) {
  auto result = objects_.Execute(Request(ObjectOperation::kGet, id, access),
                                 access.deadline, access.cancelled);
  if (!result.ok()) return result;
  if (!Completion(result.value)) return StateError();
  return result;
}
ObjectReply StoredChats::Retrieve(const std::string& id,
                                  const StateAccess& access,
                                  OptionalMemoryLease* page_memory) {
  CompletionRead memory(page_memory);
  auto result = Read(id, access);
  if (result.ok()) {
    // Read has validated ownership and the full envelope. Detach the
    // selected child before replacing its parent.
    auto& response = Field(Field(result.value, "data"), "response");
    const auto size = MeasureInputJson(response);
    if (!memory.Admit(size.encoded, size.capacity)) return CompletionPressure();
    auto selected = std::move(response);
    result.value = std::move(selected);
  }
  return result;
}
ObjectReply StoredChats::Update(const std::string& id, const Json& metadata,
                                const StateAccess& access,
                                OptionalMemoryLease* memory, bool sdk_retry,
                                const StoredWrite& key) {
  std::string param;
  auto status = ValidateChatMetadata(metadata, &param);
  if (!status) return Invalid(status.message(), param);
  auto result = Read(id, access);
  if (!result.ok()) return result;
  auto write = Request(ObjectOperation::kPut, id, access);
  write.expected_revision = result.value.GetInt("revision");
  // Updating metadata must not extend the original retention deadline.
  const auto expires = result.value.GetInt("expires_at");
  if (expires && expires <= std::time(nullptr))
    return Error(404, "object_not_found", "Object not found");
  auto receipt = key.Find(objects_, access, id);
  if (receipt && !receipt->ok()) return std::move(*receipt);
  if (sdk_retry && !receipt) return StoredWriteReplay();
  std::optional<OptionalMemoryLease> local;
  auto& data = Field(result.value, "data");
  auto admitted = AdmitStoredMetadata(data, metadata, ReadLease(local, memory));
  if (!admitted.ok()) return admitted;
  Set(&Field(data, "response"), "metadata", metadata);
  if (receipt) {
    // Only metadata is mutable. Reproduce the acknowledged value on a private
    // copy without reverting a subsequent writer's changes.
    auto response = std::move(Field(data, "response"));
    result.value = std::move(response);
    return result;
  }
  write.expires_at = expires;
  write.data = std::move(data);
  result = key.Commit(objects_, access, std::move(write));
  if (result.ok()) {
    if (!Completion(result.value)) return StateError();
    auto value = std::move(Field(Field(result.value, "data"), "response"));
    result.value = std::move(value);
  }
  return result;
}
ObjectReply StoredChats::Erase(const std::string& id,
                               const StateAccess& access) {
  auto result = objects_.Execute(Request(ObjectOperation::kErase, id, access),
                                 access.deadline, access.cancelled);
  if (result.ok())
    result.value = Object({{"id", String(id)},
                           {"deleted", Boolean(true)},
                           {"object", String("chat.completion.deleted")}});
  return result;
}
ObjectReply StoredChats::List(const ChatListOptions& options,
                              const StateAccess& access,
                              OptionalMemoryLease* page_memory) {
  if (!ValidOptions(options, false))
    return Invalid("Invalid list options", "query");
  auto request = Request(ObjectOperation::kList, "", access);
  request.limit = 100;
  request.after = options.after;
  request.descending = options.descending;
  CompletionRead memory(page_memory);
  Json items = Array();
  const size_t limit = options.limit;
  items.array.reserve(limit);
  size_t bytes = 0, tree = items.array.capacity() * sizeof(Json);
  for (;;) {
    auto result = objects_.Execute(request, access.deadline, access.cancelled);
    if (!result.ok()) return result;
    if (!result.value.GetArray("data")) return StateError();
    // Keep references into this single reply until the selected slice is
    // admitted. Get one budget observation per contributing batch.
    std::array<Json*, 100> selected;
    size_t count = 0;
    bool full = false;
    for (auto& row : Field(result.value, "data").array) {
      const auto* response = Completion(row);
      if (!response) return StateError();
      if (!Matches(*response, options)) continue;
      const auto size = MeasureInputJson(*response);
      const size_t total = items.array.size() + count;
      if (total == limit || (total && bytes + size.encoded > kMaxFrame / 2)) {
        full = true;
        break;
      }
      selected[count++] = &Field(Field(row, "data"), "response");
      bytes += size.encoded;
      tree += size.capacity - sizeof(Json);
    }
    if (count) {
      const auto wire = 384 + bytes + items.array.size() + count;
      if (!memory.Admit(wire, tree)) return CompletionPressure();
      for (size_t i = 0; i < count; ++i)
        items.array.push_back(std::move(*selected[i]));
    }
    if (full) return Result(Page(std::move(items), true));
    if (!result.value.GetBool("has_more"))
      return Result(Page(std::move(items), false));
    const auto cursor = result.value.GetString("last_id");
    if (cursor.empty() || cursor == request.after) return StateError();
    request.after = cursor;
  }
}
ObjectReply StoredChats::Messages(const std::string& id,
                                  const ChatListOptions& options,
                                  const StateAccess& access,
                                  OptionalMemoryLease* page_memory) {
  if (!ValidOptions(options, true))
    return Invalid("Invalid list options", "query");
  auto result = Read(id, access);
  if (!result.ok()) return result;
  auto& messages = Field(Field(result.value, "data"), "messages");
  if (options.descending)
    std::reverse(messages.array.begin(), messages.array.end());
  size_t index = 0;
  if (!options.after.empty()) {
    while (index < messages.array.size() &&
           messages.array[index].GetString("id") != options.after)
      ++index;
    if (index == messages.array.size())
      return Invalid("Message cursor not in this completion", "after");
    ++index;
  }
  auto selected = std::span(messages.array).subspan(index);
  selected = selected.first(std::min<size_t>(options.limit, selected.size()));
  std::optional<OptionalMemoryLease> local;
  if (!page_memory) {
    if (auto budget = OptionalMemoryBudget::Service())
      page_memory = &local.emplace(budget);
  }
  if (page_memory && !ReservePage(selected, *page_memory))
    return Error(503, "chat_page_memory_exhausted",
                 "Insufficient memory to prepare stored messages");
  Json page = Array();
  page.array.reserve(selected.size());
  for (auto& row : selected)
    page.array.push_back(PublicStoredMessage(std::move(row)));
  const bool more = index + selected.size() < messages.array.size();
  return Result(Page(std::move(page), more));
}

ObjectReply FinalizeStoredChat(ObjectStore* objects, const Json& request,
                               const std::string& response,
                               const StateAccess& access,
                               const Json& input_snapshots,
                               OptionalMemoryLease* memory) {
  ChatStorageOptions options;
  std::string param;
  auto status = ParseChatStorageOptions(request, &options, &param);
  if (!status) return Invalid(status.message(), param);
  std::optional<OptionalMemoryLease> parsing;
  if (options.store) {
    if (auto budget = OptionalMemoryBudget::Service()) {
      const HttpBodyBudget workspace(kMaxFrame, *budget,
                                     HttpBodyBudget::Policy::kApplication);
      // Match the value limit in object_detail::Parse.
      if (!workspace.ReserveJsonWorkspace(response, 2 * 1024 * 1024, parsing))
        return SavePressure();
    }
  }
  Json value;
  status = Parse(response, &value);
  if (!status) return StateError();
  if (options.store) {
    if (!objects)
      return Error(503, "object_scope_unavailable",
                   "Application state unavailable");
    return StoredChats(*objects).Save(request, value, access, input_snapshots,
                                      memory);
  }
  if (options.has_metadata) Set(&value, "metadata", options.metadata);
  return Result(std::move(value));
}

ObjectReply HandleStoredChatRequest(ObjectStore& objects,
                                    std::string_view method,
                                    std::string_view target,
                                    const std::string& body,
                                    const StateAccess& access,
                                    OptionalMemoryLease* page_memory,
                                    bool sdk_retry, std::string_view key) {
  const auto separator = target.find('?');
  const auto path = target.substr(0, separator);
  if (!IsStoredChatTarget(path))
    return Error(404, "route_not_found", "Stored chat route not found");
  const bool collection = path == kRoot;
  bool messages = false;
  std::string id;
  if (!collection) {
    auto suffix = path.substr(kRoot.size() + 1);
    const auto slash = suffix.find('/');
    id = suffix.substr(0, slash);
    if (!ValidId(id)) return Invalid("Invalid completion ID", "completion_id");
    if (slash != suffix.npos) {
      if (suffix.substr(slash) != "/messages")
        return Error(404, "route_not_found", "Stored chat route not found");
      messages = true;
    }
  }
  if ((collection || messages)
          ? method != "GET"
          : method != "GET" && method != "POST" && method != "DELETE") {
    auto result = Error(405, "method_not_allowed", "Method not allowed");
    result.value =
        Object({{"param", String("method")},
                {"allow", String(collection ? "GET, POST"
                                 : messages ? "GET"
                                            : "GET, POST, DELETE")}});
    return result;
  }
  if (method != "POST" && !body.empty())
    return Invalid("Body is not allowed", "body");
  const auto raw = separator == target.npos ? "" : target.substr(separator + 1);
  auto query =
      collection ? ParseMetadataFilterQuery(raw) : ParseApplicationQuery(raw);
  if (!query.ok()) return query;
  ChatListOptions options;
  if (collection || messages) {
    auto result = ParseOptions(query.value, messages, &options);
    if (!result.ok()) return result;
  } else if (!query.value.object.empty()) {
    return Invalid("Query is not allowed", "query");
  }
  StoredChats chats(objects);
  if (collection) return chats.List(options, access, page_memory);
  if (messages) return chats.Messages(id, options, access, page_memory);
  if (method == "GET") return chats.Retrieve(id, access, page_memory);
  if (method == "DELETE") return chats.Erase(id, access);
  Json request;
  auto status = io::ParseJson(body, &request, true, kSchemaJsonLimits);
  if (!status) return Invalid(status.message(), "body");
  StoredWrite write;
  auto ready = write.Prepare(key, target, request);
  if (!ready.ok()) return ready;
  std::string param;
  status = InputFields(request, {"metadata"}, &param);
  if (!status) return Invalid(status.message(), param);
  const auto* metadata = request.Find("metadata");
  if (!metadata) return Invalid("metadata is required", "metadata");
  return chats.Update(id, *metadata, access, page_memory, sdk_retry, write);
}
}  // namespace q4t::server
