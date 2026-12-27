#include "shell_workspace.h"

#include <algorithm>
#include <charconv>
#include <cctype>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <ctime>
#include <mutex>

namespace q4t::server::detail::shell {
namespace {
using namespace std::chrono_literals;
constexpr View kPrograms[] = {
    "basename", "cat",   "cut", "dirname", "echo", "false", "grep", "head",
    "ls",       "mkdir", "mv",  "printf",  "pwd",  "rm",    "sed",  "sleep",
    "sort",     "tail",  "tee", "tr",      "true", "uniq",  "wc"};
bool Contains(const auto& names, View key) {
  return std::ranges::find(names, key) != std::end(names);
}
Output Error(Text message, int code = 1) {
  return {"", std::move(message) + "\n", code};
}
Text Join(const Args& args, size_t start) {
  Text result;
  for (size_t i = start; i < args.size(); ++i) {
    if (i > start) Append(result, " ");
    Append(result, args[i]);
  }
  return result;
}
Text Escape(View text) {
  Text out;
  for (size_t i = 0; i < text.size(); ++i) {
    if (text[i] != '\\' || i + 1 == text.size()) {
      out += text[i];
      continue;
    }
    auto c = text[++i];
    constexpr View keys = "abefnrtv\\";
    auto pos = keys.find(c);
    if (pos != keys.npos)
      out += "\a\b\033\f\n\r\t\v\\"[pos];
    else if (c == 'c')
      break;
    else if (c == 'x' || (c >= '0' && c <= '7')) {
      size_t begin = c == 'x' ? i + 1 : i;
      size_t size =
          std::min(text.size() - begin, c == 'x' ? size_t{2} : size_t{3});
      unsigned value = 0;
      auto number = text.substr(begin, size);
      auto [end, ec] = std::from_chars(number.data(), number.data() + size,
                                       value, c == 'x' ? 16 : 8);
      if (ec != std::errc()) throw Failure{"invalid escape", 2};
      i = begin + (end - number.data()) - 1;
      out += static_cast<char>(value);
    } else {
      out += '\\';
      out += c;
    }
  }
  return out;
}
Text Quote(View s) {
  Text out;
  if (s.empty()) return "''";
  for (char c : s) {
    if (!std::isalnum(static_cast<unsigned char>(c)) &&
        View("_./:-").find(c) == View::npos)
      Append(out, "\\");
    Append(out, View(&c, 1));
  }
  return out;
}
int64_t Integer(View arg) {
  if (arg.empty()) return 0;
  int64_t number = 0;
  if (arg.starts_with('+')) arg.remove_prefix(1);
  auto [end, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), number);
  if (ec != std::errc() || end != arg.data() + arg.size())
    throw Failure{"integer expression expected", 2};
  return number;
}
double Real(View text) {
  double n = 0;
  auto [p, ec] = std::from_chars(text.data(), text.data() + text.size(), n);
  if (ec != std::errc() || p != text.data() + text.size() || !std::isfinite(n))
    throw Failure{"invalid number"};
  return n;
}
Text Print(Action& action, const Args& args) {
  if (args.size() < 2) throw Failure{"usage: printf format [arguments]", 2};
  size_t at = args[1] == "--" ? 2 : 1;
  if (at >= args.size()) return {};
  const auto format = Escape(args[at++]);
  Text out;
  while (true) {
    auto start = at;
    for (size_t i = 0; i < format.size(); ++i) {
      if (format[i] != '%') {
        Append(out, View(format).substr(i, 1));
        continue;
      }
      action.Check();
      if (++i < format.size() && format[i] == '%') {
        Append(out, "%");
        continue;
      }
      bool zero = false, left = false;
      if (i < format.size() && format[i] == '-') {
        left = true;
        ++i;
      }
      if (i < format.size() && format[i] == '0') {
        zero = true;
        ++i;
      }
      auto digits = [&]() {
        unsigned count = 0;
        while (i < format.size() && format[i] >= '0' && format[i] <= '9') {
          count = count * 10 + format[i++] - '0';
          Require(count <= 65536);
        }
        return count;
      };
      unsigned width = digits();
      int precision = -1;
      if (i < format.size() && format[i] == '.') {
        ++i;
        precision = digits();
      }
      if (i == format.size()) throw Failure{"invalid format", 2};
      const auto type = format[i];
      View arg = at < args.size() ? View(args[at++]) : View{};
      Text value;
      if (type == 's')
        value = arg.substr(
            0, precision < 0 ? arg.size() : static_cast<size_t>(precision));
      else if (type == 'b')
        value = Escape(arg);
      else if (type == 'q')
        value = Quote(arg);
      else if (type == 'c')
        value = arg.substr(0, 1);
      else if (type == 'd' || type == 'i')
        value = Decimal(Integer(arg));
      else if (type == 'o' || type == 'x' || type == 'X' || type == 'u') {
        char buf[64];
        auto end = std::to_chars(buf, buf + sizeof(buf),
                                 static_cast<uint64_t>(Integer(arg)),
                                 type == 'o'   ? 8
                                 : type == 'u' ? 10
                                               : 16)
                       .ptr;
        value.assign(buf, end);
        if (type == 'X')
          for (char& c : value)
            if (c >= 'a' && c <= 'f') c -= 'a' - 'A';
      } else if (type == 'f') {
        Require(precision <= 512);
        char buf[1024];
        int n = std::snprintf(buf, sizeof(buf), "%.*f",
                              precision < 0 ? 6 : precision,
                              arg.empty() ? 0. : Real(arg));
        Require(n >= 0 && n < static_cast<int>(sizeof(buf)));
        value.assign(buf, n);
      } else
        throw Failure{"invalid format", 2};
      if (width > value.size()) {
        if (left)
          value.append(width - value.size(), ' ');
        else
          value.insert(zero && value.starts_with('-') ? 1 : 0,
                       width - value.size(), zero ? '0' : ' ');
      }
      Append(out, value);
    }
    if (at >= args.size() || at == start) break;
  }
  return out;
}
bool Test(const Workspace& fs, View cwd, Args args) {
  if (args.front() == "[") {
    if (args.back() != "]") throw Failure{"missing ']'", 2};
    args.pop_back();
  }
  size_t i = 1;
  bool invert = false;
  while (i < args.size() && args[i] == "!") {
    ++i;
    invert = !invert;
  }
  auto evaluate = [&]() {
    if (i == args.size()) return false;
    auto& a = args[i];
    if (args.size() == i + 1) return !a.empty();
    auto& b = args[i + 1];
    if (args.size() == i + 2) {
      if (a == "-n") return !b.empty();
      if (a == "-z") return b.empty();
      if (b.empty()) return false;
      auto path = Resolve(cwd, b);
      auto* node = fs.Get(path);
      if (a == "-e" || a == "-r") return node != nullptr;
      if (a == "-d") return node && node->directory;
      if (a == "-f") return node && !node->directory;
      if (a == "-s") return node && !node->bytes.empty();
      if (a == "-w")
        return node &&
               (path.starts_with("/mnt/data/") || path.starts_with("/tmp/"));
      if (a == "-L" || a == "-h") return false;
    }
    if (args.size() == i + 3) {
      auto& c = args[i + 2];
      if (b == "=" || b == "==") return a == c;
      if (b == "!=") return a != c;
      if (b == "-eq") return Integer(a) == Integer(c);
      if (b == "-ne") return Integer(a) != Integer(c);
      if (b == "-lt") return Integer(a) < Integer(c);
      if (b == "-le") return Integer(a) <= Integer(c);
      if (b == "-gt") return Integer(a) > Integer(c);
      if (b == "-ge") return Integer(a) >= Integer(c);
    }
    throw Failure{"invalid expression", 2};
  };
  return evaluate() != invert;
}
Output Resource(Action& action, const Args& args) {
  View url, auth;
  auto bad = []() { return Error("Unsupported resource request", 2); };
  for (size_t i = 1; i < args.size(); ++i) {
    View arg = args[i];
    if (arg == "--silent" || arg == "--fail" || arg == "--show-error" ||
        (arg.size() > 1 && arg[0] == '-' &&
         arg.find_first_not_of("sfS", 1) == arg.npos))
      continue;
    if (arg == "-H" || arg == "--header") {
      constexpr View prefix = "authorization: bearer ";
      if (++i >= args.size() || !auth.empty()) return bad();
      View header = args[i];
      if (header.size() <= prefix.size()) return bad();
      for (size_t j = 0; j < prefix.size(); ++j)
        if (std::tolower(static_cast<unsigned char>(header[j])) != prefix[j])
          return bad();
      auth = header.substr(prefix.size());
      for (unsigned char c : auth)
        if (!(std::isalnum(c) || c == '_' || c == '-')) return bad();
    } else if (url.empty() && arg.starts_with("https://"))
      url = arg;
    else
      return bad();
  }
  if (url.empty()) return bad();
  return {action.Resource(url, auth), {}, 0};
}

void Sleep(Action& action, const Args& args) {
  if (args.size() < 2) throw Failure{"missing operand"};
  double seconds = 0;
  for (size_t i = 1; i < args.size(); ++i) {
    View s = args[i];
    double scale = 1;
    if (!s.empty() && View("smhd").find(s.back()) != s.npos) {
      scale = s.back() == 's'   ? 1
              : s.back() == 'm' ? 60
              : s.back() == 'h' ? 3600
                                : 86400;
      s.remove_suffix(1);
    }
    auto n = Real(s);
    if (n < 0) throw Failure{"invalid time interval"};
    seconds = std::min(11., seconds + n * scale);
  }
  auto due =
      std::min(action.deadline,
               Clock::now() + std::chrono::duration_cast<Clock::duration>(
                                  std::chrono::duration<double>(seconds)));
  // futex waits are allowed by the document sandbox. The parent retains its
  // own cancellation deadline even when the next statement has no output.
  std::condition_variable timer;
  std::mutex mu;
  std::unique_lock lock(mu);
  while (Clock::now() < due) timer.wait_until(lock, due);
  action.Check();
}
}  // namespace
bool Program(View key) { return Contains(kPrograms, key); }
Output Execute(Action& action, State& state, Args args, View input) {
  if (args.empty()) return {};
  auto& fs = action.fs;
  auto cmd = args[0];
  Output result;
  auto& out = result.out;
  auto path = [&](View s) { return Resolve(state.cwd, s); };
  try {
    if (args.size() == 2 && args[1] == "--help") {
      auto body = ProgramHelp(cmd);
      if (!body.empty()) return {Text(body), {}};
    }
    if (cmd == "true" || cmd == ":") return {};
    if (cmd == "false") return {{}, {}, 1};
    if (cmd == "test" || cmd == "[")
      return {{}, {}, !Test(fs, state.cwd, std::move(args))};
    if (cmd == "printf") {
      if (args.size() >= 4 && args[1] == "-v") {
        auto name = args[2];
        args.erase(args.begin() + 1, args.begin() + 3);
        state.Set(name, Print(action, args));
      } else
        out = Print(action, args);
    } else if (cmd == "echo") {
      bool newline = true, escape = false;
      size_t i = 1;
      for (; i < args.size(); ++i) {
        View flags = args[i];
        if (flags.size() < 2 || flags[0] != '-' ||
            flags.find_first_not_of("neE", 1) != flags.npos)
          break;
        for (char c : flags.substr(1))
          if (c == 'n')
            newline = false;
          else
            escape = c == 'e';
      }
      out = Join(args, i);
      if (escape) out = Escape(out);
      if (newline) Append(out, "\n");
    } else if (cmd == "pwd")
      out = state.cwd + "\n";
    else if (cmd == "cd") {
      auto dir = args.size() == 1 ? state.vars["HOME"] : args[1];
      auto dest = path(dir == "-" ? state.vars["OLDPWD"] : dir);
      if (!fs.Directory(dest))
        return Error("bash: cd: " + dir +
                     (fs.Get(dest) ? ": Not a directory"
                                   : ": No such file or directory"));
      state.vars["OLDPWD"] = state.cwd;
      state.cwd = dest;
      state.vars["PWD"] = dest;
      if (dir == "-") out = dest + "\n";
    } else if (cmd == "sleep")
      Sleep(action, args);
    else if (cmd == "basename" || cmd == "dirname") {
      size_t i = 1;
      bool multiple = false;
      Text suffix;
      if (cmd == "basename") {
        for (; i < args.size(); ++i) {
          auto& flag = args[i];
          if (flag == "--multiple" || flag == "-a")
            multiple = true;
          else if (flag.starts_with("--suffix=")) {
            multiple = true;
            suffix = flag.substr(9);
          } else if (flag == "-s" && i + 1 < args.size()) {
            multiple = true;
            suffix = args[++i];
          } else
            break;
        }
      }
      if (i < args.size() && args[i] == "--") ++i;
      if (args.size() <= i) throw Failure{"missing operand"};
      if (cmd == "basename" && !multiple && i + 1 < args.size())
        suffix = args[i + 1];
      for (; i < args.size(); ++i) {
        auto name = args[i];
        while (name.size() > 1 && name.back() == '/') name.pop_back();
        auto str = cmd == "basename" ? Name(name) : Parent(name);
        if (cmd == "basename" && str != suffix && str.ends_with(suffix))
          str.resize(str.size() - suffix.size());
        Append(out, str);
        Append(out, "\n");
        if (cmd == "basename" && !multiple) break;
      }
    } else if (cmd == "curl" && action.resources)
      return Resource(action, args);
    else if (cmd == "mkdir" || cmd == "rm" || cmd == "mv" || cmd == "ls" ||
             cmd == "tee") {
      Text flags;
      size_t i = 1;
      for (; i < args.size() && args[i].size() > 1 && args[i].front() == '-';
           ++i) {
        if (args[i] == "--") {
          ++i;
          break;
        }
        const auto& arg = args[i];
        if (cmd == "mkdir" && arg == "--parents")
          flags += "p";
        else if ((cmd == "rm" || cmd == "ls") && arg == "--recursive")
          flags += "R";
        else if ((cmd == "rm" || cmd == "mv") && arg == "--force")
          flags += "f";
        else if (cmd == "mv" && arg == "--no-clobber")
          flags += "n";
        else if (cmd == "tee" && arg == "--append")
          flags += "a";
        else if (cmd == "ls" && arg == "--all")
          flags += "a";
        else if (cmd == "ls" && arg == "--almost-all")
          flags += 'A';
        else if (cmd == "ls" && arg == "--classify")
          flags += 'F';
        else if (cmd == "ls" && arg == "--directory")
          flags += 'd';
        else if (cmd == "ls" && arg == "--reverse")
          flags += 'r';
        else if (cmd == "ls" && arg == "--human-readable")
          flags += 'h';
        else if (cmd == "mv" && arg == "--verbose")
          flags += 'v';
        else if (arg.starts_with("--"))
          return Error(cmd + ": unrecognized option '" + arg + "'");
        else {
          const View valid = cmd == "mkdir" ? "p"
                             : cmd == "rm"  ? "frR"
                             : cmd == "mv"  ? "fnv"
                             : cmd == "tee" ? "a"
                                            : "1aAlrpdFRhSt";
          for (char ch : View(arg).substr(1)) {
            if (!valid.contains(ch))
              return Error(cmd + ": invalid option -- '" + ch + "'");
            flags += ch;
          }
        }
      }
      auto has = [&](char c) { return flags.contains(c); };
      auto long_form = [&](const Text& path, bool synthetic = false) {
        if (!has('l')) return;
        const auto* item = fs.Get(path);
        Require(item != nullptr);
        auto date = synthetic ? std::time_t{0} : std::time(nullptr);
        std::tm utc{};
        Require(gmtime_r(&date, &utc) != nullptr);
        Text label = Decimal(item->bytes.size());
        if (has('h') && item->bytes.size() >= 1024) {
          size_t unit = item->bytes.size() >= (1u << 20) ? (1u << 20) : 1024;
          auto tenths = (item->bytes.size() * 10 + unit / 2) / unit;
          label = Decimal(tenths / 10) + "." + Decimal(tenths % 10) +
                  (unit == 1024 ? "K" : "M");
        }
        char buffer[96];
        int size = std::snprintf(
            buffer, sizeof(buffer), "%s 1 user user %5s %.3s %2d %02d:%02d ",
            item->directory ? "drwxr-xr-x" : "-rw-r--r--", label.c_str(),
            "JanFebMarAprMayJunJulAugSepOctNovDec" + 3 * utc.tm_mon,
            utc.tm_mday, utc.tm_hour, utc.tm_min);
        Require(size > 0 && size < static_cast<int>(sizeof(buffer)));
        Append(out, View(buffer, size));
      };
      if (cmd == "ls" && i == args.size()) args.emplace_back(".");
      if (cmd == "tee")
        Append(out, input);
      else if (i == args.size()) {
        if (cmd == "rm" && has('f')) return {};
        throw Failure{"missing operand"};
      }
      if (cmd == "mv" && i + 1 >= args.size())
        throw Failure{"missing destination"};
      auto count = args.size() - i;
      if (cmd == "mv" && count > 2 && !fs.Directory(path(args.back())))
        throw Failure{"target is not a directory"};
      for (; i < args.size() - (cmd == "mv"); ++i) {
        action.Check();
        auto& arg = args[i];
        Text prefix = cmd + ": ";
        try {
          auto p = path(arg);
          if (cmd == "mkdir") {
            prefix += "cannot create directory '" + arg + "': ";
            fs.MakeDirectory(p, has('p'));
          } else if (cmd == "rm") {
            prefix += "cannot remove '" + arg + "': ";
            fs.Remove(p, has('r') || has('R'), has('f'));
          } else if (cmd == "mv") {
            prefix += "cannot stat '" + arg + "': ";
            auto target = path(args.back());
            auto dest =
                fs.Directory(target) ? Resolve(target, Name(p)) : target;
            if (has('n') && fs.Get(dest)) continue;
            fs.Move(p, target);
            if (has('v'))
              Append(out, "renamed '" + arg + "' -> '" + args.back() + "'\n");
          } else if (cmd == "tee") {
            prefix += arg + ": ";
            fs.Write(p, input, has('a'));
          } else {
            prefix += arg + ": ";
            if (!fs.Get(p)) throw Failure{"No such file or directory"};
            if (!fs.Directory(p) || has('d')) {
              long_form(p);
              Append(out, arg + "\n");
              continue;
            }
            Args stack{arg};
            while (!stack.empty()) {
              auto name = std::move(stack.back());
              stack.pop_back();
              auto dir = path(name);
              if (count > 1 || has('R'))
                Append(out, (out.empty() ? "" : "\n") + name + ":\n");
              auto list = fs.List(dir);
              if (has('S') || has('t')) {
                auto key = [&](const Text& child) {
                  auto* node = fs.Get(Resolve(dir, child));
                  Require(node != nullptr);
                  return has('S') ? node->bytes.size() : node->order;
                };
                std::ranges::sort(list, [&](const Text& a, const Text& b) {
                  auto x = key(a), y = key(b);
                  return x == y ? a < b : x > y;
                });
              }
              if (has('a')) list.insert(list.begin(), {".", ".."});
              if (!has('A') && !has('a'))
                std::erase_if(list, [](const auto& entry) {
                  return entry.starts_with('.');
                });
              if (has('l')) Append(out, "total " + Decimal(list.size()) + "\n");
              if (has('r')) std::ranges::reverse(list);
              for (auto& entry : list) {
                action.Check();
                if (entry.starts_with('.') && !has('a') && !has('A')) continue;
                long_form(Resolve(dir, entry), entry == "." || entry == "..");
                Append(out, entry);
                if ((has('p') || has('F')) && fs.Directory(Resolve(dir, entry)))
                  Append(out, "/");
                Append(out, "\n");
              }
              if (has('R')) {
                for (auto it = list.rbegin(); it != list.rend(); ++it) {
                  if (*it == "." || *it == ".." ||
                      !fs.Directory(Resolve(dir, *it)))
                    continue;
                  auto next = name + (name.ends_with('/') ? "" : "/") + *it;
                  Require(next.size() <= 65536 && stack.size() < kEntries);
                  stack.push_back(std::move(next));
                }
              }
            }
          }
        } catch (const Failure& e) {
          result.code = e.code;
          auto reason = e.reason;
          if (reason == "Read-only file system") {
            auto target = path(arg);
            reason = "EROFS: read-only shell path: " +
                     (target.starts_with("/mnt/") ? target : "<path>");
          }
          Append(result.err, prefix + reason + "\n");
        }
      }
    } else if (Contains(kPrograms, cmd))
      return Filter(action, state, args, input);
    else
      return Utility(action, state, args);
    return result;
  } catch (const Failure& e) {
    return Error(cmd + ": " + e.reason, e.code);
  }
}
}  // namespace q4t::server::detail::shell
