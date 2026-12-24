#pragma once

#include <cstdint>
#include <map>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace q4t::server::grammar {
using Range = std::pair<int, int>;

// All child indices are local to a Syntax. Recursive calls are represented by
// name and resolved after the last definition, including forward references.
struct Expression {
  enum Kind { kBytes, kScalars, kCall, kSequence, kChoice, kRepeat };
  explicit Expression(Kind type) : kind(type) {}
  Kind kind;
  std::string text;
  std::vector<Range> ranges;
  std::vector<int> children;
  int minimum = 0;
  int maximum = -1;
  bool negate = false;
};
struct Syntax {
  std::vector<Expression> nodes;
  std::map<std::string, int, std::less<>> definitions;
  int root = -1;

  int Add(Expression node);
  int Literal(std::string value);
  int Call(std::string name);
  int Group(Expression::Kind kind, std::vector<int> items);
  int Repeat(int element, int minimum, int maximum);
};
Syntax ParseEbnf(std::string_view text);
// Input has already gone through PrepareCustomLark, which decodes strings
// and replaces regex leaves with collision-free quoted markers.
Syntax ParseLark(std::string_view prepared);
}  // namespace q4t::server::grammar
