// In-memory changes after both real packages have been read. Never modify a
// live manifest, key, model, policy, indirect file or accepted decision.
#include <iostream>

#include "native_registration.h"

namespace {
using namespace q4t::service::native;
using namespace q4t::service::native::registration;
void Match(int argc, char** argv) {
  Check(argc == 8, "qualified pair and permit digests required");
  Request req{};
  req.offline = true;
  req.model = argv[1];
  req.package = argv[2];
  req.manifest = argv[3];
  auto load = [&](int index) {
    return Bundle(req, Object({{"package", String(argv[index])},
                               {"manifest_sha256", String(argv[index + 1])}}));
  };
  const auto primary = load(2);
  const auto backup = load(4);
  Check(Digest(Canonical(AutomaticPermit(primary, backup))) == argv[6] &&
            Digest(Canonical(AutomaticPermit(backup, primary))) == argv[7],
        "permit parity");
  Check(primary.interruption == 3 && backup.interruption == 3, "live evidence");
  size_t denied = 0;
  auto reject = [&](auto mutate) {
    auto copy = backup;
    mutate(copy);
    try {
      AutomaticPermit(primary, copy);
    } catch (const std::runtime_error&) {
      ++denied;
      return;
    }
    throw std::runtime_error("changed contract accepted");
  };
  for (auto key : {"resource_mode", "lock_path", "tls_configuration",
                   "quota_enforced", "recovery_profile_policy", "model_assets"})
    reject([&](Bundle& b) { Set(b.manifest, key, String("changed")); });
  for (auto key : {"model_files", "settings", "model_dir", "live_workers",
                   "live_transport", "client_policy"})
    reject([&](Bundle& b) { Set(b.engine, key, String("changed")); });
  for (auto key : {"access_program_policy", "file_input_policy", "mcp_policy",
                   "web_policy", "shell_network_policy", "webhook_policy"})
    reject([&](Bundle& b) {
      Check(!b.engine.Has(key), "expected absent option");
      b.engine.object.emplace_back(key, Boolean(true));
    });
  reject([](Bundle& b) {
    auto files = Member(b.engine, "files");
    files.object.emplace_back("web-policy.json", String(std::string(64, '4')));
    Set(b.engine, "files", files);
  });
  reject([](Bundle& b) {
    auto files = Member(b.manifest, "files");
    Set(files, "gateway-policy.json", String(std::string(64, '4')));
    Set(b.manifest, "files", files);
  });
  reject([](Bundle& b) {
    auto registry = Member(b.manifest, "recovery_profiles");
    Set(registry, "profiles", Object({}));
    Set(b.manifest, "recovery_profiles", registry);
  });
  reject([](Bundle& b) {
    auto registry = Member(b.manifest, "recovery_profiles");
    auto identity = Member(registry, "identity");
    Set(identity, "native_embedding", Json{});
    Set(registry, "identity", identity);
    Set(b.manifest, "recovery_profiles", registry);
  });
  reject([](Bundle& b) { b.capabilities = std::string(64, 'e'); });
  reject([](Bundle& b) { b.interruption = 1; });
  reject([](Bundle& b) { b.interruption = 2; });
  reject([](Bundle& b) { b.limits = Json{}; });
  reject([](Bundle& b) { b.access = Json{}; });
  std::cout << "{\"directions\":2,\"denied\":" << denied << "}\n";
}
}  // namespace
int main(int argc, char** argv) {
  try {
    Match(argc, argv);
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
