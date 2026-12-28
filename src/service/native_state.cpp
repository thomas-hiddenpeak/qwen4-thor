#include "native_state.h"

#include "native_access.h"
#include "native_limits.h"
#include "native_resource.h"

#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <cerrno>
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
Json Read(const std::string& path, std::string* identity = nullptr) {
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
  if (identity) {
    // A rollback to identical v1 bytes still creates a new selection.
    struct stat info {};
    Check(fstat(fd.Get(), &info) == 0 && info.st_nlink == 1,
          "selection changed during read");
    *identity =
        Digest(Text(envelope, "sha256") + "/" + std::to_string(info.st_dev) +
               "/" + std::to_string(info.st_ino) + "/" +
               std::to_string(info.st_ctim.tv_sec) + "/" +
               std::to_string(info.st_ctim.tv_nsec));
  }
  return *envelope.Find("payload");
}
std::string Envelope(const Json& value) {
  return Encode(w::Object(
      {{"payload", value}, {"sha256", w::String(Digest(Encode(value)))}}));
}
std::string SelectionBytes(const Json& value) {
  // Linux path bytes may not be valid JSON text. Check the exact bytes the
  // reader will see before creating state or replacing the only selection.
  const auto bytes = Envelope(value);
  Json parsed;
  Check(w::Parse(bytes, &parsed).ok() && Encode(parsed) == bytes,
        "unreadable selection, use UTF-8 paths");
  return bytes;
}
void Write(const std::string& directory, const char* name,
           const std::string& bytes) {
  OwnedFd dir(open(directory.c_str(), O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
  const auto pending = directory + "/.pending-" + SystemId("uuid");
  auto fd = Open(pending, O_CREAT | O_EXCL | O_WRONLY);
  if (dir.Get() < 0 ||
      write(fd.Get(), bytes.data(), bytes.size()) !=
          static_cast<ssize_t>(bytes.size()) ||
      fsync(fd.Get()) != 0 ||
      renameat(AT_FDCWD, pending.c_str(), dir.Get(), name) != 0) {
    unlink(pending.c_str());
    throw std::runtime_error("service state commit failed");
  }
  Check(fsync(dir.Get()) == 0, "service state commit unknown, inspect state");
}

// State is canonical and the object worker opens each path component
// without following links. Never probe auxiliary storage during admission.
bool Outside(const fs::path& path, const fs::path& root) {
  const auto relative = path.lexically_normal().lexically_relative(root);
  return !relative.empty() && *relative.begin() == "..";
}
void SeparateStorage(const Settings& s, const fs::path& root,
                     bool placement = false) {
  Check(Outside(s.directory, root) &&
            (!placement || Outside(root, s.directory)) &&
            ((placement && s.lease.empty()) || Outside(s.lease, root)),
        "keep state and lease outside model directories");
  if (!s.application.IsNull()) {
    const fs::path objects = Text(s.application, "directory");
    Check(Outside(objects, root) && Outside(root, objects.lexically_normal()),
          "keep application storage separate from model directories");
  }
}
void CheckOptionalStorage(const Settings& s, const Json& profile,
                          bool placement = false) {
  if (!profile.IsObject()) return;
  if (profile.Has("directory"))
    SeparateStorage(s, fs::path(Text(profile, "directory")).lexically_normal(),
                    placement);
  for (const auto& field : profile.object)
    CheckOptionalStorage(s, field.second, placement);
}
}  // namespace

void CheckModelPlacement(const Settings& s) {
  SeparateStorage(s, s.model, true);
  CheckOptionalStorage(s, s.models, true);
}

std::string ControlIdentity(const Settings& settings) {
  if (settings.resource.IsNull()) return {};
  const auto lock = Open(settings.directory + "/guardian.lock", O_RDWR);
  struct stat info {};
  Check(fstat(lock.Get(), &info) == 0, "cannot identify instance lock");
  return Digest(Encode(w::Object({
      {"directory", w::String(settings.directory)},
      {"device", w::Unsigned(info.st_dev)},
      {"inode", w::Unsigned(info.st_ino)},
      {"binding", w::String(resources::Validate(settings.resource).binding_sha256)},
  })));
}

void Settings::Verify() const {
  Check(PolicyIdentity(*this) == policy_sha256, "native client policy changed");
  if (!ingress_path.empty()) VerifyIngress(*this);
  if (!inventory.IsNull()) {
    SeparateStorage(*this, model);
    CheckOptionalStorage(*this, models);
    Check(fs::canonical(model) == model &&
              Encode(ModelInventory(model)) == Encode(inventory),
          "main model inventory changed");
  }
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
namespace {
Settings DecodeLocal(const std::string& directory, const Json& cfg) {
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
Settings DecodeInventory(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-inventory-v1")
    return DecodeLocal(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "local", "inventory"}),
        "invalid inventory binding");
  auto settings = DecodeLocal(directory, *cfg.Find("local"));
  settings.inventory = *cfg.Find("inventory");
  CheckModelInventory(settings.inventory);
  return settings;
}
Settings DecodeCapacity(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-capacity-v1")
    return DecodeInventory(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "local", "capacity"}),
        "invalid native capacity state");
  auto settings = DecodeInventory(directory, *cfg.Find("local"));
  const auto& capacity = *cfg.Find("capacity");
  settings.capacity = NormalizeCapacity(capacity);
  Check(Encode(capacity) == Encode(settings.capacity),
        "native capacity must be fully resolved");
  return settings;
}
Settings DecodeApplication(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-application-v1")
    return DecodeCapacity(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "base", "application"}),
        "invalid application state");
  auto settings = DecodeCapacity(directory, *cfg.Find("base"));
  const auto& saved = *cfg.Find("application");
  settings.application = NormalizeApplication(saved, directory);
  Check(Encode(saved) == Encode(settings.application),
        "application state must be fully resolved");
  return settings;
}
Settings DecodeProfile(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-models-v1")
    return DecodeApplication(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "base", "models"}), "invalid model profile");
  auto s = DecodeApplication(directory, *cfg.Find("base"));
  const auto& profile = *cfg.Find("models");
  s.models = NormalizeModels(profile);
  Check(Encode(profile) == Encode(s.models),
        "model profile not fully resolved");
  return s;
}
Settings DecodeClients(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-clients-v1")
    return DecodeProfile(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "profile", "path", "sha256"}),
        "invalid native client policy state");
  auto s = DecodeProfile(directory, *cfg.Find("profile"));
  s.policy_path = Text(cfg, "path");
  s.policy_sha256 = Text(cfg, "sha256");
  Check(fs::path(s.policy_path).is_absolute() &&
            s.policy_path.find('\0') == std::string::npos &&
            s.policy_sha256.size() == 64 &&
            s.policy_sha256.find_first_not_of("0123456789abcdef") ==
                std::string::npos,
        "invalid native client policy pin");
  return s;
}
Settings DecodeBase(const std::string& directory, const Json& cfg) {
  const auto format = cfg.GetString("format");
  const bool limits = format == "q4t-local-ingress-v3";
  const bool managed = limits || format == "q4t-local-ingress-v2";
  if (!managed && format != "q4t-local-ingress-v1")
    return DecodeClients(directory, cfg);
  Check(managed ? w::HasKeys(cfg, {"format", "clients", "path", "sha256",
                                   "operations", "access_id",
                                   "internal_key_hash", "ingress_binary_hash"})
                : w::HasKeys(cfg, {"format", "clients", "path", "sha256",
                                   "operations"}),
        "invalid native ingress state");
  auto s = DecodeClients(directory, *cfg.Find("clients"));
  s.managed_limits = limits;
  if (managed) {
    s.access_id = Text(cfg, "access_id");
    s.internal_key_hash = Text(cfg, "internal_key_hash");
    s.ingress_binary_hash = Text(cfg, "ingress_binary_hash");
    Check(AccessUuid(s.access_id) && AccessHash(s.internal_key_hash) &&
              AccessHash(s.ingress_binary_hash),
          "invalid access identity");
  }
  s.ingress_path = Text(cfg, "path");
  s.ingress_sha256 = Text(cfg, "sha256");
  s.operations = Integer(cfg, "operations");
  Check(!s.policy_path.empty() && fs::path(s.ingress_path).is_absolute() &&
            s.operations >= 1024 && s.operations <= 65535 &&
            s.operations != s.port && s.ingress_sha256.size() == 64 &&
            s.ingress_sha256.find_first_not_of("0123456789abcdef") ==
                std::string::npos,
        "invalid native ingress pin");
  return s;
}
Json EncodeCapacity(const Settings& s) {
  auto local = w::Object({{"format", w::String("q4t-local-v1")},
                          {"directory", w::String(s.directory)},
                          {"service_id", w::String(s.id)},
                          {"engine", w::String(s.engine)},
                          {"guardian", w::String(s.guardian)},
                          {"model", w::String(s.model)},
                          {"lease", w::String(s.lease)},
                          {"engine_hash", w::String(s.engine_hash)},
                          {"guardian_hash", w::String(s.guardian_hash)},
                          {"model_hash", w::String(s.model_hash)},
                          {"port", w::Unsigned(s.port)}});
  if (!s.inventory.IsNull())
    local = w::Object({{"format", w::String("q4t-local-inventory-v1")},
                       {"local", local},
                       {"inventory", s.inventory}});
  if (s.capacity.IsNull()) return local;
  return w::Object({{"format", w::String("q4t-local-capacity-v1")},
                    {"local", local},
                    {"capacity", s.capacity}});
}
Json EncodeApplication(const Settings& s) {
  if (s.application.IsNull()) return EncodeCapacity(s);
  return w::Object({{"format", w::String("q4t-local-application-v1")},
                    {"base", EncodeCapacity(s)},
                    {"application", s.application}});
}
Json EncodeProfile(const Settings& s) {
  if (s.models.IsNull()) return EncodeApplication(s);
  return w::Object({{"format", w::String("q4t-local-models-v1")},
                    {"base", EncodeApplication(s)},
                    {"models", s.models}});
}
Json EncodeClients(const Settings& s) {
  if (s.policy_path.empty()) return EncodeProfile(s);
  return w::Object({{"format", w::String("q4t-local-clients-v1")},
                    {"profile", EncodeProfile(s)},
                    {"path", w::String(s.policy_path)},
                    {"sha256", w::String(s.policy_sha256)}});
}
Settings DecodeRelease(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-release-v1")
    return DecodeBase(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "profile", "gateway_sha256"}),
        "invalid release format");
  auto s = DecodeBase(directory, *cfg.Find("profile"));
  s.release_ingress_hash = Text(cfg, "gateway_sha256");
  Check(!s.ingress_path.empty() && AccessHash(s.release_ingress_hash),
        "invalid release gateway");
  return s;
}
Json EncodeRelease(const Settings& s) {
  if (s.ingress_path.empty()) return EncodeClients(s);
  const bool managed = !s.access_id.empty();
  auto value =
      w::Object({{"format", w::String(s.managed_limits ? "q4t-local-ingress-v3"
                                      : managed        ? "q4t-local-ingress-v2"
                                                : "q4t-local-ingress-v1")},
                 {"clients", EncodeClients(s)},
                 {"path", w::String(s.ingress_path)},
                 {"sha256", w::String(s.ingress_sha256)},
                 {"operations", w::Unsigned(s.operations)}});
  if (managed) {
    value.object.emplace_back("access_id", w::String(s.access_id));
    value.object.emplace_back("internal_key_hash",
                              w::String(s.internal_key_hash));
    value.object.emplace_back("ingress_binary_hash",
                              w::String(s.ingress_binary_hash));
  }
  if (!s.release_ingress_hash.empty())
    return w::Object({{"format", w::String("q4t-local-release-v1")},
                      {"profile", std::move(value)},
                      {"gateway_sha256", w::String(s.release_ingress_hash)}});
  return value;
}
Settings DecodeSettings(const std::string& directory, const Json& cfg) {
  if (cfg.GetString("format") != "q4t-local-resource-v1")
    return DecodeRelease(directory, cfg);
  Check(w::HasKeys(cfg, {"format", "profile", "binding"}),
        "invalid service resource state");
  auto s = DecodeRelease(directory, *cfg.Find("profile"));
  s.resource = *cfg.Find("binding");
  resources::Validate(s.resource);
  Check(Text(*s.resource.Find("publication"), "service_id") == s.id,
        "resource service identity mismatch");
  return s;
}

Json EncodeSettings(const Settings& s) {
  if (s.resource.IsNull()) return EncodeRelease(s);
  return w::Object({{"format", w::String("q4t-local-resource-v1")},
                    {"profile", EncodeRelease(s)},
                    {"binding", s.resource}});
}

Json DescribePair(const Settings& s) {
  auto programs = w::Object({{"engine", w::String(s.engine)},
                             {"guardian", w::String(s.guardian)},
                             {"engine_sha256", w::String(s.engine_hash)},
                             {"guardian_sha256", w::String(s.guardian_hash)}});
  if (!s.ingress_path.empty()) {
    programs.object.emplace_back(
        "gateway_source",
        w::String(s.release_ingress_hash.empty() ? "configuration"
                                                 : "release"));
    if (!s.GatewayHash().empty())
      programs.object.emplace_back("gateway_sha256",
                                   w::String(s.GatewayHash()));
  }
  return programs;
}

// Keep the content receipt immutable across upgrades and rollbacks. Both
// program selections still use their original, backwards-readable formats.
constexpr auto kContentReceipt = "model-content.json";
Json Receipt(const Settings& s, const Json& content) {
  CheckModelContent(content);
  Check(Integer(content, "files") == Integer(s.inventory, "model_assets"),
        "model asset count changed");
  return w::Object(
      {{"format", w::String("q4t-local-model-content-v1")},
       {"service_id", w::String(s.id)},
       {"metadata_sha256", w::String(Text(s.inventory, "model_files_sha256"))},
       {"content", content}});
}

Json PinnedContent(const Settings& s) {
  auto record = Read(s.directory + "/" + kContentReceipt);
  const auto* content = record.Find("content");
  Check(content && Encode(Receipt(s, *content)) == Encode(record),
        "model receipt differs from service");
  return *content;
}

void CheckPair(const Settings& a, const Settings& b) {
  Check(
      a.id == b.id && a.model == b.model && a.model_hash == b.model_hash &&
          Encode(a.inventory) == Encode(b.inventory) &&
          Encode(a.resource) == Encode(b.resource) &&
          a.lease == b.lease && a.port == b.port &&
          a.ingress_path == b.ingress_path &&
          a.ingress_sha256 == b.ingress_sha256 && a.access_id == b.access_id &&
          a.managed_limits == b.managed_limits &&
          a.internal_key_hash == b.internal_key_hash &&
          a.ingress_binary_hash == b.ingress_binary_hash &&
          (b.release_ingress_hash.empty() || !a.release_ingress_hash.empty()) &&
          a.operations == b.operations && a.policy_path == b.policy_path &&
          a.policy_sha256 == b.policy_sha256 &&
          Encode(a.models) == Encode(b.models) &&
          Encode(a.application) == Encode(b.application) &&
          Encode(a.capacity) == Encode(b.capacity) && a.engine != b.engine &&
          a.guardian != b.guardian &&
          fs::path(a.engine).parent_path() / "q4t-guardian" == a.guardian &&
          fs::path(b.engine).parent_path() / "q4t-guardian" == b.guardian,
      "incompatible native service selections");
}
}  // namespace

Selection ReadSelection(const std::string& directory) {
  Private(directory);
  Selection result;
  const auto cfg = Read(directory + "/native.json", &result.id);
  if (cfg.GetString("format") == "q4t-local-v2") {
    Check(w::HasKeys(cfg, {"format", "active", "previous"}),
          "invalid selection format");
    result.active = DecodeSettings(directory, *cfg.Find("active"));
    result.previous = *cfg.Find("previous");
    CheckPair(result.active, DecodeSettings(directory, result.previous));
  } else {
    result.active = DecodeSettings(directory, cfg);
  }
  return result;
}

Settings Load(const std::string& directory) {
  return ReadSelection(directory).active;
}

Json DescribeSelection(const Selection& selection) {
  const auto& s = selection.active;
  Json previous;
  if (!selection.previous.IsNull())
    previous = DescribePair(DecodeSettings(s.directory, selection.previous));
  auto result = w::Object({{"service_id", w::String(s.id)},
                           {"selection", w::String(selection.id)},
                           {"active", DescribePair(s)},
                           {"previous", previous}});
  if (!s.resource.IsNull())
    result.object.emplace_back(
        "initial_resource_sha256",
        w::String(resources::Validate(s.resource).binding_sha256));
  result.object.emplace_back("model_inventory", s.inventory);
  if (!s.inventory.IsNull() &&
      fs::symlink_status(s.directory + "/" + kContentReceipt).type() !=
          fs::file_type::not_found)
    result.object.emplace_back("model_content", PinnedContent(s));
  if (!s.models.IsNull())
    result.object.emplace_back("model_profile", DescribeModels(s.models));
  if (!s.application.IsNull())
    result.object.emplace_back("application_state",
                               DescribeApplication(s.application));
  if (!s.capacity.IsNull()) result.object.emplace_back("capacity", s.capacity);
  if (!s.ingress_path.empty()) {
    result.object.emplace_back("ingress_sha256", w::String(s.ingress_sha256));
    result.object.emplace_back("operations_port", w::Unsigned(s.operations));
    result.object.emplace_back("managed_limits", w::Boolean(s.managed_limits));
    result.object.emplace_back("managed_access",
                               w::Boolean(!s.access_id.empty()));
  }
  if (!s.policy_path.empty())
    result.object.emplace_back("client_policy_sha256",
                               w::String(s.policy_sha256));
  return result;
}

Selection RebindModel(const std::string& directory, const std::string& expected,
                      const std::string& model, const Json& models) {
  const auto observed = Load(directory);
  auto instance = LockInstance(observed, InstanceAction::kSwitch);
  auto writer = Lock(observed, "writer.lock");
  const auto current = ReadSelection(directory);
  const auto& s = current.active;
  Check(current.id == expected && !s.inventory.IsNull() &&
            fs::equivalent(s.engine, "/proc/self/exe"),
        "need selected program, current selection and pinned inventory");
  const auto ledger = ReadState(s);
  Check(Text(ledger, "desired") == "STOPPED", "stop before rebinding model");
  for (const auto& slot : ledger.Find("active")->object)
    Check(slot.second.IsNull(), "unfinished grant requires reconciliation");
  auto placement = s;
  placement.model = model;
  if (!models.IsNull()) placement.models = models;
  CheckModelPlacement(placement);
  if (!models.IsNull())
    Check(Encode(DescribeModels(models)) == Encode(DescribeModels(s.models)),
          "rebind cannot change auxiliary models, aliases or limits");
  const bool enroll =
      fs::symlink_status(directory + "/" + kContentReceipt).type() ==
      fs::file_type::not_found;
  Json reference;
  if (enroll) {
    // Legacy installations have no content digest. Never learn it from
    // an unverified replacement or trust configuration JSON alone.
    s.Verify();
    const auto old = MeasureModel(s.model);
    Check(Encode(old.inventory) == Encode(s.inventory), "source model changed");
    reference = old.content;
  } else {
    reference = PinnedContent(s);
  }
  const auto proof = MeasureModel(model);
  Check(Encode(reference) == Encode(proof.content) &&
            Text(s.inventory, "model_files_sha256") ==
                Text(proof.inventory, "model_files_sha256"),
        "replacement differs from enrolled model");
  auto relocate = [&](Settings next) {
    next.model = model;
    next.inventory = proof.inventory;
    if (!models.IsNull()) next.models = models;
    next.Verify();
    return EncodeSettings(next);
  };
  auto target = relocate(s);
  if (!current.previous.IsNull())
    target = w::Object(
        {{"format", w::String("q4t-local-v2")},
         {"active", target},
         {"previous", relocate(DecodeSettings(directory, current.previous))}});
  const auto bytes = SelectionBytes(target);
  Check(ReadSelection(directory).id == expected, "selection changed");
  if (enroll)
    Write(directory, kContentReceipt, SelectionBytes(Receipt(s, reference)));
  Check(Encode(PinnedContent(s)) == Encode(reference) &&
            Encode(ModelInventory(model)) == Encode(proof.inventory) &&
            ReadSelection(directory).id == expected,
        "binding changed before commit");
  // One durable rename updates both paths. Do not reset any fault budget.
  Write(directory, "native.json", bytes);
  return ReadSelection(directory);
}

Selection SwitchSelection(const std::string& directory,
                          const std::string& expected,
                          const std::string& engine_sha,
                          const std::string& guardian_sha, bool rollback,
                          const std::string& ingress_sha, bool supports_tls) {
  const auto observed = Load(directory);
  auto instance = LockInstance(observed, InstanceAction::kSwitch);
  auto writer = Lock(observed, "writer.lock");
  const auto current = ReadSelection(directory);
  Check(current.id == expected, "stale native selection, read version-status");
  const auto& s = current.active;
  const auto ledger = ReadState(s);
  Check(Text(ledger, "desired") == "STOPPED", "stop service before switching");
  for (const auto& slot : ledger.Find("active")->object)
    Check(slot.second.IsNull(), "unfinished grant requires reconciliation");
  Json target;
  if (rollback) {
    Check(!current.previous.IsNull(), "no retained native release");
    // A damaged active pair must not block a return to an intact previous one.
    DecodeSettings(directory, current.previous).Verify();
    target = current.previous;
  } else {
    s.Verify();
    Settings next = s;
    const auto engine = fs::canonical("/proc/self/exe");
    next.engine = engine;
    next.guardian = engine.parent_path() / "q4t-guardian";
    next.engine_hash = engine_sha;
    next.guardian_hash = guardian_sha;
    Check(!ingress_sha.empty() || s.release_ingress_hash.empty(),
          "release gateway digest required");
    if (!ingress_sha.empty()) {
      Check(!s.ingress_path.empty() && AccessHash(ingress_sha),
            "existing ingress and valid digest required");
      next.release_ingress_hash = ingress_sha;
      CheckIngressUpgrade(s, next, supports_tls);
      if (!s.access_id.empty()) {
        const auto access = ReadAccess(s);
        if (s.managed_limits) CheckLimitSlots(s, access.clients, false);
      }
    }
    CheckPair(next, s);
    next.Verify();
    Check(fs::equivalent("/proc/self/exe", next.engine) &&
              !fs::equivalent(s.engine, next.engine) &&
              !fs::equivalent(s.guardian, next.guardian) &&
              !fs::equivalent(s.engine, next.guardian) &&
              !fs::equivalent(s.guardian, next.engine),
          "install a separate native pair");
    target = w::Object({{"format", w::String("q4t-local-v2")},
                        {"active", EncodeSettings(next)},
                        {"previous", EncodeSettings(s)}});
  }
  Check(ReadSelection(directory).id == expected, "selection changed");
  Write(directory, "native.json", SelectionBytes(target));
  try {
    return ReadSelection(directory);
  } catch (...) {
    throw std::runtime_error("selection commit unknown, read version-status");
  }
}

Settings Initialize(const std::string& directory, const std::string& model,
                    const std::string& lease, uint64_t port,
                    const std::string& guardian_sha, const Json& capacity,
                    const std::string& client_policy,
                    const std::string& ingress,
                    const std::string& application_file,
                    const std::string& models_file, IngressBuild build,
                    const Json& resource) {
  Check(port >= 1024 && port <= 65535, "invalid port");
  const auto engine = fs::canonical("/proc/self/exe");
  const auto guardian = engine.parent_path() / "q4t-guardian";
  const auto root = fs::canonical(model);
  Check(fs::weakly_canonical(directory) == directory,
        "use a canonical path for the native state directory");
  const auto proof = MeasureModel(root);
  Settings settings{directory,
                    SystemId("uuid"),
                    engine,
                    guardian,
                    root,
                    fs::canonical(lease),
                    Hash("/proc/self/exe"),
                    guardian_sha,
                    Hash(root / "config.json"),
                    port,
                    capacity};
  settings.inventory = proof.inventory;
  if (!resource.IsNull()) {
    resources::Validate(resource);
    settings.resource = resource;
    settings.id = Text(*resource.Find("publication"), "service_id");
  }
  if (!models_file.empty())
    settings.models = NormalizeModels(ReadNativeProfile(models_file));
  if (!application_file.empty())
    settings.application =
        NormalizeApplication(ReadNativeProfile(application_file), directory);
  if (!client_policy.empty()) {
    settings.policy_path = fs::absolute(client_policy).lexically_normal();
    Check(fs::canonical(client_policy) == settings.policy_path,
          "expected a canonical private client policy file");
    settings.policy_sha256 = PolicyIdentity(settings);
  }
  if (!ingress.empty()) PinIngress(settings, ingress, build);
  settings.Verify();
  const auto config = SelectionBytes(EncodeSettings(settings));
  Check(mkdir(directory.c_str(), 0700) == 0, "init needs a new directory");
  Private(directory);
  for (const auto* name : {"guardian.lock", "writer.lock"})
    Open(directory + "/" + name, O_RDWR | O_CREAT | O_EXCL);
  if (!settings.access_id.empty()) {
    Open(directory + "/access.lock", O_RDWR | O_CREAT | O_EXCL);
    InitializeAccess(settings);
    if (settings.managed_limits) {
      Open(directory + "/limits.lock", O_RDWR | O_CREAT | O_EXCL);
      InitializeLimits(settings);
    }
  }
  Persist(settings, InitialState(settings));
  Write(directory, kContentReceipt,
        SelectionBytes(Receipt(settings, proof.content)));
  Write(directory, "native.json", config);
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
OwnedFd LockInstance(const Settings& settings, InstanceAction action) {
  // The existing flock remains the proof of ownership passed to Guardian.
  // On local Linux filesystems an independent OFD record lock lets a single
  // launcher reserve the transition while old shared observations finish.
  constexpr char kBusy[] = "service busy or transitioning";
  auto fd = Open(settings.directory + "/guardian.lock", O_RDWR);
  struct flock intent {};
  intent.l_whence = SEEK_SET;
  intent.l_len = 1;
  if (action == InstanceAction::kObserve || action == InstanceAction::kStop) {
    intent.l_type = F_RDLCK;
    Check(flock(fd.Get(), LOCK_SH | LOCK_NB) == 0, kBusy);
    if (action == InstanceAction::kStop) {
      // A confirmed offline stop must never be overtaken by a waiting start.
      Check(fcntl(fd.Get(), F_OFD_SETLK, &intent) == 0, kBusy);
    } else {
      // Observe without reserving the transition. A launch starting after
      // this check waits for our shared flock before reading the ledger.
      Check(fcntl(fd.Get(), F_OFD_GETLK, &intent) == 0 &&
                intent.l_type == F_UNLCK,
            kBusy);
    }
    return fd;
  }
  intent.l_type = F_WRLCK;
  Check(fcntl(fd.Get(), F_OFD_SETLK, &intent) == 0, kBusy);
  const auto deadline = Now() + 250'000'000ULL;
  while (flock(fd.Get(), LOCK_EX | LOCK_NB) != 0) {
    // Never queue behind an exclusive owner, even from an older release.
    Check(errno == EWOULDBLOCK && action == InstanceAction::kLaunch &&
              flock(fd.Get(), LOCK_SH | LOCK_NB) == 0 && Now() < deadline,
          kBusy);
    usleep(1'000);
    Check(Now() < deadline, kBusy);
  }
  // Guardian verifies exactly one whole-file flock on the inherited fd.
  // Release only the transition reservation, never the instance lock.
  intent.l_type = F_UNLCK;
  Check(fcntl(fd.Get(), F_OFD_SETLK, &intent) == 0, kBusy);
  return fd;
}
void WriteLimitsRecord(const Settings& s, const Json& value) {
  Private(s.directory);
  Write(s.directory, "native-limits.json", Envelope(value));
}
void WriteAccessRecord(const Settings& settings, const std::string& data) {
  Private(settings.directory);
  Write(settings.directory, "native-access.json", data);
}
Json ReadUsageRecord(const Settings& settings) {
  Private(settings.directory);
  return Read(settings.directory + "/native-usage.json");
}
void WriteUsageRecord(const Settings& settings, const Json& record) {
  Private(settings.directory);
  Write(settings.directory, "native-usage.json", Envelope(record));
}
Json ReadState(const Settings& settings) {
  auto state = Read(settings.directory + "/native-ledger.json");
  Validate(settings, state);
  return state;
}
void Persist(const Settings& settings, const Json& state) {
  Validate(settings, state);
  Write(settings.directory, "native-ledger.json", Envelope(state));
}
}  // namespace q4t::service::native
