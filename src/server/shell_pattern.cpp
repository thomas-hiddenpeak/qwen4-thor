#include "shell_pattern.h"

#include <algorithm>
#include <charconv>
#include <span>

#include "regex_syntax/internal.h"

namespace q4t::server::detail::shell {
namespace {
constexpr uint32_t kEnd = 0x110000;
bool Word(uint32_t ch) {
  return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'z') ||
         (ch >= 'A' && ch <= 'Z') || ch == '_';
}
void Valid(bool ok) {
  if (!ok) throw Failure{"invalid regular expression", 2};
}
uint32_t Rune(View bytes, size_t& pos) {
  if (pos >= bytes.size()) return kEnd;
  uint32_t ch = static_cast<unsigned char>(bytes[pos++]);
  if (ch < 128) return ch;
  if (ch < 0xc2 || ch >= 0xf5) return 0xfffd;
  size_t count = ch < 0xe0 ? 1 : ch < 0xf0 ? 2 : 3;
  ch &= 0x3f >> count;
  for (size_t i = 0; i < count; ++i) {
    if (pos + i >= bytes.size() || (bytes[pos + i] & 0xc0) != 0x80)
      return 0xfffd;
    ch = (ch << 6) | (bytes[pos + i] & 63);
  }
  if (!regex::Scalar(ch) || (count == 2 && ch < 0x800) ||
      (count == 3 && ch < 0x10000))
    return 0xfffd;
  pos += count;
  return ch;
}
bool Assertion(unsigned op, uint32_t before, uint32_t after) {
  switch (op) {
    case '^':
      return before == kEnd;
    case '$':
      return after == kEnd;
    case '<':
      return !Word(before) && Word(after);
    case '>':
      return Word(before) && !Word(after);
    case 'b':
      return Word(before) != Word(after);
    default:
      return Word(before) == Word(after);
  }
}
template <class F>
bool Matches(uint32_t c, bool fold, F match) {
  if (match(c)) return true;
  if (!fold) return false;
  const auto pairs = regex::CaseTable();
  auto it = std::lower_bound(pairs.begin(), pairs.end(), regex::Range{c, 0});
  for (; it != pairs.end() && it->first == c; ++it)
    if (match(it->second)) return true;
  return false;
}
}  // namespace

Text Glob(View raw, bool whole) {
  Text out = whole ? "^" : "";
  bool bracket = false;
  for (size_t i = 0; i < raw.size(); ++i) {
    char c = raw[i];
    if (bracket) {
      if (c == ']') bracket = false;
      if (c == '!' && raw[i - 1] == '[') c = '^';
      out += c;
    } else if (c == '*')
      out += ".*";
    else if (c == '?')
      out += '.';
    else if (c == '[' && raw.find(']', i + 1) != View::npos) {
      out += c;
      bracket = true;
    } else {
      if (View("\\.[]()+{}|^$").contains(c)) out += '\\';
      out += c;
    }
    Require(out.size() <= 16384);
  }
  if (whole) out += '$';
  return out;
}
Text BasicPattern(View pattern, bool sed) {
  Text text;
  bool bracket = false;
  for (size_t i = 0; i < pattern.size(); ++i) {
    char ch = pattern[i];
    if (ch == '\\' && i + 1 < pattern.size()) {
      char c = pattern[++i];
      if (bracket || !(sed ? View("()+?|{}") : View("()|")).contains(c))
        text += '\\';
      text += c;
    } else {
      if (ch == '[') bracket = true;
      if (ch == ']') bracket = false;
      if (!bracket && View("()+?|{}").contains(ch)) text += '\\';
      text += ch;
    }
  }
  return text;
}

// Build the program in reverse, threading each atom into its continuation.
// Repeats use a bounded number of instructions even for nested quantities.
class Pattern::Compiler {
 public:
  Compiler(Pattern& target, View pattern, bool fold)
      : target_(target), text_(pattern), fold_(fold) {}
  unsigned Build() {
    auto tree = Alternatives(0);
    Valid(text_.empty());
    target_.groups_ = std::min(groups_, 9u);
    auto end = Emit(kMatch, 0, 0);
    return Compile(tree, end, 0);
  }

 private:
  enum Part { kAtom, kSequence, kChoice, kRepeat, kGroup };
  struct Tree {
    explicit Tree(Part kind) : kind(kind) {}
    Part kind;
    Op op = kRune;
    unsigned arg = 0, lo = 0, hi = 0;
    bool flag = false;
    std::pmr::vector<Tree> children;
  };
  Pattern& target_;
  View text_;
  bool fold_;
  unsigned groups_ = 0;
  static constexpr unsigned kForever = ~0u;
  size_t steps_ = 0;
  unsigned Emit(Op op, unsigned arg, unsigned next, unsigned other = 0,
                bool fold = false) {
    Require(target_.code_.size() < 16384);
    target_.code_.push_back({op, arg, next, other, fold});
    return target_.code_.size() - 1;
  }
  bool Eat(char c) {
    if (!text_.starts_with(c)) return false;
    text_.remove_prefix(1);
    return true;
  }
  char Take() {
    Valid(!text_.empty());
    auto c = text_.front();
    text_.remove_prefix(1);
    return c;
  }
  unsigned Number() {
    unsigned n = 0;
    auto [ptr, ec] =
        std::from_chars(text_.data(), text_.data() + text_.size(), n);
    Valid(ec == std::errc() && n <= 1000);
    text_.remove_prefix(ptr - text_.data());
    return n;
  }
  uint32_t Character() {
    if (!Eat('\\')) {
      size_t pos = 0;
      auto c = Rune(text_, pos);
      Valid(c != kEnd);
      text_.remove_prefix(pos);
      return c;
    }
    char c = Take();
    if (c == 'n') return '\n';
    if (c == 't') return '\t';
    if (c == 'r') return '\r';
    if (c == 'f') return '\f';
    if (c == 'v') return '\v';
    if (c == 'a') return '\a';
    if (c == 'x' || c == 'u') {
      bool brace = Eat('{');
      size_t n = brace ? text_.find('}') : c == 'x' ? 2 : 4;
      Valid(n && n <= 8 && n <= text_.size());
      uint32_t rune = 0;
      auto [p, e] = std::from_chars(text_.data(), text_.data() + n, rune, 16);
      Valid(e == std::errc() && p == text_.data() + n && regex::Scalar(rune));
      text_.remove_prefix(n + brace);
      return rune;
    }
    Valid(!Word(c) || c == '_');
    return static_cast<unsigned char>(c);
  }
  static void Named(Ranges& ranges, View name) {
    auto add = [&](unsigned a, unsigned b) { ranges.emplace_back(a, b); };
    if (name == "blank") {
      add(9, 9);
      add(32, 32);
    } else if (name == "space") {
      add(9, 13);
      add(32, 32);
    } else if (name == "cntrl") {
      add(0, 31);
      add(127, 127);
    } else if (name == "ascii")
      add(0, 127);
    else if (name == "graph")
      add(33, 126);
    else if (name == "print")
      add(32, 126);
    else if (name == "punct") {
      add(33, 47);
      add(58, 64);
      add(91, 96);
      add(123, 126);
    } else if (name == "xdigit") {
      add('0', '9');
      add('a', 'f');
      add('A', 'F');
    } else {
      auto prior = ranges.size();
      if (name == "digit" || name == "word" || name == "alnum") add('0', '9');
      if (name == "alpha" || name == "word" || name == "alnum" ||
          name == "lower")
        add('a', 'z');
      if (name == "alpha" || name == "word" || name == "alnum" ||
          name == "upper")
        add('A', 'Z');
      if (name == "word") add('_', '_');
      Valid(ranges.size() > prior);
    }
  }
  static void Normalize(Ranges& list, bool negate) {
    std::ranges::sort(list);
    size_t use = 0;
    for (auto range : list) {
      if (use && range.first <= list[use - 1].second + 1)
        list[use - 1].second = std::max(list[use - 1].second, range.second);
      else
        list[use++] = range;
    }
    list.resize(use);
    if (negate) {
      Ranges inverse;
      uint32_t n = 0;
      for (auto [a, b] : list) {
        if (a > n) inverse.emplace_back(n, a - 1);
        n = b + 1;
      }
      if (n < kEnd) inverse.emplace_back(n, kEnd - 1);
      list = std::move(inverse);
    }
  }
  bool Special(Ranges& ranges) {
    if (text_.starts_with("[:")) {
      auto end = text_.find(":]", 2);
      Valid(end != text_.npos);
      Named(ranges, text_.substr(2, end - 2));
      text_.remove_prefix(end + 2);
      return true;
    }
    if (text_.size() < 2 || text_[0] != '\\' ||
        !View("wWsSdDpP").contains(text_[1]))
      return false;
    text_.remove_prefix(1);
    char c = Take();
    Ranges group;
    if (c == 'p' || c == 'P') {
      bool braced = Eat('{');
      size_t n = braced ? text_.find('}') : 1;
      Valid(n && n <= text_.size());
      Text key(text_.substr(0, n));
      text_.remove_prefix(n + braced);
      for (auto& ch : key)
        if (ch >= 'A' && ch <= 'Z') ch += 'a' - 'A';
      auto values = regex::PropertyTable(key);
      Valid(!values.empty());
      group.assign(values.begin(), values.end());
    } else
      Named(group, c == 's' || c == 'S'   ? "space"
                   : c == 'w' || c == 'W' ? "word"
                                          : "digit");
    Normalize(group, c >= 'A' && c <= 'Z');
    ranges.insert(ranges.end(), group.begin(), group.end());
    return true;
  }
  Tree Atom(unsigned depth) {
    Tree out(kAtom);
    out.flag = fold_;
    if (Eat('(')) {
      bool saved = fold_;
      unsigned id = 0;
      if (Eat('?')) {
        bool flag = false;
        if (Eat('i')) {
          fold_ = true;
          flag = true;
        } else if (text_.starts_with("-i")) {
          fold_ = false;
          text_.remove_prefix(2);
          flag = true;
        }
        if (flag && Eat(')')) return Tree(kSequence);
        Valid(Eat(':'));
      } else
        id = ++groups_;
      auto sub = Alternatives(depth + 1);
      Valid(Eat(')'));
      fold_ = saved;
      if (!id || id >= 10) return sub;
      out.kind = kGroup;
      out.arg = id;
      out.children.push_back(std::move(sub));
      return out;
    }
    if (Eat('.'))
      out.op = kAny;
    else if (text_.starts_with('^') || text_.starts_with('$')) {
      out.op = kLook;
      out.arg = Take();
    } else if (text_.size() >= 2 && text_[0] == '\\' &&
               View("bB<>Az").contains(text_[1])) {
      out.op = kLook;
      text_.remove_prefix(1);
      char c = Take();
      out.arg = c == 'A' ? '^' : c == 'z' ? '$' : c;
    } else {
      Ranges ranges;
      bool bracket = Eat('[');
      bool negate = bracket && Eat('^');
      if (bracket) {
        do {
          Valid(!text_.empty());
          if (Special(ranges)) continue;
          uint32_t a = Character(), b = a;
          if (text_.size() >= 2 && text_[0] == '-' && text_[1] != ']') {
            Take();
            b = Character();
            Valid(a <= b);
          }
          ranges.emplace_back(a, b);
        } while (!Eat(']'));
      } else if (!Special(ranges)) {
        Valid(!text_.empty() && !View("*+?").contains(text_[0]));
        out.arg = Character();
        return out;
      }
      Normalize(ranges, false);
      out.op = kRange;
      out.arg = 2 * target_.classes_.size() + negate;
      target_.classes_.push_back(std::move(ranges));
    }
    return out;
  }
  Tree Alternatives(unsigned depth) {
    Require(depth < 48);
    Tree alt(kChoice);
    do {
      Tree seq(kSequence);
      while (!text_.empty() && !text_.starts_with(')') &&
             !text_.starts_with('|')) {
        auto atom = Atom(depth);
        Tree repeat(kRepeat);
        if (Eat('*'))
          repeat.hi = kForever;
        else if (Eat('+')) {
          repeat.lo = 1;
          repeat.hi = kForever;
        } else if (Eat('?'))
          repeat.hi = 1;
        else if (text_.size() > 1 && text_[0] == '{' && text_[1] >= '0' &&
                 text_[1] <= '9') {
          Take();
          repeat.lo = Number();
          repeat.hi = repeat.lo;
          if (Eat(','))
            repeat.hi = text_.starts_with('}') ? kForever : Number();
          Valid(Eat('}') && repeat.lo <= repeat.hi);
        } else {
          seq.children.push_back(std::move(atom));
          continue;
        }
        repeat.flag = Eat('?');
        repeat.children.push_back(std::move(atom));
        seq.children.push_back(std::move(repeat));
      }
      alt.children.push_back(std::move(seq));
    } while (Eat('|'));
    return alt;
  }
  unsigned Compile(const Tree& tree, unsigned next, unsigned depth) {
    Require(++steps_ < 65536 && depth < 256);
    auto child = [&](const Tree& t, unsigned at) {
      return Compile(t, at, depth + 1);
    };
    switch (tree.kind) {
      case kAtom:
        return Emit(tree.op, tree.arg, next, 0, tree.flag);
      case kSequence:
        for (auto it = tree.children.rbegin(); it != tree.children.rend(); ++it)
          next = child(*it, next);
        return next;
      case kChoice: {
        auto it = tree.children.rbegin();
        auto first = child(*it, next);
        while (++it != tree.children.rend())
          first = Emit(kSplit, 0, child(*it, next), first);
        return first;
      }
      case kGroup: {
        auto end = Emit(kSave, tree.arg * 2 + 1, next);
        return Emit(kSave, tree.arg * 2, child(tree.children[0], end));
      }
      case kRepeat: {
        if (tree.hi == kForever) {
          auto loop = Emit(kSplit, 0, next, next);
          auto inner = child(tree.children[0], loop);
          auto& split = target_.code_[loop];
          (tree.flag ? split.other : split.next) = inner;
          next = loop;
        } else
          for (unsigned i = tree.lo; i < tree.hi; ++i) {
            auto branch = child(tree.children[0], next);
            next = Emit(kSplit, 0, tree.flag ? next : branch,
                        tree.flag ? branch : next);
          }
        for (unsigned i = 0; i < tree.lo; ++i)
          next = child(tree.children[0], next);
        return next;
      }
    }
    throw Abort{};
  }
};

Pattern::Pattern(View pattern, bool fold, bool extended) {
  Valid(pattern.size() <= 16384 && !pattern.contains('\0'));
  auto source = extended ? Text(pattern) : BasicPattern(pattern, true);
  root_ = Compiler(*this, source, fold).Build();
  seen_.resize(code_.size());
}
View Pattern::Group(View line, size_t i) const {
  if (i >= 10) return {};
  auto lo = result_[2 * i], hi = result_[2 * i + 1];
  return lo == View::npos || hi == View::npos ? View{}
                                              : line.substr(lo, hi - lo);
}
bool Pattern::Search(View line, size_t start) {
  if (start > line.size()) return false;
  bool matched = false;
  current_.clear();
  size_t pos = start;
  uint32_t before = start ? static_cast<unsigned char>(line[start - 1]) : kEnd;
  for (;;) {
    size_t end = pos;
    auto rune = Rune(line, end);
    // New starts follow all existing paths. Once a match is pending only
    // higher-priority continuations may displace it.
    if (!matched) {
      Thread launch{root_, {}};
      launch.slots.fill(View::npos);
      launch.slots[0] = pos;
      current_.push_back(launch);
    }
    Require(++generation_ != 0);
    next_.clear();
    for (auto thread : current_) {
      stack_.clear();
      stack_.push_back(thread);
      while (!stack_.empty()) {
        Require(remaining_ > 0);
        --remaining_;
        auto t = stack_.back();
        stack_.pop_back();
        if (seen_[t.pc] == generation_) continue;
        seen_[t.pc] = generation_;
        auto op = code_[t.pc];
        if (op.op == kMatch) {
          result_ = t.slots;
          result_[1] = pos;
          matched = true;
          goto complete;
        }
        t.pc = op.next;
        if (op.op == kSplit) {
          stack_.push_back({op.other, t.slots});
          stack_.push_back(t);
        } else if (op.op == kSave) {
          t.slots[op.arg] = pos;
          stack_.push_back(t);
        } else if (op.op == kLook) {
          if (Assertion(op.arg, before, rune)) stack_.push_back(t);
        } else if (rune != kEnd) {
          bool hit = op.op == kAny
                         ? rune != '\n'
                         : Matches(rune, op.fold, [&](uint32_t c) {
                             if (op.op == kRune) return c == op.arg;
                             auto& ranges = classes_[op.arg / 2];
                             auto it = std::lower_bound(
                                 ranges.begin(), ranges.end(), c,
                                 [](const auto& r, uint32_t n) {
                                   return r.second < n;
                                 });
                             return it != ranges.end() && it->first <= c;
                           });
          if (op.op == kRange && (op.arg & 1)) hit = !hit;
          if (hit) next_.push_back(t);
        }
      }
    }
  complete:
    if (rune == kEnd || (matched && next_.empty())) return matched;
    before = rune;
    pos = end;
    current_.swap(next_);
  }
}
}  // namespace q4t::server::detail::shell
