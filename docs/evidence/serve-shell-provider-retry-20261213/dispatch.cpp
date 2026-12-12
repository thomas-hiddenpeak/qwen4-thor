// Deterministic model-tool deltas enter the same Responses executor as Chat.
#include <chrono>
#include <cstdio>
#include <stdexcept>

#include "object_protocol.h"
#include "q4t/server/containers.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_input.h"
#include "q4t/server/responses_program.h"
#include "q4t/server/shell_network.h"
#include "q4t/server/tool_result_schema.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using Clock = std::chrono::steady_clock;

void Check(const ObjectReply& reply) {
  if (!reply.ok()) throw std::runtime_error(std::string(reply.ClientCode()));
}

void Refused(const ObjectReply& reply) {
  if (reply.http_status != 502 || reply.ClientCode() != "shell_resource_failed" ||
      !reply.value.GetBool("suppress_automatic_retry"))
    throw std::runtime_error("Missing provider rejection hint: " + reply.code);
}

Json Run(const std::string& policy_file, const std::string& state) {
  auto policy = std::make_shared<ShellNetworkPolicy>();
  if (!LoadShellNetworkPolicy(policy_file, policy.get()))
    throw std::runtime_error("Invalid fixture policy");
  ObjectStoreOptions options;
  options.directory = state;
  ObjectStore objects(options);
  StateAccess access{"client:alpha", Clock::now() + std::chrono::seconds(25), {}};
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  config.shell_network = policy;
  Json create = Object({{"name", String("project-record")},
                        {"network_policy", Object({
                            {"type", String("allowlist")},
                            {"allowed_domains", Array({String(policy->host)})}})}});
  auto opened = HandleContainers(objects, access, "POST", "/v1/containers",
                                 OutputJson(create));
  Check(opened);
  const auto id = opened.value.GetString("id");
  const auto env = Object({{"type", String("container_reference")},
                           {"container_id", String(id)}});
  const auto action = Object({{"commands", Array({String(
      "printf pending > partial.txt; curl -fsS " + policy->endpoint)})}});
  const auto publish = [](const std::string&) { return true; };
  Json receipt = Array();
  for (bool program : {false, true}) {
    const std::string label = program ? "program" : "direct";
    Json tools = Array();
    if (program)
      tools.array.push_back(Object({{"type", String("programmatic_tool_calling")}}));
    tools.array.push_back(Object({{"type", String("shell")}, {"environment", env},
        {"allowed_callers", Array({String(program ? "programmatic" : "direct")})}}));
    auto request = Object({{"input", String("Read the project record")},
                           {"max_output_tokens", Number(128)}, {"tools", tools}});
    ResponsesExecution run(objects);
    Check(run.Prepare(request, config, access, 42));
    std::string wire;
    Check(run.Begin(&wire));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.tool_start = true;
    auto args = program ? Object({{"code", String("const r=await tools.shell(" +
                                OutputJson(action) + "); text(r.output[0].stdout);")}}) : action;
    delta.call = {0, "call_" + label, program ? kResponsesProgramModelName : kShellToolName,
                  OutputJson(args), false};
    if (!run.Append(delta, "null", &wire)) throw std::runtime_error("Tool delta");
    bool waiting = false;
    Refused(program ? run.RunPrograms(1, &waiting, publish) : run.RunShell(1, publish));
    receipt.array.push_back(String(label));
    if (program) {
      Json prefix = Array();
      const auto response = run.PublicResponse();
      const auto* saved = response.GetArray("output");
      if (!saved) throw std::runtime_error("Missing saved output");
      for (const auto& item : saved->array) {
        const auto type = item.GetString("type");
        if (type == "program" || type == "shell_call") prefix.array.push_back(item);
      }
      if (prefix.array.size() != 2) throw std::runtime_error("Missing saved calls");
      Set(&request, "input", prefix);
      ResponsesExecution resumed(objects);
      Check(resumed.Prepare(request, config, access, 43));
      if (!resumed.PendingProgramResume()) throw std::runtime_error("Resume");
      Check(resumed.Begin(&wire));
      Refused(resumed.RunPrograms(0, &waiting, publish));
      receipt.array.push_back(String("resume"));
    }
  }
  const auto path = "/v1/containers/" + id;
  auto files = HandleContainers(objects, access, "GET", path + "/files", "");
  Check(files);
  if (!files.value.GetArray("data")->array.empty())
    throw std::runtime_error("Partial file committed");
  Check(HandleContainers(objects, access, "DELETE", path, ""));
  return Object({{"rejected", receipt}, {"rolled_back_files", files.value}});
}
}  // namespace

int main(int argc, char** argv) {
  for (auto enter : {MaybeRunObjectWorker, MaybeRunProgramWorker,
                     MaybeRunToolResultWorker, MaybeRunShellResourceWorker}) {
    const int status = enter(argc, argv);
    if (status >= 0) return status;
  }
  if (argc != 3) return 2;
  try {
    std::puts(OutputJson(Run(argv[1], argv[2])).c_str());
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "%s\n", error.what());
    return 1;
  }
}
