// Manual host-only adapter. Only digests and fixed test markers leave it.
#include <unistd.h>

#include <iostream>

#include "managed_fingerprint.h"
#include "native_managed_inputs.h"
#include "native_recovery.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;

template <typename F>
void Reject(F work) {
  try {
    work();
  } catch (const std::exception&) {
    return;
  }
  throw std::runtime_error("unexpected acceptance");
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
  if (mode == "wrong-state") source.state_fd = run.Get();
  if (mode == "wrong-run") source.directory_fd = root.Get();
  auto first = managed::Inputs::Prepare(source, actor, 1);
  const auto digest = first.GatewayDigest();
  std::cout << digest << std::endl;
  std::string command;
  Check(bool(std::getline(std::cin, command)) && command == "prepare",
        "fixture handshake");
  if (mode == "repeat") {
    managed::Inputs::Prepare(source, actor, 1);
    return;
  }
  if (mode == "wrong-service")
    source.service = "00000000-0000-4000-a000-000000000001";
  if (mode == "replace-state" || mode == "replace-run" ||
      mode == "stale-input") {
    first.Model(1, first.Plan().primary_sha);
    return;
  }
  auto resumed = managed::Inputs::Prepare(
      source, actor, 2, mode == "wrong-digest" ? Digest("wrong") : digest);
  Check(resumed.GatewayDigest() == digest, "gateway digest");
  const auto& plan = resumed.Plan();
  Reject([&] { resumed.Model(0, plan.primary_sha); });
  Reject([&] { resumed.Model(1, Digest("wrong profile")); });
  const auto one = resumed.Model(1, plan.primary_sha);
  Reject([&] { resumed.Model(1, plan.light_sha); });
  Reject([&] { first.Model(1, plan.primary_sha); });
  const auto two = resumed.Model(2, plan.light_sha);
  Check(one.probe.path == source.package + "/bin/q4t-cuda-probe" &&
            two.probe.path == one.probe.path &&
            one.probe.sha256 == Hash(one.probe.path) &&
            two.probe.sha256 == one.probe.sha256,
        "probe identity");
  Check(one.faults.engine == plan.engine && two.faults.engine == plan.engine &&
            one.faults.ple != two.faults.ple &&
            one.faults.cuda != two.faults.cuda &&
            one.faults.deadline != two.faults.deadline,
        "fault keys must identify the selected profile");
  Check(one.generation == 1 && two.generation == 2 && one.policy != two.policy,
        "generation mismatch");
  std::cout << Fingerprint(one.args) << '\n' << Fingerprint(two.args) << '\n';
  std::cout << one.faults.ple << '\n' << one.faults.cuda << '\n'
            << one.faults.deadline << '\n';
  std::cout << two.faults.ple << '\n' << two.faults.cuda << '\n'
            << two.faults.deadline << '\n';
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
