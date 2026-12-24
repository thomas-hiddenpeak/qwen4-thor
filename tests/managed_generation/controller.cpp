// Manual isolated controller probe. This private socket is owned by the
// harness. Real engines require the inherited development GPU lease.
#include <poll.h>
#include <signal.h>
#include <unistd.h>

#include <iostream>
#include <stdexcept>

#include "native_generation.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;

struct Model {
  ChildProcess child;

  bool Stop() {
    if (child.pidfd.Get() < 0) return true;
    const int fd = child.pidfd.Get();
    bool done = false;
    int code = -1;
    for (int signal : {SIGTERM, SIGKILL}) {
      SignalProcess(fd, signal);
      pollfd p{fd, POLLIN, 0};
      if (poll(&p, 1, signal == SIGTERM ? 30000 : 3000) > 0 &&
          ReapProcess(fd, &done, &code).ok() && done) {
        child = {};
        return signal == SIGTERM;
      }
    }
    return false;
  }
  ~Model() { Stop(); }
};

int Run(int channel) {
  const auto in = Receive(channel, 3000);
  const auto id = Text(in, "service");
  const auto engine = Text(in, "engine");
  const auto raw = Text(in, "raw");
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "self");
  const auto plan = gateway::ReadPlan(Text(in, "file"), Text(in, "digest"), id,
                                      self.identity, 1);
  Check(Hash(engine) == plan.engine, "wrong engine");
  const auto generation = Integer(in, "generation");
  const bool real = profiles::Flag(in, "real");
  const auto dir = plan.directory;
  const std::vector<std::string> env{
      "PATH=/nonexistent",
      "HOME=" + dir,
      "LANG=C.UTF-8",
      "Q4T_SERVICE_ID=" + id,
      "Q4T_MODEL_GENERATION=" + std::to_string(generation),
      "Q4T_CONTROLLER_GENERATION=1",
      "Q4T_MANAGED_STARTUP_STATUS=1",
      "Q4T_POLICY_PARENT_PID=" + std::to_string(getpid()),
      "Q4T_POLICY_PARENT_START=" + std::to_string(self.identity.start_ticks),
      "Q4T_MANAGED_CLIENT_TICKET_KEY_FILE=" + plan.state + "/chatkit-signing-" +
          id + ".key"};
  std::vector<std::string> args;
  std::vector<int> inherit;
  if (real) {
    const int lease = Integer(in, "lease_fd");
    const auto path = Text(in, "lease");
    Check(CheckInheritedLease(lease, path).ok() && RecoveryClear(path),
          "GPU lease");
    inherit.push_back(lease);
    Settings settings;
    settings.engine = engine;
    settings.model = Text(in, "model");
    settings.port = plan.entry.config.backend;
    settings.operations = plan.entry.config.operations;
    settings.policy_path = dir + "/client.json";
    settings.policy_sha256 = Digest(raw);
    settings.capacity = plan.primary;
    args = ModelArguments(settings);
  } else {
    args = {engine, "-IBu", Text(in, "fixture"), "--backend", dir};
  }
  Model model;
  Check(SpawnProcess(args, env, inherit, &model.child).ok(), "spawn");
  const auto who = model.child.identity;
  Send(channel, Object({{"pid", Unsigned(who.pid)},
                        {"start_ticks", Unsigned(who.start_ticks)}}));
  generation::Activation activation(plan);
  uint64_t gate = 0;
  for (;;) {
    auto cmd = Receive(channel, 400000);
    const auto op = Text(cmd, "op");
    Json reply;
    bool dead = false;
    Check(ProcessExited(model.child.pidfd.Get(), &dead).ok(), "pidfd");
    if (op == "stop") {
      Send(channel, Boolean(model.Stop()));
      return 0;
    }
    if (op == "begin") {
      bool ok = true;
      const auto fault = cmd.GetString("fault");
      auto owner = who;
      if (fault == "owner") ++owner.start_ticks;
      const auto deadline = Now() + Integer(cmd, "delay_ns");
      try {
        activation.Begin(
            generation, owner, raw + (fault == "raw" ? " " : ""),
            fault == "capacity" ? plan.light_sha : plan.primary_sha, deadline);
        gate = deadline;
      } catch (...) {
        ok = false;
      }
      reply = Object({{"ok", Boolean(ok)}, {"dead", Boolean(dead)}});
    } else if (op == "step") {
      activation.Step(!cmd.GetBool("hold_io"));
      reply = Object({{"checked", Boolean(activation.Checked())},
                      {"ready", Boolean(activation.Ready())},
                      {"failed", Boolean(activation.Failed())},
                      {"sealed", Boolean(activation.Sealed())},
                      {"gate", Boolean(Now() >= gate)},
                      {"dead", Boolean(dead)}});
      if (activation.Checked()) {
        const auto result = activation.CheckResult();
        reply.object.emplace_back("prompt", Unsigned(result.prompt));
        reply.object.emplace_back("completion", Unsigned(result.completion));
        reply.object.emplace_back("refusal", Boolean(result.refusal));
      }
      if (activation.Ready())
        reply.object.emplace_back("proof", activation.PrivateProof());
      else {
        bool denied = false;
        try {
          activation.PrivateProof();
        } catch (...) {
          denied = true;
        }
        Check(denied, "unexpected proof");
      }
    } else if (op == "freeze") {
      reply = Boolean(activation.Freeze());
    } else if (op == "detach") {
      reply = Boolean(activation.Detach());
    } else {
      return 2;
    }
    Send(channel, reply);
  }
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  try {
    return Run(q4t::service::native::Number(argv[1], 1000000));
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
