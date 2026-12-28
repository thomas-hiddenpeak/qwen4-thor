#pragma once
#include <cstddef>
#include <cstdint>
#include <map>
#include <optional>
#include <set>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace q4t::server::regex {
constexpr uint32_t kLast = 0x10ffff;
constexpr size_t kPattern = 16384, kLimit = 512 * 1024, kNodes = 4096,
                 kWork = 8 * 1024 * 1024;
inline void Require(bool ok) {
  if (!ok) throw std::runtime_error("invalid regular language");
}
inline void Bound(bool ok) {
  if (!ok) throw std::length_error("regular language exceeds resource bound");
}
inline void Charge(size_t& work, size_t units = 1) {
  Bound(work >= units);
  work -= units;
}
using Range = std::pair<uint32_t, uint32_t>;
using Ranges = std::vector<Range>;
bool Scalar(uint32_t c);
std::u32string Decode(std::string_view input);
Ranges Unite(Ranges ranges);
Ranges Intersect(const Ranges& a, const Ranges& b);
Ranges Subtract(const Ranges& a, const Ranges& b);
bool Contains(const Ranges& ranges, uint32_t c);
Ranges Fold(Ranges ranges, bool unicode);
std::span<const Range> PropertyTable(std::string_view key);
std::span<const Range> CaseTable();
Ranges PropertyRanges(std::string_view key);
Ranges Complement(const Ranges& ranges, bool unicode);
enum class Look {
  kAlways,
  kStart,
  kEnd,
  kStartLF,
  kEndLF,
  kStartCRLF,
  kEndCRLF,
  kBoundary,
  kNonBoundary,
  kWordStart,
  kWordEnd,
  kStartHalf,
  kEndHalf,
  kAsciiBoundary,
  kAsciiNonBoundary,
  kAsciiStart,
  kAsciiEnd,
  kAsciiStartHalf,
  kAsciiEndHalf
};
enum class Kind {
  kEmpty,
  kLiteral,
  kClass,
  kLook,
  kConcat,
  kAlt,
  kRepeat,
  kCapture
};
struct Expr {
  explicit Expr(Kind type = Kind::kEmpty) : kind(type) {}
  Kind kind;
  std::u32string literal;
  Ranges ranges;
  Look look = Look::kAlways;
  std::vector<Expr> children;
  uint32_t minimum = 0;
  std::optional<uint32_t> maximum;
  bool greedy = true;
  size_t capture = 0;
  bool operator==(const Expr&) const = default;
};
Expr Parse(std::u32string_view pattern, bool schema);
using States = std::set<size_t>;
struct Edge {
  size_t to;
  Look look;
  // A disengaged set is an assertion or epsilon. An empty set never matches.
  std::optional<Ranges> chars;
};
class Graph {
 public:
  static Graph Compile(const Expr& expr);
  static Graph Multiple(uint32_t coefficient, int32_t scale);
  Graph Product(const Graph& other, size_t& work) const;
  bool Matches(std::u32string_view text, size_t& work) const;
  bool HasLook() const;
  void Trim(size_t& work);
  std::string Grammar(bool schema, size_t& work) const;

 private:
  static constexpr size_t kStart = 0, kEnd = 1;
  std::vector<std::vector<Edge>> edges_{2};
  size_t Node();
  void Assert(size_t from, size_t to, Look look = Look::kAlways);
  void Character(size_t from, size_t to, Ranges chars);
  void Build(const Expr& expr, size_t from, size_t to);
  bool NeedsContext() const;
  States Closure(const States& states, size_t prev, size_t next,
                 size_t* work) const;
  std::vector<const Edge*> Transitions(size_t state, size_t prev, size_t next,
                                       bool schema, size_t& work) const;
  std::string Counted(size_t state, size_t prev, size_t& work) const;
};
const std::vector<Ranges>& Categories(bool context);
}  // namespace q4t::server::regex
