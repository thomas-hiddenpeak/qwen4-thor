#pragma once

#include <algorithm>
#include <filesystem>
#include <set>
#include <string>

namespace q4t::test {

inline std::set<std::string> ProcessThreadIds() {
  std::set<std::string> ids;
  const std::filesystem::directory_iterator tasks("/proc/self/task");
  for (const auto& entry : tasks)
    ids.insert(entry.path().filename().string());
  return ids;
}

inline bool OnlyBaselineThreadsRemain(const std::set<std::string>& baseline) {
  // A thread visible before the operation may have finished in the meantime.
  return std::ranges::includes(baseline, ProcessThreadIds());
}

}  // namespace q4t::test
