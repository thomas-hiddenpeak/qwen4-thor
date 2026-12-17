#include "q4t/server/agent_session.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/output_schema.h"
#include "src/server/agent_artifact_internal.h"

#include <chrono>
#include <cstdio>
#include <ctime>
#include <stdexcept>
#include <string>

namespace {
using namespace q4t::server;
using q4t::io::Json;
using namespace std::chrono_literals;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("agent fixture JSON");
  return value;
}
}  // namespace

int SeedWorkspace(const std::string& directory) {
  ObjectStoreOptions options;
  options.directory = directory;
  ObjectStore db(options);
  StateAccess owner{"client:alpha", std::chrono::steady_clock::now() + 10s, {}};
  ChatPlanConfig config;
  config.model = "cpu";
  ResponsesExecution idle(db);
  auto created = PrepareAgentSessionExecution(
      db, Parse(R"({"agent":{"model":"cpu"},"environment":{
       "type":"openai_hosted","files":[
       {"type":"inline","path":"/workspace/outputs/record","data":"cTR0"}]}})"),
      config, owner, std::time(nullptr), idle);
  if (!created.ok() || idle.Prepared()) return 1;
  auto session = created.value.GetString("id");
  auto event = Parse(R"({"events":[{"type":"agent.session.input.message",
      "input":[{"role":"user","content":[{"type":"input_text","text":"read"}]}]}]})");
  ResponsesExecution run(db);
  bool replay = false;
  auto ready = PrepareAgentSessionEvents(db, session, event, "first", config,
                                         owner, run, &replay);
  if (!ready.ok() || replay) return 2;
  run.BindBackgroundControl(std::make_shared<RequestControl>(
      run.Id(), "", std::chrono::steady_clock::now() + 5s));
  std::string wire;
  if (!run.Begin(&wire).ok() || !run.StartRunning(&wire).ok() ||
      !run.Finish(false, 0, {4, 0, 0, 0}, std::time(nullptr), &wire).ok())
    return 3;
  bool sent = false;
  auto artifacts = agent_detail::HandleArtifacts(db, owner,
      {AgentSessionRouteKind::kArtifacts, session, {}, {}}, "GET", Parse("{}"),
      -1, &sent);
  if (!artifacts.ok() || artifacts.value.GetArray("data")->array.size() != 1)
    return 4;
  const auto& file = artifacts.value.GetArray("data")->array.at(0);
  std::puts(OutputJson(file).c_str());
  return 0;
}
