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
[[maybe_unused]] Json String(std::string text) {
  Json value;
  value.type = Json::Type::kString;
  value.str = std::move(text);
  return value;
}
[[maybe_unused]] void Set(Json* value, std::string name, Json item) {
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
[[maybe_unused]] Json Input(std::string metadata = R"({"project":"q4t"})") {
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
void Check(bool ok) { if(!ok) throw std::runtime_error("probe failed"); }
void Run(bool batch) {
  Fixture f;
  ObjectStore objects(f.options);
  StoredChats chats(objects);
  const std::string id = "chatcmpl_test";
  const auto output = Output();
  const auto old = Parse(R"({"store":true,"messages":[{"role":"user","content":"first-A"},{"role":"assistant","content":"last-A"}]})");
  const auto newer = Parse(R"({"store":true,"messages":[{"role":"user","content":"first-B"},{"role":"assistant","content":"last-B"}]})");
  Check(Ok(chats.Save(old,output,Access())));
  ChatListOptions q;
  q.limit=1;
  q.descending=false;
  auto first = chats.Messages(id,q,Access());
  Check(Ok(first));
  q.after=first.value.GetString("last_id");
  auto snapshot=ReadRecord(objects,id);
  Check(Ok(snapshot));
  auto edit = [&](bool replay) {
    auto body = replay ? R"({"metadata":{"a":"old"},"q4t_replay_only":true})" : R"({"metadata":{"a":"old"}})";
    return HandleStoredChatRequest(objects,"POST","/v1/chat/completions/chatcmpl_test",body,Access(),nullptr,false,"meta-first");
  };
  Check(Ok(edit(false)) && Ok(edit(true)));
  auto continuation=chats.Messages(id,q,Access());
  Check(Ok(continuation));
  Check(Ok(chats.Erase(id,Access())) && Ok(chats.Save(newer,output,Access())));
  auto next=chats.Messages(id,q,Access());
  Check(Ok(next));
  auto replay=edit(true);
  ObjectRequest stale;
  stale.kind=ObjectKind::kChat;
  stale.operation=ObjectOperation::kPut;
  stale.id=id;
  stale.scope="client:a";
  stale.data=*snapshot.value.Find("data");
  stale.expected_revision=snapshot.value.GetInt("revision");
  stale.expires_at=snapshot.value.GetInt("expires_at");
  auto put = batch ? objects.ExecuteBatch(std::span(&stale,1),Clock::now()+5s) :
                     objects.Execute(stale,Clock::now()+5s);
  auto final=chats.Messages(id,q,Access());
  Check(Ok(final));
  std::printf("%s\t%s\t%s\t%s\t%d\t%s\t%d\t%s\t%s\n",
    batch?"batch":"single",OutputJson(first.value).c_str(),
    OutputJson(continuation.value).c_str(),OutputJson(next.value).c_str(),
    replay.http_status,replay.code.c_str(),put.http_status,
    put.code.c_str(),OutputJson(final.value).c_str());
}
}  // namespace
int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunObjectWorker(argc,argv); s>=0) return s;
  Run(false); Run(true);
}
