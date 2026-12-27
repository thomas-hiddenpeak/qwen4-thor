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

void CheckPath(const std::string& path) {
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
void Append(std::string& dst, View value, size_t limit) {
  Require(dst.size() <= limit && value.size() <= limit - dst.size());
  dst.append(value);
}
std::string Parent(View path) {
  size_t slash = path.rfind('/');
  if (slash == path.npos) return ".";
  return std::string(path.substr(0, std::max<size_t>(1, slash)));
}
std::string Name(View path) {
  if (path == "/") return "/";
  return std::string(path.substr(path.rfind('/') + 1));
}
std::string Resolve(View cwd, View path) {
  if (path.empty()) throw Failure{std::string(kMissing)};
  Require(path.size() <= 65536 && path.find('\0') == path.npos);
  std::string out = path.front() == '/' ? "/" : std::string(cwd);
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
    auto path = file.GetString("path");
    auto* mode = file.Find("writable");
    auto* data = file.Find("data");
    Require(mode && mode->IsBool() && data && data->IsString() &&
            path.starts_with(mode->boolean ? kData : kSkills) &&
            path == Resolve("/", path) && !Get(path));
    std::string bytes;
    Require(io::DecodeBase64(data->str, 8 << 20, &bytes));
    CreateDirectories(Parent(path), true);
    if (mode->boolean) original_.emplace(path, bytes);
    Insert(path, false, std::move(bytes));
  }
}

const Node* Workspace::Get(const std::string& path) const {
  auto it = nodes_.find(path);
  return it == nodes_.end() ? nullptr : &it->second;
}
bool Workspace::Directory(const std::string& path) const {
  auto* node = Get(path);
  return node && node->directory;
}
Args Workspace::List(const std::string& path) const {
  if (!Get(path)) throw Failure{std::string(kMissing)};
  if (!Directory(path)) throw Failure{std::string(kNotDir)};
  Args names;
  for (const auto& [key, node] : nodes_)
    if (key != path && Parent(key) == path) names.push_back(Name(key));
  return names;
}
std::string Workspace::Read(const std::string& path) const {
  if (path == "/dev/null") return {};
  auto* node = Get(path);
  if (!node) throw Failure{std::string(kMissing)};
  if (node->directory) throw Failure{std::string(kDir)};
  return node->bytes;
}
void Workspace::Insert(const std::string& path, bool directory,
                       std::string bytes) {
  Require(nodes_.size() < kEntries + 5 && path.size() <= (4 << 20) - names_ &&
          bytes.size() <= kStorage - bytes_);
  names_ += path.size();
  bytes_ += bytes.size();
  Require(
      nodes_.emplace(path, Node{directory, std::move(bytes), order_++}).second);
}
void Workspace::Write(const std::string& path, View value, bool append) {
  if (path == "/dev/null") return;
  CheckPath(path);
  auto dir = Parent(path);
  if (!Get(dir)) CreateDirectories(dir, true);
  if (!Directory(dir)) throw Failure{std::string(kNotDir)};
  if (Directory(path)) throw Failure{std::string(kDir)};
  auto it = nodes_.find(path);
  if (it == nodes_.end()) return Insert(path, false, std::string(value));
  auto& bytes = it->second.bytes;
  if (!append) {
    bytes_ -= bytes.size();
    bytes.clear();
  }
  Require(value.size() <= kStorage - bytes_);
  bytes.append(value);
  bytes_ += value.size();
}
void Workspace::MakeDirectory(const std::string& path, bool parents) {
  CheckPath(path);
  CreateDirectories(path, parents);
}
void Workspace::CreateDirectories(const std::string& path, bool parents) {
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
      if (!Directory(prefix)) throw Failure{std::string(kNotDir)};
    } else {
      if (i < path.size() && !parents) throw Failure{std::string(kMissing)};
      Insert(prefix, true, {});
    }
  }
}
void Workspace::Remove(const std::string& path, bool recursive, bool force) {
  if (!Get(path)) {
    if (force) return;
    throw Failure{std::string(kMissing)};
  }
  CheckPath(path);
  if (Directory(path) && !recursive) throw Failure{std::string(kDir)};
  for (auto it = nodes_.begin(); it != nodes_.end();) {
    if (it->first == path || Under(it->first, path)) {
      names_ -= it->first.size();
      bytes_ -= it->second.bytes.size();
      it = nodes_.erase(it);
    } else
      ++it;
  }
}
void Workspace::Move(const std::string& source, std::string target) {
  if (!Get(source)) throw Failure{std::string(kMissing)};
  if (Directory(target)) target = Resolve(target, Name(source));
  CheckPath(source);
  CheckPath(target);
  if (source == target || Under(target, source))
    throw Failure{"Invalid argument"};
  if (!Get(Parent(target))) CreateDirectories(Parent(target), true);
  if (!Directory(Parent(target))) throw Failure{std::string(kNotDir)};
  if (Directory(target)) throw Failure{std::string(kDir)};
  if (Get(target) && Directory(source)) throw Failure{std::string(kNotDir)};
  if (Get(target)) Remove(target, false, false);
  std::vector<std::pair<std::string, Node>> moved;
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
  std::map<size_t, io::Json> changed;
  for (const auto& [path, node] : nodes_) {
    if (!path.starts_with(kData) || node.directory) continue;
    total += node.bytes.size();
    Require(node.bytes.size() <= (8 << 20) && total <= (16 << 20));
    auto it = original_.find(path);
    if (it != original_.end() && it->second == node.bytes) continue;
    std::string data;
    Require(io::EncodeBase64(node.bytes, 16 << 20, &data).ok());
    changed.emplace(node.order,
                    wire::Object({{"path", wire::String(path)},
                                  {"data", wire::String(std::move(data))}}));
  }
  for (auto& [order, row] : changed) files.array.push_back(std::move(row));
  for (const auto& [path, unused] : original_)
    if (!Get(path) || Directory(path))
      files.array.push_back(wire::Object(
          {{"path", wire::String(path)}, {"deleted", wire::Boolean(true)}}));
  return files;
}
}  // namespace q4t::server::detail::shell
