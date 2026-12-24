#include "syntax.h"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <set>
#include <stdexcept>

#include "../custom_regex.h"
#include "q4t/io/json.h"
#include "q4t/text/unicode.h"

namespace q4t::server::grammar {
namespace {
using View = std::string_view;
using E = Expression;
class SyntaxError final : public std::runtime_error {
 public:
  SyntaxError() : std::runtime_error("invalid output grammar") {}
};
void Check(bool ok) {
  if (!ok) throw SyntaxError();
}
void Limit(bool ok) {
  if (!ok) throw std::length_error("output grammar syntax budget exceeded");
}
bool Digit(char c) { return c >= '0' && c <= '9'; }
bool Upper(char c) { return c >= 'A' && c <= 'Z'; }
bool Name(char c) { return Upper(c) || (c >= 'a' && c <= 'z') || c == '_'; }
bool Terminal(View name) {
  if (name.starts_with('_')) name.remove_prefix(1);
  return !name.empty() && Upper(name.front());
}

class Reader {
 public:
  Reader(View input, bool lark) : data_(input), lark_(lark) {
    Limit(data_.size() <= 2 * 1024 * 1024);
    if (lark) ignore_ = syntax_.Call("$ignore");
  }
  Syntax Read() {
    std::vector<int> ignored;
    while (true) {
      Space(true);
      if (data_.empty()) break;
      if (lark_ && Eat("%import")) {
        Import();
      } else if (lark_ && Eat("%grammar_options")) {
        Options();
      } else if (lark_ && Eat("%ignore")) {
        lexical_ = true;
        ignored.push_back(Choice(0));
      } else {
        auto name = Symbol();
        lexical_ = lark_ && Terminal(name);
        bool typed_lexeme = false;
        Space();
        int suffix = -1;
        if (lark_ && Eat("[")) {
          Check(!lexical_);
          suffix = Attributes(&typed_lexeme);
          if (lexical_ && !typed_lexeme) lexemes_.insert(name);
          Space();
        }
        Check(Eat(lark_ ? ":" : "::="));
        int body = Choice(0);
        // A temperature annotation selects one terminal body in this
        // dialect. Its trailing skip is part of the rule itself.
        if (typed_lexeme)
          body = syntax_.Group(E::kSequence, {body, ignore_});
        else if (suffix >= 0)
          body = syntax_.Group(E::kSequence, {body, suffix});
        Define(name, body);
      }
      Space();
      Check(data_.empty() || Eat("\n"));
    }
    if (lark_) {
      auto skip =
          ignored.empty()
              ? syntax_.Literal("")
              : syntax_.Repeat(syntax_.Group(E::kChoice, std::move(ignored)), 0,
                               -1);
      Define("$ignore", skip);
    }
    auto& definitions = syntax_.definitions;
    const auto root = definitions.find(lark_ ? "start" : "root");
    Check(root != definitions.end());
    syntax_.root = root->second;
    for (const auto& node : syntax_.nodes)
      if (node.kind == E::kCall) Check(definitions.contains(node.text));
    // A forward reference may name a rule with a stop/suffix. Such a rule
    // consumes one lexeme, so the skip follows the entire matched value.
    for (int id : lexical_references_)
      Check(imported_.contains(syntax_.nodes[id].text));
    for (int id : references_) {
      auto name = syntax_.nodes[id].text;
      if (!lexemes_.contains(name)) continue;
      int call = syntax_.Call(name);
      E sequence(E::kSequence);
      sequence.children = {call, ignore_};
      syntax_.nodes[id] = std::move(sequence);
    }
    if (initial_skip_)
      syntax_.root = syntax_.Group(E::kSequence, {ignore_, syntax_.root});
    return std::move(syntax_);
  }

 private:
  void Define(const std::string& name, int node) {
    Limit(syntax_.definitions.size() < 65536);
    Check(syntax_.definitions.emplace(name, node).second);
  }
  bool Eat(View s) {
    if (!data_.starts_with(s)) return false;
    data_.remove_prefix(s.size());
    return true;
  }
  void Space(bool lines = false) {
    while (!data_.empty()) {
      if (Eat(" ") || Eat("\t") || Eat("\r") || (lines && Eat("\n"))) continue;
      if (!Eat("#") && !(lark_ && Eat("//"))) break;
      data_.remove_prefix(std::min(data_.find('\n'), data_.size()));
    }
  }
  char Peek() const { return data_.empty() ? 0 : data_.front(); }
  std::string Identifier() {
    Space();
    Check(Name(Peek()));
    size_t n = 1;
    while (n < data_.size() &&
           (Name(data_[n]) || Digit(data_[n]) || (!lark_ && data_[n] == '-')))
      ++n;
    Limit(n <= 1024);
    auto result = std::string(data_.substr(0, n));
    data_.remove_prefix(n);
    return result;
  }
  bool Prefixed() const {
    return lark_ && data_.size() > 1 && (Peek() == '!' || Peek() == '?') &&
           Name(data_[1]);
  }
  std::string Symbol() {
    if (Prefixed()) data_.remove_prefix(1);
    return Identifier();
  }
  int Number() {
    Space();
    Check(Digit(Peek()));
    int n = 0;
    while (Digit(Peek())) {
      n = n * 10 + Peek() - '0';
      Limit(n <= 16777216);
      data_.remove_prefix(1);
    }
    Space();
    return n;
  }
  int Scalar(bool in_class) {
    if (!Eat("\\")) {
      uint32_t cp;
      size_t offset = 0;
      Check(text::unicode::Read(data_, &offset, &cp));
      data_.remove_prefix(offset);
      return static_cast<int>(cp);
    }
    Check(!data_.empty());
    auto c = Peek();
    data_.remove_prefix(1);
    if (c == 'x' || c == 'u' || c == 'U') {
      const size_t size = c == 'x' ? 2 : c == 'u' ? 4 : 8;
      Check(data_.size() >= size);
      unsigned cp = 0;
      auto end = data_.data() + size;
      auto [stop, error] = std::from_chars(data_.data(), end, cp, 16);
      Check(error == std::errc() && stop == end && cp <= 0x10ffff);
      data_.remove_prefix(size);
      return cp;
    }
    constexpr View escapes = "abfnrtv0";
    auto position = escapes.find(c);
    if (position != View::npos) return "\a\b\f\n\r\t\v\0"[position];
    Check(View("\\\"'/").contains(c) || (in_class && View("[]^-").contains(c)));
    return c;
  }
  std::string Quoted() {
    char quote = Peek();
    Check(quote == '"' || quote == '\'');
    data_.remove_prefix(1);
    std::string value;
    while (!data_.empty() && Peek() != quote) {
      int cp = Scalar(false);
      if (cp >= 0xd800 && cp <= 0xdbff) {
        int second = Scalar(false);
        Check(second >= 0xdc00 && second <= 0xdfff);
        cp = 0x10000 + (cp - 0xd800) * 1024 + (second - 0xdc00);
      }
      Check(cp < 0xd800 || cp > 0xdfff);
      text::unicode::Append(cp, &value);
    }
    Check(!data_.empty());
    data_.remove_prefix(1);
    return value;
  }
  int Class() {
    E node(E::kScalars);
    node.negate = Eat("^");
    while (!Eat("]")) {
      int lo = Scalar(true), hi = lo;
      if (!data_.starts_with("-]") && Eat("-")) hi = Scalar(true);
      Check(hi >= lo);
      node.ranges.emplace_back(lo, hi);
    }
    Check(!node.ranges.empty());
    return syntax_.Add(std::move(node));
  }
  int Atom(int depth) {
    if (Eat("(")) {
      int id = Choice(depth + 1);
      Check(Eat(")"));
      return id;
    }
    if (Eat("[")) {
      if (!lark_) return Class();
      int id = Choice(depth + 1);
      Check(Eat("]"));
      return syntax_.Repeat(id, 0, 1);
    }
    int id;
    if (Peek() == '"' || Peek() == '\'') {
      auto literal = Quoted();
      Space();
      if (lark_ && Eat("..")) {
        Space();
        auto last = Quoted();
        auto scalar = [](View s) {
          uint32_t cp;
          size_t n = 0;
          Check(text::unicode::Read(s, &n, &cp) && n == s.size());
          return cp;
        };
        E node(E::kScalars);
        auto lo = scalar(literal), hi = scalar(last);
        Check(lo <= hi);
        node.ranges.emplace_back(lo, hi);
        id = syntax_.Add(std::move(node));
      } else {
        id = syntax_.Literal(std::move(literal));
      }
    } else {
      auto identifier = Symbol();
      bool terminal = Terminal(identifier);
      id = syntax_.Call(std::move(identifier));
      if (!terminal) {
        if (lark_ && !lexical_) references_.push_back(id);
        if (lark_ && lexical_) lexical_references_.push_back(id);
        return id;
      }
    }
    if (lark_ && !lexical_) return syntax_.Group(E::kSequence, {id, ignore_});
    return id;
  }
  int Item(int depth) {
    int id = Atom(depth);
    Space();
    if (Eat("*")) return syntax_.Repeat(id, 0, -1);
    if (Eat("+")) return syntax_.Repeat(id, 1, -1);
    if (!Prefixed() && Eat("?")) return syntax_.Repeat(id, 0, 1);
    if (lark_ && Eat("~")) {
      int minimum = Number();
      int maximum = Eat("..") ? Number() : minimum;
      return syntax_.Repeat(id, minimum, maximum);
    }
    if (Eat("{")) {
      Space();
      int minimum = lark_ && Peek() == ',' ? 0 : Number();
      int maximum = minimum;
      if (Eat(",")) {
        Space();
        maximum = Peek() == '}' ? -1 : Number();
      }
      Check(Eat("}"));
      return syntax_.Repeat(id, minimum, maximum);
    }
    return id;
  }
  int Choice(int depth) {
    Limit(depth <= 128);
    std::vector<int> alternatives;
    for (;;) {
      std::vector<int> sequence;
      for (;;) {
        Space(depth > 0);
        if (data_.empty() || View("\n)]|").contains(Peek())) break;
        if (lark_ && Eat("->")) {
          Identifier();
          Space();
          break;
        }
        sequence.push_back(Item(depth));
      }
      Check(lark_ || !sequence.empty());
      alternatives.push_back(syntax_.Group(E::kSequence, std::move(sequence)));
      if (!depth && Peek() == '\n') {
        auto previous = data_;
        Space(true);
        if (Peek() != '|') data_ = previous;
      }
      if (!Eat("|")) break;
    }
    return syntax_.Group(E::kChoice, std::move(alternatives));
  }
  void Import();
  void Options();
  int Attributes(bool* typed_lexeme);
  View data_;
  bool lark_;
  bool lexical_ = false;
  bool initial_skip_ = false;
  std::set<std::string> lexemes_, imported_;
  std::vector<int> references_, lexical_references_;
  int ignore_ = -1;
  Syntax syntax_;
};

void Reader::Options() {
  Space();
  Check(Peek() == '{');
  auto end = data_.find('}');
  Check(end != View::npos);
  io::Json options;
  Check(io::ParseJson(std::string(data_.substr(0, end + 1)), &options, true)
            .ok() &&
        options.IsObject());
  data_.remove_prefix(end + 1);
  for (auto& [key, value] : options.object) {
    Check(value.IsBool());
    if (key == "allow_initial_skip")
      initial_skip_ |= value.boolean;
    else
      Check((key == "no_forcing" || key == "allow_invalid_utf8") &&
            !value.boolean);
  }
}

// The custom tool interface exposes the recognized string. Capture names,
// temperature and annotations were syntax-checked by the prior parser but
// never changed sampling or the worker's own token and memory limits.
int Reader::Attributes(bool* typed_lexeme) {
  std::set<std::string> seen;
  int suffix = -1;
  Space();
  while (!Eat("]")) {
    auto key = Identifier();
    Check(seen.insert(key).second);
    Space();
    if (key == "lazy") {
      lexical_ = true;
    } else if (key == "capture" && Peek() != '=') {
      // Use the rule name.
    } else {
      Check(Eat("="));
      Space();
      if (key == "max_tokens" || key == "max_chars") {
        int value = Number();
        if (key == "max_tokens") Check(value > 0 && value <= 1000000);
      } else if (key == "temperature") {
        lexical_ = *typed_lexeme = true;
        double value = 0;
        auto [end, error] =
            std::from_chars(data_.data(), data_.data() + data_.size(), value);
        Check(error == std::errc{} && std::isfinite(value) && value >= 0);
        data_.remove_prefix(end - data_.data());
      } else if (key == "capture" || key == "stop_capture") {
        Check(!Quoted().empty());
      } else {
        Check((key == "stop" || key == "suffix") && suffix < 0);
        auto value = Quoted();
        Check(!value.empty());
        suffix = syntax_.Literal(std::move(value));
        lexical_ = true;
      }
    }
    Space();
    if (!Eat(",")) {
      Check(Eat("]"));
      break;
    }
    Space();
  }
  Check(!seen.contains("stop_capture") || suffix >= 0);
  return suffix;
}

// Standalone definitions keep an imported lexer terminal independent of all
// user-defined names. Whitespace insertion applies to uses, never its body.
std::string Common(View name) {
  constexpr View sign = "[+\\-]?";
  const std::string decimal = R"(([0-9]+ "." [0-9]* | "." [0-9]+))";
  const std::string exp = R"([eE] [+\-]? [0-9]+)";
  if (name == "DIGIT") return "[0-9]";
  if (name == "HEXDIGIT") return "[0-9a-fA-F]";
  if (name == "INT") return "[0-9]+";
  if (name == "SIGNED_INT") return std::string(sign) + " [0-9]+";
  if (name == "DECIMAL") return decimal;
  if (name == "_EXP") return exp;
  std::string prefix;
  if (name.starts_with("SIGNED_")) {
    name.remove_prefix(7);
    prefix = sign;
  }
  if (name == "FLOAT" || name == "NUMBER")
    return prefix + " (" + decimal + " (" + exp + ")? | [0-9]+ (" + exp +
           (name == "FLOAT" ? "))" : ")?)");
  Check(prefix.empty());
  if (name == "ESCAPED_STRING")
    return R"ebnf("\"" ([^"\\] | "\\" [^\n])* "\"")ebnf";
  if (name == "LCASE_LETTER") return "[a-z]";
  if (name == "UCASE_LETTER") return "[A-Z]";
  if (name == "LETTER") return "[a-zA-Z]";
  if (name == "WORD") return "[a-zA-Z]+";
  if (name == "CNAME") return "[a-zA-Z_] [a-zA-Z0-9_]*";
  if (name == "WS_INLINE") return R"([ \t]+)";
  if (name == "WS") return R"([ \t\r\n\f]+)";
  if (name == "CR") return R"("\r")";
  if (name == "LF") return R"("\n")";
  if (name == "NEWLINE") return R"(("\r"? "\n")+)";
  if (name == "SH_COMMENT") return R"("#" [^\n]*)";
  if (name == "CPP_COMMENT") return R"("//" [^\n]*)";
  if (name == "C_COMMENT") return R"("/*" [^*]* "*"+ ([^*/] [^*]* "*"+)* "/")";
  if (name == "SQL_COMMENT") return R"("--" [^\n]*)";
  throw SyntaxError();
}
void Reader::Import() {
  Space();
  Check(Eat("common"));
  Space();
  bool group = Eat("(");
  Check(group || Eat("."));
  do {
    auto name = Identifier();
    Space();
    auto alias = !group && Eat("->") ? Identifier() : name;
    imported_.insert(alias);
    lexemes_.insert(alias);
    auto source = Common(name);
    auto remaining = data_;
    data_ = source;
    lark_ = false;
    Define(alias, Choice(0));
    Check(data_.empty());
    data_ = remaining;
    lark_ = true;
  } while (group && Eat(","));
  if (group) Check(Eat(")"));
}
}  // namespace

int Syntax::Add(Expression node) {
  Limit(nodes.size() < 262144);
  const int id = nodes.size();
  nodes.push_back(std::move(node));
  return id;
}
int Syntax::Literal(std::string value) {
  E node(E::kBytes);
  node.text = std::move(value);
  return Add(std::move(node));
}
int Syntax::Call(std::string name) {
  E node(E::kCall);
  node.text = std::move(name);
  return Add(std::move(node));
}
int Syntax::Group(E::Kind kind, std::vector<int> items) {
  if (items.size() == 1) return items[0];
  E node(kind);
  node.children = std::move(items);
  return Add(std::move(node));
}
int Syntax::Repeat(int element, int minimum, int maximum) {
  Check(minimum >= 0 && (maximum < 0 || maximum >= minimum));
  if (!maximum) return Literal("");
  if (minimum == 1 && maximum == 1) return element;
  E node(E::kRepeat);
  node.children.push_back(element);
  node.minimum = minimum;
  node.maximum = maximum;
  return Add(std::move(node));
}
Syntax ParseEbnf(View text) { return Reader(text, false).Read(); }
Syntax ParseLark(View text) {
  // Only client syntax gets a compile error. A malformed generated EBNF
  // program, exhausted limits or a broken worker must retain its own status.
  try {
    return Reader(text, true).Read();
  } catch (const SyntaxError&) {
    throw InvalidLark();
  }
}
}  // namespace q4t::server::grammar
