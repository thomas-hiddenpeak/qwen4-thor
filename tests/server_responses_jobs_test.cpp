#include "q4t/server/responses_jobs.h"
#include "q4t/server/application_owner.h"

#include <unistd.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <sys/file.h>
#include <fcntl.h>
#include <arpa/inet.h>

#include <atomic>
#include <cstdlib>
#include <cerrno>
#include <ctime>
#include <format>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <mutex>
#include <thread>

#include "q4t/server/agent_registration.h"
#include "q4t/server/assistant_registry.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chatkit.h"
#include "q4t/server/files.h"
#include "q4t/server/vector_stores.h"
#include "../src/server/object_protocol.h"
#include "q4t/server/http_response.h"
#include "q4t/server/http_request.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_api.h"
#include "q4t/server/responses_owner.h"
#include "q4t/service/guardian_process.h"
#include "q4t/test.h"
#include "support/process_threads.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
// The explicit byte codec counts the full native refusal instruction. Keep
// enough room for that prompt while the blocker still forces a minute wait.
constexpr uint64_t kBatchFixtureTokens = 1024;
constexpr uint64_t kBatchHeldTokens = 1000;
constexpr uint32_t kRecoveryOutputTokens = 64;
Json Parse(std::string text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("job fixture JSON");
  return value;
}
bool Ok(const ObjectReply& reply) {
  if (!reply.ok())
    std::fprintf(stderr, "%s: %s\n", reply.code.c_str(), reply.message.c_str());
  return reply.ok();
}
bool Wait(const std::function<bool()>& condition) {
  const auto until = Clock::now() + 5s;
  while (!condition() && Clock::now() < until) std::this_thread::sleep_for(1ms);
  return condition();
}
StateAccess Access(std::string client = "alpha") {
  return {"client:" + client, Clock::now() + 5s, {}};
}
ChatPlanConfig Config() {
  ChatPlanConfig result;
  result.model = "cpu";
  return result;
}
struct Fixture {
  ObjectStoreOptions options;
  ClientAdmission clients;
  const std::string token = std::string(64, 'a');
  explicit Fixture(bool minute_quota = false) {
    const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto root = std::filesystem::absolute(
        output ? output : ".q4t-work/responses-jobs-cpu");
    std::filesystem::create_directories(root);
    auto directory = (root / "jobs-XXXXXX").string();
    if (!mkdtemp(directory.data())) throw std::runtime_error("jobs path");
    options.directory = directory + "/objects";
    options.restart_backoff_ms = 0;
    GatewayClientPolicy policy;
    std::string entries;
    for (const auto* id : {"alpha", "beta", "gamma"}) {
      if (!entries.empty()) entries += ',';
      entries += std::string("{\"id\":\"") + id +
                 R"(","max_inflight":8,"max_control_inflight":2,)"
                 R"("max_body_bytes":16384,"max_prompt_tokens":512,)"
                 R"("max_output_tokens":)" +
                 std::to_string(kRecoveryOutputTokens) + "}";
    }
    const auto raw = R"({"version":1,"gateway_token":")" + token +
                     R"(","clients":[)" + entries + "]}";
    if (!ParseGatewayClientPolicy(raw, &policy))
      throw std::runtime_error("jobs policy");
    if (minute_quota) {
      policy.version = 3;
      policy.revision = 1;
      policy.fair_queue = true;
      for (auto& limits : policy.clients) {
        limits.max_inflight = 1;
        limits.requests_per_minute = 10;
        limits.max_prompt_tokens = kBatchFixtureTokens;
        limits.tokens_per_minute = kBatchFixtureTokens;
      }
    }
    if (!clients.Configure(std::move(policy)))
      throw std::runtime_error("jobs rate policy");
  }
  ClientIdentity Identity(std::string client = "alpha") {
    return clients.Authenticate(client, token);
  }
  ObjectReply Submit(ResponsesJobs& jobs, ObjectStore& store,
                     std::string client = "alpha",
                     const std::string& options = {}) {
    ClientLease lease;
    const auto identity = Identity(client);
    if (!lease.Acquire(clients, identity, ClientLane::kData))
      throw std::runtime_error("job client admission");
    auto run = std::make_unique<ResponsesExecution>(store);
    auto request = Parse(R"({"input":"question","background":true,
                            "reasoning":{"effort":"none"}})");
    if (!options.empty())
      request.object.emplace_back("background_options", Parse(options));
    auto prepared = run->Prepare(request, Config(), Access(client),
                                 std::time(nullptr), true);
    if (!prepared.ok()) return prepared;
    return jobs.Submit(std::move(run), identity, [&](ClientLease& target) {
      return lease.TransferTo(target);
    });
  }
};
void Complete(ResponsesJobs::Job& job) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "actual worker output";
  std::string wire;
  if (!job.run->Append(delta, "null", &wire) ||
      !job.run->Finish(false, 0, {5, 0, 2, 0}, std::time(nullptr), &wire).ok())
    throw std::runtime_error("job generation fixture");
}

void Set(Json* value, std::string key, Json field) {
  for (auto& entry : value->object)
    if (entry.first == key) {
      entry.second = std::move(field);
      return;
    }
  value->object.emplace_back(std::move(key), std::move(field));
}
Json* Field(Json* value, const std::string& key) {
  for (auto& entry : value->object)
    if (entry.first == key) return &entry.second;
  throw std::runtime_error("missing CPU recovery field");
}
ObjectReply Raw(ObjectStore& objects, std::string id,
                std::string scope = "client:alpha") {
  ObjectRequest request;
  request.id = std::move(id);
  request.scope = std::move(scope);
  return objects.Execute(request, Clock::now() + 5s);
}
void EditRecord(ObjectStore& objects, const std::string& id,
                const std::string& scope,
                const std::function<void(Json&)>& edit) {
  auto record = Raw(objects, id, scope);
  if (!record.ok()) throw std::runtime_error("recovery record read");
  ObjectRequest write;
  write.operation = ObjectOperation::kPut;
  write.id = id;
  write.scope = scope;
  write.expected_revision = record.value.GetInt("revision");
  write.data = *record.value.Find("data");
  edit(write.data);
  if (!objects.Execute(write, Clock::now() + 5s).ok())
    throw std::runtime_error("recovery record edit");
}
std::string Interrupted(ObjectStore& objects, bool started = false,
                        std::string scope = "client:alpha", bool dead = true,
                        bool expired = false, bool batch = false,
                        uint32_t output_limit = kRecoveryOutputTokens,
                        const std::string& background = {}) {
  // Freeze the original client's effective default before the writer exits.
  ClientLimits limits{.id = scope.substr(scope.find(':') + 1),
                      .max_prompt_tokens = 512,
                      .max_output_tokens = output_limit};
  auto config = Config();
  config.client_limits = &limits;
  ResponsesExecution run(objects);
  auto request = Parse(
      R"({"input":"private original input","background":true,"reasoning":{"effort":"none"}})");
  if (batch) Set(&request, "max_output_tokens", Parse("32"));
  if (!background.empty())
    Set(&request, "background_options", Parse(background));
  if (!run.Prepare(request, config, {scope, Clock::now() + 5s, {}},
                   std::time(nullptr), true)
           .ok())
    throw std::runtime_error("recovery preparation");
  if (batch && !run.BindRateDomain(ClientRateDomain::kBatch))
    throw std::runtime_error("recovery Batch origin");
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 30s));
  std::string wire;
  if (!run.Begin(&wire).ok()) throw std::runtime_error("recovery begin");
  if (started) {
    ResponseDelta text;
    text.kind = ResponseDelta::Kind::kContent;
    text.text = "original partial output";
    if (!run.StartRunning(&wire).ok() || !run.Append(text, "null", &wire) ||
        !run.Checkpoint().ok())
      throw std::runtime_error("recovery partial");
  }
  if (dead || expired)
    EditRecord(objects, run.Id(), scope, [&](Json& data) {
      auto* continuation = Field(&data, "continuation");
      if (dead) {
        auto* owner = Field(continuation, "owner");
        Set(owner, "start_ticks",
            Parse(std::to_string(owner->GetInt("start_ticks") + 1)));
      }
      if (expired) Set(continuation, "execution_deadline_at", Parse("1"));
    });
  return run.Id();
}

std::string InterruptedBatch(ObjectStore& objects) {
  return Interrupted(objects, false, "client:alpha", true, false, true);
}
ResponsesJobs::RateAdmission BatchAdmission(Fixture& fixture,
                                            std::atomic<int>* plans = nullptr) {
  return [&fixture, plans](ResponsesJobs::Job& job) {
    return AdmitBackgroundBatchRate(
        fixture.clients, job, Config(),
        [plans](auto& run, const auto& config, const auto& access,
                auto* budget) {
          if (plans) ++*plans;
          // Explicit CPU codec; actual native request/template planning, not
          // a claim about model tokens or generation quality.
          BatchTokenCodec codec;
          codec.encode = [](std::string_view text, auto* tokens) {
            tokens->assign(text.begin(), text.end());
            return q4t::Status{};
          };
          codec.decode = [](const auto& tokens, std::string* text) {
            text->assign(tokens.size(), 't');
            return q4t::Status{};
          };
          return MeasureBatchResponseRate(run, config, access, codec, budget);
        });
  };
}
void CompleteBatch(Fixture& fixture, ResponsesJobs::Job& job) {
  if (!job.rate || !job.planned_rate || !job.permit ||
      !job.permit->Holds(job.client, ClientLane::kData))
    throw std::runtime_error("CPU Batch recovery owner");
  const auto& budget = *job.planned_rate;
  if (job.rate->Reserve(fixture.clients, job.client, budget.prompt_capacity,
                        budget.output, ClientClock::now(),
                        budget.auxiliary_output, budget.preparation_output) !=
      ClientRateResult::kAllowed)
    throw std::runtime_error("CPU Batch recovery precharge claim");
  job.rate->Start();
  job.rate->Completion(2);
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "CPU recovered Batch fixture";
  std::string wire;
  if (!job.run->Append(delta, "null", &wire) ||
      !job.run
           ->Finish(false, 0,
                    {static_cast<int64_t>(budget.prompt_capacity), 0, 2, 0},
                    std::time(nullptr), &wire)
           .ok())
    throw std::runtime_error("CPU Batch recovery completion");
}
ClientRateUsage BatchUsage(Fixture& fixture) {
  return fixture.clients.RateUsage(0, ClientClock::now(),
                                   ClientRateDomain::kBatch);
}

std::string Exchange(
    const std::function<void(int)>& handler,
    const std::function<bool(std::string_view)>& received = {}) {
  int sockets[2];
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets))
    throw std::runtime_error("HTTP fixture socketpair");
  ScopeExit close([&] {
    ::close(sockets[0]);
    ::close(sockets[1]);
  });
  std::exception_ptr error;
  std::thread serving([&] {
    try {
      detail::HttpResponseContext http(sockets[1]);
      handler(sockets[1]);
    } catch (...) {
      error = std::current_exception();
    }
    shutdown(sockets[1], SHUT_WR);
  });
  ScopeExit join([&] {
    shutdown(sockets[0], SHUT_RDWR);
    serving.join();
  });
  std::string wire;
  char buffer[4096];
  const timeval timeout{6, 0};
  setsockopt(sockets[0], SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
  for (ssize_t n; (n = read(sockets[0], buffer, sizeof(buffer))) > 0;) {
    wire.append(buffer, n);
    if (received && received(wire)) break;
  }
  join.Run();
  if (error) std::rethrow_exception(error);
  return wire;
}
struct BrowserFixture {
  Fixture fixture;
  ObjectStore objects{fixture.options};
  ResponsesJobs jobs;
  const ChatPlanConfig config;
  const std::string binding = std::string(64, 'b');
  const std::string issuer = std::string(64, 'c');
  std::string agent_id;
  std::string secret;

  explicit BrowserFixture(std::string definition = R"({"model":"cpu"})",
                          ResponsesJobs::Executor executor = Complete,
                          ChatPlanConfig capabilities = Config())
      : jobs(objects, {}, std::move(executor)),
        config(std::move(capabilities)) {
    const auto agent = HandleAgentRegistration(objects, "POST", "/v1/agents",
                                               definition, config, Access());
    if (!Ok(agent)) throw std::runtime_error("ChatKit fixture agent");
    agent_id = agent.value.GetString("id");
    secret = Issue("reader");
  }

  std::string Issue(const std::string& user) {
    auto create = Parse(R"({"workflow":{}})");
    Set(&create, "user", object_detail::String(user));
    Set(Field(&create, "workflow"), "id", object_detail::String(agent_id));
    const auto grant = HandleChatKit(objects, Access(), "POST",
        "/v1/chatkit/sessions", OutputJson(create), {binding, issuer});
    if (!Ok(grant)) throw std::runtime_error("ChatKit fixture grant");
    return grant.value.GetString("client_secret");
  }

  void Serve(int fd, const Json& request, std::string_view token,
             const StateAccess& access) {
    const auto client = fixture.Identity();
    ClientLease permit;
    if (!permit.Acquire(fixture.clients, client, ClientLane::kData))
      throw std::runtime_error("ChatKit fixture admission");
    auto* http = detail::HttpResponseContext::Current(fd);
    http->SetClient(client, &permit);
    ScopeExit reset([&] { http->SetClient(client, nullptr); });
    ServeChatKitClient(fd, objects, &jobs, config, access, token,
                       OutputJson(request), {binding, issuer}, {}, {});
  }

  std::string Send(const Json& request, std::string_view token) {
    return Exchange([&](int fd) { Serve(fd, request, token, Access()); });
  }
};
}  // namespace

// Actual shared native handlers and owned jobs, with explicitly synthetic CPU
// deltas. No model, external gateway, TLS or production authentication claim.
int ResponsesJobsFixture(int argc, char** argv) {
  if (argc != 3 || std::string_view(argv[1]) != "--responses-jobs-fixture")
    return -1;
  try {
    const auto root = std::filesystem::absolute(argv[2]);
    std::filesystem::create_directories(root);
    Fixture f;
    f.options.directory = (root / "objects").string();
    ObjectStore objects(f.options);
    ResponsesJobsOptions options;
    options.timeout = 10s;
    ResponsesJobs jobs(objects, options, [&](auto& job) {
      std::ofstream(root / "executed.jsonl", std::ios::app)
          << "{\"id\":\"" << job.run->Id() << "\"}\n";
      ResponseDelta content;
      content.kind = ResponseDelta::Kind::kContent;
      content.text = "CPU background answer";
      std::string wire;
      if (!job.run->Append(content, "null", &wire) ||
          !job.run->Checkpoint().ok())
        throw std::runtime_error("background CPU generation fixture");
      const auto* metadata = job.run->Envelope().options.Find("metadata");
      if (metadata && metadata->GetString("fixture") == "hold") {
        while (!job.control->Cancelled()) std::this_thread::sleep_for(2ms);
      } else {
        std::this_thread::sleep_for(100ms);
        if (!job.run->Finish(false, 0, {5, 0, 3, 0}, std::time(nullptr), &wire)
                 .ok())
          throw std::runtime_error("CPU background completion");
      }
    });
    jobs.StartRecovery(f.clients, Config());
    const int listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (listener < 0) return 1;
    ScopeExit close_listener([&] { close(listener); });
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(listener, reinterpret_cast<sockaddr*>(&address),
             sizeof(address)) ||
        listen(listener, 16))
      return 1;
    socklen_t size = sizeof(address);
    if (getsockname(listener, reinterpret_cast<sockaddr*>(&address), &size))
      return 1;
    std::ofstream(root / "ready.json")
        << "{\"port\":" << ntohs(address.sin_port) << ",\"pid\":" << getpid()
        << "}\n";
    std::atomic<bool> stopping{false};
    std::atomic<int> active{0};
    HttpBodyBudget budget(kAggregateChatBodyBytes);
    std::vector<std::jthread> handlers;
    ScopeExit stop([&] {
      stopping = true;
      jobs.RequestStop();
    });
    const auto until = Clock::now() + 25s;
    while (!stopping && Clock::now() < until && handlers.size() < 128) {
      pollfd pending{listener, POLLIN, 0};
      if (poll(&pending, 1, 100) <= 0) continue;
      const int fd = accept4(listener, nullptr, nullptr, SOCK_CLOEXEC);
      if (fd < 0) return 1;
      if (active.fetch_add(1) >= 16) {
        --active;
        close(fd);
        continue;
      }
      handlers.emplace_back([&, fd] {
        ScopeExit closed([&] {
          close(fd);
          --active;
        });
        ClientLease permit;
        detail::HttpResponseContext http(fd);
        try {
          std::string method, target, body;
          HttpRequestHeaders headers;
          HttpBodyLease body_lease(budget);
          int failure = 400;
          if (!ReadHttpRequest(fd, &method, &target, &body, 5000, &body_lease,
                               &failure, &headers)) {
            detail::SendError(fd, failure, "CPU fixture request rejected");
            return;
          }
          const std::string client =
              headers.authorization == "Bearer cpu-a"   ? "alpha"
              : headers.authorization == "Bearer cpu-b" ? "beta"
                                                        : "";
          if (client.empty()) {
            detail::SendError(fd, 401, "CPU fixture key");
            return;
          }
          if (target == "/__fixture/stop" && method == "POST") {
            stopping = true;
            jobs.RequestStop();
            detail::SendSimple(fd, 200, "OK", "{}", "application/json");
            return;
          }
          const auto identity = f.Identity(client);
          const auto lane =
              IsCancellationRequest(method, target)    ? ClientLane::kCancel
              : IsResponsesObservation(method, target) ? ClientLane::kControl
                                                       : ClientLane::kData;
          if (!permit.Acquire(f.clients, identity, lane)) {
            detail::SendError(fd, 429, "CPU fixture client capacity");
            return;
          }
          http.SetClient(identity, &permit);
          auto access = Access(client);
          access.cancelled = [&, fd] {
            pollfd peer{fd, POLLRDHUP, 0};
            return stopping.load() ||
                   (poll(&peer, 1, 0) > 0 &&
                    (peer.revents & (POLLRDHUP | POLLERR | POLLHUP)));
          };
          NormalizeResponsesPostTarget(method, target);
          if (method == "POST" && target == "/v1/responses")
            ServeBackgroundResponse(fd, objects, jobs, Parse(body), Config(),
                                    access);
          else
            ServeResponsesState(fd, objects, method, target, body, access,
                                &jobs);
        } catch (...) {
          detail::SendExceptionResponse(fd, *http.State());
        }
      });
    }
    return stopping ? 0 : 2;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "Responses jobs fixture: %s\n", error.what());
    return 1;
  }
}

Q4T_TEST(chatkit_failed_generation_reports_actionable_limits_on_the_stream) {
  struct Failure {
    int status;
    const char* code;
    const char* public_message;
    bool retry;
  };
  const Failure cases[] = {
      {400, "client_prompt_limit_exceeded",
       "This turn exceeds the client's prompt token limit.", false},
      {400, "client_output_limit_exceeded",
       "This turn exceeds the client's output token limit.", false},
      {400, "context_length_exceeded",
       "This turn exceeds the model's context length.", false},
      {400, "invalid_prompt", "The model cannot process this prompt.", false},
      {429, "client_rpm_exhausted", "The client's rate limit has been reached.",
       true},
      {429, "client_tpm_exhausted", "The client's rate limit has been reached.",
       true},
      {429, "rate_limit_exceeded", "The client's rate limit has been reached.",
       true},
      {500, "response_execution_failed",
       "Model response ended before completion", true},
      {503, "object_commit_unknown",
       "The operation may have completed. Check the thread for its result.",
       false},
      {502, "mcp_outcome_unknown",
       "The operation may have completed. Check the thread for its result.",
       false},
  };
  const auto request = Parse(R"({"type":"threads.create","params":{"input":{
    "content":[{"type":"input_text","text":"Read the clock."}],
    "attachments":[],"inference_options":{}}}})");
  for (const auto& failure : cases) {
    BrowserFixture browser(R"({"model":"cpu"})", [&](ResponsesJobs::Job& job) {
      ResponsesExecution::ObserveError(job.run.get(), failure.status,
                                       "internal workflow diagnostic",
                                       failure.code);
    });
    const auto wire = browser.Send(request, browser.secret);
    Q4T_CHECK(wire.starts_with("HTTP/1.1 200") &&
              !wire.contains("internal workflow diagnostic"));
    const auto last = wire.rfind("data: ");
    Q4T_CHECK(last != wire.npos);
    Json event;
    Q4T_CHECK(q4t::io::ParseJson(wire.substr(last + 6), &event) &&
              event.GetString("type") == "error" &&
              event.GetString("code") == "custom" &&
              event.GetString("message") == failure.public_message &&
              event.GetBool("allow_retry") == failure.retry);
  }
  return true;
}

Q4T_TEST(chatkit_interrupted_browser_turn_closes_sse_and_only_its_job) {
  const auto request = Parse(R"({"type":"threads.create","params":{"input":{
    "content":[{"type":"input_text","text":"Read the project record."}],
    "attachments":[],"inference_options":{}}}})");
  for (bool shutdown : {false, true}) {
    std::atomic<int> runs{0};
    std::atomic<bool> queued{false}, opened{false};
    std::string browser_id, sibling_id;
    BrowserFixture browser(R"({"model":"cpu"})", [&](ResponsesJobs::Job& job) {
      if (++runs > 1) return Complete(job);
      browser_id = job.run->Id();
      auto sibling = browser.fixture.Submit(browser.jobs, browser.objects);
      if (!sibling.ok()) throw std::runtime_error("sibling job admission");
      sibling_id = sibling.value.GetString("id");
      queued = true;
      while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
    });
    int observed = 0, terminals = 0;
    bool finished = false;
    const auto wire = Exchange(
        [&](int fd) {
          auto* http = detail::HttpResponseContext::Current(fd);
          http->SetKeepAlive(true);
          http->SetErrorObserver(
              [](void* p, int status, std::string_view,
                 std::string_view) noexcept { *static_cast<int*>(p) = status; },
              &observed);
          http->SetBeforeTerminal(
              [](void* p) noexcept { ++*static_cast<int*>(p); }, &terminals);
          auto access = Access();
          if (shutdown)
            access.cancelled = [&] { return queued.load() && opened.load(); };
          else
            access.deadline = Clock::now() + 800ms;
          browser.Serve(fd, request, browser.secret, access);
          finished = http->FinishResponse();
        },
        [&](std::string_view received) {
          if (received.contains("stream_options")) opened = true;
          return false;
        });
    Q4T_CHECK(queued && wire.starts_with("HTTP/1.1 200") &&
              wire.contains("thread.created"));
    const auto last = wire.rfind("data: ");
    Q4T_CHECK(last != wire.npos);
    const auto end = wire.find("\r\n", last);
    auto event = Parse(wire.substr(last + 6, end - last - 6));
    Q4T_CHECK(event.GetString("type") == "error" &&
              event.GetString("code") == "custom" &&
              event.GetString("message") ==
                  (shutdown ? "The service is stopping. Check the thread "
                              "before retrying."
                            : "The response timed out. Check the thread "
                              "before retrying.") &&
              event.Has("allow_retry") && !event.GetBool("allow_retry"));
    Q4T_CHECK(observed == (shutdown ? 503 : 408) && terminals == 1 &&
              finished && wire.ends_with("0\r\n\r\n") &&
              wire.find("\"type\":\"error\"") ==
                  wire.rfind("\"type\":\"error\""));
    Q4T_CHECK(Wait([&] { return browser.jobs.Health().owned == 0; }));
    ResponsesState state(browser.objects);
    const auto cancelled = state.Retrieve(browser_id, Access());
    const auto completed = state.Retrieve(sibling_id, Access());
    Q4T_CHECK(Ok(cancelled) && Ok(completed) &&
              cancelled.value.GetString("status") == "cancelled" &&
              completed.value.GetString("status") == "completed" &&
              browser.fixture.clients.Usage(0).data_active == 0);
  }
  return true;
}

Q4T_TEST(chatkit_interruption_after_admission_before_headers_suppresses_retry) {
  BrowserFixture browser(R"({"model":"cpu"})", [&](ResponsesJobs::Job& job) {
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto wire = Exchange([&](int fd) {
    const auto client = browser.fixture.Identity();
    ClientLease permit;
    if (!permit.Acquire(browser.fixture.clients, client, ClientLane::kData))
      throw std::runtime_error("ChatKit fixture admission");
    auto* http = detail::HttpResponseContext::Current(fd);
    http->SetClient(client, &permit);
    ScopeExit reset([&] { http->SetClient(client, nullptr); });
    auto access = Access();
    access.cancelled = [&] { return !permit.Holds(client, ClientLane::kData); };
    ServeChatKitClient(fd, browser.objects, &browser.jobs, browser.config,
                       access, browser.secret,
                       R"({"type":"threads.create","params":{"input":{
          "content":[{"type":"input_text","text":"Read the project record."}],
          "attachments":[],"inference_options":{}}}})",
                       {browser.binding, browser.issuer}, {}, {});
  });
  Q4T_CHECK(wire.starts_with("HTTP/1.1 503") &&
            wire.contains("X-Should-Retry: false\r\n") &&
            wire.contains("chatkit_turn_outcome_unknown") &&
            !wire.contains("text/event-stream"));
  Q4T_CHECK(Wait([&] { return browser.jobs.Health().owned == 0; }) &&
            browser.fixture.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(chatkit_disconnected_browser_releases_its_running_turn) {
  std::atomic<bool> entered{false};
  std::string id;
  BrowserFixture browser(R"({"model":"cpu"})", [&](ResponsesJobs::Job& job) {
    id = job.run->Id();
    entered = true;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto request = Parse(R"({"type":"threads.create","params":{"input":{
    "content":[{"type":"input_text","text":"Read the project record."}],
    "attachments":[],"inference_options":{}}}})");
  bool finished = false;
  const auto wire = Exchange(
      [&](int fd) {
        auto* http = detail::HttpResponseContext::Current(fd);
        http->SetKeepAlive(true);
        auto access = Access();
        access.cancelled = [fd] { return detail::ClientConnectionFailed(fd); };
        browser.Serve(fd, request, browser.secret, access);
        finished = http->FinishResponse();
      },
      [&](std::string_view received) {
        return received.contains("stream_options") &&
               Wait([&] { return entered.load(); });
      });
  Q4T_CHECK(entered && wire.contains("thread.created") && !finished &&
            !wire.contains("\"type\":\"error\""));
  Q4T_CHECK(Wait([&] { return browser.jobs.Health().owned == 0; }));
  const auto saved = ResponsesState(browser.objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(saved) && saved.value.GetString("status") == "cancelled" &&
            browser.fixture.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(chatkit_browser_preserves_the_reason_and_text_of_an_unfinished_turn) {
  struct Outcome {
    std::string_view reason;
    std::string_view message;
  };
  const Outcome cases[] = {
      {"max_output_tokens", "The response reached its output token limit."},
      {"content_filter", "The content filter stopped the response."},
      {"cancelled", "The response was cancelled."},
  };
  const auto request = Parse(R"({"type":"threads.create","params":{"input":{
    "content":[{"type":"input_text","text":"Read the project record."}],
    "attachments":[],"inference_options":{}}}})");
  for (const auto& [reason, message] : cases) {
    BrowserFixture browser(
        R"({"model":"cpu"})", [reason](ResponsesJobs::Job& job) {
          ResponseDelta text;
          text.kind = ResponseDelta::Kind::kContent;
          text.text = "Published fragment";
          std::string wire;
          if (!job.run->Append(text, "null", &wire))
            throw std::runtime_error("ChatKit partial text");
          if (reason == "cancelled") {
            job.control->Cancel();
            return;
          }
          if (!job.run
                   ->Finish(true, 0, {5, 0, 2, 0}, std::time(nullptr), &wire,
                            reason == "content_filter")
                   .ok())
            throw std::runtime_error("ChatKit incomplete response");
        });
    const auto wire = browser.Send(request, browser.secret);
    Q4T_CHECK(wire.starts_with("HTTP/1.1 200"));
    const auto first = wire.find("data: ");
    const auto last = wire.rfind("data: ");
    Q4T_CHECK(first != wire.npos && last > first && last != wire.npos);
    auto opened =
        Parse(wire.substr(first + 6, wire.find('\r', first) - (first + 6)));
    Q4T_CHECK(opened.GetString("type") == "thread.created");
    const auto id = opened.Find("thread")->GetString("id");
    auto rows = HandleChatKit(browser.objects, Access(), "GET",
                              "/v1/chatkit/threads/" + id + "/items", "");
    Q4T_CHECK(Ok(rows) &&
              OutputJson(rows.value).contains("Published fragment"));
    const auto terminal = Parse(wire.substr(last + 6));
    Q4T_CHECK(terminal.GetString("type") == "error" &&
              terminal.GetString("code") == "custom" &&
              terminal.GetString("message") == message &&
              !terminal.GetBool("allow_retry", true));
  }
  return true;
}

Q4T_TEST(chatkit_unconfirmed_function_arguments_leave_the_thread_usable) {
  const auto request = Parse(R"({"type":"threads.create","params":{"input":{
    "content":[{"type":"input_text","text":"Read the project record."}],
    "attachments":[],"inference_options":{}}}})");
  auto capabilities = Config();
  capabilities.structured = true;
  struct Call {
    std::string arguments;
    bool confirmed;
  };
  const Call calls[] = {{"{", false}, {"{}", false}, {"{}", true}};
  for (const auto& [arguments, confirmed] : calls) {
    constexpr std::string_view guidance = "When a function returns data";
    std::atomic<int> runs{0};
    std::atomic<bool> wrong_context{false};
    BrowserFixture browser(
        R"({"model":"cpu","tools":[{"type":"function","name":"lookup",
        "description":"Read the project receipt.","parameters":{"type":"object",
        "properties":{},"additionalProperties":false,"required":[]}}]})",
        [&](ResponsesJobs::Job& job) {
          const int turn = runs++;
          const auto& generated = job.run->Generation().generation_request;
          if (OutputJson(generated).contains(guidance) !=
                  (confirmed && turn == 1) ||
              OutputJson(job.run->Envelope().request).contains(guidance))
            wrong_context = true;
          if (turn != 0) return Complete(job);
          ResponseDelta tool;
          tool.kind = ResponseDelta::Kind::kTool;
          tool.tool_start = true;
          tool.call = {0, "call_record", "lookup", arguments, false};
          std::string wire;
          if (!job.run->Append(tool, "null", &wire) ||
              !job.run
                   ->Finish(!confirmed, confirmed ? 1 : 0, {5, 0, 2, 0},
                            std::time(nullptr), &wire)
                   .ok())
            throw std::runtime_error("ChatKit partial tool item");
        },
        capabilities);
    const auto wire = browser.Send(request, browser.secret);
    const auto first = wire.find("data: ");
    Q4T_CHECK(wire.starts_with("HTTP/1.1 200") && first != wire.npos);
    auto opened =
        Parse(wire.substr(first + 6, wire.find('\r', first) - (first + 6)));
    Q4T_CHECK(opened.GetString("type") == "thread.created");
    const auto thread = *opened.Find("thread")->Find("id");
    const auto items = HandleChatKit(
        browser.objects, Access(), "GET",
        "/v1/chatkit/threads/" + thread.str + "/items?order=asc", "");
    Q4T_CHECK(Ok(items) && items.value.GetArray("data") &&
              items.value.GetArray("data")->array.size() ==
                  (confirmed ? 2U : 1U));
    Q4T_CHECK(wire.contains("\"type\":\"client_tool_call\"") == confirmed);
    ObjectRequest read;
    read.kind = ObjectKind::kChatKitThread;
    read.scope = Access().scope;
    read.id = thread.str;
    const auto row = browser.objects.Execute(read, Access().deadline);
    Q4T_CHECK(Ok(row));
    const auto id = row.value.Find("data")->GetString("last_response");
    const auto saved = ResponsesState(browser.objects).Retrieve(id, Access());
    const auto status = confirmed ? "completed" : "incomplete";
    Q4T_CHECK(Ok(saved) && saved.value.GetString("status") == status);
    const auto* output = saved.value.GetArray("output");
    Q4T_CHECK(output && output->array.size() == 1 &&
              output->array.front().GetString("arguments") == arguments &&
              output->array.front().GetString("status") == status);
    if (arguments == "{}") {
      // This is the thread representation written by the older projector.
      auto legacy = read;
      legacy.operation = ObjectOperation::kPut;
      legacy.expected_revision = row.value.GetInt("revision");
      legacy.expires_at = row.value.GetInt("expires_at");
      legacy.data = *row.value.Find("data");
      std::erase_if(legacy.data.object, [](const auto& field) {
        return field.first == "checked_client_calls_for";
      });
      if (!confirmed) {
        auto pending = Parse(R"({"type":"chatkit.client_tool_call",
        "object":"chatkit.thread_item","status":"in_progress","name":"lookup",
        "arguments":"{}","call_id":"call_record","created_at":1,
        "output":null})");
        Set(&pending, "id", *output->array.front().Find("id"));
        Set(&pending, "thread_id", thread);
        Field(&legacy.data, "items")->array.push_back(std::move(pending));
      }
      Q4T_CHECK(Ok(browser.objects.Execute(legacy, Access().deadline)));
      const auto history =
          HandleChatKit(browser.objects, Access(), "GET",
                        "/v1/chatkit/threads/" + thread.str + "/items", "");
      Q4T_CHECK(Ok(history) && history.value.GetArray("data") &&
                history.value.GetArray("data")->array.size() ==
                    (confirmed ? 2U : 1U));
    }
    auto result = Parse(R"({"type":"threads.add_client_tool_output",
                            "params":{"result":{}}})");
    Set(Field(&result, "params"), "thread_id", thread);
    if (confirmed) {
      const auto accepted = browser.Send(result, browser.secret);
      Q4T_CHECK(accepted.contains("actual worker output") && runs == 2);
    }
    Q4T_CHECK(browser.Send(result, browser.secret).starts_with("HTTP/1.1 409"));
    if (confirmed) {
      const auto filled = browser.objects.Execute(read, Access().deadline);
      Q4T_CHECK(Ok(filled));
      const auto record = ResponsesState(browser.objects).ReadRecord(
          filled.value.Find("data")->GetString("last_response"), Access());
      Q4T_CHECK(Ok(record) && !OutputJson(record.value).contains(guidance));
    }
    auto next = request;
    Set(&next, "type", object_detail::String("threads.add_user_message"));
    Set(Field(&next, "params"), "thread_id", thread);
    Q4T_CHECK(
        browser.Send(next, browser.secret).contains("actual worker output"));
    Q4T_CHECK(runs == (confirmed ? 3 : 2) && !wrong_context.load());
  }
  return true;
}

Q4T_TEST(chatkit_http_preserves_quoted_and_empty_browser_messages) {
  BrowserFixture f;
  auto& objects = f.objects;
  const auto submit = [&](const Json& input) {
    auto request = Parse(R"({"type":"threads.create","params":{}})");
    Set(Field(&request, "params"), "input", input);
    return f.Send(request, f.secret);
  };
  const auto empty = Parse(
      R"({"content":[],"attachments":[],"inference_options":{}})");
  const char* const quotes[] = {"发布记录 rev650", "", nullptr};
  for (const auto* quote : quotes) {
    auto input = empty;
    if (quote) Set(&input, "quoted_text", object_detail::String(quote));
    const auto wire = submit(input);
    if (!wire.starts_with("HTTP/1.1 200"))
      std::fprintf(stderr, "ChatKit create returned %s\n",
                   wire.substr(0, wire.find("\r\n")).c_str());
    Q4T_CHECK(wire.starts_with("HTTP/1.1 200") &&
              wire.find("actual worker output") != wire.npos);
    const auto event = wire.find("data: ");
    Q4T_CHECK(event != wire.npos);
    const auto start = event + 6;
    const auto created =
        Parse(wire.substr(start, wire.find('\r', start) - start));
    Q4T_CHECK(created.GetString("type") == "thread.created");
    const auto* info = created.Find("thread");
    Q4T_CHECK(info && !info->GetString("id").empty());
    const auto thread = info->GetString("id");
    const auto items = HandleChatKit(objects, Access(), "GET",
        "/v1/chatkit/threads/" + thread + "/items?order=asc", "");
    const auto* page = items.value.GetArray("data");
    Q4T_CHECK(Ok(items) && page && page->array.size() == 2);
    const auto& user = page->array.front();
    const auto* parts = user.GetArray("content");
    Q4T_CHECK(parts && parts->array.size() == (quote ? 1U : 0U));
    if (quote) {
      Q4T_CHECK(parts->array[0].GetString("type") == "quoted_text" &&
                parts->array[0].GetString("text") == quote);
      Q4T_CHECK(wire.find("\"quoted_text\":" + OutputJson(object_detail::String(quote)))
                != wire.npos);
    }
    ObjectRequest read;
    read.kind = ObjectKind::kChatKitThread;
    read.scope = Access().scope;
    read.id = thread;
    const auto row = objects.Execute(read, Access().deadline);
    Q4T_CHECK(Ok(row));
    const auto id = row.value.Find("data")->GetString("last_response");
    const auto saved = ResponsesState(objects).ReadRecord(id, Access());
    Q4T_CHECK(Ok(saved));
    const auto* journal = saved.value.GetArray("history");
    Q4T_CHECK(journal && !journal->array.empty());
    const auto& history = journal->array.front();
    const auto* content = history.GetArray("content");
    Q4T_CHECK(history.GetString("role") == "user" && content &&
              content->array.size() == (quote ? 1U : 0U));
    if (quote)
      Q4T_CHECK(content->array[0].GetString("type") == "input_text" &&
                content->array[0].GetString("text") == quote);
  }
  for (const auto* invalid : {
           R"({"attachments":[],"inference_options":{}})",
           R"({"content":[],"inference_options":{}})",
           R"({"content":[],"attachments":[]})",
           R"({"content":[],"attachments":[],"inference_options":{},"quoted_text":2})"})
    Q4T_CHECK(submit(Parse(invalid)).starts_with("HTTP/1.1 400"));
  return true;
}

Q4T_TEST(chatkit_signed_clock_setting_reaches_only_the_model_prompt) {
  constexpr std::string_view marker = "Current UTC time: ";
  constexpr char instructions[] = "Use the project clock.";
  std::atomic<int> calls{0};
  std::atomic<bool> original_prompt{false};
  std::atomic<bool> updated_prompt{false};
  std::atomic<bool> public_marker{false};
  std::atomic<bool> render_mismatch{false};
  std::atomic<bool> child_mismatch{false};
  auto worker = [&](ResponsesJobs::Job& job) {
    const auto& generation = job.run->Generation();
    const auto& plan = generation.chat;
    std::string prompt, param;
    std::vector<VisionItem> media;
    const auto rendered = PrepareChatPrompt(
        plan.Request(generation.generation_request), plan.constraints, &prompt,
        &media, &param, nullptr, nullptr, false, plan.async_tool_call_ids,
        plan.responses_tool_media, plan.HeaderTools(), plan.tool_call_formats,
        plan.prepared_source_data, plan.compress_images);
    const auto end = prompt.find("<|im_end|>");
    const auto system = std::string_view(prompt).substr(0, end);
    const auto later_turns = std::string_view(prompt).substr(system.size());
    const bool enabled = system.contains(marker);
    if (!rendered || !media.empty() || end == prompt.npos ||
        !system.starts_with("<|im_start|>system\n") ||
        !system.contains(instructions) ||
        system.contains(kAgentClockUnavailable) == enabled ||
        later_turns.contains(marker) ||
        later_turns.contains(kAgentClockUnavailable) ||
        !prompt.contains("<|im_start|>user\nTell me the time<|im_end|>"))
      render_mismatch.store(true);
    const ResponsesAgentTree::Turn task{
        "root/reader", 1, Parse(R"([{"role":"user","content":"read"}])")};
    auto child = Parse("{}");
    job.run->ConfigureAgentModelStep(task, false, &child);
    const auto child_prompt = OutputJson(child);
    const auto public_request = OutputJson(job.run->Envelope().request);
    const auto task_input = OutputJson(task.messages);
    if ((child_prompt.find(marker) != child_prompt.npos) != enabled ||
        child_prompt.contains(kAgentClockUnavailable) == enabled ||
        task_input.contains(marker) ||
        task_input.contains(kAgentClockUnavailable))
      child_mismatch.store(true);
    if (calls.fetch_add(1) == 0)
      original_prompt.store(enabled);
    else
      updated_prompt.store(enabled);
    if (public_request.contains(marker) ||
        public_request.contains(kAgentClockUnavailable))
      public_marker.store(true);
    Complete(job);
  };
  auto definition =
      Parse(R"({"model":"cpu","experimental":{"time_awareness":true}})");
  Set(&definition, "instructions", object_detail::String(instructions));
  BrowserFixture f(OutputJson(definition), worker);
  const auto original = f.secret;
  Q4T_CHECK(Ok(HandleAgentRegistration(
      f.objects, "POST", "/v1/agents/" + f.agent_id,
      R"({"experimental":{"time_awareness":false}})", f.config, Access())));
  const auto updated = f.Issue("reader");
  const auto turn = Parse(R"({"type":"threads.create","params":{"input":{
      "content":[{"type":"input_text","text":"Tell me the time"}],
      "attachments":[],"inference_options":{}}}})");
  const auto completed = [&](const std::string& wire) {
    return wire.starts_with("HTTP/1.1 200") &&
           wire.find("actual worker output") != wire.npos &&
           !wire.contains(marker) && !wire.contains(kAgentClockUnavailable);
  };
  Q4T_CHECK(completed(f.Send(turn, original)));
  const auto threads =
      HandleChatKit(f.objects, Access(), "GET", "/v1/chatkit/threads", "");
  const auto* list = threads.value.GetArray("data");
  Q4T_CHECK(Ok(threads) && list && list->array.size() == 1);
  auto follow = turn;
  Set(&follow, "type", object_detail::String("threads.add_user_message"));
  Set(Field(&follow, "params"), "thread_id", *list->array.front().Find("id"));
  Q4T_CHECK(completed(f.Send(follow, updated)));
  Q4T_CHECK(calls.load() == 2 && original_prompt.load() &&
            !updated_prompt.load() && !public_marker.load() &&
            !render_mismatch.load() && !child_mismatch.load());
  return true;
}

Q4T_TEST(chatkit_signed_utc_when_a_queued_browser_turn_gets_the_worker) {
  std::atomic<bool> holding{false};
  std::atomic<bool> release{false};
  std::atomic<bool> observed{false};
  std::string received, wire;
  bool kept_private = false;
  const auto now = [] {
    return std::chrono::floor<std::chrono::seconds>(
        std::chrono::system_clock::now());
  };
  const auto stamp = [](auto time) { return std::format("{:%FT%TZ}", time); };
  constexpr std::string_view marker = "Current UTC time: ";
  BrowserFixture browser(
      R"({"model":"cpu","experimental":{"time_awareness":true}})",
      [&](ResponsesJobs::Job& job) {
        if (!job.run->Envelope().agent_time_awareness) {
          holding.store(true);
          Wait([&] { return release.load(); });
        } else {
          const auto& plan = job.run->Generation();
          const auto& model = plan.chat.Request(plan.generation_request);
          const auto* messages = model.GetArray("messages");
          if (messages && !messages->array.empty() &&
              messages->array.front().GetString("role") == "system") {
            const auto text = messages->array.front().GetString("content");
            const auto pos = text.find(marker);
            if (pos != text.npos)
              received = text.substr(pos + marker.size(), 20);
          }
          kept_private = !job.run->Envelope().truncate &&
                         OutputJson(job.run->Envelope().request).find(marker) ==
                             std::string::npos;
          observed.store(true);
        }
        Complete(job);
      });
  Q4T_CHECK(Ok(browser.fixture.Submit(browser.jobs, browser.objects)));
  Q4T_CHECK(Wait([&] { return holding.load(); }));
  const auto turn = Parse(R"({"type":"threads.create","params":{"input":{
      "content":[{"type":"input_text","text":"Tell me the time"}],
      "attachments":[],"inference_options":{}}}})");
  std::jthread client([&] { wire = browser.Send(turn, browser.secret); });
  const bool queued = Wait([&] { return browser.jobs.Health().queued == 1; });
  const auto by = now();
  if (queued) std::this_thread::sleep_until(by + 2s);
  const auto earliest = stamp(now());
  release.store(true);
  client.join();
  Q4T_CHECK(observed.load());
  const auto latest = stamp(now());
  std::fprintf(stderr,
               "queued=%d admitted_by=%s released=%s model_prompt=%s "
               "finished=%s private=%d\n",
               queued, stamp(by).c_str(), earliest.c_str(), received.c_str(),
               latest.c_str(), kept_private);
  Q4T_CHECK(queued && kept_private && wire.starts_with("HTTP/1.1 200") &&
            wire.find("actual worker output") != wire.npos &&
            wire.find(marker) == wire.npos && received.size() == 20);
  Q4T_CHECK(received >= earliest && received <= latest);
  return true;
}

Q4T_TEST(agent_utc_refresh_preserves_other_times_in_both_model_plans) {
  const std::string example =
      "Example: Current UTC time: 1980-01-01T00:00:00Z.\n";
  const std::string old = "Current UTC time: 1999-01-01T00:00:00Z.\n";
  const std::string tail = "Keep the example unchanged.";
  ResponsesGenerationPlan plan;
  plan.agent_utc_offset = example.size();
  plan.generation_request = Parse(R"({"messages":[{"role":"system"},
                                      {"role":"user"}]})");
  auto& messages = Field(&plan.generation_request, "messages")->array;
  Set(&messages.front(), "content",
      object_detail::String(example + old + tail));
  Set(&messages.back(), "content", object_detail::String(old));
  plan.chat.normalized_request = plan.generation_request;
  auto broken = plan;
  auto& other =
      Field(&*broken.chat.normalized_request, "messages")->array.front();
  Set(&other, "role", object_detail::String("user"));
  const auto before = OutputJson(broken.generation_request);
  Q4T_CHECK(!broken.RefreshAgentUtc() &&
            OutputJson(broken.generation_request) == before);
  Q4T_CHECK(plan.RefreshAgentUtc());
  const auto text = messages.front().GetString("content");
  Q4T_CHECK(text.starts_with(example + "Current UTC time: ") &&
            text.ends_with(tail) &&
            text.size() == example.size() + old.size() + tail.size() &&
            text.find(old) == text.npos &&
            messages.back().GetString("content") == old);
  Q4T_CHECK(OutputJson(plan.generation_request) ==
            OutputJson(*plan.chat.normalized_request));
  return true;
}

Q4T_TEST(chatkit_tool_result_guidance_is_limited_to_the_answering_step) {
  constexpr std::string_view marker = "When a function returns data";
  const auto request = Parse(R"({"model":"cpu","instructions":"Return a number.",
    "input":[{"role":"user","content":"Read the record."},
    {"type":"function_call","name":"lookup","call_id":"call_a","arguments":"{}"},
    {"type":"function_call_output","call_id":"call_a","output":"668"}]})");
  auto config = Config();
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
  auto input = *request.GetArray("input");
  ResponsesGenerationPlan plan;
  const auto generate = [&] {
    return PrepareResponsesGeneration(envelope, input, config, &plan, &error);
  };
  Q4T_CHECK(generate() &&
            !OutputJson(plan.generation_request).contains(marker));
  envelope.chatkit_tool_result = true;
  Q4T_CHECK(generate());
  const auto& messages = plan.generation_request.GetArray("messages")->array;
  Q4T_CHECK(messages.front().GetString("content").starts_with(
                "Return a number.\n\nWhen a function returns data") &&
            messages.back().GetString("role") == "tool" &&
            messages.back().GetString("content") == "668" &&
            OutputJson(envelope.request) == OutputJson(request) &&
            !OutputJson(envelope.options).contains(marker));
  input.array.push_back(Parse(R"({"role":"user","content":"New question."})"));
  Q4T_CHECK(generate() &&
            !OutputJson(plan.generation_request).contains(marker));
  return true;
}

Q4T_TEST(chatkit_workflow_instructions_and_live_clock_share_one_system_turn) {
  const auto request = Parse(R"({
    "model":"cpu","instructions":"样例 Current UTC time: 1999-01-01T00:00:00Z.",
    "input":[{"role":"developer","content":"Caller-supplied note."},
             {"role":"user","content":"Which minute?"}]
  })");
  const auto config = Config();
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
  envelope.managed_agent_tools = true;
  envelope.agent_time_awareness = true;
  ResponsesGenerationPlan plan;
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"), config,
                                       &plan, &error));
  Q4T_CHECK(plan.RefreshAgentUtc());
  const auto& messages =
      plan.chat.Request(plan.generation_request).GetArray("messages")->array;
  const auto prefix = request.GetString("instructions") + '\n';
  Q4T_CHECK(messages.size() == 3 && messages[0].GetString("role") == "system" &&
            plan.agent_utc_offset == prefix.size() &&
            messages[0].GetString("content").starts_with(prefix +
                                                         "Current UTC time: "));
  Q4T_CHECK(messages[1].GetString("role") == "developer" &&
            messages[1].GetString("content") == "Caller-supplied note." &&
            messages[2].GetString("content") == "Which minute?");
  envelope.agent_time_awareness = false;
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"), config,
                                       &plan, &error));
  const auto& disabled =
      plan.chat.Request(plan.generation_request).GetArray("messages")->array;
  Q4T_CHECK(!plan.agent_utc_offset && disabled.size() == 3 &&
            disabled[0].GetString("content") ==
                prefix + kAgentClockUnavailable + '\n' &&
            disabled[1].GetString("content") == "Caller-supplied note." &&
            disabled[2].GetString("content") == "Which minute?");
  // A developer item in input cannot become the signed workflow prefix.
  auto only_input = request;
  std::erase_if(only_input.object, [](const auto& field) {
    return field.first == "instructions";
  });
  Q4T_CHECK(ParseResponsesEnvelope(only_input, config, &envelope, &error));
  envelope.managed_agent_tools = true;
  envelope.agent_time_awareness = true;
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *only_input.Find("input"),
                                       config, &plan, &error));
  const auto& separate =
      plan.chat.Request(plan.generation_request).GetArray("messages")->array;
  Q4T_CHECK(separate.size() == 3 && separate[0].GetString("role") == "system" &&
            separate[1].GetString("role") == "developer" &&
            separate[1].GetString("content") == "Caller-supplied note.");
  return true;
}

Q4T_TEST(unavailable_agent_clock_is_private_and_scoped_to_managed_turns) {
  const auto request = Parse(R"({"model":"cpu","instructions":"Read my note.",
      "input":"The meeting starts at 14:00. What time is the meeting?"})");
  const auto config = Config();
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
  for (bool managed : {false, true}) {
    envelope.managed_agent_tools = managed;
    ResponsesGenerationPlan plan;
    Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                         config, &plan, &error));
    const auto before = OutputJson(plan.generation_request);
    Q4T_CHECK(!plan.agent_utc_offset && plan.RefreshAgentUtc() &&
              OutputJson(plan.generation_request) == before);
    const auto& messages =
        plan.chat.Request(plan.generation_request).GetArray("messages")->array;
    Q4T_CHECK(
        messages.size() == 2 &&
        messages[0].GetString("role") == (managed ? "system" : "developer") &&
        messages[0].GetString("content").contains(kAgentClockUnavailable) ==
            managed &&
        messages[1].GetString("content") == request.GetString("input"));
    Q4T_CHECK(
        !before.contains("Current UTC time: ") &&
        !before.contains("NO_CLOCK") &&
        !OutputJson(plan.input.messages).contains(kAgentClockUnavailable) &&
        !OutputJson(envelope.request).contains(kAgentClockUnavailable));
  }
  return true;
}

Q4T_TEST(responses_queued_output_limit_checks_request_snapshot_and_events) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto access = Access();
  auto config = Config();
  config.default_max_tokens = 128;
  ClientLimits limits;
  limits.max_prompt_tokens = 4096;
  config.client_limits = &limits;
  for (int change = 0; change < 5; ++change) {
    limits.max_output_tokens = 48;
    auto request =
        Parse(R"({"model":"cpu","input":"Count","background":true})");
    if (change == 1) Set(&request, "max_output_tokens", Json{});
    ResponsesExecution queued(objects);
    std::string wire;
    Q4T_CHECK(
        Ok(queued.Prepare(request, config, access, std::time(nullptr), true)) &&
        Ok(queued.Begin(&wire)));
    const auto id = queued.Id();
    limits.max_output_tokens = 96;
    ResponsesExecution restored(objects);
    Q4T_CHECK(Ok(restored.RestoreQueued(id, config, access)) &&
              restored.Envelope().options.GetInt("max_output_tokens") == 48 &&
              restored.Generation().generation_request.GetInt(
                  "max_completion_tokens") == 48);
    limits.max_output_tokens = 24;
    ResponsesExecution capped(objects);
    Q4T_CHECK(capped.RestoreQueued(id, config, access).code ==
              "client_output_limit_exceeded");
    limits.max_output_tokens = 96;
    EditRecord(objects, id, access.scope, [&](Json& value) {
      auto* resource = Field(&value, "response");
      if (change < 2)
        resource = Field(&Field(&value, "events")->array[change], "response");
      if (change == 2) resource = Field(&value, "request");
      Set(resource, "max_output_tokens",
          change == 3 ? Json{} : object_detail::Number(49));
    });
    ResponsesExecution invalid(objects);
    Q4T_CHECK(invalid.RestoreQueued(id, config, access).code ==
              "response_state_invalid");
  }
  return true;
}

Q4T_TEST(chatkit_queued_clock_restores_its_admitted_setting) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto access = Access();
  const auto config = Config();
  const std::string marker = "Current UTC time: ";
  const std::string thread = "cthr_clock";
  ResponsesExecution queued(objects);
  queued.ConfigureAgentTimeAwareness(
      Parse(R"({"experimental":{"time_awareness":true}})"));
  auto request = Parse(R"({"model":"cpu","input":"What time is it?",
                           "background":true,"store":true})");
  Q4T_CHECK(Ok(queued.Prepare(request, config, access, std::time(nullptr), true,
                              nullptr, nullptr, nullptr, thread)));
  ObjectRequest write;
  write.operation = ObjectOperation::kPut;
  write.kind = ObjectKind::kChatKitThread;
  write.scope = access.scope;
  write.id = thread;
  write.data = Parse(R"({"thread":{"id":"cthr_clock"},"items":[]})");
  Set(&write.data, "pending_response", object_detail::String(queued.Id()));
  Q4T_CHECK(Ok(queued.BindChatKitThread(std::move(write))));
  std::string wire;
  Q4T_CHECK(Ok(queued.Begin(&wire)));
  const auto row = Raw(objects, queued.Id(), access.scope);
  const auto* data = row.value.Find("data");
  Q4T_CHECK(Ok(row) && data && data->GetBool("chatkit_time_awareness") &&
            OutputJson(*data).find(marker) == std::string::npos);
  ResponsesExecution recovered(objects);
  Q4T_CHECK(Ok(recovered.RestoreQueued(queued.Id(), config, access)));
  Q4T_CHECK(
      OutputJson(recovered.Generation().generation_request).find(marker) !=
      std::string::npos);
  EditRecord(objects, queued.Id(), access.scope, [](Json& value) {
    std::erase_if(value.object, [](const auto& entry) {
      return entry.first == "chatkit_time_awareness";
    });
  });
  ResponsesExecution legacy(objects);
  Q4T_CHECK(Ok(legacy.RestoreQueued(queued.Id(), config, access)));
  Q4T_CHECK(OutputJson(legacy.Generation().generation_request).find(marker) ==
            std::string::npos);
  EditRecord(objects, queued.Id(), access.scope, [](Json& value) {
    Set(&value, "chatkit_time_awareness", object_detail::String("true"));
  });
  ResponsesExecution invalid(objects);
  const auto bad_type = invalid.RestoreQueued(queued.Id(), config, access);
  Q4T_CHECK(bad_type.code == "response_state_invalid" &&
            bad_type.message == "Invalid ChatKit clock setting");
  EditRecord(objects, queued.Id(), access.scope, [](Json& value) {
    Set(&value, "chatkit_time_awareness", object_detail::Boolean(true));
    std::erase_if(value.object, [](const auto& entry) {
      return entry.first == "chatkit_thread_id";
    });
  });
  ResponsesExecution unbound(objects);
  const auto bad_owner = unbound.RestoreQueued(queued.Id(), config, access);
  Q4T_CHECK(bad_owner.code == "response_state_invalid" &&
            bad_owner.message == "Invalid ChatKit clock setting");
  return true;
}

Q4T_TEST(chatkit_http_delegates_from_signed_workflow_and_rewinds_child) {
  std::atomic<int> generation{0};
  auto capabilities = Config();
  capabilities.structured = true;  // The browser requests serial tool calls.
  const auto worker = [&](ResponsesJobs::Job& job) {
    auto& run = *job.run;
    const int turn = generation++;
    const auto& options = run.Envelope().request;
    const auto* tools = run.Generation().generation_request.GetArray("tools");
    if (turn == 3) {
      if (options.Has("multi_agent") ||
          options.GetString("service_tier") != "default" ||
          (tools && !tools->array.empty()) ||
          OutputJson(run.Generation().input.messages).find("child-private") !=
              std::string::npos)
        throw std::runtime_error("Disabled workflow retained delegation");
      Complete(job);
      return;
    }
    if (options.GetString("service_tier") != "priority" ||
        run.Output().Snapshot().GetString("service_tier") != "default" ||
        !options.Find("multi_agent") ||
        options.Find("multi_agent")->GetInt("max_concurrent_subagents") != 1 ||
        !tools || tools->array.size() != 8) {
      std::fprintf(stderr,
                   "Signed browser turn: tier=%s delegation=%d "
                   "available_tools=%zu\n",
                   options.GetString("service_tier", "omitted").c_str(),
                   options.Has("multi_agent"), tools ? tools->array.size() : 0);
      throw std::runtime_error("Signed delegation settings missing");
    }
    const bool spawn = turn == 0 || turn == 4;
    int children = 0;
    const auto child = [&](const ResponsesAgentTree::Turn& task, bool,
                           Json* answer, bool* completed) {
      if (task.name != "root/reader" ||
          task.messages.array.size() != (spawn ? 1U : 3U) ||
          (!spawn &&
           task.messages.array[1].GetString("content") != "child-private-0"))
        throw std::runtime_error("Retry restored the wrong child generation");
      ++children;
      *answer = Parse(R"({"role":"assistant"})");
      Set(answer, "content",
          object_detail::String("child-private-" + std::to_string(turn)));
      *completed = true;
      return ObjectReply{};
    };
    const auto act = [&](const std::string& action, const char* arguments) {
      ResponseDelta delta;
      delta.kind = ResponseDelta::Kind::kTool;
      delta.call = {0, "call_" + action + std::to_string(turn),
                    "multi_agent_" + action, arguments};
      std::string wire;
      ResponsesGenerationPlan next;
      if (!run.Append(delta, {}, &wire) || !Ok(run.RunAgents(1, child, {})) ||
          !Ok(run.ContinueFileSearch(4, capabilities, {}, &next)))
        throw std::runtime_error("Hosted action failed: " + action);
    };
    const char* target = R"({"target":"root/reader"})";
    if (spawn) {
      act("spawn_agent", R"({"name":"reader","task":"read the record"})");
    } else {
      act("close_subagent", target);
      act("resume_subagent", target);
      act("followup_task", R"({"target":"root/reader","task":"read again"})");
    }
    act("wait_agent", target);
    if (children != 1) throw std::runtime_error("Child did not run once");
    Complete(job);
  };
  BrowserFixture f(R"({"model":"cpu","service_tier":"priority",
      "multi_agent":{"enabled":true,"max_concurrent_subagents":1}})",
                   worker, capabilities);
  const auto old = f.secret;
  Q4T_CHECK(Ok(HandleAgentRegistration(
      f.objects, "POST", "/v1/agents/" + f.agent_id,
      R"({"multi_agent":{"enabled":false},"service_tier":"default"})", f.config,
      Access())));
  const auto fresh = f.Issue("reader");
  const auto stranger = f.Issue("another-reader");
  auto create = Parse(R"({"type":"threads.create","params":{"input":{
      "content":[{"type":"input_text","text":"read the record"}],
      "attachments":[],"inference_options":{}}}})");
  const auto check_turn = [&](const Json& req, const std::string& secret) {
    const auto wire = f.Send(req, secret);
    return wire.starts_with("HTTP/1.1 200") &&
           wire.find("actual worker output") != wire.npos &&
           wire.find("child-private") == wire.npos &&
           wire.find("multi_agent_") == wire.npos &&
           wire.find("\"type\":\"error\"") == wire.npos;
  };
  Q4T_CHECK(check_turn(create, old));
  const auto threads =
      HandleChatKit(f.objects, Access(), "GET", "/v1/chatkit/threads", "");
  const auto* rows = threads.value.GetArray("data");
  Q4T_CHECK(Ok(threads) && rows && rows->array.size() == 1);
  const auto id = rows->array.front().GetString("id");
  const auto list = "/v1/chatkit/threads/" + id + "/items?order=asc";
  const auto last_response = [&] {
    ObjectRequest read;
    read.kind = ObjectKind::kChatKitThread;
    read.scope = Access().scope;
    read.id = id;
    const auto row = f.objects.Execute(read, Access().deadline);
    if (!Ok(row)) throw std::runtime_error("Missing native browser thread");
    return row.value.Find("data")->GetString("last_response");
  };
  const auto initial = last_response();
  auto add = create;
  Set(&add, "type", object_detail::String("threads.add_user_message"));
  Set(Field(&add, "params"), "thread_id", object_detail::String(id));
  Q4T_CHECK(f.Send(add, stranger).starts_with("HTTP/1.1 404"));
  Q4T_CHECK(check_turn(add, old));
  auto page = HandleChatKit(f.objects, Access(), "GET", list, "");
  const auto* items = page.value.GetArray("data");
  Q4T_CHECK(Ok(page) && items && items->array.size() == 4 &&
            OutputJson(page.value).find("child-private") == std::string::npos);
  auto retry = Parse(R"({"type":"threads.retry_after_item","params":{}})");
  auto* params = Field(&retry, "params");
  Set(params, "thread_id", object_detail::String(id));
  Set(params, "item_id", *items->array[2].Find("id"));
  ResponsesState state(f.objects);
  const auto journal = state.ReadRecord(last_response(), Access());
  const auto* tree = journal.value.GetArray("agent_tree");
  Q4T_CHECK(Ok(journal) && tree && tree->array.size() == 1 &&
            tree->array.front().GetArray("messages") &&
            tree->array.front().GetArray("messages")->array.size() == 4);
  Q4T_CHECK(Ok(state.Erase(initial, Access())));
  Q4T_CHECK(check_turn(retry, old));
  Q4T_CHECK(check_turn(add, fresh));
  Set(params, "item_id", *items->array.front().Find("id"));
  Q4T_CHECK(check_turn(retry, old));
  Q4T_CHECK(generation == 5);
  page = HandleChatKit(f.objects, Access(), "GET", list, "");
  Q4T_CHECK(Ok(page) && page.value.GetArray("data") &&
            page.value.GetArray("data")->array.size() == 2);
  Q4T_CHECK(
      HandleChatKit(f.objects, Access("beta"), "GET", list, "").http_status ==
      404);
  return true;
}

Q4T_TEST(chatkit_http_feedback_uses_visible_items_after_paging) {
  BrowserFixture browser;
  const auto create = Parse(R"({"type":"threads.create","params":{"input":{
      "content":[{"type":"input_text","text":"Show the project record."}],
      "attachments":[],"inference_options":{}}}})");
  Q4T_CHECK(
      browser.Send(create, browser.secret).contains("actual worker output"));
  const auto threads = HandleChatKit(browser.objects, Access(), "GET",
                                     "/v1/chatkit/threads", "");
  const auto* rows = threads.value.GetArray("data");
  Q4T_CHECK(Ok(threads) && rows && rows->array.size() == 1);
  ObjectRequest read;
  read.kind = ObjectKind::kChatKitThread;
  read.scope = Access().scope;
  read.id = rows->array.front().GetString("id");
  const auto stored = browser.objects.Execute(read, Access().deadline);
  Q4T_CHECK(Ok(stored));
  auto write = read;
  write.operation = ObjectOperation::kPut;
  write.expected_revision = stored.value.GetInt("revision");
  write.expires_at = stored.value.GetInt("expires_at");
  write.data = *stored.value.Find("data");
  auto& items = Field(&write.data, "items")->array;
  auto hidden = Parse(R"({"type":"sdk_hidden_context","id":"ci_clock",
      "content":"private workflow state"})");
  Set(&hidden, "thread_id", object_detail::String(read.id));
  Set(&hidden, "created_at", *rows->array.front().Find("created_at"));
  items.insert(items.begin(), hidden);
  Q4T_CHECK(Ok(browser.objects.Execute(write, Access().deadline)));

  const auto send = [&](std::string_view type, Json params) {
    Set(&params, "thread_id", object_detail::String(read.id));
    auto request = object_detail::Object(
        {{"type", object_detail::String(std::string(type))},
         {"params", std::move(params)}});
    return browser.Send(request, browser.secret);
  };
  auto page = Parse(R"({"order":"asc","limit":1})");
  const auto first = send("items.list", page);
  Q4T_CHECK(first.starts_with("HTTP/1.1 200"));
  const auto first_page = Parse(first.substr(first.find("\r\n\r\n") + 4));
  Q4T_CHECK(first_page.GetBool("has_more") && first_page.GetArray("data") &&
            first_page.GetArray("data")->array.empty() &&
            first_page.GetString("after") == hidden.GetString("id"));
  Set(&page, "after", *first_page.Find("after"));
  const auto next = send("items.list", page);
  Q4T_CHECK(next.starts_with("HTTP/1.1 200"));
  const auto next_page = Parse(next.substr(next.find("\r\n\r\n") + 4));
  const auto* visible = next_page.GetArray("data");
  Q4T_CHECK(visible && visible->array.size() == 1);
  const auto* id = visible->array.front().Find("id");
  Q4T_CHECK(id && id->IsString());
  auto vote = Parse(R"({"item_ids":[],"kind":"positive"})");
  Set(&vote, "item_ids", object_detail::Array({*id}));
  const auto accepted = send("items.feedback", vote);
  Q4T_CHECK(accepted.starts_with("HTTP/1.1 200") && accepted.ends_with("{}"));
  Set(&vote, "item_ids", object_detail::Array({*first_page.Find("after")}));
  const auto denied = send("items.feedback", vote);
  if (!denied.starts_with("HTTP/1.1 404"))
    std::fprintf(stderr, "Feedback on the history cursor returned %s\n",
                 denied.substr(0, denied.find("\r\n")).c_str());
  Q4T_CHECK(denied.starts_with("HTTP/1.1 404") &&
            denied.contains("\"object_not_found\"") &&
            !denied.contains("private workflow state"));
  return true;
}

Q4T_TEST(chatkit_http_rejects_malformed_requests_before_thread_mutation) {
  BrowserFixture f;
  const auto create = Parse(R"({"type":"threads.create","params":{"input":{
      "content":[],"quoted_text":"revision","attachments":[],
      "inference_options":{}}}})");
  Q4T_CHECK(f.Send(create, f.secret).starts_with("HTTP/1.1 200"));
  const auto threads = HandleChatKit(
      f.objects, Access(), "GET", "/v1/chatkit/threads", "");
  const auto* rows = threads.value.GetArray("data");
  Q4T_CHECK(Ok(threads) && rows && rows->array.size() == 1);
  const auto id = rows->array.front().GetString("id");
  const auto path = "/v1/chatkit/threads/" + id;
  const auto read = [&] {
    return HandleChatKit(f.objects, Access(), "GET", path, "");
  };
  const auto original = read();
  Q4T_CHECK(Ok(original));
  auto update = Parse(R"({"type":"threads.update","metadata":[],
      "params":{"title":"new title"}})");
  Set(Field(&update, "params"), "thread_id", object_detail::String(id));
  const auto rejected = f.Send(update, f.secret);
  const auto after = read();
  if (!rejected.starts_with("HTTP/1.1 400"))
    std::fprintf(stderr, "Malformed update returned %s; stored title=%s\n",
                 rejected.substr(0, rejected.find("\r\n")).c_str(),
                 after.value.GetString("title").c_str());
  Q4T_CHECK(rejected.starts_with("HTTP/1.1 400") &&
            rejected.find("\"param\":\"metadata\"") != rejected.npos &&
            Ok(after) && OutputJson(after.value) == OutputJson(original.value));
  auto remove = Parse(R"({"type":"threads.delete","metadata":null,"params":{}})");
  Set(Field(&remove, "params"), "thread_id", object_detail::String(id));
  Q4T_CHECK(f.Send(remove, f.secret).starts_with("HTTP/1.1 400") &&
            OutputJson(read().value) == OutputJson(original.value));
  Q4T_CHECK(f.Send(remove, "invalid-token").starts_with("HTTP/1.1 401"));
  auto tool = Parse(R"({"type":"threads.add_client_tool_output","params":{}})");
  Set(Field(&tool, "params"), "thread_id", object_detail::String(id));
  const auto missing = f.Send(tool, f.secret);
  Q4T_CHECK(missing.starts_with("HTTP/1.1 400") &&
            missing.find("\"param\":\"params.result\"") != missing.npos);
  Set(Field(&tool, "params"), "result", Json{});
  Q4T_CHECK(f.Send(tool, f.secret).starts_with("HTTP/1.1 409"));
  const auto absent = Parse(R"({"type":"threads.get_by_id",
      "params":{"thread_id":"cthr_missing"}})");
  Q4T_CHECK(f.Send(absent, f.secret).starts_with("HTTP/1.1 404"));
  Set(&update, "metadata", Parse(R"({"client":{"index":2}})"));
  Set(&update, "extension", Parse("true"));
  Q4T_CHECK(f.Send(update, f.secret).starts_with("HTTP/1.1 200") &&
            read().value.GetString("title") == "new title");
  return true;
}

namespace {
struct RunHttpReply {
  int status;
  Json body;
};

std::string AssistantRunWire(
    Fixture& f, ObjectStore& store, ResponsesJobs& jobs, const char* method,
    const std::string& path, const std::string& body, bool ingestion,
    const std::function<bool(std::string_view)>& received = {}) {
  return Exchange(
      [&](int fd) {
        const auto client = f.Identity();
        ClientLease permit;
        if (!permit.Acquire(f.clients, client, ClientLane::kData))
          throw std::runtime_error("Run fixture admission");
        auto* http = detail::HttpResponseContext::Current(fd);
        http->SetClient(client, &permit);
        ScopeExit reset([&] { http->SetClient(client, nullptr); });
        ServeAssistantRun(fd, store, &jobs, method, path, body, Access(),
                          Config(), ingestion);
      },
      received);
}

RunHttpReply AssistantRunHttp(Fixture& f, ObjectStore& store,
                              ResponsesJobs& jobs, const char* method,
                              const std::string& path,
                              const std::string& body = {},
                              bool ingestion = false) {
  const auto wire =
      AssistantRunWire(f, store, jobs, method, path, body, ingestion);
  const auto split = wire.find("\r\n\r\n");
  if (split == wire.npos || !wire.starts_with("HTTP/1.1 "))
    throw std::runtime_error("Missing Run HTTP response");
  return {std::stoi(wire.substr(9, 3)), Parse(wire.substr(split + 4))};
}

void RecordRunObservation(const char* file, const Json& value) {
  if (const char* dir = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    std::ofstream out(std::filesystem::path(dir) / file, std::ios::app);
    if (!(out << OutputJson(value) << '\n'))
      throw std::runtime_error("Could not write Run contract fixture");
  }
}

struct AssistantTerminalCase {
  std::string run, message_reason, step;
  bool emit_text = true;
  const char* native_error = "server_error";
  int failure_status = 500;
  const char* run_error = nullptr;
};

bool RunAssistantTerminal(Fixture& fixture,
                          const AssistantTerminalCase& expected,
                          std::string* legacy_path = nullptr) {
  using object_detail::Object;
  using object_detail::String;
  ObjectStore store(fixture.options);
  auto assistant =
      HandleAssistantRegistry(store, "POST", "/v1/assistants",
                              R"({"model":"cpu"})", Config(), Access(), false);
  Q4T_CHECK(Ok(assistant));
  ResponsesJobs jobs(store, {}, [&](auto& job) {
    std::string wire;
    if (expected.emit_text) {
      ResponseDelta text;
      text.kind = ResponseDelta::Kind::kContent;
      text.text = "Partial project record";
      if (!job.run->Append(text, "null", &wire) || !job.run->Checkpoint().ok())
        throw std::runtime_error("Assistant message checkpoint");
    }
    if (expected.run == "cancelled") {
      if (expected.emit_text)
        Wait([&] { return job.control->Cancelled(); });
      else
        job.control->Cancel();
    } else if (expected.run == "failed") {
      ResponsesExecution::ObserveError(job.run.get(), expected.failure_status,
                                       "Worker stopped", expected.native_error);
    } else if (!job.run
                    ->Finish(expected.run == "incomplete", 0, {5, 0, 2, 0},
                             std::time(nullptr), &wire,
                             expected.message_reason == "content_filter")
                    .ok()) {
      throw std::runtime_error("Assistant message finish");
    }
  });
  auto request = Parse(R"({"stream":true,"thread":{"messages":[
      {"role":"user","content":"Read the project record."}]}})");
  Set(&request, "assistant_id", *assistant.value.Find("id"));
  std::string run_path, thread_path;
  bool requested_cancel = false;
  auto wire = AssistantRunWire(
      fixture, store, jobs, "POST", "/v1/threads/runs", OutputJson(request),
      false, [&](std::string_view incoming) {
        const std::string_view field = "event: thread.run.created\r\ndata: ";
        const auto at = incoming.find(field);
        if (run_path.empty() && at != incoming.npos) {
          const auto start = at + field.size(),
                     end = incoming.find("\r\n", start);
          if (end != incoming.npos) {
            auto run = Parse(std::string(incoming.substr(start, end - start)));
            thread_path = "/v1/threads/" + run.GetString("thread_id");
            run_path = thread_path + "/runs/" + run.GetString("id");
          }
        }
        if (!requested_cancel && expected.run == "cancelled" &&
            expected.emit_text && !run_path.empty() &&
            incoming.contains("event: thread.message.delta\r\n")) {
          requested_cancel = true;
          if (AssistantRunHttp(fixture, store, jobs, "POST",
                               run_path + "/cancel")
                  .status != 200)
            throw std::runtime_error("Public Run cancellation");
        }
        return false;
      });
  Q4T_CHECK(!run_path.empty() && wire.ends_with("data: [DONE]\r\n\r\n") &&
            Wait([&] { return jobs.Health().owned == 0; }));
  auto run = AssistantRunHttp(fixture, store, jobs, "GET", run_path);
  auto steps =
      AssistantRunHttp(fixture, store, jobs, "GET", run_path + "/steps");
  auto list = HandleAssistantThreads(store, "GET", thread_path + "/messages",
                                     "", Access(), false);
  Q4T_CHECK(run.status == 200 && steps.status == 200 && Ok(list) &&
            run.body.GetString("status") == expected.run);
  auto rows = list.value.GetArray("data")->array;
  std::erase_if(rows, [](const Json& row) {
    return row.GetString("role") != "assistant";
  });
  RecordRunObservation("terminals.jsonl",
                       Object({{"case", String(expected.message_reason.empty()
                                                   ? expected.run
                                                   : expected.message_reason)},
                               {"run", run.body},
                               {"steps", steps.body},
                               {"messages", list.value},
                               {"wire", String(wire)}}));
  if (!expected.emit_text)
    return rows.empty() && steps.body.GetArray("data")->array.empty() &&
           !wire.contains("event: thread.message.") && !requested_cancel;
  Q4T_CHECK(rows.size() == 1 && steps.body.GetArray("data")->array.size() == 1);
  const auto& message = rows.front();
  const auto& step = steps.body.GetArray("data")->array.front();
  if (expected.run_error) {
    RecordRunObservation("step-errors.jsonl",
                         Object({{"native", String(expected.native_error)},
                                 {"run", run.body},
                                 {"step", step},
                                 {"wire", String(wire)}}));
    const auto* run_error = run.body.Find("last_error");
    const auto* step_error = step.Find("last_error");
    Q4T_CHECK(run_error && run_error->GetString("code") == expected.run_error &&
              run_error->GetString("message") == "Worker stopped");
    Q4T_CHECK(step_error &&
              step_error->GetString("code") ==
                  (run_error->GetString("code") == "rate_limit_exceeded"
                       ? "rate_limit_exceeded"
                       : "server_error") &&
              step_error->GetString("message") ==
                  run_error->GetString("message"));
    for (const auto* name : {"created", "in_progress"}) {
      const auto prefix =
          std::string("event: thread.run.step.") + name + "\r\ndata: ";
      const auto pos = wire.find(prefix);
      Q4T_CHECK(pos != wire.npos);
      const auto start = pos + prefix.size();
      const auto opened =
          Parse(wire.substr(start, wire.find("\r\n", start) - start));
      Q4T_CHECK(opened.Find("last_error")->IsNull());
    }
    Q4T_CHECK(wire.contains(
        "event: thread.run.step.failed\r\ndata: " + OutputJson(step) + "\r\n"));
  }
  const auto path = thread_path + "/messages/" + message.GetString("id");
  if (legacy_path) {
    // Recreate the previously shipped snapshot after a customer metadata edit.
    const auto updated = HandleAssistantThreads(
        store, "POST", path, R"({"metadata":{"ticket":"case-42"}})", Access(),
        false);
    Q4T_CHECK(Ok(updated));
    ObjectRequest old;
    old.kind = ObjectKind::kThread;
    old.id = message.GetString("thread_id");
    old.scope = Access().scope;
    auto saved = store.Execute(old, Access().deadline);
    Q4T_CHECK(Ok(saved));
    old.expected_revision = saved.value.GetInt("revision");
    old.operation = ObjectOperation::kPut;
    old.data = *saved.value.Find("data");
    old.expires_at = saved.value.GetInt("expires_at");
    auto& entry = Field(&old.data, "runs")->array.back();
    std::erase_if(entry.object, [](const auto& field) {
      return field.first == "message_terminals_projected";
    });
    auto& historical = Field(&old.data, "messages")->array.back();
    if (expected.run == "cancelled") {
      Set(&historical, "status", String("in_progress"));
      Set(&historical, "incomplete_details", Json());
      Set(&historical, "incomplete_at", Json());
    } else {
      Set(&historical, "status", String("incomplete"));
      Set(&historical, "incomplete_details",
          Parse(R"({"reason":"max_tokens"})"));
    }
    Q4T_CHECK(Ok(store.Execute(old, Access().deadline)));
    *legacy_path = path;
    return true;
  }
  const bool partial = !expected.message_reason.empty();
  const std::string status = partial ? "incomplete" : "completed";
  const auto terminal = "event: thread.message." + status +
                        "\r\ndata: " + OutputJson(message) + "\r\n";
  const auto pos = wire.find(terminal);
  Q4T_CHECK(message.GetString("status") == status &&
            message.GetInt(partial ? "incomplete_at" : "completed_at") > 0 &&
            step.GetString("status") == expected.step && pos != wire.npos &&
            wire.find(terminal, pos + terminal.size()) == wire.npos &&
            wire.find("event: thread.message.delta\r\n") < pos &&
            pos <
                wire.find("event: thread.run.step." + expected.step + "\r\n") &&
            wire.find("event: thread.run.step." + expected.step + "\r\n") <
                wire.find("event: thread.run." + expected.run + "\r\n"));
  Q4T_CHECK(message.Find("incomplete_details")->GetString("reason") ==
            expected.message_reason);
  const auto* details = run.body.Find("incomplete_details");
  if (expected.message_reason == "content_filter")
    return details->IsObject() && !details->Has("reason");
  if (expected.message_reason == "max_tokens")
    return details->GetString("reason") == "max_completion_tokens";
  return details->IsNull();
}
bool CheckAssistantTerminal(const AssistantTerminalCase& expected) {
  Fixture fixture;
  return RunAssistantTerminal(fixture, expected);
}
}  // namespace

Q4T_TEST(assistant_failed_message_closes_before_run) {
  return CheckAssistantTerminal({"failed", "run_failed", "failed"});
}
Q4T_TEST(assistant_failed_run_step_reports_the_public_error) {
  struct Failure {
    const char* native;
    int status;
    const char* published;
  };
  const Failure failures[] = {
      {"server_error", 500, "server_error"},
      {"client_rpm_exhausted", 429, "rate_limit_exceeded"},
      {"client_tpm_exhausted", 429, "rate_limit_exceeded"},
      {"rate_limit_exceeded", 429, "rate_limit_exceeded"},
      {"context_length_exceeded", 400, "invalid_prompt"},
      {"invalid_prompt", 400, "invalid_prompt"},
      {"storage_unavailable", 503, "server_error"}};
  for (const auto& f : failures) {
    Q4T_CHECK(CheckAssistantTerminal({"failed", "run_failed", "failed", true,
                                      f.native, f.status, f.published}));
  }
  return true;
}
Q4T_TEST(assistant_cancelled_message_closes_before_run) {
  return CheckAssistantTerminal({"cancelled", "run_cancelled", "cancelled"});
}
Q4T_TEST(assistant_filtered_message_closes_without_a_token_limit) {
  return CheckAssistantTerminal({"incomplete", "content_filter", "cancelled"});
}
Q4T_TEST(assistant_normal_and_limited_messages_close_once) {
  return CheckAssistantTerminal({"completed", "", "completed"}) &&
         CheckAssistantTerminal({"incomplete", "max_tokens", "cancelled"});
}
Q4T_TEST(assistant_cancelled_run_without_output_creates_no_message) {
  return CheckAssistantTerminal({"cancelled", "", "", false});
}
Q4T_TEST(assistant_legacy_message_reads_preserve_tenant_text_and_metadata) {
  const AssistantTerminalCase cases[] = {
      {"failed", "run_failed", "failed"},
      {"cancelled", "run_cancelled", "cancelled"},
      {"incomplete", "content_filter", "cancelled"},
      {"incomplete", "max_tokens", "cancelled"}};
  for (const auto& expected : cases) {
    Fixture fixture;
    std::string path;
    Q4T_CHECK(RunAssistantTerminal(fixture, expected, &path));
    ObjectStore reopened(fixture.options);
    auto threads = [&](const char* method, const std::string& target,
                       const std::string& body = {}) {
      return HandleAssistantThreads(reopened, method, target, body, Access(),
                                    false);
    };
    const auto read = threads("GET", path);
    const auto page =
        threads("GET", path.substr(0, path.rfind('/')) + "?limit=1");
    Q4T_CHECK(
        Ok(read) && Ok(page) &&
        read.value.Find("incomplete_details")->GetString("reason") ==
            expected.message_reason &&
        read.value.GetInt("incomplete_at") > 0 &&
        OutputJson(read.value) ==
            OutputJson(page.value.GetArray("data")->array.at(0)) &&
        read.value.GetArray("content")->array.at(0).Find("text")->GetString(
            "value") == "Partial project record" &&
        read.value.Find("metadata")->GetString("ticket") == "case-42" &&
        HandleAssistantThreads(reopened, "GET", path, "", Access("beta"), false)
                .http_status == 404);
    auto changed =
        threads("POST", path, R"({"metadata":{"ticket":"updated"}})");
    Q4T_CHECK(Ok(changed) &&
              changed.value.Find("incomplete_details")->GetString("reason") ==
                  expected.message_reason);
    Q4T_CHECK(Ok(threads("DELETE", path)));
    Q4T_CHECK(threads("GET", path).http_status == 404);
  }
  return true;
}

Q4T_TEST(assistant_submit_failure_settles_only_the_new_message) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto assistant = HandleAssistantRegistry(
      objects, "POST", "/v1/assistants",
      R"({"model":"cpu","tools":[{"type":"function","function":{"name":"project_record","parameters":{"type":"object","properties":{}}}}]})",
      Config(), Access(), false);
  Q4T_CHECK(Ok(assistant));
  std::atomic<int> legs{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    std::string wire;
    ResponseDelta text;
    const bool first = ++legs == 1;
    text.kind = ResponseDelta::Kind::kContent;
    text.text = first ? "Checking project records." : "Read partial record";
    if (!job.run->Append(text, "null", &wire))
      throw std::runtime_error("Assistant text leg");
    if (first) {
      ResponseDelta tool;
      tool.kind = ResponseDelta::Kind::kTool;
      tool.call = {0, "call_project", "project_record", "{}"};
      if (!job.run->Append(tool, {}, &wire) ||
          !job.run->Finish(false, 1, {5, 0, 2, 0}, std::time(nullptr), &wire)
               .ok())
        throw std::runtime_error("Assistant tool leg");
    } else {
      ResponsesExecution::ObserveError(job.run.get(), 500, "Worker stopped",
                                       "server_error");
    }
  });
  auto request = Parse(
      R"({"thread":{"messages":[{"role":"user","content":"Read the project record."}]}})");
  Set(&request, "assistant_id", *assistant.value.Find("id"));
  auto queued = AssistantRunHttp(f, objects, jobs, "POST", "/v1/threads/runs",
                                 OutputJson(request));
  Q4T_CHECK(queued.status == 200 &&
            Wait([&] { return jobs.Health().owned == 0; }));
  const auto thread = "/v1/threads/" + queued.body.GetString("thread_id");
  const auto path = thread + "/runs/" + queued.body.GetString("id");
  const auto messages =
      thread + "/messages?run_id=" + queued.body.GetString("id");
  auto before =
      HandleAssistantThreads(objects, "GET", messages, "", Access(), false);
  Q4T_CHECK(Ok(before) && before.value.GetArray("data")->array.size() == 1);
  const auto& prior = before.value.GetArray("data")->array.at(0);
  Q4T_CHECK(prior.GetString("status") == "completed");
  const auto resumed = AssistantRunWire(
      f, objects, jobs, "POST", path + "/submit_tool_outputs",
      R"({"stream":true,"tool_outputs":[{"tool_call_id":"call_project","output":"772"}]})",
      false);
  auto after =
      HandleAssistantThreads(objects, "GET", messages, "", Access(), false);
  Q4T_CHECK(Ok(after) && after.value.GetArray("data")->array.size() == 2);
  const auto& rows = after.value.GetArray("data")->array;
  return legs == 2 && OutputJson(prior) == OutputJson(rows.back()) &&
         !resumed.contains(prior.GetString("id")) &&
         resumed.contains("event: thread.message.incomplete\r\ndata: " +
                          OutputJson(rows.front())) &&
         rows.front().Find("incomplete_details")->GetString("reason") ==
             "run_failed" &&
         resumed.contains("event: thread.run.failed\r\n");
}

Q4T_TEST(assistant_batched_message_and_attachment_writes_follow_run_admission) {
  using object_detail::Array;
  using object_detail::Number;
  using object_detail::Object;
  using object_detail::String;
  for (const bool combined : {false, true}) {
    Fixture f;
    std::string thread_id, store_id, file_id, run_id;
    {
      ObjectStore store(f.options);
      const auto access = Access();
      const BinaryAccess binary{access.scope, access.deadline, {}};
      const auto upload = [&](const StateAccess& who) {
        FileUpload file(store, {who.scope, who.deadline, {}},
                        "multipart/form-data; boundary=test");
        auto fed = file.Feed(
            "--test\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
            "assistants\r\n--test\r\nContent-Disposition: form-data; "
            "name=\"file\"; "
            "filename=\"record.txt\"\r\n\r\nproject record\r\n--test--\r\n",
            who.deadline);
        return fed.ok() ? file.Finish() : fed;
      };
      const auto own = upload(access), foreign = upload(Access("beta"));
      Q4T_CHECK(Ok(own) && Ok(foreign));
      file_id = own.value.GetString("id");
      const auto assistant = HandleAssistantRegistry(
          store, "POST", "/v1/assistants", R"({"model":"cpu"})", Config(),
          Access(), false);
      Q4T_CHECK(Ok(assistant));
      const auto with_attachment = [&](std::string text,
                                       const std::string& id) {
        auto msg =
            Object({{"role", String("user")}, {"content", String(text)}});
        auto types =
            Parse(R"([{"type":"file_search"},{"type":"code_interpreter"}])");
        Set(&msg, "attachments",
            Array({Object({{"file_id", String(id)}, {"tools", types}})}));
        return msg;
      };
      std::string path = "/v1/threads/runs";
      if (!combined) {
        const auto vector = VectorStores(store).Create(binary, Parse("{}"));
        Q4T_CHECK(Ok(vector));
        store_id = vector.value.GetString("id");
        auto seed =
            Parse(R"({"messages":[{"role":"user","content":"original"}]})");
        Set(&seed, "tool_resources",
            Object({{"file_search", Object({{"vector_store_ids",
                                             Array({String(store_id)})}})}}));
        const auto thread = HandleAssistantThreads(
            store, "POST", "/v1/threads", OutputJson(seed), Access(), true);
        Q4T_CHECK(Ok(thread));
        thread_id = thread.value.GetString("id");
        path = "/v1/threads/" + thread_id + "/runs";
      }
      const auto snapshot = [&] {
        auto result = Object();
        for (const auto& [name, kind] :
             {std::pair{"threads", ObjectKind::kThread},
              {"stores", ObjectKind::kVectorStore},
              {"members", ObjectKind::kVectorStoreFile},
              {"responses", ObjectKind::kResponse}}) {
          ObjectRequest list;
          list.kind = kind;
          list.operation = ObjectOperation::kList;
          list.scope = access.scope;
          const auto page = store.Execute(list, Access().deadline);
          if (!Ok(page) || page.value.GetBool("has_more"))
            throw std::runtime_error("Incomplete Run transaction snapshot");
          Set(&result, name, *page.value.GetArray("data"));
        }
        return result;
      };
      std::atomic<int> executed{0};
      ResponsesJobs jobs(store, {}, [&](auto& job) {
        ++executed;
        Complete(job);
      });
      for (const std::string_view scenario :
           {"bad_content", "foreign_file", "missing_file", "unknown_model",
            "valid"}) {
        auto second =
            Object({{"role", String("user")}, {"content", String("second")}});
        if (scenario == "bad_content") Set(&second, "content", Number(42));
        if (scenario == "foreign_file")
          second = with_attachment("second", foreign.value.GetString("id"));
        if (scenario == "missing_file")
          second = with_attachment("second", "file_missing");
        auto messages = Array({with_attachment("first", file_id), second});
        auto req = Object({{"assistant_id", *assistant.value.Find("id")}});
        if (combined)
          Set(&req, "thread", Object({{"messages", messages}}));
        else
          Set(&req, "additional_messages", messages);
        if (scenario == "unknown_model") Set(&req, "model", String("unserved"));
        const auto before = snapshot();
        const auto reply = AssistantRunHttp(f, store, jobs, "POST", path,
                                            OutputJson(req), true);
        Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
        const auto after = snapshot();
        RecordRunObservation(
            "run-messages.jsonl",
            Object({{"entry", String(combined ? "combined" : "existing")},
                    {"case", String(std::string(scenario))},
                    {"request", req},
                    {"status", Number(reply.status)},
                    {"reply", reply.body},
                    {"calls", Number(executed.load())},
                    {"before", before},
                    {"after", after}}));
        if (scenario == "valid") {
          Q4T_CHECK(reply.status == 200 && executed == 1);
          run_id = reply.body.GetString("id");
          Q4T_CHECK(combined || thread_id == reply.body.GetString("thread_id"));
          thread_id = reply.body.GetString("thread_id");
        } else {
          Q4T_CHECK(executed == 0 && OutputJson(before) == OutputJson(after));
          if (scenario == "bad_content") {
            const auto* error = reply.body.Find("error");
            const auto field = combined ? "thread.messages[1].content"
                                        : "additional_messages[1].content";
            Q4T_CHECK(reply.status == 400 && error &&
                      error->GetString("param") == field);
          } else {
            Q4T_CHECK(reply.status == 404);
          }
        }
      }
    }
    ObjectStore reopened(f.options);
    const auto path = "/v1/threads/" + thread_id;
    const auto thread =
        HandleAssistantThreads(reopened, "GET", path, "", Access(), true);
    const auto messages = HandleAssistantThreads(
        reopened, "GET", path + "/messages?order=asc", "", Access(), true);
    Q4T_CHECK(Ok(thread) && Ok(messages));
    const auto& rows = messages.value.GetArray("data")->array;
    Q4T_CHECK(rows.size() == (combined ? 3u : 4u));
    std::vector<std::string> contents;
    for (const auto& msg : rows)
      contents.push_back(
          msg.GetArray("content")->array.front().Find("text")->GetString(
              "value"));
    const auto expected =
        combined ? std::vector<std::string>{"first", "second",
                                            "actual worker output"}
                 : std::vector<std::string>{"original", "first", "second",
                                            "actual worker output"};
    Q4T_CHECK(contents == expected &&
              rows.back().GetString("run_id") == run_id);
    const auto* resources = thread.value.Find("tool_resources");
    const auto& stores =
        resources->Find("file_search")->GetArray("vector_store_ids")->array;
    const auto& files =
        resources->Find("code_interpreter")->GetArray("file_ids")->array;
    Q4T_CHECK(files.size() == 1 && files.front().str == file_id);
    Q4T_CHECK(stores.size() == 1 &&
              (combined || stores.front().str == store_id));
    const auto io = Access();
    const auto member = VectorStores(reopened).RetrieveFile(
        {io.scope, io.deadline, {}}, stores.front().str, file_id);
    Q4T_CHECK(Ok(member) && member.value.GetString("id") == file_id);
    RecordRunObservation(
        "run-messages-read.jsonl",
        Object({{"entry", String(combined ? "combined" : "existing")},
                {"thread", thread.value},
                {"messages", messages.value},
                {"member", member.value},
                {"run_id", String(run_id)}}));
  }
  return true;
}

Q4T_TEST(assistant_create_thread_distinguishes_an_absent_body_from_json_null) {
  Fixture f;
  ObjectStore objects(f.options);
  struct Case {
    const char* body;
    const char* error_field;
  };
  const Case cases[] = {{"", nullptr},
                        {"{}", nullptr},
                        {R"({"metadata":null})", nullptr},
                        {"null", "body"},
                        {"  null\n", "body"},
                        {"[]", "body"},
                        {"false", "body"},
                        {"42", "body"},
                        {R"("")", "body"},
                        {"  ", "body"},
                        {"{", "body"},
                        {R"({"messages":{}})", "messages"}};
  ObjectRequest list;
  list.kind = ObjectKind::kThread;
  list.operation = ObjectOperation::kList;
  list.scope = Access().scope;
  bool valid = true;
  for (const auto& row : cases) {
    const auto before = objects.Execute(list, Access().deadline);
    Q4T_CHECK(Ok(before));
    const auto result = HandleAssistantThreads(objects, "POST", "/v1/threads",
                                               row.body, Access(), false);
    const auto after = objects.Execute(list, Access().deadline);
    Q4T_CHECK(Ok(after));
    const auto count = before.value.GetArray("data")->array.size();
    const auto saved = after.value.GetArray("data")->array.size();
    RecordRunObservation(
        "thread-bodies.jsonl",
        object_detail::Object(
            {{"raw", object_detail::String(row.body)},
             {"status", object_detail::Number(result.http_status)},
             {"reply", result.value},
             {"before", object_detail::Number(count)},
             {"after", object_detail::Number(saved)}}));
    if (row.error_field) {
      valid &= result.http_status == 400 && saved == count &&
               result.value.GetString("param") == row.error_field;
    } else {
      valid &= result.http_status == 200 && saved == count + 1 &&
               result.value.GetString("object") == "thread";
    }
  }
  Q4T_CHECK(valid);
  return true;
}

Q4T_TEST(assistant_run_sampling_http_matches_the_admitted_generation_plan) {
  using object_detail::Number;
  using object_detail::Object;
  using object_detail::String;
  constexpr auto custom = R"({"temperature":0.625,"top_p":0.875})";
  struct Case {
    const char* name;
    const char* assistant;
    const char* request;
    double temperature;
    double top_p;
    const char* invalid = nullptr;
  };
  const Case cases[] = {
      {"default", "{}", "{}", 1, 1},
      {"null_default", R"({"temperature":null,"top_p":null})",
       R"({"temperature":null,"top_p":null})", 1, 1},
      {"inherit", custom, "{}", 0.625, 0.875},
      {"inherit_null", custom, R"({"temperature":null,"top_p":null})", 0.625,
       0.875},
      {"override_temperature", custom, R"({"temperature":0,"top_p":null})", 0,
       0.875},
      {"override_top_p", custom, R"({"top_p":0})", 0.625, 0},
      {"inherit_zero", R"({"temperature":0,"top_p":0})", "{}", 0, 0},
      {"maxima", custom, R"({"temperature":2,"top_p":1})", 2, 1},
      {"rounded_inside", custom,
       R"({"temperature":1.99999999999999999999,"top_p":0.99999999999999999999})",
       2, 1},
      {"temperature_string", custom, R"({"temperature":"0"})", 0, 0,
       "temperature"},
      {"top_p_boolean", custom, R"({"top_p":false})", 0, 0, "top_p"},
      {"temperature_negative", custom, R"({"temperature":-0.1})", 0, 0,
       "temperature"},
      {"top_p_negative", custom, R"({"top_p":-0.1})", 0, 0, "top_p"},
      {"temperature_above", custom, R"({"temperature":2.1})", 0, 0,
       "temperature"},
      {"top_p_above", custom, R"({"top_p":1.1})", 0, 0, "top_p"},
      {"temperature_rounded_outside", custom,
       R"({"temperature":2.00000000000000000001})", 0, 0, "temperature"},
      {"top_p_rounded_outside", custom, R"({"top_p":1.00000000000000000001})",
       0, 0, "top_p"},
  };
  const auto seed = Parse(R"({"messages":[{"role":"user","content":"test"}]})");
  for (const bool combined : {false, true}) {
    for (const auto& row : cases) {
      Fixture f;
      ObjectStore objects(f.options);
      std::atomic<int> calls{0};
      std::atomic<double> temperature{-1}, top_p{-1};
      ResponsesJobs jobs(objects, {}, [&](auto& job) {
        const auto& sampling = job.run->Generation().chat.sampling;
        temperature = sampling.temperature;
        top_p = sampling.top_p;
        ++calls;
        Complete(job);
      });
      auto defaults = Parse(row.assistant);
      Set(&defaults, "model", String("cpu"));
      const auto assistant = HandleAssistantRegistry(
          objects, "POST", "/v1/assistants", OutputJson(defaults), Config(),
          Access(), false);
      Q4T_CHECK(Ok(assistant));
      auto request = Parse(row.request);
      Set(&request, "assistant_id", *assistant.value.Find("id"));
      std::string path = "/v1/threads/runs";
      if (combined) {
        Set(&request, "thread", seed);
      } else {
        const auto thread = HandleAssistantThreads(
            objects, "POST", "/v1/threads", OutputJson(seed), Access(), false);
        Q4T_CHECK(Ok(thread));
        path = "/v1/threads/" + thread.value.GetString("id") + "/runs";
      }
      const auto [status, result] =
          AssistantRunHttp(f, objects, jobs, "POST", path, OutputJson(request));
      auto observation =
          Object({{"case", String(row.name)},
                  {"entry", String(combined ? "combined" : "existing")},
                  {"path", String(path)},
                  {"assistant", defaults},
                  {"request", request},
                  {"status", Number(status)},
                  {"result", result}});
      if (row.invalid) {
        Q4T_CHECK(status == 400);
        const auto* error = result.Find("error");
        Q4T_CHECK(error && error->GetString("param") == row.invalid);
        ObjectRequest threads;
        threads.operation = ObjectOperation::kList;
        threads.kind = ObjectKind::kThread;
        threads.scope = Access().scope;
        auto page = objects.Execute(threads, Access().deadline);
        Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() ==
                                  (combined ? 0u : 1u));
        if (!combined) {
          const auto listed = AssistantRunHttp(f, objects, jobs, "GET", path);
          Q4T_CHECK(listed.status == 200 &&
                    listed.body.GetArray("data")->array.empty());
        }
        Q4T_CHECK(calls == 0 && jobs.Health().owned == 0);
      } else {
        Q4T_CHECK(status == 200);
        Q4T_CHECK(result.GetString("status") == "queued");
        Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
        Q4T_CHECK(calls == 1 && temperature == row.temperature &&
                  top_p == row.top_p);
        const auto target = "/v1/threads/" + result.GetString("thread_id") +
                            "/runs/" + result.GetString("id");
        const auto [read_status, finished] =
            AssistantRunHttp(f, objects, jobs, "GET", target);
        Q4T_CHECK(read_status == 200 &&
                  finished.GetString("status") == "completed");
        for (const auto& [key, expected] :
             {std::pair{"temperature", row.temperature},
              {"top_p", row.top_p}}) {
          Q4T_CHECK(result.GetNumber(key, -1) == expected &&
                    finished.GetNumber(key, -1) == expected);
          const auto* explicit_value = request.Find(key);
          if (explicit_value && explicit_value->IsNumber()) {
            Q4T_CHECK(OutputJson(*finished.Find(key)) ==
                      OutputJson(*explicit_value));
          }
        }
        Set(&observation, "read", finished);
        Set(&observation, "worker_temperature",
            Parse(std::format("{}", temperature.load())));
        Set(&observation, "worker_top_p",
            Parse(std::format("{}", top_p.load())));
      }
      Set(&observation, "calls", Number(calls.load()));
      RecordRunObservation("run-sampling.jsonl", observation);
    }
  }
  return true;
}

Q4T_TEST(assistant_sampling_rejects_out_of_range_defaults_before_saving) {
  Fixture f;
  ObjectStore objects(f.options);
  const std::string collection = "/v1/assistants";
  const auto call = [&](const char* method, const std::string& path,
                        const std::string& body) {
    return HandleAssistantRegistry(objects, method, path, body, Config(),
                                   Access(), false);
  };
  auto good = call("POST", collection, R"({"model":"cpu","top_p":0.25})");
  Q4T_CHECK(Ok(good));
  const auto path = collection + "/" + good.value.GetString("id");
  bool all_rejected = true;
  for (const auto& [key, decimal] :
       {std::pair{"temperature", "2.00000000000000000001"},
        {"top_p", "1.00000000000000000001"}}) {
    auto input = Parse("{}");
    Set(&input, key, Parse(decimal));
    const auto update = call("POST", path, OutputJson(input));
    Set(&input, "model", object_detail::String("cpu"));
    const auto create = call("POST", collection, OutputJson(input));
    RecordRunObservation(
        "assistant-writes.jsonl",
        object_detail::Object(
            {{"field", object_detail::String(key)},
             {"request", input},
             {"create_status", object_detail::Number(create.http_status)},
             {"create", create.value},
             {"update_status", object_detail::Number(update.http_status)},
             {"update", update.value}}));
    if (update.http_status != 400 || create.http_status != 400)
      std::fprintf(stderr, "%s update %d, create %d\n", key, update.http_status,
                   create.http_status);
    all_rejected &= update.http_status == 400 && create.http_status == 400 &&
                    update.value.GetString("param") == key &&
                    create.value.GetString("param") == key;
  }
  Q4T_CHECK(all_rejected);
  auto saved = call("GET", path, "");
  auto list = call("GET", collection, "");
  Q4T_CHECK(Ok(saved) && OutputJson(saved.value) == OutputJson(good.value));
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 1);
  return true;
}

Q4T_TEST(assistant_old_sampling_default_allows_override_and_in_place_repair) {
  constexpr auto outside = "1.00000000000000000001";
  Fixture f;
  std::string id;
  {
    ObjectStore store(f.options);
    auto created = HandleAssistantRegistry(store, "POST", "/v1/assistants",
                                           R"({"model":"cpu"})", Config(),
                                           Access(), false);
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    ObjectRequest old;
    old.kind = ObjectKind::kAssistant;
    old.scope = Access().scope;
    old.id = id;
    auto record = store.Execute(old, Access().deadline);
    Q4T_CHECK(Ok(record));
    old.operation = ObjectOperation::kPut;
    old.data = *record.value.Find("data");
    old.expected_revision = record.value.GetInt("revision");
    old.expires_at = record.value.GetInt("expires_at");
    Set(Field(&old.data, "assistant"), "top_p", Parse(outside));
    Q4T_CHECK(Ok(store.Execute(old, Access().deadline)));
  }
  ObjectStore reopened(f.options);
  std::atomic<double> observed{-1};
  std::atomic<int> calls{0};
  ResponsesJobs jobs(reopened, {}, [&](auto& job) {
    observed = job.run->Generation().chat.sampling.top_p;
    ++calls;
    Complete(job);
  });
  const auto path = "/v1/assistants/" + id;
  const auto get = HandleAssistantRegistry(reopened, "GET", path, "", Config(),
                                           Access(), false);
  Q4T_CHECK(Ok(get) && OutputJson(*get.value.Find("top_p")) == outside);
  auto request =
      Parse(R"({"thread":{"messages":[{"role":"user","content":"test"}]}})");
  Set(&request, "assistant_id", object_detail::String(id));
  const auto run = [&](const Json& input) {
    return AssistantRunHttp(f, reopened, jobs, "POST", "/v1/threads/runs",
                            OutputJson(input));
  };
  const auto rejected = run(request);
  Q4T_CHECK(rejected.status == 400 && rejected.body.Find("error") &&
            rejected.body.Find("error")->GetString("param") == "top_p" &&
            calls == 0);
  auto override = request;
  Set(&override, "top_p", Parse("0"));
  Q4T_CHECK(run(override).status == 200);
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }) && calls == 1 &&
            observed == 0);
  const auto repaired = HandleAssistantRegistry(
      reopened, "POST", path, R"({"top_p":0.75})", Config(), Access(), false);
  Q4T_CHECK(Ok(repaired) && repaired.value.GetString("id") == id);
  Q4T_CHECK(run(request).status == 200);
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }) && calls == 2 &&
            observed == 0.75);
  return true;
}

Q4T_TEST(assistant_tool_output_keeps_run_sampling_after_an_assistant_edit) {
  Fixture f;
  ObjectStore store(f.options);
  const auto created = HandleAssistantRegistry(
      store, "POST", "/v1/assistants",
      R"({"model":"cpu","temperature":0,"top_p":0.75,"tools":[{"type":"function","function":{"name":"project_record","parameters":{"type":"object","properties":{}}}}]})",
      Config(), Access(), false);
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  std::atomic<int> legs{0};
  std::atomic<bool> sampling_matches{true};
  ResponsesJobs jobs(store, {}, [&](auto& job) {
    const auto& sampling = job.run->Generation().chat.sampling;
    if (sampling.temperature != 0 || sampling.top_p != 0.75)
      sampling_matches = false;
    if (++legs == 1) {
      ResponseDelta call;
      call.kind = ResponseDelta::Kind::kTool;
      call.call = {0, "call_sampling", "project_record", "{}"};
      std::string wire;
      if (!job.run->Append(call, {}, &wire) ||
          !job.run->Finish(false, 1, {5, 0, 2, 0}, std::time(nullptr), &wire)
               .ok())
        throw std::runtime_error("Run fixture tool call");
    } else {
      Complete(job);
    }
  });
  auto request =
      Parse(R"({"thread":{"messages":[{"role":"user","content":"test"}]}})");
  Set(&request, "assistant_id", object_detail::String(id));
  const auto queued = AssistantRunHttp(f, store, jobs, "POST", "/v1/threads/runs",
                                 OutputJson(request));
  Q4T_CHECK(queued.status == 200 &&
            Wait([&] { return jobs.Health().owned == 0; }));
  const auto path = "/v1/threads/" + queued.body.GetString("thread_id") +
                    "/runs/" + queued.body.GetString("id");
  const auto required = AssistantRunHttp(f, store, jobs, "GET", path);
  Q4T_CHECK(required.status == 200 &&
            required.body.GetString("status") == "requires_action");
  const auto changed = HandleAssistantRegistry(
      store, "POST", "/v1/assistants/" + id, R"({"temperature":2,"top_p":0})",
      Config(), Access(), false);
  Q4T_CHECK(Ok(changed) && changed.value.GetNumber("temperature", -1) == 2 &&
            changed.value.GetNumber("top_p", -1) == 0);
  const auto resumed = AssistantRunHttp(
      f, store, jobs, "POST", path + "/submit_tool_outputs",
      R"({"tool_outputs":[{"tool_call_id":"call_sampling","output":"772"}]})");
  Q4T_CHECK(resumed.status == 200 &&
            Wait([&] { return jobs.Health().owned == 0; }));
  const auto final = AssistantRunHttp(f, store, jobs, "GET", path);
  Q4T_CHECK(final.status == 200 &&
            final.body.GetString("status") == "completed");
  for (const auto* row :
       {&queued.body, &required.body, &resumed.body, &final.body}) {
    Q4T_CHECK(row->GetString("id") == queued.body.GetString("id") &&
              row->GetNumber("temperature", -1) == 0 &&
              row->GetNumber("top_p", -1) == 0.75);
  }
  Q4T_CHECK(legs == 2 && sampling_matches);
  RecordRunObservation("tool-sampling.jsonl",
                    object_detail::Object({{"queued", queued.body},
                                           {"action", required.body},
                                           {"assistant_edit", changed.value},
                                           {"submitted", resumed.body},
                                           {"read", final.body}}));
  return true;
}

Q4T_TEST(
    responses_jobs_http_creation_transfers_owner_and_cancel_is_idempotent) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> entered{false};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    entered = true;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto created = Exchange([&](int fd) {
    ClientLease permit;
    const auto client = f.Identity();
    if (!permit.Acquire(f.clients, client, ClientLane::kData))
      throw std::runtime_error("HTTP create admission");
    detail::HttpResponseContext::Current(fd)->SetClient(client, &permit);
    ServeBackgroundResponse(
        fd, objects, jobs,
        Parse(
            R"({"input":"actual CPU fixture","background":true,"store":false,"reasoning":{"effort":"none"}})"),
        Config(), Access());
  });
  Q4T_CHECK(created.starts_with("HTTP/1.1 200"));
  const auto response = Parse(created.substr(created.find("\r\n\r\n") + 4));
  const auto id = response.GetString("id");
  Q4T_CHECK(response.GetString("status") == "queued" && !id.empty());
  Q4T_CHECK(!response.GetBool("store", true));
  Q4T_CHECK(Wait([&] { return entered.load(); }));
  Q4T_CHECK(f.clients.Usage(0).data_active == 1);
  const auto other = Exchange([&](int fd) {
    ServeResponsesState(fd, objects, "POST", "/v1/responses/" + id + "/cancel",
                        "", Access("beta"), &jobs);
  });
  Q4T_CHECK(other.starts_with("HTTP/1.1 404"));
  for (int i = 0; i < 2; ++i) {
    const auto cancelled = Exchange([&](int fd) {
      ServeResponsesState(fd, objects, "POST",
                          "/v1/responses/" + id + "/cancel", "", Access(),
                          &jobs);
    });
    Q4T_CHECK(cancelled.starts_with("HTTP/1.1 200"));
    const auto value = Parse(cancelled.substr(cancelled.find("\r\n\r\n") + 4));
    Q4T_CHECK(value.GetString("status") == "cancelled");
    Q4T_CHECK(value.Find("error")->IsNull());
  }
  Q4T_CHECK(Wait([&] { return f.clients.Usage(0).data_active == 0; }));
  return true;
}

Q4T_TEST(
    responses_jobs_http_stream_disconnect_retains_job_and_original_replay) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> entered{false};
  std::string id;
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "actual partial generation";
    std::string wire;
    if (!job.run->Append(delta, "null", &wire) || !job.run->Checkpoint().ok())
      throw std::runtime_error("partial generation fixture");
    id = job.run->Id();
    entered.store(true, std::memory_order_release);
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto stream = Exchange(
      [&](int fd) {
        ClientLease permit;
        const auto client = f.Identity();
        if (!permit.Acquire(f.clients, client, ClientLane::kData))
          throw std::runtime_error("stream admission");
        detail::HttpResponseContext::Current(fd)->SetClient(client, &permit);
        auto access = Access();
        access.cancelled = [fd] {
          pollfd peer{fd, POLLRDHUP, 0};
          return poll(&peer, 1, 0) > 0 &&
                 (peer.revents & (POLLRDHUP | POLLERR | POLLHUP));
        };
        ServeBackgroundResponse(
            fd, objects, jobs,
            Parse(
                R"({"input":"question","background":true,"stream":true,"stream_options":{"include_obfuscation":false},"reasoning":{"effort":"none"}})"),
            Config(), access);
      },
      [](std::string_view wire) {
        return wire.find("actual partial generation") != wire.npos;
      });
  // The subscriber closes its socket; generation still owns its permit.
  Q4T_CHECK(entered.load(std::memory_order_acquire));
  Q4T_CHECK(stream.starts_with("HTTP/1.1 200"));
  Q4T_CHECK(stream.find("event: response.created") != stream.npos);
  Q4T_CHECK(stream.find("actual partial generation") != stream.npos);
  Q4T_CHECK(jobs.Health().owned == 1 && f.clients.Usage(0).data_active == 1);
  Q4T_CHECK(Ok(jobs.Cancel(id, Access())));
  const auto resumed = Exchange([&](int fd) {
    ServeResponsesState(
        fd, objects, "GET",
        "/v1/responses/" + id +
            "?stream=true&starting_after=1&include_obfuscation=false",
        "", Access(), &jobs);
  });
  Q4T_CHECK(resumed.starts_with("HTTP/1.1 200"));
  Q4T_CHECK(resumed.find("response.created") == resumed.npos);
  Q4T_CHECK(resumed.find("actual partial generation") != resumed.npos);
  Q4T_CHECK(resumed.find("response.completed") == resumed.npos);
  Q4T_CHECK(resumed.find("response.cancelled") == resumed.npos);
  Q4T_CHECK(resumed.find("[DONE]") == resumed.npos);
  return true;
}

Q4T_TEST(responses_jobs_permit_transfer_keeps_charge_and_rejects_failed_lease) {
  Fixture f;
  {
    ClientLease owner;
    {
      ClientLease request;
      Q4T_CHECK(request.Acquire(f.clients, f.Identity(), ClientLane::kData));
      Q4T_CHECK(request.TransferTo(owner));
      ClientLease duplicate;
      Q4T_CHECK(!request.TransferTo(duplicate));
      Q4T_CHECK(!request.Acquire(f.clients, f.Identity(), ClientLane::kData));
    }
    Q4T_CHECK(f.clients.Usage(0).data_active == 1);
  }
  Q4T_CHECK(f.clients.Usage(0).data_active == 0);
  ClientLease failed, destination;
  Q4T_CHECK(!failed.Acquire(f.clients, ClientIdentity(), ClientLane::kData));
  Q4T_CHECK(!failed.TransferTo(destination));
  return true;
}

Q4T_TEST(responses_recovery_owner_requires_actual_process_exit_or_reuse) {
  auto owner = CurrentResponseOwner();
  Q4T_CHECK(ResponseOwnerStatus(owner) == ResponseOwnerState::kAlive);
  auto changed = owner;
  Set(&changed, "start_ticks",
      Parse(std::to_string(owner.GetInt("start_ticks") + 1)));
  Q4T_CHECK(ResponseOwnerStatus(changed) == ResponseOwnerState::kGone);
  changed = owner;
  Set(&changed, "pid_namespace",
      Parse(std::to_string(owner.GetInt("pid_namespace") + 1)));
  Q4T_CHECK(ResponseOwnerStatus(changed) == ResponseOwnerState::kUnknown);
  Q4T_CHECK(ResponseOwnerStatus(Json()) == ResponseOwnerState::kUnknown);
  int pipefd[2];
  Q4T_CHECK(pipe(pipefd) == 0);
  const pid_t child = fork();
  if (child == 0) {
    close(pipefd[1]);
    char byte;
    const auto ignored = read(pipefd[0], &byte, 1);
    (void)ignored;
    _exit(0);
  }
  close(pipefd[0]);
  ScopeExit cleanup([&] {
    close(pipefd[1]);
    if (child > 0) {
      int status;
      while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
      }
    }
  });
  Q4T_CHECK(child > 0);
  q4t::service::ProcessRecord record;
  Q4T_CHECK(q4t::service::ReadProcess(child, &record));
  Set(&owner, "pid", Parse(std::to_string(child)));
  Set(&owner, "start_ticks",
      Parse(std::to_string(record.identity.start_ticks)));
  Q4T_CHECK(ResponseOwnerStatus(owner) == ResponseOwnerState::kAlive);
  Q4T_CHECK(write(pipefd[1], "x", 1) == 1);
  Q4T_CHECK(Wait(
      [&] { return ResponseOwnerStatus(owner) == ResponseOwnerState::kGone; }));
  return true;
}

Q4T_TEST(responses_recovery_scan_redacts_payload_and_survives_cursor_deletion) {
  Fixture f;
  ObjectStore objects(f.options);
  for (int i = 0; i < 10; ++i) Interrupted(objects);
  auto page = objects.ScanResponses("", Clock::now() + 5s);
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  Q4T_CHECK(page.value.GetArray("data")->array.size() == 8);
  const auto wire = OutputJson(page.value);
  Q4T_CHECK(wire.find("private original input") == wire.npos);
  for (const auto& row : page.value.GetArray("data")->array)
    Q4T_CHECK(row.GetString("scope") == "client:alpha" && !row.Has("request") &&
              !row.Has("output"));
  const auto cursor = page.value.GetString("cursor");
  ObjectRequest erase;
  erase.operation = ObjectOperation::kErase;
  erase.scope = "client:alpha";
  erase.id = page.value.GetArray("data")->array.back().GetString("id");
  Q4T_CHECK(Ok(objects.Execute(erase, Clock::now() + 5s)));
  page = objects.ScanResponses(cursor, Clock::now() + 5s);
  Q4T_CHECK(Ok(page) && !page.value.GetBool("has_more"));
  Q4T_CHECK(page.value.GetArray("data")->array.size() == 2);
  Q4T_CHECK(
      objects.ScanResponses("../../foreign", Clock::now() + 5s).http_status ==
      400);
  return true;
}

Q4T_TEST(
    responses_recovery_resumes_queued_identity_and_fails_started_without_replay) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto queued = Interrupted(objects);
  const auto started = Interrupted(objects, true);
  const auto deadline = Raw(objects, queued)
                            .value.Find("data")
                            ->Find("continuation")
                            ->GetInt("execution_deadline_at");
  std::atomic<int> executions{0};
  std::string executed;
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    executed = job.run->Id();
    ++executions;
    Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 1 && jobs.Health().interrupted == 1 &&
           jobs.Health().owned == 0;
  }));
  Q4T_CHECK(executions == 1 && executed == queued);
  const auto complete = Raw(objects, queued);
  Q4T_CHECK(Ok(complete));
  const auto* data = complete.value.Find("data");
  Q4T_CHECK(data->Find("response")->GetString("status") == "completed");
  Q4T_CHECK(data->Find("response")->GetInt("max_output_tokens") ==
            kRecoveryOutputTokens);
  Q4T_CHECK(data->Find("continuation")->GetInt("execution_deadline_at") ==
            deadline);
  Q4T_CHECK(OutputJson(*data->Find("history")).find("private original input") !=
            std::string::npos);
  const auto failure = ResponsesState(objects).Retrieve(started, Access());
  Q4T_CHECK(Ok(failure) && failure.value.GetString("status") == "failed");
  Q4T_CHECK(failure.value.Find("error")->GetString("code") ==
            "background_execution_interrupted");
  Q4T_CHECK(OutputJson(failure.value).find("original partial output") !=
            std::string::npos);
  Q4T_CHECK(f.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(
    responses_recovery_preserves_live_and_unknown_owners_without_blocking_jobs) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto live = Interrupted(objects, true, "client:alpha", false);
  const auto unknown = Interrupted(objects, false, "client:alpha", false);
  EditRecord(objects, unknown, "client:alpha", [](Json& data) {
    Set(Field(&data, "continuation"), "owner", Json());
  });
  std::atomic<int> executed{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ++executed;
    Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().recovery_scanned; }));
  Q4T_CHECK(jobs.Health().recovery_pending == 2 && executed == 0);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(live, Access())
                .value.GetString("status") == "in_progress");
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(unknown, Access())
                .value.GetString("status") == "queued");
  const auto accepted = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(accepted));
  Q4T_CHECK(Wait([&] { return executed == 1 && jobs.Health().owned == 0; }));
  Q4T_CHECK(jobs.Health().recovered == 0 && jobs.Health().interrupted == 0);
  return true;
}

Q4T_TEST(responses_recovery_revoked_expired_and_spoofed_scope_never_execute) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto revoked = Interrupted(objects, false, "client:removed");
  const auto expired = Interrupted(objects, false, "client:alpha", true, true);
  // A scope in user metadata cannot grant another client's authority. Even
  // damaged internal continuation is checked against the durable owner hash.
  EditRecord(objects, revoked, "client:removed", [](Json& data) {
    Set(Field(&data, "continuation"), "scope", Parse("\"client:alpha\""));
  });
  const auto revoked_valid = Interrupted(objects, false, "client:removed");
  // This writer originally admitted 128. Recovery now allows only 64.
  const auto tightened =
      Interrupted(objects, false, "client:alpha", true, false, false, 128);
  std::atomic<int> executed{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++executed; });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().recovery_scanned; }));
  Q4T_CHECK(executed == 0 && jobs.Health().interrupted == 3 &&
            jobs.Health().recovery_pending == 1);
  const auto rejected = ResponsesState(objects).Retrieve(tightened, Access());
  Q4T_CHECK(Ok(rejected) && rejected.value.GetString("status") == "failed" &&
            rejected.value.Find("error")->GetString("code") ==
                "background_restore_rejected");
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(revoked_valid, Access("removed"))
                .value.Find("error")
                ->GetString("code") == "background_client_revoked");
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(expired, Access())
                .value.Find("error")
                ->GetString("code") == "deadline_exceeded");
  Q4T_CHECK(ResponsesState(objects).Retrieve(revoked, Access()).http_status ==
            404);
  return true;
}

Q4T_TEST(responses_recovery_capacity_defers_then_resumes_without_new_deadline) {
  Fixture f;
  ObjectStore objects(f.options);
  Interrupted(objects);
  Interrupted(objects);
  ResponsesJobsOptions options;
  options.max_jobs = 1;
  options.max_client_jobs = 1;
  std::atomic<int> executed{0};
  std::atomic<bool> release{false};
  ResponsesJobs jobs(objects, options, [&](auto& job) {
    ++executed;
    while (!release && !job.control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (!job.control->Cancelled()) Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    const auto health = jobs.Health();
    return health.recovery_scanned && executed == 1 && health.owned == 1 &&
           health.recovery_pending == 1;
  }));
  release = true;
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 2 && jobs.Health().owned == 0;
  }));
  Q4T_CHECK(executed == 2 && f.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(
    responses_recovery_storage_failure_retries_without_starting_execution) {
  Fixture f;
  auto previous_store = std::make_unique<ObjectStore>(f.options);
  const auto id = Interrupted(*previous_store);
  previous_store.reset();
  // Model controllers are intentionally unique per process. Inject the real
  // directory flock conflict rather than constructing a forbidden controller.
  const int lock_fd = open((f.options.directory + "/.q4t-lock").c_str(),
                           O_RDWR | O_CLOEXEC | O_NOFOLLOW);
  ScopeExit close_lock([&] {
    if (lock_fd >= 0) close(lock_fd);
  });
  Q4T_CHECK(lock_fd >= 0 && flock(lock_fd, LOCK_EX | LOCK_NB) == 0);
  ObjectStore objects(f.options);
  std::atomic<int> executed{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ++executed;
    Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().recovery_errors > 0; }));
  Q4T_CHECK(executed == 0 && !jobs.Health().failed);
  close_lock.Run();  // Release only this fixture's injected file lock.
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 1 && jobs.Health().owned == 0;
  }));
  Q4T_CHECK(executed == 1);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(id, Access())
                .value.GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_jobs_detached_context_observes_errors_without_transport) {
  detail::HttpResponseContext http(detail::HttpResponseContext::Detached{});
  int errors = 0;
  http.SetErrorObserver(
      [](void* owner, int status, std::string_view, std::string_view) noexcept {
        if (status == 503) ++*static_cast<int*>(owner);
      },
      &errors);
  auto control =
      std::make_shared<RequestControl>("req-job", "", Clock::now() + 1s);
  Q4T_CHECK(detail::BeginStreamingResponse(-1, http.State()));
  http.StartHeartbeats(control);
  Q4T_CHECK(detail::WriteAll(-1, "no socket data"));
  detail::SendError(-1, 503, "actual dependency failure", {},
                    "dependency_failed");
  Q4T_CHECK(errors == 1);
  Q4T_CHECK(http.WriteFailure().reason == HttpWriteFailure::kNone);
  Q4T_CHECK(!control->Cancelled());
  return true;
}

Q4T_TEST(
    responses_jobs_acceptance_outlives_request_and_releases_after_completion) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> entered{false}, proceed{false};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    entered = true;
    while (!proceed && !job.control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (!job.control->Cancelled()) Complete(job);
  });
  const auto accepted = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(accepted) && accepted.value.GetString("status") == "queued");
  Q4T_CHECK(Wait([&] { return entered.load(); }));
  Q4T_CHECK(f.clients.Usage(0).data_active == 1);
  proceed = true;
  Q4T_CHECK(Wait([&] {
    return jobs.Health().owned == 0 && f.clients.Usage(0).data_active == 0;
  }));
  const auto actual = ResponsesState(objects).Retrieve(
      accepted.value.GetString("id"), Access());
  Q4T_CHECK(Ok(actual) && actual.value.GetString("status") == "completed");
  return true;
}

Q4T_TEST(
    responses_jobs_queued_cancel_skips_executor_and_remains_client_scoped) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ++calls;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto first = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(first) && Wait([&] { return calls == 1; }));
  const auto second = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(second));
  const auto id = second.value.GetString("id");
  Q4T_CHECK(jobs.Cancel(id, Access("beta")).http_status == 404);
  const auto cancelled = jobs.Cancel(id, Access());
  Q4T_CHECK(Ok(cancelled) &&
            cancelled.value.GetString("status") == "cancelled");
  Q4T_CHECK(calls == 1 && f.clients.Usage(0).data_active == 1);
  Q4T_CHECK(Ok(jobs.Cancel(id, Access())));
  Q4T_CHECK(Ok(jobs.Cancel(first.value.GetString("id"), Access())));
  return true;
}

Q4T_TEST(responses_jobs_cancel_checks_caller_before_signal_and_during_drain) {
  Fixture f;
  ObjectStore store(f.options);
  std::atomic<bool> started{false}, stopped{false};
  ResponsesJobs jobs(store, {}, [&](auto& job) {
    started = true;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
    stopped = true;
  });
  const auto accepted = f.Submit(jobs, store);
  Q4T_CHECK(Ok(accepted) && Wait([&] { return started.load(); }));
  const auto id = accepted.value.GetString("id");
  auto caller = Access();
  caller.deadline = Clock::now();
  Q4T_CHECK(jobs.Cancel(id, caller).code == "object_timeout");
  caller = Access();
  caller.cancelled = [] { return true; };
  Q4T_CHECK(jobs.Cancel(id, caller).code == "object_cancelled");
  Q4T_CHECK(jobs.Cancel(id, Access("beta")).http_status == 404);
  Q4T_CHECK(!stopped && jobs.Health().running == 1);
  int checks = 0;
  caller.cancelled = [&] { return ++checks > 1; };
  const auto late = jobs.Cancel(id, caller);
  Q4T_CHECK(late.code == "response_cancel_wait_ended" &&
            late.value.GetBool("suppress_automatic_retry"));
  Q4T_CHECK(Wait([&] { return stopped && !jobs.Health().owned; }));
  const auto terminal = ResponsesState(store).Retrieve(id, Access());
  Q4T_CHECK(Ok(terminal) && terminal.value.GetString("status") == "cancelled");
  return true;
}

Q4T_TEST(responses_jobs_checkpoint_cancel_rejects_stale_and_foreign_writes) {
  Fixture f;
  ObjectStore store(f.options);
  const auto id = Interrupted(store, true, "client:alpha", false);
  auto before = Raw(store, id);
  Q4T_CHECK(Ok(before));
  DeferredResponseCancel cancel;
  const auto revision = before.value.GetInt("revision");
  auto write = [&](const std::string& scope = "client:alpha") {
    return store.CancelResponseCheckpoint(scope, id, cancel, Clock::now() + 5s);
  };
  Q4T_CHECK(write().http_status == 400);
  cancel.revision = revision;
  cancel.usage = ActualUsage{2, 3, 4};
  Q4T_CHECK(write().http_status == 400);
  cancel.usage = ActualUsage{8, 4, 2, 1};
  Q4T_CHECK(write("client:beta").http_status == 404);
  --cancel.revision;
  Q4T_CHECK(write().code == "object_revision_conflict");
  Q4T_CHECK(Raw(store, id).value.GetInt("revision") == revision);
  ++cancel.revision;
  auto receipt = write();
  Q4T_CHECK(Ok(receipt) && receipt.value.object.size() == 3 &&
            receipt.value.GetString("id") == id &&
            receipt.value.GetInt("revision") == revision + 1 &&
            receipt.value.GetString("status") == "cancelled");
  Q4T_CHECK(write().code == "object_revision_conflict");
  ++cancel.revision;
  Q4T_CHECK(write().code == "response_state_invalid");
  const auto after = Raw(store, id);
  Q4T_CHECK(Ok(after) && after.value.GetInt("revision") == revision + 1);
  Q4T_CHECK(after.value.GetInt("expires_at") ==
            before.value.GetInt("expires_at"));
  const auto& response = *after.value.Find("data")->Find("response");
  Q4T_CHECK(response.GetString("status") == "cancelled" &&
            response.Find("usage")->GetInt("total_tokens") == 12 &&
            OutputJson(response).contains("original partial output"));
  const auto different = Interrupted(store, true);
  cancel.revision = Raw(store, different).value.GetInt("revision");
  const auto rejected = store.CancelResponseCheckpoint(
      Access().scope, different, cancel, Clock::now() + 5s);
  Q4T_CHECK(rejected.code == "response_owner_changed");
  Q4T_CHECK(Raw(store, different).value.GetInt("revision") == cancel.revision);
  return true;
}

Q4T_TEST(responses_jobs_checkpoint_cancel_preserves_ephemeral_poll_window) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  auto request = Parse(R"({"input":"private","background":true,"store":false,
                            "reasoning":{"effort":"none"}})");
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), std::time(nullptr),
                           true)));
  std::string out;
  Q4T_CHECK(Ok(run.Begin(&out)));
  const auto row = Raw(store, run.Id());
  Q4T_CHECK(Ok(row));
  DeferredResponseCancel cancel;
  cancel.revision = row.value.GetInt("revision");
  cancel.usage = ActualUsage{};
  const auto start = std::time(nullptr);
  Q4T_CHECK(Ok(store.CancelResponseCheckpoint(Access().scope, run.Id(), cancel,
                                              Clock::now() + 5s)));
  auto after = Raw(store, run.Id());
  Q4T_CHECK(Ok(after) && after.value.GetInt("expires_at") >= start + 600 &&
            after.value.GetInt("expires_at") <= std::time(nullptr) + 600);
  return true;
}

Q4T_TEST(responses_jobs_checkpoint_cancel_recovers_a_lost_commit_receipt) {
  Fixture f;
  std::string id;
  DeferredResponseCancel cancel;
  {
    ObjectStore first(f.options);
    id = Interrupted(first, false);
    const auto row = Raw(first, id);
    Q4T_CHECK(Ok(row));
    cancel.revision = row.value.GetInt("revision");
    cancel.usage = ActualUsage{};
  }
  ObjectWorkerEntryForTesting("--q4t-object-worker-commit-pause");
  ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
  {
    ObjectStore lost(f.options);
    Q4T_CHECK(Ok(Raw(lost, id)));
    auto result = lost.CancelResponseCheckpoint(Access().scope, id, cancel,
                                                 Clock::now() + 500ms);
    Q4T_CHECK(!result.ok() && result.commit_unknown);
  }
  reset.Run();
  ObjectStore reopened(f.options);
  const auto row = Raw(reopened, id);
  Q4T_CHECK(Ok(row) && row.value.GetInt("revision") == cancel.revision + 1);
  Q4T_CHECK(row.value.Find("data")->Find("response")->GetString("status") ==
            "cancelled");
  return true;
}

Q4T_TEST(responses_jobs_deferred_cancel_binds_revision_and_committed_prefix) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesState state(store);
  const auto id = Interrupted(store, true);
  const auto before = Raw(store, id);
  Q4T_CHECK(Ok(before));
  const auto revision = before.value.GetInt("revision");
  DeferredResponseCancel pending;
  pending.revision = revision - 1;
  auto recover = [&](StateAccess access) {
    return state.Interrupt(id, access, "unexpected", "unused", &pending);
  };
  Q4T_CHECK(recover(Access("beta")).http_status == 404);
  Q4T_CHECK(recover(Access()).code == "response_state_invalid");
  Q4T_CHECK(Raw(store, id).value.GetInt("revision") == revision);
  pending.revision = revision;
  pending.usage = ActualUsage{0, 2, 0, 3};
  Q4T_CHECK(recover(Access()).code == "response_state_invalid");
  pending.usage.reset();
  const auto cancelled = recover(Access());
  Q4T_CHECK(Ok(cancelled) && cancelled.value.GetString("status") == "cancelled");
  Q4T_CHECK(OutputJson(cancelled.value).contains("original partial output"));
  const auto after = Raw(store, id);
  Q4T_CHECK(Ok(after) && after.value.GetInt("revision") == revision + 1);
  auto events = [](const ObjectReply& row) {
    return OutputJson(*row.value.Find("data")->Find("events"));
  };
  Q4T_CHECK(events(before) == events(after));
  Q4T_CHECK(Ok(recover(Access())) &&
            Raw(store, id).value.GetInt("revision") == revision + 1);
  return true;
}

Q4T_TEST(responses_jobs_committed_success_wins_over_deferred_cancel) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesJobs jobs(store, {}, Complete);
  const auto accepted = f.Submit(jobs, store);
  Q4T_CHECK(Ok(accepted) && Wait([&] { return !jobs.Health().owned; }));
  const auto id = accepted.value.GetString("id");
  auto before = Raw(store, id);
  Q4T_CHECK(Ok(before));
  DeferredResponseCancel stale;
  stale.revision = before.value.GetInt("revision") - 1;
  const auto result = ResponsesState(store).Interrupt(
      id, Access(), "unexpected", "unused", &stale);
  Q4T_CHECK(Ok(result) && result.value.GetString("status") == "completed" &&
            OutputJson(result.value).contains("actual worker output"));
  Q4T_CHECK(Raw(store, id).value.GetInt("revision") ==
            before.value.GetInt("revision"));
  return true;
}

Q4T_TEST(responses_jobs_cancel_wins_against_late_success_commit) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> ready{false}, success_rejected{false};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    ready = true;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
    std::string wire;
    const auto result =
        job.run->Finish(false, 0, {5, 0, 0, 0}, std::time(nullptr), &wire);
    success_rejected = result.code == "response_cancelled" && wire.empty();
  });
  const auto accepted = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(accepted) && Wait([&] { return ready.load(); }));
  const auto result = jobs.Cancel(accepted.value.GetString("id"), Access());
  Q4T_CHECK(Ok(result) && success_rejected &&
            result.value.GetString("status") == "cancelled");
  return true;
}

Q4T_TEST(responses_jobs_count_client_and_input_limits_are_real_admission) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions limits;
  limits.max_jobs = 3;
  limits.max_client_jobs = 2;
  ResponsesJobs jobs(objects, limits, [](auto& job) {
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  Q4T_CHECK(Ok(f.Submit(jobs, objects)) && Ok(f.Submit(jobs, objects)));
  Q4T_CHECK(f.Submit(jobs, objects).code == "background_capacity_exhausted");
  Q4T_CHECK(Ok(f.Submit(jobs, objects, "beta")));
  Q4T_CHECK(f.Submit(jobs, objects, "beta").code ==
            "background_capacity_exhausted");
  Q4T_CHECK(jobs.Health().owned == 3);
  jobs.RequestStop();
  jobs.Join();
  Q4T_CHECK(jobs.Health().owned == 0);
  limits.max_input_bytes = 1;
  ResponsesJobs small(objects, limits, Complete);
  Q4T_CHECK(f.Submit(small, objects).code == "background_capacity_exhausted");
  Q4T_CHECK(small.Health().owned == 0 && f.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(responses_jobs_recovered_chatkit_tree_counts_without_thread_write) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto id = Interrupted(objects);
  const auto access = Access();
  EditRecord(objects, id, access.scope, [](Json& row) {
    Set(&row, "chatkit_thread_id", object_detail::String("cthr_recovered"));
  });
  ResponsesExecution empty(objects);
  Q4T_CHECK(Ok(empty.RestoreQueued(id, Config(), access)));
  size_t base = 0;
  const auto bytes = empty.RetainedInputBytes(&base);

  // The queue can retain a prior child history without a new thread write.
  auto tree = Parse(R"([{"messages":[]}])");
  Field(&tree.array.front(), "messages")
      ->array.push_back(object_detail::String(std::string(65536, 'x')));
  EditRecord(objects, id, access.scope,
             [&](Json& row) { Set(&row, "agent_tree", tree); });
  ResponsesExecution resumed(objects);
  Q4T_CHECK(Ok(resumed.RestoreQueued(id, Config(), access)));
  size_t reserved = 0;
  Q4T_CHECK(resumed.RetainedInputBytes(&reserved) ==
            bytes + OutputJson(tree).size());
  Q4T_CHECK(reserved >= base + OutputJson(tree).size());
  return true;
}

Q4T_TEST(responses_jobs_retained_json_counts_escapes_and_spare_capacity) {
  std::string special = "中文\"\\/";
  for (char c = 0; c < 32; ++c) special.push_back(c);
  auto value = Parse(R"({"list":[null,false,true,{},[],1.250e+07,-1.25]})");
  Set(&value, special, object_detail::String(special));
  auto& list = Field(&value, "list")->array;
  list.back().str.clear();  // Generated number without a source spelling.
  const auto before = responses_detail::MeasureInputJson(value);
  Q4T_CHECK(before.encoded == OutputJson(value).size());
  list.reserve(4096);
  value.object.back().first.reserve(2048);
  value.object.back().second.str.reserve(8192);
  const auto spare = responses_detail::MeasureInputJson(value);
  Q4T_CHECK(spare.encoded == before.encoded &&
            spare.capacity >= before.capacity + 4000 * sizeof(Json) + 10000);
  list.resize(4096, Parse("0"));
  const auto full = responses_detail::MeasureInputJson(value);
  Q4T_CHECK(full.encoded == OutputJson(value).size() &&
            full.capacity >= 4096 * sizeof(Json));
  return true;
}

std::atomic<uint64_t> background_room;
bool HasJobMemory(uint64_t need) {
  return need <= OptionalMemoryBudget::kMargin + background_room.load();
}

Q4T_TEST(responses_jobs_shared_budget_rejects_then_releases_both_owners) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  options.max_jobs = 2;
  options.max_client_jobs = 1;
  background_room = 8ULL << 20;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, options, [&](auto& job) {
    ++calls;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto first = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(first) && Wait([&] { return calls == 1; }));
  const auto held = budget->Used();
  Q4T_CHECK(held == jobs.Health().input_reserved_bytes &&
            held > jobs.Health().input_bytes);
  background_room = held;
  const auto denied = f.Submit(jobs, objects, "beta");
  Q4T_CHECK(denied.http_status == 503 &&
            denied.code == "background_input_memory_exhausted" &&
            jobs.Health().owned == 1 && budget->Used() == held &&
            f.clients.Usage(1).data_active == 0);
  background_room = 8ULL << 20;
  const auto next = f.Submit(jobs, objects, "beta");
  Q4T_CHECK(Ok(next) && jobs.Health().queued == 1 && budget->Used() > held &&
            jobs.Health().input_reserved_bytes == budget->Used());
  background_room = 0;
  Q4T_CHECK(f.Submit(jobs, objects, "gamma").http_status == 429 &&
            jobs.Health().input_memory_rejections == 1);
  Q4T_CHECK(Ok(jobs.Cancel(next.value.GetString("id"), Access("beta"))));
  Q4T_CHECK(Wait([&] { return budget->Used() == held; }) &&
            f.clients.Usage(1).data_active == 0 && calls == 1);
  Q4T_CHECK(Ok(jobs.Cancel(first.value.GetString("id"), Access())));
  Q4T_CHECK(Wait([&] { return !jobs.Health().owned && !budget->Used(); }) &&
            !jobs.Health().input_reserved_bytes &&
            !f.clients.Usage(0).data_active);
  return true;
}

Q4T_TEST(responses_jobs_failed_transfer_rolls_back_shared_reservation) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  background_room = 8ULL << 20;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  ResponsesJobs jobs(objects, options, Complete);
  auto run = std::make_unique<ResponsesExecution>(objects);
  Q4T_CHECK(Ok(run->Prepare(Parse(R"({"input":"q","background":true})"),
                            Config(), Access(), std::time(nullptr), true)));
  bool held = false;
  const auto result =
      jobs.Submit(std::move(run), f.Identity(), [&](ClientLease&) {
        held = budget->Used() > 0;
        return false;
      });
  Q4T_CHECK(held && result.code == "background_admission_lost" &&
            !jobs.Health().owned && !budget->Used());
  return true;
}

Q4T_TEST(responses_recovery_shared_pressure_preserves_record_and_deadline) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto id = Interrupted(objects);
  const auto original = Raw(objects, id);
  Q4T_CHECK(Ok(original));
  const auto deadline = original.value.Find("data")
                            ->Find("continuation")
                            ->GetInt("execution_deadline_at");
  ResponsesJobsOptions options;
  background_room = 0;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  std::atomic<int> calls{0};
  std::atomic<bool> restored{false};
  ResponsesJobs jobs(objects, options, [&](auto& job) {
    ++calls;
    restored = job.run->Id() == id && budget->Used() > 0 &&
               job.run->ExecutionDeadlineAt() == deadline;
    Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    const auto health = jobs.Health();
    return health.recovery_scanned && health.recovery_pending == 1 &&
           health.input_memory_rejections > 0;
  }));
  const auto still = Raw(objects, id);
  Q4T_CHECK(Ok(still) && calls == 0 && !budget->Used() &&
            still.value.GetInt("revision") ==
                original.value.GetInt("revision") &&
            OutputJson(*still.value.Find("data")) ==
                OutputJson(*original.value.Find("data")));
  background_room = 8ULL << 20;
  Q4T_CHECK(Wait([&] {
    const auto health = jobs.Health();
    return health.recovered == 1 && !health.owned && !health.recovery_pending &&
           !budget->Used();
  }));
  const auto done = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(calls == 1 && restored && Ok(done) &&
            done.value.GetString("status") == "completed" &&
            !f.clients.Usage(0).data_active);
  return true;
}

Q4T_TEST(responses_jobs_recheck_queue_after_shared_memory_observation) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  options.max_jobs = 1;
  options.max_client_jobs = 1;
  static std::atomic<bool> observing, resume;
  observing = false;
  resume = false;
  auto budget = std::make_shared<OptionalMemoryBudget>(+[](uint64_t) {
    if (!observing.exchange(true)) return Wait([] { return resume.load(); });
    return true;
  });
  options.input_memory = budget;
  ResponsesJobs jobs(objects, options, [](auto& job) {
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  ObjectReply delayed;
  std::jthread first([&] { delayed = f.Submit(jobs, objects); });
  Q4T_CHECK(Wait([] { return observing.load(); }));
  const auto winner = f.Submit(jobs, objects, "beta");
  resume = true;
  first.join();
  Q4T_CHECK(Ok(winner) && delayed.http_status == 429 &&
            delayed.code == "background_capacity_exhausted" &&
            !jobs.Health().input_memory_rejections &&
            jobs.Health().owned == 1 && !f.clients.Usage(0).data_active &&
            jobs.Health().input_reserved_bytes == budget->Used());
  Q4T_CHECK(Ok(jobs.Cancel(winner.value.GetString("id"), Access("beta"))));
  Q4T_CHECK(Wait([&] { return !budget->Used(); }));
  return true;
}

Q4T_TEST(responses_jobs_large_retained_input_has_exact_admission_and_release) {
  Fixture f;
  f.options.max_client_bytes = 256ULL << 20;
  f.options.max_total_bytes = 512ULL << 20;
  ObjectStore objects(f.options);
  auto request = Parse(R"({"input":"","background":true,
                          "reasoning":{"effort":"none"}})");
  Field(&request, "input")->str.assign(17ULL << 20, 'x');
  const auto prepare = [&] {
    auto run = std::make_unique<ResponsesExecution>(objects);
    auto access = Access();
    access.deadline = Clock::now() + 30s;
    const auto result =
        run->Prepare(request, Config(), access, std::time(nullptr), true);
    if (!Ok(result)) throw std::runtime_error("large job preparation");
    return run;
  };
  auto run = prepare();
  const size_t bytes = run->RetainedInputBytes();
  Q4T_CHECK(bytes > (64ULL << 20) && bytes < kBackgroundInputBytes);
  const auto submit = [&](ResponsesJobs& jobs,
                          std::unique_ptr<ResponsesExecution> input) {
    const auto client = f.Identity();
    ClientLease permit;
    if (!permit.Acquire(f.clients, client, ClientLane::kData))
      throw std::runtime_error("large job permit");
    return jobs.Submit(std::move(input), client, [&](ClientLease& target) {
      return permit.TransferTo(target);
    });
  };
  ResponsesJobsOptions options;
  options.max_input_bytes = bytes - 1;
  ResponsesJobs small(objects, options, Complete);
  Q4T_CHECK(submit(small, std::move(run)).code ==
            "background_capacity_exhausted");
  Q4T_CHECK(small.Health().owned == 0 && small.Health().input_bytes == 0);
  options.max_input_bytes = bytes;
  std::atomic<bool> executing{false};
  ResponsesJobs exact(objects, options, [&](auto& job) {
    executing = true;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto accepted = submit(exact, prepare());
  Q4T_CHECK(Ok(accepted) && Wait([&] { return executing.load(); }));
  Q4T_CHECK(exact.Health().owned == 1 && exact.Health().input_bytes == bytes);
  Q4T_CHECK(f.clients.Usage(0).data_active == 1);
  exact.RequestStop();
  exact.Join();
  Q4T_CHECK(exact.Health().owned == 0 && exact.Health().input_bytes == 0);
  Q4T_CHECK(f.clients.Usage(0).data_active == 0);
  const auto restored = ResponsesState(objects).Retrieve(
      accepted.value.GetString("id"), Access());
  Q4T_CHECK(Ok(restored) && restored.value.GetString("status") == "cancelled");
  return true;
}

Q4T_TEST(responses_jobs_executor_exception_does_not_stop_following_work) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    if (++calls == 1) throw std::runtime_error("fixture executor failed");
    Complete(job);
  });
  const auto failed = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(failed) && Wait([&] { return jobs.Health().owned == 0; }));
  const auto actual =
      ResponsesState(objects).Retrieve(failed.value.GetString("id"), Access());
  Q4T_CHECK(Ok(actual) && actual.value.GetString("status") == "failed");
  Q4T_CHECK(actual.value.Find("error")->GetString("code") ==
            "background_execution_failed");
  const auto completed = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(completed) && Wait([&] { return jobs.Health().owned == 0; }));
  Q4T_CHECK(!jobs.Health().failed && calls == 2);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(completed.value.GetString("id"), Access())
                .value.GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_jobs_uncertain_finish_releases_input_but_keeps_ownership) {
  ObjectWorkerEntryForTesting("--q4t-object-worker-commit-pause");
  ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  options.max_jobs = 2;
  options.max_client_jobs = 1;
  background_room = 8ULL << 20;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  std::atomic<int> attempted{0}, lost{0};
  std::weak_ptr<RequestControl> first;
  ResponsesJobs jobs(objects, options, [&](auto& job) {
    if (++attempted == 1) {
      first = job.control;
      // Leave room for one input, not two. A second tenant can only
      // progress if the drained owner gives up its input reservation.
      background_room = budget->Used() + 1024;
    }
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "completed before lost receipt";
    std::string wire;
    if (!job.run->Append(delta, "null", &wire))
      throw std::runtime_error("background append");
    // The worker stops after committing the transaction journal.
    job.run->BindCancellation(Clock::now() + 250ms, {});
    auto result =
        job.run->Finish(false, 0, {5, 0, 2, 0}, std::time(nullptr), &wire);
    if (result.commit_unknown) ++lost;
  });
  const auto alpha = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(alpha) && Wait([&] { return jobs.Health().uncertain == 1; }));
  const auto id = alpha.value.GetString("id");
  const auto held = jobs.Health();
  Q4T_CHECK(lost == 1 && held.owned == 1 && !held.running && !held.queued);
  Q4T_CHECK(!held.input_bytes && !held.input_reserved_bytes && !budget->Used());
  // The control is still indexed. The execution's references to it are gone.
  Q4T_CHECK(first.use_count() == 1 && !f.clients.Usage(0).data_active);
  Q4T_CHECK(!jobs.RequestCancel("client:beta", id));
  Q4T_CHECK(jobs.RequestCancel("client:alpha", id));
  Q4T_CHECK(f.Submit(jobs, objects).code == "background_capacity_exhausted");
  const auto beta = f.Submit(jobs, objects, "beta");
  Q4T_CHECK(Ok(beta) && Wait([&] { return !jobs.Health().owned; }));
  Q4T_CHECK(attempted == 2 && lost == 2 && first.expired() && !budget->Used());
  for (const auto& item :
       {std::pair{&alpha, "alpha"}, std::pair{&beta, "beta"}}) {
    const auto response = ResponsesState(objects).Retrieve(
        item.first->value.GetString("id"), Access(item.second));
    Q4T_CHECK(Ok(response) && response.value.GetString("status") == "completed");
    Q4T_CHECK(
        OutputJson(response.value).contains("completed before lost receipt"));
  }
  Q4T_CHECK(!jobs.Health().input_memory_rejections && !jobs.Health().failed);
  return true;
}

Q4T_TEST(responses_jobs_unknown_begin_drops_payload_before_reconciliation) {
  ObjectWorkerEntryForTesting("--q4t-object-worker-lost-ack");
  ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  background_room = 8ULL << 20;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, options, [&](auto&) { ++calls; });
  auto run = std::make_unique<ResponsesExecution>(objects);
  Q4T_CHECK(Ok(run->Prepare(Parse(R"({"input":"question","background":true})"),
                            Config(), Access(), std::time(nullptr), true)));
  const auto id = run->Id();
  const auto client = f.Identity();
  ClientLease permit;
  Q4T_CHECK(permit.Acquire(f.clients, client, ClientLane::kData));
  const auto reply = jobs.Submit(std::move(run), client, [&](ClientLease& next) {
    return permit.TransferTo(next);
  });
  Q4T_CHECK(reply.commit_unknown && permit.Holds(client, ClientLane::kData));
  const auto health = jobs.Health();
  Q4T_CHECK(health.owned == 1 && health.uncertain == 1 && !health.input_bytes &&
            !health.input_reserved_bytes && !budget->Used());
  Q4T_CHECK(Wait([&] { return !jobs.Health().owned; }));
  const auto result = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(result) && result.value.GetString("status") == "failed");
  Q4T_CHECK(result.value.Find("error")->GetString("code") ==
            "background_execution_interrupted");
  Q4T_CHECK(!jobs.Health().failed && !calls && !budget->Used());
  return true;
}

Q4T_TEST(responses_jobs_stop_during_transfer_retrieves_drained_identity) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions options;
  background_room = 8ULL << 20;
  auto budget = std::make_shared<OptionalMemoryBudget>(HasJobMemory);
  options.input_memory = budget;
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, options, [&](auto&) { ++calls; });
  auto run = std::make_unique<ResponsesExecution>(objects);
  Q4T_CHECK(Ok(run->Prepare(Parse(R"({"input":"question","background":true})"),
                            Config(), Access(), std::time(nullptr), true)));
  const auto id = run->Id();
  const auto client = f.Identity();
  ClientLease permit;
  Q4T_CHECK(permit.Acquire(f.clients, client, ClientLane::kData));
  const auto reply = jobs.Submit(std::move(run), client, [&](ClientLease& next) {
    jobs.RequestStop();
    return permit.TransferTo(next);
  });
  jobs.Join();
  Q4T_CHECK(Ok(reply) && reply.value.GetString("status") == "cancelled" &&
            reply.value.GetString("id") == id);
  const auto saved = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(saved) && OutputJson(saved.value) == OutputJson(reply.value));
  const auto health = jobs.Health();
  Q4T_CHECK(!calls && !health.failed && !health.owned && health.stopping &&
            !health.input_bytes && !health.input_reserved_bytes &&
            !budget->Used() && !f.clients.Usage(0).data_active);
  return true;
}

Q4T_TEST(responses_jobs_unknown_start_is_reconciled_without_execution) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture f;
  // The worker withholds the committed start receipt. Replacement workers
  // need the normal store deadline to reopen the records and reconcile it.
  ObjectStore objects(f.options);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; });
  const auto accepted = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(accepted));
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
  const auto result = ResponsesState(objects).Retrieve(
      accepted.value.GetString("id"), Access());
  Q4T_CHECK(Ok(result) && result.value.GetString("status") == "failed");
  Q4T_CHECK(result.value.Find("error")->GetString("code") ==
            "background_execution_interrupted");
  const auto retained = Raw(objects, accepted.value.GetString("id"));
  const auto* data = retained.value.Find("data");
  Q4T_CHECK(Ok(retained) && data && data->GetArray("events"));
  std::vector<std::string> transitions;
  for (const auto& event : data->GetArray("events")->array) {
    Q4T_CHECK(event.GetInt("sequence_number", -1) ==
              static_cast<int64_t>(transitions.size()));
    transitions.push_back(event.GetString("type"));
  }
  Q4T_CHECK(transitions == std::vector<std::string>(
                               {"response.created", "response.queued",
                                "response.in_progress", "response.failed"}));
  const auto health = objects.Health();
  Q4T_CHECK(health.workers_started >= 2 && health.workers_reaped >= 1);
  Q4T_CHECK(calls == 0 && !jobs.Health().failed);
  return true;
}

Q4T_TEST(responses_jobs_background_preferences_are_bounded_and_scoped) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> proceed{false};
  std::mutex mutex;
  std::vector<std::string> order;
  ResponsesJobsOptions limits;
  limits.timeout = 12h;
  ResponsesJobs jobs(objects, limits, [&](auto& job) {
    {
      const std::lock_guard lock(mutex);
      order.push_back(job.run->Id());
    }
    while (!proceed && !job.control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (!job.control->Cancelled()) Complete(job);
  });
  const auto add = [&](const std::string& client, const std::string& window,
                       const std::string& hint) {
    const auto before = std::time(nullptr);
    auto result = f.Submit(jobs, objects, client,
                           R"({"completion_window":")" + window +
                               R"(","continuation_id":")" + hint + R"("})");
    if (!Ok(result)) throw std::runtime_error("submit with background options");
    const auto id = result.value.GetString("id");
    const auto row = Raw(objects, id, "client:" + client);
    const auto* data = row.value.Find("data");
    if (!data || result.value.Has("background_options") ||
        !data->Find("request")->Has("background_options") ||
        data->Find("response")->Has("background_options"))
      throw std::runtime_error("wrong private or public background fields");
    const auto deadline =
        data->Find("continuation")->GetInt("execution_deadline_at");
    const int seconds = (window == "2h" ? 2 : window == "8h" ? 8 : 12) * 3600;
    if (deadline < before + seconds || deadline > std::time(nullptr) + seconds)
      throw std::runtime_error("wrong completion deadline");
    return id;
  };
  const auto first = add("alpha", "soonest", "group/甲");
  Q4T_CHECK(Wait([&] {
    const std::lock_guard lock(mutex);
    return order.size() == 1;
  }));
  const auto slow = add("alpha", "8h", "group/甲");
  const auto medium = add("alpha", "2h", "other");
  const auto fast = add("alpha", "soonest", "other");
  const auto related = add("alpha", "soonest", "group/甲");
  const auto beta = add("beta", "8h", "unrelated");
  const auto same = add("beta", "8h", "group/甲");
  const auto gamma = add("gamma", "8h", "another");
  proceed = true;
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
  const std::lock_guard lock(mutex);
  // The old head yields only once. Beta never inherits alpha's group.
  Q4T_CHECK(order == std::vector<std::string>({first, beta, gamma, related,
                                               same, slow, fast, medium}));
  return true;
}

Q4T_TEST(responses_jobs_background_recovery_keeps_original_deadline_and_input) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto queued = Interrupted(
      objects, false, "client:alpha", true, false, false, kRecoveryOutputTokens,
      R"({"completion_window":"2h","continuation_id":"private-marker"})");
  const auto original = Raw(objects, queued);
  const auto* data = original.value.Find("data");
  const auto deadline =
      data->Find("continuation")->GetInt("execution_deadline_at");
  const auto input = data->Find("request")->GetString("input");
  std::atomic<int> observed{0};
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    const auto& envelope = job.run->Envelope();
    const auto* options = envelope.request.Find("background_options");
    if (options && options->GetString("continuation_id") == "private-marker" &&
        options->GetString("completion_window") == "2h" &&
        envelope.request.GetString("input") == input &&
        envelope.previous_response_id.empty() &&
        envelope.conversation_id.empty() &&
        job.run->ExecutionDeadlineAt() == deadline &&
        job.control->deadline() <= Clock::now() + 30s)
      ++observed;
    Complete(job);
  });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 1 && jobs.Health().owned == 0;
  }));
  Q4T_CHECK(observed == 1);
  const auto record = Raw(objects, queued);
  const auto* completed = record.value.Find("data");
  Q4T_CHECK(completed->Find("response")->GetString("status") == "completed");
  Q4T_CHECK(!completed->Find("response")->Has("background_options"));
  Q4T_CHECK(completed->Find("continuation")->GetInt("execution_deadline_at") ==
            deadline);
  return true;
}

Q4T_TEST(responses_jobs_waiting_clients_get_round_robin_turns) {
  Fixture f;
  ObjectStore objects(f.options);
  std::atomic<bool> proceed{false};
  std::mutex mutex;
  std::vector<std::string> order;
  ResponsesJobs jobs(objects, {}, [&](auto& job) {
    {
      const std::lock_guard lock(mutex);
      order.emplace_back(job.client.Id());
    }
    while (!proceed && !job.control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (!job.control->Cancelled()) Complete(job);
  });
  Q4T_CHECK(Ok(f.Submit(jobs, objects)));
  Q4T_CHECK(Wait([&] {
    const std::lock_guard lock(mutex);
    return order.size() == 1;
  }));
  Q4T_CHECK(Ok(f.Submit(jobs, objects)) && Ok(f.Submit(jobs, objects)));
  Q4T_CHECK(Ok(f.Submit(jobs, objects, "beta")));
  Q4T_CHECK(Ok(f.Submit(jobs, objects, "gamma")));
  proceed = true;
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
  const std::lock_guard lock(mutex);
  Q4T_CHECK(order == std::vector<std::string>(
                         {"alpha", "beta", "gamma", "alpha", "alpha"}));
  return true;
}

Q4T_TEST(responses_batch_recovery_real_exit_waits_and_yields_to_online) {
  Fixture f(true);
  int channel[2];
  Q4T_CHECK(pipe2(channel, O_CLOEXEC) == 0);
  const pid_t child = fork();
  Q4T_CHECK(child >= 0);
  if (child == 0) {
    close(channel[0]);
    try {
      std::string id;
      {
        ObjectStore objects(f.options);
        id = Interrupted(objects, false, "client:alpha", false, false, true);
      }
      const bool sent = write(channel[1], id.data(), id.size()) ==
                        static_cast<ssize_t>(id.size());
      _exit(sent ? 0 : 2);
    } catch (...) {
      _exit(3);
    }
  }
  close(channel[1]);
  bool reaped = false;
  ScopeExit cleanup([&] {
    close(channel[0]);
    if (!reaped) {
      kill(child, SIGKILL);
      int status;
      while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
      }
    }
  });
  pollfd ready{channel[0], POLLIN, 0};
  Q4T_CHECK(poll(&ready, 1, 5000) > 0);
  char id_buffer[256];
  const auto length = read(channel[0], id_buffer, sizeof(id_buffer));
  Q4T_CHECK(length > 0);
  const std::string id(id_buffer, length);
  int status = 0;
  Q4T_CHECK(waitpid(child, &status, 0) == child);
  reaped = true;
  Q4T_CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0);
  ObjectStore objects(f.options);
  const auto before = Raw(objects, id);
  Q4T_CHECK(Ok(before));
  ClientRateLease blocker(ClientRateDomain::kBatch);
  Q4T_CHECK(blocker.Reserve(f.clients, f.Identity(), kBatchHeldTokens, 0) ==
            ClientRateResult::kAllowed);
  std::atomic<int> batch{0}, online{0}, plans{0};
  ResponsesJobs jobs(
      objects, {},
      [&](auto& job) {
        if (job.run->RateDomain() == ClientRateDomain::kBatch) {
          ++batch;
          CompleteBatch(f, job);
        } else {
          ++online;
          Complete(job);
        }
      },
      BatchAdmission(f, &plans));
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().rate_deferrals >= 2; }));
  Q4T_CHECK(jobs.Health().rate_waiting == 1 && batch == 0 && plans == 1 &&
            f.clients.Usage(0).data_active == 0);
  const auto waiting = Raw(objects, id);
  Q4T_CHECK(Ok(waiting) &&
            OutputJson(before.value) == OutputJson(waiting.value));
  Q4T_CHECK(Ok(f.Submit(jobs, objects, "beta")));
  Q4T_CHECK(Wait([&] { return online == 1 && jobs.Health().owned == 1; }));
  Q4T_CHECK(batch == 0 && BatchUsage(f).admitted == 1);
  blocker.Settle();
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
  const auto after = Raw(objects, id);
  Q4T_CHECK(Ok(after) && batch == 1 && plans == 1 &&
            after.value.Find("data")->Find("response")->GetString("status") ==
                "completed");
  Q4T_CHECK(after.value.Find("data")
                ->Find("continuation")
                ->GetInt("execution_deadline_at") ==
            before.value.Find("data")
                ->Find("continuation")
                ->GetInt("execution_deadline_at"));
  const auto usage = BatchUsage(f);
  Q4T_CHECK(usage.admitted == 2 && usage.reserved == 0 &&
            usage.settled_tokens > 2 && jobs.Health().rate_waiting == 0 &&
            f.clients.Usage(0).data_active == 0 && !jobs.Health().failed);
  Q4T_CHECK(f.clients.RateUsage(0).admitted == 0);
  return true;
}

Q4T_TEST(responses_batch_recovery_minute_wait_cancel_and_original_deadline) {
  for (const bool cancel : {true, false}) {
    Fixture f(true);
    ObjectStore objects(f.options);
    const auto id = InterruptedBatch(objects);
    if (!cancel)
      EditRecord(objects, id, "client:alpha", [](Json& data) {
        Set(Field(&data, "continuation"), "execution_deadline_at",
            Parse(std::to_string(std::time(nullptr) + 2)));
      });
    const auto original = Raw(objects, id);
    ClientRateLease blocker(ClientRateDomain::kBatch);
    Q4T_CHECK(blocker.Reserve(f.clients, f.Identity(), kBatchHeldTokens, 0) ==
              ClientRateResult::kAllowed);
    std::atomic<int> calls{0};
    ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; }, BatchAdmission(f));
    jobs.StartRecovery(f.clients, Config());
    Q4T_CHECK(Wait([&] { return jobs.Health().rate_waiting == 1; }));
    Q4T_CHECK(f.clients.Usage(0).data_active == 0);
    if (cancel) Q4T_CHECK(Ok(jobs.Cancel(id, Access())));
    Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
    const auto reply = ResponsesState(objects).Retrieve(id, Access());
    Q4T_CHECK(Ok(reply) && calls == 0 && !jobs.Health().failed &&
              reply.value.GetString("status") ==
                  (cancel ? "cancelled" : "failed"));
    if (!cancel)
      Q4T_CHECK(reply.value.Find("error")->GetString("code") ==
                "deadline_exceeded");
    const auto final = Raw(objects, id);
    Q4T_CHECK(Ok(final) && final.value.Find("data")
                                   ->Find("continuation")
                                   ->GetInt("execution_deadline_at") ==
                               original.value.Find("data")
                                   ->Find("continuation")
                                   ->GetInt("execution_deadline_at"));
    Q4T_CHECK(BatchUsage(f).admitted == 1 && BatchUsage(f).reserved == kBatchHeldTokens &&
              jobs.Health().rate_waiting == 0 &&
              f.clients.Usage(0).data_active == 0);
  }
  return true;
}

Q4T_TEST(responses_batch_recovery_refreshes_policy_and_replans_original_input) {
  for (const bool reject_input : {false, true}) {
    Fixture f(true);
    auto policy = *f.clients.Snapshot();
    policy.revision = 2;
    policy.clients[0].requests_per_minute = 1;
    Q4T_CHECK(f.clients.Publish(std::move(policy), 1, 8, 8));
    ClientRateLease blocker(ClientRateDomain::kBatch);
    Q4T_CHECK(blocker.Reserve(f.clients, f.Identity(), 1, 0) ==
              ClientRateResult::kAllowed);
    blocker.Settle();
    ObjectStore objects(f.options);
    const auto id = InterruptedBatch(objects);
    std::atomic<int> calls{0}, plans{0};
    ResponsesJobs jobs(
        objects, {},
        [&](auto& job) {
          ++calls;
          CompleteBatch(f, job);
        },
        BatchAdmission(f, &plans));
    jobs.StartRecovery(f.clients, Config());
    Q4T_CHECK(Wait([&] { return jobs.Health().rate_waiting == 1; }));
    Q4T_CHECK(calls == 0 && plans == 1);
    policy = *f.clients.Snapshot();
    policy.revision = 3;
    policy.clients[0].requests_per_minute = 2;
    if (reject_input) policy.clients[0].max_prompt_tokens = 1;
    Q4T_CHECK(f.clients.Publish(std::move(policy), 2, 8, 8));
    Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
    const auto reply = ResponsesState(objects).Retrieve(id, Access());
    Q4T_CHECK(Ok(reply) && plans == 2 && calls == (reject_input ? 0 : 1) &&
              reply.value.GetString("status") ==
                  (reject_input ? "failed" : "completed"));
    Q4T_CHECK(BatchUsage(f).admitted == (reject_input ? 1 : 2) &&
              BatchUsage(f).reserved == 0 &&
              f.clients.Usage(0).data_active == 0);
  }
  return true;
}

Q4T_TEST(responses_batch_recovery_wait_reacquires_data_without_spending_rpm) {
  Fixture f(true);
  ObjectStore objects(f.options);
  const auto id = InterruptedBatch(objects);
  ClientRateLease blocker(ClientRateDomain::kBatch);
  Q4T_CHECK(blocker.Reserve(f.clients, f.Identity(), kBatchHeldTokens, 0) ==
            ClientRateResult::kAllowed);
  std::atomic<int> calls{0}, plans{0};
  ResponsesJobs jobs(
      objects, {},
      [&](auto& job) {
        ++calls;
        CompleteBatch(f, job);
      },
      BatchAdmission(f, &plans));
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().rate_waiting == 1; }));
  std::optional<ClientLease> online(std::in_place);
  Q4T_CHECK(online->Acquire(f.clients, f.Identity(), ClientLane::kData));
  const auto deferred = jobs.Health().rate_deferrals;
  blocker.Settle();
  Q4T_CHECK(Wait([&] { return jobs.Health().rate_deferrals > deferred; }));
  Q4T_CHECK(calls == 0 && plans == 1 && BatchUsage(f).admitted == 1 &&
            BatchUsage(f).reserved == 0 && f.clients.Usage(0).data_active == 1);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(id, Access())
                .value.GetString("status") == "queued");
  online.reset();
  Q4T_CHECK(Wait([&] { return jobs.Health().owned == 0; }));
  Q4T_CHECK(calls == 1 && plans == 1 && BatchUsage(f).admitted == 2 &&
            BatchUsage(f).reserved == 0 && f.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(responses_batch_recovery_unknown_start_refunds_and_never_replays) {
  Fixture f(true);
  std::string id;
  {
    ObjectStore original(f.options);
    id = InterruptedBatch(original);
    const auto queued = ResponsesState(original).Retrieve(id, Access());
    Q4T_CHECK(Ok(queued) && queued.value.GetString("status") == "queued");
  }
  // The worker commits the recovered start and then withholds its receipt.
  // Setup and replacement-worker reads use the normal storage deadline.
  ObjectWorkerEntryForTesting("--q4t-object-worker-lost-ack");
  ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
  ObjectStore objects(f.options);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; }, BatchAdmission(f));
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 1 && jobs.Health().owned == 0;
  }));
  const auto reply = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(reply) && calls == 0 &&
            reply.value.GetString("id") == id &&
            reply.value.GetString("status") == "failed");
  Q4T_CHECK(reply.value.Find("error")->GetString("code") ==
            "background_execution_interrupted");
  Q4T_CHECK(BatchUsage(f).admitted == 1 && BatchUsage(f).reserved == 0 &&
            BatchUsage(f).settled_tokens == 0 && !jobs.Health().failed &&
            f.clients.Usage(0).data_active == 0);
  const auto health = objects.Health();
  Q4T_CHECK(health.workers_started >= 2 && health.workers_reaped >= 1);
  return true;
}

Q4T_TEST(responses_batch_recovery_missing_admission_waits_and_shutdown_drains) {
  Fixture f(true);
  ObjectStore objects(f.options);
  const auto id = InterruptedBatch(objects);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; });
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] { return jobs.Health().rate_waiting == 1; }));
  Q4T_CHECK(calls == 0 && f.clients.Usage(0).data_active == 0 &&
            BatchUsage(f).admitted == 0 && !jobs.Health().failed);
  jobs.RequestStop();
  jobs.Join();
  Q4T_CHECK(jobs.Health().owned == 0 && jobs.Health().rate_waiting == 0);
  const auto reply = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(reply) && reply.value.GetString("status") == "cancelled" &&
            calls == 0);
  return true;
}

Q4T_TEST(responses_batch_recovery_impossible_window_fails_without_waiting) {
  Fixture f(true);
  auto policy = *f.clients.Snapshot();
  policy.revision = 2;
  policy.clients[0].tokens_per_minute = 1;
  Q4T_CHECK(f.clients.Publish(std::move(policy), 1, 8, 8));
  ObjectStore objects(f.options);
  const auto id = InterruptedBatch(objects);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; }, BatchAdmission(f));
  jobs.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    return jobs.Health().recovered == 1 && jobs.Health().owned == 0;
  }));
  const auto reply = ResponsesState(objects).Retrieve(id, Access());
  Q4T_CHECK(Ok(reply) && calls == 0 &&
            reply.value.GetString("status") == "failed");
  Q4T_CHECK(reply.value.Find("error")->GetString("code") ==
            "batch_request_token_reservation_exceeded");
  Q4T_CHECK(jobs.Health().rate_deferrals == 0 && BatchUsage(f).admitted == 0 &&
            f.clients.Usage(0).data_active == 0);
  return true;
}

Q4T_TEST(responses_batch_recovery_invalid_owner_or_budget_never_starts) {
  for (const bool missing_owner : {true, false}) {
    Fixture f(true);
    ObjectStore objects(f.options);
    const auto id = InterruptedBatch(objects);
    std::atomic<int> calls{0};
    ResponsesJobs jobs(
        objects, {}, [&](auto&) { ++calls; },
        [&](auto& job) {
          if (missing_owner) return ObjectReply{};
          return AdmitBackgroundBatchRate(
              f.clients, job, Config(),
              [](auto&, const auto&, const auto&, auto* budget) {
                *budget = {1, kBatchTokenLimit, 0, 0, true};
                return ObjectReply{};
              });
        });
    jobs.StartRecovery(f.clients, Config());
    Q4T_CHECK(Wait([&] {
      return jobs.Health().recovered == 1 && jobs.Health().owned == 0;
    }));
    const auto reply = ResponsesState(objects).Retrieve(id, Access());
    Q4T_CHECK(Ok(reply) && calls == 0 &&
              reply.value.GetString("status") == "failed");
    Q4T_CHECK(reply.value.Find("error")->GetString("code") ==
              (missing_owner ? "background_rate_invalid"
                             : "background_rate_budget_invalid"));
    Q4T_CHECK(BatchUsage(f).admitted == 0 &&
              f.clients.Usage(0).data_active == 0);
  }
  return true;
}

Q4T_TEST(responses_jobs_shutdown_cancels_owned_work_and_rejects_submission) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobs jobs(objects, {}, [](auto& job) {
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto a = f.Submit(jobs, objects), b = f.Submit(jobs, objects);
  Q4T_CHECK(Ok(a) && Ok(b));
  jobs.RequestStop();
  jobs.Join();
  Q4T_CHECK(jobs.Health().owned == 0 && f.clients.Usage(0).data_active == 0);
  for (const auto* item : {&a, &b})
    Q4T_CHECK(ResponsesState(objects)
                  .Retrieve(item->value.GetString("id"), Access())
                  .value.GetString("status") == "cancelled");
  Q4T_CHECK(f.Submit(jobs, objects).code == "background_unavailable");
  return true;
}

namespace {
bool PrepareForeground(ResponsesExecution& run, std::string client = "alpha",
                       bool store = true) {
  auto request = Parse(R"({"input":"question","reasoning":{"effort":"none"}})");
  if (!store) Set(&request, "store", Parse("false"));
  return Ok(run.Prepare(request, Config(), Access(client), std::time(nullptr)));
}
ResponseDelta ForegroundText() {
  ResponseDelta result;
  result.kind = ResponseDelta::Kind::kContent;
  result.text = "actual foreground text";
  return result;
}
struct ResetForegroundWorker {
  ~ResetForegroundWorker() { ObjectWorkerEntryForTesting({}); }
};
}  // namespace

Q4T_TEST(
    responses_foreground_reserves_before_write_and_never_closes_live_work) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobsOptions limits;
  limits.max_jobs = 2;
  limits.max_client_jobs = 1;
  ResponsesJobs jobs(objects, limits, [](auto&) {
    throw std::runtime_error("unexpected execution");
  });
  ResponsesExecution a(objects, &jobs, true), duplicate(objects, &jobs, true),
      b(objects, &jobs, true), full(objects, &jobs, true),
      stateless(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(a) && PrepareForeground(duplicate) &&
            PrepareForeground(b, "beta") && PrepareForeground(full, "gamma") &&
            PrepareForeground(stateless, "alpha", false));
  std::string wire;
  Q4T_CHECK(Ok(a.Begin(&wire)));
  Q4T_CHECK(duplicate.Begin(&wire).http_status == 429);
  Q4T_CHECK(
      ResponsesState(objects).Retrieve(duplicate.Id(), Access()).http_status ==
      404);
  Q4T_CHECK(Ok(b.Begin(&wire)) && full.Begin(&wire).http_status == 429);
  Q4T_CHECK(Ok(stateless.Begin(&wire)) && Ok(stateless.CloseUnfinished()));
  std::this_thread::sleep_for(300ms);
  Q4T_CHECK(jobs.Health().foreground_owned == 2 &&
            jobs.Health().foreground_active == 2 &&
            jobs.Health().foreground_pending == 0 &&
            jobs.Health().foreground_reconciled == 0);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(a.Id(), Access())
                .value.GetString("status") == "in_progress");
  Q4T_CHECK(Ok(a.CloseUnfinished()) && Ok(b.CloseUnfinished()));
  Q4T_CHECK(jobs.Health().foreground_owned == 0);
  uint64_t old = 0, current = 0;
  Q4T_CHECK(Ok(jobs.Reserve("client:alpha", "resp_old", &old)));
  jobs.Close(old, true);
  Q4T_CHECK(Ok(jobs.Reserve("client:alpha", "resp_new", &current)) &&
            old != current);
  jobs.Close(old, false);
  Q4T_CHECK(jobs.Health().foreground_active == 1);
  jobs.Close(current, true);
  return true;
}

Q4T_TEST(responses_foreground_unknown_begin_is_closed_without_model_execution) {
  ResetForegroundWorker reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-lost-ack");
  Fixture f;
  f.options.io_timeout_ms = 5000;
  ObjectStore objects(f.options);
  std::atomic<int> calls{0};
  ResponsesJobs jobs(objects, {}, [&](auto&) { ++calls; });
  ResponsesExecution run(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(run));
  const auto record = std::filesystem::path(f.options.directory) /
                      (object_detail::Digest(Access().scope) + ".response." +
                       run.Id() + ".json");
  // Interrupt the missing receipt only after the first write is visible.
  bool published = false;
  run.BindCancellation(Clock::now() + 5s, [&] {
    published = std::filesystem::is_regular_file(record);
    return published;
  });
  std::string wire;
  const auto result = run.Begin(&wire);
  Q4T_CHECK(published && !result.ok() && result.commit_unknown && !run.Begun());
  run.BindCancellation(Clock::now() + 5s, {});
  Q4T_CHECK(jobs.Health().foreground_active == 1);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  Q4T_CHECK(Wait([&] { return jobs.Health().foreground_owned == 0; }));
  const auto saved = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(saved) && saved.value.GetString("status") == "failed");
  Q4T_CHECK(saved.value.Find("error")->GetString("code") ==
            "response_execution_interrupted");
  Q4T_CHECK(calls == 0 && jobs.Health().foreground_reconciled == 1);
  return true;
}

Q4T_TEST(responses_foreground_unknown_success_preserves_committed_result) {
  ResetForegroundWorker reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-commit-pause");
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobs jobs(objects, {}, [](auto&) {
    throw std::runtime_error("unexpected execution");
  });
  ResponsesExecution run(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) &&
            run.Append(ForegroundText(), "null", &wire));
  // Keep the lost-receipt deadline at 100ms, independently of healthy
  // setup/reconciliation reads and their normal storage budget.
  run.BindCancellation(Clock::now() + 100ms, {});
  const auto result =
      run.Finish(false, 0, {7, 0, 2, 0}, std::time(nullptr), &wire);
  Q4T_CHECK(!result.ok() && result.commit_unknown && wire.empty());
  run.BindCancellation(Clock::now() + 5s, {});
  const auto before = Raw(objects, run.Id());
  Q4T_CHECK(Ok(before));
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  Q4T_CHECK(Wait([&] { return jobs.Health().foreground_owned == 0; }));
  const auto after = Raw(objects, run.Id());
  Q4T_CHECK(Ok(after) && OutputJson(before.value) == OutputJson(after.value));
  Q4T_CHECK(after.value.Find("data")->Find("response")->GetString("status") ==
            "completed");
  Q4T_CHECK(jobs.Health().foreground_reconciled == 1 && !jobs.Health().failed);
  return true;
}

Q4T_TEST(responses_output_checkpoint_distinguishes_unknown_and_local_timeout) {
  for (const bool lost : {false, true}) {
    ResetForegroundWorker reset;
    if (lost)
      ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
    Fixture f;
    ObjectStore objects(f.options);
    ResponsesJobs jobs(objects, {}, [](auto&) {
      throw std::runtime_error("unexpected execution");
    });
    ResponsesExecution run(objects, &jobs, true);
    Q4T_CHECK(PrepareForeground(run));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && run.RecordedFailure().ok());
    // Cross the automatic checkpoint threshold with a valid text delta.
    // Expire before dispatch, or lose the reply after the second put.
    auto text = ForegroundText();
    text.text.assign(70 * 1024, 'x');
    run.BindCancellation(Clock::now() + (lost ? 300ms : -1ms), {});
    Q4T_CHECK(!run.Append(text, "null", &wire) && wire.empty());
    const auto failure = run.RecordedFailure();
    Q4T_CHECK(!failure.ok() && failure.commit_unknown == lost);
    Q4T_CHECK(failure.http_status == 504 || (lost && failure.http_status == 503));
    Q4T_CHECK(failure.ClientCode() ==
              (lost ? "object_commit_unknown" : "object_timeout"));
    if (lost) {
      Q4T_CHECK(failure.value.GetString("response_id") == run.Id());
      Q4T_CHECK(failure.ClientMessage().contains(run.Id()));
    }
    const auto terminal = ResponsesExecution::RenderStreamError(
        &run, failure.http_status, failure.ClientMessage(), failure.ClientCode(),
        {});
    Q4T_CHECK(terminal.contains(failure.ClientCode()));
    Q4T_CHECK(terminal.contains("event: response.failed") == !lost);
    Q4T_CHECK(terminal.contains("event: error") == lost);
    run.BindCancellation(Clock::now() + 5s, {});
    Q4T_CHECK(Ok(run.CloseUnfinished()));
    Q4T_CHECK(Wait([&] { return jobs.Health().foreground_owned == 0; }));
    const auto saved = ResponsesState(objects).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(saved) && saved.value.GetString("status") == "failed");
    Q4T_CHECK(saved.value.Find("error")->GetString("code") ==
              (lost ? "response_execution_interrupted" : "object_timeout"));
  }
  return true;
}

Q4T_TEST(responses_foreground_unknown_checkpoint_preserves_partial_output) {
  ResetForegroundWorker reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture f;
  f.options.io_timeout_ms = 5000;
  ObjectStore objects(f.options);
  ResponsesJobs jobs(objects, {}, [](auto&) {
    throw std::runtime_error("unexpected execution");
  });
  ResponsesExecution run(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) &&
            run.Append(ForegroundText(), "null", &wire));
  const auto record = std::filesystem::path(f.options.directory) /
                      (object_detail::Digest(Access().scope) + ".response." +
                       run.Id() + ".json");
  const auto partial = ForegroundText().text;
  bool published = false;
  // The first put has no text. Cancel after the checkpoint installs the
  // second record, while the test worker is withholding its receipt.
  run.BindCancellation(Clock::now() + 5s, [&] {
    std::ifstream input(record);
    const std::string contents((std::istreambuf_iterator<char>(input)), {});
    published = contents.find(partial) != std::string::npos;
    return published;
  });
  const auto checkpoint = run.Checkpoint();
  Q4T_CHECK(published && !checkpoint.ok() && checkpoint.commit_unknown);
  run.BindCancellation(Clock::now() + 5s, {});
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  Q4T_CHECK(Wait([&] { return jobs.Health().foreground_owned == 0; }));
  const auto actual = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(actual) && actual.value.GetString("status") == "failed" &&
            OutputJson(actual.value).find("actual foreground text") !=
                std::string::npos);
  return true;
}

Q4T_TEST(responses_foreground_close_failure_transfers_only_after_cleanup) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesJobs jobs(objects, {}, [](auto&) {
    throw std::runtime_error("unexpected execution");
  });
  ResponsesExecution run(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) &&
            run.Append(ForegroundText(), "null", &wire));
  Q4T_CHECK(Ok(run.Checkpoint()));
  FailObjectControllerForTesting();
  Q4T_CHECK(!run.CloseUnfinished().ok());
  Q4T_CHECK(Wait([&] { return jobs.Health().foreground_owned == 0; }));
  const auto actual = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(actual) && actual.value.GetString("status") == "failed" &&
            OutputJson(actual.value).find("actual foreground text") !=
                std::string::npos);
  Q4T_CHECK(objects.Health().controller_starts == 1);
  return true;
}

Q4T_TEST(
    responses_foreground_unavailable_store_retains_bounded_owner_and_backoff) {
  ObjectStoreOptions invalid;
  invalid.directory = "invalid";
  ObjectStore objects(invalid);
  ResponsesJobs jobs(objects, {}, [](auto&) {
    throw std::runtime_error("unexpected execution");
  });
  uint64_t ticket = 0;
  Q4T_CHECK(Ok(jobs.Reserve("client:alpha", "resp_pending", &ticket)));
  jobs.Close(ticket, false);
  Q4T_CHECK(Wait([&] { return jobs.Health().foreground_errors >= 3; }));
  std::this_thread::sleep_for(300ms);
  Q4T_CHECK(jobs.Health().foreground_errors == 3 &&
            jobs.Health().foreground_pending == 1 && !jobs.Health().failed);
  ResponsesExecution stateless(objects, &jobs, true);
  Q4T_CHECK(PrepareForeground(stateless, "alpha", false));
  std::string wire;
  Q4T_CHECK(Ok(stateless.Begin(&wire)) && Ok(stateless.CloseUnfinished()));
  jobs.RequestStop();
  jobs.Join();
  Q4T_CHECK(jobs.Health().foreground_pending == 1);
  return true;
}

Q4T_TEST(responses_foreground_missing_coordinator_preserves_stateless_service) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution stored(objects, nullptr, true),
      stateless(objects, nullptr, true);
  Q4T_CHECK(PrepareForeground(stored) &&
            PrepareForeground(stateless, "alpha", false));
  std::string wire;
  Q4T_CHECK(stored.Begin(&wire).code == "response_reconciliation_unavailable");
  Q4T_CHECK(Ok(stateless.Begin(&wire)) && Ok(stateless.CloseUnfinished()));
  Q4T_CHECK(objects.Health().workers_started == 0);
  return true;
}

Q4T_TEST(application_thread_cleanup_distinguishes_exited_and_new_threads) {
  const auto hold = [](std::stop_token stop) {
    while (!stop.stop_requested()) std::this_thread::sleep_for(1ms);
  };
  std::jthread previous(hold);
  const auto before = q4t::test::ProcessThreadIds();
  std::jthread replacement(hold);
  previous.request_stop();
  previous.join();
  Q4T_CHECK(!q4t::test::OnlyBaselineThreadsRemain(before));
  replacement.request_stop();
  replacement.join();
  Q4T_CHECK(
      Wait([&] { return q4t::test::OnlyBaselineThreadsRemain(before); }));
  return true;
}

Q4T_TEST(
    responses_application_owner_partial_thread_failure_recovers_real_task) {
  Fixture f;
  ObjectStore objects(f.options);
  ApplicationOwner<ResponsesJobs> owner({1ms, 20ms});
  ResponsesJobsOptions options;
  options.workers = 2;
  const auto before = q4t::test::ProcessThreadIds();
  std::atomic<int> calls{0};
  const auto factory = [&] {
    return std::make_unique<ResponsesJobs>(objects, options, [&](auto& job) {
      ++calls;
      Complete(job);
    });
  };
  FailApplicationThreadForTesting(ApplicationThreadKind::kResponseWorker, 1);
  ScopeExit reset([] { application_failed_thread.store(-1); });
  Q4T_CHECK(!owner.TryStart(factory) && !owner &&
            owner.StartupHealth().failures == 1 &&
            std::string(owner.StartupHealth().last_failure) ==
                "thread_or_system");
  Q4T_CHECK(
      Wait([&] { return q4t::test::OnlyBaselineThreadsRemain(before); }));
  Q4T_CHECK(Wait([&] {
    owner.TryStart(factory);
    return bool(owner);
  }));
  const auto submitted = f.Submit(*owner, objects);
  Q4T_CHECK(Ok(submitted) && Wait([&] { return owner->Health().owned == 0; }));
  const auto response = ResponsesState(objects).Retrieve(
      submitted.value.GetString("id"), Access());
  Q4T_CHECK(Ok(response) && response.value.GetString("status") == "completed" &&
            calls == 1 && owner.StartupHealth().recoveries == 1 &&
            f.clients.Usage(0).data_active == 0);
  auto* original = owner.Get();
  owner.RequestStop();
  owner.Join();
  Q4T_CHECK(!owner.TryStart(factory) && owner.Get() == original &&
            owner->Health().stopping && calls == 1);
  return true;
}

Q4T_TEST(responses_application_scanner_retry_uses_same_owner_and_original_id) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto queued = Interrupted(objects);
  const auto started = Interrupted(objects, true);
  std::atomic<int> calls{0};
  ResponsesJobs owner(objects, {}, [&](auto& job) {
    ++calls;
    Complete(job);
  });
  ApplicationStartup scanner({1ms, 20ms});
  const auto start = [&] { owner.StartRecovery(f.clients, Config()); };
  FailApplicationThreadForTesting(ApplicationThreadKind::kResponseScanner);
  ScopeExit reset([] { application_failed_thread.store(-1); });
  Q4T_CHECK(!scanner.Try(start) && !owner.Health().recovery_configured &&
            !owner.Health().stopping && scanner.Health().failures == 1);
  // The existing executor remains usable while only its scanner backs off.
  const auto online = f.Submit(owner, objects);
  Q4T_CHECK(Ok(online) && Wait([&] { return owner.Health().owned == 0; }) &&
            calls == 1);
  Q4T_CHECK(Wait([&] {
    scanner.Try(start);
    return scanner.Health().ready;
  }));
  Q4T_CHECK(Wait([&] {
    const auto health = owner.Health();
    return health.recovered == 1 && health.interrupted == 1 &&
           health.owned == 0;
  }));
  Q4T_CHECK(ResponsesState(objects)
                    .Retrieve(queued, Access())
                    .value.GetString("status") == "completed" &&
            ResponsesState(objects)
                    .Retrieve(started, Access())
                    .value.GetString("status") == "failed" &&
            calls == 2 && scanner.Health().recoveries == 1 &&
            !scanner.Try(start));
  owner.RequestStop();
  owner.Join();
  return true;
}
