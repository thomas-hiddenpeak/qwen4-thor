#include "program.h"

#include <algorithm>
#include <array>
#include <deque>
#include <map>
#include <stdexcept>
#include <unordered_map>
#include <unordered_set>

namespace q4t::server::grammar {
namespace {
using I = Instruction;
using Item = std::pair<int, int>;  // instruction, continuation
using Frontier = std::vector<Item>;
void Budget(bool ok) {
  if (!ok) throw std::length_error("grammar matcher workspace exhausted");
}

// Each rule invocation at one input position shares its return addresses.
// Deduplicating (instruction, continuation) closes nullable cycles and direct
// or indirect left recursion. Older positions are immutable. Speculative
// token scans can discard all their new continuations together.
class Stacks {
 public:
  struct Checkpoint {
    size_t frames, edges;
  };
  Checkpoint Save() const { return {parents_.size(), edges_}; }
  void Restore(Checkpoint at) {
    parents_.resize(at.frames);
    edges_ = at.edges;
  }
  // Different bytes can reach distinct invocations with the same set of
  // return edges. Coalesce sealed continuations before interning candidate
  // states. A back edge retains its original id so cycles remain distinct.
  void Share(Checkpoint before, Frontier& live,
             std::map<Frontier, int>& interned) {
    if (parents_.size() == before.frames) return;
    const int base = before.frames;
    std::vector<int> canonical;
    auto replace = [&](Frontier& edges) {
      for (auto& edge : edges)
        if (edge.second >= base &&
            size_t(edge.second - base) < canonical.size())
          edge.second = canonical[edge.second - base];
      std::sort(edges.begin(), edges.end());
      edges.erase(std::unique(edges.begin(), edges.end()), edges.end());
    };
    for (size_t i = before.frames; i < parents_.size(); ++i) {
      replace(parents_[i]);
      auto it = interned.try_emplace(parents_[i], i).first;
      canonical.push_back(it->second);
    }
    replace(live);
  }
  Frontier Close(const Program& program, Frontier seeds) {
    const int first = parents_.size();
    std::unordered_map<int, int> called;
    std::unordered_set<uint64_t> visited;
    std::unordered_set<int> returned;
    Frontier live;
    for (size_t i = 0; i < seeds.size(); ++i) {
      Budget(seeds.size() <= 262144);
      auto [pc, stack] = seeds[i];
      if (!visited.insert((uint64_t(pc) << 32) | uint32_t(stack)).second)
        continue;
      auto& op = program.code[pc];
      switch (op.kind) {
        case I::kByte:
          live.emplace_back(pc, stack);
          break;
        case I::kReturn:
          if (!stack) {
            live.emplace_back(0, 0);
            break;
          }
          if (stack >= first) returned.insert(stack);
          Budget(seeds.size() + parents_[stack].size() <= 262144);
          seeds.insert(seeds.end(), parents_[stack].begin(),
                       parents_[stack].end());
          break;
        case I::kCall: {
          auto [at, fresh] = called.try_emplace(op.next, parents_.size());
          int frame = at->second;
          if (fresh) {
            Budget(parents_.size() < 524288);
            parents_.emplace_back();
            seeds.emplace_back(op.next, frame);
          }
          Budget(++edges_ <= 1048576);
          parents_[frame].emplace_back(op.other, stack);
          // A nullable invocation may already have returned before this
          // alternative registered its continuation.
          if (returned.contains(frame)) seeds.emplace_back(op.other, stack);
          break;
        }
        case I::kFork:
          seeds.emplace_back(op.other, stack);
          [[fallthrough]];
        case I::kJump:
          seeds.emplace_back(op.next, stack);
          break;
        case I::kFail:
          break;
      }
    }
    std::sort(live.begin(), live.end());
    return live;
  }
  Frontier Move(const Program& program, const Frontier& from, uint8_t byte) {
    Frontier seeds;
    for (auto [pc, stack] : from) {
      auto& op = program.code[pc];
      if (pc && byte >= op.low && byte <= op.high)
        seeds.emplace_back(op.next, stack);
    }
    if (seeds.empty()) return {};
    return Close(program, std::move(seeds));
  }

 private:
  std::vector<Frontier> parents_{1};
  size_t edges_ = 0;
};

// Lazily determinize just the byte transitions used by this vocabulary at
// the current position. Shared prefixes and equivalent byte classes re-use
// the same transition. No candidate may advance the committed parse.
class Scan {
 public:
  Scan(const Program& program, Stacks& stacks, const Frontier& from)
      : program_(program), stacks_(stacks), at_(stacks_.Save()) {
    Intern(from);
  }
  ~Scan() { stacks_.Restore(at_); }
  bool Allows(std::string_view word) {
    if (word.empty()) return false;
    int state = 0;
    for (uint8_t byte : word) {
      auto& row = rows_[state];
      int& next = row.step[byte];
      if (next == -2) {
        auto before = stacks_.Save();
        auto to = stacks_.Move(program_, *row.from, byte);
        stacks_.Share(before, to, interned_);
        next = to.empty() ? -1 : Intern(std::move(to));
      }
      if (next < 0) return false;
      state = next;
    }
    return true;
  }

 private:
  struct Row {
    explicit Row(const Frontier* f) : from(f) { step.fill(-2); }
    const Frontier* from;
    std::array<int, 256> step;
  };
  int Intern(Frontier key) {
    auto [it, fresh] = known_.try_emplace(std::move(key), rows_.size());
    if (fresh) {
      items_ += it->first.size();
      Budget(rows_.size() < 32768 && items_ <= 1048576);
      rows_.emplace_back(&it->first);
    }
    return it->second;
  }
  const Program& program_;
  Stacks& stacks_;
  Stacks::Checkpoint at_;
  std::map<Frontier, int> known_, interned_;
  std::deque<Row> rows_;
  size_t items_ = 0;
};
}  // namespace

class Matcher::State {
 public:
  State(Compiled compiled, const std::vector<std::string>& tokens,
        const std::vector<int32_t>& stops)
      : program(std::move(compiled)),
        vocabulary(tokens),
        stop(tokens.size()),
        current(stacks.Close(*program, {{program->start, 0}})) {
    for (auto token : stops) stop.at(token) = true;
  }
  bool Complete() const {
    return !current.empty() && current.front().first == 0;
  }
  Compiled program;
  const std::vector<std::string>& vocabulary;
  std::vector<uint8_t> stop;
  Stacks stacks;
  Frontier current;
  bool terminated = false;
};
Matcher::Matcher(Compiled program, const std::vector<std::string>& vocabulary,
                 const std::vector<int32_t>& stops)
    : state_(std::make_unique<State>(std::move(program), vocabulary, stops)) {}
Matcher::~Matcher() = default;
bool Matcher::IsTerminated() const { return state_->terminated; }
bool Matcher::AcceptToken(int32_t token) {
  auto& s = *state_;
  if (IsTerminated() || token < 0 || size_t(token) >= s.vocabulary.size())
    return false;
  if (s.stop[token]) {
    s.terminated = s.Complete();
    return s.terminated;
  }
  return !s.vocabulary[token].empty() && AcceptString(s.vocabulary[token]);
}
bool Matcher::AcceptString(std::string_view bytes) {
  if (IsTerminated()) return false;
  auto& s = *state_;
  auto at = s.stacks.Save();
  auto next = s.current;
  for (uint8_t c : bytes) {
    next = s.stacks.Move(*s.program, next, c);
    if (next.empty()) {
      s.stacks.Restore(at);
      return false;
    }
  }
  s.current = std::move(next);
  return true;
}
void Matcher::Fill(std::vector<int32_t>& mask) const {
  auto& s = *state_;
  if (mask.size() * 32 < s.vocabulary.size())
    throw std::runtime_error("short grammar bitmask");
  std::fill(mask.begin(), mask.end(), 0);
  if (IsTerminated()) return;
  Scan scan(*s.program, s.stacks, s.current);
  for (size_t i = 0; i < s.vocabulary.size(); ++i)
    if (s.stop[i] ? s.Complete() : scan.Allows(s.vocabulary[i]))
      mask[i / 32] |= uint32_t(1) << (i % 32);
}
}  // namespace q4t::server::grammar
