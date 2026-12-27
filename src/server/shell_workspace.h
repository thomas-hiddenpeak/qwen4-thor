// Internal types for one isolated hosted shell action. No OS paths or file
// descriptors are exposed to the command interpreter.
#pragma once

#include <chrono>
#include <cstddef>
#include <map>
#include <string>
#include <string_view>
#include <vector>

#include "q4t/io/json.h"

namespace q4t::server::detail::shell {
using Clock = std::chrono::steady_clock;
using Args = std::vector<std::string>;
using Variables = std::map<std::string, std::string>;
using View = std::string_view;
constexpr size_t kOutput = 1 << 20;
constexpr size_t kEntries = 4096;
constexpr size_t kStorage = 24 << 20;

// Hard limits and transport failures discard the entire action. A command
// error instead supplies stderr and an exit code to the caller.
struct Abort {};
struct Expired {};
struct Failure {
  std::string reason;
  int code = 1;
};
void Require(bool ok);
void Append(std::string& dst, View value, size_t limit = kOutput);
std::string Parent(View path);
std::string Name(View path);
std::string Resolve(View cwd, View path);

struct Node {
  bool directory;
  std::string bytes;
  size_t order;
};
class Workspace {
 public:
  explicit Workspace(const io::Json& files);
  const Node* Get(const std::string& path) const;
  bool Directory(const std::string& path) const;
  Args List(const std::string& path) const;
  std::string Read(const std::string& path) const;
  void Write(const std::string& path, View value, bool append);
  void MakeDirectory(const std::string& path, bool parents);
  void Remove(const std::string& path, bool recursive, bool force);
  void Move(const std::string& source, std::string target);
  io::Json Changes() const;

 private:
  void CreateDirectories(const std::string& path, bool parents);
  void Insert(const std::string& path, bool directory, std::string bytes);
  std::map<std::string, Node> nodes_;
  std::map<std::string, std::string> original_;
  size_t bytes_ = 0;
  size_t names_ = 0;
  size_t order_ = 0;
};

struct Output {
  std::string out, err;
  int code = 0;
  void Merge(const Output& other);
};
struct State {
  Variables vars;
  std::string cwd = "/mnt/data";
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
  std::string Resource(View url, View auth);
};

// A new state per top-level string, with shared files and budget for all
// strings in this action. Parameter expansion never creates new operators.
int Run(Action& action, State& state, View script);
Output Execute(Action& action, State& state, Args args, View input);
Output Filter(Action& action, State& state, const Args& args, View input);
}  // namespace q4t::server::detail::shell
