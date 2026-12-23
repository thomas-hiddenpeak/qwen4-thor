#include "q4t/server/chat_storage.h"

#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <thread>
#include <sys/socket.h>
#include <unistd.h>

#include "q4t/server/application_routes.h"
#include "q4t/server/application_query.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_choices.h"
#include "q4t/server/chat_moderation.h"
#include "q4t/server/conversation_api.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/token_logprobs.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/stored_write.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
namespace fs = std::filesystem;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("fixture JSON");
  return value;
}
Json String(std::string text) {
  Json value;
  value.type = Json::Type::kString;
  value.str = std::move(text);
  return value;
}
void Set(Json* value, std::string name, Json item) {
  for (auto& [key, current] : value->object) {
    if (key == name) {
      current = std::move(item);
      return;
    }
  }
  value->object.emplace_back(std::move(name), std::move(item));
}
StateAccess Access(std::string scope = "client:a") {
  return {std::move(scope), Clock::now() + 5s, {}};
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s: %s\n", result.code.c_str(),
                 result.message.c_str());
  return result.ok();
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto root =
        fs::absolute(output ? output : ".q4t-work/chat-storage-host");
    fs::create_directories(root);
    auto name = (root / "stored-chat-XXXXXX").string();
    if (!mkdtemp(name.data())) throw std::runtime_error("fixture directory");
    options.directory = name + "/objects";
    options.restart_backoff_ms = 0;
  }
};
Json Input(std::string metadata = R"({"project":"q4t"})") {
  return Parse(
      R"({"store":true,"metadata":)" + metadata +
      R"(,"messages":[{"role":"user","name":"reader","content":"read project records"}]})");
}
Json Output(const std::string& id = "chatcmpl_test", int64_t age = 0) {
  return Parse(
      "{\"id\":\"" + id +
      "\",\"created\":" + std::to_string(std::time(nullptr) - age) +
      R"(,"object":"chat.completion","model":"q4t","choices":[{"index":0,"finish_reason":"stop","logprobs":null,"message":{"role":"assistant","content":"资料✅"}}],"usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}})");
}
ObjectReply ReadRecord(ObjectStore& objects, std::string id) {
  ObjectRequest request;
  request.kind = ObjectKind::kChat;
  request.scope = "client:a";
  request.id = std::move(id);
  return objects.Execute(request, Clock::now() + 5s);
}
template <class Send>
std::string CaptureErrorWire(bool stream, Send send) {
  int sockets[2];
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets))
    throw std::runtime_error("error fixture socket");
  ScopeExit close([&] {
    ::close(sockets[0]);
    ::close(sockets[1]);
  });
  {
    detail::HttpResponseContext context(sockets[1]);
    if (stream && !detail::BeginStreamingResponse(sockets[1], context.State()))
      throw std::runtime_error("error fixture SSE");
    send(sockets[1]);
  }
  shutdown(sockets[1], SHUT_WR);
  std::string wire;
  char buffer[4096];
  for (;;) {
    const auto count = recv(sockets[0], buffer, sizeof(buffer), 0);
    if (count == 0) return wire;
    if (count < 0 || wire.size() + count > 8192)
      throw std::runtime_error("error fixture wire");
    wire.append(buffer, count);
  }
}
std::string ErrorWire(const ObjectReply& reply, bool stream) {
  return CaptureErrorWire(stream, [&](int fd) {
    detail::SendError(fd, reply.http_status, reply.ClientMessage(), {},
                      reply.ClientCode(), "store");
  });
}

Q4T_TEST(chat_storage_marked_creation_retry_does_not_repeat_generation) {
  for (bool retry : {true, false}) {
    for (const auto* body : {R"({"store":true})", R"({"store":false})",
                             R"({"store":null})", "{}"}) {
      const auto request = Parse(body);
      bool rejected = false;
      bool fresh = false;
      const auto wire = CaptureErrorWire(false, [&](int fd) {
        auto* http = detail::HttpResponseContext::Current(fd);
        fresh = !http->ChatCreationRetry();
        http->SetChatCreationRetry(retry);
        rejected = RejectRetriedStoredChat(fd, request);
      });
      Q4T_CHECK(fresh && rejected == (retry && request.GetBool("store")));
      if (!rejected) {
        Q4T_CHECK(wire.empty());
        continue;
      }
      Q4T_CHECK(wire.starts_with("HTTP/1.1 409 ") &&
                wire.contains("X-Should-Retry: false\r\n") &&
                !wire.contains("Retry-After:") && !wire.contains("data: ") &&
                wire.contains(R"("code":"stored_chat_outcome_unknown")") &&
                wire.contains(R"("param":"store")"));
    }
  }
  return true;
}

Q4T_TEST(chat_storage_initial_post_retains_error_without_automatic_retry) {
  struct Case {
    int status;
    const char* code;
    bool suppress;
  };
  const std::string message = "save failed; completion_id=chatcmpl_test";
  for (const auto& [status, code, suppress] :
       {Case{503, "chat_save_memory_exhausted", true},
        Case{503, "object_scope_unavailable", true},
        Case{409, "object_revision_conflict", true},
        Case{408, "request_timeout", true},
        Case{429, "object_quota_exceeded", true},
        Case{500, "object_io_error", true},
        Case{504, "object_commit_unknown", true},
        Case{400, "invalid_request", false},
        Case{404, "object_not_found", false}}) {
    const auto send = [&](int fd) {
      SendChatStorageError(fd, status, message, code);
    };
    const auto json = CaptureErrorWire(false, send);
    const auto split = json.find("\r\n\r\n");
    Q4T_CHECK(split != json.npos);
    const auto head = json.substr(0, split + 2);
    Q4T_CHECK(head.starts_with("HTTP/1.1 " + std::to_string(status) + " "));
    Q4T_CHECK(head.contains("X-Should-Retry: false\r\n") == suppress);
    Q4T_CHECK(!head.contains("Retry-After:"));
    Q4T_CHECK(json.substr(split + 4) ==
              detail::ErrorJson(status, message, code, "store"));
    const auto sse = CaptureErrorWire(true, send);
    Q4T_CHECK(sse.starts_with("HTTP/1.1 200 ") &&
              !sse.contains("X-Should-Retry:") && sse.contains(message) &&
              sse.contains(code) && sse.contains("data: [DONE]") &&
              !sse.contains("finish_reason"));
  }
  return true;
}
}  // namespace

Q4T_TEST(chat_storage_options_nullable_metadata_and_unicode_limits) {
  ChatStorageOptions options;
  std::string param;
  Q4T_CHECK(ParseChatStorageOptions(Parse("{}"), &options, &param));
  Q4T_CHECK(!options.store && !options.has_metadata);
  Q4T_CHECK(ParseChatStorageOptions(Parse(R"({"store":null,"metadata":null})"),
                                    &options, &param));
  Q4T_CHECK(!options.store && options.has_metadata &&
            options.metadata.IsNull());
  Q4T_CHECK(
      !ParseChatStorageOptions(Parse(R"({"store":1})"), &options, &param) &&
      param == "store");
  std::string key, value;
  for (int i = 0; i < 64; ++i) key += "键";
  for (int i = 0; i < 512; ++i) value += "✅";
  auto input = Input("{}");
  auto metadata = Parse("{}");
  Set(&metadata, key, String(value));
  Set(&input, "metadata", metadata);
  Q4T_CHECK(ParseChatStorageOptions(input, &options, &param));
  Set(&metadata, key, String(value + "x"));
  Set(&input, "metadata", metadata);
  Q4T_CHECK(!ParseChatStorageOptions(input, &options, &param));
  metadata = Parse("{}");
  for (int i = 0; i < 17; ++i) Set(&metadata, std::to_string(i), String("x"));
  Set(&input, "metadata", metadata);
  Q4T_CHECK(!ParseChatStorageOptions(input, &options, &param) &&
            param == "metadata");
  return true;
}

Q4T_TEST(chat_storage_disabled_does_not_open_storage) {
  ObjectStoreOptions options;
  options.directory = "/not-opened/stored-chats";
  ObjectStore objects(options);
  auto request = Input();
  Set(&request, "store", Parse("false"));
  const auto response = Output();
  auto done =
      FinalizeStoredChat(&objects, request, OutputJson(response), Access());
  Q4T_CHECK(Ok(done) &&
            done.value.Find("metadata")->GetString("project") == "q4t");
  Q4T_CHECK(
      done.value.GetArray("choices")->array.front().Find("message")->GetString(
          "content") == "资料✅");
  Q4T_CHECK(objects.Health().workers_started == 0);
  Q4T_CHECK(
      Ok(FinalizeStoredChat(nullptr, request, OutputJson(response), Access())));
  return true;
}

Q4T_TEST(chat_storage_crud_restart_and_metadata_retention) {
  Fixture f;
  int64_t expiry = 0, created = 0;
  {
    ObjectStore objects(f.options);
    StoredChats chats(objects);
    const auto stored = chats.Save(Input(), Output(), Access());
    Q4T_CHECK(Ok(stored));
    const auto record = ReadRecord(objects, "chatcmpl_test");
    Q4T_CHECK(Ok(record));
    expiry = record.value.GetInt("expires_at");
    created = record.value.GetInt("created_at");
    auto updated = chats.Update("chatcmpl_test",
                                Parse(R"({"next":"verified"})"), Access());
    Q4T_CHECK(Ok(updated) &&
              updated.value.Find("metadata")->GetString("next") == "verified");
    const auto after = ReadRecord(objects, "chatcmpl_test");
    Q4T_CHECK(after.value.GetInt("expires_at") == expiry &&
              after.value.GetInt("created_at") == created &&
              after.value.GetInt("revision") == 2);
  }
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  const auto restored = chats.Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(restored) && restored.value.GetInt("created") == created);
  Q4T_CHECK(restored.value.Find("metadata")->GetString("next") == "verified");
  Q4T_CHECK(Ok(chats.Update("chatcmpl_test", Json(), Access())));
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access())
                .value.Find("metadata")
                ->IsNull());
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").value.GetInt("expires_at") ==
            expiry);
  const auto deleted = chats.Erase("chatcmpl_test", Access());
  Q4T_CHECK(Ok(deleted) && deleted.value.GetBool("deleted") &&
            deleted.value.GetString("object") == "chat.completion.deleted");
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access()).http_status == 404);
  Q4T_CHECK(chats.Messages("chatcmpl_test", {}, Access()).http_status == 404);
  return true;
}

Q4T_TEST(chat_storage_client_isolation_and_duplicate_never_overwrites) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  Q4T_CHECK(Ok(chats.Save(Input(), Output(), Access())));
  Q4T_CHECK(chats.Save(Input(R"({"project":"changed"})"), Output(), Access())
                .http_status == 409);
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access())
                .value.Find("metadata")
                ->GetString("project") == "q4t");
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access("client:b")).http_status ==
            404);
  Q4T_CHECK(
      chats.Update("chatcmpl_test", Json(), Access("client:b")).http_status ==
      404);
  Q4T_CHECK(
      chats.Messages("chatcmpl_test", {}, Access("client:b")).http_status ==
      404);
  Q4T_CHECK(chats.Erase("chatcmpl_test", Access("client:b")).http_status ==
            404);
  const auto empty = chats.List({}, Access("client:b"));
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty() &&
            empty.value.Find("first_id")->IsNull());
  ChatListOptions cursor;
  cursor.after = "chatcmpl_test";
  Q4T_CHECK(chats.List(cursor, Access("client:b")).http_status == 400);
  Q4T_CHECK(Ok(chats.Save(Input(), Output(), Access("client:b"))));
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access("client:b"))
                .value.GetString("id") == "chatcmpl_test");
  return true;
}

Q4T_TEST(chat_storage_filtered_pagination_crosses_nonmatching_pages) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  for (int i = 0; i < 103; ++i) {
    auto response = Output("chatcmpl_" + std::to_string(i), 1000 - i);
    Q4T_CHECK(Ok(chats.Save(
        Input(i >= 100 ? R"({"project":"match"})" : R"({"project":"skip"})"),
        response, Access())));
  }
  ChatListOptions options;
  options.limit = 2;
  options.metadata = Parse(R"({"project":"match"})");
  options.model = "q4t";
  auto first = chats.List(options, Access());
  Q4T_CHECK(Ok(first) && first.value.GetArray("data")->array.size() == 2 &&
            first.value.GetBool("has_more"));
  Q4T_CHECK(first.value.GetString("first_id") == "chatcmpl_100" &&
            first.value.GetString("last_id") == "chatcmpl_101");
  options.after = first.value.GetString("last_id");
  auto last = chats.List(options, Access());
  Q4T_CHECK(Ok(last) && last.value.GetArray("data")->array.size() == 1 &&
            !last.value.GetBool("has_more"));
  Q4T_CHECK(last.value.GetString("first_id") == "chatcmpl_102");
  options.after.clear();
  options.descending = true;
  auto reverse = chats.List(options, Access());
  Q4T_CHECK(Ok(reverse) &&
            reverse.value.GetString("first_id") == "chatcmpl_102");
  options.model = "missing";
  auto empty = chats.List(options, Access());
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty() &&
            !empty.value.GetBool("has_more") &&
            empty.value.Find("last_id")->IsNull());
  return true;
}

Q4T_TEST(chat_storage_original_messages_preserve_parts_and_tool_history) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  auto input = Input();
  Set(&input, "messages",
      Parse(
          R"([{"role":"developer","content":"read"},{"role":"user","content":[{"type":"text","text":"first"},{"type":"image_url","image_url":{"url":"data:image/png;base64,AA==","detail":"high"}},{"type":"text","text":"second"}]},{"role":"assistant","content":null,"tool_calls":[{"id":"call_1","type":"function","function":{"name":"read","arguments":"{\"n\":9007199254740993}"}}]},{"role":"tool","tool_call_id":"call_1","content":"result"}])"));
  Q4T_CHECK(Ok(chats.Save(input, Output(), Access())));
  ChatListOptions options;
  options.limit = 2;
  auto first = chats.Messages("chatcmpl_test", options, Access());
  Q4T_CHECK(Ok(first) && first.value.GetBool("has_more"));
  const auto& rows = first.value.GetArray("data")->array;
  Q4T_CHECK(rows[0].GetString("role") == "developer");
  Q4T_CHECK(rows[1].GetString("content") == "firstsecond");
  Q4T_CHECK(rows[1]
                .GetArray("content_parts")
                ->array[1]
                .Find("image_url")
                ->GetString("detail") == "high");
  options.after = first.value.GetString("last_id");
  auto last = chats.Messages("chatcmpl_test", options, Access());
  Q4T_CHECK(Ok(last) && !last.value.GetBool("has_more"));
  Q4T_CHECK(last.value.GetArray("data")
                ->array[0]
                .GetArray("tool_calls")
                ->array[0]
                .GetString("id") == "call_1");
  Q4T_CHECK(last.value.GetArray("data")->array[1].GetString("tool_call_id") ==
            "call_1");
  Q4T_CHECK(Ok(chats.Save(input, Output("chatcmpl_other"), Access())));
  Q4T_CHECK(chats.Messages("chatcmpl_other", options, Access()).http_status ==
            400);
  Q4T_CHECK(Ok(chats.Update("chatcmpl_test", Json(), Access())));
  Q4T_CHECK(
      OutputJson(chats.Messages("chatcmpl_test", options, Access()).value) ==
      OutputJson(last.value));
  return true;
}

Q4T_TEST(chat_storage_projects_native_parts_without_losing_media_or_text) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  const auto parts = Parse(R"([
    {"text":"甲"},
    {"type":"image_url","image_url":"https://example.invalid/image"},
    {"video_frames":["data:image/png;base64,AA==",{"url":"data:image/jpeg;base64,AA==","detail":"auto"}],
     "video_timestamps":[0.25,1.75],"detail":"low",
     "prompt_cache_breakpoint":{"mode":"explicit"}},
    {"type":"text","text":"乙"}])");
  auto input = Input();
  auto messages = Parse(R"([{"role":"user"}])");
  Set(&messages.array[0], "content", parts);
  Set(&input, "messages", messages);
  Q4T_CHECK(Ok(chats.Save(input, Output(), Access())));
  const auto page = chats.Messages("chatcmpl_test", {}, Access());
  Q4T_CHECK(Ok(page));
  const auto& row = page.value.GetArray("data")->array.front();
  Q4T_CHECK(row.GetString("content") == "甲乙");
  Q4T_CHECK(OutputJson(*row.Find("original_content_parts")) ==
            OutputJson(parts));
  const auto* projected = row.GetArray("content_parts");
  Q4T_CHECK(projected && projected->array.size() == 5);
  const auto& items = projected->array;
  Q4T_CHECK(items[0].GetString("type") == "text");
  Q4T_CHECK(items[1].Find("image_url")->GetString("url") ==
            "https://example.invalid/image");
  Q4T_CHECK(items[2].Find("image_url")->GetString("url") ==
            "data:image/png;base64,AA==");
  Q4T_CHECK(!items[2].Has("prompt_cache_breakpoint"));
  Q4T_CHECK(items[3].Find("image_url")->GetString("detail") == "auto");
  Q4T_CHECK(items[3].Find("prompt_cache_breakpoint")->GetString("mode") ==
            "explicit");
  Q4T_CHECK(items[4].GetString("text") == "乙");
  return true;
}

Q4T_TEST(stored_sdk_replay_cannot_replace_a_later_write_or_append_twice) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  Q4T_CHECK(Ok(StoredChats(objects).Save(Input(), Output(), Access())));
  const auto created = ConversationState(objects).Create(
      Json(), Parse("[]"), Access());
  Q4T_CHECK(Ok(created));
  const std::string chat = "/v1/chat/completions/chatcmpl_test";
  const std::string conv = "/v1/conversations/" + created.value.GetString("id");
  const auto post = [&](const std::string& path, const std::string& body,
                        bool retry, StateAccess access = Access()) {
    if (path == chat)
      return HandleStoredChatRequest(objects, "POST", path, body, access,
                                     nullptr, retry);
    return HandleConversationRequest(objects, "POST", path, body, access,
                                     nullptr, nullptr, retry);
  };
  const auto refused = [&](const ObjectReply& reply) {
    return reply.http_status == 409 &&
           reply.ClientCode() == "stored_write_outcome_unknown" &&
           !reply.commit_unknown &&
           ErrorWire(reply, false).contains("X-Should-Retry: false\r\n");
  };
  const std::string first = R"({"metadata":{"project":"first"}})";
  const std::string later = R"({"metadata":{"project":"later"}})";
  Q4T_CHECK(refused(post("/v1/conversations", first, true)));
  for (const auto& path : {chat, conv}) {
    const auto current = [&] {
      ObjectRequest read;
      read.kind = path == chat ? ObjectKind::kChat : ObjectKind::kConversation;
      read.id = path.substr(path.rfind('/') + 1);
      read.scope = "client:a";
      return objects.Execute(read, Access().deadline);
    };
    Q4T_CHECK(Ok(post(path, first, false)));
    Q4T_CHECK(Ok(post(path, later, false)));
    const auto saved = current();
    Q4T_CHECK(Ok(saved));
    Q4T_CHECK(post(path, first, true, Access("client:b")).http_status == 404);
    Q4T_CHECK(post(path, "{}", true).http_status == 400);
    Q4T_CHECK(refused(post(path, first, true)));
    const auto kept = current();
    Q4T_CHECK(Ok(kept) && OutputJson(kept.value) == OutputJson(saved.value));
    Q4T_CHECK(Ok(post(path, first, false)));
  }
  const std::string items = conv + "/items";
  const std::string append =
      R"({"items":[{"role":"user","content":"once"}]})";
  Q4T_CHECK(Ok(post(items, append, false)));
  Q4T_CHECK(post(items, append, true, Access("client:b")).http_status == 404);
  Q4T_CHECK(refused(post(items, append, true)));
  const auto page = HandleConversationRequest(
      objects, "GET", items, "", Access(), nullptr, nullptr, true);
  Q4T_CHECK(Ok(page) && page.value.GetArray("data") &&
            page.value.GetArray("data")->array.size() == 1);
  return true;
}

Q4T_TEST(stored_receipt_retention_releases_unrelated_expired_quota) {
  Fixture fixture;
  fixture.options.max_client_objects = 3;
  const std::string root = "/v1/conversations";
  std::string id;
  int64_t expires = 0;
  {
    ObjectStore objects(fixture.options);
    auto created = HandleConversationRequest(objects, "POST", root, "{}",
                                             Access(), nullptr, nullptr, false,
                                             "recover-after-reopen");
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    ObjectRequest item;
    item.scope = Access().scope;
    item.operation = ObjectOperation::kPut;
    item.kind = ObjectKind::kConversationItem;
    item.id = "item_temporary";
    item.ttl_seconds = 1;
    item.data = Parse(R"({"item":{"type":"message","role":"user"}})");
    const auto saved = objects.Execute(item, Access().deadline);
    Q4T_CHECK(Ok(saved));
    expires = saved.value.GetInt("expires_at");
  }
  auto deadline = Clock::now() + 2s;
  while (std::time(nullptr) < expires && Clock::now() < deadline)
    std::this_thread::sleep_for(5ms);
  Q4T_CHECK(std::time(nullptr) >= expires);
  ObjectStore objects(fixture.options);
  auto plan = objects.Retention(0, 128, "", Access().deadline);
  Q4T_CHECK(Ok(plan));
  const auto next =
      HandleConversationRequest(objects, "POST", root, "{}", Access());
  const auto replay =
      HandleConversationRequest(objects, "POST", root, "{}", Access(), nullptr,
                                nullptr, true, "recover-after-reopen");
  std::printf("uncertain=%lld eligible=%lld quota=%d recovered=%d\n",
              static_cast<long long>(plan.value.GetInt("protected_uncertain")),
              static_cast<long long>(plan.value.GetInt("eligible_objects")),
              next.http_status, replay.value.GetString("id") == id);
  Q4T_CHECK(plan.value.GetInt("protected_uncertain", -1) == 0 &&
            plan.value.GetInt("eligible_objects", -1) == 1 && Ok(next));
  Q4T_CHECK(Ok(replay) && replay.value.GetString("id") == id);
  return true;
}

Q4T_TEST(stored_receipt_expiry_does_not_wait_for_physical_collection) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const std::string root = "/v1/conversations";
  const auto created =
      HandleConversationRequest(objects, "POST", root, "{}", Access());
  Q4T_CHECK(Ok(created));
  auto body = Parse("{}");
  StoredWrite key;
  Q4T_CHECK(Ok(key.Prepare("expired", root, body)));
  auto marker = key.Receipt(Access(), created.value.GetString("id"));
  Q4T_CHECK(marker.ttl_seconds == 86400);
  marker.ttl_seconds = 1;
  auto future = marker;
  future.id = "other_record";
  future.data = Parse(R"({"format":"future"})");
  future.ttl_seconds = 0;
  Q4T_CHECK(Ok(objects.Execute(future, Access().deadline)));
  const auto saved = objects.Execute(marker, Access().deadline);
  Q4T_CHECK(Ok(saved));
  const auto expires = saved.value.GetInt("expires_at");
  const auto deadline = Clock::now() + 2s;
  while (std::time(nullptr) < expires && Clock::now() < deadline)
    std::this_thread::sleep_for(5ms);
  Q4T_CHECK(expires > 0 && std::time(nullptr) >= expires);
  ObjectRequest read;
  read.scope = Access().scope;
  read.kind = marker.kind;
  read.id = marker.id;
  Q4T_CHECK(Ok(objects.Execute(read, Access().deadline)));
  for (bool retry : {true, false}) {
    const auto result = HandleConversationRequest(
        objects, "POST", root, retry ? "{}" : R"({"q4t_replay_only":true})",
        Access(), nullptr, nullptr, retry, "expired");
    Q4T_CHECK(result.http_status == 409 &&
              result.code == "stored_write_outcome_unknown");
  }
  return true;
}

Q4T_TEST(stored_replay_only_never_issues_an_unconfirmed_mutation) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const std::string root = "/v1/conversations";
  const std::string chat = "/v1/chat/completions/chatcmpl_test";
  Q4T_CHECK(Ok(StoredChats(objects).Save(Input(), Output(), Access())));
  auto created =
      HandleConversationRequest(objects, "POST", root, "{}", Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  const auto conv = root + "/" + id;
  const auto items = conv + "/items";
  const auto post = [&](const std::string& route, const std::string& body,
                        const std::string& key) {
    return route == chat
               ? HandleStoredChatRequest(objects, "POST", route, body, Access(),
                                         nullptr, false, key)
               : HandleConversationRequest(objects, "POST", route, body,
                                           Access(), nullptr, nullptr, false,
                                           key);
  };
  int found = 0;
  for (const auto& route : {root, chat, conv, items}) {
    const std::string key = "test-" + std::to_string(found) + route;
    const std::string body =
        route == items ? R"({"items":[{"role":"user","content":"one item"}]})"
                       : R"({"metadata":{"request":"first"}})";
    const auto lookup = R"({"q4t_replay_only":true,)" + body.substr(1);
    auto missing = post(route, lookup, key);
    auto stripped = post(route, lookup, "");
    auto invalid =
        post(route, R"({"q4t_replay_only":false,)" + body.substr(1), key);
    auto first = post(route, body, key);
    Q4T_CHECK(Ok(first));
    auto hit = post(route, lookup, key);
    std::printf("route=%s miss=%d stripped=%d invalid=%d hit=%d\n",
                route.c_str(), missing.http_status, stripped.http_status,
                invalid.http_status, hit.http_status);
    if (missing.http_status == 409 &&
        missing.code == "stored_write_outcome_unknown" &&
        stripped.http_status == 400 && invalid.http_status == 400 && hit.ok() &&
        OutputJson(hit.value) == OutputJson(first.value))
      ++found;
  }
  auto list = ConversationState(objects).ListItems(id, {}, Access());
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 1);
  Q4T_CHECK(found == 4);
  return true;
}

Q4T_TEST(stored_keyed_writes_reopen_without_replacing_later_changes) {
  Fixture f;
  const std::string root = "/v1/conversations";
  const std::string chat = "/v1/chat/completions/chatcmpl_test";
  const std::string initial = R"({"metadata":{"n":"a","m":"1"}})";
  const std::string changed = R"({"metadata":{"n":"later"}})";
  const std::string append =
      R"({"items":[{"role":"user","content":"one record"}]})";
  const auto post = [&](ObjectStore& objects, const std::string& path,
                        const std::string& body, std::string_view key,
                        bool retry = false, std::string owner = "client:a") {
    return path == chat
        ? HandleStoredChatRequest(objects, "POST", path, body, Access(owner),
                                  nullptr, retry, key)
        : HandleConversationRequest(objects, "POST", path, body, Access(owner),
                                    nullptr, nullptr, retry, key);
  };
  std::string id, original, added, first_chat, first_conv, item;
  {
    ObjectStore objects(f.options);
    Q4T_CHECK(Ok(StoredChats(objects).Save(Input(), Output(), Access())));
    auto created = post(objects, root, initial, "create-a");
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    original = OutputJson(created.value);
    auto other = post(objects, root, initial, "create-a", false, "client:b");
    Q4T_CHECK(Ok(other) && other.value.GetString("id") != id);
    const auto conv = root + "/" + id;
    for (const auto& path : {chat, conv}) {
      const auto key = path == chat ? "update-chat" : "update-conv";
      auto first = post(objects, path, initial, key);
      Q4T_CHECK(Ok(first));
      (path == chat ? first_chat : first_conv) = OutputJson(first.value);
      Q4T_CHECK(Ok(post(objects, path, changed, "")));
      Q4T_CHECK(post(objects, path, initial, key, true, "client:b").http_status
                == 404);
    }
    auto result = post(objects, conv + "/items", append, "append-a");
    Q4T_CHECK(Ok(result));
    added = OutputJson(result.value);
    item = result.value.GetArray("data")->array[0].GetString("id");
    Q4T_CHECK(Ok(post(objects, conv + "/items", append, "append-b")));
    auto collision = post(objects, chat, initial, "create-a");
    Q4T_CHECK(collision.code == "idempotency_key_conflict");
  }
  ObjectStore objects(f.options);
  const auto conv = root + "/" + id;
  for (bool retry : {true, false}) {
    auto result = post(objects, root, R"({"metadata":{"m":"1","n":"a"}})",
                       "create-a", retry);
    Q4T_CHECK(Ok(result) && result.value.GetString("id") == id &&
              result.value.Find("metadata")->GetString("n") == "a");
    Q4T_CHECK(OutputJson(post(objects, root, initial, "create-a", retry).value)
              == original);
    Q4T_CHECK(post(objects, root, changed, "create-a", retry).code ==
              "idempotency_key_conflict");
    Q4T_CHECK(OutputJson(post(objects, chat, initial, "update-chat", retry)
                             .value) == first_chat);
    Q4T_CHECK(OutputJson(post(objects, conv, initial, "update-conv", retry)
                             .value) == first_conv);
    auto page = post(objects, conv + "/items", append, "append-a", retry);
    Q4T_CHECK(Ok(page) && OutputJson(page.value) == added);
  }
  auto now = StoredChats(objects).Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(now) && now.value.Find("metadata")->GetString("n") == "later");
  auto conversations = ConversationState(objects);
  now = conversations.Retrieve(id, Access());
  Q4T_CHECK(Ok(now) && now.value.Find("metadata")->GetString("n") == "later");
  auto page = conversations.ListItems(id, {}, Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 2);
  Q4T_CHECK(Ok(conversations.EraseItem(id, item, Access())));
  Q4T_CHECK(post(objects, conv + "/items", append, "append-a").code ==
            "stored_result_unavailable");
  Q4T_CHECK(Ok(conversations.Erase(id, Access())));
  Q4T_CHECK(post(objects, root, initial, "create-a").code ==
            "stored_result_unavailable");
  Q4T_CHECK(post(objects, root, initial, "unknown", true).code ==
            "stored_write_outcome_unknown");
  return true;
}

Q4T_TEST(stored_write_key_and_resource_share_quota_and_single_winner) {
  Fixture f;
  const auto create = [](ObjectStore& objects) {
    return HandleConversationRequest(objects, "POST", "/v1/conversations",
                                     "{}", Access(), nullptr, nullptr, false,
                                     "concurrent-key");
  };
  f.options.max_client_objects = 1;
  {
    ObjectStore objects(f.options);
    Q4T_CHECK(!create(objects).ok());
    for (auto kind : {ObjectKind::kConversation, ObjectKind::kToolRun}) {
      ObjectRequest list;
      list.kind = kind;
      list.operation = ObjectOperation::kList;
      list.scope = Access().scope;
      auto rows = objects.Execute(list, Access().deadline);
      Q4T_CHECK(Ok(rows) && rows.value.GetArray("data")->array.empty());
    }
  }
  f.options.max_client_objects = 2;
  ObjectStore objects(f.options);
  ObjectReply a, b;
  std::thread first([&] { a = create(objects); });
  b = create(objects);
  first.join();
  Q4T_CHECK(Ok(a) && Ok(b) && OutputJson(a.value) == OutputJson(b.value));
  return true;
}

Q4T_TEST(conversation_mutations_reserve_history_before_write_or_compaction) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget(
      [](uint64_t bytes) { return bytes <= available; });
  const std::string root = "/v1/conversations";
  auto dense = Parse(R"({"items":[{"role":"user"}]})");
  auto parts = Parse("[]");
  parts.array.assign(175, Parse(R"({"type":"input_text","text":"x"})"));
  Set(&dense.object.front().second.array.front(), "content", std::move(parts));
  const auto large = OutputJson(dense);
  const std::string small = R"({"items":[{"role":"user","content":"ok"}]})";
  const std::string trigger =
      R"({"items":[{"role":"user","content":"x"},{"type":"compaction_trigger"}]})";
  Q4T_CHECK(large.size() < 65536);
  int rejected = 0;
  for (const std::string op : {"create", "append", "remove", "compact"}) {
    const auto initial =
        HandleConversationRequest(objects, "POST", root, large, Access());
    Q4T_CHECK(Ok(initial));
    const auto id = initial.value.GetString("id");
    const auto read = [&] {
      ObjectRequest get;
      get.kind = ObjectKind::kConversation;
      get.id = id;
      get.scope = "client:a";
      return objects.Execute(get, Access().deadline);
    };
    const auto before = read();
    Q4T_CHECK(Ok(before));
    const auto first = before.value.Find("data")->GetArray("items");
    const auto items = root + "/" + id + "/items";
    std::string path = op == "create" ? root : items;
    const bool remove = op == "remove";
    if (remove) path += "/" + first->array.front().GetString("id");
    std::string body = small;
    if (op == "create") body = large;
    if (op == "compact") body = trigger;
    if (remove) body.clear();
    const auto invoke = [&](ConversationCompaction* plan,
                            OptionalMemoryLease* lease) {
      return HandleConversationRequest(objects, remove ? "DELETE" : "POST",
                                       path, body, Access(), plan, lease, false,
                                       remove ? "" : op);
    };
    available = 0;
    {
      OptionalMemoryLease lease(budget);
      ConversationCompaction plan;
      const auto result = invoke(&plan, &lease);
      const auto now = read();
      Q4T_CHECK(Ok(now));
      const bool same = OutputJson(before.value) == OutputJson(now.value);
      std::printf("op=%s status=%d code=%s same=%d plan=%d\n", op.c_str(),
                  result.http_status, result.code.c_str(), same,
                  plan.input.IsArray());
      if (!same || result.http_status != 503 || plan.input.IsArray() ||
          result.code != "conversation_write_memory_exhausted" ||
          !result.value.IsNull() || result.commit_unknown || budget.Used())
        continue;
      ++rejected;
    }
    available = 1ULL << 30;
    {
      OptionalMemoryLease lease(budget);
      ConversationCompaction plan;
      const auto result = invoke(&plan, &lease);
      Q4T_CHECK(Ok(result) && budget.Used() > 65536);
      Q4T_CHECK(plan.input.IsArray() == (op == "compact"));
      const auto held = budget.Used();
      available = OptionalMemoryBudget::kMargin + held;
      OptionalMemoryLease other(budget);
      auto denied = HandleConversationRequest(objects, "POST", root, large,
                                              Access(), nullptr, &other);
      Q4T_CHECK(denied.code == "conversation_write_memory_exhausted" &&
                budget.Used() == held);
    }
    Q4T_CHECK(!budget.Used());
    const auto after = read();
    Q4T_CHECK(Ok(after) && after.value.GetInt("revision") ==
                               before.value.GetInt("revision") +
                                   (op == "append" || op == "remove"));
  }
  Q4T_CHECK(rejected == 4);
  return true;
}

Q4T_TEST(stored_metadata_admits_the_full_history_before_revision_change) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  static thread_local bool allow;
  static thread_local int observed;
  OptionalMemoryBudget budget([](uint64_t) {
    ++observed;
    return allow;
  });
  int rejected = 0;
  for (bool chat : {true, false}) {
    for (bool dense : {false, true}) {
      auto messages = Parse(R"([{"role":"user"}])");
      auto parts = Parse("[]");
      const auto part = Parse(chat ? R"({"type":"text","text":"x"})"
                                   : R"({"type":"input_text","text":"x"})");
      parts.array.assign(dense ? 175 : 1, part);
      Set(&messages.array.front(), "content", std::move(parts));
      std::string id;
      if (chat) {
        id = dense ? "chatcmpl_large" : "chatcmpl_small";
        auto request = Input();
        Set(&request, "messages", std::move(messages));
        Q4T_CHECK(Ok(StoredChats(objects).Save(request, Output(id), Access())));
      } else {
        auto& message = messages.array.front();
        Set(&message, "id", String(dense ? "msg_many" : "msg_one"));
        Set(&message, "type", String("message"));
        Set(&message, "status", String("completed"));
        auto saved = ConversationState(objects).Create(Json(), messages,
                                                        Access());
        Q4T_CHECK(Ok(saved));
        id = saved.value.GetString("id");
      }
      const auto read = [&] {
        ObjectRequest get;
        get.kind = chat ? ObjectKind::kChat : ObjectKind::kConversation;
        get.scope = "client:a";
        get.id = id;
        return objects.Execute(get, Access().deadline);
      };
      const auto update = [&](OptionalMemoryLease& lease, StateAccess access,
                              const std::string& body) {
        return chat ? HandleStoredChatRequest(objects, "POST",
                                              "/v1/chat/completions/" + id,
                                              body, access, &lease)
                    : HandleConversationRequest(objects, "POST",
                                                "/v1/conversations/" + id,
                                                body, access, nullptr, &lease);
      };
      const auto initial = read();
      Q4T_CHECK(Ok(initial) && OutputJson(initial.value).size() < 65536);
      const std::string change = R"({"metadata":{"project":"updated"}})";
      allow = false;
      observed = 0;
      {
        OptionalMemoryLease lease(budget);
        Q4T_CHECK(update(lease, Access("client:b"), change).http_status == 404);
        Q4T_CHECK(update(lease, Access(), "{}").http_status == 400);
        Q4T_CHECK(!observed);
        const auto reply = update(lease, Access(), change);
        const auto after = read();
        Q4T_CHECK(Ok(after));
        const bool unchanged =
            OutputJson(initial.value) == OutputJson(after.value);
        std::printf("chat=%d dense=%d status=%d code=%s checks=%d same=%d\n",
                    chat, dense, reply.http_status, reply.code.c_str(),
                    observed, unchanged);
        Q4T_CHECK(!budget.Used());
        if (!dense) {
          Q4T_CHECK(Ok(reply) && !observed && !unchanged);
          continue;
        }
        if (!unchanged || reply.http_status != 503 || observed != 1 ||
            reply.code != "stored_metadata_memory_exhausted" ||
            !reply.value.IsNull() || reply.commit_unknown)
          continue;
        ++rejected;
      }
      allow = true;
      {
        OptionalMemoryLease lease(budget);
        const auto saved = update(lease, Access(), change);
        Q4T_CHECK(Ok(saved) && budget.Used() > 65536 && observed == 2);
        Q4T_CHECK(saved.value.Find("metadata")->GetString("project") ==
                  "updated");
      }
      Q4T_CHECK(!budget.Used());
      const auto saved = read();
      Q4T_CHECK(Ok(saved) && saved.value.GetInt("revision") ==
                                 initial.value.GetInt("revision") + 1);
      const auto key = chat ? "messages" : "items";
      Q4T_CHECK(OutputJson(*saved.value.Find("data")->Find(key)) ==
                OutputJson(*initial.value.Find("data")->Find(key)));
    }
  }
  Q4T_CHECK(rejected == 2);
  return true;
}

Q4T_TEST(chat_storage_admits_completion_list_and_lookup_before_encoding) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  const auto save = [&](const std::string& id, int age, size_t bytes) {
    auto resource = Output(id, age);
    Set(&resource, "choices",
        Parse(R"([{"index":0,"finish_reason":"stop","message":{"role":)"
              R"("assistant","content":")" +
              std::string(bytes, 'z') + R"("}}])"));
    return chats.Save(Input(), resource, Access());
  };
  Q4T_CHECK(Ok(save("chatcmpl_small", 0, 16)));
  Q4T_CHECK(Ok(save("chatcmpl_big", 10, 75000)));
  Q4T_CHECK(Ok(save("chatcmpl_last", 20, 78000)));
  const auto original = ReadRecord(objects, "chatcmpl_big");
  Q4T_CHECK(Ok(original));
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget([](uint64_t bytes) { return bytes <= available; });
  const auto get = [&](std::string suffix, OptionalMemoryLease& lease,
                       std::string tenant = "client:a") {
    return HandleStoredChatRequest(objects, "GET",
                                   "/v1/chat/completions" + suffix, "",
                                   Access(tenant), &lease);
  };
  OptionalMemoryLease small(budget);
  const auto first = get("?limit=1&order=desc", small);
  Q4T_CHECK(Ok(first) && first.value.GetBool("has_more") &&
            first.value.GetString("last_id") == "chatcmpl_small");
  Q4T_CHECK(Ok(get("/chatcmpl_small", small)));
  const auto filtered = get("?model=another", small);
  Q4T_CHECK(Ok(filtered) && filtered.value.GetArray("data")->array.empty());
  Q4T_CHECK(get("/chatcmpl_big", small, "client:b").http_status == 404);
  Q4T_CHECK(!budget.Used());
  bool both_rejected = true;
  for (const auto& path : {"/chatcmpl_big", "?order=desc"}) {
    OptionalMemoryLease declined(budget);
    const auto failed = get(path, declined);
    std::printf("read=%s status=%d code=%s held=%lu\n", path,
                failed.http_status, failed.code.c_str(), budget.Used());
    both_rejected &= failed.http_status == 503 && !failed.commit_unknown &&
                     failed.code == "chat_page_memory_exhausted" &&
                     failed.value.IsNull() && !budget.Used();
  }
  Q4T_CHECK(both_rejected);
  const std::string list = "?order=desc&after=chatcmpl_small";
  available = 1ULL << 30;
  uint64_t held;
  std::string expected;
  {
    OptionalMemoryLease page(budget);
    auto result = get(list, page);
    Q4T_CHECK(Ok(result) && !result.value.GetBool("has_more"));
    Q4T_CHECK(result.value.GetString("first_id") == "chatcmpl_big");
    Q4T_CHECK(result.value.GetString("last_id") == "chatcmpl_last");
    expected = OutputJson(result.value);
    held = budget.Used();
    Q4T_CHECK(held >= 6 * expected.size());
    available = OptionalMemoryBudget::kMargin + held;
    OptionalMemoryLease competing(budget);
    Q4T_CHECK(get("/chatcmpl_big", competing).http_status == 503);
    Q4T_CHECK(Ok(get("/chatcmpl_small", competing)));
    Q4T_CHECK(budget.Used() == held);
  }
  Q4T_CHECK(!budget.Used());
  {
    OptionalMemoryLease retry(budget);
    const auto result = get(list, retry);
    Q4T_CHECK(Ok(result) && OutputJson(result.value) == expected);
    Q4T_CHECK(budget.Used() == held);
  }
  {
    OptionalMemoryLease single(budget);
    const auto result = get("/chatcmpl_big", single);
    Q4T_CHECK(Ok(result) &&
              budget.Used() >= 6 * OutputJson(result.value).size());
    Q4T_CHECK(OutputJson(result.value) ==
              OutputJson(*original.value.Find("data")->Find("response")));
  }
  Q4T_CHECK(!budget.Used());
  Q4T_CHECK(OutputJson(ReadRecord(objects, "chatcmpl_big").value) ==
            OutputJson(original.value));
  return true;
}

Q4T_TEST(chat_storage_filtered_list_holds_credit_across_object_pages) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  // The store returns at most 100 records. Only the first and last match.
  for (int i = 0; i <= 100; ++i) {
    auto output = Output("chatcmpl_row" + std::to_string(i), i);
    if (i == 0 || i == 100) {
      Set(&output, "choices",
          Parse(R"([{"index":0,"finish_reason":"stop","message":{"role":)"
                R"("assistant","content":")" +
                std::string(36000, 'x') + R"("}}])"));
    } else {
      Set(&output, "model", String("other"));
    }
    Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
  }
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget([](uint64_t bytes) { return bytes <= available; });
  const auto get = [&](int limit, OptionalMemoryLease& lease) {
    return HandleStoredChatRequest(
        objects, "GET",
        "/v1/chat/completions?order=desc&model=q4t&limit=" +
            std::to_string(limit),
        "", Access(), &lease);
  };
  OptionalMemoryLease small(budget);
  const auto first = get(1, small);
  Q4T_CHECK(Ok(first) && first.value.GetBool("has_more") &&
            first.value.GetString("last_id") == "chatcmpl_row0");
  Q4T_CHECK(!budget.Used());
  OptionalMemoryLease denied(budget);
  const auto reply = get(2, denied);
  std::printf("cross_page status=%d code=%s held=%lu\n", reply.http_status,
              reply.code.c_str(), budget.Used());
  Q4T_CHECK(reply.http_status == 503 && reply.value.IsNull() &&
            reply.code == "chat_page_memory_exhausted" && !budget.Used());
  available = 1ULL << 30;
  OptionalMemoryLease retry(budget);
  const auto page = get(2, retry);
  Q4T_CHECK(Ok(page) && !page.value.GetBool("has_more") &&
            page.value.GetString("first_id") == "chatcmpl_row0" &&
            page.value.GetString("last_id") == "chatcmpl_row100" &&
            budget.Used() >= 6 * OutputJson(page.value).size());
  return true;
}

Q4T_TEST(chat_storage_completion_growth_preserves_concurrent_reservations) {
  static thread_local uint64_t available;
  available = OptionalMemoryBudget::kMargin + 120;
  OptionalMemoryBudget budget([](uint64_t bytes) { return bytes <= available; });
  {
    OptionalMemoryLease pending(budget);
    Q4T_CHECK(!pending.GrowGuardedTo(0));
    Q4T_CHECK(pending.GrowGuardedTo(60));
    {
      OptionalMemoryLease other(budget);
      Q4T_CHECK(other.AcquireExact(40));
      Q4T_CHECK(!other.GrowGuardedTo(45));
      Q4T_CHECK(!pending.GrowGuardedTo(81) && budget.Used() == 100);
      Q4T_CHECK(pending.GrowGuardedTo(80) && budget.Used() == 120);
    }
    Q4T_CHECK(pending.GrowGuardedTo(70) && budget.Used() == 80);
    Q4T_CHECK(!pending.GrowGuardedTo(UINT64_MAX) && budget.Used() == 80);
    Q4T_CHECK(pending.GrowGuardedTo(120) && budget.Used() == 120);
  }
  Q4T_CHECK(!budget.Used());
  OptionalMemoryLease metadata(budget);
  Q4T_CHECK(metadata.Acquire(0) && !metadata.GrowGuardedTo(1));
  return true;
}

Q4T_TEST(chat_storage_charges_dense_message_trees_below_wire_threshold) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  static thread_local uint64_t available;
  static thread_local int checks;
  OptionalMemoryBudget budget([](uint64_t bytes) {
    ++checks;
    return bytes <= available;
  });
  for (bool project : {false, true}) {
    const std::string id = project ? "dense_native" : "dense_typed";
    auto input = Input();
    auto history = Parse(R"([{"role":"user","content":"first"},
                             {"role":"user","content":[]},
                             {"role":"user","content":"last"}])");
    const auto part =
        Parse(project ? R"({"text":"x"})" : R"({"type":"text","text":"x"})");
    auto parts = Parse("[]");
    parts.array.assign(175, part);
    Set(&history.array[1], "content", std::move(parts));
    Set(&input, "messages", std::move(history));
    Q4T_CHECK(Ok(StoredChats(objects).Save(input, Output(id), Access())));
    const auto record = ReadRecord(objects, id);
    Q4T_CHECK(Ok(record) && OutputJson(record.value).size() < 65536);
    const auto path = "/v1/chat/completions/" + id + "/messages";
    const auto get = [&](std::string query, OptionalMemoryLease& lease) {
      return HandleStoredChatRequest(objects, "GET", path + query, "", Access(),
                                     &lease);
    };
    available = 0;
    checks = 0;
    OptionalMemoryLease small(budget);
    const auto first = get("?limit=1", small);
    const auto last = get("?limit=1&order=desc", small);
    Q4T_CHECK(Ok(first) && Ok(last) && !checks && !budget.Used());
    const auto next = "?limit=1&after=" + first.value.GetString("last_id");
    const auto denied = get(next, small);
    std::printf("dense projection=%d status=%d checks=%d held=%lu\n", project,
                denied.http_status, checks, budget.Used());
    Q4T_CHECK(denied.http_status == 503 && denied.value.IsNull() &&
              denied.code == "chat_page_memory_exhausted" &&
              !denied.commit_unknown && checks == 1 && !budget.Used());
    std::string wire;
    uint64_t held = 0;
    {
      available = 4ULL << 30;
      OptionalMemoryLease active(budget);
      auto accepted = get(next, active);
      Q4T_CHECK(Ok(accepted));
      wire = OutputJson(accepted.value);
      held = budget.Used();
      std::printf("dense projection=%d wire=%zu held=%lu\n", project,
                  wire.size(), held);
      Q4T_CHECK(wire.size() < 65536 && held > 65536);
      available = OptionalMemoryBudget::kMargin + held;
      OptionalMemoryLease other(budget);
      Q4T_CHECK(get(next, other).code == "chat_page_memory_exhausted" &&
                budget.Used() == held);
    }
    Q4T_CHECK(!budget.Used());
    OptionalMemoryLease retry(budget);
    const auto recovered = get(next, retry);
    Q4T_CHECK(Ok(recovered) && OutputJson(recovered.value) == wire &&
              budget.Used() == held);
    Q4T_CHECK(OutputJson(ReadRecord(objects, id).value) ==
              OutputJson(record.value));
  }
  Q4T_CHECK(!budget.Used());
  return true;
}

Q4T_TEST(chat_storage_admits_selected_page_before_expanding_refusals) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto input = Input();
  const std::string text(38 * 1024, 'x');
  Set(&input, "messages",
      Parse(R"([{"role":"user","content":"first"},
                {"role":"assistant","content":[{"type":"refusal","refusal":")" +
            text + R"("}]},{"role":"user","content":"last"}])"));
  Q4T_CHECK(Ok(StoredChats(objects).Save(input, Output(), Access())));
  const auto stored = ReadRecord(objects, "chatcmpl_test");
  Q4T_CHECK(Ok(stored) && OutputJson(stored.value).size() < 65536);
  const std::string path = "/v1/chat/completions/chatcmpl_test/messages";
  static thread_local uint64_t available;
  static thread_local int observations;
  available = 0;
  observations = 0;
  OptionalMemoryBudget budget([](uint64_t bytes) {
    ++observations;
    return bytes <= available;
  });
  const auto get = [&](std::string suffix, OptionalMemoryLease& lease) {
    return HandleStoredChatRequest(objects, "GET", path + suffix, "", Access(),
                                   &lease);
  };
  OptionalMemoryLease small(budget);
  const auto first = get("?limit=1", small);
  const auto last = get("?limit=1&order=desc", small);
  Q4T_CHECK(Ok(first) && Ok(last) && first.value.GetBool("has_more") &&
            last.value.GetBool("has_more"));
  Q4T_CHECK(first.value.GetArray("data")->array[0].GetString("content") ==
            "first");
  Q4T_CHECK(last.value.GetArray("data")->array[0].GetString("content") ==
            "last");
  Q4T_CHECK(get("?after=unknown", small).http_status == 400);
  Q4T_CHECK(!observations && !budget.Used());
  const auto next = "?limit=1&after=" + first.value.GetString("last_id");
  const auto denied = get(next, small);
  Q4T_CHECK(denied.http_status == 503 && !denied.commit_unknown &&
            denied.code == "chat_page_memory_exhausted" &&
            denied.value.IsNull() && observations == 1 && !budget.Used());
  uint64_t held = 0;
  std::string original;
  {
    available = 4ULL << 30;
    OptionalMemoryLease active(budget);
    const auto accepted = get(next, active);
    Q4T_CHECK(Ok(accepted));
    original = OutputJson(accepted.value);
    held = budget.Used();
    Q4T_CHECK(original.size() > 65536 && held >= original.size());
    available = OptionalMemoryBudget::kMargin + held;
    OptionalMemoryLease competing(budget);
    Q4T_CHECK(get(next, competing).code == "chat_page_memory_exhausted");
    Q4T_CHECK(budget.Used() == held);
  }
  Q4T_CHECK(!budget.Used());
  OptionalMemoryLease recovered(budget);
  const auto retried = get(next, recovered);
  Q4T_CHECK(Ok(retried) && OutputJson(retried.value) == original &&
            budget.Used() == held);
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").value.GetInt("revision") ==
            stored.value.GetInt("revision"));
  return true;
}

Q4T_TEST(chat_storage_charges_video_frames_and_aggregate_escaped_text) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  auto input = Input();
  const std::string frame(19 * 1024, 'A');
  Set(&input, "messages",
      Parse(R"([{"role":"user","content":[{"video_frames":["/9j/)" + frame +
            R"(","/9j/)" + frame + R"("]}]}])"));
  Q4T_CHECK(Ok(chats.Save(input, Output("video"), Access())));
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease lease(budget);
  Q4T_CHECK(chats.Messages("video", {}, Access(), &lease).code ==
            "chat_page_memory_exhausted");
  const std::string escaped(9 * 1024, '\n');
  auto history = Parse(R"([{"role":"assistant","content":[
      {"type":"refusal","refusal":""}]}])");
  Set(&history.array[0], "content",
      Parse(R"([{"type":"refusal","refusal":)" + OutputJson(String(escaped)) +
            "}]"));
  history.array.push_back(history.array.front());
  Set(&input, "messages", std::move(history));
  Q4T_CHECK(Ok(chats.Save(input, Output("aggregate"), Access())));
  ChatListOptions one;
  one.limit = 1;
  Q4T_CHECK(Ok(chats.Messages("aggregate", one, Access(), &lease)));
  Q4T_CHECK(chats.Messages("aggregate", {}, Access(), &lease).code ==
            "chat_page_memory_exhausted");
  Q4T_CHECK(!budget.Used());
  return true;
}

Q4T_TEST(chat_storage_reopens_original_refusals_and_pages_without_mutation) {
  Fixture fixture;
  const auto messages = Parse(R"([
    {"role":"assistant","content":[{"type":"refusal","refusal":"只读"}]},
    {"role":"assistant","refusal":"field","content":[
      {"type":"refusal","refusal":"part"}]},
    {"role":"assistant","refusal":"field only","content":null}])");
  std::string original;
  {
    ObjectStore objects(fixture.options);
    auto input = Input();
    Set(&input, "messages", messages);
    Q4T_CHECK(Ok(StoredChats(objects).Save(input, Output(), Access())));
    original = OutputJson(ReadRecord(objects, "chatcmpl_test").value);
  }
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  ChatListOptions options;
  options.limit = 1;
  const std::string expected[] = {"只读", "field", "field only"};
  for (size_t i = 0; i < messages.array.size(); ++i) {
    auto page = chats.Messages("chatcmpl_test", options, Access());
    Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
    const auto& item = page.value.GetArray("data")->array.front();
    Q4T_CHECK(item.GetString("refusal") == expected[i]);
    Q4T_CHECK(item.Find("content_parts") &&
              item.Find("content_parts")->IsNull());
    const auto* parts = item.Find("original_content_parts");
    if (i < 2) {
      Q4T_CHECK(parts && OutputJson(*parts) ==
                             OutputJson(*messages.array[i].Find("content")));
    } else {
      Q4T_CHECK(!parts);
    }
    options.after = page.value.GetString("last_id");
    Q4T_CHECK(page.value.GetBool("has_more") == (i < 2));
  }
  Q4T_CHECK(chats.Messages("chatcmpl_test", {}, Access("client:b")).http_status ==
            404);
  Q4T_CHECK(OutputJson(ReadRecord(objects, "chatcmpl_test").value) == original);
  return true;
}

Q4T_TEST(chat_storage_mixed_refusals_project_without_rewriting_history) {
  Fixture fixture;
  const auto messages = Parse(R"([
    {"role":"assistant","content":[{"text":"甲"},{"type":"refusal","refusal":"一"},
      {"type":"text","text":"乙"},{"type":"refusal","refusal":"二"}]},
    {"role":"assistant","refusal":"explicit","content":[
      {"type":"refusal","refusal":"A"},{"type":"refusal","refusal":"B"}]},
    {"role":"assistant","content":[{"type":"refusal","refusal":""}]}
  ])");
  std::string original;
  {
    ObjectStore objects(fixture.options);
    auto input = Input();
    Set(&input, "messages", messages);
    Q4T_CHECK(Ok(StoredChats(objects).Save(input, Output(), Access())));
    original = OutputJson(ReadRecord(objects, "chatcmpl_test").value);
  }
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  const auto first = chats.Messages("chatcmpl_test", {}, Access());
  Q4T_CHECK(Ok(first));
  const auto& rows = first.value.GetArray("data")->array;
  Q4T_CHECK(rows.size() == 3);
  const auto& mixed = rows.front();
  Q4T_CHECK(mixed.GetString("content") == "甲乙" &&
            mixed.GetString("refusal") == "一二");
  const auto* parts = mixed.GetArray("content_parts");
  Q4T_CHECK(parts && parts->array.size() == 2);
  Q4T_CHECK(parts->array[0].GetString("type") == "text" &&
            parts->array[0].GetString("text") == "甲" &&
            parts->array[1].GetString("text") == "乙");
  Q4T_CHECK(rows[1].GetString("refusal") == "explicit");
  Q4T_CHECK(rows[2].Find("refusal")->IsString() &&
            rows[2].GetString("refusal").empty());
  for (size_t i = 0; i < rows.size(); ++i) {
    Q4T_CHECK(OutputJson(*rows[i].Find("original_content_parts")) ==
              OutputJson(*messages.array[i].Find("content")));
    if (i)
      Q4T_CHECK(rows[i].Find("content_parts")->IsNull() &&
                rows[i].Find("content")->IsNull());
  }
  Q4T_CHECK(
      chats.Messages("chatcmpl_test", {}, Access("client:b")).http_status ==
      404);
  Q4T_CHECK(OutputJson(ReadRecord(objects, "chatcmpl_test").value) == original);
  return true;
}

Q4T_TEST(chat_storage_incomplete_or_quota_refusal_never_publishes) {
  Fixture f;
  f.options.max_client_objects = 1;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  auto incomplete = Output();
  auto choices = *incomplete.GetArray("choices");
  Set(&choices.array[0], "finish_reason", Json());
  Set(&incomplete, "choices", choices);
  Q4T_CHECK(chats.Save(Input(), incomplete, Access()).http_status == 400);
  Q4T_CHECK(objects.Health().workers_started == 0);
  Q4T_CHECK(Ok(chats.Save(Input(), Output(), Access())));
  const auto excess = chats.Save(Input(), Output("chatcmpl_2"), Access());
  Q4T_CHECK(excess.http_status == 429 && !excess.commit_unknown);
  Q4T_CHECK(chats.Retrieve("chatcmpl_2", Access()).http_status == 404);
  Q4T_CHECK(chats.List({}, Access()).value.GetArray("data")->array.size() == 1);
  return true;
}

Q4T_TEST(chat_storage_lost_final_receipt_is_retrievable_without_replay) {
  Fixture f;
  ObjectWorkerEntryForTesting("--q4t-object-worker-lost-ack");
  ScopeExit clear([] { ObjectWorkerEntryForTesting({}); });
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").http_status == 404);
  const auto result = chats.Save(Input(), Output(), Access());
  Q4T_CHECK(!result.ok() && result.commit_unknown);
  Q4T_CHECK(result.ClientCode() == "object_commit_unknown");
  const auto json = ErrorWire(result, false);
  Q4T_CHECK(json.find(R"("code":"object_commit_unknown")") != json.npos);
  Q4T_CHECK(json.find("retrieve the original resource") != json.npos);
  const auto stream = ErrorWire(result, true);
  Q4T_CHECK(stream.find(R"("code":"object_commit_unknown")") != stream.npos);
  Q4T_CHECK(stream.find("data: [DONE]") != stream.npos);
  Q4T_CHECK(stream.find("finish_reason") == stream.npos &&
            stream.find("usage") == stream.npos);
  // The client may see the missing receipt before the controller reaps the
  // old worker. Retrieval must use a new owner after that handoff.
  const auto deadline = Access().deadline;
  while (objects.Health().pending ||
         detail::IsolatedCleanupPending(IsolatedWorkerDomain::kObjects)) {
    Q4T_CHECK(Clock::now() < deadline);
    std::this_thread::sleep_for(1ms);
  }
  auto restored = chats.Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(restored) && restored.value.GetString("id") == "chatcmpl_test");
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").value.GetInt("revision") == 1);
  Q4T_CHECK(chats.List({}, Access()).value.GetArray("data")->array.size() == 1);
  return true;
}

Q4T_TEST(chat_history_survives_metadata_but_not_same_second_recreation) {
  Fixture f;
  const std::string id = "chatcmpl_test";
  const auto output = Output(id);
  const auto edit = [&](ObjectStore& objects, bool lookup) {
    return HandleStoredChatRequest(
        objects, "POST", "/v1/chat/completions/" + id,
        lookup ? R"({"metadata":{"a":"old"},"q4t_replay_only":true})"
               : R"({"metadata":{"a":"old"}})",
        Access(), nullptr, false, "edit-key");
  };
  ObjectRequest stale;
  std::string history;
  {
    ObjectStore objects(f.options);
    StoredChats chats(objects);
    Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
    auto page = chats.Messages(id, {}, Access(), nullptr, &history);
    Q4T_CHECK(Ok(page) && history.size() == 32 &&
              !OutputJson(page.value).contains(history));
    const auto wire = CaptureErrorWire(false, [&](int fd) {
      detail::SendStoredChatPage(fd, OutputJson(page.value), Access(), history);
    });
    Q4T_CHECK(wire.contains("X-Q4T-Chat-History: " + history + "\r\n") &&
              wire.contains("Cache-Control: no-store\r\n"));
    const auto record = ReadRecord(objects, id);
    stale.kind = ObjectKind::kChat;
    stale.operation = ObjectOperation::kPut;
    stale.id = id;
    stale.scope = "client:a";
    stale.data = *record.value.Find("data");
    stale.expected_revision = record.value.GetInt("revision");
    stale.expires_at = record.value.GetInt("expires_at");
    Q4T_CHECK(Ok(edit(objects, false)) && Ok(chats.Update(id, {}, Access())));
  }
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  std::string current;
  Q4T_CHECK(Ok(chats.Messages(id, {}, Access(), nullptr, &current)) &&
            current == history);
  const auto replay = edit(objects, true);
  Q4T_CHECK(Ok(replay) &&
            replay.value.Find("metadata")->GetString("a") == "old" &&
            chats.Retrieve(id, Access()).value.Find("metadata")->IsNull());
  Q4T_CHECK(Ok(chats.Erase(id, Access())));
  // Even an exact copy of the content is an independent creation.
  Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
  Q4T_CHECK(Ok(chats.Messages(id, {}, Access(), nullptr, &current)) &&
            current.size() == 32 && current != history);
  for (bool lookup : {true, false}) {
    const auto result = edit(objects, lookup);
    Q4T_CHECK(result.http_status == 409 &&
              result.code == "stored_write_outcome_unknown");
  }
  Q4T_CHECK(objects.Execute(stale, Access().deadline).code ==
            "object_revision_conflict");
  Q4T_CHECK(objects.ExecuteBatch(std::span(&stale, 1), Access().deadline)
                .code == "object_revision_conflict");
  Q4T_CHECK(ReadRecord(objects, id).value.GetInt("revision") == 1);
  Q4T_CHECK(chats.Messages(id, {}, Access("client:b"), nullptr, &current)
                    .http_status == 404 &&
            current.empty());
  return true;
}

Q4T_TEST(chat_history_condition_binds_detail_pages_and_mutations) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  const std::string id = "chatcmpl_test";
  const std::string path = "/v1/chat/completions/" + id;
  const std::string body = R"({"metadata":{"phase":"edited"}})";
  std::string history;
  auto call = [&](std::string method, const std::string& suffix,
                  const std::string& key = "") {
    return HandleStoredChatRequest(objects, method, path + suffix,
                                   method == "POST" ? body : "", Access(),
                                   nullptr, false, key, &history);
  };
  const auto out = Output(id);
  Q4T_CHECK(Ok(chats.Save(Input(), out, Access())));
  const auto detail = call("GET", "");
  const auto first = history;
  const auto pin = "?q4t_history_id=" + first;
  Q4T_CHECK(Ok(detail) && first.size() == 32 &&
            !OutputJson(detail.value).contains(first));
  Q4T_CHECK(Ok(call("POST", pin, "bound")) && Ok(call("POST", pin, "bound")));
  Q4T_CHECK(call("GET", pin).value.Find("metadata")->GetString("phase") ==
                "edited" &&
            history == first);
  Q4T_CHECK(Ok(call("GET", "/messages" + pin + "&limit=1")) &&
            history == first);
  Q4T_CHECK(Ok(call("DELETE", pin)) && history.empty());
  Q4T_CHECK(call("GET", pin).http_status == 404 && history.empty());
  Q4T_CHECK(Ok(chats.Save(Input(), out, Access())));
  Q4T_CHECK(Ok(call("GET", "")) && history.size() == 32 && history != first);
  const auto current = "?q4t_history_id=" + history;
  for (const auto& result :
       {call("GET", pin), call("GET", "/messages" + pin), call("POST", pin),
        call("POST", pin, "bound"), call("POST", pin, "unused"),
        call("DELETE", pin)}) {
    Q4T_CHECK(result.http_status == 409 &&
              result.code == "stored_chat_history_changed" &&
              !OutputJson(result.value).contains(first));
  }
  Q4T_CHECK(history.empty());
  Q4T_CHECK(HandleStoredChatRequest(objects, "GET", path + pin, "",
                                    Access("client:b"))
                .http_status == 404);
  Q4T_CHECK(HandleStoredChatRequest(objects, "DELETE", path + current, "",
                                    Access("client:b"))
                .http_status == 404);
  const auto kept = call("GET", current);
  Q4T_CHECK(Ok(kept) && OutputJson(kept.value) == OutputJson(detail.value));
  Q4T_CHECK(Ok(call("POST", current, "unused")));
  Q4T_CHECK(Ok(call("DELETE", current)));
  return true;
}

Q4T_TEST(chat_history_condition_is_closed_and_precedes_storage) {
  Fixture f;
  ObjectStore objects(f.options);
  const std::string path = "/v1/chat/completions/chatcmpl_test";
  const std::string field = "q4t_history_id=";
  const std::string tag(32, 'a');
  for (const auto& value :
       {std::string{}, tag.substr(1), tag + "b", std::string(32, 'A'),
        tag + "&q4t%5Fhistory_id=" + tag, tag + "&extra=1", tag + "%00"}) {
    for (const auto* method : {"GET", "POST", "DELETE"}) {
      auto reply = HandleStoredChatRequest(
          objects, method, path + "?" + field + value, "", Access());
      Q4T_CHECK(reply.http_status == 400);
    }
  }
  Q4T_CHECK(HandleStoredChatRequest(objects, "GET",
                                    "/v1/chat/completions?" + field + tag, "",
                                    Access())
                .http_status == 400);
  Q4T_CHECK(objects.Health().workers_started == 0);
  return true;
}

Q4T_TEST(chat_history_condition_checked_by_worker_before_atomic_erase) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  ObjectRequest first;
  first.kind = ObjectKind::kChat;
  first.operation = ObjectOperation::kErase;
  first.id = "chatcmpl_first";
  first.scope = "client:a";
  ObjectRequest second = first;
  second.id = "chatcmpl_second";
  Q4T_CHECK(Ok(chats.Save(Input(), Output(first.id), Access())));
  const auto output = Output(second.id);
  Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
  std::string tag;
  Q4T_CHECK(Ok(chats.Messages(second.id, {}, Access(), nullptr, &tag)));
  second.data = Parse(R"({"history_id":")" + tag + R"("})");
  Q4T_CHECK(Ok(chats.Erase(second.id, Access())));
  Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
  ObjectRequest changes[] = {first, second};
  auto batch = [&] { return objects.ExecuteBatch(changes, Access().deadline); };
  Q4T_CHECK(batch().code == "stored_chat_history_changed");
  Q4T_CHECK(Ok(chats.Retrieve(first.id, Access())));
  Q4T_CHECK(Ok(chats.Messages(second.id, {}, Access(), nullptr, &tag)));
  changes[1].data = Parse(R"({"history_id":"bad"})");
  Q4T_CHECK(batch().http_status == 400);
  changes[1].data = Parse(R"({"history_id":")" + tag + R"("})");
  Q4T_CHECK(Ok(batch()));
  Q4T_CHECK(chats.Retrieve(first.id, Access()).http_status == 404 &&
            chats.Retrieve(second.id, Access()).http_status == 404);
  return true;
}

Q4T_TEST(chat_history_legacy_reads_and_receipt_binding) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  const std::string id = "chatcmpl_test";
  const std::string path = "/v1/chat/completions/" + id;
  const auto output = Output(id);
  Q4T_CHECK(Ok(chats.Save(Input(), output, Access())));
  const auto record = ReadRecord(objects, id);
  ObjectRequest legacy;
  legacy.kind = ObjectKind::kChat;
  legacy.operation = ObjectOperation::kPut;
  legacy.scope = "client:a";
  legacy.id = id;
  legacy.created_at = output.GetInt("created");
  legacy.data = *record.value.Find("data");
  std::erase_if(legacy.data.object,
                [](const auto& field) { return field.first == "history_id"; });
  Q4T_CHECK(Ok(chats.Erase(id, Access())) &&
            Ok(objects.Execute(legacy, Access().deadline)));
  std::string history = "stale";
  Q4T_CHECK(Ok(chats.Messages(id, {}, Access(), nullptr, &history)) &&
            history.empty());
  std::string tag(32, 'a');
  Q4T_CHECK(Ok(chats.Retrieve(id, Access(), nullptr, {}, &history)) &&
            history.empty());
  Q4T_CHECK(chats.Retrieve(id, Access(), nullptr, {}, &history, tag)
                .http_status == 409);
  Q4T_CHECK(chats.Erase(id, Access(), tag).http_status == 409);
  const std::string body = R"({"metadata":{"old":"edit"}})";
  auto input = Parse(body);
  StoredWrite old;
  Q4T_CHECK(Ok(old.Prepare("unbound", path, input)));
  Q4T_CHECK(Ok(objects.Execute(old.Receipt(Access(), id), Access().deadline)));
  const auto edit = [&](const std::string& key, bool retry) {
    return HandleStoredChatRequest(objects, "POST", path, body, Access(),
                                   nullptr, retry, key);
  };
  Q4T_CHECK(edit("unbound", true).code == "stored_write_outcome_unknown");
  Q4T_CHECK(Ok(edit("bound", false)) && Ok(chats.Update(id, {}, Access())) &&
            Ok(edit("bound", true)));
  Q4T_CHECK(Ok(chats.Erase(id, Access())) &&
            Ok(chats.Save(Input(), output, Access())));
  Q4T_CHECK(edit("bound", true).code == "stored_write_outcome_unknown");
  legacy.expected_revision = 1;
  Q4T_CHECK(objects.Execute(legacy, Access().deadline).code ==
            "object_revision_conflict");
  Q4T_CHECK(Ok(chats.Erase(id, Access())));
  legacy.expected_revision = 0;
  Set(&legacy.data, "history_id", String("bad\r\nvalue"));
  Q4T_CHECK(Ok(objects.Execute(legacy, Access().deadline)));
  Q4T_CHECK(chats.Messages(id, {}, Access(), nullptr, &history).code ==
                "chat_state_invalid" &&
            history.empty());
  return true;
}

Q4T_TEST(chat_creation_history_is_bound_before_first_read) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  const std::string id = "test_chat", tag(32, 'a');
  const auto answer = Output(id);
  ChatCreationClaim claim{Access().scope, id, {}, tag};
  for (auto bad : {ChatCreationClaim{"client:b", id, {}, tag},
                   ChatCreationClaim{Access().scope, "other", {}, tag},
                   ChatCreationClaim{Access().scope, id, {}, "bad"}}) {
    Q4T_CHECK(!chats.Save(Input(), answer, Access(), {}, nullptr, bad).ok());
    Q4T_CHECK(chats.Retrieve(id, Access()).http_status == 404);
  }
  Q4T_CHECK(Ok(chats.Save(Input(), answer, Access(), {}, nullptr, claim)));
  std::string actual;
  Q4T_CHECK(Ok(chats.Retrieve(id, Access(), nullptr, {}, &actual, tag)) &&
            actual == tag);
  Q4T_CHECK(Ok(chats.Erase(id, Access())));
  Q4T_CHECK(Ok(chats.Save(Input(), answer, Access())));
  Q4T_CHECK(chats.Retrieve(id, Access(), nullptr, {}, &actual, tag).code ==
                "stored_chat_history_changed" &&
            actual.empty());
  return true;
}

Q4T_TEST(chat_creation_history_header_never_substitutes_for_commit) {
  const std::string tag(32, 'a');
  for (bool stream : {true, false}) {
    const auto capture = [&](std::string_view history) {
      return CaptureErrorWire(false, [&](int fd) {
        if (!stream) {
          detail::SendChatJson(fd, "{}", {}, history);
          return;
        }
        auto* context = detail::HttpResponseContext::Current(fd);
        if (detail::BeginChatStream(fd, context->State(), {}, history))
          SendChatStorageError(fd, 503, "uncertain", "object_commit_unknown");
      });
    };
    Q4T_CHECK(capture(tag + "\r\nX-Test: bad").empty());
    Q4T_CHECK(!capture({}).contains("X-Q4T-Chat-History"));
    const auto wire = capture(tag);
    Q4T_CHECK(wire.contains("X-Q4T-Chat-History: " + tag + "\r\n") &&
              wire.find(tag) == wire.rfind(tag) &&
              wire.find(tag) < wire.find("\r\n\r\n"));
    if (stream) {
      Q4T_CHECK(wire.contains("object_commit_unknown") &&
                !wire.contains("finish_reason"));
    } else {
      Q4T_CHECK(wire.ends_with("\r\n\r\n{}"));
    }
  }
  return true;
}

Q4T_TEST(chat_creation_claim_survives_restart_and_id_reuse) {
  Fixture f;
  const auto source = Input();
  const auto body = OutputJson(source);
  auto query = source;
  Set(&query, "q4t_replay_only", Parse("true"));
  const auto lookup = OutputJson(query);
  const std::string id = "chatcmpl-auto-test";
  const std::string key = "opaque-create-key";
  StoredWrite write;
  ChatCreationClaim claim;
  Json options;
  {
    ObjectStore objects(f.options);
    for (bool retry : {true, false}) {
      const auto check =
          LookupChatCreation(objects, Access(), retry ? body : lookup, key,
                             retry, &write, &options);
      Q4T_CHECK(check.code == "stored_write_outcome_unknown" &&
                !write.Enabled());
    }
    Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, key, false, &write,
                                    &options)));
    Q4T_CHECK(write.Enabled());
    Q4T_CHECK(Ok(ClaimChatCreation(objects, Access(), write, id, &claim)));
    Q4T_CHECK(!claim.nonce.empty() && claim.completion_id == id);
    claim.history_id = detail::NewRequestId("");
    auto marker = write.Find(objects, Access());
    Q4T_CHECK(marker && Ok(*marker));
    const auto raw = OutputJson(marker->value);
    Q4T_CHECK(!raw.contains(key) && !raw.contains("read project records"));
    Q4T_CHECK(StoredChats(objects)
                  .List({}, Access())
                  .value.GetArray("data")
                  ->array.empty());
  }
  {
    ObjectStore objects(f.options);
    Q4T_CHECK(LookupChatCreation(objects, Access(), body, key, false, &write,
                                 &options)
                  .code == "stored_write_outcome_unknown");
    Q4T_CHECK(!write.Enabled());
    auto wrong = claim;
    wrong.scope = "client:b";
    StoredChats chats(objects);
    Q4T_CHECK(
        !chats.Save(source, Output(id), Access(), {}, nullptr, wrong).ok());
    Q4T_CHECK(!chats.Save(source, Output("wrong"), Access(), {}, nullptr, claim)
                   .ok());
    const auto saved = FinalizeStoredChat(
        &objects, source, OutputJson(Output(id)), Access(), {}, nullptr, claim);
    Q4T_CHECK(Ok(saved) && !OutputJson(saved.value).contains(claim.nonce));
    Q4T_CHECK(Ok(chats.Update(id, Parse(R"({"project":"new"})"), Access())));
  }
  ObjectStore objects(f.options);
  for (bool retry : {true, false}) {
    std::string history;
    auto result = LookupChatCreation(objects, Access(), retry ? body : lookup,
                                     key, retry, &write, &options, nullptr,
                                     &history);
    Q4T_CHECK(history == claim.history_id && history.size() == 32);
    const auto replay = CaptureErrorWire(false, [&](int fd) {
      SendChatReplay(fd, result.value, options, Access(), history);
    });
    Q4T_CHECK(replay.contains("X-Q4T-Chat-History: " + history + "\r\n") &&
              !replay.contains(claim.nonce) &&
              replay.ends_with("\r\n\r\n" + OutputJson(result.value)));
    Q4T_CHECK(Ok(result) && !write.Enabled() && options.IsNull() &&
              result.value.GetString("id") == id &&
              result.value.Find("metadata")->GetString("project") == "new");
    Q4T_CHECK(!OutputJson(result.value).contains(claim.nonce));
    Q4T_CHECK(LookupChatCreation(objects, Access("client:b"), lookup, key,
                                 retry, &write, &options, nullptr, &history)
                  .code == "stored_write_outcome_unknown");
    Q4T_CHECK(history.empty());
  }
  Q4T_CHECK(LookupChatCreation(objects, Access(), OutputJson(Input("null")),
                               key, false, &write, &options)
                .code == "idempotency_key_conflict");
  Q4T_CHECK(HandleConversationRequest(objects, "POST", "/v1/conversations",
                                      "{}", Access(), nullptr, nullptr, false,
                                      key)
                .code == "idempotency_key_conflict");
  Q4T_CHECK(ReadRecord(objects, id).value.GetInt("revision") == 2);
  StoredChats chats(objects);
  Q4T_CHECK(Ok(chats.Erase(id, Access())));
  Q4T_CHECK(
      LookupChatCreation(objects, Access(), body, key, false, &write, &options)
          .code == "stored_write_outcome_unknown");
  Q4T_CHECK(Ok(chats.Save(source, Output(id), Access())));
  Q4T_CHECK(LookupChatCreation(objects, Access(), lookup, key, false, &write,
                               &options)
                .code == "stored_write_outcome_unknown");
  return true;
}

Q4T_TEST(chat_creation_duplicate_plans_grant_only_one_execution) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto body = OutputJson(Input());
  StoredWrite a, b;
  Json options;
  for (auto* plan : {&a, &b}) {
    Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "race", false,
                                    plan, &options)));
    Q4T_CHECK(plan->Enabled());
  }
  ObjectReply first, second;
  ChatCreationClaim x, y;
  std::thread worker([&] {
    first = ClaimChatCreation(objects, Access(), a, "chatcmpl-auto-x", &x);
  });
  second = ClaimChatCreation(objects, Access(), b, "chatcmpl-auto-y", &y);
  worker.join();
  Q4T_CHECK(first.ok() != second.ok());
  Q4T_CHECK((first.ok() ? second : first).code ==
            "stored_write_outcome_unknown");
  Q4T_CHECK(first.ok() == !x.nonce.empty() && second.ok() == !y.nonce.empty());
  const auto& winner = first.ok() ? x : y;
  StoredChats chats(objects);
  Q4T_CHECK(Ok(chats.Save(Input(), Output(winner.completion_id), Access(), {},
                          nullptr, winner)));
  const auto result =
      LookupChatCreation(objects, Access(), body, "race", false, &a, &options);
  Q4T_CHECK(Ok(result) &&
            result.value.GetString("id") == winner.completion_id &&
            !a.Enabled());
  return true;
}

Q4T_TEST(chat_creation_claim_rejection_and_quota_never_authorize_replay) {
  Fixture f;
  f.options.max_client_objects = 1;
  ObjectStore objects(f.options);
  StoredWrite write;
  Json options;
  for (const auto* bad : {"{}", R"({"store":null})", R"({"store":false})",
                          R"({"store":true,"q4t_replay_only":false})",
                          R"({"store":true,"q4t_replay_only":null})",
                          R"({"store":true,"store":false})"}) {
    Q4T_CHECK(
        LookupChatCreation(objects, Access(), bad, "k", false, &write, &options)
            .http_status == 400);
    Q4T_CHECK(!write.Enabled());
  }
  Q4T_CHECK(objects.Health().workers_started == 0);
  const auto body = OutputJson(Input());
  Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "k", false, &write,
                                  &options)));
  ChatCreationClaim first, second;
  Q4T_CHECK(Ok(ClaimChatCreation(objects, Access(), write,
                                 "chatcmpl-auto-quota", &first)));
  Q4T_CHECK(StoredChats(objects)
                .Save(Input(), Output(first.completion_id), Access(), {},
                      nullptr, first)
                .http_status == 429);
  Q4T_CHECK(
      LookupChatCreation(objects, Access(), body, "k", false, &write, &options)
          .code == "stored_write_outcome_unknown");
  Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "new", false, &write,
                                  &options)));
  Q4T_CHECK(
      ClaimChatCreation(objects, Access(), write, "chatcmpl-auto-q", &second)
          .http_status == 429);
  Q4T_CHECK(second.nonce.empty());
  return true;
}

Q4T_TEST(chat_creation_lost_ack_at_claim_or_completion) {
  for (bool at_claim : {true, false}) {
    Fixture f;
    ChatCreationClaim claim;
    const auto body = OutputJson(Input());
    const std::string id = "chatcmpl-auto-uncertain";
    StoredWrite write;
    Json options;
    if (!at_claim) {
      ObjectStore objects(f.options);
      Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "lost", false,
                                      &write, &options)));
      Q4T_CHECK(Ok(ClaimChatCreation(objects, Access(), write, id, &claim)));
    }
    {
      ObjectWorkerEntryForTesting("--q4t-object-worker-lost-ack");
      ScopeExit clear([] { ObjectWorkerEntryForTesting({}); });
      ObjectStore objects(f.options);
      if (at_claim)
        Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "lost", false,
                                        &write, &options)));
      const auto result =
          at_claim ? ClaimChatCreation(objects, Access(), write, id, &claim)
                   : StoredChats(objects).Save(Input(), Output(id), Access(),
                                               {}, nullptr, claim);
      Q4T_CHECK(!result.ok() && result.commit_unknown);
      if (at_claim) Q4T_CHECK(claim.nonce.empty() && result.value.IsNull());
    }
    const auto deadline = Access().deadline;
    while (detail::IsolatedCleanupPending(IsolatedWorkerDomain::kObjects)) {
      Q4T_CHECK(Clock::now() < deadline);
      std::this_thread::sleep_for(1ms);
    }
    ObjectStore objects(f.options);
    auto marker = write.Find(objects, Access());
    Q4T_CHECK(marker && Ok(*marker));
    auto result = LookupChatCreation(objects, Access(), body, "lost", false,
                                     &write, &options);
    Q4T_CHECK(!write.Enabled());
    if (at_claim) {
      Q4T_CHECK(result.code == "stored_write_outcome_unknown");
    } else {
      Q4T_CHECK(Ok(result) && result.value.GetString("id") == id);
    }
  }
  return true;
}

Q4T_TEST(chat_creation_stream_recovers_tools_and_original_usage) {
  Fixture f;
  ObjectStore objects(f.options);
  auto request = Input();
  Set(&request, "request_id", String("test_chat"));
  Set(&request, "stream", Parse("true"));
  Set(&request, "stream_options",
      Parse(R"({"include_usage":true,"include_obfuscation":false})"));
  Json options;
  StoredWrite write;
  const auto body = OutputJson(request);
  Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "chat", false,
                                  &write, &options)));
  ChatCreationClaim claim;
  Q4T_CHECK(
      Ok(ClaimChatCreation(objects, Access(), write, "test_chat", &claim)));
  auto answer = Output("test_chat");
  Set(&answer, "choices",
      Parse(R"([{"index":0,"finish_reason":"tool_calls","logprobs":null,)"
            R"("message":{"role":"assistant","content":null,)"
            R"("tool_calls":[{"type":"function","id":"a",)"
            R"("function":{"name":"record","arguments":"{}"}},)"
            R"({"type":"custom","id":"b","custom":{"name":"line",)"
            R"("input":"资料"}}]}}])"));
  const auto stored =
      StoredChats(objects).Save(request, answer, Access(), {}, nullptr, claim);
  Q4T_CHECK(Ok(stored));
  Set(&request, "q4t_replay_only", Parse("true"));
  std::string history;
  auto result = LookupChatCreation(objects, Access(), OutputJson(request),
                                   "chat", false, &write, &options, nullptr,
                                   &history);
  Q4T_CHECK(history.size() == 32);
  Q4T_CHECK(Ok(result) && !write.Enabled() && options.GetBool("include_usage"));
  Q4T_CHECK(OutputJson(result.value) == OutputJson(stored.value));
  const auto wire = CaptureErrorWire(false, [&](int fd) {
    SendChatReplay(fd, result.value, options, Access(), history);
  });
  Q4T_CHECK(wire.contains("X-Q4T-Chat-History: " + history + "\r\n") &&
            wire.contains("text/event-stream") &&
            !wire.contains("obfuscation") && !wire.contains(claim.nonce) &&
            wire.ends_with("data: [DONE]\r\n\r\n"));
  Q4T_CHECK(wire.contains(R"("index":0,"function":)") &&
            wire.contains(R"("index":1,"custom":)") &&
            wire.contains(R"("input":"资料")") &&
            wire.contains(R"("finish_reason":"tool_calls")") &&
            wire.contains(R"("total_tokens":13)"));
  Set(&request, "stream", Parse("false"));
  Q4T_CHECK(LookupChatCreation(objects, Access(), OutputJson(request), "chat",
                               false, &write, &options)
                .code == "idempotency_key_conflict");
  return true;
}

Q4T_TEST(chat_creation_read_pressure_keeps_original_claim) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredWrite write;
  ChatCreationClaim claim;
  Json options;
  const auto body = OutputJson(Input());
  const std::string id = "chatcmpl-auto-large";
  Q4T_CHECK(Ok(LookupChatCreation(objects, Access(), body, "large", false,
                                  &write, &options)));
  Q4T_CHECK(Ok(ClaimChatCreation(objects, Access(), write, id, &claim)));
  auto response = Output(id);
  Set(&response, "choices",
      Parse(R"([{"index":0,"finish_reason":"stop","logprobs":null,)"
            R"("message":{"role":"assistant","content":")" +
            std::string(70000, 'X') + R"("}}])"));
  const auto saved = StoredChats(objects).Save(Input(), response, Access(), {},
                                               nullptr, claim);
  Q4T_CHECK(Ok(saved));
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease lease(budget);
  const auto failed = LookupChatCreation(objects, Access(), body, "large", true,
                                         &write, &options, &lease);
  Q4T_CHECK(failed.http_status == 503 && failed.value.IsNull() &&
            failed.code == "chat_page_memory_exhausted" && !write.Enabled() &&
            budget.Used() == 0);
  const auto recovered = LookupChatCreation(objects, Access(), body, "large",
                                            false, &write, &options);
  Q4T_CHECK(Ok(recovered) && !write.Enabled() &&
            OutputJson(recovered.value) == OutputJson(saved.value));
  return true;
}

Q4T_TEST(chat_storage_actual_creation_order_and_absolute_expiry) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  Q4T_CHECK(Ok(chats.Save(Input(), Output("chatcmpl_new", 1), Access())));
  Q4T_CHECK(Ok(chats.Save(Input(), Output("chatcmpl_old", 1000), Access())));
  Q4T_CHECK(chats.List({}, Access()).value.GetString("first_id") ==
            "chatcmpl_old");
  auto record = ReadRecord(objects, "chatcmpl_old");
  ObjectRequest change;
  change.kind = ObjectKind::kChat;
  change.scope = "client:a";
  change.id = "chatcmpl_old";
  change.operation = ObjectOperation::kPut;
  change.expected_revision = 1;
  change.data = *record.value.Find("data");
  change.created_at = std::time(nullptr);
  Q4T_CHECK(objects.Execute(change, Access().deadline).http_status == 400);
  change.created_at = 0;
  change.expires_at = std::time(nullptr) - 1;
  Q4T_CHECK(objects.Execute(change, Access().deadline).http_status == 404);
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_old").value.GetInt("revision") == 1);
  change.expires_at = std::time(nullptr) + 100;
  const auto written = objects.Execute(change, Access().deadline);
  Q4T_CHECK(Ok(written));
  const auto expiry = written.value.GetInt("expires_at");
  Q4T_CHECK(Ok(chats.Update("chatcmpl_old", Json(), Access())));
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_old").value.GetInt("expires_at") ==
            expiry);
  return true;
}

Q4T_TEST(chat_storage_api_contract_rejects_before_io) {
  Fixture f;
  ObjectStore objects(f.options);
  struct Case {
    const char* method;
    const char* path;
    const char* body;
    int status;
  };
  const Case cases[] = {
      {"GET", "/v1/chat/completions?limit=0", "", 400},
      {"GET", "/v1/chat/completions?order=up", "", 400},
      {"GET", "/v1/chat/completions?metadata[a]=x&metadata%5Ba%5D=y", "", 400},
      {"GET", "/v1/chat/completions?user=client-b", "", 400},
      {"GET", "/v1/chat/completions/chat_1?limit=1", "", 400},
      {"GET", "/v1/chat/completions/chat_1/messages?model=x", "", 400},
      {"GET", "/v1/chat/completions/chat_1/messages?after=%00", "", 400},
      {"GET", "/v1/chat/completions/../messages", "", 400},
      {"GET", "/v1/chat/completions/chat_1/other", "", 404},
      {"DELETE", "/v1/chat/completions/chat_1/messages", "", 405},
      {"POST", "/v1/chat/completions/chat_1", "{}", 400},
      {"POST", "/v1/chat/completions/chat_1", R"({"metadata":{},"model":"x"})",
       400},
      {"POST", "/v1/chat/completions/chat_1", R"({"metadata":{"x":1}})", 400},
      {"POST", "/v1/chat/completions/chat_1",
       R"({"metadata":{},"metadata":null})", 400},
      {"GET", "/v1/chat/completions", "{}", 400},
  };
  for (const auto& test : cases) {
    const auto result = HandleStoredChatRequest(objects, test.method, test.path,
                                                test.body, Access());
    if (result.http_status != test.status)
      std::fprintf(stderr, "%s -> %d %s\n", test.path, result.http_status,
                   result.message.c_str());
    Q4T_CHECK(result.http_status == test.status);
  }
  Q4T_CHECK(objects.Health().workers_started == 0);
  Q4T_CHECK(StoredChatMethodAllowed("GET", "/v1/chat/completions?limit=1"));
  Q4T_CHECK(StoredChatMethodAllowed("POST", "/v1/chat/completions/chat_1"));
  Q4T_CHECK(!StoredChatMethodAllowed("DELETE",
                                     "/v1/chat/completions/chat_1/messages"));
  return true;
}

Q4T_TEST(chat_storage_retried_delete_never_erases_a_replacement) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  constexpr auto path = "/v1/chat/completions/chatcmpl_test";
  auto erase = [&](bool retry) {
    return HandleStoredChatRequest(objects, "DELETE", path, "", Access(),
                                   nullptr, retry);
  };
  auto refused = [&]() {
    const auto reply = erase(true);
    return reply.http_status == 409 &&
           reply.code == "stored_write_outcome_unknown";
  };
  Q4T_CHECK(refused() && objects.Health().workers_started == 0);
  Q4T_CHECK(HandleStoredChatRequest(objects, "DELETE", path, "{}", Access(),
                                    nullptr, true).http_status == 400);
  Q4T_CHECK(HandleStoredChatRequest(objects, "DELETE",
                                    std::string(path) + "?bogus=1", "",
                                    Access(), nullptr, true).http_status == 400);
  const auto completion = Output();
  Q4T_CHECK(Ok(chats.Save(Input(), completion, Access())));
  Q4T_CHECK(refused() && Ok(erase(false)) && refused());
  Q4T_CHECK(Ok(chats.Save(Input(R"({"project":"next"})"), completion,
                          Access())));
  Q4T_CHECK(refused());
  const auto current = chats.Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(current) &&
            current.value.Find("metadata")->GetString("project") == "next");
  Q4T_CHECK(Ok(erase(false)) && erase(false).http_status == 404);
  return true;
}

Q4T_TEST(chat_storage_api_query_filters_update_and_delete) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  Q4T_CHECK(Ok(chats.Save(Input(R"({"topic":"a b"})"), Output(), Access())));
  const auto page = HandleStoredChatRequest(
      objects, "GET",
      "/v1/chat/completions?metadata%5Btopic%5D=a+b&model=q4t&limit=1", "",
      Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1 &&
            !page.value.GetBool("has_more"));
  const auto update = HandleStoredChatRequest(
      objects, "POST", "/v1/chat/completions/chatcmpl_test",
      R"({"metadata":null})", Access());
  Q4T_CHECK(Ok(update) && update.value.Find("metadata")->IsNull());
  const auto messages = HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions/chatcmpl_test/messages?order=desc",
      "", Access());
  Q4T_CHECK(Ok(messages) && messages.value.GetArray("data")->array.size() == 1);
  const auto deleted = HandleStoredChatRequest(
      objects, "DELETE", "/v1/chat/completions/chatcmpl_test", "", Access());
  Q4T_CHECK(Ok(deleted) && deleted.value.GetBool("deleted"));
  return true;
}

Q4T_TEST(chat_storage_query_utf8_and_nullable_metadata) {
  Fixture f;
  ObjectStore objects(f.options);
  for (const auto* suffix : {"metadata=object", "metadata=&metadata[a]=b",
                             "metadata[a]=b&metadata=", "metadata[a]=%FF",
                             "metadata[%C0%AF]=x", "metadata[a]=%ED%A0%80"}) {
    const auto reply = HandleStoredChatRequest(
        objects, "GET", std::string("/v1/chat/completions?") + suffix, "",
        Access());
    Q4T_CHECK(reply.http_status == 400);
  }
  Q4T_CHECK(objects.Health().workers_started == 0);
  auto query = ParseApplicationQuery("metadata%5Btopic%5D=%E8%B5%84%E6%96%99");
  Q4T_CHECK(Ok(query) && query.value.GetString("metadata[topic]") == "资料");
  Q4T_CHECK(Ok(StoredChats(objects).Save(Input(), Output(), Access())));
  const auto page = HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions?metadata=", "", Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
  const auto hidden = HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions?metadata=&model=missing", "",
      Access());
  Q4T_CHECK(Ok(hidden) && hidden.value.GetArray("data")->array.empty());
  return true;
}

Q4T_TEST(chat_storage_generation_contract_accepts_only_real_options) {
  auto input = Input();
  std::string param;
  Q4T_CHECK(ValidateChatContract(input, "q4t", false, &param));
  Set(&input, "store", Parse("null"));
  Q4T_CHECK(ValidateChatContract(input, "q4t", false, &param));
  Set(&input, "store", String("true"));
  Q4T_CHECK(!ValidateChatContract(input, "q4t", false, &param) &&
            param == "store");
  Set(&input, "store", Parse("true"));
  Set(&input, "metadata", Parse(R"({"key":42})"));
  Q4T_CHECK(!ValidateChatContract(input, "q4t", false, &param) &&
            param == "metadata.key");
  Set(&input, "metadata", Json());
  auto messages = *input.GetArray("messages");
  messages.array.resize(4097, messages.array.front());
  Set(&input, "messages", messages);
  Q4T_CHECK(!ValidateChatContract(input, "q4t", false, &param) &&
            param == "messages");
  return true;
}

Q4T_TEST(chat_storage_stream_collection_keeps_choices_and_token_probabilities) {
  Fixture f;
  ObjectStore objects(f.options);
  auto input = Input();
  Set(&input, "stream", Parse("true"));
  Set(&input, "n", Parse("2"));
  Set(&input, "enable_thinking", Parse("false"));
  ChatChoices choices(2, false);
  for (int i = 0; i < 2; ++i) {
    ChatResponseParser parser;
    Q4T_CHECK(parser.Init(input, "<think>\n\n</think>\n\n", "chat_test", true));
    TokenLogprobs probabilities(true);
    const std::string text = "资料✅";
    SampledToken token{7, -0.25, {{7, -0.25}}};
    Q4T_CHECK(probabilities.Push(token, text, [&](int32_t, std::string* value) {
      *value = text;
      return q4t::Status();
    }));
    detail::Utf8Stream utf8;
    std::vector<detail::Utf8Span> spans;
    const auto normalized = utf8.Append(text, &spans);
    probabilities.Map(spans);
    std::vector<ResponseDelta> deltas;
    Q4T_CHECK(parser.Append(normalized, &deltas));
    std::string sent;
    for (const auto& delta : deltas) {
      std::string probability;
      Q4T_CHECK(probabilities.Emit(delta, &probability));
      if (delta.kind == ResponseDelta::Kind::kContent) sent += delta.text;
    }
    deltas.clear();
    Q4T_CHECK(parser.Finish(false, &deltas));
    Q4T_CHECK(sent == text);
    Q4T_CHECK(choices.Add(i, parser.MessageJson(), "stop", probabilities.Json(),
                          10, 1, 0, false, -1, 0, 0));
  }
  std::string response;
  Q4T_CHECK(
      choices.Json("chatcmpl_stream", "q4t", std::time(nullptr), &response));
  const auto final = FinalizeStoredChat(&objects, input, response, Access());
  Q4T_CHECK(Ok(final));
  const auto restored =
      StoredChats(objects).Retrieve("chatcmpl_stream", Access());
  Q4T_CHECK(Ok(restored) &&
            OutputJson(restored.value) == OutputJson(final.value));
  Q4T_CHECK(restored.value.GetArray("choices")->array.size() == 2);
  for (const auto& choice : restored.value.GetArray("choices")->array) {
    Q4T_CHECK(choice.Find("message")->GetString("content") == "资料✅");
    const auto& probability =
        choice.Find("logprobs")->GetArray("content")->array.front();
    Q4T_CHECK(probability.GetNumber("logprob") == -0.25 &&
              probability.GetArray("bytes")->array.size() == 9);
  }
  Q4T_CHECK(restored.value.Find("usage")->GetInt("completion_tokens") == 2);
  return true;
}

Q4T_TEST(chat_storage_cancel_before_commit_never_creates_success) {
  Fixture f;
  ObjectStore objects(f.options);
  auto access = Access();
  access.cancelled = [] { return true; };
  const auto final =
      FinalizeStoredChat(&objects, Input(), OutputJson(Output()), access);
  Q4T_CHECK(final.http_status == 499 && !final.commit_unknown);
  Q4T_CHECK(final.ClientCode() == "object_cancelled" &&
            final.ClientMessage() == final.message);
  Q4T_CHECK(
      StoredChats(objects).Retrieve("chatcmpl_test", Access()).http_status ==
      404);
  return true;
}

Q4T_TEST(chat_storage_admits_dense_history_before_generation_and_save) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  auto input = Input();
  auto parts = Parse("[]");
  parts.array.assign(250, Parse(R"({"type":"text","text":"x "})"));
  auto messages = *input.GetArray("messages");
  Set(&messages.array.front(), "content", parts);
  Set(&input, "messages", messages);
  Q4T_CHECK(OutputJson(input).size() < 65536);
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget([](uint64_t n) { return n <= available; });
  OptionalMemoryLease denied(budget);
  auto error = ReserveStoredChatInput(input, denied);
  Q4T_CHECK(error.http_status == 503 && !error.commit_unknown &&
            error.code == "chat_save_memory_exhausted");
  auto result = chats.Save(input, Output(), Access(), {}, &denied);
  Q4T_CHECK(result.code == error.code && !result.commit_unknown);
  Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").http_status == 404);
  auto ephemeral = input;
  Set(&ephemeral, "store", Parse("false"));
  Q4T_CHECK(Ok(ReserveStoredChatInput(ephemeral, denied)));
  Q4T_CHECK(Ok(chats.Save(Input(), Output("small"), Access(), {}, &denied)));
  Q4T_CHECK(budget.Used() == 0);
  available = 1ULL << 30;
  {
    OptionalMemoryLease lease(budget);
    Q4T_CHECK(Ok(ReserveStoredChatInput(input, lease)));
    const auto held = budget.Used();
    Q4T_CHECK(held > 65536);
    available = OptionalMemoryBudget::kMargin + held;
    OptionalMemoryLease competing(budget);
    Q4T_CHECK(!competing.Acquire(1));
    auto failed = FinalizeStoredChat(&objects, input, OutputJson(Output()),
                                     Access(), {}, &lease);
    Q4T_CHECK(failed.code == error.code && budget.Used() == held);
    Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").http_status == 404);
    available = 1ULL << 30;
    auto saved = FinalizeStoredChat(&objects, input, OutputJson(Output()),
                                    Access(), {}, &lease);
    Q4T_CHECK(Ok(saved) && budget.Used() > held);
    const auto stored = ReadRecord(objects, "chatcmpl_test");
    Q4T_CHECK(Ok(stored));
    const auto& row =
        stored.value.Find("data")->GetArray("messages")->array.front();
    Q4T_CHECK(row.GetString("content").size() == 500 &&
              OutputJson(*row.Find("content_parts")) == OutputJson(parts));
  }
  Q4T_CHECK(!budget.Used());
  return true;
}

Q4T_TEST(chat_storage_rechecks_output_and_snapshot_cost_before_publish) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget([](uint64_t n) { return n <= available; });
  auto output = Output();
  auto choices = *output.GetArray("choices");
  auto message = *choices.array.front().Find("message");
  Set(&message, "content", String(std::string(66000, 'x')));
  Set(&choices.array.front(), "message", std::move(message));
  Set(&output, "choices", std::move(choices));
  const auto input = Input();
  {
    OptionalMemoryLease lease(budget);
    Q4T_CHECK(Ok(ReserveStoredChatInput(input, lease)) && !budget.Used());
    const auto failed = chats.Save(input, output, Access(), {}, &lease);
    Q4T_CHECK(failed.code == "chat_save_memory_exhausted");
    auto snapshots = Parse("[]");
    snapshots.array.push_back(String(std::string(66000, 's')));
    const auto bound = chats.Save(input, Output(), Access(), snapshots, &lease);
    Q4T_CHECK(bound.code == failed.code && !budget.Used());
    available = 1ULL << 30;
    const auto invalid =
        chats.Save(input, Output(), Access(), snapshots, &lease);
    Q4T_CHECK(!invalid.ok() && invalid.code != failed.code);
    Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").http_status == 404);
  }
  Q4T_CHECK(!budget.Used());
  {
    OptionalMemoryLease lease(budget);
    Q4T_CHECK(lease.Acquire(8 << 20));
    available = OptionalMemoryBudget::kMargin;
    const auto failed = chats.Save(input, output, Access(), {}, &lease);
    Q4T_CHECK(failed.code == "chat_save_memory_exhausted");
    Q4T_CHECK(ReadRecord(objects, "chatcmpl_test").http_status == 404);
  }
  Q4T_CHECK(!budget.Used());
  return true;
}

Q4T_TEST(chat_storage_large_original_parts_survive_update_and_restart) {
  Fixture fixture;
  const std::string original =
      "data:application/pdf;base64," + std::string(17ULL << 20, 'A') + "TAIL";
  auto input = Input();
  auto messages = Parse(R"([{"role":"user","content":[{"type":"file",
    "file":{"filename":"original.pdf","file_data":""}}]}])");
  auto file = *messages.array[0].GetArray("content")->array[0].Find("file");
  Set(&file, "file_data", String(original));
  auto part = messages.array[0].GetArray("content")->array[0];
  Set(&part, "file", file);
  auto parts = Parse("[]");
  parts.array.push_back(part);
  Set(&messages.array[0], "content", parts);
  Set(&input, "messages", messages);
  {
    ObjectStore objects(fixture.options);
    StoredChats chats(objects);
    auto access = Access();
    access.deadline = Clock::now() + 30s;
    Q4T_CHECK(Ok(chats.Save(input, Output(), access)));
    Q4T_CHECK(Ok(chats.Update("chatcmpl_test", Parse(R"({"phase":"updated"})"),
                              access)));
  }
  ObjectStore objects(fixture.options);
  auto access = Access();
  access.deadline = Clock::now() + 30s;
  // Actual public handler, not a synthetic decoder or direct durable reader.
  const auto page = HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions/chatcmpl_test/messages", {},
      access);
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
  const auto& message = page.value.GetArray("data")->array[0];
  Q4T_CHECK(message.GetArray("content_parts")
                ->array[0]
                .Find("file")
                ->GetString("file_data") == original);
  Q4T_CHECK(OutputJson(page.value).find("_q4t_application_payload") ==
            std::string::npos);
  StoredChats chats(objects);
  const auto metadata = chats.Retrieve("chatcmpl_test", access);
  Q4T_CHECK(Ok(metadata) &&
            metadata.value.Find("metadata")->GetString("phase") == "updated");
  Q4T_CHECK(
      chats.Messages("chatcmpl_test", {}, Access("client:other")).http_status ==
      404);
  return true;
}

Q4T_TEST(stored_chat_attribution_private_scoped_and_retained_on_update) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  auto request = Input();
  Set(&request, "safety_identifier", String("private-reader\n42"));
  Set(&request, "service_tier", String("fast"));
  auto output = Output();
  Set(&output, "service_tier", String("default"));
  Q4T_CHECK(Ok(chats.Save(request, output, Access())));
  const auto before = ReadRecord(objects, "chatcmpl_test");
  Q4T_CHECK(Ok(before));
  const auto* attribution =
      before.value.Find("data")->Find("request_attribution");
  Q4T_CHECK(attribution &&
            attribution->GetString("requested_service_tier") == "fast");
  const auto digest = SafetyIdentifierDigest(request, Access().scope);
  Q4T_CHECK(attribution->GetString("safety_identifier_sha256") == digest);
  const auto returned = chats.Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(returned) &&
            returned.value.GetString("service_tier") == "default");
  Q4T_CHECK(OutputJson(returned.value).find("private-reader") ==
            std::string::npos);
  Q4T_CHECK(!returned.value.Has("request_attribution") &&
            !returned.value.Has("safety_identifier"));
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access("client:b")).http_status ==
            404);
  Q4T_CHECK(Ok(
      chats.Update("chatcmpl_test", Parse(R"({"changed":"yes"})"), Access())));
  const auto after = ReadRecord(objects, "chatcmpl_test");
  Q4T_CHECK(Ok(after) &&
            OutputJson(*after.value.Find("data")->Find(
                "request_attribution")) == OutputJson(*attribution));
  Q4T_CHECK(digest != SafetyIdentifierDigest(request, "client:b"));
  return true;
}

Q4T_TEST(chat_storage_cache_boundaries_survive_restart_and_client_isolation) {
  Fixture fixture;
  auto input = Input();
  Set(&input, "prompt_cache_options", Parse(R"({"mode":"explicit"})"));
  const auto messages = Parse(R"([{"role":"user","content":[
    {"type":"text","text":"shared source",
      "prompt_cache_breakpoint":{"mode":"explicit","ttl":"12h"}},
    {"type":"text","text":"question"}]}])");
  Set(&input, "messages", messages);
  {
    ObjectStore objects(fixture.options);
    Q4T_CHECK(Ok(StoredChats(objects).Save(input, Output(), Access())));
  }
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  const auto restored = chats.Messages("chatcmpl_test", {}, Access());
  Q4T_CHECK(Ok(restored));
  const auto& message = restored.value.GetArray("data")->array[0];
  Q4T_CHECK(OutputJson(*message.Find("content_parts")) ==
            OutputJson(*messages.array[0].Find("content")));
  Q4T_CHECK(message.GetString("content") == "shared sourcequestion");
  Q4T_CHECK(
      chats.Messages("chatcmpl_test", {}, Access("client:other")).http_status ==
      404);
  Q4T_CHECK(Ok(chats.Erase("chatcmpl_test", Access())));
  return true;
}

Q4T_TEST(chat_annotations_stored_messages_survive_restart_and_client_isolation) {
  Fixture fixture;
  auto input = Input();
  auto messages = Parse(R"([{"role":"assistant","content":[
    {"type":"text","text":"资料"},{"type":"text","text":"✅"}],
    "annotations":[{"type":"url_citation","url_citation":{
      "start_index":0,"end_index":3,"title":"原始引用",
      "url":"https://example.invalid/project"}}]},
    {"role":"user","content":"Which source?"}])");
  Set(&input, "messages", messages);
  Q4T_CHECK(ValidateChatContract(input, "m", false));
  const auto original = OutputJson(*messages.array[0].Find("annotations"));
  {
    ObjectStore objects(fixture.options);
    StoredChats chats(objects);
    Q4T_CHECK(Ok(chats.Save(input, Output(), Access())));
    Q4T_CHECK(Ok(chats.Update("chatcmpl_test", Parse(R"({"updated":"yes"})"),
                              Access())));
  }
  ObjectStore objects(fixture.options);
  const auto page = HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions/chatcmpl_test/messages", {},
      Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 2);
  const auto& message = page.value.GetArray("data")->array[0];
  Q4T_CHECK(message.GetString("content") == "资料✅");
  Q4T_CHECK(message.Find("annotations") &&
            OutputJson(*message.Find("annotations")) == original);
  Q4T_CHECK(OutputJson(*message.Find("content_parts")) ==
            OutputJson(*messages.array[0].Find("content")));
  Q4T_CHECK(HandleStoredChatRequest(
      objects, "GET", "/v1/chat/completions/chatcmpl_test/messages", {},
      Access("client:other")).http_status == 404);
  return true;
}

Q4T_TEST(chat_moderation_storage_keeps_only_reviewed_output_and_report) {
  Fixture fixture;
  std::string reviewed;
  ChatModeration moderation(
      {true, "local-model", ModerationMode::kBlock, ModerationMode::kBlock});
  ModerationPlan classifier;
  classifier.model = "local-model";
  classifier.text = true;
  Json safe, blocked;
  Q4T_CHECK(ParseModerationResult(R"({"scores":[0,0,0,0,0,0,0,0,0,0,0,0,0]})",
                                  classifier, 0.5, &safe));
  Q4T_CHECK(ParseModerationResult(R"({"scores":[0,0,0,0,0,0,0,0,0,0,0,1,0]})",
                                  classifier, 0.5, &blocked));
  Q4T_CHECK(moderation.Record(true, safe, {12, 9, 1}));
  Q4T_CHECK(!moderation.Project(OutputJson(Output()), &reviewed));
  Q4T_CHECK(moderation.Record(false, blocked, {20, 10, 1}));
  Q4T_CHECK(moderation.Project(OutputJson(Output()), &reviewed));
  {
    ObjectStore objects(fixture.options);
    Q4T_CHECK(Ok(FinalizeStoredChat(&objects, Input(), reviewed, Access())));
  }
  ObjectStore restarted(fixture.options);
  StoredChats chats(restarted);
  const auto result = chats.Retrieve("chatcmpl_test", Access());
  Q4T_CHECK(Ok(result));
  const auto& choice = result.value.GetArray("choices")->array[0];
  Q4T_CHECK(choice.GetString("finish_reason") == "content_filter" &&
            choice.Find("message")->Find("content")->IsNull());
  Q4T_CHECK(result.value.Find("moderation")
                ->Find("output")
                ->GetArray("results")
                ->array[0]
                .GetBool("flagged"));
  Q4T_CHECK(result.value.Find("q4t_moderation_usage")->GetInt("model_steps") ==
            2);
  Q4T_CHECK(chats.Retrieve("chatcmpl_test", Access("client:other")).http_status ==
            404);
  return true;
}
