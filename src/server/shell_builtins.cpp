#include "shell_workspace.h"

#include <algorithm>
#include <charconv>

namespace q4t::server::detail::shell {
namespace {
#include "contracts/shell_help.inc"
// Names visible to completion and type queries include compatibility names.
// Discovery never confers permission to invoke an operating system command.
constexpr View kNames[] = {
    ".",         ":",        "[",        "alias",   "bg",      "bind",
    "break",     "builtin",  "caller",   "cd",      "command", "compgen",
    "complete",  "compopt",  "continue", "declare", "dirs",    "disown",
    "echo",      "enable",   "eval",     "exec",    "exit",    "export",
    "false",     "fc",       "fg",       "getopts", "hash",    "help",
    "history",   "jobs",     "kill",     "let",     "local",   "logout",
    "mapfile",   "popd",     "printf",   "pushd",   "pwd",     "read",
    "readarray", "readonly", "return",   "set",     "shift",   "shopt",
    "source",    "suspend",  "test",     "times",   "trap",    "true",
    "type",      "typeset",  "ulimit",   "umask",   "unalias", "unset",
    "wait"};
constexpr View kKeywords[] = {"!",    "[[",       "]]",    "case", "do",
                              "done", "elif",     "else",  "esac", "fi",
                              "for",  "function", "if",    "in",   "then",
                              "time", "until",    "while", "{",    "}"};
constexpr View kOptions[] = {"allexport",
                             "braceexpand",
                             "emacs",
                             "errexit",
                             "errtrace",
                             "functrace",
                             "hashall",
                             "histexpand",
                             "history",
                             "ignoreeof",
                             "interactive-comments",
                             "keyword",
                             "monitor",
                             "noclobber",
                             "noexec",
                             "noglob",
                             "nolog",
                             "notify",
                             "nounset",
                             "onecmd",
                             "physical",
                             "pipefail",
                             "posix",
                             "privileged",
                             "verbose",
                             "vi",
                             "xtrace"};
Output Error(Text message) { return {"", "bash: " + message + "\n", 1}; }
template <class R>
bool Contains(const R& list, View key) {
  return std::ranges::find(list, key) != std::end(list);
}

Output Dirs(Action& action, State& state, const Args& args) {
  const auto& cmd = args[0];
  bool one = false, verbose = false, full = false, stay = false;
  Text target;
  for (size_t i = 1; i < args.size(); ++i) {
    auto& arg = args[i];
    if (arg == "-p")
      one = true;
    else if (arg == "-v")
      verbose = true;
    else if (arg == "-l")
      full = true;
    else if (arg == "-n")
      stay = true;
    else if (arg == "-c" && cmd == "dirs") {
      state.dirs.clear();
      return {};
    } else
      target = arg;
  }
  auto& stack = state.dirs;
  if (cmd != "dirs") {
    Text dest;
    if (cmd == "pushd" && !target.empty()) {
      dest = Resolve(state.cwd, target);
      if (!action.fs.Directory(dest))
        return Error("pushd: " + target + ": No such file or directory");
      Require(stack.size() < kEntries);
      stack.push_back(stay ? dest : state.cwd);
    } else {
      if (stack.empty())
        return Error(cmd == "pushd" ? "pushd: no other directory"
                                    : "popd: directory stack empty");
      dest = stack.back();
      if (!action.fs.Directory(dest))
        return Error(cmd + ": " + dest + ": No such file or directory");
      if (cmd == "pushd")
        stack.back() = state.cwd;
      else
        stack.pop_back();
    }
    if (!stay) {
      state.vars["OLDPWD"] = state.cwd;
      state.cwd = dest;
      state.vars["PWD"] = dest;
    }
  }
  Text text;
  for (size_t i = 0; i <= stack.size(); ++i) {
    Text item = i ? stack[stack.size() - i] : state.cwd;
    auto& home = state.vars["HOME"];
    if (!full && !home.empty() &&
        (item == home || item.starts_with(home + "/")))
      item.replace(0, home.size(), "~");
    if (i) Append(text, one || verbose ? "\n" : " ");
    if (verbose) Append(text, (i < 10 ? " " : "") + Decimal(i) + "  ");
    Append(text, item);
  }
  Append(text, "\n");
  return {std::move(text), {}};
}
Output Completion(Action& action, State& state, const Args& args) {
  if (args[0] == "compopt")
    return {"", "compopt: not currently executing completion function\n", 1};
  bool list = false, remove = false;
  Text kind, words, prefix;
  for (size_t i = 1; i < args.size(); ++i) {
    auto& arg = args[i];
    if (arg == "-p")
      list = true;
    else if (arg == "-r")
      remove = true;
    else if (arg == "-f")
      kind = "file";
    else if (arg == "-d")
      kind = "directory";
    else if ((arg == "-W" || arg == "-A") && i + 1 < args.size()) {
      if (arg == "-W")
        words = args[++i];
      else
        kind = args[++i];
    } else if (!arg.starts_with('-'))
      prefix = arg;
  }
  Output output;
  if (args[0] == "complete") {
    if (remove) {
      if (prefix.empty())
        state.completions.clear();
      else
        state.completions.erase(prefix);
    } else if (list || args.size() == 1) {
      for (auto& [name, line] : state.completions)
        if (prefix.empty() || name == prefix) Append(output.out, line);
    } else if (!prefix.empty())
      state.completions[prefix] =
          "complete " + (words.empty() ? "-A " + kind : "-W '" + words + "'") +
          " " + prefix + "\n";
    return output;
  }
  Args names;
  if (!words.empty()) {
    View pending = words;
    while (!pending.empty()) {
      auto n = pending.find_first_of(" \t\n");
      if (n) names.emplace_back(pending.substr(0, n));
      if (n == View::npos) break;
      pending.remove_prefix(n + 1);
    }
  } else if (kind == "file" || kind == "directory") {
    for (auto& path : action.fs.List(state.cwd))
      if (kind == "file" || action.fs.Directory(Resolve(state.cwd, path)))
        names.push_back(path);
  } else if (kind == "variable" || kind == "export") {
    for (auto& [name, unused] : state.vars)
      if (kind == "variable" || state.exported.contains(name))
        names.push_back(name);
  } else {
    if (kind == "builtin" || kind == "command")
      for (auto name : kNames) names.emplace_back(name);
    if (kind == "keyword" || kind == "command")
      for (auto name : kKeywords) names.emplace_back(name);
    std::ranges::sort(names);
  }
  for (auto& name : names)
    if (name.starts_with(prefix)) Append(output.out, name + "\n");
  if (output.out.empty() && kind != "directory" && kind != "file")
    output.code = 1;
  return output;
}
}  // namespace

void State::Initialize() {
  // Preserve the virtual environment of the pinned worker. Never import the
  // host environment or use its PATH, files, process table, or user identity.
  vars["HOME"] = vars["PWD"] = vars["OLDPWD"] = cwd;
  vars["PATH"] = "/usr/bin:/bin";
  vars["IFS"] = " \t\n";
  vars["OPTIND"] = "1";
  vars["BASHOPTS"] = "globskipdots";
  vars["SHELLOPTS"] = "braceexpand:hashall:interactive-comments";
  vars["HOSTNAME"] = "localhost";
  vars["HOSTTYPE"] = "x86_64";
  vars["OSTYPE"] = "linux-gnu";
  vars["MACHTYPE"] = "x86_64-pc-linux-gnu";
  readonly = {"BASHOPTS", "SHELLOPTS"};
  shopt.insert("globskipdots");
}
void State::Writable(const Text& key) const {
  if (readonly.contains(key))
    throw Failure{"bash: " + key + ": readonly variable"};
}
void State::Set(const Text& key, Text value) {
  Writable(key);
  Require(value.size() <= kOutput);
  if (auto it = arrays.find(key); it != arrays.end()) {
    Require(it->second.contains(0) || it->second.size() < kEntries);
    it->second[0] = value;
  }
  vars[key] = std::move(value);
}
void State::SetArray(const Text& key, Args values, bool append) {
  Writable(key);
  if (append && !arrays.contains(key) && vars.contains(key))
    arrays[key][0] = vars.at(key);
  auto& indexed = arrays[key];
  if (!append) indexed.clear();
  size_t next = indexed.empty() ? 0 : indexed.rbegin()->first + 1;
  Require(next <= kEntries && values.size() <= kEntries - next);
  for (auto& value : values) indexed.emplace(next++, std::move(value));
  if (indexed.contains(0))
    vars[key] = indexed.at(0);
  else
    vars.erase(key);
}
void State::SetElement(const Text& key, size_t pos, Text value, bool append) {
  Writable(key);
  Require(pos < kEntries);
  if (!arrays.contains(key) && vars.contains(key))
    arrays[key][0] = vars.at(key);
  auto& element = arrays[key][pos];
  if (append)
    Append(element, value);
  else
    element = std::move(value);
  if (!pos) vars[key] = element;
}
void State::RemoveElement(const Text& key, size_t pos) {
  Writable(key);
  if (auto it = arrays.find(key); it != arrays.end()) it->second.erase(pos);
  if (!pos) vars.erase(key);
}

View ProgramHelp(View key) {
  for (auto [name, topic] : kProgramHelp)
    if (name == key) return topic;
  return {};
}
bool Builtin(View key) {
  return key != "bind" && key != "logout" && Contains(kNames, key);
}
Output ReadValues(State& state, const Args& args, View input, size_t* consumed,
                  View separators) {
  bool array = args[0] != "read", trim = false, raw = false;
  size_t i = 1, limit = 0, skip = 0;
  char delimiter = '\n';
  auto number = [](const Text& arg) {
    size_t n = 0;
    auto [ptr, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), n);
    if (ec != std::errc() || ptr != arg.data() + arg.size())
      throw Failure{"bash: invalid count"};
    return n;
  };
  for (; i < args.size() && args[i].starts_with("-"); ++i) {
    if (args[i] == "--") {
      ++i;
      break;
    }
    for (char opt : View(args[i]).substr(1)) {
      if (opt == 't' && array)
        trim = true;
      else if (opt == 'a' && !array)
        array = true;
      else if (opt == 'r')
        raw = true;
      else if (opt == 'd' && i + 1 < args.size()) {
        auto& d = args[++i];
        delimiter = d.empty() ? 0 : d[0];
      } else if (opt == 'n' && i + 1 < args.size())
        limit = number(args[++i]);
      else if (opt == 's' && array && i + 1 < args.size())
        skip = number(args[++i]);
      else
        return Error(args[0] + ": invalid option");
    }
  }
  input.remove_prefix(std::min(*consumed, input.size()));
  bool eof = false;
  auto take = [&](bool strip) {
    auto pos = input.find(delimiter);
    eof = pos == View::npos;
    size_t n = eof ? input.size() : pos + 1;
    if (!array && limit && n > limit) {
      n = limit;
      eof = false;
    }
    auto value = input.substr(0, n);
    *consumed += n;
    input.remove_prefix(n);
    if (strip && value.ends_with(delimiter)) value.remove_suffix(1);
    return value;
  };
  if (args[0] != "read") {
    auto key = i < args.size() ? args[i] : Text("MAPFILE");
    Args rows;
    while (!input.empty() && (!limit || rows.size() < limit)) {
      auto row = take(trim);
      if (skip) {
        --skip;
        continue;
      }
      Require(rows.size() < kEntries && row.size() <= kOutput);
      rows.emplace_back(row);
    }
    state.SetArray(key, std::move(rows));
    return {};
  }
  auto line = take(true);
  Require(line.size() <= kOutput);
  Text decoded;
  if (!raw && line.contains('\\')) {
    for (size_t j = 0; j < line.size(); ++j) {
      if (line[j] == '\\' && j + 1 < line.size()) ++j;
      decoded += line[j];
    }
    line = decoded;
  }
  if (i == args.size())
    state.Set("REPLY", Text(line));
  else {
    Args parts;
    auto whitespace = [&](char ch) {
      return View(" \t\n").contains(ch) && separators.contains(ch);
    };
    while (!line.empty() && whitespace(line.back())) line.remove_suffix(1);
    while (!line.empty()) {
      while (!line.empty() && whitespace(line.front())) line.remove_prefix(1);
      if (line.empty()) break;
      auto end = (!array && parts.size() + 1 == args.size() - i)
                     ? View::npos
                     : line.find_first_of(separators);
      Require(parts.size() < kEntries);
      parts.emplace_back(line.substr(0, end));
      if (end == View::npos) break;
      line.remove_prefix(end + 1);
    }
    if (array)
      state.SetArray(args[i], std::move(parts));
    else
      for (size_t k = 0; i + k < args.size(); ++k)
        state.Set(args[i + k], k < parts.size() ? parts[k] : Text{});
  }
  return {{}, {}, eof ? 1 : 0};
}

Output Parameters(State& state, const Args& args) {
  auto number = [](View word) -> size_t {
    size_t n = 0;
    auto [p, e] = std::from_chars(word.data(), word.data() + word.size(), n);
    if (e != std::errc() || p != word.data() + word.size())
      throw Failure{"bash: numeric argument required"};
    return n;
  };
  if (args[0] == "shift") {
    auto n = args.size() > 1 ? number(args[1]) : 1;
    if (n > state.positional.size()) return {{}, {}, 1};
    state.positional.erase(state.positional.begin(),
                           state.positional.begin() + n);
    return {};
  }
  if (args.size() < 3)
    return Error("getopts: usage: getopts optstring name [arg ...]");
  size_t index = number(state.vars["OPTIND"]);
  Args operands =
      args.size() == 3 ? state.positional : Args(args.begin() + 3, args.end());
  state.vars.erase("OPTARG");
  if (!index || index > operands.size() ||
      !operands[index - 1].starts_with('-') || operands[index - 1].size() < 2 ||
      operands[index - 1] == "--")
    return {{}, {}, 1};
  auto& arg = operands[index - 1];
  char opt = arg[1];
  size_t pos = args[1].find(opt);
  if (pos == Text::npos)
    opt = '?';
  else if (pos + 1 < args[1].size() && args[1][pos + 1] == ':') {
    if (arg.size() > 2)
      state.Set("OPTARG", arg.substr(2));
    else if (index < operands.size())
      state.Set("OPTARG", operands[index++]);
    else
      opt = args[1].starts_with(':') ? ':' : '?';
  }
  state.Set("OPTIND", Decimal(index + 1));
  state.Set(args[2], Text(1, opt));
  return {};
}
Output Utility(Action& action, State& state, const Args& args) {
  auto& cmd = args[0];
  Output result;
  auto& out = result.out;
  if (cmd == "type" || cmd == "command") {
    bool terse = false, path = false, all = false, force = false;
    size_t i = 1;
    for (; i < args.size() && args[i].starts_with('-'); ++i) {
      if (args[i] == "--") {
        ++i;
        break;
      }
      auto& flags = args[i];
      terse |= flags.contains('t');
      all |= flags.contains('a');
      force |= flags.contains('P');
      path |= flags.contains('p') || force;
    }
    bool lookup = cmd == "command" && Contains(args, "-v");
    for (; i < args.size(); ++i) {
      auto& name = args[i];
      bool builtin = Builtin(name), keyword = Contains(kKeywords, name);
      bool file = Program(name) || (name == "curl" && action.resources);
      if (!force && (builtin || keyword)) {
        Text kind = keyword ? "keyword" : "builtin";
        if (lookup)
          Append(out, name + "\n");
        else if (terse)
          Append(out, kind + "\n");
        else if (!path)
          Append(out, name + " is a shell " + kind + "\n");
        if (!all) continue;
      }
      if (file) {
        for (auto dir : {"/usr/bin/", "/bin/"}) {
          if (terse)
            Append(out, "file\n");
          else {
            if (!path && !lookup) Append(out, name + " is ");
            Append(out, dir + name + "\n");
          }
          if (!all) break;
        }
      } else if (!(builtin || keyword) || force) {
        result.code = 1;
        if (!lookup && !terse && !path)
          Append(result.err, "bash: type: " + name + ": not found\n");
      }
    }
    return result;
  }
  if (cmd == "getopts" || cmd == "shift") return Parameters(state, args);
  if (cmd == "wait") return result;
  if (cmd == "pushd" || cmd == "popd" || cmd == "dirs")
    return Dirs(action, state, args);
  if (cmd == "compgen" || cmd == "complete" || cmd == "compopt")
    return Completion(action, state, args);
  if (cmd == "hash") {
    if (args.size() == 1) out = "hash: hash table empty\n";
    for (size_t i = 1; i < args.size(); ++i)
      if (!args[i].starts_with('-'))
        return Error("hash: " + args[i] + ": not found");
    return result;
  }
  if (cmd == "set" || cmd == "shopt") {
    auto& options = cmd == "set" ? state.options : state.shopt;
    bool enable = true, show = false, query = false;
    for (size_t i = 1; i < args.size(); ++i) {
      auto& option = args[i];
      if (cmd == "set" &&
          (option == "--" ||
           !View("-+").contains(option.empty() ? ' ' : option[0]))) {
        state.positional.assign(args.begin() + i + (option == "--"),
                                args.end());
        break;
      }
      if (cmd == "shopt") {
        if (option == "-s")
          enable = true;
        else if (option == "-u")
          enable = false;
        else if (option == "-q")
          query = true;
        else if (query)
          result.code = !options.contains(option);
        else if (enable)
          options.insert(option);
        else
          options.erase(option);
      } else {
        enable = option.starts_with('-');
        for (char c : View(option).substr(1)) {
          Text key;
          if (c == 'o') {
            if (i + 1 == args.size()) {
              show = true;
              break;
            }
            key = args[++i];
          } else if (c == 'e')
            key = "errexit";
          else if (c == 'f')
            key = "noglob";
          else if (c == 'u')
            key = "nounset";
          else if (c == 'C')
            key = "noclobber";
          else
            return Error("set: invalid option");
          if (!Contains(kOptions, key))
            return Error("set: " + key + ": invalid option name");
          if (enable)
            options.insert(key);
          else
            options.erase(key);
        }
      }
    }
    state.pipefail = state.options.contains("pipefail");
    state.errexit = state.options.contains("errexit");
    if (show)
      for (auto name : kOptions) {
        Text line(name);
        if (line.size() < 16) line.resize(16, ' ');
        line += options.contains(Text(name)) ? "on\n" : "off\n";
        Append(out, line);
      }
    if (args.size() == 1) {
      if (cmd == "set")
        for (auto& [name, value] : state.vars)
          Append(out, name + "=" + value + "\n");
      else
        for (auto& name : options) Append(out, name + "\ton\n");
    }
    return result;
  }
  if (cmd == "help") {
    bool brief = false, description = false;
    for (size_t i = 1; i < args.size(); ++i) {
      View topic = args[i];
      if (topic == "--license") {
        Append(out, kHelpLicense);
        continue;
      }
      if (topic == "-d") {
        description = true;
        continue;
      }
      if (topic == "-s") {
        brief = true;
        continue;
      }
      auto it = std::ranges::find_if(
          kTopics, [&](const auto& item) { return item.first == topic; });
      if (it != std::end(kTopics)) {
        auto body = it->second;
        auto end = body.find('\n') + 1;
        if (brief) body = body.substr(0, end);
        if (description) {
          body = it->second.substr(end);
          body = body.substr(0, body.find('\n'));
          Append(out, topic);
          Append(out, " - ");
          Append(out, body);
          Append(out, "\n");
        } else
          Append(out, body);
      } else
        return Error("help: no help topics match `" + Text(topic) +
                     "'.  Try `help help' or `man -k " + Text(topic) +
                     "' or `info " + Text(topic) + "'.");
    }
    if (out.empty()) out = kHelpIndex;
    return result;
  }
  return Output{"", "bash: " + cmd + ": command not found\n", 127};
}
}  // namespace q4t::server::detail::shell
