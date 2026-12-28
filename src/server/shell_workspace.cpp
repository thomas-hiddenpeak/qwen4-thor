#include "shell_workspace.h"

#include <algorithm>
#include <utility>

#include "q4t/io/base64.h"
#include "responses_json.h"

namespace q4t::server::detail::shell {
namespace wire = responses_detail;
namespace {
constexpr View kData = "/mnt/data/";
constexpr View kSkills = "/mnt/skills/";
constexpr View kMissing = "No such file or directory";
constexpr View kNotDir = "Not a directory";
constexpr View kDir = "Is a directory";

void CheckPath(const Text& path) {
  if (!path.starts_with(kData) && !path.starts_with("/tmp/"))
    throw Failure{"Read-only file system"};
}
bool Under(View path, View root) {
  return path.size() > root.size() && path.starts_with(root) &&
         path[root.size()] == '/';
}
}  // namespace

void Require(bool ok) {
  if (!ok) throw Abort{};
}
void Append(Text& dst, View value, size_t limit) {
  Require(dst.size() <= limit && value.size() <= limit - dst.size());
  dst.append(value);
}
Text Parent(View path) {
  size_t slash = path.rfind('/');
  if (slash == path.npos) return ".";
  return Text(path.substr(0, std::max<size_t>(1, slash)));
}
Text Name(View path) {
  if (path == "/") return "/";
  return Text(path.substr(path.rfind('/') + 1));
}
Text Resolve(View cwd, View path) {
  if (path.empty()) throw Failure{Text(kMissing)};
  Require(path.size() <= 65536 && path.find('\0') == path.npos);
  Text out = path.front() == '/' ? "/" : Text(cwd);
  while (!path.empty()) {
    auto pos = path.find('/');
    auto part = path.substr(0, pos);
    if (part == "..")
      out.resize(std::max<size_t>(1, out.rfind('/')));
    else if (!part.empty() && part != ".") {
      if (out != "/") out += '/';
      Append(out, part, 65536);
    }
    if (pos == path.npos) break;
    path.remove_prefix(pos + 1);
  }
  return out;
}

Workspace::Workspace(const io::Json& files) {
  Require(files.IsArray() && files.array.size() <= kEntries);
  for (auto dir : {"/", "/mnt", "/mnt/skills", "/mnt/data", "/tmp"})
    Insert(dir, true, {});
  for (const auto& file : files.array) {
    Text path(file.GetString("path"));
    auto* mode = file.Find("writable");
    auto* data = file.Find("data");
    Require(mode && mode->IsBool() && data && data->IsString() &&
            path.starts_with(mode->boolean ? kData : kSkills) &&
            path == Resolve("/", path) && !Get(path));
    std::string bytes;
    Require(io::DecodeBase64(data->str, 8 << 20, &bytes));
    CreateDirectories(Parent(path), true);
    if (mode->boolean) original_.emplace(path, data->str);
    Insert(path, false, Text(bytes));
  }
}

const Node* Workspace::Get(const Text& path) const {
  auto it = nodes_.find(path);
  return it == nodes_.end() ? nullptr : &it->second;
}
bool Workspace::Directory(const Text& path) const {
  auto* node = Get(path);
  return node && node->directory;
}
Args Workspace::List(const Text& path) const {
  if (!Get(path)) throw Failure{Text(kMissing)};
  if (!Directory(path)) throw Failure{Text(kNotDir)};
  Args names;
  for (const auto& [key, node] : nodes_)
    if (key != path && Parent(key) == path) names.push_back(Name(key));
  return names;
}
Text Workspace::Read(const Text& path) const {
  if (path == "/dev/null") return {};
  auto* node = Get(path);
  if (!node) throw Failure{Text(kMissing)};
  if (node->directory) throw Failure{Text(kDir)};
  return node->bytes;
}
void Workspace::Insert(const Text& path, bool directory, Text bytes) {
  Require(nodes_.size() < kEntries + 5 && path.size() <= (4 << 20) - names_ &&
          bytes.size() <= kStorage - bytes_);
  names_ += path.size();
  bytes_ += bytes.size();
  Require(
      nodes_.emplace(path, Node{directory, std::move(bytes), order_++}).second);
}
void Workspace::Write(const Text& path, View value, bool append) {
  if (path == "/dev/null") return;
  CheckPath(path);
  auto dir = Parent(path);
  if (!Get(dir)) CreateDirectories(dir, true);
  if (!Directory(dir)) throw Failure{Text(kNotDir)};
  if (Directory(path)) throw Failure{Text(kDir)};
  auto it = nodes_.find(path);
  if (it == nodes_.end()) return Insert(path, false, Text(value));
  auto& bytes = it->second.bytes;
  if (!append) {
    bytes_ -= bytes.size();
    bytes.clear();
  }
  Require(value.size() <= kStorage - bytes_);
  bytes.append(value);
  bytes_ += value.size();
}
void Workspace::MakeDirectory(const Text& path, bool parents) {
  CheckPath(path);
  CreateDirectories(path, parents);
}
void Workspace::CreateDirectories(const Text& path, bool parents) {
  if (Get(path)) {
    if (parents && Directory(path)) return;
    throw Failure{"File exists"};
  }
  // Only initialization can populate skills. Check user paths at the public
  // entry point, and build intermediate directories without recursion.
  for (size_t i = 1; i <= path.size(); ++i) {
    if (i != path.size() && path[i] != '/') continue;
    auto prefix = path.substr(0, i);
    if (Get(prefix)) {
      if (!Directory(prefix)) throw Failure{Text(kNotDir)};
    } else {
      if (i < path.size() && !parents) throw Failure{Text(kMissing)};
      Insert(prefix, true, {});
    }
  }
}
void Workspace::Remove(const Text& path, bool recursive, bool force) {
  if (!Get(path)) {
    if (force) return;
    throw Failure{Text(kMissing)};
  }
  CheckPath(path);
  if (Directory(path) && !recursive) throw Failure{Text(kDir)};
  for (auto it = nodes_.begin(); it != nodes_.end();) {
    if (it->first == path || Under(it->first, path)) {
      names_ -= it->first.size();
      bytes_ -= it->second.bytes.size();
      it = nodes_.erase(it);
    } else
      ++it;
  }
}
void Workspace::Move(const Text& source, Text target) {
  if (!Get(source)) throw Failure{Text(kMissing)};
  if (Directory(target)) target = Resolve(target, Name(source));
  CheckPath(source);
  CheckPath(target);
  if (source == target || Under(target, source))
    throw Failure{"Invalid argument"};
  if (!Get(Parent(target))) CreateDirectories(Parent(target), true);
  if (!Directory(Parent(target))) throw Failure{Text(kNotDir)};
  if (Directory(target)) throw Failure{Text(kDir)};
  if (Get(target) && Directory(source)) throw Failure{Text(kNotDir)};
  if (Get(target)) Remove(target, false, false);
  std::pmr::vector<std::pair<Text, Node>> moved;
  size_t pending = 0;
  for (auto it = nodes_.begin(); it != nodes_.end();) {
    if (it->first == source || Under(it->first, source)) {
      auto dst = target + it->first.substr(source.size());
      pending += dst.size();
      Require(dst.size() <= 65536 && pending <= (4 << 20));
      names_ -= it->first.size();
      bytes_ -= it->second.bytes.size();
      moved.emplace_back(std::move(dst), std::move(it->second));
      it = nodes_.erase(it);
    } else
      ++it;
  }
  for (auto& [path, node] : moved)
    Insert(path, node.directory, std::move(node.bytes));
}
io::Json Workspace::Changes() const {
  size_t total = 0;
  auto files = wire::Array();
  std::pmr::map<size_t, io::Json> changed;
  for (const auto& [path, node] : nodes_) {
    if (!path.starts_with(kData) || node.directory) continue;
    total += node.bytes.size();
    Require(node.bytes.size() <= (8 << 20) && total <= (16 << 20));
    auto it = original_.find(path);
    std::string data;
    Require(io::EncodeBase64(node.bytes, 16 << 20, &data).ok());
    if (it != original_.end() && it->second == data) continue;
    changed.emplace(node.order,
                    wire::Object({{"path", wire::String(std::string(path))},
                                  {"data", wire::String(std::move(data))}}));
  }
  for (auto& [order, row] : changed) files.array.push_back(std::move(row));
  for (const auto& [path, unused] : original_)
    if (!Get(path) || Directory(path))
      files.array.push_back(
          wire::Object({{"path", wire::String(std::string(path))},
                        {"deleted", wire::Boolean(true)}}));
  return files;
}
}  // namespace q4t::server::detail::shell
