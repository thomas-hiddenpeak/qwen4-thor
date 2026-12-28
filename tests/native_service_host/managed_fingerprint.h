// Internal, test-only comparison of the two managed launch builders.
#pragma once

#include "native_state.h"

#include <algorithm>
#include <set>
#include <stdexcept>

namespace {
using namespace q4t::service::native;

// Normalize only option order. Repeated aliases keep their relative order.
inline std::string Fingerprint(const std::vector<std::string>& args) {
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
