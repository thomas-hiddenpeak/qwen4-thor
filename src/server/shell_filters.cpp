#include "shell_workspace.h"

#include <regex.h>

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
using Lines = std::vector<View>;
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
std::string Lower(View s) {
  std::string result(s);
  for (char& c : result) c = std::tolower(static_cast<unsigned char>(c));
  return result;
}
std::string ExpandSet(View chars) {
  std::string result;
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
std::string Translate(View src, View flags, View from, View to) {
  auto a = ExpandSet(from), b = ExpandSet(to);
  bool del = flags.contains('d'), squeeze = flags.contains('s');
  Usage(!a.empty() && (del || squeeze || !b.empty()));
  std::array<int, 256> table;
  table.fill(-1);
  for (size_t j = 0; j < a.size(); ++j)
    table[static_cast<unsigned char>(a[j])] = static_cast<int>(j);
  std::string out;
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

class Pattern {
 public:
  Pattern(const Pattern&) = delete;
  Pattern& operator=(const Pattern&) = delete;
  Pattern(View pattern, bool fold, bool extended) {
    Usage(pattern.size() <= 4096 && !pattern.contains('\0'));
    for (size_t i = 1; i < pattern.size(); ++i)
      Usage(
          !(pattern[i - 1] == '\\' && pattern[i] >= '1' && pattern[i] <= '9'));
    Usage(!regcomp(&regex_, std::string(pattern).c_str(),
                   (extended ? REG_EXTENDED : 0) | (fold ? REG_ICASE : 0)));
  }
  ~Pattern() { regfree(&regex_); }
  bool Search(View line, size_t start = 0) {
    match_[0].rm_so = start;
    match_[0].rm_eo = line.size();
    int r = regexec(&regex_, line.empty() ? "" : line.data(), match_.size(),
                    match_.data(), REG_STARTEND | (start ? REG_NOTBOL : 0));
    Usage(!r || r == REG_NOMATCH);
    return !r;
  }
  size_t Start() const { return match_[0].rm_so; }
  size_t End() const { return match_[0].rm_eo; }
  View Group(View line, size_t i = 0) const {
    const auto& match = match_.at(i);
    return match.rm_so < 0
               ? View{}
               : line.substr(match.rm_so, match.rm_eo - match.rm_so);
  }

 private:
  regex_t regex_{};
  std::array<regmatch_t, 10> match_{};
};
// Compile all expressions before editing a file. They share one pattern
// space per line, so addresses and captures see earlier substitutions.
struct SedExpression {
  size_t lo = 1, hi;
  char op;
  bool global = false, print = false;
  std::string replace;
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
      if (script.starts_with(',')) {
        script.remove_prefix(1);
        hi = address();
      }
    }
    auto section = [&](char delimiter) {
      std::string result;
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
    std::string address_pattern;
    if (script.starts_with('/')) {
      script.remove_prefix(1);
      address_pattern = section('/');
    }
    std::string find;
    Usage(!script.empty());
    op = script[0];
    script.remove_prefix(1);
    if (op == 's') {
      Usage(!script.empty());
      char delim = script[0];
      script.remove_prefix(1);
      find = section(delim);
      replace = section(delim);
      Usage(script.find_first_not_of("gpIi") == script.npos);
    } else
      Usage((op == 'p' || op == 'd' || op == 'q') && script.empty());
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
  bool Apply(Action& action, size_t number, View& line, std::string& storage) {
    action.Check();
    if (number < lo || number > hi || (address_re && !address_re->Search(line)))
      return false;
    if (op != 's') return true;
    Pattern& pattern = *search;
    std::string changed;
    bool substituted = false;
    size_t pos = 0;
    while (pattern.Search(line, pos)) {
      action.Check();
      substituted = true;
      Append(changed, line.substr(pos, pattern.Start() - pos));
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
      pos = pattern.End();
      if (!global || pos == line.size()) break;
      if (pos == pattern.Start()) Append(changed, line.substr(pos++, 1));
    }
    if (substituted) {
      Append(changed, line.substr(pos));
      storage = std::move(changed);
      line = storage;
    }
    return substituted;
  }
};
void Sed(Action& action, std::string& out, const Lines& lines,
         const Lines& scripts, View options, bool final_newline) {
  std::deque<SedExpression> expressions;
  for (auto script : scripts) {
    action.Check();
    expressions.emplace_back(script, options, lines.size());
  }
  for (size_t i = 0; i < lines.size(); ++i) {
    View line = lines[i];
    std::string storage;
    auto write = [&] {
      Append(out, line);
      if (i + 1 < lines.size() || final_newline) Append(out, "\n");
    };
    bool deleted = false, quit = false;
    for (auto& expr : expressions) {
      if (!expr.Apply(action, i + 1, line, storage)) continue;
      if (expr.op == 'p' || expr.print) write();
      if (expr.op == 'd') {
        deleted = true;
        break;
      }
      if (expr.op == 'q') {
        quit = true;
        break;
      }
    }
    if (!deleted && !options.contains('n')) write();
    if (quit) break;
  }
}
struct Options {
  std::string flags, fields;
  Lines patterns;
  char delimiter = '\t';
  int count = 10;
  int sort_key = 0;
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
      if (cmd == "grep" && arg == "--word-regexp")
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
      else if (cmd == "grep" && arg == "--extended-regexp")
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
        throw Failure{"unrecognized option '" + std::string(arg) + "'"};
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
      View valid = cmd == "cat"    ? "nbE"
                   : cmd == "grep" ? "iEvFqnlwchoxe"
                   : cmd == "uniq" ? "cdiu"
                   : cmd == "sort" ? "nrfukt"
                   : cmd == "tr"   ? "cds"
                   : cmd == "wc"   ? "mclw"
                   : cmd == "cut"  ? "dfbcs"
                   : cmd == "sed"  ? "nreEi"
                                   : "cn";
      if (!valid.contains(c))
        throw Failure{std::string("invalid option -- '") + c + "'"};
      opts.flags += c;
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
          opts.sort_key = Parse(part);
          Usage(opts.sort_key > 0);
          auto flags = arg.substr(part.size());
          Usage(flags.find_first_not_of("fnr") == View::npos);
          opts.flags += flags;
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
  if ((cmd == "sed" || cmd == "grep") && opts.patterns.empty()) {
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
  if (cmd == "grep") result.code = 1;
  for (auto& file : opt.files) {
    action.Check();
    std::string owned;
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
      Args fields;
      if (has('l') || opt.flags.empty())
        fields.push_back(std::to_string(newlines));
      if (has('w') || opt.flags.empty())
        fields.push_back(std::to_string(words));
      if (has('c') || has('m') || opt.flags.empty())
        fields.push_back(std::to_string(has('m') ? characters : bytes.size()));
      size_t width = 0;
      for (auto& n : fields) width = std::max(width, n.size());
      for (auto& n : fields) {
        if (&n != &fields.front()) put(" ");
        put(std::string(width - n.size(), ' '));
        put(n);
      }
      if (file != "-") {
        put(" ");
        put(file);
      }
      put("\n");
      continue;
    }
    if (cmd == "head" || cmd == "tail") {
      bool head = cmd == "head";
      bool from_start = head ? opt.count >= 0 : opt.positive;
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
      for (auto x : lines) {
        if (has('n') || (has('b') && !x.empty())) {
          auto n = std::to_string(++index);
          if (n.size() < 6) put(std::string(6 - n.size(), ' '));
          put(n);
          put("\t");
        }
        put(x);
        if (has('E')) put("$");
        if (x.data() + x.size() != bytes.data() + bytes.size()) put("\n");
      }
    } else if (cmd == "sed") {
      std::string edited;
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
      std::string pattern;
      for (size_t p = 0; p < opt.patterns.size(); ++p) {
        if (p) pattern += '|';
        size_t begin = pattern.size();
        Usage(opt.patterns[p].size() <= 4096);
        for (char c : opt.patterns[p]) {
          if (has('F') && View("[]()|^$.*+?{}\\").contains(c)) pattern += '\\';
          pattern += c;
        }
        Usage(pattern.size() <= 4096);
        // Two malformed patterns must not form one valid expression.
        if (opt.patterns.size() > 1 && !has('F')) {
          action.Check();
          Pattern check(View(pattern).substr(begin), has('i'), true);
        }
      }
      if (has('w')) pattern = "\\<(" + pattern + ")\\>";
      if (has('x')) pattern = "^(" + pattern + ")$";
      Pattern re(pattern, has('i'), true);
      size_t matches = 0;
      for (size_t i = 0; i < lines.size(); ++i) {
        action.Check();
        auto x = lines[i];
        if (re.Search(x) == has('v')) continue;
        if (result.code != 2) result.code = 0;
        ++matches;
        if (has('q')) return result;
        if (has('l')) {
          line(file);
          break;
        }
        if (has('c')) continue;
        auto prefix = [&]() {
          if (opt.files.size() > 1 && !has('h')) {
            put(file);
            put(":");
          }
          if (has('n')) {
            put(std::to_string(i + 1));
            put(":");
          }
        };
        if (has('o') && !has('v')) {
          do {
            if (re.End() == re.Start()) break;
            action.Check();
            prefix();
            line(re.Group(x));
          } while (re.End() < x.size() && re.Search(x, re.End()));
        } else {
          prefix();
          line(x);
        }
      }
      if (has('c') && !has('q')) line(std::to_string(matches));
    } else if (cmd == "cut") {
      Usage(!opt.fields.empty());
      std::vector<std::pair<size_t, size_t>> ranges;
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
      auto field = [&](View value) {
        if (!opt.sort_key) return value;
        for (int k = 1; k < opt.sort_key; ++k) {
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
        return value;
      };
      auto compare = [&](View x, View y) {
        x = field(x);
        y = field(y);
        if (has('n')) {
          auto num = [](View item) {
            while (item.starts_with(' ') || item.starts_with('\t'))
              item.remove_prefix(1);
            double value = 0;
            if (!item.empty())
              std::from_chars(item.data(), item.data() + item.size(), value);
            return std::isfinite(value) ? value : 0.;
          };
          double a = num(x), b = num(y);
          if (a != b) return a < b ? -1 : 1;
        }
        return has('i') || has('f') ? Lower(x).compare(Lower(y)) : x.compare(y);
      };
      if (cmd == "sort")
        std::ranges::stable_sort(lines, [&](View a, View b) {
          return has('r') ? compare(a, b) > 0 : compare(a, b) < 0;
        });
      for (size_t i = 0; i < lines.size();) {
        action.Check();
        size_t j = i + 1;
        if (cmd == "uniq" || has('u'))
          while (j < lines.size() && !compare(lines[i], lines[j])) ++j;
        auto count = j - i;
        if (cmd == "sort" ||
            ((!has('u') || count == 1) && (!has('d') || count > 1))) {
          if (cmd == "uniq" && has('c')) {
            auto number = std::to_string(count);
            if (number.size() < 4) put(std::string(4 - number.size(), ' '));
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
  return result;
}
}  // namespace q4t::server::detail::shell
