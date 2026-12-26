// Private, manual adapter. No session, grant, GPU access or live writer.
#include <unistd.h>

#include <iostream>

#include "managed_fingerprint.h"
#include "native_managed_selection.h"
#include "native_recovery.h"
#include "native_selection.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using managed::PublishedInputs;

template <typename F>
void Reject(F work) {
  try {
    work();
  } catch (const std::exception&) {
    return;
  }
  throw std::runtime_error("unexpected acceptance");
}

void Resume() {
  std::string line;
  std::cout << "paused" << std::endl;
  Check(bool(std::getline(std::cin, line)) && line == "resume", "handshake");
}

void Run(char** argv) {
  auto root = recovery::StateRoot(argv[5]);
  auto run = recovery::StateRoot(argv[6]);
  managed::Source source{argv[1], argv[2], argv[3],    argv[4],
                         argv[5], argv[6], root.Get(), run.Get()};
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "fixture identity");
  const auto actor = self.identity;
  const std::string mode = argv[7];
  if (mode == "unselected") {
    Reject([&] { PublishedInputs::Prepare(source, actor, 1); });
    return;
  }
  auto owner = PublishedInputs::Prepare(source, actor, 1);
  const auto binding = owner.Binding();
  auto reopen = [&](const auto& seal) {
    return PublishedInputs::Prepare(source, actor, 2, seal);
  };
  if (mode == "swapped-directory") {
    Resume();
    auto changed = recovery::StateRoot(source.directory);
    source.directory_fd = changed.Get();
    Reject([&] { reopen(binding); });
    return;
  }
  auto controller = reopen(binding);
  Check(controller.Binding() == binding, "reopen");
  const profiles::Binding b{source.state, source.service, controller.Profiles(),
                            root.Get()};
  const Json policy = profiles::SelectionLease(b).Current();
  const auto generation = Integer(policy, "completed_generation") + 1;
  profiles::Decision decision{true, profiles::LaunchProfile(policy),
                              "qualified_capacity"};
  auto preflight = [&] { return decision; };
  auto submit = [&](const PublishedInputs::Visitor& visit) {
    return controller.WithLaunch(generation, policy, preflight, {}, visit);
  };
  int visits = 0;
  std::string bytes, command;
  auto visit = [&](const managed::Launch& launch, const auto& verify) {
    Check(verify() && launch.generation == generation, "verify");
    if (mode == "accepted") Resume();
    if (++visits == 1) {
      bytes = launch.policy;
      command = Fingerprint(launch.args);
      return false;
    }
    Check(launch.policy == bytes && Fingerprint(launch.args) == command,
          "deferred inputs changed");
    return true;
  };
  decision.ready = false;
  Check(!submit(visit) && !visits, "denied preflight reached visitor");
  decision.ready = true;
  if (mode == "change-preflight") {
    bool revoked = false;
    Reject([&] {
      submit([&](const auto& launch, const auto& verify) {
        visit(launch, verify);
        decision.ready = false;
        revoked = !verify();
        decision = {true, "light", "resume_light"};
        return verify();
      });
    });
    Check(visits == 1 && revoked, "preflight visitor");
    return;
  }
  if (mode == "change-before-exec") {
    Reject([&] {
      submit([&](const auto& launch, const auto& verify) {
        visit(launch, verify);
        Resume();
        return verify();
      });
    });
    Check(visits == 1, "no visitor");
    return;
  }
  if (mode == "ambiguous") {
    Reject([&] {
      submit([&](const auto&, const auto&) -> bool {
        ++visits;
        throw std::runtime_error("lost reply");
      });
    });
    Reject([&] { submit(visit); });
    Check(visits == 1, "ambiguous retry");
    return;
  }
  Check(!submit(visit) && visits == 1, "defer");
  if (mode == "retarget") {
    decision = {true, "light", "resume_light"};
    Reject([&] { submit(visit); });
    Check(visits == 1, "retargeted preflight");
    return;
  }
  if (mode == "wrong-generation") {
    Reject([&] {
      controller.WithLaunch(generation + 1, policy, preflight, {}, visit);
    });
    Check(visits == 1, "retargeted");
    return;
  }
  if (mode == "wrong-migration") {
    managed_limits::Migration migration{w::Object({}), {}};
    Reject([&] {
      controller.WithLaunch(generation, policy, preflight, migration, visit);
    });
    Check(visits == 1, "rebound migration");
    return;
  }
  Check(mode == "accepted", "unexpected mode");
  Resume();
  for (int i = 0; i < 4; ++i) {
    auto wrong = binding;
    if (!i) wrong.publication = Digest("old revision");
    if (i == 1) wrong.gateway = Digest("old gateway");
    if (i == 2) ++wrong.inode;
    if (i == 3) ++wrong.device;
    Reject([&] { reopen(wrong); });
  }
  Reject(
      [&] { controller.WithLaunch(generation, Json{}, preflight, {}, visit); });
  Check(submit(visit) && visits == 2, "retry");
  Resume();
  Reject([&] { submit(visit); });
  std::cout << command << std::endl;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 8) return 2;
  try {
    Run(argv);
    return 0;
  } catch (const std::exception&) {
    return 1;
  }
}
