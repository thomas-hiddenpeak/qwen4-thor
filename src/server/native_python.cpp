#include "native_python.h"

#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstring>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <string_view>

#include "object_protocol.h"
#include "python_guest.h"
#include "q4t/io/base64.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/lifetime.h"

namespace q4t::server::detail {
namespace {
using namespace guest;
using io::Json;
namespace wire = object_detail;
constexpr size_t kFile = 8 << 20;
constexpr size_t kBytes = 16 << 20;
constexpr size_t kFiles = 256;
constexpr size_t kLog = 64 << 10;
constexpr char kStream[] = "q4t.workspace.file";

struct Workspace {
  Ref builtins = Import("builtins");
  Ref io = Import("io");
  Ref os = Import("os");
  Ref errors = Dict();
  Ref string_io = Get(io, "StringIO");
  Ref unsupported = Get(io, "UnsupportedOperation");
  Ref text = Get(io, "TextIOWrapper");
  Ref stat = Get(os, "stat_result");
  Ref types = Dict();
  std::string cwd = "/mnt/data";
  std::map<std::string, std::string> files, initial;
  std::set<std::string> dirs{"/", "/mnt", "/mnt/data"};
  std::set<std::string> readonly;
  size_t bytes = 0, logged = 0;
};
Workspace* fs = nullptr;

[[noreturn]] void Error(const char* name, const char* message) {
  auto* cls = api.PyDict_GetItemString(fs->errors, name);
  if (cls) api.PyErr_SetString(cls, message);
  throw Raised{};
}
[[noreturn]] void Invalid(const char* message) { Error("ValueError", message); }
[[noreturn]] void FileError(int code, std::string_view path) {
  auto* cls = api.PyDict_GetItemString(fs->errors, "OSError");
  auto error = Call(cls, {Integer(code), Str(std::strerror(code)), Str(path)});
  api.PyErr_SetObject(cls, error);
  throw Raised{};
}
[[noreturn]] void Unsupported(const char* operation) {
  api.PyErr_SetString(fs->unsupported, operation);
  throw Raised{};
}

// Borrowed inputs remain alive for the duration of the native callback.
class Args {
 public:
  Args(Ptr args, Ptr kw, std::initializer_list<std::string_view> names,
       size_t required, size_t positional = 10) {
    auto bad = []() { Error("TypeError", "invalid workspace arguments"); };
    auto n = static_cast<size_t>(api.PyTuple_Size(args));
    if (n > std::min(positional, names.size()) || names.size() > values_.size())
      bad();
    for (size_t i = 0; i < n; ++i) values_[i] = api.PyTuple_GetItem(args, i);
    Size cursor = 0;
    Ptr key, value;
    while (kw && api.PyDict_Next(kw, &cursor, &key, &value)) {
      auto it = std::find(names.begin(), names.end(), Text(key));
      if (it == names.end() || values_[it - names.begin()]) bad();
      values_[it - names.begin()] = value;
    }
    for (size_t i = 0; i < required; ++i)
      if (!values_[i]) bad();
  }
  Ptr operator[](size_t i) const { return values_[i]; }
  bool Has(size_t i) const { return values_[i] && values_[i] != api.none; }
  void NoDirectory(size_t i) const {
    if (Has(i)) Unsupported("directory descriptors");
  }

 private:
  std::array<Ptr, 10> values_{};
};

std::string Parent(std::string_view path) {
  return std::string(path.substr(0, std::max<size_t>(1, path.rfind('/'))));
}

std::string Resolve(std::string_view path) {
  if (path.empty() || path.find('\0') != path.npos)
    Invalid("invalid workspace path");
  // Match posixpath.normpath. A distinct // root must not alias /mnt/data.
  bool double_root = path.starts_with("//") && !path.starts_with("///");
  std::string out = path.starts_with('/') ? "/" : fs->cwd;
  while (!path.empty()) {
    auto index = path.find('/');
    auto part = path.substr(0, index);
    if (part == "..")
      out = Parent(out);
    else if (!part.empty() && part != ".") {
      if (out != "/") out += '/';
      out += part;
    }
    if (index == path.npos) break;
    path.remove_prefix(index + 1);
  }
  if (double_root) out.insert(0, 1, '/');
  return out;
}

std::string Path(Ptr value) {
  if (!value) return fs->cwd;
  Ref path(api.PyOS_FSPath(value));
  if (!Instance(path, api.PyDict_GetItemString(fs->errors, "str")))
    Invalid("invalid workspace path");
  return Resolve(Text(path));
}

void Writable(const std::string& path) {
  if (!path.starts_with("/mnt/data/") || fs->readonly.contains(path))
    FileError(EACCES, path);
  auto parent = Parent(path);
  if (!fs->dirs.contains(parent)) FileError(ENOENT, parent);
}

void Store(const std::string& path, std::string data) {
  auto it = fs->files.find(path);
  if (data.size() > kFile ||
      (it == fs->files.end() && fs->files.size() >= kFiles))
    Error("OSError", "workspace file limit");
  auto used = fs->bytes - (it == fs->files.end() ? 0 : it->second.size());
  if (data.size() > kBytes - used) Error("OSError", "workspace size limit");
  auto total = used + data.size();
  fs->files.insert_or_assign(path, std::move(data));
  fs->bytes = total;
}

bool Load(const Json& files) {
  if (!files.IsArray() || files.array.size() > kFiles) return false;
  for (const auto& entry : files.array) {
    auto path = entry.GetString("path");
    auto* mode = entry.Find("writable");
    auto* bytes = entry.Find("data");
    std::string data;
    if (!mode || !mode->IsBool() || !bytes || !bytes->IsString() ||
        (!path.starts_with("/mnt/data/") &&
         !path.starts_with("/mnt/skills/")) ||
        (mode->boolean && !path.starts_with("/mnt/data/")) ||
        path != Resolve(path) || fs->files.contains(path) ||
        !io::DecodeBase64(bytes->str, kFile, &data))
      return false;
    if (!mode->boolean) fs->readonly.insert(path);
    for (auto dir = Parent(path); dir != "/"; dir = Parent(dir))
      fs->dirs.insert(dir);
    Store(path, std::move(data));
  }
  fs->initial = fs->files;
  return true;
}

Json Changes() {
  auto changes = wire::Array();
  for (const auto& [path, data] : fs->files) {
    auto found = fs->initial.find(path);
    if (found != fs->initial.end() && found->second == data) continue;
    std::string encoded;
    if (!io::EncodeBase64(data, 2 * kFile, &encoded)) throw Raised{};
    changes.array.push_back(
        wire::Object({{"path", wire::String(path)},
                      {"data", wire::String(std::move(encoded))}}));
  }
  for (const auto& [path, data] : fs->initial)
    if (!fs->files.contains(path))
      changes.array.push_back(wire::Object(
          {{"path", wire::String(path)}, {"deleted", wire::Boolean(true)}}));
  return changes;
}

Ref New(const char* type) {
  return Call(Retain(api.PyDict_GetItemString(fs->types, type)));
}

// A private handle retains its immutable path and permissions independently
// of guest-visible name/mode attributes. All open handles share the same data.
struct File {
  std::string path;
  bool read, write, append;
  int64_t offset;
  const std::string& Data() const {
    auto it = fs->files.find(path);
    if (it == fs->files.end()) FileError(ENOENT, path);
    return it->second;
  }
  void CheckWrite() const {
    if (!write) Unsupported("write");
    Writable(path);
  }
};
void DeleteFile(Ptr capsule) {
  delete static_cast<File*>(api.PyCapsule_GetPointer(capsule, kStream));
}
struct Handle {
  Ref capsule;
  File* file;
  explicit Handle(Ptr object, bool open = true)
      : capsule(Get(object, "_handle")),
        file(static_cast<File*>(api.PyCapsule_GetPointer(capsule, kStream))) {
    if (!file) throw Raised{};
    if (open) Call(Get(object, "_checkClosed"));
  }
  File* operator->() const { return file; }
};

Ref Open(Ptr args, Ptr kw) {
  Args a(args, kw,
         {"file", "mode", "buffering", "encoding", "errors", "newline",
          "closefd", "opener"},
         1);
  auto path = Path(a[0]);
  if ((a[6] && !Truth(a[6])) || a.Has(7))
    Invalid("file descriptor options are unavailable");
  if (a[1] && !Instance(a[1], api.PyDict_GetItemString(fs->errors, "str")))
    Invalid("invalid open mode");
  auto mode = a[1] ? Text(a[1]) : "r";
  auto flag = [&](char c) { return mode.find(c) != std::string::npos; };
  if (mode.size() > 7 || mode.find_first_not_of("rwxa+bt") != mode.npos ||
      std::set<char>(mode.begin(), mode.end()).size() != mode.size() ||
      (flag('t') && flag('b')))
    Invalid("invalid open mode");
  if (flag('r') + flag('w') + flag('x') + flag('a') != 1)
    Invalid("expected one file access mode");
  bool write = !flag('r') || flag('+');
  if (write) Writable(path);
  if (fs->dirs.contains(path)) FileError(EISDIR, path);
  if (flag('r') && !fs->files.contains(path)) FileError(ENOENT, path);
  if (flag('x') && fs->files.contains(path)) FileError(EEXIST, path);
  if (flag('b') && (a.Has(3) || a.Has(4) || a.Has(5)))
    Invalid("binary mode forbids encoding, errors and newline");
  if (flag('x') || flag('w') || (flag('a') && !fs->files.contains(path)))
    Store(path, {});
  auto file = std::make_unique<File>(
      File{path, flag('r') || flag('+'), write, flag('a'), 0});
  if (file->append) file->offset = file->Data().size();
  Ref handle(api.PyCapsule_New(file.get(), kStream, DeleteFile));
  file.release();
  auto stream = New("WorkspaceFile");
  Set(stream, "_handle", handle);
  Set(stream, "name", Str(path));
  Set(stream, "mode", Str(mode));
  if (flag('b')) return stream;
  auto opts = Dict();
  auto encoding = a.Has(3) && Truth(a[3]) ? Retain(a[3]) : Str("utf-8");
  Put(opts, "encoding", encoding);
  if (a[4]) Put(opts, "errors", a[4]);
  if (a[5]) Put(opts, "newline", a[5]);
  Put(opts, "write_through", Bool(true));
  return Call(fs->text, {stream}, opts);
}

template <char Mode>
Ref Capability(Ptr args, Ptr kw) {
  Args a(args, kw, {"self"}, 1);
  Handle f(a[0], false);
  return Bool(Mode == 's' || (Mode == 'r' ? f->read : f->write));
}

Ref Tell(Ptr args, Ptr kw) {
  Args a(args, kw, {"self"}, 1);
  return Integer(Handle(a[0])->offset);
}

Ref Seek(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "offset", "whence"}, 2);
  Handle f(a[0]);
  auto offset = Index(a[1]);
  auto whence = a[2] ? Index(a[2]) : 0;
  if (whence < 0 || whence > 2) Invalid("invalid whence");
  int64_t base = whence == 2 ? static_cast<int64_t>(f->Data().size())
                 : whence    ? f->offset
                             : 0;
  if (offset < -base) Invalid("negative seek");
  if (offset > INT64_MAX - base)
    Error("OverflowError", "seek position overflow");
  return Integer(f->offset = base + offset);
}

Ref ReadInto(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "target"}, 2);
  Handle f(a[0]);
  if (!f->read) Unsupported("read");
  auto view =
      Call(Get(Ref(api.PyMemoryView_FromObject(a[1])), "cast"), {Str("B")});
  auto capacity = api.PyObject_Size(view);
  if (capacity < 0) throw Raised{};
  const auto& bytes = f->Data();
  auto start = std::min<uint64_t>(f->offset, bytes.size());
  auto count = std::min<size_t>(capacity, bytes.size() - start);
  Ref piece(api.PyBytes_FromStringAndSize(bytes.data() + start, count));
  Check(api.PySequence_SetSlice(view, 0, count, piece));
  f->offset += count;
  return Integer(count);
}

Ref Write(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "value"}, 2);
  Handle f(a[0]);
  f->CheckWrite();
  Ref raw(api.PyBytes_FromObject(a[1]));
  char* bytes = nullptr;
  Size size = 0;
  Check(api.PyBytes_AsStringAndSize(raw, &bytes, &size));
  auto pos = f->append ? f->Data().size() : static_cast<uint64_t>(f->offset);
  if (pos > kFile || static_cast<uint64_t>(size) > kFile - pos)
    Error("OSError", "workspace file limit");
  if (size) {
    auto data = f->Data();
    if (pos > data.size()) data.resize(pos);
    data.replace(pos, size, bytes, size);
    Store(f->path, std::move(data));
    f->offset = pos + size;
  }
  return Integer(size);
}

Ref Truncate(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "size"}, 1);
  Handle f(a[0]);
  f->CheckWrite();
  auto size = a.Has(1) ? Index(a[1]) : f->offset;
  if (size < 0 || static_cast<uint64_t>(size) > kFile)
    Invalid("invalid file size");
  auto data = f->Data();
  data.resize(size);
  Store(f->path, std::move(data));
  return Integer(size);
}

Ref Stat(const std::string& path) {
  int mode = 0;
  size_t size = 0;
  if (fs->dirs.contains(path))
    mode = 0040555;
  else if (auto it = fs->files.find(path); it != fs->files.end()) {
    mode = path.starts_with("/mnt/data/") ? 0100644 : 0100444;
    size = it->second.size();
  } else
    FileError(ENOENT, path);
  auto zero = Integer(0);
  return Call(fs->stat, {Tuple({Integer(mode), zero, zero, Integer(1), zero,
                                zero, Integer(size), zero, zero, zero})});
}

Ref GetStat(Ptr args, Ptr kw) {
  Args a(args, kw, {"path", "dir_fd", "follow_symlinks"}, 1, 1);
  a.NoDirectory(1);
  return Stat(Path(a[0]));
}
Ref Mkdir(Ptr args, Ptr kw) {
  Args a(args, kw, {"path", "mode", "dir_fd"}, 1, 2);
  a.NoDirectory(2);
  auto path = Path(a[0]);
  Writable(path);
  if (fs->dirs.contains(path) || fs->files.contains(path))
    FileError(EEXIST, path);
  if (fs->dirs.size() >= 4 * kFiles)
    Error("OSError", "workspace directory limit");
  fs->dirs.insert(path);
  return None();
}
Ref Remove(Ptr args, Ptr kw) {
  Args a(args, kw, {"path", "dir_fd"}, 1, 1);
  a.NoDirectory(1);
  auto path = Path(a[0]);
  Writable(path);
  if (fs->dirs.contains(path)) FileError(EISDIR, path);
  auto it = fs->files.find(path);
  if (it == fs->files.end()) FileError(ENOENT, path);
  fs->bytes -= it->second.size();
  fs->files.erase(it);
  return None();
}
Ref Cwd(Ptr args, Ptr kw) {
  Args a(args, kw, {}, 0);
  return Str(fs->cwd);
}
Ref Chdir(Ptr args, Ptr kw) {
  Args a(args, kw, {"path"}, 1);
  auto path = Path(a[0]);
  if (!fs->dirs.contains(path)) FileError(ENOTDIR, path);
  fs->cwd = path;
  return None();
}
template <bool Entries>
Ref List(Ptr args, Ptr kw) {
  Args a(args, kw, {"path"}, 0);
  auto dir = Path(a[0]);
  if (!fs->dirs.contains(dir)) FileError(ENOTDIR, dir);
  auto prefix = a[0] ? Text(Ref(api.PyOS_FSPath(a[0]))) : ".";
  if (!prefix.ends_with('/')) prefix += '/';
  std::set<std::string> names;
  auto add = [&](const std::string& item) {
    if (item != dir && Parent(item) == dir)
      names.insert(item.substr(item.rfind('/') + 1));
  };
  for (const auto& item : fs->dirs) add(item);
  for (const auto& [item, bytes] : fs->files) add(item);
  Ref list(api.PyList_New(0));
  for (const auto& name : names) {
    if constexpr (Entries) {
      auto entry = New("Member");
      Set(entry, "name", Str(name));
      Set(entry, "path", Str(prefix + name));
      Check(api.PyList_Append(list, entry));
    } else
      Check(api.PyList_Append(list, Str(name)));
  }
  if constexpr (!Entries) return list;
  auto it = New("Listing");
  Set(it, "entries", Ref(api.PyObject_GetIter(list)));
  return it;
}
Ref MemberPath(Ptr args, Ptr kw) {
  Args a(args, kw, {"self"}, 1);
  return Get(a[0], "path");
}
template <char Type>
Ref MemberInfo(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "follow_symlinks"}, 1, 1);
  if constexpr (Type == 'i') return Integer(0);
  if constexpr (Type == 'l') return Bool(false);
  auto path = Path(Get(a[0], "path"));
  if constexpr (Type == 's') return Stat(path);
  if (!fs->dirs.contains(path) && !fs->files.contains(path))
    FileError(ENOENT, path);
  return Bool(Type == 'd' ? fs->dirs.contains(path) : !fs->dirs.contains(path));
}
Ref Self(Ptr args, Ptr kw) {
  Args a(args, kw, {"self"}, 1);
  return Retain(a[0]);
}
Ref Next(Ptr args, Ptr kw) {
  Args a(args, kw, {"self"}, 1);
  auto it = Get(a[0], "entries");
  // The guest may have assigned a different object to entries.
  auto checked = Ref(api.PyObject_GetIter(it));
  auto* value = api.PyIter_Next(checked);
  if (!value && !api.PyErr_Occurred()) Error("StopIteration", "");
  return Ref(value);
}
Ref Close(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "type", "value", "traceback"}, 1);
  Set(a[0], "entries", Ref(api.PyObject_GetIter(Tuple({}))));
  return None();
}
Ref Log(Ptr args, Ptr kw) {
  Args a(args, kw, {"self", "value"}, 2);
  Size bytes = 0;
  if (!api.PyUnicode_AsUTF8AndSize(a[1], &bytes)) throw Raised{};
  if (static_cast<size_t>(bytes) > kLog - fs->logged) {
    fs->logged = kLog;
    Error("OSError", "interpreter output limit");
  }
  fs->logged += bytes;
  return Call(Get(fs->string_io, "write"), {a[0], a[1]});
}

template <size_t N>
void Class(const char* name, Ptr base, Method (&methods)[N]) {
  auto attrs = Dict();
  for (auto& m : methods)
    Put(attrs, m.name, Ref(api.PyInstanceMethod_New(Function(m))));
  auto cls = Call(Get(fs->builtins, "type"),
                  {Str(name), base ? Tuple({base}) : Tuple({}), attrs});
  Put(fs->types, name, cls);
}

void Install() {
  for (auto name : {"OSError", "TypeError", "ValueError", "StopIteration",
                    "OverflowError", "int", "float", "str"})
    Put(fs->errors, name, Get(fs->builtins, name));
  static Method raw[] = {{"readable", Dispatch<Capability<'r'>>},
                         {"writable", Dispatch<Capability<'w'>>},
                         {"seekable", Dispatch<Capability<'s'>>},
                         {"tell", Dispatch<Tell>},
                         {"seek", Dispatch<Seek>},
                         {"readinto", Dispatch<ReadInto>},
                         {"write", Dispatch<Write>},
                         {"truncate", Dispatch<Truncate>}};
  static Method member[] = {{"__fspath__", Dispatch<MemberPath>},
                            {"stat", Dispatch<MemberInfo<'s'>>},
                            {"is_file", Dispatch<MemberInfo<'f'>>},
                            {"is_dir", Dispatch<MemberInfo<'d'>>},
                            {"is_symlink", Dispatch<MemberInfo<'l'>>},
                            {"inode", Dispatch<MemberInfo<'i'>>}};
  static Method listing[] = {{"__iter__", Dispatch<Self>},
                             {"__next__", Dispatch<Next>},
                             {"close", Dispatch<Close>},
                             {"__enter__", Dispatch<Self>},
                             {"__exit__", Dispatch<Close>}};
  static Method log[] = {{"write", Dispatch<Log>}};
  Class("WorkspaceFile", Get(fs->io, "RawIOBase"), raw);
  Class("Member", nullptr, member);
  Class("Listing", nullptr, listing);
  Class("Transcript", fs->string_io, log);
  static Method open{"open", Dispatch<Open>};
  auto fn = Function(open);
  Set(fs->io, "open", fn);
  Set(fs->builtins, "open", fn);
  static Method os[] = {
      {"listdir", Dispatch<List<false>>}, {"scandir", Dispatch<List<true>>},
      {"stat", Dispatch<GetStat>},        {"lstat", Dispatch<GetStat>},
      {"remove", Dispatch<Remove>},       {"unlink", Dispatch<Remove>},
      {"chdir", Dispatch<Chdir>},         {"getcwd", Dispatch<Cwd>},
      {"mkdir", Dispatch<Mkdir>}};
  for (auto& m : os) Set(fs->os, m.name, Function(m));
}

Ref GuestValue(const Json& value) {
  if (value.IsNull()) return None();
  if (value.IsBool()) return Bool(value.boolean);
  if (value.IsString()) return Str(value.str);
  if (value.IsNumber()) {
    if (!value.str.empty() && value.str.find_first_of("eE.") == value.str.npos)
      return Ref(api.PyLong_FromString(value.str.c_str(), nullptr, 10));
    return Ref(api.PyFloat_FromDouble(value.number));
  }
  if (value.IsArray()) {
    Ref result(api.PyList_New(0));
    for (const auto& item : value.array)
      Check(api.PyList_Append(result, GuestValue(item)));
    return result;
  }
  auto result = Dict();
  for (const auto& [key, item] : value.object)
    Check(api.PyDict_SetItem(result, Str(key), GuestValue(item)));
  return result;
}

void Grade(Ptr globals, const Json& grader, Json* score) {
  Ptr fn = api.PyDict_GetItemString(globals, "grade");
  if (!fn || !grader.Has("sample") || !grader.Has("item"))
    Invalid("missing grade inputs");
  auto grade = Retain(fn);
  auto value = Call(grade, {GuestValue(*grader.Find("sample")),
                            GuestValue(*grader.Find("item"))});
  if (!Instance(value, api.PyDict_GetItemString(fs->errors, "int")) &&
      !Instance(value, api.PyDict_GetItemString(fs->errors, "float")))
    Invalid("grade must return a finite number");
  auto n = api.PyFloat_AsDouble(value);
  if (api.PyErr_Occurred()) throw Raised{};
  if (!std::isfinite(n)) Invalid("grade must return a finite number");
  score->type = Json::Type::kNumber;
  score->number = n;
}

Json Evaluate(const std::string& code, const Json* grader) {
  auto log = New("Transcript");
  auto sys = Import("sys");
  Set(sys, "stdout", log);
  Set(sys, "stderr", log);
  auto globals = Dict();
  Put(globals, "__name__", Str("__main__"));
  Put(globals, "__builtins__", Get(fs->builtins, "__dict__"));
  bool error = false;
  Json score;
  try {
    // The API already decoded the program as Unicode. Only the submitted
    // source goes to the guest compiler, without reinterpreting an encoding
    // comment as a request to transcode its UTF-8 representation.
    auto compiled = Call(Get(fs->builtins, "compile"),
                         {Str(code), Str("<container>"), Str("exec")});
    Ref result(api.PyEval_EvalCode(compiled, globals, globals));
    if (grader) Grade(globals, *grader, &score);
  } catch (const Raised&) {
    Ref exception(api.PyErr_GetRaisedException());
    error = true;
    if (!grader) {
      std::string message = "\n[interpreter output limit]\n";
      if (fs->logged <= kLog - 4096) {
        auto reason = Ref(api.PyObject_Str(exception));
        message = Text(Get(Ref(api.PyObject_Type(exception)), "__name__")) +
                  ": " + Text(Ref(api.PyUnicode_Substring(reason, 0, 1024))) +
                  "\n";
      }
      Call(Get(fs->string_io, "write"), {log, Str(message)});
    }
  }
  if (grader)
    return wire::Object({{"score", score}, {"error", wire::Boolean(error)}});
  auto logs = Text(Call(Get(fs->string_io, "getvalue"), {log}));
  if (logs.size() > kLog + 4096) throw Raised{};
  return wire::Object({{"logs", wire::String(std::move(logs))},
                       {"error", wire::Boolean(error)},
                       {"files", Changes()}});
}
}  // namespace

bool RunIsolatedPython(std::string_view request, std::string* result) {
  try {
    if (!api.Load()) return false;
    // Only fixed standard-library imports are allowed before filesystem
    // isolation. Never inspect a byte of tenant input during this phase.
    for (auto name : {"encodings.ascii",
                      "encodings.cp437",
                      "encodings.utf_8",
                      "base64",
                      "builtins",
                      "collections",
                      "contextlib",
                      "csv",
                      "datetime",
                      "decimal",
                      "errno",
                      "fractions",
                      "hashlib",
                      "io",
                      "itertools",
                      "json",
                      "math",
                      "os",
                      "pathlib",
                      "posixpath",
                      "re",
                      "statistics",
                      "stat",
                      "sys",
                      "zipfile"})
      Import(name);
    if (!EnterNativeDocumentSandbox()) return false;
    Workspace workspace;
    fs = &workspace;
    ScopeExit reset([] { fs = nullptr; });
    Install();
    Json input;
    io::JsonParseLimits limits{64, 512 * 1024, 32 << 20, true};
    if (!io::ParseJson(std::string(request), &input, true, limits) ||
        !input.GetArray("files") || !input.Find("code") ||
        !input.Find("code")->IsString() || !Load(*input.GetArray("files")))
      return false;
    auto* grader = input.Find("grader");
    *result =
        OutputJson(Evaluate(input.Find("code")->str,
                            grader && !grader->IsNull() ? grader : nullptr));
    return !result->empty() && result->size() <= (32u << 20);
  } catch (...) {
    return false;
  }
}
}  // namespace q4t::server::detail
