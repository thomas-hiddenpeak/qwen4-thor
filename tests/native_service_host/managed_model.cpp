// Host-only test adapter. No command, token or path leaves this process.
#include "native_managed_model.h"

#include <algorithm>
#include <iostream>
#include <set>
#include <stdexcept>

namespace {
using namespace q4t::service::native;

// Normalize only option order. Repeated aliases keep their relative order.
std::string Fingerprint(const std::vector<std::string>& args) {
  const std::set<std::string> toggles{"--mtp", "--no-mtp", "--allow-media",
                                      "--require-cuda-mps",
                                      "--live-recordings"};
  std::set<std::string> seen;
  std::vector<std::pair<std::string, std::string>> flags;
  for (size_t i = 2; i < args.size(); ++i) {
    const auto& key = args[i];
    Check(key.starts_with("--") &&
              (seen.insert(key).second || key == "--model-alias"),
          "bad flag");
    flags.emplace_back(key, toggles.contains(key) ? "" : args.at(++i));
  }
  std::stable_sort(
      flags.begin(), flags.end(),
      [](const auto& a, const auto& b) { return a.first < b.first; });
  auto bytes = args.at(0) + '\0' + args.at(1) + '\0';
  for (const auto& [key, value] : flags) bytes += key + '\0' + value + '\0';
  return Digest(bytes);
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 6) return 2;
  try {
    const auto plans =
        ManagedProfiles::Read(argv[1], argv[2], argv[3], argv[4]);
    std::string token;
    if (!std::getline(std::cin, token) || token.size() != 64) return 2;
    auto wrong = token;
    wrong[0] = wrong[0] == 'a' ? 'b' : 'a';
    for (const auto* plan : {&plans.primary, &plans.light}) {
      for (bool wrong_policy : {false, true}) {
        try {
          plan->Arguments(wrong_policy ? argv[4] : "relative", argv[5],
                          wrong_policy ? wrong : token);
          return 3;
        } catch (const std::runtime_error&) {
        }
      }
      std::cout << Fingerprint(plan->Arguments(argv[4], argv[5], token))
                << '\n';
    }
    return 0;
  } catch (...) {
    return 1;
  }
}
