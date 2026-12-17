#include "q4t/server/http_request.h"
#include "q4t/server/object_retention.h"
#include "q4t/io/base64.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/agent_environment_preparer.h"
#include "q4t/server/agent_registration.h"
#include "q4t/server/assistant_registry.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/agent_vault.h"
#include "q4t/server/files.h"
#include "q4t/server/prompt_registry.h"
#include "q4t/server/live_responses_settings.h"
#include "q4t/server/live_responses_delegate.h"
#include "q4t/server/state_cipher.h"
#include "q4t/server/vector_stores.h"

#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <ctime>
#include <cstdlib>
#include <set>
#include <filesystem>
#include <fstream>
#include <format>
#include <sstream>
#include <thread>

#include "q4t/server/chat_prompt.h"
#include "q4t/server/client_policy.h"
#include "q4t/server/http_response.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/containers.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_input.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("prompt fixture JSON");
  return value;
}
void Set(Json* object, const std::string& key, Json value) {
  for (auto& [name, field] : object->object)
    if (name == key) {
      field = std::move(value);
      return;
    }
  object->object.emplace_back(key, std::move(value));
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s %s %s\n", result.code.c_str(),
                 result.message.c_str(),
                 result.value.GetString("param").c_str());
  return result.ok();
}
StateAccess Access(std::string scope = "client:prompt-a") {
  return {std::move(scope), Clock::now() + 5s, {}};
}
ChatPlanConfig Config() {
  ChatPlanConfig c;
  c.model = "cpu";
  return c;
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const char* env = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto root = std::filesystem::absolute(env ? env : ".q4t-work/prompt-cpu");
    std::filesystem::create_directories(root);
    auto path = (root / "prompts-XXXXXX").string();
    if (!mkdtemp(path.data())) throw std::runtime_error("prompt fixture path");
    options.directory = path + "/objects";
    options.restart_backoff_ms = 0;
  }
};

bool Probe(std::string_view key) {
  Fixture f;
  ObjectStore store(f.options);
  auto config = Config();
  config.structured = true;
  const auto start = Parse(R"({"agent":{"model":"cpu","tools":[
    {"type":"function","name":"lookup","description":"Read a record","parameters":{"type":"object","properties":{}}}]},
    "environment":{"type":"none"},"input":"look up both project releases"})");
  ResponsesExecution run(store);
  auto session = PrepareAgentSessionExecution(store, start, config, Access(),
                                              std::time(nullptr), run);
  Q4T_CHECK(Ok(session));
  const auto id = session.value.GetString("id");
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  for (size_t i = 0; i < 2; ++i) {
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {i, "call_" + std::to_string(i), "lookup", "{}"};
    Q4T_CHECK(run.Append(delta, "null", &wire));
  }
  Q4T_CHECK(Ok(run.Finish(false, 2, {9, 0, 8, 0}, std::time(nullptr), &wire)));
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
            view.session.GetArray("required_actions")->array.size() == 2);

  auto result = Parse(R"({"events":[{"type":"agent.session.input.tool_result",
    "turn_id":"","call_id":"call_0","success":true,"output":"release 442"}]})");
  Set(&result.object[0].second.array.front(), "turn_id", *view.turn.Find("id"));
  auto delivery = [&](const Json& events, bool cancel) -> bool {
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const std::string key_header =
        key.empty() ? "" : "Idempotency-Key: " + std::string(key) + (cancel ? "-stop" : "") + "\r\n";
    const auto data = OutputJson(events);
    const auto post = "POST /v1/agents/sessions/" + id +
                      "/events HTTP/1.1\r\nHost: test\r\nOpenAI-Beta: agents=v1\r\n" +
                      key_header + "X-Stainless-Retry-Count: 1\r\n"
                                   "Content-Type: application/json\r\n"
                                   "Content-Length: " +
                      std::to_string(data.size()) + "\r\n\r\n" + data;
    Q4T_CHECK(send(fd[0], post.data(), post.size(), MSG_NOSIGNAL) ==
              static_cast<ssize_t>(post.size()));
    shutdown(fd[0], SHUT_WR);
    HttpRequestHeaders h;
    std::string method, path, body;
    Q4T_CHECK(ReadHttpRequest(fd[1], &method, &path, &body, 1000, nullptr,
                              nullptr, &h));
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(h.sdk_retry_count == 1 && h.agent_event_key == (key.empty() ? "" : std::string(key) + (cancel ? "-stop" : "")) &&
              h.agents_beta && body == data);
    ResponsesExecution partial(store);
    bool replay = false;
#ifdef Q4T_AGENT_RETRY
    auto reply = cancel
        ? CancelAgentSessionTurn(store, nullptr, id, events, h.agent_event_key,
                                 Access(), h.sdk_retry_count != 0)
        : PrepareAgentSessionEvents(store, id, events, h.agent_event_key,
                                    config, Access(), partial, &replay,
                                    h.sdk_retry_count != 0);
#else
    auto reply = cancel
        ? CancelAgentSessionTurn(store, nullptr, id, events, h.agent_event_key,
                                 Access())
        : PrepareAgentSessionEvents(store, id, events, h.agent_event_key,
                                    config, Access(), partial, &replay);
#endif
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
    std::printf("%s %s %d %s %s %zu\n", key.empty() ? "no-key" : "new-key",
                cancel ? "cancel" : "tool", reply.http_status,
                reply.ok() ? "ok" : reply.code.c_str(),
                view.turn.GetString("status").c_str(),
                view.session.GetArray("required_actions")->array.size());
    return true;
  };
  Q4T_CHECK(delivery(result, false));
  Q4T_CHECK(delivery(
      Parse(R"({"events":[{"type":"agent.session.input.cancel"}]})"), true));
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  return Probe("") && Probe("unseen") ? 0 : 1;
}
