#include "native_state.h"

#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <charconv>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <stdexcept>

#include "q4t/trace/sha256.h"

namespace q4t::service::native {
namespace fs = std::filesystem;

void Check(bool ok, const char* reason) {
  if (!ok) throw std::runtime_error(reason);
}
uint64_t Number(const std::string& text, uint64_t limit) {
  uint64_t value = 0;
  const auto end = text.data() + text.size();
  auto [ptr, error] = std::from_chars(text.data(), end, value);
  Check(error == std::errc{} && ptr == end && value <= limit,
        "invalid unsigned integer");
  return value;
}
uint64_t Integer(const Json& object, const char* name) {
  uint64_t value = 0;
  Check(w::GetUnsigned(object, name, &value).ok(), "invalid state integer");
  return value;
}
std::string Text(const Json& object, const char* name) {
  auto text = object.GetString(name);
  Check(!text.empty() && text.size() <= 4096 &&
            text.find('\0') == std::string::npos,
        "invalid state string");
  return text;
}
std::string Encode(const Json& value) {
  std::string bytes;
  Check(w::Encode(value, &bytes).ok(), "message too large or invalid");
  return bytes;
}
std::string SystemId(const char* name) {
  std::string value;
  std::ifstream input(std::string("/proc/sys/kernel/random/") + name);
  Check(std::getline(input, value) && value.size() == 36,
        "kernel identity unavailable");
  return value;
}
std::string Hash(const std::string& path) {
  trace::Digest hash;
  Check(fs::is_regular_file(path) && trace::HashFile(path, &hash).ok(),
        "cannot read service input");
  return trace::HexDigest(hash);
}
std::string Digest(const std::string& bytes) {
  return trace::HexDigest(trace::Sha256(
      {reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size()}));
}
bool RecoveryClear(const std::string& path) {
  struct stat info {};
  return lstat((path + ".recovery-required").c_str(), &info) < 0 &&
         errno == ENOENT;
}
uint64_t Now() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
             std::chrono::steady_clock::now().time_since_epoch())
      .count();
}
void Send(int fd, const Json& value) {
  const auto bytes = Encode(value);
  Check(send(fd, bytes.data(), bytes.size(), MSG_NOSIGNAL | MSG_DONTWAIT) ==
            static_cast<ssize_t>(bytes.size()),
        "control channel unavailable");
}
Json Receive(int fd, int timeout_ms) {
  pollfd pfd{fd, POLLIN, 0};
  Check(poll(&pfd, 1, timeout_ms) == 1, "control response timeout");
  std::array<char, w::kMaxFrame> bytes;
  const auto n = recv(fd, bytes.data(), bytes.size(), MSG_TRUNC | MSG_DONTWAIT);
  Json value;
  Check(n > 0 && static_cast<size_t>(n) <= bytes.size() &&
            w::Parse(std::string(bytes.data(), n), &value).ok(),
        "control response lost or invalid");
  return value;
}
void CheckPeer(int fd, ProcessIdentity parent) {
  ucred peer{};
  socklen_t length = sizeof(peer);
  ProcessRecord record;
  Check(getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) == 0 &&
            peer.uid == geteuid() && peer.pid == getppid() &&
            ReadProcess(peer.pid, &record).ok() && record.identity == parent &&
            fs::equivalent("/proc/self/exe",
                           "/proc/" + std::to_string(peer.pid) + "/exe"),
        "lost native Guardian parent");
}

namespace {
void Private(const std::string& directory) {
  struct stat info {};
  Check(fs::canonical(directory) == directory &&
            lstat(directory.c_str(), &info) == 0 && S_ISDIR(info.st_mode) &&
            info.st_uid == geteuid() && (info.st_mode & 07777) == 0700,
        "need the original private state directory");
}
OwnedFd Open(const std::string& path, int flags) {
  OwnedFd fd(
      open(path.c_str(), flags | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600));
  struct stat info {};
  Check(fd.Get() >= 0 && fstat(fd.Get(), &info) == 0 && S_ISREG(info.st_mode) &&
            info.st_uid == geteuid() && info.st_nlink == 1 &&
            (info.st_mode & 07777) == 0600,
        "missing or unsafe service file");
  return fd;
}
Json Read(const std::string& path) {
  auto fd = Open(path, O_RDONLY);
  std::array<char, w::kMaxFrame + 1> buffer;
  auto n = read(fd.Get(), buffer.data(), buffer.size());
  Json envelope;
  Check(
      n > 0 && static_cast<size_t>(n) < buffer.size() &&
          w::Parse(std::string(buffer.data(), n), &envelope).ok() &&
          w::HasKeys(envelope, {"payload", "sha256"}) &&
          Digest(Encode(*envelope.Find("payload"))) == Text(envelope, "sha256"),
      "service state integrity error");
  return *envelope.Find("payload");
}
void Write(const std::string& directory, const char* name, const Json& value) {
  const auto bytes = Encode(w::Object(
      {{"payload", value}, {"sha256", w::String(Digest(Encode(value)))}}));
  OwnedFd dir(open(directory.c_str(), O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
  const auto pending = directory + "/.pending-" + SystemId("uuid");
  auto fd = Open(pending, O_CREAT | O_EXCL | O_WRONLY);
  Check(dir.Get() >= 0 &&
            write(fd.Get(), bytes.data(), bytes.size()) ==
                static_cast<ssize_t>(bytes.size()) &&
            fsync(fd.Get()) == 0 &&
            renameat(AT_FDCWD, pending.c_str(), dir.Get(), name) == 0 &&
            fsync(dir.Get()) == 0,
        "service state commit failed");
}
}  // namespace

void Settings::Verify() const {
  Check(fs::canonical(engine) == engine &&
            fs::canonical(guardian) == guardian &&
            Hash(engine) == engine_hash && Hash(guardian) == guardian_hash &&
            access(engine.c_str(), X_OK) == 0 &&
            access(guardian.c_str(), X_OK) == 0 &&
            fs::canonical(model) == model &&
            Hash(model + "/config.json") == model_hash &&
            fs::canonical(lease) == lease && fs::is_regular_file(lease),
        "native service input changed");
}
Settings Load(const std::string& directory) {
  Private(directory);
  const auto cfg = Read(directory + "/native.json");
  Check(w::HasKeys(cfg, {"format", "directory", "service_id", "engine",
                         "guardian", "model", "lease", "engine_hash",
                         "guardian_hash", "model_hash", "port"}) &&
            Text(cfg, "format") == "q4t-local-v1" &&
            Text(cfg, "directory") == directory,
        "wrong state format or path");
  Settings settings{directory,
                    Text(cfg, "service_id"),
                    Text(cfg, "engine"),
                    Text(cfg, "guardian"),
                    Text(cfg, "model"),
                    Text(cfg, "lease"),
                    Text(cfg, "engine_hash"),
                    Text(cfg, "guardian_hash"),
                    Text(cfg, "model_hash"),
                    Integer(cfg, "port")};
  Check(settings.id.size() == 36 && settings.port >= 1024 &&
            settings.port <= 65535,
        "invalid service identity or port");
  return settings;
}
Settings Initialize(const std::string& directory, const std::string& model,
                    const std::string& lease, uint64_t port) {
  Check(port >= 1024 && port <= 65535, "invalid port");
  const auto engine = fs::canonical("/proc/self/exe");
  const auto guardian = engine.parent_path() / "q4t-guardian";
  const auto root = fs::canonical(model);
  Settings settings{directory,
                    SystemId("uuid"),
                    engine,
                    guardian,
                    root,
                    fs::canonical(lease),
                    Hash(engine),
                    Hash(guardian),
                    Hash(root / "config.json"),
                    port};
  settings.Verify();
  Check(mkdir(directory.c_str(), 0700) == 0, "init needs a new directory");
  Private(directory);
  for (const auto* name : {"guardian.lock", "writer.lock"})
    Open(directory + "/" + name, O_RDWR | O_CREAT | O_EXCL);
  Persist(settings, InitialState(settings));
  Write(directory, "native.json",
        w::Object({{"format", w::String("q4t-local-v1")},
                   {"directory", w::String(directory)},
                   {"service_id", w::String(settings.id)},
                   {"engine", w::String(engine)},
                   {"guardian", w::String(guardian)},
                   {"model", w::String(root)},
                   {"lease", w::String(settings.lease)},
                   {"engine_hash", w::String(settings.engine_hash)},
                   {"guardian_hash", w::String(settings.guardian_hash)},
                   {"model_hash", w::String(settings.model_hash)},
                   {"port", w::Unsigned(port)}}));
  OwnedFd parent(
      open(fs::path(directory).parent_path().c_str(), O_DIRECTORY | O_CLOEXEC));
  Check(parent.Get() >= 0 && fsync(parent.Get()) == 0, "init sync failed");
  return settings;
}
OwnedFd Lock(const Settings& settings, const char* name, bool shared) {
  auto fd = Open(settings.directory + "/" + name, O_RDWR);
  Check(flock(fd.Get(), (shared ? LOCK_SH : LOCK_EX) | LOCK_NB) == 0,
        "service busy or transitioning");
  return fd;
}
Json ReadState(const Settings& settings) {
  auto state = Read(settings.directory + "/native-ledger.json");
  Validate(settings, state);
  return state;
}
void Persist(const Settings& settings, const Json& state) {
  Validate(settings, state);
  Write(settings.directory, "native-ledger.json", state);
}
}  // namespace q4t::service::native
