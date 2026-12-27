#include "shell_workspace.h"

#include "shell_pattern.h"
#include <deque>

#include <algorithm>
#include <charconv>
#include <cctype>
#include <optional>
#include "q4t/server/lifetime.h"

namespace q4t::server::detail::shell {
namespace {
using Words = std::pmr::vector<View>;
bool NameChar(char c) {
  return std::isalnum(static_cast<unsigned char>(c)) || c == '_';
}
bool Variable(View s) {
  return !s.empty() && !std::isdigit(static_cast<unsigned char>(s.front())) &&
         std::ranges::all_of(s, NameChar);
}
void Syntax(bool ok) {
  if (!ok) throw Failure{"bash: syntax error", 2};
}
bool OneOf(View word, std::initializer_list<View> values) {
  return std::ranges::find(values, word) != values.end();
}
constexpr View kOperators[] = {"2>&1", "1>&2", "2>>", "1>>", "<<<", "&&", "||",
                               "|&",   ">>",   "2>",  "1>",  ">&",  "<<", ";",
                               "|",    "<",    ">",   "(",   ")",   "&"};
bool Redirect(View word) {
  return OneOf(word, {">", "1>", ">>", "1>>", "2>", "2>>", ">&", "2>&1", "1>&2",
                      "<", "<<<", "<<", "<<'"});
}

// Scan complete nested words before splitting statements. Text returned by
// command substitution never enters the lexer again.
size_t Match(View s, size_t start, size_t depth) {
  Require(depth < 32);
  char open = s[start];
  char close = open == '(' ? ')' : open == '{' ? '}' : open;
  for (size_t i = start + 1; i < s.size(); ++i) {
    char c = s[i];
    if (c == close) return i;
    if (open == '\'') continue;
    if (c == '\\') {
      ++i;
      continue;
    }
    if ((c == '$' && i + 1 < s.size() && (s[i + 1] == '(' || s[i + 1] == '{')))
      i = Match(s, i + 1, depth + 1);
    else if (c == '`' || (open != '"' &&
                          (c == '\'' || c == '"' || (open == '(' && c == '('))))
      i = Match(s, i, depth + 1);
  }
  throw Failure{
      "bash: line " +
          Decimal(1 + std::count(s.begin(), s.begin() + start, '\n')) +
          ": unexpected EOF while looking for matching `" + close + "'",
      2};
}

Words Tokenize(View s) {
  Words tokens;
  auto add = [&](View text) {
    Require(tokens.size() < 16384);
    tokens.push_back(text);
  };
  size_t i = 0;
  // Record a here-document as an opaque input word. Its lines never become
  // tokens in the surrounding command, even if they contain operators.
  std::pmr::vector<std::pair<size_t, View>> documents;
  while (i < s.size()) {
    char c = s[i];
    if (c == '\n') {
      if (!tokens.empty() &&
          !OneOf(tokens.back(), {";", "|", "||", "|&", "&&", "("}))
        add(";");
      ++i;
      for (auto [slot, delimiter] : documents) {
        size_t begin = i;
        for (;;) {
          auto end = std::min(s.find('\n', i), s.size());
          if (s.substr(i, end - i) == delimiter) {
            tokens[slot] = s.substr(begin, i - begin);
            i = end + (end < s.size());
            break;
          }
          Syntax(end < s.size());
          i = end + 1;
        }
      }
      documents.clear();
      continue;
    }
    if (c == ' ' || c == '\t' || c == '\r') {
      ++i;
      continue;
    }
    if (c == '#') {
      i = std::min(s.size(), s.find('\n', i));
      continue;
    }
    size_t start = i;
    // In a conditional, grouping and alternation belong to the regex.
    if (tokens.size() >= 3 && tokens[tokens.size() - 3] == "[[" &&
        tokens.back() == "=~") {
      while (i < s.size() && !View(" \r\t\n").contains(s[i])) {
        if (s[i] == '\\')
          Syntax(++i < s.size());
        else if (s[i] == '\'' || s[i] == '"' || s[i] == '`')
          i = Match(s, i, 0);
        else if (s[i] == '$' && i + 1 < s.size() &&
                 View("({").contains(s[i + 1]))
          i = Match(s, i + 1, 0);
        ++i;
      }
      add(s.substr(start, i - start));
      continue;
    }
    if (s.substr(i).starts_with("((")) {
      i = Match(s, i, 0) + 1;
      add(s.substr(start, i - start));
      continue;
    }
    for (View op : kOperators)
      if (s.substr(i).starts_with(op)) {
        Syntax(op != "&");
        if (op == "<<") {
          i += 2;
          while (i < s.size() && (s[i] == ' ' || s[i] == '\t')) ++i;
          Syntax(i < s.size());
          size_t begin = i;
          bool quoted = s[i] == '\'' || s[i] == '"';
          if (quoted)
            i = Match(s, i, 0) + 1;
          else
            while (i < s.size() && NameChar(s[i])) ++i;
          auto delimiter = s.substr(begin + quoted, i - begin - 2 * quoted);
          Syntax(!delimiter.empty());
          add(quoted ? "<<'" : "<<");
          documents.emplace_back(tokens.size(), delimiter);
          add({});
          break;
        }
        add(op);
        i += op.size();
        break;
      }
    if (i != start) continue;
    while (i < s.size() && !View(" \r\t\n;&|<>()").contains(s[i])) {
      if (s[i] == '\\') {
        ++i;
        Syntax(i < s.size());
      } else if (s[i] == '\'' || s[i] == '"' || s[i] == '`')
        i = Match(s, i, 0);
      else if (s[i] == '$' && i + 1 < s.size() && View("({").contains(s[i + 1]))
        i = Match(s, i + 1, 0);
      ++i;
    }
    if (i < s.size() && s[i] == '(' && i > start + 1 && s[i - 1] == '=' &&
        Variable(s.substr(start, i - 1 - start - (s[i - 2] == '+'))))
      i = Match(s, i, 0) + 1;
    Syntax(i > start);
    add(s.substr(start, i - start));
  }
  Syntax(documents.empty());
  return tokens;
}

enum class Kind {
  kList,
  kAndOr,
  kPipe,
  kSimple,
  kSubshell,
  kGroup,
  kIf,
  kWhile,
  kFor,
  kArithmeticFor,
  kArithmetic,
  kCase,
  kFunction,
  kExtended,
  kRedirect
};
struct Node {
  explicit Node(Kind op) : kind(op) {}
  Kind kind;
  Words words;
  std::pmr::vector<Node> children;
};
class Parser {
 public:
  explicit Parser(View script) : tokens_(Tokenize(script)) {}
  Node Parse() {
    Node n = List(0, {});
    Syntax(index_ == tokens_.size());
    return n;
  }

 private:
  View Current() const {
    return index_ == tokens_.size() ? View{} : tokens_[index_];
  }
  bool Eat(View s) {
    if (Current() != s) return false;
    ++index_;
    return true;
  }
  View Take() {
    Syntax(!Current().empty());
    return tokens_[index_++];
  }
  Node List(size_t depth, std::initializer_list<View> stop) {
    Require(depth < 24);
    Node result(Kind::kList);
    while (!Current().empty() && !OneOf(Current(), stop)) {
      Node chain(Kind::kAndOr);
      while (true) {
        Node pipeline(Kind::kPipe);
        if (Eat("!")) pipeline.words.push_back("!");
        while (true) {
          auto command = Command(depth + 1);
          if (Redirect(Current())) {
            Node wrapped(Kind::kRedirect);
            wrapped.children.push_back(std::move(command));
            while (Redirect(Current())) {
              auto op = Take();
              wrapped.words.push_back(op);
              if (op == "2>&1" || op == "1>&2") continue;
              Syntax(index_ < tokens_.size());
              if (op != "<<" && op != "<<'")
                Syntax(
                    !Redirect(Current()) &&
                    !OneOf(Current(), {";", "|", "||", "|&", "&&", "(", ")"}));
              wrapped.words.push_back(tokens_[index_++]);
            }
            command = std::move(wrapped);
          }
          pipeline.children.push_back(std::move(command));
          if (!OneOf(Current(), {"|", "|&"})) break;
          pipeline.words.push_back(Take());
        }
        chain.children.push_back(std::move(pipeline));
        if (!OneOf(Current(), {"&&", "||"})) break;
        chain.words.push_back(Take());
      }
      result.children.push_back(std::move(chain));
      if (!Eat(";")) break;
    }
    return result;
  }
  Node Conditional(size_t depth) {
    Require(depth < 24);
    Node node(Kind::kIf);
    node.children.push_back(List(depth, {"then"}));
    Syntax(Eat("then"));
    node.children.push_back(List(depth, {"elif", "else", "fi"}));
    if (Eat("elif"))
      node.children.push_back(Conditional(depth + 1));
    else {
      if (Eat("else")) node.children.push_back(List(depth, {"fi"}));
      Syntax(Eat("fi"));
    }
    return node;
  }
  Node Command(size_t depth) {
    if (Current().starts_with("((") && Current().ends_with("))")) {
      Node out(Kind::kArithmetic);
      auto word = Take();
      out.words.push_back(word.substr(2, word.size() - 4));
      return out;
    }
    if (Eat("function")) {
      Syntax(Variable(Current()));
      Node node(Kind::kFunction);
      node.words.push_back(Take());
      if (Eat("(")) Syntax(Eat(")"));
      Eat(";");
      Syntax(Eat("{"));
      node.children.push_back(List(depth, {"}"}));
      Syntax(Eat("}"));
      return node;
    }
    if (Eat("[[")) {
      Node node(Kind::kExtended);
      while (!Eat("]]")) node.words.push_back(Take());
      return node;
    }
    if (Variable(Current()) && index_ + 2 < tokens_.size() &&
        tokens_[index_ + 1] == "(" && tokens_[index_ + 2] == ")") {
      Node node(Kind::kFunction);
      node.words.push_back(Take());
      index_ += 2;
      Eat(";");
      Syntax(Eat("{"));
      node.children.push_back(List(depth, {"}"}));
      Syntax(Eat("}"));
      return node;
    }
    if (Eat("case")) {
      Node node(Kind::kCase);
      node.words.push_back(Take());
      Syntax(Eat("in"));
      Eat(";");
      while (!Eat("esac")) {
        Eat("(");
        Node entry(Kind::kGroup);
        do {
          entry.words.push_back(Take());
        } while (Eat("|"));
        Syntax(Eat(")"));
        Eat(";");
        entry.children.push_back(List(depth, {";", "esac"}));
        if (!Eat(";")) Syntax(Current() == "esac");
        node.children.push_back(std::move(entry));
      }
      return node;
    }
    if (Current() == "(" || Current() == "{") {
      bool sub = Take() == "(";
      Node node(sub ? Kind::kSubshell : Kind::kGroup);
      View end = sub ? ")" : "}";
      node.children.push_back(List(depth, {end}));
      Syntax(Eat(end));
      return node;
    }
    if (Eat("if")) return Conditional(depth);
    if (OneOf(Current(), {"while", "until", "for"})) {
      auto op = Take();
      Node node(op == "for" ? Kind::kFor : Kind::kWhile);
      if (op == "for" && Current().starts_with("((") &&
          Current().ends_with("))")) {
        node.kind = Kind::kArithmeticFor;
        auto word = Take();
        word = word.substr(2, word.size() - 4);
        for (int i = 0; i < 2; ++i) {
          auto end = word.find(';');
          Syntax(end != View::npos);
          node.words.push_back(word.substr(0, end));
          word.remove_prefix(end + 1);
        }
        node.words.push_back(word);
        Eat(";");
      } else if (op == "for") {
        Syntax(Variable(Current()));
        node.words.push_back(Take());
        if (Eat("in")) {
          while (Current() != ";") node.words.push_back(Take());
        } else {
          Syntax(Current() == ";");
          node.words.push_back("\"$@\"");
        }
        ++index_;
      } else {
        node.words.push_back(op);
        node.children.push_back(List(depth, {"do"}));
      }
      Syntax(Eat("do"));
      node.children.push_back(List(depth, {"done"}));
      Syntax(Eat("done"));
      return node;
    }
    Node node(Kind::kSimple);
    while (!Current().empty() &&
           !OneOf(Current(), {";", "|", "|&", "&&", "||", "(", ")"})) {
      auto w = Take();
      node.words.push_back(w);
      if (w == "<<" || w == "<<'") {
        Syntax(index_ < tokens_.size());
        node.words.push_back(tokens_[index_++]);
      } else if (Redirect(w) && w != "2>&1" && w != "1>&2") {
        Syntax(!Redirect(Current()) &&
               !OneOf(Current(), {";", "|", "|&", "&&", "||", "(", ")"}));
        node.words.push_back(Take());
      }
    }
    Syntax(!node.words.empty());
    return node;
  }
  Words tokens_;
  size_t index_ = 0;
};

// Control transfers carry only the output that has yet to reach its sink.
struct Transfer {
  Output previous{};
};
struct Terminate : Transfer {
  explicit Terminate(int status, Output output = {})
      : Transfer{std::move(output)}, code(status) {}
  int code;
};
struct Returning : Transfer {};
struct Jump : Transfer {
  explicit Jump(bool stop, Output output = {})
      : Transfer{std::move(output)}, stop(stop) {}
  bool stop;
};
// Integer arithmetic is evaluated on words, never by invoking host code.
// Unsigned intermediates give defined two's-complement wraparound.
class Arithmetic {
 public:
  Arithmetic(View text, const Variables& vars) : text_(text), vars_(vars) {}
  int64_t Read() {
    auto n = Expr(0, 0);
    Skip();
    Syntax(text_.empty());
    return static_cast<int64_t>(n);
  }

 private:
  void Skip() {
    while (!text_.empty() && std::isspace(static_cast<unsigned char>(text_[0])))
      text_.remove_prefix(1);
  }
  uint64_t Expr(int rank, size_t depth) {
    Require(depth < 32);
    Skip();
    Syntax(!text_.empty());
    auto ch = text_.front();
    uint64_t n = 0;
    if (ch == '(') {
      text_.remove_prefix(1);
      n = Expr(0, depth + 1);
      Skip();
      Syntax(text_.starts_with(')'));
      text_.remove_prefix(1);
    } else if (View("+-!~").contains(ch)) {
      text_.remove_prefix(1);
      auto v = Expr(11, depth + 1);
      n = ch == '-' ? 0 - v : ch == '!' ? !v : ch == '~' ? ~v : v;
    } else {
      if (ch == '$') text_.remove_prefix(1);
      size_t count = 0;
      while (count < text_.size() && NameChar(text_[count])) ++count;
      Syntax(count != 0);
      View word = text_.substr(0, count);
      text_.remove_prefix(count);
      if (Variable(word)) {
        auto it = vars_.find(Text(word));
        word = it == vars_.end() ? "0" : View(it->second);
      }
      int64_t x = 0;
      if (!word.empty()) {
        auto [p, e] =
            std::from_chars(word.data(), word.data() + word.size(), x);
        Syntax(e == std::errc() && p == word.data() + word.size());
      }
      n = x;
    }
    for (;;) {
      Skip();
      if (text_.empty()) break;
      struct Op {
        View token;
        int rank;
      };
      constexpr Op ops[] = {{"||", 1},  {"&&", 2}, {"==", 6}, {"!=", 6},
                            {"<=", 7},  {">=", 7}, {"<<", 8}, {">>", 8},
                            {"**", 11}, {"|", 3},  {"^", 4},  {"&", 5},
                            {"<", 7},   {">", 7},  {"+", 9},  {"-", 9},
                            {"*", 10},  {"/", 10}, {"%", 10}};
      auto it = std::ranges::find_if(
          ops, [&](Op op) { return text_.starts_with(op.token); });
      if (it == std::end(ops) || it->rank <= rank) break;
      auto op = it->token;
      text_.remove_prefix(op.size());
      auto rhs = Expr(it->rank - (op == "**"), depth + 1);
      auto a = static_cast<int64_t>(n), b = static_cast<int64_t>(rhs);
      if (op == "+")
        n += rhs;
      else if (op == "-")
        n -= rhs;
      else if (op == "*")
        n *= rhs;
      else if (op == "**") {
        Syntax(b >= 0);
        uint64_t factor = n;
        n = 1;
        while (rhs) {
          if (rhs & 1) n *= factor;
          factor *= factor;
          rhs >>= 1;
        }
      } else if (op == "<")
        n = a < b;
      else if (op == ">")
        n = a > b;
      else if (op == "<=")
        n = a <= b;
      else if (op == ">=")
        n = a >= b;
      else if (op == "==")
        n = a == b;
      else if (op == "!=")
        n = a != b;
      else if (op == "<<")
        n <<= (rhs & 63);
      else if (op == ">>")
        n = a >> (rhs & 63);
      else if (op == "&&")
        n = n && rhs;
      else if (op == "||")
        n = n || rhs;
      else if (op == "|")
        n |= rhs;
      else if (op == "&")
        n &= rhs;
      else if (op == "^")
        n ^= rhs;
      else {
        if (!b) throw Failure{"bash: division by 0"};
        if (b == -1)
          n = op == "/" ? 0 - n : 0;
        else
          n = op == "/" ? a / b : a % b;
      }
    }
    return n;
  }
  View text_;
  const Variables& vars_;
};
class Interpreter {
 public:
  Interpreter(Action& action, State& state, const Interpreter* parent = nullptr)
      : action_(action), state_(state) {
    // Children execute synchronously, before their parent's AST is destroyed.
    if (parent) functions_ = parent->functions_;
  }
  Output Script(View script, bool publish, size_t depth) {
    Require(depth < 20);
    return Evaluate(Parser(script).Parse(), {}, publish, depth);
  }

 private:
  static Text Combine(const Args& list, size_t first = 0) {
    Text out;
    for (size_t n = first; n < list.size(); ++n) {
      if (n != first) Append(out, " ");
      Append(out, list[n]);
    }
    return out;
  }
  int64_t Calculate(View expr) {
    Text word;
    for (auto c : expr)
      if (!std::isspace(static_cast<unsigned char>(c))) word += c;
    if (word.empty()) return 0;
    auto read = [&](View value) {
      return Arithmetic(value, state_.vars).Read();
    };
    for (auto op : {View("++"), View("--")}) {
      bool prefix = word.starts_with(op);
      if (!prefix && !word.ends_with(op)) continue;
      auto name = word.substr(prefix ? 2 : 0, word.size() - 2);
      Syntax(Variable(name));
      auto old = read(name);
      auto now = static_cast<int64_t>(static_cast<uint64_t>(old) +
                                      (op == "++" ? 1 : -1));
      state_.Set(name, Decimal(now));
      return prefix ? now : old;
    }
    auto pos = word.find('=');
    if (pos != word.npos && pos && pos + 1 < word.size() &&
        word[pos + 1] != '=' && !View("!<>=").contains(word[pos - 1])) {
      bool compound = View("+-*/%").contains(word[pos - 1]);
      auto name = word.substr(0, pos - compound);
      Syntax(Variable(name));
      Text rhs = word.substr(pos + 1);
      if (compound) rhs = name + word[pos - 1] + "(" + rhs + ")";
      auto n = read(rhs);
      state_.Set(name, Decimal(n));
      return n;
    }
    return read(word);
  }
  bool Defined(View key) const {
    if (OneOf(key, {"BASH_VERSION", "0", "?", "#", "@", "*", "PWD"}))
      return true;
    if (!key.empty() && key.front() >= '1' && key.front() <= '9') {
      size_t pos = 0;
      auto [p, e] = std::from_chars(key.data(), key.data() + key.size(), pos);
      return e == std::errc() && p == key.data() + key.size() &&
             pos <= state_.positional.size();
    }
    return state_.vars.contains(Text(key));
  }
  Text Lookup(View key, bool check = true) {
    if (check && state_.options.contains("nounset") && !Defined(key))
      throw Failure{"bash: " + Text(key) + ": unbound variable"};
    if (key == "BASH_VERSION") return "5.1.0(1)-release";
    if (key == "@" || key == "*") return Combine(state_.positional);
    if (key == "0") return "bash";
    if (key == "#") return Decimal(state_.positional.size());
    if (!key.empty() && key.front() >= '1' && key.front() <= '9') {
      size_t pos = 0;
      auto [p, e] = std::from_chars(key.data(), key.data() + key.size(), pos);
      if (e == std::errc() && p == key.data() + key.size())
        return pos <= state_.positional.size() ? state_.positional[pos - 1]
                                               : Text{};
    }
    if (key == "?") return Decimal(state_.status);
    if (key == "PWD") return state_.cwd;
    auto it = state_.vars.find(Text(key));
    return it == state_.vars.end() ? Text{} : it->second;
  }
  Text Parameter(View expression, size_t depth) {
    bool length = expression.size() > 1 && expression.starts_with('#');
    if (length) expression.remove_prefix(1);
    size_t i = 0;
    while (i < expression.size() && NameChar(expression[i])) ++i;
    if (!expression.empty() && View("?#@*").contains(expression[0])) i = 1;
    Syntax(i > 0);
    Text key(expression.substr(0, i));
    bool defined = Defined(key);
    auto value = Lookup(key, false);
    expression.remove_prefix(i);
    if (expression.starts_with('[')) {
      auto end = expression.find(']');
      Syntax(end != expression.npos && end > 1);
      auto index = expression.substr(1, end - 1);
      expression.remove_prefix(end + 1);
      auto it = state_.arrays.find(key);
      if (index == "@" || index == "*") {
        if (length)
          return Decimal(it == state_.arrays.end() ? state_.vars.count(key)
                                                   : it->second.size());
        if (it != state_.arrays.end()) {
          value.clear();
          bool first = true;
          for (auto& [pos, element] : it->second) {
            if (!first) Append(value, " ");
            Append(value, element);
            first = false;
          }
        }
        defined = true;
      } else {
        int64_t n = Arithmetic(index, state_.vars).Read();
        if (it != state_.arrays.end()) {
          if (n < 0 && !it->second.empty())
            n += static_cast<int64_t>(it->second.rbegin()->first) + 1;
          defined = n >= 0 && it->second.contains(n);
          value = defined ? it->second.at(n) : Text{};
        } else if (n) {
          value.clear();
          defined = false;
        }
      }
    }
    if ((length || expression.empty()) && state_.options.contains("nounset") &&
        !defined)
      throw Failure{"bash: " + key + ": unbound variable"};
    if (length) {
      return Decimal(std::ranges::count_if(
          value, [](unsigned char c) { return (c & 0xc0) != 0x80; }));
    }
    if (expression.empty()) return value;
    if (expression[0] == '^' || expression[0] == ',') {
      bool upper = expression[0] == '^';
      for (auto& c : value) {
        if (c >= 'A' && c <= 'Z' && !upper)
          c += 'a' - 'A';
        else if (c >= 'a' && c <= 'z' && upper)
          c += 'A' - 'a';
        if (expression.size() == 1) break;
      }
      return value;
    }
    if (expression[0] == '#' || expression[0] == '%') {
      char op = expression[0];
      expression.remove_prefix(1);
      bool longest = expression.starts_with(op);
      if (longest) expression.remove_prefix(1);
      Pattern pattern(Glob(Expand(expression, false, depth + 1)), false, true);
      for (size_t n = 0; n <= value.size(); ++n) {
        action_.Check();
        auto count = longest ? value.size() - n : n;
        auto split = op == '#' ? count : value.size() - count;
        if (split < value.size() && (value[split] & 0xc0) == 0x80) continue;
        View candidate = op == '#' ? View(value).substr(0, count)
                                   : View(value).substr(split);
        if (pattern.Search(candidate))
          return op == '#' ? value.substr(split) : value.substr(0, split);
      }
      return value;
    }
    if (expression.starts_with('/')) {
      expression.remove_prefix(1);
      bool global = expression.starts_with('/');
      if (global) expression.remove_prefix(1);
      auto slash = expression.find('/');
      auto needle = Expand(expression.substr(0, slash), false, depth + 1);
      auto replacement =
          slash == View::npos
              ? Text{}
              : Expand(expression.substr(slash + 1), false, depth + 1);
      if (needle.empty()) return value;
      Pattern pattern(Glob(needle, false), false, true);
      size_t offset = 0;
      Text out;
      while (pattern.Search(value, offset)) {
        action_.Check();
        Append(out, View(value).substr(offset, pattern.Start() - offset));
        Append(out, replacement);
        offset = pattern.End();
        if (!global || pattern.Start() == offset) break;
      }
      Append(out, View(value).substr(offset));
      return out;
    }
    if (expression.starts_with(':') && expression.size() > 1 &&
        !View("+-=?").contains(expression[1])) {
      expression.remove_prefix(1);
      auto sep = expression.find(':');
      auto start = Arithmetic(expression.substr(0, sep), state_.vars).Read();
      std::pmr::vector<size_t> offsets;
      for (size_t j = 0; j < value.size(); ++j)
        if ((value[j] & 0xc0) != 0x80) offsets.push_back(j);
      int64_t length = offsets.size();
      offsets.push_back(value.size());
      if (start < 0) start += length;
      if (start < 0 || start >= length) return {};
      auto count =
          sep == View::npos
              ? length
              : Arithmetic(expression.substr(sep + 1), state_.vars).Read();
      auto end =
          count < 0 ? length + count : start + std::min(count, length - start);
      Syntax(end >= start);
      return value.substr(offsets[start], offsets[end] - offsets[start]);
    }
    bool colon = expression.starts_with(':');
    if (colon) expression.remove_prefix(1);
    Syntax(!expression.empty());
    bool present = colon ? !value.empty() : defined;
    char op = expression.front();
    expression.remove_prefix(1);
    Syntax(View("+-=?").contains(op));
    if (op == '+' ? !present : present) return op == '+' ? "" : value;
    auto expanded = Expand(expression, true, depth + 1);
    if (op == '?') throw Failure{"bash: " + expanded};
    if (op == '=') {
      Syntax(Variable(key));
      state_.Set(Text(key), expanded);
    }
    return expanded;
  }
  Text Substitution(View script, size_t depth) {
    State local = state_;
    Output output;
    try {
      output =
          Interpreter(action_, local, this).Script(script, false, depth + 1);
    } catch (Terminate& stop) {
      output = std::move(stop.previous);
      output.code = stop.code;
    }
    substitution_status_ = output.code;
    Append(sub_errors_, output.err);
    while (output.out.ends_with('\n')) output.out.pop_back();
    return std::move(output.out);
  }
  Text Expand(View word, bool quoted, size_t depth) {
    Require(depth < 32);
    Text result;
    for (size_t i = 0; i < word.size(); ++i) {
      auto c = word[i];
      if (c == '\\') {
        Syntax(++i < word.size());
        if (word[i] == '\n') continue;
        if (quoted && !View("$\"\\`").contains(word[i])) Append(result, "\\");
        Append(result, word.substr(i, 1));
      } else if (!quoted && (c == '\'' || c == '"')) {
        auto end = Match(word, i, depth);
        auto part = word.substr(i + 1, end - i - 1);
        if (c == '\'')
          Append(result, part);
        else
          Append(result, Expand(part, true, depth + 1));
        i = end;
      } else if (c == '`' ||
                 (c == '$' && i + 1 < word.size() && word[i + 1] == '(')) {
        if (c == '$') ++i;
        auto end = Match(word, i, depth);
        auto script = word.substr(i + 1, end - i - 1);
        if (c == '$' && script.starts_with('(') && script.ends_with(')'))
          Append(result,
                 Decimal(Calculate(script.substr(1, script.size() - 2))));
        else
          Append(result, Substitution(script, depth + 1));
        i = end;
      } else if (c == '$' && i + 1 < word.size() && word[i + 1] == '{') {
        auto end = Match(word, i + 1, depth);
        Append(result, Parameter(word.substr(i + 2, end - i - 2), depth + 1));
        i = end;
      } else if (c == '$' && i + 1 < word.size() &&
                 (NameChar(word[i + 1]) ||
                  View("?#@*").contains(word[i + 1]))) {
        size_t begin = ++i;
        if (!View("?#@*").contains(word[i]))
          while (i + 1 < word.size() && NameChar(word[i + 1])) ++i;
        Append(result, Lookup(word.substr(begin, i - begin + 1)));
      } else if (!i && !quoted && c == '~' &&
                 (word.size() == 1 || word[1] == '/'))
        Append(result, Lookup("HOME"));
      else
        Append(result, word.substr(i, 1));
    }
    return result;
  }
  void Fields(View raw, Args& args, size_t depth) {
    Require(depth < 32);
    action_.Check();
    auto brace = raw.find_first_of("{'\"\\$");
    if (brace != raw.npos && raw[brace] == '{') {
      auto end = raw.find('}', brace + 1);
      if (end != raw.npos) {
        auto body = raw.substr(brace + 1, end - brace - 1);
        auto expand = [&](View item) {
          Require(args.size() < kEntries);
          Fields(Text(raw.substr(0, brace)) + Text(item) +
                     Text(raw.substr(end + 1)),
                 args, depth + 1);
        };
        if (body.contains(',')) {
          while (true) {
            auto comma = body.find(',');
            expand(body.substr(0, comma));
            if (comma == body.npos) break;
            body.remove_prefix(comma + 1);
          }
          return;
        }
        auto dots = body.find("..");
        if (dots != body.npos) {
          auto a = body.substr(0, dots), b = body.substr(dots + 2);
          int x = 0, y = 0;
          auto num = [](View v, int& n) {
            auto [p, e] = std::from_chars(v.data(), v.data() + v.size(), n);
            return e == std::errc() && p == v.data() + v.size();
          };
          auto letter = [](View v) {
            return v.size() == 1 && ((v[0] >= 'a' && v[0] <= 'z') ||
                                     (v[0] >= 'A' && v[0] <= 'Z'));
          };
          if (letter(a) && letter(b)) {
            for (char c = a[0];; c += c < b[0] ? 1 : -1) {
              expand(View(&c, 1));
              if (c == b[0]) break;
            }
            return;
          }
          if (num(a, x) && num(b, y)) {
            while (true) {
              expand(Decimal(x));
              if (x == y) break;
              x += x < y ? 1 : -1;
            }
            return;
          }
        }
      }
    }
    if (raw == "\"$@\"" || raw == "\"${@}\"" ||
        (raw.starts_with("\"${") && raw.ends_with("[@]}\"") &&
         Variable(raw.substr(3, raw.size() - 8)))) {
      auto add = [&](const Text& v) {
        Require(args.size() < 16384 && v.size() <= (4 << 20) - argument_bytes_);
        argument_bytes_ += v.size();
        args.push_back(v);
      };
      if (raw.ends_with("[@]}\"")) {
        auto name = Text(raw.substr(3, raw.size() - 8));
        if (auto it = state_.arrays.find(name); it != state_.arrays.end())
          for (auto& [index, v] : it->second) add(v);
        else if (state_.vars.contains(name))
          add(state_.vars.at(name));
      } else
        for (auto& v : state_.positional) add(v);
      return;
    }
    auto value = Expand(raw, false, depth);
    auto charge = [&](size_t bytes) {
      Require(args.size() < 16384 && bytes <= (4 << 20) - argument_bytes_);
      argument_bytes_ += bytes;
    };
    auto add = [&](View v) {
      if (!state_.options.contains("noglob") &&
          v.find_first_of("*?[") != v.npos &&
          raw.find_first_of("'\"\\") == raw.npos && v != "[") {
        size_t n = args.size();
        auto base = Parent(v);
        auto pattern = Name(v);
        auto dir = Resolve(state_.cwd, base);
        Pattern match(Glob(pattern), false, true);
        if (action_.fs.Directory(dir))
          for (auto& name : action_.fs.List(dir)) {
            action_.Check();
            if ((!name.starts_with('.') || pattern.starts_with('.') ||
                 state_.shopt.contains("dotglob")) &&
                match.Search(name)) {
              charge(v.size() - pattern.size() + name.size());
              args.emplace_back(v.substr(0, v.size() - pattern.size()));
              Append(args.back(), name);
            }
          }
        if (args.size() != n || state_.shopt.contains("nullglob")) return;
      }
      charge(v.size());
      args.emplace_back(v);
    };
    if (raw.find_first_of("'\"\\") == raw.npos &&
        raw.find_first_of("$`") != raw.npos) {
      View text = value;
      while (!text.empty()) {
        auto n = text.find_first_of(" \n\t");
        if (n) add(text.substr(0, n));
        if (n == text.npos) break;
        text.remove_prefix(n + 1);
      }
    } else
      add(value);
  }
  struct Target {
    int fd;
    Text path;
  };
  struct Frame {
    Target out{1, {}}, err{2, {}};
    bool new_input = false;
  };
  Output Dispatch(const Words& tokens, View input, size_t depth,
                  const Node* wrapped, Frame& frame);
  Output Simple(const Words& tokens, View input, size_t depth,
                const Node* wrapped);
  Output Evaluate(const Node& node, View input, bool publish, size_t depth);
  Action& action_;
  State& state_;
  // Each substitution, pipeline stage and subshell owns a new interpreter.
  // It can never transfer control to a loop in its caller.
  size_t active_loops_ = 0;
  int substitution_status_ = 0;
  Text sub_errors_;
  // Definitions point into this command's immutable parsed tree.
  std::pmr::map<Text, const Node*> functions_;
  std::pmr::deque<Text> sources_;
  std::pmr::deque<Node> trees_;
  size_t source_depth_ = 0;
  size_t consumed_ = 0, argument_bytes_ = 0;
  // Keep the outer binding in its existing nodes. Restoration during abort
  // must not allocate, and must include array values and declaration flags.
  struct Saved {
    Variables::node_type scalar;
    decltype(State::arrays)::node_type array;
    decltype(State::readonly)::node_type readonly, integer, exported;
  };
  using Locals = std::pmr::map<Text, Saved>;
  Locals* locals_ = nullptr;
};
Output Interpreter::Simple(const Words& tokens, View input, size_t depth,
                           const Node* wrapped) {
  Require(++action_.commands <= 512);
  argument_bytes_ = 0;
  auto& fs = action_.fs;
  Frame frame;
  auto prior_errors = std::exchange(sub_errors_, Text{});
  int prior_status = std::exchange(substitution_status_, 0);
  size_t prior_offset = consumed_;
  ScopeExit restore([&] {
    sub_errors_ = std::move(prior_errors);
    substitution_status_ = prior_status;
    if (frame.new_input) consumed_ = prior_offset;
  });
  // All command paths, including early errors, obey the descriptors in
  // effect. Nested commands have their own substitution diagnostics.
  auto route = [&](const Output& part) {
    Output result{{}, {}, part.code};
    auto send = [&](const Target& dest, View bytes) {
      if (bytes.empty()) return;
      if (dest.fd == 0)
        fs.Write(dest.path, bytes, true);
      else
        Append(dest.fd == 1 ? result.out : result.err, bytes);
    };
    send(frame.err, sub_errors_);
    send(frame.out, part.out);
    send(frame.err, part.err);
    return result;
  };
  Output part;
  try {
    part = Dispatch(tokens, input, depth, wrapped, frame);
  } catch (Transfer& stop) {
    stop.previous = route(stop.previous);
    throw;
  } catch (const Failure& error) {
    throw Terminate(error.code, route({"", error.reason + "\n", error.code}));
  }
  return route(part);
}

Output Interpreter::Dispatch(const Words& tokens, View input, size_t depth,
                             const Node* wrapped, Frame& frame) {
  auto& fs = action_.fs;
  Args args;
  // Resolve each descriptor at the point of redirection, so 2>&1 follows
  // the previous stdout and never acquires a later file redirection.
  auto& out = frame.out;
  auto& err = frame.err;
  Text stdin_bytes;
  auto open_input = [&] {
    input = stdin_bytes;
    consumed_ = 0;
    frame.new_input = true;
  };
  size_t used = 0;
  Variables assignments;
  for (size_t i = 0; i < tokens.size(); ++i) {
    auto word = tokens[i];
    if (!Redirect(word)) {
      auto equal = word.find('=');
      auto key = word.substr(0, equal);
      bool append = key.ends_with('+');
      if (append) key.remove_suffix(1);
      auto subscript = key.find('[');
      auto name = key.substr(0, subscript);
      if (args.empty() && equal != word.npos && Variable(name) &&
          (subscript == View::npos || key.ends_with(']'))) {
        auto raw = word.substr(equal + 1);
        if (subscript != View::npos) {
          auto expr = key.substr(subscript + 1, key.size() - subscript - 2);
          auto index = Arithmetic(expr, state_.vars).Read();
          Syntax(index >= 0);
          state_.SetElement(Text(name), index, Expand(raw, false, depth),
                            append);
          continue;
        }
        if (raw.starts_with('(') && raw.ends_with(')')) {
          Args array;
          for (auto item : Tokenize(raw.substr(1, raw.size() - 2)))
            Fields(item, array, depth + 1);
          state_.SetArray(Text(name), std::move(array), append);
          continue;
        }
        auto value = Expand(raw, false, depth);
        used += value.size();
        if (append) value = Lookup(name, false) + value;
        assignments[Text(name)] = std::move(value);
      } else {
        size_t n = args.size();
        Fields(word, args, depth);
        for (; n < args.size(); ++n) used += args[n].size();
      }
      Require(args.size() <= 16384 && used <= (4 << 20));
      continue;
    }
    if (word == "2>&1") {
      err = out;
      continue;
    }
    if (word == "1>&2") {
      out = err;
      continue;
    }
    if (word == "<<" || word == "<<'") {
      View doc = tokens[++i];
      stdin_bytes = word == "<<" ? Expand(doc, true, depth) : Text(doc);
      open_input();
      continue;
    }
    auto arg = Expand(tokens[++i], false, depth);
    if (word == ">&" && arg == "2") {
      out = err;
      continue;
    }
    if (word == "<<<") {
      stdin_bytes = arg + "\n";
      open_input();
      continue;
    }
    try {
      auto path = Resolve(state_.cwd, arg);
      if (word == "<") {
        stdin_bytes = fs.Read(path);
        open_input();
        continue;
      }
      if (state_.options.contains("noclobber") && fs.Get(path) &&
          !word.ends_with(">>"))
        throw Failure{"cannot overwrite existing file"};
      fs.Write(path, {}, word.ends_with(">>"));
      auto& target = word.starts_with('2') ? err : out;
      target = {0, path};
      if (word == ">&") err = out;
    } catch (const Failure& e) {
      return {"", "bash: " + arg + ": " + e.reason + "\n", 1};
    }
  }
  Output part;
  bool exiting = false, returning = false, bypass = false;
  while (!args.empty() && OneOf(args[0], {"command", "builtin", "exec"})) {
    if (args[0] == "command" && args.size() > 1 &&
        (args[1] == "-v" || args[1] == "-V"))
      break;
    bool direct = args[0] == "builtin";
    bypass = args[0] != "exec";
    args.erase(args.begin());
    if (!args.empty() && args[0] == "--") args.erase(args.begin());
    if (direct && !args.empty() && !Builtin(args[0]))
      return {"", "bash: builtin: " + args[0] + ": not a shell builtin\n", 1};
    Require(++action_.commands <= 512);
  }
  std::optional<bool> loop_stop;
  // Apply the current redirections before propagating a transfer outward.
  auto nested = [&](const Node& node, bool accept_return = false) {
    try {
      return Evaluate(node, input, false, depth + 1);
    } catch (Terminate& stop) {
      exiting = true;
      stop.previous.code = stop.code;
      return std::move(stop.previous);
    } catch (Returning& stop) {
      returning = !accept_return;
      return std::move(stop.previous);
    } catch (Jump& jump) {
      loop_stop = jump.stop;
      return std::move(jump.previous);
    }
  };
  if (wrapped) {
    part = nested(*wrapped);
  } else if (args.empty() ||
             OneOf(args[0], {"export", "unset", "local", "declare", "typeset",
                             "readonly"})) {
    if (args.empty()) part.code = substitution_status_;
    bool protect = !args.empty() && args[0] == "readonly";
    bool print = false, integer = false,
         exported = !args.empty() && args[0] == "export";
    size_t first = 1;
    while (first < args.size() && args[first].starts_with('-')) {
      auto flags = View(args[first++]).substr(1);
      if (flags == "-") break;
      if (flags.find_first_not_of("pirxafv") != View::npos)
        return {"", "bash: invalid option\n", 2};
      print |= flags.contains('p');
      integer |= flags.contains('i');
      protect |= flags.contains('r');
      exported |= flags.contains('x');
    }
    auto describe = [&](const Text& name) {
      auto it = state_.vars.find(name);
      if (it == state_.vars.end()) {
        part.code = 1;
        Append(part.err, "bash: declare: " + name + ": not found\n");
        return;
      }
      Text flags = "-";
      if (state_.integers.contains(name)) flags += "i";
      if (state_.readonly.contains(name)) flags += "r";
      if (state_.exported.contains(name)) flags += "x";
      if (flags == "-") flags += "-";
      Append(part.out, "declare " + flags + " " + name + "=\"");
      for (char c : it->second) {
        if (View("\\\"$`").contains(c)) Append(part.out, "\\");
        Append(part.out, View(&c, 1));
      }
      Append(part.out, "\"\n");
    };
    if (print && first == args.size()) {
      for (auto& [name, value] : state_.vars)
        if ((!protect || state_.readonly.contains(name)) &&
            (!exported || state_.exported.contains(name)))
          describe(name);
    }
    for (size_t i = first; i < args.size(); ++i) {
      auto pos = args[i].find('=');
      auto name = args[i].substr(0, pos);
      if (args[0] == "unset" && name.ends_with(']') && name.contains('[')) {
        auto sub = name.find('[');
        auto index =
            Arithmetic(View(name).substr(sub + 1, name.size() - sub - 2),
                       state_.vars)
                .Read();
        Syntax(index >= 0);
        state_.RemoveElement(name.substr(0, sub), index);
        continue;
      }
      if (!Variable(name)) return {"", "bash: invalid variable name\n", 1};
      if (print) {
        describe(name);
        continue;
      }
      if (args[0] == "local") {
        if (!locals_)
          return {"", "bash: local: can only be used in a function\n", 1};
        state_.Writable(name);
        auto [it, inserted] = locals_->try_emplace(name);
        if (inserted) {
          auto& old = it->second;
          old.scalar = state_.vars.extract(name);
          old.array = state_.arrays.extract(name);
          old.readonly = state_.readonly.extract(name);
          old.integer = state_.integers.extract(name);
          old.exported = state_.exported.extract(name);
        }
      }
      if (args[0] == "unset") {
        state_.Writable(name);
        state_.vars.erase(name);
        state_.arrays.erase(name);
        state_.integers.erase(name);
        state_.exported.erase(name);
        if (first > 1 && args[1] == "-f") functions_.erase(name);
        continue;
      }
      if (integer) state_.integers.insert(name);
      if (exported) state_.exported.insert(name);
      if (pos != Text::npos)
        assignments[name] = args[i].substr(pos + 1);
      else if (!state_.vars.contains(name))
        assignments[name] = "";
      if (protect && !assignments.contains(name)) state_.readonly.insert(name);
    }
    for (auto& [name, value] : assignments) {
      if (state_.integers.contains(name) && !value.empty())
        value = Decimal(Arithmetic(value, state_.vars).Read());
      state_.Set(name, std::move(value));
      if (protect) state_.readonly.insert(name);
    }
    size_t bytes = 0;
    for (auto& [key, val] : state_.vars) bytes += key.size() + val.size();
    Require(bytes <= kOutput);
  } else if (args[0] == "let") {
    for (size_t i = 1; i < args.size(); ++i)
      part.code = Calculate(args[i]) == 0;
  } else if (args[0] == "eval" || args[0] == "source" || args[0] == ".") {
    bool source = args[0] != "eval";
    Text script;
    if (source) {
      if (args.size() < 2)
        return {"", "bash: source: filename argument required\n", 2};
      try {
        script = fs.Read(Resolve(state_.cwd, args[1]));
      } catch (const Failure& failure) {
        return {"", "bash: " + args[1] + ": " + failure.reason + "\n", 1};
      }
    } else
      script = Combine(args, 1);
    Require(script.size() <= 65536 && !script.contains('\0') &&
            sources_.size() < 512);
    // Function bodies can survive eval and source. Retain both the underlying
    // tokens and the tree until the interpreter is destroyed.
    sources_.push_back(std::move(script));
    trees_.push_back(Parser(sources_.back()).Parse());
    std::optional<Args> saved;
    if (source) {
      ++source_depth_;
      if (args.size() > 2) {
        saved = std::move(state_.positional);
        state_.positional.assign(args.begin() + 2, args.end());
      }
    }
    ScopeExit restore([&] {
      if (source) --source_depth_;
      if (saved) state_.positional = std::move(*saved);
    });
    part = nested(trees_.back(), source);
  } else if (args[0] == "exit" || args[0] == "return") {
    int code = state_.status;
    if (args.size() > 1) {
      View arg = args[1];
      auto [p, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), code);
      if (ec != std::errc() || p != arg.data() + arg.size()) code = 2;
    }
    if (args[0] == "return") {
      if (!locals_ && !source_depth_)
        return {"",
                "bash: return: can only `return' from a function or sourced "
                "script\n",
                1};
      throw Returning{Transfer{Output{{}, {}, code & 255}}};
    }
    throw Terminate{code & 255};
  } else if (args[0] == "break" || args[0] == "continue") {
    // The virtual shell treats a transfer outside a loop as a no-op.
    if (active_loops_) throw Jump{args[0] == "break"};
  } else if (OneOf(args[0], {"read", "readarray", "mapfile"})) {
    auto it = assignments.find("IFS");
    Text separators = it == assignments.end() ? state_.vars["IFS"] : it->second;
    part = ReadValues(state_, args, input, &consumed_, separators);
  } else if (auto it = functions_.find(args[0]);
             !bypass && it != functions_.end()) {
    auto previous = std::move(state_.positional);
    Locals saved;
    auto* restore_locals = locals_;
    locals_ = &saved;
    ScopeExit restore([&] {
      state_.positional = std::move(previous);
      locals_ = restore_locals;
      for (auto& [name, old] : saved) {
        auto reset = [&](auto& table, auto& node) {
          table.erase(name);
          if (node) table.insert(std::move(node));
        };
        reset(state_.vars, old.scalar);
        reset(state_.arrays, old.array);
        reset(state_.readonly, old.readonly);
        reset(state_.integers, old.integer);
        reset(state_.exported, old.exported);
      }
    });
    state_.positional.assign(args.begin() + 1, args.end());
    part = nested(*it->second, true);
  } else
    part = Execute(action_, state_, std::move(args), input);
  if (exiting) throw Terminate{part.code, std::move(part)};
  if (returning) throw Returning{Transfer{std::move(part)}};
  if (loop_stop) throw Jump{*loop_stop, std::move(part)};
  return part;
}

Output Interpreter::Evaluate(const Node& node, View input, bool publish,
                             size_t depth) {
  action_.Check();
  Require(depth < 96);
  Output result;
  auto emit = [&](const Output& part) {
    if (publish) action_.Observe(part);
    result.Merge(part);
    state_.status = part.code;
  };
  auto child = [&](const Node& n) {
    try {
      return Evaluate(n, input, false, depth + 1);
    } catch (Transfer& stop) {
      // Include earlier branches and iterations exactly once. A publishing
      // chain has already acknowledged its earlier output.
      if (!publish) {
        result.Merge(stop.previous);
        stop.previous = std::move(result);
      }
      throw;
    }
  };
  const auto& children = node.children;
  if (node.kind == Kind::kArithmetic) {
    result.code = Calculate(node.words[0]) == 0;
    return result;
  }
  if (node.kind == Kind::kFunction) {
    functions_[Text(node.words[0])] = &children[0];
    return {};
  }
  if (node.kind == Kind::kCase) {
    auto value = Expand(node.words[0], false, depth);
    for (auto& entry : children)
      for (auto word : entry.words) {
        auto pattern = Expand(word, false, depth);
        if (Pattern(Glob(pattern), false, true).Search(value))
          return child(entry.children[0]);
      }
    return {};
  }
  if (node.kind == Kind::kExtended) {
    const auto& words = node.words;
    if (words.size() == 3 && OneOf(words[1], {"=", "==", "!="})) {
      auto left = Expand(words[0], false, depth),
           right = Expand(words[2], false, depth);
      bool match = words[2].starts_with('"') || words[2].starts_with('\'')
                       ? left == right
                       : Pattern(Glob(right), false, true).Search(left);
      result.code = match == (words[1] == "!=");
      return result;
    }
    if (words.size() == 3 && words[1] == "=~") {
      Text subject = Expand(words[0], false, depth);
      Pattern pattern(Expand(words[2], false, depth), false, true);
      result.code = !pattern.Search(subject);
      Args captures;
      if (!result.code)
        for (size_t i = 0; i <= pattern.Groups(); ++i)
          captures.emplace_back(pattern.Group(subject, i));
      state_.SetArray("BASH_REMATCH", std::move(captures));
      return result;
    }
    Args args{"test"};
    for (auto word : words) args.push_back(Expand(word, false, depth));
    return Execute(action_, state_, std::move(args), input);
  }
  if (node.kind == Kind::kSimple)
    return Simple(node.words, input, depth, nullptr);
  if (node.kind == Kind::kRedirect)
    return Simple(node.words, input, depth, &children[0]);
  if (node.kind == Kind::kList) {
    for (auto& chain : children) {
      Output part;
      try {
        part = Evaluate(chain, input, publish, depth + 1);
      } catch (Transfer& exit) {
        if (publish)
          action_.Observe(exit.previous);
        else {
          result.Merge(exit.previous);
          exit.previous = std::move(result);
        }
        throw;
      }
      result.Merge(part);
      if (state_.errexit && part.code != 0) break;
    }
  } else if (node.kind == Kind::kAndOr) {
    for (size_t i = 0; i < children.size(); ++i) {
      if (i && (node.words[i - 1] == "&&") != (result.code == 0)) continue;
      emit(child(children[i]));
    }
  } else if (node.kind == Kind::kPipe) {
    bool negate = !node.words.empty() && node.words.front() == "!";
    int failed = 0;
    for (size_t i = 0; i < children.size(); ++i) {
      View bytes = i ? View(result.out) : input;
      Output current;
      if (children.size() == 1)
        current = child(children[i]);
      else {
        State fork = state_;
        try {
          current = Interpreter(action_, fork, this)
                        .Evaluate(children[i], bytes, false, depth + 1);
        } catch (const Terminate& e) {
          current = e.previous;
          current.code = e.code;
        }
      }
      if (i + 1 < children.size() && node.words[i + negate] == "|&")
        Append(current.out, current.err);
      else
        Append(result.err, current.err);
      result.out = std::move(current.out);
      result.code = current.code;
      if (current.code) failed = current.code;
    }
    if (state_.pipefail) result.code = failed;
    if (negate) result.code = !result.code;
  } else if (node.kind == Kind::kGroup)
    return child(children[0]);
  else if (node.kind == Kind::kSubshell) {
    State fork = state_;
    try {
      return Interpreter(action_, fork, this)
          .Evaluate(children[0], input, false, depth + 1);
    } catch (const Terminate& e) {
      result = e.previous;
      result.code = e.code;
    }
  } else if (node.kind == Kind::kIf) {
    auto cond = child(children[0]);
    result.Merge(cond);
    result.code = 0;
    if (!cond.code)
      result.Merge(child(children[1]));
    else if (children.size() > 2)
      result.Merge(child(children[2]));
  } else {
    Args fields;
    if (node.kind == Kind::kFor) {
      size_t size = 0;
      argument_bytes_ = 0;
      for (size_t i = 1; i < node.words.size(); ++i) {
        auto n = fields.size();
        Fields(node.words[i], fields, depth);
        for (; n < fields.size(); ++n) size += fields[n].size();
        Require(size <= (4 << 20) && fields.size() <= kEntries);
      }
    }
    if (node.kind == Kind::kArithmeticFor) Calculate(node.words[0]);
    ++active_loops_;
    ScopeExit leave_loop([&] { --active_loops_; });
    for (size_t i = 0;; ++i) {
      try {
        if (node.kind == Kind::kFor) {
          if (i == fields.size()) break;
          state_.Set(Text(node.words[0]), fields[i]);
        } else if (node.kind == Kind::kArithmeticFor) {
          if (i) Calculate(node.words[2]);
          if (!node.words[1].empty() && !Calculate(node.words[1])) break;
        } else {
          // A continue in the condition also consumes the loop budget.
          Require(i <= 256);
          auto cond = child(children[0]);
          int last = result.code;
          result.Merge(cond);
          result.code = last;
          if ((cond.code == 0) != (node.words[0] == "while")) break;
        }
        Require(i < 256);
        result.Merge(child(children.back()));
      } catch (Jump& jump) {
        result = std::move(jump.previous);
        if (jump.stop) break;
      }
    }
  }
  return result;
}
}  // namespace
int Run(Action& action, State& state, View script) {
  try {
    return Interpreter(action, state).Script(script, true, 0).code;
  } catch (const Terminate& exit) {
    return exit.code;
  } catch (const Failure& failure) {
    action.Observe({"", failure.reason + "\n", failure.code});
    return failure.code;
  } catch (const Jump&) {
    action.Observe({"", "bash: outside loop\n", 1});
    return 1;
  }
}
}  // namespace q4t::server::detail::shell
