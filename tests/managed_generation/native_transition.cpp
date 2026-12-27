// Manual Thor L2. No device state writes or model starts. All approval
// fixtures must live in an isolated mount namespace.
#ifdef NDEBUG
#error "The transition contract requires assertions"
#endif
#include <array>
#include <cassert>
#include <iostream>
#include <string>

#include "native_approval.h"
#include "native_version_history.h"

namespace q4t::service::native::registration {
Bundle Load(std::string path, std::string pin, std::string model) {
  Request req{};
  req.package = path;
  req.manifest = pin;
  req.model = model;
  req.offline = true;
  return Bundle(req, Object({{"package", String(path)},
                             {"manifest_sha256", String(pin)}}));
}
template <class F>
void Refused(F callback) {
  try {
    callback();
  } catch (const std::exception&) {
    return;
  }
  assert(false && "accepted invalid transition");
}

void VerifyDirection(char** argv, size_t role, const std::string& boot) {
  Request req{};
  req.offline = true;
  req.id = "72846826-17f3-4385-ba81-b8b4254483db";
  req.model = argv[1];
  req.package = argv[6 + role * 2];
  req.manifest = argv[7 + role * 2];
  req.fallback = argv[8 - role * 2];
  req.fallback_manifest = argv[9 - role * 2];
  req.fallback_release = argv[12 - role * 2];
  req.fallback_hash = argv[13 - role * 2];
  const auto expected = ReadApproval(req.manifest);
  assert(expected.release == argv[11 + role * 2]);
  req.release_hash = expected.release;
  const auto snapshot =
      Object({{"manifest_sha256", String(req.manifest)},
              {"service_release_sha256", String(req.release_hash)}});
  CheckApprovedRoot(snapshot, req.manifest);
  CheckUpgrade(req, argv[3]);
  CheckUpgrade(req, argv[5]);
  Refused([&] { CheckUpgrade(req, ""); });
  Refused([&] { CheckUpgrade(req, std::string(kRev794)); });
  Refused([&] { CheckApprovedRoot(snapshot, req.fallback_manifest); });
  auto bad = snapshot;
  Set(bad, "service_release_sha256", String(req.fallback_hash));
  Refused([&] { CheckApprovedRoot(bad, req.manifest); });
  Request mismatch = req;
  mismatch.release_hash = req.fallback_hash;
  Refused([&] { CheckUpgrade(mismatch, argv[3]); });
  mismatch = req;
  mismatch.fallback_hash = req.release_hash;
  Refused([&] { CheckUpgrade(mismatch, argv[5]); });
  mismatch = req;
  mismatch.fallback_manifest = req.manifest;
  Refused([&] { CheckUpgrade(mismatch, argv[5]); });
  const auto row = versions::detail::Prepare(req, boot);
  const auto pair = versions::detail::Qualify(row, req);
  assert(Sha(Member(pair, "primary"), "engine_sha256") !=
         Sha(Member(pair, "fallback"), "engine_sha256"));
  for (auto key : {"qualification_sha256", "compatibility_sha256"}) {
    auto bad = row;
    auto registry = Member(row, "registry");
    Set(registry, key, String(std::string(64, 'e')));
    Set(bad, "registry", registry);
    Refused([&] { versions::detail::Qualify(bad, req); });
  }
  auto wrong = req;
  wrong.fallback_manifest = req.manifest;
  Refused([&] { versions::detail::Prepare(wrong, boot); });
  wrong = req;
  wrong.fallback_hash = expected.release;
  Refused([&] { versions::detail::Prepare(wrong, boot); });
  wrong = req;
  wrong.fallback_release = argv[10 + role * 2];
  Refused([&] { versions::detail::Prepare(wrong, boot); });
}

int Test(int argc, char** argv) {
  if (argc == 4 && std::string_view(argv[1]) == "--probe") {
    ReadApproval(argv[2], argv[3]);
    return 0;
  }
  assert(argc == 10 || argc == 14);
  const bool approved = argc == 14;
  const auto data =
      Decode(std::string(std::istreambuf_iterator<char>(std::cin), {}));
  const auto& source = Member(data, "profile-selection");
  const auto& clients = Member(data, "client-access");
  const auto& quotas = Member(data, "client-limits");
  std::array<Bundle, 4> all{
      Load(argv[2], argv[3], argv[1]), Load(argv[4], argv[5], argv[1]),
      Load(argv[6], argv[7], argv[1]), Load(argv[8], argv[9], argv[1])};
  profiles::CheckBindings(source, all.front().bindings);
  auto exact = [](const Json& value, const Bundle& old, const Bundle& next) {
    auto target = Rebind(value, old.bindings, next.bindings);
    auto expected = value;
    Set(expected, "registry_sha256", Member(next.bindings, "registry_sha256"));
    Set(expected, "revision", Unsigned(Integer(value, "revision") + 1));
    assert(Same(target, expected));
    return target;
  };
  Request publish{};
  assert(!CheckPublication(publish, all[2], all[2]));
  publish.revision = 2;
  for (size_t i : {2, 3}) {
    for (const auto& rollback : {std::string(), std::string(64, 'e')}) {
      publish.rollback = rollback;
      // Publish, retained rollback and their identical replays all enter
      // this check before applying the saved intent or its target.
      Refused([&] { CheckPublication(publish, all[i], all[5 - i]); });
    }
  }
  publish.rollback.clear();
  Refused([&] { CheckPublication(publish, all[2], all[2]); });
  if (approved) {
    publish.release_hash = argv[11];
    assert(CheckPublication(publish, all[2], all[2]));
    publish.cycle = "c076cdad-ea7b-46b3-b8fa-bcfb0da4d7dd";
    Refused([&] { CheckPublication(publish, all[2], all[3]); });
    publish.release_hash = argv[13];
    assert(CheckPublication(publish, all[2], all[3]));
    publish.rollback = std::string(64, 'e');
    assert(CheckPublication(publish, all[2], all[3]));
    assert(CheckPublication(publish, all[0], all[3]));
    assert(!CheckPublication(publish, all[3], all[0]));
  }
  std::cout << "publication refusals " << (approved ? 6 : 5) << std::endl;
  int checked = 0, refused = 0, failures = 0;
  for (auto& item : all) {
    item.Clients(clients, quotas);
    assert(Same(item.access, all.front().access));
    assert(Same(item.limits, all.front().limits));
    for (auto key :
         {"model_assets", "repository", "lock_path", "tls", "tls_configuration",
          "recovery_profile_policy", "resource_mode",
          "require_hard_memory_limit", "quota_enforced"})
      assert(
          Same(Member(item.manifest, key), Member(all.front().manifest, key)));
    for (auto key : {"model_files", "model_dir", "settings", "live_transport",
                     "client_policy"})
      assert(Same(Member(item.engine, key), Member(all.front().engine, key)));
  }
  for (size_t i = 0; i < 4; ++i) {
    const auto here = i ? exact(source, all[0], all[i]) : source;
    for (size_t j = 0; j < 4; ++j) {
      if (i == j) continue;
      auto next = exact(here, all[i], all[j]);
      auto back = exact(next, all[j], all[i]);
      assert(Integer(back, "revision") == Integer(here, "revision") + 2);
      auto again = i ? exact(back, all[i], all[0]) : back;
      auto expected = source;
      Set(expected, "revision",
          Unsigned(Integer(source, "revision") + (i ? 4 : 2)));
      assert(Same(again, expected));
      // Build nonempty histories in memory, using neither a real start nor a
      // journal write.
      const auto& clock = Member(here, "clock");
      const auto boot = Text(clock, "boot_id");
      const auto ns = Integer(clock, "monotonic_ns");
      const auto completed = Integer(here, "completed_generation");
      const auto start = profiles::Stamp{boot, ns + 86401ULL * 1000000000};
      const auto ready = profiles::Stamp{boot, start.ns + 301ULL * 1000000000};
      const auto second = profiles::Stamp{boot, ready.ns + 301ULL * 1000000000};
      constexpr auto id = "8e7d2ba1-361b-4226-bad4-194a41210001";
      constexpr auto next_id = "8e7d2ba1-361b-4226-bad4-194a41210002";
      constexpr auto last_id = "8e7d2ba1-361b-4226-bad4-194a41210003";
      auto fail = [&](auto callback) {
        Refused(callback);
        ++failures;
      };
      const auto intent = profiles::Prepare(
          here, start, "light", "cold_memory_capacity", id, completed);
      auto migrated = exact(intent, all[i], all[j]);
      assert(profiles::LaunchProfile(migrated) == "light");
      auto light = Sha(Member(here, "profiles"), "light");
      auto primary = Sha(Member(here, "profiles"), "primary");
      fail([&] { profiles::Finish(migrated, start, completed, light); });
      fail([&] { profiles::Finish(migrated, start, completed + 1, primary); });
      fail([&] {
        profiles::Prepare(migrated, ready, "light", "cold_memory_capacity",
                          next_id, completed);
      });
      auto running = profiles::Finish(migrated, start, completed + 1, light);
      profiles::CheckTransition(migrated, running);
      auto& original = Member(Member(running, "history_bindings"), id);
      assert(Sha(original, "registry_sha256") == Sha(here, "registry_sha256"));
      assert(Sha(Member(original, "execution"), "registry_sha256") ==
             Sha(next, "registry_sha256"));
      auto restored = exact(running, all[j], all[i]);
      assert(profiles::LaunchProfile(restored) == "light");
      fail([&] {
        profiles::Prepare(restored, start, "primary",
                          "sustained_memory_recovery", next_id, completed + 1);
      });
      auto recover = profiles::Prepare(restored, ready, "primary",
                                       "sustained_memory_recovery", next_id,
                                       completed + 1);
      auto recovered = profiles::Finish(recover, ready, completed + 2, primary);
      profiles::CheckTransition(recover, recovered);
      auto changed = exact(recovered, all[i], all[j]);
      assert(profiles::LaunchProfile(changed) == "primary");
      assert(Member(changed, "history").array.size() == 2);
      fail([&] {
        profiles::Prepare(changed, second, "light", "cold_memory_capacity",
                          last_id, completed + 2);
      });
      fail([&] { Rebind(changed, all[i].bindings, all[j].bindings); });
      auto bad = all[i].bindings;
      Set(bad, "policy_sha256", String(std::string(64, '0')));
      fail([&] { Rebind(changed, all[j].bindings, bad); });

      ++checked;
      bool ok = true;
      try {
        all[i].Compatible(all[j]);
      } catch (const std::exception&) {
        ok = false;
      }
      const bool mixed = (i < 2) != (j < 2);
      assert(ok == (!mixed && (i < 2 || approved)));
      if (!ok) ++refused;
      if (approved || ok)
        all[i].Compatible(all[j], true);
      else
        Refused([&] { all[i].Compatible(all[j], true); });
      std::cout << i << "->" << j << " state roundtrip, authority "
                << (ok ? "compatible" : "refused") << std::endl;
    }
  }
  std::cout << "successful roundtrips " << checked << " refusals " << refused
            << std::endl;
  assert(failures == 84 && checked == 12 && refused == (approved ? 8 : 10));
  if (approved) {
    const auto boot = Text(Member(source, "clock"), "boot_id");
    for (size_t role : {0, 1}) VerifyDirection(argv, role, boot);
    auto changed = all[2];
    Set(changed.manifest, "tls", Json{});
    Refused([&] { all[0].Compatible(changed, true); });
    changed = all[3];
    Set(changed.engine, "client_policy", Json{});
    Refused([&] { changed.Compatible(all[1], true); });
    std::cout << "2 directional registry checks, 26 refusals" << std::endl;
  }
  std::cout << "negative cases " << failures << std::endl;
  return 0;
}
}  // namespace q4t::service::native::registration
int main(int argc, char** argv) {
  try {
    return q4t::service::native::registration::Test(argc, argv);
  } catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
    return 1;
  }
}
