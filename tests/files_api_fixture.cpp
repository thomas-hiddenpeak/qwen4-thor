// Real HTTP/storage fixture. No model, generated answers, or service claims.
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <atomic>
#include <filesystem>
#include <fstream>
#include <optional>
#include <thread>

#include "q4t/server/client_request.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/assistant_registry.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/eval_dispatcher.h"
#include "q4t/server/files_http.h"
#include "q4t/server/batch_api.h"
#include "q4t/server/vector_store_api.h"
#include "q4t/server/vector_jobs.h"
#include "q4t/server/vector_search_api.h"
#include "q4t/server/webhook.h"
#include "../src/server/object_protocol.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/output_schema.h"

namespace {
using namespace q4t::server;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
namespace fs = std::filesystem;

bool IsWorkspaceTarget(std::string_view target) {
  return IsEnvironmentTemplateTarget(target) ||
         ParseHostedRoute(target).kind != HostedRouteKind::kNone;
}

bool IsSessionHistoryAccess(std::string_view method, std::string_view target) {
  using Kind = AgentSessionRouteKind;
  const auto route = ParseAgentSessionRoute(target);
  if (route.kind == Kind::kArtifact || route.kind == Kind::kSession)
    return method == "GET" || method == "DELETE";
  return method == "GET" && (route.kind == Kind::kArtifacts ||
                             route.kind == Kind::kArtifactContent ||
                             route.kind == Kind::kTraces ||
                             route.kind == Kind::kTurn ||
                             route.kind == Kind::kSubagents ||
                             !route.subagent.empty());
}

std::string Read(const fs::path& path) {
  std::ifstream input(path);
  if (!input) throw std::runtime_error("fixture configuration missing");
  return {std::istreambuf_iterator<char>(input), {}};
}
}  // namespace

int FilesApiFixture(int argc, char** argv) {
  if (argc != 3 || (std::string_view(argv[1]) != "--files-api-fixture" &&
                    std::string_view(argv[1]) != "--batch-api-fixture" &&
                    std::string_view(argv[1]) != "--eval-api-fixture" &&
                    std::string_view(argv[1]) != "--webhook-api-fixture" &&
                    std::string_view(argv[1]) != "--assistant-api-fixture" &&
                    std::string_view(argv[1]) != "--environment-api-fixture" &&
                    std::string_view(argv[1]) != "--agent-history-api-fixture" &&
                    std::string_view(argv[1]) != "--vector-api-fixture"))
    return -1;
  const bool environment_fixture =
      std::string_view(argv[1]) == "--environment-api-fixture";
  const bool history_fixture =
      std::string_view(argv[1]) == "--agent-history-api-fixture";
  const bool assistant_fixture =
      std::string_view(argv[1]) == "--assistant-api-fixture";
  const bool batch_fixture = std::string_view(argv[1]) == "--batch-api-fixture";
  const bool vector_fixture = std::string_view(argv[1]) == "--vector-api-fixture";
  try {
    const auto directory = fs::absolute(argv[2]);
    GatewayClientPolicy policy;
    if (!ParseGatewayClientPolicy(Read(directory / "policy.json"), &policy))
      return 1;
    const auto token = policy.gateway_token;
    ClientAdmission clients;
    if (!clients.Configure(std::move(policy))) return 1;
    ObjectStoreOptions options;
    options.directory = (directory / "objects").string();
    options.max_client_bytes = 256ULL << 20;
    options.max_total_bytes = 512ULL << 20;
    ObjectStore objects(options);
    std::optional<FileFetchOptions> webhook;
    if (std::string_view(argv[1]) == "--webhook-api-fixture") {
      webhook.emplace();
      if (!LoadWebhookPolicy(directory / "webhook.json", &*webhook).ok())
        return 1;
    }
    std::unique_ptr<EvalDispatcher> evals;
    if (std::string_view(argv[1]) == "--eval-api-fixture") {
      ChatPlanConfig config;
      config.model = "qwen3.8-flash-next";
      evals = std::make_unique<EvalDispatcher>(objects, clients, config,
                                               [] { return nullptr; });
    }
    std::unique_ptr<VectorJobs> vectors;
    if (vector_fixture) {
      VectorJobsOptions jobs;
      jobs.scan_interval = 10ms;
      jobs.ingestion.dimensions = 1024;
      vectors = std::make_unique<VectorJobs>(
          objects, clients, jobs,
          [](auto text, const auto& control, auto* output) {
            return EncodeVectorText(
                text,
                [](auto source, auto* tokens) {
                  for (unsigned char c : source) tokens->push_back(c);
                  return q4t::Status{};
                },
                [](uint32_t token, auto* piece) {
                  *piece = std::string(1, static_cast<char>(token));
                  return q4t::Status{};
                }, control, output);
          },
          [directory](const auto& tokens, const auto& client, auto& permit,
             const auto& control, auto* output) {
            const auto hold = directory / "hold-vector-embedding";
            if (fs::exists(hold)) {
              std::ofstream(directory / "vector-embedding-entered").put('\n');
              const auto deadline = Clock::now() + 10s;
              while (fs::exists(hold) && !control->Cancelled()) {
                if (Clock::now() >= deadline)
                  return object_detail::Error(503, "fixture_wait_timeout",
                                              "Embedding gate timed out");
                std::this_thread::sleep_for(2ms);
              }
            }
            if (!permit.Holds(client, ClientLane::kData) || control->Cancelled())
              return object_detail::Error(499, "fixture_cancelled", "Cancelled");
            // Explicit mathematical BF16 fixture, never a retrieval-quality
            // or native GPU model assertion. Actual storage/ownership/IO run.
            output->committed_input = tokens.size();
            output->hidden.assign(1024, 0);
            output->hidden[0] = 0x3f80;
            return ObjectReply{};
          });
    }
    std::unique_ptr<BatchJobs> batches;
    if (batch_fixture) {
      ChatPlanConfig config;
      config.model = "batch-cpu";
      config.structured = true;
      BatchJobsOptions jobs;
      jobs.turn_timeout = 30s;
      jobs.scan_interval = 100ms;
      batches = std::make_unique<BatchJobs>(
          objects, clients, config, jobs,
          [&](const auto&, const auto& row, const auto&, const auto& client,
              auto& permit, const auto& control, auto rate) {
            return ExecuteBatchEndpoint(
                control->id(), client, permit, control,
                [&] {
                  const auto& charge =
                      detail::HttpResponseContext::Current(-1)->BatchRate();
                  if (!charge || charge->Reserve(clients, client, 4, 16) !=
                                     ClientRateResult::kAllowed)
                    throw std::runtime_error("CPU fixture rate ownership");
                  charge->Start();
                  const auto* metadata = row.body.Find("metadata");
                  if (metadata && metadata->GetString("fixture") == "hold") {
                    while (!control->Cancelled())
                      std::this_thread::sleep_for(1ms);
                    detail::SendError(-1, 499, "CPU fixture cancelled", {},
                                      "batch_cancelled");
                    return;
                  }
                  // Explicit CPU generation fixture; native HTTP/task/storage
                  // are real. Actual model quality is accepted separately.
                  charge->Completion(2);
                  detail::SendSimple(
                      -1, 200, "OK",
                      R"({"object":"response","output":[{"type":"function_call","call_id":"call_cpu","name":"lookup","arguments":"{\"key\":42}"}],"usage":{"input_tokens":4,"output_tokens":2,"total_tokens":6,"input_tokens_details":{"cached_tokens":0},"output_tokens_details":{"reasoning_tokens":0}}})",
                      "application/json");
                },
                std::move(rate));
          },
          [](const auto&, const auto&, const auto&, const auto&, const auto&,
             BatchInputBudget* output) {
            *output = {4, true};  // The explicit CPU fixture's input count.
            return ObjectReply{};
          },
          [](const auto&, const auto&, const auto&, const auto&, const auto&,
             BatchRateBudget* output) {
            *output = {4, 16};  // Same count/output cap used by the fixture.
            return ObjectReply{};
          });
    }
    std::array<int, 2> listeners{-1, -1};
    ScopeExit close_listener([&] {
      for (int fd : listeners)
        if (fd >= 0) close(fd);
    });
    std::array<int, 2> ports{};
    for (size_t i = 0; i < listeners.size(); ++i) {
      listeners[i] = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
      if (listeners[i] < 0) return 1;
      sockaddr_in address{};
      address.sin_family = AF_INET;
      address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
      if (bind(listeners[i], reinterpret_cast<sockaddr*>(&address),
               sizeof(address)) ||
          listen(listeners[i], 8))
        return 1;
      socklen_t size = sizeof(address);
      if (getsockname(listeners[i], reinterpret_cast<sockaddr*>(&address),
                      &size))
        return 1;
      ports[i] = ntohs(address.sin_port);
    }
    std::ofstream(directory / "ready.json")
        << "{\"port\":" << ports[0] << ",\"operations\":" << ports[1]
        << ",\"pid\":" << getpid() << "}\n";
    HttpBodyBudget budget(kAggregateChatBodyBytes);
    HttpBodyBudget cancel_budget(kCancelBodyBudgetBytes);
    std::atomic<int> active{0};
    std::atomic<bool> stopping{false};
    std::vector<std::thread> workers;
    ScopeExit stop_workers([&] {
      stopping.store(true);
      if (batches) batches->RequestStop();
      if (vectors) vectors->RequestStop();
      if (evals) evals->RequestStop();
      for (auto& worker : workers) worker.join();
      if (batches) batches->Join();
      if (vectors) vectors->Join();
      if (evals) evals->Join();
    });
    const auto end = Clock::now() + 120s;
    for (int count = 0; count < 256 && Clock::now() < end;) {
      pollfd pending[] = {{STDIN_FILENO, POLLIN, 0},
                          {listeners[0], POLLIN, 0},
                          {listeners[1], POLLIN, 0}};
      const int ready = poll(pending, 3, 100);
      if (ready < 0 && errno == EINTR) continue;
      if (ready < 0) return 1;
      if (pending[0].revents) return 0;  // Parent closes private stdin to stop.
      for (size_t i = 0; i < listeners.size(); ++i) {
        if (!(pending[i + 1].revents & POLLIN)) continue;
        const int fd = accept4(listeners[i], nullptr, nullptr, SOCK_CLOEXEC);
        if (fd < 0) return 1;
        ++count;
        if (active.load() >= 8) {
          close(fd);
          continue;
        }
        active.fetch_add(1);
        workers.emplace_back([&, fd, operations = i == 1] {
          ScopeExit close_peer([&] {
            DrainHttpClose(fd);
            close(fd);
            active.fetch_sub(1);
          });
          detail::HttpResponseContext context(fd);
          try {
            ClientLease client_lease;
            ClientIdentity identity;
            HttpBodyLease body_lease(budget);
            HttpRequestHeaders headers;
            HttpBodyStream stream;
            std::unique_ptr<FileHttpRequest> file;
            ObjectReply preparation;
            std::string method, target, body;
            int failure = 400;
            const auto admit = [&] {
              if (IsVectorBatchResource(method, target))
                context.SetResponsesView(headers.ResponsesView());
              // Only direct SDK fixture calls use this synthetic mapping.
              // Native ingress supplies the real authenticated private pair.
              if (headers.client_id.empty() && headers.gateway_token.empty()) {
                if (headers.authorization == "Bearer cpu-client-a")
                  headers.client_id = "alpha";
                else if (headers.authorization == "Bearer cpu-client-b")
                  headers.client_id = "beta";
                if (!headers.client_id.empty()) headers.gateway_token = token;
              }
              if (operations && !IsFileMetadata(method, target) &&
                  !IsContainerObservation(method, target) &&
                  !IsSkillObservation(method, target) &&
                  !(webhook && IsWebhookTarget(target) &&
                    IsApplicationObservation(method, target)) &&
                  !(evals && (IsEvalObservation(method, target) ||
                              EvalOperation(method, target).kind ==
                                  EvalRouteKind::kCancel)) &&
                  !(environment_fixture && IsWorkspaceTarget(target) &&
                    IsApplicationObservation(method, target)) &&
                  !(history_fixture && IsSessionHistoryAccess(method, target)) &&
                  !(assistant_fixture && IsAssistantObservation(method, target)) &&
                  !IsUploadCancellation(method, target) &&
                  !(vector_fixture &&
                    (IsVectorStoreObservation(method, target) ||
                     IsVectorStoreCancellation(method, target))) &&
                  !(batch_fixture && (IsBatchObservation(method, target) ||
                                      IsBatchCancellation(method, target)))) {
                failure = 404;
                return false;
              }
              if (!AdmitClientRequest(method, target, &headers, clients,
                                      &client_lease, &identity, &failure))
                return false;
              if (IsCancellationRequest(method, target))
                body_lease.SelectBudget(cancel_budget);
              if (environment_fixture && IsWorkspaceTarget(target))
                return true;
              if (history_fixture && IsSessionHistoryAccess(method, target))
                return true;
              if (assistant_fixture &&
                  (IsAssistantTarget(target) ||
                   ParseAssistantThreadRoute(target).kind !=
                       AssistantThreadRouteKind::kNone))
                return true;
              if (webhook && IsWebhookTarget(target)) return true;
              if (evals && IsEvalTarget(target)) return true;
              if (batch_fixture && IsBatchTarget(target)) return true;
              if (vector_fixture && IsVectorStoreTarget(target)) return true;
              BinaryAccess access{"client:" + std::string(identity.Id()),
                                  Clock::now() + 30s,
                                  [&] { return stopping.load(); }};
              file = std::make_unique<FileHttpRequest>(objects, access,
                                                       &body_lease);
              preparation = file->Prepare(method, target, headers.content_type,
                                          &stream, headers.accept,
                                          headers.stored_write_key,
                                          headers.sdk_retry_count != 0);
              if (!preparation.ok()) {
                failure = preparation.http_status;
                return false;
              }
              headers.body_limit =
                  std::min<uint64_t>(headers.body_limit, file->WireLimit());
              return true;
            };
            if (!ReadHttpRequest(fd, &method, &target, &body, 5000, &body_lease,
                                 &failure, &headers, admit, {}, nullptr, {},
                                 &stream)) {
              const auto* error = !preparation.ok() ? &preparation
                                  : file            ? file->UploadFailure()
                                                    : nullptr;
              if (error)
                detail::SendError(
                    fd, error->http_status, error->ClientMessage(), {},
                    error->ClientCode(), error->value.GetString("param"),
                    error->value.GetString("allow"));
              else
                detail::SendError(fd, failure, "Fixture transport rejected", {},
                                  headers.error_code);
              return;
            }
            if (file) {
              file->Serve(fd);
            } else {
              ObjectReply reply;
              if (evals && IsEvalTarget(target)) {
                const StateAccess access{"client:" + std::string(identity.Id()),
                                         Clock::now() + 30s,
                                         [&] { return stopping.load(); }};
                const auto base = EvalReportBase(headers, identity.Scoped(),
                                                 headers.host, {});
                reply = HandleEval(
                    objects, access, method, target, body, nullptr, base, nullptr,
                    {headers.stored_write_key, headers.sdk_retry_count != 0});
                const auto kind = EvalOperation(method, target).kind;
                if (method == "POST" && kind == EvalRouteKind::kRuns &&
                    (reply.http_status == 201 || reply.commit_unknown))
                  evals->Wake();
                if (reply.ok() && kind == EvalRouteKind::kReport) {
                  detail::SendSimple(fd, 200, "OK", reply.value.str,
                                     "text/html; charset=utf-8");
                  return;
                }
                if (reply.ok()) {
                  detail::SendSimple(fd, reply.http_status,
                                     reply.http_status == 201 ? "Created" : "OK",
                                     OutputJson(reply.value), "application/json");
                  return;
                }
              } else if (webhook && IsWebhookTarget(target)) {
                const StateAccess access{"client:" + std::string(identity.Id()),
                                         Clock::now() + 30s,
                                         [&] { return stopping.load(); }};
                reply = HandleWebhook(objects, access, &*webhook, method,
                                      target, body);
              } else if (environment_fixture || history_fixture) {
                if (!headers.agents_beta) {
                  detail::SendError(fd, 400,
                                    "Agents require OpenAI-Beta agents=v1", {},
                                    "beta_required", "OpenAI-Beta");
                  return;
                }
                const StateAccess access{"client:" + std::string(identity.Id()),
                                         Clock::now() + 30s,
                                         [&] { return stopping.load(); }};
                if (history_fixture) {
                  ServeAgentSession(fd, objects, clients, nullptr, method,
                                    target, body, {}, access,
                                    headers.sdk_retry_count != 0);
                  return;
                }
                if (IsEnvironmentTemplateTarget(target)) {
                  reply = HandleEnvironmentTemplate(objects, method, target,
                                                    body, access);
                } else {
                  reply = HandleHostedEnvironment(
                      objects, method, target, body, access,
                      headers.agent_event_key, false, headers.sdk_retry_count != 0);
                }
                if (reply.ok()) {
                  const auto reason =
                      reply.http_status == 201 ? "Created" : "OK";
                  detail::SendSimple(fd, reply.http_status, reason,
                                     OutputJson(reply.value),
                                     "application/json");
                  return;
                }
              } else if (assistant_fixture) {
                if (!headers.assistants_beta) {
                  detail::SendError(fd, 400,
                                    "Assistants require OpenAI-Beta assistants=v2",
                                    {}, "beta_required", "OpenAI-Beta");
                  return;
                }
                StateAccess access{"client:" + std::string(identity.Id()),
                                   Clock::now() + 30s,
                                   [&] { return stopping.load(); }};
                ChatPlanConfig config;
                config.model = "qwen3.8-flash-next";
                reply = IsAssistantTarget(target)
                            ? HandleAssistantRegistry(objects, method, target,
                                                      body, config, access, false)
                            : HandleAssistantThreads(objects, method, target,
                                                     body, access, false);
              } else if (vector_fixture && ParseVectorStoreRoute(target).kind ==
                                        VectorStoreRouteKind::kSearch) {
                ClientRateLease rate;
                ActualUsageCounter usage;
                VectorNativeSearchCallbacks callbacks;
                callbacks.encode = [](auto text, const auto& control,
                                        auto* output) {
                  return EncodeVectorText(
                      text,
                      [](auto source, auto* tokens) {
                        for (unsigned char c : source) tokens->push_back(c);
                        return q4t::Status{};
                      },
                      [](uint32_t token, auto* piece) {
                        *piece = std::string(1, static_cast<char>(token));
                        return q4t::Status{};
                      }, control, output);
                };
                callbacks.embed = [](const auto& tokens, auto* output) {
                  output->committed_input = tokens.size();
                  output->hidden.assign(1024, 0);
                  output->hidden[0] = 0x3f80;
                  return ObjectReply{};
                };
                callbacks.rewrite = [&](const auto& plan, auto& account,
                                         auto* output) {
                  using namespace object_detail;
                  auto admitted = account.ReservePrompt(10);
                  if (!admitted.ok()) return admitted;
                  if (!account.StartStep())
                    throw std::runtime_error("CPU rewrite owner missing");
                  account.ObserveOutput(3);
                  usage.Merge(ActualUsage{10, 3});
                  Json input;
                  if (!Parse(plan.request.GetArray("messages")->array[1]
                                 .GetString("content"), &input))
                    throw std::runtime_error("CPU rewrite JSON missing");
                  *output = {
                      OutputJson(Object({{"queries", *input.Find("query")}})),
                      "stop"};
                  return ObjectReply{};
                };
                reply = HandleVectorSearchRequest(
                    objects, clients, true, method, target, body, identity,
                    {"client:" + std::string(identity.Id()), Clock::now() + 30s,
                     [&] { return stopping.load(); }}, rate, usage, callbacks);
              } else {
                reply = vector_fixture
                  ? HandleVectorStoreRequest(
                      objects, clients, true, method, target, body, identity,
                      {"client:" + std::string(identity.Id()), Clock::now() + 30s,
                       [&] { return stopping.load(); }},
                      UsesPluralVectorBatch(headers.sdk_language,
                                            headers.legacy_sdk_version),
                      headers.sdk_retry_count != 0)
                  : HandleBatchRequest(
                        objects, batches.get(), method, target, body, identity,
                        {"client:" + std::string(identity.Id()),
                         Clock::now() + 30s, [&] { return stopping.load(); }},
                        headers.sdk_retry_count != 0, headers.stored_write_key);
              }
              if (reply.ok())
                detail::SendSimple(fd, 200, "OK", OutputJson(reply.value),
                                   "application/json");
              else
                detail::SendError(fd, reply.http_status, reply.ClientMessage(),
                                  {}, reply.ClientCode(),
                                  reply.value.GetString("param"),
                                  reply.value.GetString("allow"));
            }
          } catch (const std::exception&) {
            detail::SendExceptionResponse(fd, *context.State());
          }
        });
      }
    }
    return 2;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "Files fixture: %s\n", error.what());
    return 1;
  }
}
