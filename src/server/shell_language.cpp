#include "shell_workspace.h"

#include <fnmatch.h>

#include <algorithm>
#include <charconv>
#include <cctype>
#include <optional>
#include "q4t/server/lifetime.h"

namespace q4t::server::detail::shell {
namespace {
using Words = std::vector<View>;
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
          std::to_string(1 + std::count(s.begin(), s.begin() + start, '\n')) +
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
  std::vector<std::pair<size_t, View>> documents;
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
  kCase,
  kFunction,
  kExtended,
  kRedirect
};
struct Node {
  explicit Node(Kind op) : kind(op) {}
  Kind kind;
  Words words;
  std::vector<Node> children;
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
      if (op == "for") {
        Syntax(Variable(Current()));
        node.words.push_back(Take());
        Syntax(Eat("in"));
        while (Current() != ";") node.words.push_back(Take());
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
      auto v = Expr(4, depth + 1);
      n = ch == '-' ? 0 - v : ch == '!' ? !v : ch == '~' ? ~v : v;
    } else {
      if (ch == '$') text_.remove_prefix(1);
      size_t count = 0;
      while (count < text_.size() && NameChar(text_[count])) ++count;
      Syntax(count != 0);
      View word = text_.substr(0, count);
      text_.remove_prefix(count);
      if (Variable(word)) {
        auto it = vars_.find(std::string(word));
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
      char op = text_.front();
      int next = View("+-").contains(op) ? 1 : View("*/%").contains(op) ? 2 : 0;
      if (next <= rank) break;
      text_.remove_prefix(1);
      auto rhs = Expr(next, depth + 1);
      if (op == '+')
        n += rhs;
      else if (op == '-')
        n -= rhs;
      else if (op == '*')
        n *= rhs;
      else {
        auto a = static_cast<int64_t>(n), b = static_cast<int64_t>(rhs);
        if (!b) throw Failure{"bash: division by 0"};
        if (b == -1)
          n = op == '/' ? 0 - n : 0;
        else
          n = op == '/' ? a / b : a % b;
      }
    }
    return n;
  }
  View text_;
  const Variables& vars_;
};
class Interpreter {
 public:
  Interpreter(Action& action, State& state) : action_(action), state_(state) {}
  Output Script(View script, bool publish, size_t depth) {
    Require(depth < 20);
    return Evaluate(Parser(script).Parse(), {}, publish, depth);
  }

 private:
  std::string Lookup(View key) {
    if (key == "0") return "bash";
    if (key == "#") return std::to_string(parameters_.size());
    if (key.size() == 1 && key[0] >= '1' && key[0] <= '9') {
      size_t index = key[0] - '1';
      return index < parameters_.size() ? parameters_[index] : "";
    }
    if (key == "?") return std::to_string(state_.status);
    if (key == "PWD") return state_.cwd;
    auto it = state_.vars.find(std::string(key));
    return it == state_.vars.end() ? std::string{} : it->second;
  }
  std::string Parameter(View expression, size_t depth) {
    bool length = expression.starts_with('#');
    if (length) expression.remove_prefix(1);
    size_t i = 0;
    while (i < expression.size() && NameChar(expression[i])) ++i;
    if (expression.starts_with('?')) i = 1;
    View key = expression.substr(0, i);
    auto value = Lookup(key);
    if (length) return std::to_string(value.size());
    expression.remove_prefix(i);
    if (expression.empty()) return value;
    bool colon = expression.starts_with(':');
    if (colon) expression.remove_prefix(1);
    Syntax(!expression.empty());
    bool present =
        colon ? !value.empty()
              : (key == "PWD" || state_.vars.contains(std::string(key)));
    char op = expression.front();
    expression.remove_prefix(1);
    Syntax(View("+-=?").contains(op));
    if (op == '+' ? !present : present) return op == '+' ? "" : value;
    auto expanded = Expand(expression, true, depth + 1);
    if (op == '?') throw Failure{"bash: " + expanded};
    if (op == '=') {
      Syntax(Variable(key));
      state_.vars[std::string(key)] = expanded;
    }
    return expanded;
  }
  std::string Substitution(View script, size_t depth) {
    State local = state_;
    Output output;
    try {
      output = Interpreter(action_, local).Script(script, false, depth + 1);
    } catch (Terminate& stop) {
      output = std::move(stop.previous);
      output.code = stop.code;
    }
    substitution_status_ = output.code;
    Append(sub_errors_, output.err);
    while (output.out.ends_with('\n')) output.out.pop_back();
    return std::move(output.out);
  }
  std::string Expand(View word, bool quoted, size_t depth) {
    Require(depth < 32);
    std::string result;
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
                 std::to_string(Arithmetic(script, state_.vars).Read()));
        else
          Append(result, Substitution(script, depth + 1));
        i = end;
      } else if (c == '$' && i + 1 < word.size() && word[i + 1] == '{') {
        auto end = Match(word, i + 1, depth);
        Append(result, Parameter(word.substr(i + 2, end - i - 2), depth + 1));
        i = end;
      } else if (c == '$' && i + 1 < word.size() &&
                 (NameChar(word[i + 1]) || View("?#").contains(word[i + 1]))) {
        size_t begin = ++i;
        if (!View("?#").contains(word[i]))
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
          Fields(std::string(raw.substr(0, brace)) + std::string(item) +
                     std::string(raw.substr(end + 1)),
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
          if (num(a, x) && num(b, y)) {
            while (true) {
              expand(std::to_string(x));
              if (x == y) break;
              x += x < y ? 1 : -1;
            }
            return;
          }
        }
      }
    }
    auto value = Expand(raw, false, depth);
    auto charge = [&](size_t bytes) {
      Require(args.size() < 16384 && bytes <= (4 << 20) - argument_bytes_);
      argument_bytes_ += bytes;
    };
    auto add = [&](View v) {
      if (v.find_first_of("*?[") != v.npos &&
          raw.find_first_of("'\"\\") == raw.npos && v != "[") {
        size_t n = args.size();
        auto base = Parent(v);
        auto pattern = Name(v);
        auto dir = Resolve(state_.cwd, base);
        if (action_.fs.Directory(dir))
          for (auto& name : action_.fs.List(dir)) {
            action_.Check();
            if (!fnmatch(pattern.c_str(), name.c_str(), FNM_PERIOD)) {
              charge(v.size() - pattern.size() + name.size());
              args.emplace_back(v.substr(0, v.size() - pattern.size()));
              Append(args.back(), name);
            }
          }
        if (args.size() != n) return;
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
  Output Simple(const Words& tokens, View input, size_t depth,
                const Node* wrapped);
  Output Evaluate(const Node& node, View input, bool publish, size_t depth);
  Action& action_;
  State& state_;
  // Each substitution, pipeline stage and subshell owns a new interpreter.
  // It can never transfer control to a loop in its caller.
  size_t active_loops_ = 0;
  int substitution_status_ = 0;
  std::string sub_errors_;
  // Definitions point into this command's immutable parsed tree.
  std::map<std::string, const Node*> functions_;
  Args parameters_;
  size_t consumed_ = 0, argument_bytes_ = 0;
  using Locals = std::map<std::string, std::optional<std::string>>;
  Locals* locals_ = nullptr;
};
Output Interpreter::Simple(const Words& tokens, View input, size_t depth,
                           const Node* wrapped) {
  Require(++action_.commands <= 512);
  argument_bytes_ = 0;
  auto& fs = action_.fs;
  Args args;
  // Resolve each descriptor at the point of redirection, so 2>&1 follows
  // the previous stdout and never acquires a later file redirection.
  struct Target {
    int fd;
    std::string path;
  };
  Target out{1, {}}, err{2, {}};
  std::string stdin_bytes;
  sub_errors_.clear();
  substitution_status_ = 0;
  size_t used = 0;
  Variables assignments;
  for (size_t i = 0; i < tokens.size(); ++i) {
    auto word = tokens[i];
    if (!Redirect(word)) {
      auto equal = word.find('=');
      if (args.empty() && equal != word.npos &&
          Variable(word.substr(0, equal))) {
        auto value = Expand(word.substr(equal + 1), false, depth);
        used += value.size();
        assignments[std::string(word.substr(0, equal))] = std::move(value);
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
      stdin_bytes = word == "<<" ? Expand(doc, true, depth) : std::string(doc);
      input = stdin_bytes;
      continue;
    }
    auto arg = Expand(tokens[++i], false, depth);
    if (word == ">&" && arg == "2") {
      out = err;
      continue;
    }
    if (word == "<<<") {
      stdin_bytes = arg + "\n";
      input = stdin_bytes;
      continue;
    }
    try {
      auto path = Resolve(state_.cwd, arg);
      if (word == "<") {
        stdin_bytes = fs.Read(path);
        input = stdin_bytes;
        continue;
      }
      fs.Write(path, {}, word.ends_with(">>"));
      auto& target = word.starts_with('2') ? err : out;
      target = {0, path};
      if (word == ">&") err = out;
    } catch (const Failure& e) {
      return {"", "bash: " + arg + ": " + e.reason + "\n", 1};
    }
  }
  Output part;
  bool exiting = false;
  std::optional<bool> loop_stop;
  // Apply the current redirections before propagating a transfer outward.
  auto nested = [&](const Node& node) {
    try {
      return Evaluate(node, input, false, depth + 1);
    } catch (Terminate& stop) {
      exiting = true;
      stop.previous.code = stop.code;
      return std::move(stop.previous);
    } catch (Jump& jump) {
      loop_stop = jump.stop;
      return std::move(jump.previous);
    }
  };
  if (wrapped) {
    size_t previous = consumed_;
    consumed_ = 0;
    part = nested(*wrapped);
    consumed_ = previous;
  } else if (args.empty() || args[0] == "export" || args[0] == "unset" ||
             args[0] == "local") {
    if (args.empty()) part.code = substitution_status_;
    for (size_t i = 1; i < args.size(); ++i) {
      auto pos = args[i].find('=');
      auto name = args[i].substr(0, pos);
      if (!Variable(name)) return {"", "bash: invalid variable name\n", 1};
      if (args[0] == "local") {
        if (!locals_)
          return {"", "bash: local: can only be used in a function\n", 1};
        if (!locals_->contains(name)) {
          auto it = state_.vars.find(name);
          if (it == state_.vars.end())
            locals_->emplace(name, std::nullopt);
          else
            locals_->emplace(name, it->second);
        }
      }
      if (args[0] == "unset")
        state_.vars.erase(name);
      else if (pos != std::string::npos)
        assignments[name] = args[i].substr(pos + 1);
    }
    for (auto& [key, val] : assignments) state_.vars[key] = std::move(val);
    size_t bytes = 0;
    for (auto& [key, val] : state_.vars) bytes += key.size() + val.size();
    Require(bytes <= kOutput);
  } else if (args[0] == "exit") {
    int code = state_.status;
    if (args.size() > 1) {
      View arg = args[1];
      auto [p, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), code);
      if (ec != std::errc() || p != arg.data() + arg.size()) code = 2;
    }
    throw Terminate{code & 255};
  } else if (args[0] == "break" || args[0] == "continue") {
    // The virtual shell treats a transfer outside a loop as a no-op.
    if (active_loops_) throw Jump{args[0] == "break"};
  } else if (args[0] == "set") {
    for (size_t i = 1; i < args.size(); ++i) {
      if (args[i] == "pipefail")
        state_.pipefail = true;
      else if (args[i].starts_with('-') && args[i].contains('e'))
        state_.errexit = true;
      else if (args[i] == "+e")
        state_.errexit = false;
    }
  } else if (args[0] == "read") {
    auto key = args.size() > 1 ? args.back() : "REPLY";
    Syntax(Variable(key));
    if (stdin_bytes.empty())
      input.remove_prefix(std::min(consumed_, input.size()));
    auto end = input.find('\n');
    auto value = input.substr(0, end);
    Require(value.size() <= kOutput);
    state_.vars[key] = value;
    if (stdin_bytes.empty()) consumed_ += value.size() + (end != input.npos);
    part.code = end == input.npos;
  } else if (auto it = functions_.find(args[0]); it != functions_.end()) {
    auto previous = std::move(parameters_);
    Locals saved;
    auto* restore_locals = locals_;
    locals_ = &saved;
    ScopeExit restore([&] {
      parameters_ = std::move(previous);
      locals_ = restore_locals;
    });

    parameters_.assign(args.begin() + 1, args.end());
    part = nested(*it->second);
    for (auto& [name, old] : saved) {
      if (old)
        state_.vars[name] = std::move(*old);
      else
        state_.vars.erase(name);
    }
  } else
    part = Execute(action_, state_, std::move(args), input);
  Output result{"", std::move(sub_errors_), part.code};
  auto send = [&](const Target& dest, View bytes) {
    if (dest.fd == 0)
      fs.Write(dest.path, bytes, true);
    else
      Append(dest.fd == 1 ? result.out : result.err, bytes);
  };
  send(out, part.out);
  send(err, part.err);
  if (exiting) throw Terminate{part.code, std::move(result)};
  if (loop_stop) throw Jump{*loop_stop, std::move(result)};
  return result;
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
  if (node.kind == Kind::kFunction) {
    functions_[std::string(node.words[0])] = &children[0];
    return {};
  }
  if (node.kind == Kind::kCase) {
    auto value = Expand(node.words[0], false, depth);
    for (auto& entry : children)
      for (auto word : entry.words) {
        auto pattern = Expand(word, false, depth);
        if (!fnmatch(pattern.c_str(), value.c_str(), 0))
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
                       : !fnmatch(right.c_str(), left.c_str(), 0);
      result.code = match == (words[1] == "!=");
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
          current = Interpreter(action_, fork)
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
      return Interpreter(action_, fork)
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
    ++active_loops_;
    ScopeExit leave_loop([&] { --active_loops_; });
    for (size_t i = 0;; ++i) {
      try {
        if (node.kind == Kind::kFor) {
          if (i == fields.size()) break;
          state_.vars[std::string(node.words[0])] = fields[i];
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
