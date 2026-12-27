// Ordered Thompson matching over UTF-8. Compiled instructions and both
// frontiers share the worker's live allocation limit. No backtracking stack.
#pragma once

#include <array>
#include "shell_workspace.h"

namespace q4t::server::detail::shell {

Text Glob(View raw, bool whole = true);
Text BasicPattern(View source, bool sed);
class Pattern {
 public:
  Pattern(View pattern, bool fold, bool extended);
  bool Search(View line, size_t start = 0);
  size_t Groups() const { return groups_; }
  size_t Start() const { return result_[0]; }
  size_t End() const { return result_[1]; }
  View Group(View line, size_t i = 0) const;

 private:
  class Compiler;
  enum Op { kRune, kRange, kAny, kSplit, kSave, kLook, kMatch };
  struct Instruction {
    Op op;
    unsigned arg, next, other;
    bool fold;
  };
  using Slots = std::array<size_t, 20>;
  struct Thread {
    unsigned pc;
    Slots slots;
  };
  using Ranges = std::pmr::vector<std::pair<uint32_t, uint32_t>>;
  std::pmr::vector<Ranges> classes_;
  std::pmr::vector<Instruction> code_;
  std::pmr::vector<Thread> current_, next_, stack_;
  std::pmr::vector<uint32_t> seen_;
  unsigned root_;
  unsigned groups_ = 0;
  uint32_t generation_ = 0;
  Slots result_{};
  size_t remaining_ = 16u << 20;
};
}  // namespace q4t::server::detail::shell
