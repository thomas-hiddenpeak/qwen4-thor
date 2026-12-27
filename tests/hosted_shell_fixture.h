#pragma once

#include <filesystem>

// Derive availability independently of the production capability check.
namespace {
inline bool HasHostedShell() {
#ifdef Q4T_TEST_NATIVE_SHELL
  return true;
#else
  return std::filesystem::exists(
      std::filesystem::read_symlink("/proc/self/exe").parent_path() /
      "hosted-shell/shell.js");
#endif
}
}  // namespace
