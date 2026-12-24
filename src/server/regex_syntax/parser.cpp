// Parse the Rust regex dialect used by custom tools and JSON Schema.
// No locale, host regex engine, backreferences or recursive matching.
#include "internal.h"

#include "../custom_regex.h"

#include <algorithm>
#include <limits>

namespace q4t::server::regex {
namespace {
using Text = std::u32string_view;
constexpr uint32_t kEof = kLast + 1;
bool Digit(uint32_t c) { return c >= '0' && c <= '9'; }
bool Alpha(uint32_t c) {
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
bool Space(uint32_t c) {
  static const auto spaces = PropertyRanges("@space");
  return Contains(spaces, c);
}
std::string Normalize(Text input) {
  bool prefix = input.size() >= 2 && (input[0] == 'i' || input[0] == 'I') &&
                (input[1] == 's' || input[1] == 'S');
  if (prefix) input.remove_prefix(2);
  std::string out;
  for (auto c : input) {
    if (c >= 128 || c == ' ' || c == '_' || c == '-') continue;
    Require(c != '@' && c != '=');
    out += static_cast<char>(c >= 'A' && c <= 'Z' ? c + 32 : c);
  }
  return prefix && out == "c" ? "isc" : out;
}
Ranges Property(Text value) {
  // The pinned 0.8.8 translator used the escape letter for negation
  // even for the != property separator. Preserve that wire behavior.
  for (Text sep : {U"!=", U":", U"="}) {
    auto i = value.find(sep);
    if (i != Text::npos)
      return PropertyRanges(Normalize(value.substr(0, i)) + "=" +
                            Normalize(value.substr(i + sep.size())));
  }
  return PropertyRanges(Normalize(value));
}
const std::map<Text, Ranges> kPosix{
    {U"alnum", {{48, 57}, {65, 90}, {97, 122}}},
    {U"alpha", {{65, 90}, {97, 122}}},
    {U"ascii", {{0, 127}}},
    {U"blank", {{9, 9}, {32, 32}}},
    {U"cntrl", {{0, 31}, {127, 127}}},
    {U"digit", {{48, 57}}},
    {U"graph", {{33, 126}}},
    {U"lower", {{97, 122}}},
    {U"print", {{32, 126}}},
    {U"punct", {{33, 47}, {58, 64}, {91, 96}, {123, 126}}},
    {U"space", {{9, 13}, {32, 32}}},
    {U"upper", {{65, 90}}},
    {U"word", {{48, 57}, {65, 90}, {95, 95}, {97, 122}}},
    {U"xdigit", {{48, 57}, {65, 70}, {97, 102}}}};
Expr Class(Ranges ranges) {
  if (ranges.size() == 1 && ranges[0].first == ranges[0].second) {
    Expr out(Kind::kLiteral);
    out.literal += ranges[0].first;
    return out;
  }
  Expr out(Kind::kClass);
  out.ranges = std::move(ranges);
  return out;
}
Expr Assertion(Look look) {
  Expr out(Kind::kLook);
  out.look = look;
  return out;
}
bool ZeroWidth(const Expr& e) {
  if (e.kind == Kind::kClass || e.kind == Kind::kLiteral) return false;
  return std::all_of(e.children.begin(), e.children.end(), ZeroWidth);
}
Expr Concat(std::vector<Expr> parts) {
  Expr result(Kind::kConcat);
  auto& list = result.children;
  auto add = [&](Expr& item) {
    if (item.kind == Kind::kEmpty) return;
    if (item.kind == Kind::kLiteral && !list.empty() &&
        list.back().kind == Kind::kLiteral)
      list.back().literal += item.literal;
    else
      list.push_back(std::move(item));
  };
  for (auto& part : parts) {
    if (part.kind == Kind::kConcat) {
      for (auto& item : part.children) add(item);
    } else
      add(part);
  }
  if (list.empty()) return Expr();
  if (list.size() == 1) return std::move(list[0]);
  return result;
}
Expr Alternate(std::vector<Expr> parts) {
  if (parts.size() == 1) return std::move(parts[0]);
  Expr result(Kind::kAlt);
  auto& list = result.children;
  for (auto& part : parts) {
    if (part.kind == Kind::kAlt) {
      for (auto& item : part.children) list.push_back(std::move(item));
    } else
      list.push_back(std::move(part));
  }
  const bool singles = std::all_of(list.begin(), list.end(), [](const Expr& e) {
    return e.kind == Kind::kLiteral && e.literal.size() == 1;
  });
  if (singles || std::all_of(list.begin(), list.end(), [](const Expr& e) {
        return e.kind == Kind::kClass;
      })) {
    Ranges chars;
    for (const auto& item : list) {
      if (singles)
        chars.emplace_back(item.literal[0], item.literal[0]);
      else
        chars.insert(chars.end(), item.ranges.begin(), item.ranges.end());
    }
    return Class(Unite(std::move(chars)));
  }
  // Factor whole common concatenation elements before allocating graph nodes.
  size_t n = list[0].children.size();
  for (const auto& part : list) {
    if (part.kind != Kind::kConcat) return result;
    n = std::min(n, part.children.size());
    for (size_t i = 0; i < n; ++i)
      if (part.children[i] != list[0].children[i]) {
        n = i;
        break;
      }
    if (!n) return result;
  }
  std::vector<Expr> prefix, suffix;
  for (size_t i = 0; i < n; ++i)
    prefix.push_back(std::move(list[0].children[i]));
  for (auto& part : list) {
    auto& tail = part.children;
    tail.erase(tail.begin(), tail.begin() + n);
    suffix.push_back(Concat(std::move(tail)));
  }
  prefix.push_back(Alternate(std::move(suffix)));
  return Concat(std::move(prefix));
}
struct Parsed {
  Expr expr;
  size_t depth = 0;
  bool flags = false;
};
struct SetItem {
  Ranges ranges;
  size_t depth = 0;
  bool literal = false;
};
class Parser {
 public:
  Parser(Text source, bool schema) : source_(source), schema_(schema) {}
  bool TrailingComment() const { return trailing_comment_; }
  Expr Run() {
    auto parsed = Expression(0);
    Require(Peek() == kEof);
    return std::move(parsed.expr);
  }

 private:
  Text source_;
  bool schema_;
  bool trailing_comment_ = false;
  size_t pos_ = 0;
  size_t captures_ = 0;
  std::set<Text> names_;
  std::string flags_ = "u";
  bool Flag(char c) const { return flags_.find(c) != std::string::npos; }
  uint32_t Peek(size_t ahead = 0) const {
    return pos_ + ahead < source_.size() ? source_[pos_ + ahead] : kEof;
  }
  uint32_t Take() {
    Require(pos_ < source_.size());
    return source_[pos_++];
  }
  bool Eat(uint32_t c) {
    if (Peek() != c) return false;
    ++pos_;
    return true;
  }
  void Skip() {
    if (!Flag('x')) return;
    while (true) {
      if (Space(Peek())) {
        ++pos_;
        continue;
      }
      if (!Eat('#')) return;
      while (Peek() != kEof && Peek() != '\n') ++pos_;
      if (!Eat('\n')) trailing_comment_ = true;
    }
  }
  void Depth(size_t n) const {
    if (schema_)
      Bound(n <= 512);
    else
      Require(n <= 64);
  }
  Ranges Finish(Ranges ranges, bool negate) const {
    bool unicode = Flag('u');
    if (Flag('i')) ranges = Fold(std::move(ranges), unicode);
    if (negate) ranges = Complement(ranges, unicode);
    Require(unicode || ranges.empty() || ranges.back().second < 128);
    return ranges;
  }
  uint32_t Hex(uint32_t kind) {
    Skip();
    bool braces = Eat('{');
    size_t width = kind == 'x' ? 2 : kind == 'u' ? 4 : 8;
    uint32_t cp = 0;
    size_t digits = 0;
    for (;;) {
      Skip();
      if (braces ? Eat('}') : digits == width) break;
      auto c = Take();
      Require(Digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'));
      cp = cp * 16 + (Digit(c) ? c - '0' : (c | 32) - 'a' + 10);
      Require(cp <= kLast);
      ++digits;
    }
    Require(digits && Scalar(cp) &&
            (Flag('u') || braces || kind != 'x' || cp < 128));
    return cp;
  }
  SetItem Token(bool in_class) {
    auto c = Take();
    if (c == '\\') {
      c = Take();
      if (c == 'p' || c == 'P') {
        Require(Flag('u'));
        Skip();
        std::u32string name;
        if (Eat('{')) {
          for (;;) {
            Skip();
            if (Eat('}')) break;
            name += Take();
          }
        } else
          name += Take();
        return {Finish(Property(name), c == 'P')};
      }
      if (Text(U"sSdDwW").find(c) != Text::npos) {
        auto lower = c | 32;
        Text name = lower == 's' ? U"space" : lower == 'w' ? U"word" : U"digit";
        auto ranges = Flag('u') ? PropertyRanges(lower == 's'   ? "@space"
                                                 : lower == 'w' ? "@word"
                                                                : "@digit")
                                : kPosix.at(name);
        return {Finish(std::move(ranges), lower != c)};
      }
      switch (c) {
        case 'a':
          c = 7;
          break;
        case 'f':
          c = 12;
          break;
        case 't':
          c = 9;
          break;
        case 'r':
          c = 13;
          break;
        case 'n':
          c = 10;
          break;
        case 'v':
          c = 11;
          break;
        case 'x':
        case 'u':
        case 'U':
          c = Hex(c);
          break;
        default:
          Require(c < 128 && !Digit(c) && !Alpha(c) && c != '<' && c != '>');
      }
    }
    Require(!in_class || Flag('u') || c < 128);
    return {{{c, c}}, 0, true};
  }
  SetItem Bracket(size_t depth);
  Look Boundary();
  Parsed Group(size_t depth);
  Parsed Atom(size_t depth);
  uint32_t Number();
  Parsed Repeat(Parsed atom);
  Parsed Expression(size_t depth);
};

// Adjacent members form a union. Binary class operators fold left to right.
SetItem Parser::Bracket(size_t depth) {
  Depth(depth + 1);
  Require(Eat('['));
  Skip();
  const bool negate = Eat('^');
  Skip();
  Ranges left, items;
  size_t count = 0, item_depth = 0, left_depth = 0;
  while (Eat('-')) {
    items.emplace_back('-', '-');
    ++count;
    Skip();
  }
  if (!count && Eat(']')) {
    items.emplace_back(']', ']');
    ++count;
  }
  uint32_t op = 0;
  for (;;) {
    Skip();
    const auto c = Peek();
    Require(c != kEof);
    if (c == ']' || ((c == '-' || c == '&' || c == '~') && Peek(1) == c)) {
      auto right = Finish(Unite(std::move(items)), false);
      item_depth += count > 1;
      if (op == 0) {
        left = std::move(right);
        left_depth = item_depth;
      } else {
        left_depth = std::max(left_depth, item_depth) + 1;
        if (op == '&')
          left = Intersect(left, right);
        else if (op == '-')
          left = Subtract(left, right);
        else {
          auto extra = Subtract(right, left);
          left = Subtract(left, right);
          left.insert(left.end(), extra.begin(), extra.end());
          left = Unite(std::move(left));
        }
      }
      Depth(depth + left_depth + 1);
      if (Eat(']')) return {Finish(std::move(left), negate), left_depth + 1};
      pos_ += 2;
      op = c;
      items.clear();
      item_depth = count = 0;
      continue;
    }
    SetItem item;
    if (c == '[') {
      bool ascii = false;
      if (Peek(1) == ':') {
        const bool inverse = Peek(2) == '^';
        size_t start = pos_ + 2 + inverse, end = start;
        while (end < source_.size() && Alpha(source_[end])) ++end;
        if (source_.substr(end, 2) == U":]") {
          auto it = kPosix.find(source_.substr(start, end - start));
          if (it != kPosix.end()) {
            item.ranges = Finish(it->second, inverse);
            ascii = true;
            pos_ = end + 2;
          }
        }
      }
      if (!ascii) item = Bracket(depth + 1);
    } else {
      item = Token(true);
      Skip();
      if (Peek() == '-') {
        const auto mark = pos_++;
        Skip();
        if (Peek() == ']' || Peek() == '-')
          pos_ = mark;
        else {
          auto end = Token(true);
          Require(item.literal && end.literal &&
                  item.ranges[0].first <= end.ranges[0].first);
          item.ranges[0].second = end.ranges[0].first;
        }
      }
    }
    item_depth = std::max(item_depth, item.depth);
    ++count;
    items.insert(items.end(), item.ranges.begin(), item.ranges.end());
  }
}

Look Parser::Boundary() {
  Require(Eat('\\'));
  const auto c = Take();
  const bool u = Flag('u');
  if (c == 'A') return Look::kStart;
  if (c == 'z') return Look::kEnd;
  if (c == 'B') return u ? Look::kNonBoundary : Look::kAsciiNonBoundary;
  if (c == '<') return u ? Look::kWordStart : Look::kAsciiStart;
  if (c == '>') return u ? Look::kWordEnd : Look::kAsciiEnd;
  if (Peek() == '{') {
    const auto mark = pos_++;
    Skip();
    if (Alpha(Peek())) {
      std::u32string name;
      while (!Eat('}')) {
        name += Take();
        Skip();
      }
      if (name == U"start") return u ? Look::kWordStart : Look::kAsciiStart;
      if (name == U"end") return u ? Look::kWordEnd : Look::kAsciiEnd;
      if (name == U"start-half")
        return u ? Look::kStartHalf : Look::kAsciiStartHalf;
      if (name == U"end-half") return u ? Look::kEndHalf : Look::kAsciiEndHalf;
      Require(false);
    }
    pos_ = mark;
  }
  return u ? Look::kBoundary : Look::kAsciiBoundary;
}

Parsed Parser::Group(size_t depth) {
  Skip();
  const auto saved = flags_;
  bool capture = true;
  if (Eat('?')) {
    if (Peek() == '<' || (Peek() == 'P' && Peek(1) == '<')) {
      Eat('P');
      Take();
      static const auto alphabetic = PropertyRanges("alphabetic");
      static const auto number = PropertyRanges("n");
      const auto start = pos_;
      while (Peek() != '>') {
        const bool first = pos_ == start;
        auto c = Take();
        Require(c == '_' || Contains(alphabetic, c) ||
                (!first &&
                 (Contains(number, c) || c == '.' || c == '[' || c == ']')));
      }
      Require(pos_ > start &&
              names_.insert(source_.substr(start, pos_ - start)).second);
      ++pos_;
    } else {
      capture = false;
      std::string seen;
      bool disable = false;
      while (Peek() != ')' && Peek() != ':') {
        auto c = Take();
        Require(Text(U"imsRUux-").find(c) != Text::npos &&
                seen.find(static_cast<char>(c)) == std::string::npos);
        seen += static_cast<char>(c);
        if (c == '-')
          disable = true;
        else if (disable)
          std::erase(flags_, static_cast<char>(c));
        else if (!Flag(c))
          flags_ += static_cast<char>(c);
      }
      Require(seen.empty() || seen.back() != '-');
      if (Eat(')')) {
        Require(!seen.empty());
        return {Expr(), 0, true};
      }
      Require(Eat(':'));
    }
  }
  Depth(depth + 1);
  const auto id = capture ? ++captures_ : 0;
  auto child = Expression(depth + 1);
  Require(Eat(')'));
  flags_ = saved;
  if (capture) {
    Expr group(Kind::kCapture);
    group.capture = id;
    group.children.push_back(std::move(child.expr));
    child.expr = std::move(group);
  }
  ++child.depth;
  return child;
}
Parsed Parser::Atom(size_t depth) {
  if (Eat('(')) return Group(depth);
  if (Peek() == '[') {
    auto item = Bracket(depth);
    return {Class(std::move(item.ranges)), item.depth};
  }
  if (Eat('.')) {
    Require(Flag('u'));
    Ranges excluded;
    if (!Flag('s')) {
      excluded.emplace_back(10, 10);
      if (Flag('R')) excluded.emplace_back(13, 13);
    }
    return {Class(Complement(excluded, true))};
  }
  if (Eat('^'))
    return {Assertion(!Flag('m')  ? Look::kStart
                      : Flag('R') ? Look::kStartCRLF
                                  : Look::kStartLF)};
  if (Eat('$'))
    return {Assertion(!Flag('m')  ? Look::kEnd
                      : Flag('R') ? Look::kEndCRLF
                                  : Look::kEndLF)};
  if (Peek() == '\\' && Text(U"AzbB<>").find(Peek(1)) != Text::npos)
    return {Assertion(Boundary())};
  auto item = Token(false);
  if (item.literal && Flag('i'))
    item.ranges = Fold(std::move(item.ranges), Flag('u'));
  return {Class(std::move(item.ranges))};
}
uint32_t Parser::Number() {
  while (Space(Peek())) ++pos_;
  Require(Digit(Peek()));
  uint64_t n = 0;
  while (Digit(Peek())) {
    n = n * 10 + (Take() - '0');
    Require(n <= std::numeric_limits<uint32_t>::max());
    Skip();
  }
  while (Space(Peek())) ++pos_;
  return static_cast<uint32_t>(n);
}
Parsed Parser::Repeat(Parsed atom) {
  Require(!atom.flags);
  Expr rep(Kind::kRepeat);
  if (Eat('{')) {
    Skip();
    rep.minimum = Number();
    if (Eat(',')) {
      Skip();
      if (Peek() != '}') rep.maximum = Number();
    } else
      rep.maximum = rep.minimum;
    Require(Eat('}') && (!rep.maximum || *rep.maximum >= rep.minimum));
    // Extended mode skips comments before a counted repetition's lazy
    // suffix. An uncounted quantifier requires an adjacent suffix.
    Skip();
  } else {
    auto c = Take();
    if (c == '+')
      rep.minimum = 1;
    else if (c == '?')
      rep.maximum = 1;
  }
  rep.greedy = Eat('?') == Flag('U');
  if (ZeroWidth(atom.expr)) {
    rep.minimum = std::min(rep.minimum, 1u);
    rep.maximum = std::min(rep.maximum.value_or(1), 1u);
  }
  ++atom.depth;
  if (rep.maximum == 0)
    atom.expr = Expr();
  else if (rep.minimum != 1 || rep.maximum != 1) {
    rep.children.push_back(std::move(atom.expr));
    atom.expr = std::move(rep);
  }
  return atom;
}
Parsed Parser::Expression(size_t depth) {
  std::vector<Expr> branches;
  size_t height = 0;
  do {
    std::vector<Expr> seq;
    size_t level = 0;
    for (;;) {
      Skip();
      auto c = Peek();
      if (c == kEof || c == '|' || c == ')') break;
      Require(Text(U"*+?{").find(c) == Text::npos);
      auto atom = Atom(depth);
      Skip();
      while (Text(U"*+?{").find(Peek()) != Text::npos) {
        Depth(depth + atom.depth + 1);
        atom = Repeat(std::move(atom));
        Skip();
      }
      level = std::max(level, atom.depth);
      seq.push_back(std::move(atom.expr));
    }
    height = std::max(height, level + (seq.size() > 1));
    branches.push_back(Concat(std::move(seq)));
  } while (Eat('|'));
  height += branches.size() > 1;
  Depth(depth + height);
  return {Alternate(std::move(branches)), height};
}
}  // namespace
Expr Parse(std::u32string_view pattern, bool schema) {
  return Parser(pattern, schema).Run();
}
}  // namespace q4t::server::regex

namespace q4t::server {
std::string SchemaSearchPattern(std::string_view pattern) {
  // A line comment in extended mode must end before the closing wrapper.
  // Keep the exact byte budget. Only touch a confirmed trailing comment,
  // never a literal hash, escaped hash or class member.
  regex::Bound(pattern.size() <= regex::kPattern);
  std::string result = "(?s:.*)(?:";
  const auto hash = pattern.rfind('#');
  if (hash != pattern.npos && pattern.find('\n', hash) == pattern.npos) {
    const auto source = regex::Decode(pattern);
    regex::Parser parser(source, true);
    (void)parser.Run();
    if (parser.TrailingComment()) {
      result += pattern.substr(0, hash);
      result.append(pattern.size() - hash - 1, ' ');
      result += '\n';
      return result + ")(?s:.*)";
    }
  }
  result += pattern;
  return result + ")(?s:.*)";
}
}  // namespace q4t::server
