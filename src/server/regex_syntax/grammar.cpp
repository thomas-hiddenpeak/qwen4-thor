#include "internal.h"
#include "../custom_regex.h"
#include <algorithm>
#include <cstdio>
#include <deque>

namespace q4t::server::regex {
namespace {
std::string Escaped(uint32_t c) {
  char buf[16];
  std::snprintf(buf, sizeof(buf), c <= 65535 ? "\\u%04x" : "\\U%08x", c);
  return buf;
}
std::string Charset(const Ranges& r) {
  if (r.empty()) return "[^\\u0000-\\U0010ffff]";
  std::string out = "[";
  for (auto [lo, hi] : r) {
    out += Escaped(lo);
    if (lo != hi) out += "-" + Escaped(hi);
    Bound(out.size() <= kLimit);
  }
  return out + "]";
}
class Ebnf {
 public:
  void Write(const std::string& name, const std::string& body) {
    rules_ += name + " ::= " + body + "\n";
    Bound(rules_.size() <= kLimit);
  }
  std::string Finish(const std::string& root) const {
    auto result = "root ::= " + root + "\n" + rules_;
    Bound(result.size() <= kLimit);
    return result;
  }
  std::string Class(Ranges chars) {
    auto it = classes_.find(chars);
    if (it != classes_.end()) return it->second;
    auto name = Rule(Charset(chars));
    classes_.emplace(std::move(chars), name);
    return name;
  }
  std::string Emit(const Expr& e) {
    std::string body;
    switch (e.kind) {
      case Kind::kEmpty:
        body = "\"\"";
        break;
      case Kind::kLiteral:
        for (auto c : e.literal) {
          if (!body.empty()) body += ' ';
          body += "\"" + Escaped(c) + "\"";
        }
        break;
      case Kind::kClass:
        return Class(e.ranges);
      case Kind::kCapture:
        return Emit(e.children[0]);
      case Kind::kRepeat:
        body = Emit(e.children[0]) + "{" + std::to_string(e.minimum);
        if (e.maximum != e.minimum) {
          body += ',';
          if (e.maximum) body += std::to_string(*e.maximum);
        }
        body += '}';
        break;
      case Kind::kConcat:
      case Kind::kAlt:
        body = "(";
        for (const auto& sub : e.children) {
          if (body.size() > 1) body += (e.kind == Kind::kConcat ? " " : " | ");
          body += Emit(sub);
        }
        body += ')';
        break;
      case Kind::kLook:
        throw std::logic_error("unresolved assertion");
    }
    return Rule(body);
  }

 private:
  std::string Rule(const std::string& body) {
    Bound(++count_ <= 32768);
    auto name = "r" + std::to_string(count_);
    Write(name, body);
    return name;
  }
  std::string rules_;
  size_t count_ = 0;
  std::map<Ranges, std::string> classes_;
};
bool HasAssertion(const Expr& e) {
  return e.kind == Kind::kLook ||
         std::any_of(e.children.begin(), e.children.end(), HasAssertion);
}
}  // namespace

// Keep terminal runs as bounded repetitions so matcher stack use does not
// grow by one frame per character. Preserve holes in accepted lengths.
std::string Graph::Counted(size_t at, size_t prev, size_t& work) const {
  std::optional<size_t> minimum;
  std::optional<Ranges> previous;
  States seen;
  for (size_t count = 0;; ++count) {
    Charge(work);
    if (!seen.insert(at).second) return {};
    if (Closure({at}, prev, 0, &work).contains(kEnd)) {
      if (!minimum) minimum = count;
    } else if (minimum)
      return {};
    std::map<size_t, Ranges> dest;
    for (auto e : Transitions(at, prev, 1, true, work)) {
      Charge(work, e->chars->size());
      auto& chars = dest[e->to];
      chars.insert(chars.end(), e->chars->begin(), e->chars->end());
    }
    if (dest.empty() && minimum && previous)
      return Charset(*previous) + "{" + std::to_string(*minimum) + "," +
             std::to_string(count) + "}";
    if (dest.size() != 1) return {};
    auto& [to, chars] = *dest.begin();
    auto merged = Unite(std::move(chars));
    if (previous && *previous != merged) return {};
    previous = std::move(merged);
    at = to;
    prev = 1;
  }
}
std::string Graph::Grammar(bool schema, size_t& work) const {
  const auto& cats = Categories(!schema || NeedsContext());
  using Key = std::pair<size_t, size_t>;
  std::deque<Key> pending{{kStart, 0}};
  std::set<Key> seen;
  Ebnf out;
  auto name = [schema](size_t state, size_t prev) {
    return (schema ? "s" : "n") + std::to_string(state) + "p" +
           std::to_string(prev);
  };
  while (!pending.empty()) {
    if (schema) Charge(work);
    auto [state, prev] = pending.front();
    pending.pop_front();
    if (!seen.emplace(state, prev).second) continue;
    if (cats.size() == 2) {
      auto counted = Counted(state, prev, work);
      if (!counted.empty()) {
        out.Write(name(state, prev), counted);
        continue;
      }
    }
    std::set<std::string> branches;
    Ranges loops;
    if (Closure({state}, prev, 0, schema ? &work : nullptr).contains(kEnd))
      branches.insert("\"\"");
    for (size_t next = 1; next < cats.size(); ++next) {
      for (auto e : Transitions(state, prev, next, schema, work)) {
        if (schema) Charge(work, e->chars->size() + cats[next].size());
        auto ranges = Intersect(*e->chars, cats[next]);
        if (ranges.empty()) continue;
        if (schema && e->to == state && next == prev) {
          loops.insert(loops.end(), ranges.begin(), ranges.end());
          continue;
        }
        auto rule = out.Class(std::move(ranges));
        branches.insert(rule + " " + name(e->to, next));
        pending.emplace_back(e->to, next);
      }
    }
    std::string body;
    for (const auto& branch : branches) {
      if (!body.empty()) body += " | ";
      body += branch;
      Bound(body.size() <= kLimit);
    }
    if (body.empty()) body = Charset({});
    if (!loops.empty())
      body = Charset(Unite(std::move(loops))) + "* (" + body + ")";
    out.Write(name(state, prev), "(" + body + ")");
  }
  return out.Finish(name(kStart, 0));
}
std::string Custom(std::string_view pattern) {
  Require(pattern.data() && pattern.size() <= kPattern);
  auto expr = Parse(Decode(pattern), false);
  if (HasAssertion(expr)) {
    size_t steps = 2000000;
    return Graph::Compile(expr).Grammar(false, steps);
  }
  Ebnf out;
  const auto root = out.Emit(expr);
  return out.Finish(root);
}
std::string Schema(const std::vector<std::string>& patterns, uint32_t multiple,
                   int32_t scale) {
  Require(!patterns.empty());
  Bound(patterns.size() <= 64);
  auto compile = [](std::string_view input) {
    Bound(input.size() <= kPattern);
    return Graph::Compile(Parse(Decode(input), true));
  };
  auto graph = compile(patterns[0]);
  size_t work = kWork;
  for (size_t i = 1; i < patterns.size(); ++i)
    graph = graph.Product(compile(patterns[i]), work);
  if (multiple) graph = graph.Product(Graph::Multiple(multiple, scale), work);
  // Resolve anchors even for a single pattern before removing dead ends.
  if (graph.HasLook()) graph = graph.Product(compile("(?s:.*)"), work);
  graph.Trim(work);
  return graph.Grammar(true, work);
}
bool Match(std::string_view pattern, std::string_view value, size_t* work) {
  Require(work && pattern.data());
  Bound(pattern.size() <= kPattern);
  const auto source = Decode(pattern);
  Require(value.data());
  Bound(value.size() <= 1024 * 1024);
  const auto text = Decode(value);
  Charge(*work, pattern.size());
  auto graph = Graph::Compile(Parse(source, true));
  Charge(*work, value.size());
  return graph.Matches(text, *work);
}
}  // namespace q4t::server::regex

namespace q4t::server {
void ValidateSchemaPattern(std::string_view pattern) {
  regex::Bound(pattern.size() <= regex::kPattern);
  try {
    (void)regex::Parse(regex::Decode(pattern), true);
  } catch (const std::runtime_error&) {
    throw InvalidRegex("invalid schema pattern");
  }
}

std::string CustomRegexEbnf(std::string_view pattern) {
  try {
    return regex::Custom(pattern);
  } catch (const std::length_error&) {
    throw std::length_error("custom regex expansion exceeds bound");
  } catch (const std::runtime_error&) {
    throw InvalidRegex("invalid custom regex grammar");
  }
}
std::string SchemaRegexEbnf(const std::vector<std::string>& patterns,
                            uint32_t multiple, int32_t scale) {
  try {
    return regex::Schema(patterns, multiple, scale);
  } catch (const std::length_error&) {
    throw std::length_error("schema regex intersection exceeds resource bound");
  } catch (const std::runtime_error&) {
    throw std::runtime_error("invalid schema regular language");
  }
}
bool SchemaRegexMatches(std::string_view pattern, std::string_view value,
                        size_t* work_remaining) {
  try {
    return regex::Match(pattern, value, work_remaining);
  } catch (const std::length_error&) {
    throw std::length_error("schema string validation exceeds resource bound");
  } catch (const std::runtime_error&) {
    throw std::runtime_error("invalid schema regex match");
  }
}
}  // namespace q4t::server
