// Included only by the explicit manual test target. Supply the fixture
// launch settings and provide a bounded rendezvous for the stop ordering.
void WaitForWithdrawal(const Config& config) {
  const auto run = std::filesystem::path(config.controller.at(2)).parent_path();
  const auto deadline = Now() + 2 * kSecond;
  while (!std::filesystem::exists(run / "withdrawn") && Now() < deadline)
    usleep(1000);
}

Config SessionConfig(int argc, char** argv) {
  namespace n = s::native;
  Require(argc == 11, "fixture arguments");
  s::ProcessRecord self, launcher;
  Require(s::ReadProcess(getpid(), &self).ok() &&
              s::ReadProcess(getppid(), &launcher).ok(),
          "fixture parent");
  const auto plan =
      n::gateway::ReadPlan(argv[2], argv[3], argv[4], self.identity, 1);
  Config input;
  input.domain = s::JournalDomain::kManagedCore;
  input.directory = plan.state;
  input.service_id = plan.service;
  input.boot_id = n::SystemId("boot_id");
  input.quota_enforced = input.usage_handoff = true;
  input.lease_path = argv[5];
  input.lease_fd = n::Number(argv[6], 1000000);
  input.native_instance_fd = n::Number(argv[7], 1000000);
  Require(input.lease_fd >= 3 && input.native_instance_fd >= 3 &&
              input.lease_fd != input.native_instance_fd,
          "fixture custody");
  input.launcher = launcher.identity;
  input.controller = {"/proc/self/exe", "--session-child", argv[2], argv[3],
                      argv[8],          argv[9],           argv[10]};
  input.gateway = {
      "/proc/self/exe", "--managed-gateway", n::Hash("/proc/self/exe"),
      argv[3],          "--config",          argv[2]};
  input.term_ns = 9 * kSecond;
  input.kill_ns = 3 * kSecond;
  return input;
}
