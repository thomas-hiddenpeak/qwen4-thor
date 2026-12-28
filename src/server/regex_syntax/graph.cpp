#include "internal.h"

#include <algorithm>
#include <array>
#include <deque>
#include <tuple>
namespace q4t::server::regex {
// Partition valid input into boundary, LF, CR, ASCII word, other Unicode
// word and non-word. With no character assertions two categories suffice.
const std::vector<Ranges>& Categories(bool context) {
  static const std::vector<Ranges> basic{{}, {{0, 0xd7ff}, {0xe000, kLast}}};
  if (!context) return basic;
  static const auto full = [] {
    const auto word = PropertyRanges("@word");
    const Ranges ascii{{48, 57}, {65, 90}, {95, 95}, {97, 122}};
    auto other = Subtract(Subtract(basic[1], word), {{10, 10}, {13, 13}});
    return std::vector<Ranges>{{},
                               {{10, 10}},
                               {{13, 13}},
                               ascii,
                               Subtract(word, ascii),
                               std::move(other)};
  }();
  return full;
}
namespace {
bool Accepts(Look look, size_t p, size_t n) {
  bool pa = p == 3, na = n == 3, pu = pa || p == 4, nu = na || n == 4;
  using enum Look;
  switch (look) {
    case kAlways:
      return true;
    case kStart:
      return p == 0;
    case kEnd:
      return n == 0;
    case kStartLF:
      return p == 0 || p == 1;
    case kEndLF:
      return n == 0 || n == 1;
    case kStartCRLF:
      return p == 0 || p == 1 || (p == 2 && n != 1);
    case kEndCRLF:
      return n == 0 || n == 2 || (n == 1 && p != 2);
    case kBoundary:
      return pu != nu;
    case kNonBoundary:
      return pu == nu;
    case kWordStart:
      return !pu && nu;
    case kWordEnd:
      return pu && !nu;
    case kStartHalf:
      return !pu;
    case kEndHalf:
      return !nu;
    case kAsciiBoundary:
      return pa != na;
    case kAsciiNonBoundary:
      return pa == na;
    case kAsciiStart:
      return !pa && na;
    case kAsciiEnd:
      return pa && !na;
    case kAsciiStartHalf:
      return !pa;
    case kAsciiEndHalf:
      return !na;
  }
  throw std::logic_error("unknown regex assertion");
}
}  // namespace
size_t Graph::Node() {
  Bound(edges_.size() < kNodes);
  edges_.emplace_back();
  return edges_.size() - 1;
}
void Graph::Assert(size_t from, size_t to, Look look) {
  edges_[from].push_back({to, look, std::nullopt});
}
void Graph::Character(size_t from, size_t to, Ranges chars) {
  edges_[from].push_back({to, Look::kAlways, std::move(chars)});
}
Graph Graph::Compile(const Expr& expr) {
  Graph graph;
  graph.Build(expr, kStart, kEnd);
  return graph;
}
void Graph::Build(const Expr& e, size_t a, size_t b) {
  size_t at = a;
  switch (e.kind) {
    case Kind::kEmpty:
    case Kind::kLook:
      Assert(a, b, e.look);
      break;
    case Kind::kClass:
      Character(a, b, e.ranges);
      break;
    case Kind::kLiteral:
      for (size_t i = 0; i < e.literal.size(); ++i) {
        auto c = e.literal[i];
        size_t next = i + 1 == e.literal.size() ? b : Node();
        Character(at, next, {{c, c}});
        at = next;
      }
      break;
    case Kind::kCapture:
      Build(e.children.front(), a, b);
      break;
    case Kind::kConcat:
      for (size_t i = 0; i < e.children.size(); ++i) {
        size_t next = i + 1 == e.children.size() ? b : Node();
        Build(e.children[i], at, next);
        at = next;
      }
      break;
    case Kind::kAlt:
      for (const auto& branch : e.children) Build(branch, a, b);
      break;
    case Kind::kRepeat: {
      Bound(e.maximum.value_or(e.minimum) <= kNodes);
      const auto& sub = e.children.front();
      for (uint32_t i = 0; i < e.minimum; ++i) {
        auto next = Node();
        Build(sub, at, next);
        at = next;
      }
      Assert(at, b);
      if (e.maximum) {
        for (auto i = e.minimum; i < *e.maximum; ++i) {
          auto next = Node();
          Build(sub, at, next);
          at = next;
          Assert(at, b);
        }
      } else {
        auto next = Node();
        Build(sub, at, next);
        Assert(next, at);
      }
      break;
    }
  }
}
bool Graph::HasLook() const {
  for (const auto& row : edges_)
    for (const auto& e : row)
      if (e.look != Look::kAlways) return true;
  return false;
}
bool Graph::NeedsContext() const {
  for (const auto& row : edges_)
    for (const auto& e : row)
      if (e.look != Look::kAlways && e.look != Look::kStart &&
          e.look != Look::kEnd)
        return true;
  return false;
}
States Graph::Closure(const States& states, size_t prev, size_t next,
                      size_t* work) const {
  States seen;
  std::vector<size_t> pending(states.begin(), states.end());
  while (!pending.empty()) {
    auto at = pending.back();
    pending.pop_back();
    if (work) Charge(*work);
    if (!seen.insert(at).second) continue;
    for (const auto& e : edges_[at]) {
      if (work) Charge(*work);
      if (!e.chars && Accepts(e.look, prev, next)) pending.push_back(e.to);
    }
  }
  return seen;
}
std::vector<const Edge*> Graph::Transitions(size_t state, size_t prev,
                                            size_t next, bool schema,
                                            size_t& work) const {
  std::vector<const Edge*> result;
  for (auto at : Closure({state}, prev, next, schema ? &work : nullptr)) {
    for (const auto& e : edges_[at]) {
      Charge(work);
      if (e.chars) result.push_back(&e);
    }
  }
  return result;
}
bool Graph::Matches(std::u32string_view text, size_t& work) const {
  const auto& cats = Categories(NeedsContext());
  States states{kStart};
  size_t prev = 0;
  for (auto c : text) {
    size_t next = 1;
    while (next < cats.size() && !Contains(cats[next], c)) ++next;
    Require(next < cats.size());
    auto closure = Closure(states, prev, next, &work);
    states.clear();
    for (auto at : closure)
      for (const auto& e : edges_[at]) {
        Charge(work);
        if (e.chars && Contains(*e.chars, c)) states.insert(e.to);
      }
    if (states.empty()) return false;
    prev = next;
  }
  return Closure(states, prev, 0, &work).contains(kEnd);
}

// Pair reachable state subsets, preserving previous-character context.
// Count overlapping edges so a single interval ending cannot drop a target
// still reachable through another path.
Graph Graph::Product(const Graph& other, size_t& work) const {
  using Key = std::tuple<States, States, size_t>;
  struct Change {
    size_t side, target;
    bool enter;
  };
  const auto& cats = Categories(NeedsContext() || other.NeedsContext());
  Graph out;
  std::map<Key, size_t> nodes;
  std::deque<decltype(nodes)::const_iterator> pending;
  pending.push_back(nodes.emplace(Key{{kStart}, {kStart}, 0}, kStart).first);
  size_t edge_count = 0;
  while (!pending.empty()) {
    Charge(work);
    const auto& [key, current] = *pending.front();
    pending.pop_front();
    const auto& [a, b, prev] = key;
    std::map<size_t, Ranges> combined;
    if (Closure(a, prev, 0, &work).contains(kEnd) &&
        other.Closure(b, prev, 0, &work).contains(kEnd))
      out.Assert(current, kEnd);
    for (size_t next = 1; next < cats.size(); ++next) {
      const auto& cat = cats[next];
      std::map<uint32_t, std::vector<Change>> events;
      for (size_t side = 0; side < 2; ++side) {
        const Graph& graph = side ? other : *this;
        for (auto at : graph.Closure(side ? b : a, prev, next, &work)) {
          for (const auto& e : graph.edges_[at]) {
            Charge(work);
            if (!e.chars) continue;
            Charge(work, e.chars->size() + cat.size());
            for (auto [lo, hi] : Intersect(*e.chars, cat)) {
              Charge(work, 2);
              events[lo].push_back({side, e.to, true});
              events[hi + 1].push_back({side, e.to, false});
            }
          }
        }
      }
      std::array<std::map<size_t, size_t>, 2> counts;
      std::array<States, 2> active;
      uint32_t previous = 0;
      for (const auto& [cp, changes] : events) {
        if (cp > previous && !active[0].empty() && !active[1].empty()) {
          Charge(work, active[0].size() + active[1].size());
          auto [it, inserted] =
              nodes.try_emplace(Key{active[0], active[1], next}, 0);
          if (inserted) {
            it->second = out.Node();
            pending.push_back(it);
          }
          auto& ranges = combined[it->second];
          if (!ranges.empty() && ranges.back().second + 1 == previous)
            ranges.back().second = cp - 1;
          else
            ranges.emplace_back(previous, cp - 1);
        }
        for (auto [side, to, enter] : changes) {
          Charge(work);
          auto& count = counts[side][to];
          if (enter) {
            if (!count++) active[side].insert(to);
          } else {
            Require(count > 0);
            if (!--count) active[side].erase(to);
          }
        }
        previous = cp;
      }
    }
    for (auto& [to, ranges] : combined) {
      Bound(++edge_count <= 65536);
      out.Character(current, to, std::move(ranges));
    }
  }
  return out;
}

// Remove impossible generation prefixes after resolving assertions.
void Graph::Trim(size_t& work) {
  std::vector<std::vector<size_t>> reverse(edges_.size());
  for (size_t from = 0; from < edges_.size(); ++from) {
    for (const auto& e : edges_[from]) {
      Charge(work);
      if (!e.chars || !e.chars->empty()) reverse[e.to].push_back(from);
    }
  }
  std::vector<bool> live(edges_.size());
  std::vector<size_t> pending{kEnd};
  while (!pending.empty()) {
    Charge(work);
    auto at = pending.back();
    pending.pop_back();
    if (live[at]) continue;
    live[at] = true;
    pending.insert(pending.end(), reverse[at].begin(), reverse[at].end());
  }
  for (auto& row : edges_) {
    Charge(work, row.size());
    std::erase_if(row, [&](const Edge& e) {
      return !live[e.to] || (e.chars && e.chars->empty());
    });
  }
}
}  // namespace q4t::server::regex
