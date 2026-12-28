// Internal types for one isolated hosted shell action. No OS paths or file
// descriptors are exposed to the command interpreter.
#pragma once

#include <chrono>
#include <cstddef>
#include <map>
#include <set>
#include <string>
#include <string_view>
#include <vector>

#include "q4t/io/json.h"
#include "shell_memory.h"

namespace q4t::server::detail::shell {
using Clock = std::chrono::steady_clock;
using Args = std::pmr::vector<Text>;
using Variables = std::pmr::map<Text, Text>;
using View = std::string_view;
constexpr size_t kOutput = 1 << 20;
constexpr size_t kEntries = 4096;
constexpr size_t kStorage = 24 << 20;

// Hard limits and transport failures discard the entire action. A command
// error instead supplies stderr and an exit code to the caller.
struct Expired {};
struct Failure {
  Text reason;
  int code = 1;
};
void Require(bool ok);
void Append(Text& dst, View value, size_t limit = kOutput);
Text Parent(View path);
Text Name(View path);
Text Resolve(View cwd, View path);

struct Node {
  bool directory;
  Text bytes;
  size_t order;
};
class Workspace {
 public:
  explicit Workspace(const io::Json& files);
  const Node* Get(const Text& path) const;
  bool Directory(const Text& path) const;
  Args List(const Text& path) const;
  Text Read(const Text& path) const;
  void Write(const Text& path, View value, bool append);
  void MakeDirectory(const Text& path, bool parents);
  void Remove(const Text& path, bool recursive, bool force);
  void Move(const Text& source, Text target);
  io::Json Changes() const;

 private:
  void CreateDirectories(const Text& path, bool parents);
  void Insert(const Text& path, bool directory, Text bytes);
  std::pmr::map<Text, Node> nodes_;
  std::pmr::map<Text, View> original_;
  size_t bytes_ = 0;
  size_t names_ = 0;
  size_t order_ = 0;
};

struct Output {
  Text out, err;
  int code = 0;
  void Merge(const Output& other);
};
struct State {
  Variables vars;
  Text cwd = "/mnt/data";
  Args dirs, positional;
  using Indexed = std::pmr::map<size_t, Text>;
  std::pmr::map<Text, Indexed> arrays;
  std::pmr::set<Text> readonly, integers, exported, options, shopt;
  Variables completions;
  void Writable(const Text& key) const;
  void Set(const Text& key, Text value);
  void SetArray(const Text& key, Args values, bool append = false);
  void SetElement(const Text& key, size_t pos, Text value, bool append);
  void RemoveElement(const Text& key, size_t pos);
  void Initialize();
  int status = 0;
  bool pipefail = false;
  bool errexit = false;
};
struct Action {
  Workspace fs;
  Clock::time_point end, deadline;
  bool resources;
  bool stream;
  size_t left, allowance = 0;
  size_t index = 0, frames = 0, commands = 0, work = 0;
  Output sent, pending;
  void Check(size_t cost = 1);
  void Observe(const Output& part);
  void Finish(int code, bool timeout);
  Text Resource(View url, View auth);
};

// A new state per top-level string, with shared files and budget for all
// strings in this action. Parameter expansion never creates new operators.
int Run(Action& action, State& state, View script);
Output Execute(Action& action, State& state, Args args, View input);
View ProgramHelp(View key);
bool Builtin(View key);
bool Program(View key);
Output ReadValues(State& state, const Args& args, View input, size_t* consumed,
                  View separators);
Output Utility(Action& action, State& state, const Args& args);
Output Filter(Action& action, State& state, const Args& args, View input);
}  // namespace q4t::server::detail::shell
