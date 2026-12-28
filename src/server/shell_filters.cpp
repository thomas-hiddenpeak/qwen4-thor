#include "shell_workspace.h"

#include "shell_pattern.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <cctype>
#include <cmath>
#include <deque>
#include <limits>
#include <optional>
#include <set>

namespace q4t::server::detail::shell {
namespace {
using Lines = std::pmr::vector<View>;
void Usage(bool valid) {
  if (!valid) throw Failure{"invalid arguments", 2};
}
int Parse(View number) {
  int result = 0;
  Usage(!number.empty());
  auto [p, e] =
      std::from_chars(number.data(), number.data() + number.size(), result);
  Usage(e == std::errc() && p == number.data() + number.size());
  return result;
}
Lines Split(View s, char delimiter, bool trailing = false) {
  Lines parts;
  while (!s.empty()) {
    auto n = s.find(delimiter);
    Require(parts.size() < 100000);
    parts.push_back(s.substr(0, n));
    if (n == s.npos) break;
    s.remove_prefix(n + 1);
    if (trailing && s.empty()) parts.emplace_back();
  }
  return parts;
}
Text Lower(View s) {
  Text result(s);
  for (char& c : result) c = std::tolower(static_cast<unsigned char>(c));
  return result;
}
Text ExpandSet(View chars) {
  Text result;
  auto next = [&]() {
    unsigned char c = chars.front();
    chars.remove_prefix(1);
    if (c == '\\' && !chars.empty()) {
      c = chars.front();
      chars.remove_prefix(1);
      if (c == 'n') return static_cast<unsigned char>('\n');
      if (c == 't') return static_cast<unsigned char>('\t');
      if (c == 'r') return static_cast<unsigned char>('\r');
    }
    return c;
  };
  while (!chars.empty()) {
    if (chars.starts_with("[:")) {
      auto n = chars.find(":]");
      Usage(n != View::npos);
      auto cls = chars.substr(2, n - 2);
      chars.remove_prefix(n + 2);
      for (int i = 0; i <= 127; ++i) {
        if ((cls == "lower" && std::islower(i)) ||
            (cls == "upper" && std::isupper(i)) ||
            (cls == "alpha" && std::isalpha(i)) ||
            (cls == "digit" && std::isdigit(i)) ||
            (cls == "alnum" && std::isalnum(i)) ||
            (cls == "space" && std::isspace(i)) ||
            (cls == "blank" && std::isblank(i)) ||
            (cls == "punct" && std::ispunct(i)))
          result += char(i);
      }
    } else {
      int a = next();
      int b = a;
      if (chars.size() > 1 && chars[0] == '-') {
        chars.remove_prefix(1);
        b = next();
      }
      Usage(a <= b);
      for (; a <= b; ++a) result += char(a);
    }
    Require(result.size() <= 65536);
  }
  return result;
}
Text Translate(View src, View flags, View from, View to) {
  auto a = ExpandSet(from), b = ExpandSet(to);
  bool del = flags.contains('d'), squeeze = flags.contains('s');
  Usage(!a.empty() && (del || squeeze || !b.empty()));
  std::array<int, 256> table;
  table.fill(-1);
  for (size_t j = 0; j < a.size(); ++j)
    table[static_cast<unsigned char>(a[j])] = static_cast<int>(j);
  Text out;
  for (unsigned char ch : src) {
    int index = table[ch];
    if (flags.contains('c')) index = index < 0 ? 0 : -1;
    if (index >= 0) {
      if (del) continue;
      if (!b.empty()) ch = b[std::min<size_t>(index, b.size() - 1)];
    }
    if (squeeze && !out.empty() && out.back() == char(ch) &&
        (b.empty() ? index >= 0 : b.contains(char(ch))))
      continue;
    Require(out.size() < kOutput);
    out += char(ch);
  }
  return out;
}

View TakeRune(View& bytes) {
  size_t n = 1;
  while (n < bytes.size() && (bytes[n] & 0xc0) == 0x80) ++n;
  auto first = bytes.substr(0, n);
  bytes.remove_prefix(n);
  return first;
}
// Compile all expressions before editing a file. They share one pattern
// space per line, so addresses and captures see earlier substitutions.
struct SedExpression {
  size_t lo = 1, hi, step = 1, occurrence = 1;
  std::pmr::map<Text, Text> translation;
  char op;
  bool global = false, print = false;
  Text replace;
  bool invert = false;
  std::optional<Pattern> address_re, search;

  SedExpression(View script, View options, size_t total) : hi(total) {
    auto address = [&]() -> size_t {
      if (script.starts_with('$')) {
        script.remove_prefix(1);
        return total;
      }
      View n = script.substr(0, script.find_first_not_of("0123456789"));
      script.remove_prefix(n.size());
      return Parse(n);
    };
    if (!script.empty() &&
        (script.front() == '$' ||
         std::isdigit(static_cast<unsigned char>(script.front())))) {
      hi = lo = address();
      if (script.starts_with('~')) {
        script.remove_prefix(1);
        step = address();
        Usage(step > 0);
        hi = total;
      } else if (script.starts_with(',')) {
        script.remove_prefix(1);
        hi = address();
      }
    }
    auto section = [&](char delimiter) {
      Text result;
      while (!script.empty()) {
        char c = script.front();
        script.remove_prefix(1);
        if (c == delimiter) return result;
        if (c == '\\' && !script.empty()) {
          if (script[0] != delimiter) result += '\\';
          c = script.front();
          script.remove_prefix(1);
        }
        result += c;
      }
      throw Failure{"unterminated expression", 1};
    };
    Text address_pattern;
    if (script.starts_with('/')) {
      script.remove_prefix(1);
      address_pattern = section('/');
    }
    Text find;
    if (script.starts_with('!')) {
      invert = true;
      script.remove_prefix(1);
    }
    Usage(!script.empty());
    op = script[0];
    script.remove_prefix(1);
    if (op == 's') {
      Usage(!script.empty());
      char delim = script[0];
      script.remove_prefix(1);
      find = section(delim);
      replace = section(delim);
      auto flags = script;
      if (auto at = script.find_first_of("0123456789"); at != View::npos) {
        auto digits = script.substr(at);
        digits = digits.substr(0, digits.find_first_not_of("0123456789"));
        auto n = Parse(digits);
        Usage(n > 0 &&
              script.substr(0, at).find_first_not_of("gpIi") == View::npos);
        occurrence = n;
        script.remove_prefix(at + digits.size());
      }
      Usage(script.find_first_not_of("gpIi") == script.npos);
      script = flags;
    } else if (op == 'y') {
      Usage(!script.empty());
      auto delim = script.front();
      script.remove_prefix(1);
      auto from = section(delim);
      auto to = section(delim);
      View a = from, b = to;
      Usage(script.empty() && !a.empty());
      while (!a.empty()) {
        Usage(!b.empty());
        auto key = TakeRune(a);
        translation[Text(key)] = TakeRune(b);
      }
      Usage(b.empty());
    } else if (View("btT:").contains(op)) {
      auto first = script.find_first_not_of(" \t");
      if (first != View::npos) replace = script.substr(first);
      Usage(op != ':' || !replace.empty());
    } else if (View("iac").contains(op)) {
      if (script.starts_with(' ')) script.remove_prefix(1);
      if (script.starts_with('\\')) script.remove_prefix(1);
      replace = script;
    } else
      Usage(View("pdqQhHgGxnN=lPD").contains(op) && script.empty());
    bool extended = options.contains('E') || options.contains('r');
    if (!address_pattern.empty())
      address_re.emplace(address_pattern, false, extended);
    if (op == 's') {
      global = script.contains('g');
      print = script.contains('p');
      search.emplace(find, script.contains('i') || script.contains('I'),
                     extended);
    }
  }

  // Returns whether this instruction takes effect on the current line.
  bool Apply(Action& action, size_t number, View& line, Text& storage) {
    action.Check();
    bool selected = number >= lo && number <= hi && (number - lo) % step == 0 &&
                    (!address_re || address_re->Search(line));
    if (selected == invert) return false;
    if (op != 's') return true;
    Pattern& pattern = *search;
    Text changed;
    bool substituted = false;
    size_t pos = 0, count = 0;
    while (pattern.Search(line, pos)) {
      action.Check();
      Append(changed, line.substr(pos, pattern.Start() - pos));
      if (++count < occurrence)
        Append(changed, pattern.Group(line));
      else {
        substituted = true;
        for (size_t j = 0; j < replace.size(); ++j) {
          char c = replace[j];
          if (c == '&')
            Append(changed, pattern.Group(line));
          else if (c == '\\' && j + 1 < replace.size()) {
            c = replace[++j];
            if (c >= '0' && c <= '9')
              Append(changed, pattern.Group(line, c - '0'));
            else
              Append(changed, c == 'n' ? "\n" : c == 't' ? "\t" : View(&c, 1));
          } else
            Append(changed, View(&c, 1));
        }
      }
      pos = pattern.End();
      if ((substituted && !global) || pos == line.size()) break;
      if (pos == pattern.Start()) {
        auto begin = pos++;
        while (pos < line.size() && (line[pos] & 0xc0) == 0x80) ++pos;
        Append(changed, line.substr(begin, pos - begin));
      }
    }
    if (substituted) {
      Append(changed, line.substr(pos));
      storage = std::move(changed);
      line = storage;
    }
    return substituted;
  }
};
void Sed(Action& action, Text& out, const Lines& lines, const Lines& scripts,
         View options, bool final_newline) {
  std::pmr::deque<SedExpression> expressions;
  for (auto script : scripts) {
    // Semicolons inside addresses or either substitution field are data.
    while (!script.empty()) {
      action.Check();
      auto begin = script.find_first_not_of(" \t;\n");
      if (begin == View::npos) break;
      script.remove_prefix(begin);
      size_t n = 0;
      auto section = [&](char delimiter) {
        while (n < script.size()) {
          char c = script[n++];
          if (c == delimiter) return;
          if (c == '\\' && n < script.size()) ++n;
        }
      };
      if (script.front() == '/') {
        ++n;
        section('/');
      } else
        while (n < script.size() && View("0123456789,$~").contains(script[n]))
          ++n;
      if (n < script.size() && script[n] == '!') ++n;
      if (n + 1 < script.size() && View("sy").contains(script[n])) {
        char delimiter = script[n + 1];
        n += 2;
        section(delimiter);
        section(delimiter);
      }
      size_t cut = script.find_first_of(";\n", n);
      auto expression = script.substr(0, cut);
      if (n >= expression.size() || !View("iac").contains(expression[n]))
        expression =
            expression.substr(0, expression.find_last_not_of(" \t\r") + 1);
      Require(expressions.size() < kEntries);
      expressions.emplace_back(expression, options, lines.size());
      if (cut == View::npos) break;
      script.remove_prefix(cut + 1);
    }
  }
  std::pmr::map<Text, size_t> labels;
  for (size_t i = 0; i < expressions.size(); ++i)
    if (expressions[i].op == ':') labels[expressions[i].replace] = i + 1;
  for (auto& expr : expressions)
    if (View("btT").contains(expr.op) && !expr.replace.empty())
      Usage(labels.contains(expr.replace));
  Text hold;
  for (size_t i = 0; i < lines.size(); ++i) {
    View line = lines[i];
    Text storage;
    auto write = [&] {
      Append(out, line);
      if (i + 1 < lines.size() || final_newline) Append(out, "\n");
    };
    Text after;
    bool deleted = false, quit = false;
    bool substituted = false;
    for (size_t pc = 0; pc < expressions.size();) {
      auto& expr = expressions[pc++];
      if (!expr.Apply(action, i + 1, line, storage)) continue;
      const char op = expr.op;
      if (op == 's') substituted = true;
      if (op == 'h') hold = line;
      if (op == 'H') {
        Append(hold, "\n");
        Append(hold, line);
      }
      if (op == 'g') {
        storage = hold;
        line = storage;
      }
      if (op == 'x') {
        Text old(line);
        storage = std::move(hold);
        hold = std::move(old);
        line = storage;
      }
      if (op == 'G' || op == 'N') {
        if (op == 'N' && i + 1 == lines.size()) break;
        Text joined(line);
        Append(joined, "\n");
        if (op == 'G')
          Append(joined, hold);
        else {
          Append(joined, lines[++i]);
          substituted = false;
        }
        storage = std::move(joined);
        line = storage;
      }
      if (op == 'n') {
        if (!options.contains('n')) write();
        if (i + 1 == lines.size()) {
          deleted = true;
          break;
        }
        line = lines[++i];
        substituted = false;
      }
      if (op == 'P') {
        Append(out, line.substr(0, line.find('\n')));
        Append(out, "\n");
      }
      if (op == 'D') {
        auto first = line.find('\n');
        if (first == View::npos) {
          deleted = true;
          break;
        }
        line.remove_prefix(first + 1);
        pc = 0;
      }
      if (op == 'y') {
        Text changed;
        View remaining = line;
        while (!remaining.empty()) {
          auto ch = TakeRune(remaining);
          auto it = expr.translation.find(Text(ch));
          Append(changed, it == expr.translation.end() ? ch : View(it->second));
        }
        storage = std::move(changed);
        line = storage;
      }
      if (op == '=') Append(out, Decimal(i + 1) + "\n");
      if (op == 'l') {
        for (char c : line)
          Append(out, c == '\t'   ? "\\t"
                      : c == '\n' ? "\\n"
                      : c == '\r' ? "\\r"
                      : c == '\\' ? "\\\\"
                                  : View(&c, 1));
        Append(out, "$\n");
      }
      if (op == 'b' || op == 't' || op == 'T') {
        bool branch = op == 'b' || (op == 't') == substituted;
        if (op != 'b') substituted = false;
        if (branch)
          pc = expr.replace.empty() ? expressions.size()
                                    : labels.at(expr.replace);
      }
      if (op == 'Q') {
        deleted = true;
        quit = true;
        break;
      }
      if (expr.op == 'p' || expr.print) write();
      if (expr.op == 'i' || expr.op == 'c') {
        Append(out, expr.replace);
        Append(out, "\n");
      }
      if (expr.op == 'a') {
        Append(after, expr.replace);
        Append(after, "\n");
      }
      if (expr.op == 'd' || expr.op == 'c') {
        deleted = true;
        break;
      }
      if (expr.op == 'q') {
        quit = true;
        break;
      }
    }
    if (!deleted && !options.contains('n')) write();
    Append(out, after);
    if (quit) break;
  }
}
struct SortKey {
  int first = 0, last = 0;
  size_t offset = 0;
  View flags;
};
struct Options {
  Text flags, fields, output;
  Args pattern_files, includes, excludes, excluded_dirs;
  std::pmr::vector<SortKey> keys;
  size_t before = 0, after = 0, maximum = View::npos;
  Lines patterns;
  char delimiter = '\t';
  int count = 10;
  bool positive = false;
  Args files;
  bool Has(char c) const { return flags.contains(c); }
};
Options ParseOptions(const Args& args) {
  const auto& cmd = args[0];
  Options opts;
  size_t i = 1;
  for (; i < args.size(); ++i) {
    View arg = args[i];
    if (arg == "--") {
      ++i;
      break;
    }
    if (!arg.starts_with('-') || arg == "-") break;
    if (arg.starts_with("--")) {
      if (cmd == "uniq" && arg == "--count")
        opts.flags += 'c';
      else if (cmd == "uniq" && arg == "--repeated")
        opts.flags += 'd';
      else if (cmd == "uniq" && arg == "--unique")
        opts.flags += 'u';
      else if (cmd == "uniq" && arg == "--ignore-case")
        opts.flags += 'i';
      else if (cmd == "tr" && arg == "--delete")
        opts.flags += 'd';
      else if (cmd == "tr" && arg == "--squeeze-repeats")
        opts.flags += 's';
      else if (cmd == "tr" && arg == "--complement")
        opts.flags += 'c';
      else if (cmd == "grep" && arg.starts_with("--include="))
        opts.includes.emplace_back(arg.substr(10));
      else if (cmd == "grep" && arg.starts_with("--exclude="))
        opts.excludes.emplace_back(arg.substr(10));
      else if (cmd == "grep" && arg.starts_with("--exclude-dir="))
        opts.excluded_dirs.emplace_back(arg.substr(14));
      else if (cmd == "grep" && arg.starts_with("--max-count=")) {
        int n = Parse(arg.substr(12));
        Usage(n >= 0);
        opts.maximum = n;
      } else if (cmd == "sort" && arg == "--human-numeric-sort")
        opts.flags += 'h';
      else if (cmd == "sort" && arg == "--ignore-leading-blanks")
        opts.flags += 'b';
      else if (cmd == "sort" && arg == "--dictionary-order")
        opts.flags += 'd';
      else if (cmd == "sort" && arg == "--version-sort")
        opts.flags += 'V';
      else if (cmd == "sort" && arg == "--month-sort")
        opts.flags += 'M';
      else if (cmd == "sort" && arg == "--stable")
        opts.flags += 's';
      else if (cmd == "sort" && arg == "--check")
        opts.flags += 'c';
      else if (cmd == "cat" && arg == "--number")
        opts.flags += "n";
      else if (cmd == "cat" && arg == "--show-ends")
        opts.flags += "E";
      else if (cmd == "cat" && arg == "--number-nonblank")
        opts.flags += "b";
      else if (cmd == "cat" && arg == "--show-all")
        opts.flags += "A";
      else if (cmd == "cat" && arg == "--show-tabs")
        opts.flags += "T";
      else if (cmd == "cat" && arg == "--squeeze-blank")
        opts.flags += "s";
      else if (cmd == "wc" && arg == "--chars")
        opts.flags += "m";
      else if (cmd == "wc" && arg == "--bytes")
        opts.flags += "c";
      else if (cmd == "wc" && arg == "--lines")
        opts.flags += "l";
      else if (cmd == "wc" && arg == "--words")
        opts.flags += "w";
      else if ((cmd == "head" || cmd == "tail") &&
               (arg.starts_with("--lines=") || arg.starts_with("--bytes="))) {
        opts.flags += arg.starts_with("--bytes=") ? 'c' : 'n';
        opts.count = Parse(arg.substr(8));
      } else if ((cmd == "head" || cmd == "tail") &&
                 (arg == "--quiet" || arg == "--silent"))
        opts.flags += "q";
      else if ((cmd == "head" || cmd == "tail") && arg == "--verbose")
        opts.flags += "v";
      else if (cmd == "sort" && arg == "--ignore-case")
        opts.flags += "f";
      else if (cmd == "grep" && arg == "--recursive")
        opts.flags += "r";
      else if (cmd == "grep" && arg == "--only-matching")
        opts.flags += "o";
      else if (cmd == "grep" && arg == "--files-without-match")
        opts.flags += "L";
      else if (cmd == "grep" && arg == "--files-with-matches")
        opts.flags += "l";
      else if (cmd == "grep" && arg == "--word-regexp")
        opts.flags += "w";
      else if (cmd == "grep" && arg == "--ignore-case")
        opts.flags += "i";
      else if (cmd == "grep" && arg == "--fixed-strings")
        opts.flags += "F";
      else if (cmd == "grep" && arg == "--line-number")
        opts.flags += "n";
      else if (cmd == "grep" && arg == "--invert-match")
        opts.flags += "v";
      else if (cmd == "grep" && arg == "--count")
        opts.flags += "c";
      else if (cmd == "grep" &&
               (arg == "--extended-regexp" || arg == "--perl-regexp"))
        opts.flags += "E";
      else if (cmd == "sed" && arg == "--in-place")
        opts.flags += "i";
      else if (cmd == "sort" && arg == "--reverse")
        opts.flags += "r";
      else if (cmd == "sort" && arg == "--numeric-sort")
        opts.flags += "n";
      else if (cmd == "sort" && arg == "--unique")
        opts.flags += "u";
      else
        throw Failure{"unrecognized option '" + Text(arg) + "'"};
      continue;
    }
    arg.remove_prefix(1);
    if ((cmd == "head" || cmd == "tail") &&
        std::isdigit(static_cast<unsigned char>(arg.front()))) {
      opts.count = Parse(arg);
      continue;
    }
    while (!arg.empty()) {
      char c = arg.front();
      arg.remove_prefix(1);
      View valid = cmd == "cat"    ? "nbEAsTvetu"
                   : cmd == "grep" ? "iEPvFqnlwchoxeABCmLfrR"
                   : cmd == "uniq" ? "cdiu"
                   : cmd == "sort" ? "nrfuktsobdhMVc"
                   : cmd == "tr"   ? "cds"
                   : cmd == "wc"   ? "mclw"
                   : cmd == "cut"  ? "dfbcs"
                   : cmd == "sed"  ? "nreEif"
                                   : "cnqv";
      if (!valid.contains(c))
        throw Failure{Text("invalid option -- '") + c + "'"};
      opts.flags += c;
      if (cmd == "cat" && c == 'e') opts.flags += "vE";
      if (cmd == "cat" && c == 't') opts.flags += "vT";
      if ((cmd == "sed" && c == 'f') ||
          (cmd == "grep" && View("ABCmf").contains(c)) ||
          (cmd == "sort" && c == 'o')) {
        if (arg.empty()) {
          Usage(++i < args.size());
          arg = args[i];
        }
        if (c == 'f')
          opts.pattern_files.emplace_back(arg);
        else if (c == 'o')
          opts.output = arg;
        else {
          int n = Parse(arg);
          Usage(n >= 0);
          if (c == 'A' || c == 'C') opts.after = n;
          if (c == 'B' || c == 'C') opts.before = n;
          if (c == 'm') opts.maximum = n;
        }
        arg = {};
        continue;
      }
      // The pinned virtual command accepts -i.bak but writes no backup.
      if (cmd == "sed" && c == 'i' && arg.starts_with('.')) arg = {};
      if (cmd == "sort" && (c == 'k' || c == 't')) {
        if (arg.empty()) {
          Usage(++i < args.size());
          arg = args[i];
        }
        if (c == 't') {
          Usage(arg.size() == 1);
          opts.delimiter = arg[0];
        } else {
          auto part = arg.substr(0, arg.find_first_not_of("0123456789"));
          SortKey key;
          key.first = Parse(part);
          Usage(key.first > 0);
          auto flags = arg.substr(part.size());
          if (flags.starts_with('.')) {
            flags.remove_prefix(1);
            auto col = flags.substr(0, flags.find_first_not_of("0123456789"));
            auto n = Parse(col);
            Usage(n > 0);
            key.offset = n - 1;
            flags.remove_prefix(col.size());
          }
          if (flags.starts_with(',')) {
            flags.remove_prefix(1);
            auto digits =
                flags.substr(0, flags.find_first_not_of("0123456789"));
            key.last = Parse(digits);
            Usage(key.last >= key.first);
            flags.remove_prefix(digits.size());
          }
          Usage(flags.find_first_not_of("fnr") == View::npos);
          key.flags = flags;
          Require(opts.keys.size() < 128);
          opts.keys.push_back(key);
        }
        arg = {};
        continue;
      }
      if (((cmd == "head" || cmd == "tail") && (c == 'n' || c == 'c')) ||
          (cmd == "cut" && View("fdbc").contains(c)) ||
          ((cmd == "sed" || cmd == "grep") && c == 'e')) {
        if (arg.empty()) {
          Usage(++i < args.size());
          arg = args[i];
        }
        if (c == 'e') {
          opts.patterns.push_back(arg);
        } else if (cmd == "cut") {
          if (c == 'd') {
            Usage(arg.size() == 1);
            opts.delimiter = arg[0];
          } else
            opts.fields = arg;
        } else {
          opts.positive = arg.starts_with('+');
          if (opts.positive) arg.remove_prefix(1);
          opts.count = Parse(arg);
        }
        arg = {};
      }
    }
  }
  if ((cmd == "sed" || cmd == "grep") && opts.patterns.empty() &&
      opts.pattern_files.empty()) {
    Usage(i < args.size());
    opts.patterns.push_back(args[i++]);
  }
  for (; i < args.size(); ++i) opts.files.push_back(args[i]);
  return opts;
}
}  // namespace
Output Filter(Action& action, State& state, const Args& args, View input) {
  const auto& cmd = args[0];
  auto opt = ParseOptions(args);
  auto has = [&](char c) { return opt.Has(c); };
  Output result;
  auto& out = result.out;
  if (cmd == "tr") {
    Usage(!opt.files.empty() && opt.files.size() <= 2);
    out = Translate(input, opt.flags, opt.files[0],
                    opt.files.size() == 2 ? opt.files[1] : "");
    return result;
  }
  if (cmd == "sed" && has('i') && opt.files.empty())
    throw Failure{"-i requires at least one file argument"};
  if (opt.files.empty()) opt.files.emplace_back("-");
  std::pmr::deque<Text> sources;
  Text merged;
  if ((cmd == "sort" || cmd == "uniq") && opt.files.size() > 1) {
    for (auto& file : opt.files) {
      action.Check();
      try {
        auto payload = file == "-" ? Text(input)
                                   : action.fs.Read(Resolve(state.cwd, file));
        Append(merged, payload, kStorage);
        if (!merged.empty() && !merged.ends_with('\n'))
          Append(merged, "\n", kStorage);
      } catch (const Failure& err) {
        throw Failure{file + ": " + err.reason};
      }
    }
    input = merged;
    opt.files = {"-"};
  }
  if (cmd == "sed") {
    for (auto& file : opt.pattern_files) {
      sources.push_back(action.fs.Read(Resolve(state.cwd, file)));
      opt.patterns.push_back(sources.back());
    }
    if (opt.patterns.empty()) throw Failure{"missing script"};
  }
  if (cmd == "grep") {
    result.code = 1;
    for (const auto& file : opt.pattern_files) {
      sources.push_back(action.fs.Read(Resolve(state.cwd, file)));
      for (auto pattern : Split(sources.back(), '\n'))
        opt.patterns.push_back(pattern);
    }
    if (opt.patterns.empty()) return result;
    auto any = [&](const Args& globs, View name) {
      return std::ranges::any_of(globs, [&](auto& glob) {
        action.Check();
        return Pattern(Glob(glob), false, true).Search(name);
      });
    };
    if (has('r') || has('R')) {
      Args stack(opt.files.rbegin(), opt.files.rend());
      opt.files.clear();
      size_t visits = 0;
      while (!stack.empty()) {
        action.Check();
        Require(++visits <= kEntries);
        auto name = std::move(stack.back());
        stack.pop_back();
        auto path = Resolve(state.cwd, name);
        if (!action.fs.Directory(path)) {
          opt.files.push_back(name);
          continue;
        }
        if (any(opt.excluded_dirs, Name(path))) continue;
        auto list = action.fs.List(path);
        for (auto it = list.rbegin(); it != list.rend(); ++it) {
          Require(stack.size() < kEntries);
          stack.push_back(name == "." ? *it : name + "/" + *it);
        }
      }
    }
    std::erase_if(opt.files, [&](const Text& file) {
      auto base = Name(file);
      return any(opt.excludes, base) ||
             (!opt.includes.empty() && !any(opt.includes, base));
    });
  }
  std::array<size_t, 3> totals{};
  auto counts = [&](const std::array<size_t, 3>& values, View file) {
    Args fields;
    if (has('l') || opt.flags.empty()) fields.push_back(Decimal(values[0]));
    if (has('w') || opt.flags.empty()) fields.push_back(Decimal(values[1]));
    if (has('c') || has('m') || opt.flags.empty())
      fields.push_back(Decimal(values[2]));
    size_t width = opt.files.size() > 1 ? 3 : 0;
    for (auto& n : fields) width = std::max(width, n.size());
    for (auto& n : fields) {
      if (&n != &fields.front()) Append(out, " ");
      Append(out, Text(width - n.size(), ' '));
      Append(out, n);
    }
    if (file != "-") {
      Append(out, " ");
      Append(out, file);
    }
    Append(out, "\n");
  };
  for (auto& file : opt.files) {
    action.Check();
    Text owned;
    auto bytes = input;
    if (file != "-") {
      try {
        owned = action.fs.Read(Resolve(state.cwd, file));
      } catch (const Failure& e) {
        result.code = cmd == "grep" ? 2 : 1;
        Append(result.err, cmd + ": " + file + ": " + e.reason + "\n");
        continue;
      }
      bytes = owned;
    }
    auto put = [&](View text) { Append(out, text); };
    auto line = [&](View text) {
      put(text);
      put("\n");
    };
    if (cmd == "cat" && opt.flags.empty()) {
      put(bytes);
      continue;
    }
    if (cmd == "wc") {
      size_t words = 0, characters = 0, newlines = 0;
      bool space = true;
      for (unsigned char c : bytes) {
        if (c == '\n') ++newlines;
        if ((c & 0xc0) != 0x80) ++characters;
        if (space && !std::isspace(c)) ++words;
        space = std::isspace(c);
      }
      std::array<size_t, 3> values{newlines, words,
                                   has('m') ? characters : bytes.size()};
      for (size_t i = 0; i < 3; ++i) totals[i] += values[i];
      counts(values, file);
      continue;
    }
    if (cmd == "head" || cmd == "tail") {
      if (!has('q') && (has('v') || opt.files.size() > 1)) {
        if (!out.empty()) put("\n");
        line("==> " + file + " <==");
      }
      bool head = cmd == "head";
      bool from_start = head ? opt.count >= 0 : (opt.positive && !has('c'));
      size_t count = std::abs(static_cast<int64_t>(opt.count));
      if (!head && from_start && count) --count;
      size_t index = 0;
      if (has('c'))
        index = from_start ? std::min(count, bytes.size())
                           : bytes.size() - std::min(count, bytes.size());
      else if (from_start) {
        for (size_t i = 0; i < count && index < bytes.size(); ++i) {
          auto pos = bytes.find('\n', index);
          index = pos == bytes.npos ? bytes.size() : pos + 1;
        }
      } else {
        index = bytes.size();
        for (size_t i = 0; i < count && index; ++i) {
          if (bytes[index - 1] == '\n') --index;
          index = index ? bytes.rfind('\n', index - 1) + 1 : 0;
        }
      }
      put(head ? bytes.substr(0, index) : bytes.substr(index));
      continue;
    }
    auto lines = Split(bytes, '\n');
    if (cmd == "cat") {
      size_t index = 0;
      bool blank = false;
      for (auto x : lines) {
        if (has('s') && x.empty() && blank) continue;
        blank = x.empty();
        if (has('b') ? !x.empty() : has('n')) {
          auto n = Decimal(++index);
          if (n.size() < 6) put(Text(6 - n.size(), ' '));
          put(n);
          put("\t");
        }
        if (has('T') || has('A') || has('v')) {
          for (unsigned char c : x) {
            if (c == '\t' && (has('T') || has('A')))
              put("^I");
            else if ((has('A') || has('v')) && c != '\t' &&
                     (c < 32 || c == 127)) {
              put("^");
              put(Text(1, c == 127 ? '?' : c + 64));
            } else
              put(Text(1, c));
          }
        } else
          put(x);
        if (has('E') || has('A')) put("$");
        if (x.data() + x.size() != bytes.data() + bytes.size()) put("\n");
      }
    } else if (cmd == "sed") {
      Text edited;
      Sed(action, has('i') ? edited : out, lines, opt.patterns, opt.flags,
          bytes.ends_with('\n'));
      if (has('i')) {
        if (file == "-")
          throw Failure{"-i requires at least one file argument"};
        try {
          action.fs.Write(Resolve(state.cwd, file), edited, false);
        } catch (const Failure&) {
          throw Failure{file + ": No such file or directory"};
        }
      }
    } else if (cmd == "grep") {
      Text pattern;
      for (size_t p = 0; p < opt.patterns.size(); ++p) {
        if (p) pattern += '|';
        size_t begin = pattern.size();
        Usage(opt.patterns[p].size() <= 4096);
        auto converted = has('E') || has('P') || has('F')
                             ? Text(opt.patterns[p])
                             : BasicPattern(opt.patterns[p], false);
        for (char c : converted) {
          if (has('F') && View("[]()|^$.*+?{}\\").contains(c)) pattern += '\\';
          pattern += c;
        }
        Usage(pattern.size() <= 4096);
        // Two malformed patterns must not form one valid expression.
        if (opt.patterns.size() > 1 && !has('F')) {
          action.Check();
          try {
            Pattern check(View(pattern).substr(begin), has('i'), true);
          } catch (const Failure&) {
            throw Failure{
                "invalid regular expression: " + Text(opt.patterns[p]), 2};
          }
        }
      }
      if (has('w')) pattern = "\\<(" + pattern + ")\\>";
      if (has('x')) pattern = "^(" + pattern + ")$";
      auto re = [&] {
        try {
          return Pattern(pattern, has('i'), true);
        } catch (const Failure&) {
          throw Failure{
              "invalid regular expression: " + Text(opt.patterns.front()), 2};
        }
      }();
      size_t matches = 0, until = 0, last_printed = 0;
      bool filename =
          (opt.files.size() > 1 || has('r') || has('R')) && !has('h');
      auto prefix = [&](size_t number, View marker) {
        if (filename) {
          put(file);
          put(marker);
        }
        if (has('n')) {
          put(Decimal(number + 1));
          put(marker);
        }
      };
      for (size_t i = 0; i < lines.size(); ++i) {
        action.Check();
        auto x = lines[i];
        if (matches == opt.maximum) break;
        if (re.Search(x) == has('v')) continue;
        if (result.code != 2) result.code = 0;
        ++matches;
        if (has('q')) return result;
        if (has('l')) {
          line(file);
          break;
        }
        if (has('c')) continue;
        if (has('L')) continue;
        if ((opt.before || opt.after) && !has('o')) {
          auto lo = i - std::min(i, opt.before);
          if (matches > 1 && lo > until) line("--");
          size_t end = std::min(lines.size(), i + opt.after + 1);
          // Delay trailing lines until their own match status is known.
          for (size_t n = matches == 1 ? lo : last_printed; n < i; ++n) {
            if (n >= until && n < lo) continue;
            if (n < last_printed) continue;
            prefix(n, "-");
            line(lines[n]);
            last_printed = n + 1;
          }
          until = end;
        }
        if (has('o') && !has('v')) {
          do {
            if (re.End() == re.Start()) break;
            action.Check();
            prefix(i, ":");
            line(re.Group(x));
          } while (re.End() < x.size() && re.Search(x, re.End()));
        } else {
          prefix(i, ":");
          line(x);
          last_printed = i + 1;
        }
      }
      for (size_t n = last_printed; n < until; ++n) {
        prefix(n, "-");
        line(lines[n]);
      }
      if (has('L') && !matches) line(file);
      if (has('c') && !has('q')) line(Decimal(matches));
    } else if (cmd == "cut") {
      Usage(!opt.fields.empty());
      std::pmr::vector<std::pair<size_t, size_t>> ranges;
      for (auto f : Split(opt.fields, ',')) {
        auto pos = f.find('-');
        int lo = pos == 0 ? 1 : Parse(f.substr(0, pos));
        int hi = pos == f.npos
                     ? lo
                     : (pos + 1 == f.size() ? std::numeric_limits<int>::max()
                                            : Parse(f.substr(pos + 1)));
        Usage(lo > 0 && lo <= hi);
        ranges.emplace_back(lo, hi);
      }
      for (auto x : lines) {
        action.Check();
        if (has('f') && !x.contains(opt.delimiter)) {
          if (!has('s')) line(x);
          continue;
        }
        auto fields = has('f') ? Split(x, opt.delimiter, true) : Lines{};
        bool first = true;
        size_t n = has('f') ? fields.size() : x.size();
        for (size_t i = 1; i <= n; ++i) {
          action.Check(ranges.size());
          if (!std::ranges::any_of(ranges, [&](auto interval) {
                return i >= interval.first && i <= interval.second;
              }))
            continue;
          if (has('f')) {
            if (!first) put(View(&opt.delimiter, 1));
            put(fields[i - 1]);
          } else
            put(x.substr(i - 1, 1));
          first = false;
        }
        put("\n");
      }
    } else if (cmd == "uniq" || cmd == "sort") {
      auto field = [&](View value, const SortKey& order) {
        if (!order.first) return value;
        for (int k = 1; k < order.first; ++k) {
          if (!has('t'))
            value.remove_prefix(
                std::min(value.size(), value.find_first_not_of(" \t")));
          auto pos =
              has('t') ? value.find(opt.delimiter) : value.find_first_of(" \t");
          if (pos == value.npos) return View{};
          value.remove_prefix(pos + 1);
        }
        if (!has('t'))
          value.remove_prefix(
              std::min(value.size(), value.find_first_not_of(" \t")));
        if (order.last) {
          View tail = value;
          size_t end = 0;
          for (int64_t k = order.first; k <= order.last; ++k) {
            auto n =
                has('t') ? tail.find(opt.delimiter) : tail.find_first_of(" \t");
            if (n == View::npos) return value;
            end = value.size() - tail.size() + n;
            tail.remove_prefix(n + 1);
          }
          value = value.substr(0, end);
        }
        return value;
      };
      auto compare_key = [&](View x, View y, const SortKey& order) {
        auto has = [&](char c) {
          return opt.Has(c) || order.flags.contains(c);
        };
        auto key = [&](View text) {
          text = field(text, order);
          text.remove_prefix(std::min(text.size(), order.offset));
          if (has('b'))
            text.remove_prefix(
                std::min(text.size(), text.find_first_not_of(" \t")));
          return text;
        };
        x = key(x);
        y = key(y);
        if (has('M')) {
          auto month = [](View item) {
            constexpr View months[] = {"jan", "feb", "mar", "apr",
                                       "may", "jun", "jul", "aug",
                                       "sep", "oct", "nov", "dec"};
            auto name = Lower(item.substr(0, 3));
            auto at = std::ranges::find(months, name);
            return at == std::end(months) ? 0
                                          : int(at - std::begin(months) + 1);
          };
          return month(x) - month(y);
        }
        if (has('V')) {
          while (!x.empty() && !y.empty()) {
            auto a = x.find_first_not_of("0123456789");
            auto b = y.find_first_not_of("0123456789");
            if (a && b) {
              auto first = x.substr(0, a), second = y.substr(0, b);
              x.remove_prefix(first.size());
              y.remove_prefix(second.size());
              if (first.size() != second.size())
                return first.size() < second.size() ? -1 : 1;
              if (auto n = first.compare(second)) return n;
            } else {
              if (x[0] != y[0]) return x[0] < y[0] ? -1 : 1;
              x.remove_prefix(1);
              y.remove_prefix(1);
            }
          }
          return x.compare(y);
        }
        if (has('d')) {
          auto letters = [&](View word) {
            Text key;
            for (unsigned char c : word)
              if (std::isalnum(c) || std::isblank(c)) key += c;
            return has('f') ? Lower(key) : key;
          };
          return letters(x).compare(letters(y));
        }
        if (has('n') || has('h')) {
          auto num = [&](View item) {
            while (item.starts_with(' ') || item.starts_with('\t'))
              item.remove_prefix(1);
            double value = 0;
            if (!item.empty()) {
              auto end = item.data() + item.size();
              auto [ptr, ec] = std::from_chars(item.data(), end, value);
              if (ec == std::errc() && has('h') && ptr < end) {
                auto n =
                    View("KMGTPEZY")
                        .find(std::toupper(static_cast<unsigned char>(*ptr)));
                if (n != View::npos)
                  value = std::ldexp(value, int(10 * (n + 1)));
              }
            }
            return std::isfinite(value) ? value : 0.;
          };
          double a = num(x), b = num(y);
          return a == b ? 0 : a < b ? -1 : 1;
        }
        return has('i') || has('f') ? Lower(x).compare(Lower(y)) : x.compare(y);
      };
      auto compare = [&](View x, View y) {
        if (opt.keys.empty()) return compare_key(x, y, SortKey{});
        for (auto& order : opt.keys) {
          auto diff = compare_key(x, y, order);
          if (diff != 0) {
            int direction = diff < 0 ? -1 : 1;
            return order.flags.contains('r') && !has('r') ? -direction
                                                          : direction;
          }
        }
        return 0;
      };
      if (cmd == "sort") {
        auto less = [&](View a, View b) {
          int order = compare(a, b);
          if (!order && !has('s')) order = a.compare(b);
          if (!order) return a.data() < b.data();
          return has('r') ? order > 0 : order < 0;
        };
        if (has('c')) {
          for (size_t i = 1; i < lines.size(); ++i)
            if (less(lines[i], lines[i - 1]))
              throw Failure{file + ":" + Decimal(i + 1) +
                            ": disorder: " + Text(lines[i])};
          continue;
        }
        std::ranges::sort(lines, less);
      }
      for (size_t i = 0; i < lines.size();) {
        action.Check();
        size_t j = i + 1;
        if (cmd == "uniq" || has('u'))
          while (j < lines.size() && !compare(lines[i], lines[j])) ++j;
        auto count = j - i;
        if (cmd == "sort" ||
            ((!has('u') || count == 1) && (!has('d') || count > 1))) {
          if (cmd == "uniq" && has('c')) {
            auto number = Decimal(count);
            if (number.size() < 4) put(Text(4 - number.size(), ' '));
            put(number);
            put(" ");
          }
          line(lines[i]);
        }
        i = j;
      }
    } else
      throw Failure{"unknown command", 127};
  }
  if (cmd == "wc" && opt.files.size() > 1) counts(totals, "total");
  if (cmd == "sort" && !opt.output.empty() && !result.code) {
    action.fs.Write(Resolve(state.cwd, opt.output), out, false);
    out.clear();
  }
  return result;
}
}  // namespace q4t::server::detail::shell
