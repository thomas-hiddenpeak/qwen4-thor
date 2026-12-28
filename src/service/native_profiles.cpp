// Offline verification of previously approved managed recovery pairs. The
// trust anchor is an external manifest digest, never the package's own claim.
// No package command is executed and this check cannot issue launch permits.
#include "native_selection.h"

#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <filesystem>
#include <map>
#include <set>
#include <stdexcept>
#include <string_view>

#include "native_access.h"
#include "native_approval.h"
#include "native_managed_model.h"
#include "q4t/server/client_policy.h"
#include "q4t/trace/sha256.h"
#include "native_package_format.h"

namespace q4t::service::native {
namespace profiles {
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr size_t kMiB = 1 << 20;
constexpr auto kChanged = "recovery package changed during verification";
constexpr auto kInvalid = "invalid recovery package input";
constexpr int kRead = O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK;

const Json& Member(const Json& j, const char* key) {
  auto* value = j.Find(key);
  Check(value, "incomplete recovery profile");
  return *value;
}

bool Flag(const Json& j, const char* key) {
  auto& value = Member(j, key);
  Check(value.IsBool(), "invalid recovery flag");
  return value.boolean;
}

std::string Sha(const Json& j, const char* key) {
  auto s = Text(j, key);
  Check(AccessHash(s), "invalid recovery digest");
  return s;
}

// Preserve number spellings from the ledger writer, including exact inode
// timestamps. Only the selected subtrees of strict JSON are serialized.
void Append(const Json& j, std::string& out) {
  if (j.IsString()) {
    out += QuoteLedgerString(j.str);
  } else if (j.IsArray()) {
    out += '[';
    for (size_t i = 0; i < j.array.size(); ++i) {
      if (i) out += ',';
      Append(j.array[i], out);
    }
    out += ']';
  } else if (j.IsObject()) {
    std::map<std::string_view, const Json*> sorted;
    for (const auto& [key, value] : j.object) sorted.emplace(key, &value);
    Check(sorted.size() == j.object.size(), "duplicate recovery field");
    out += '{';
    for (auto it = sorted.begin(); it != sorted.end(); ++it) {
      if (it != sorted.begin()) out += ',';
      out += QuoteLedgerString(std::string(it->first)) + ':';
      Append(*it->second, out);
    }
    out += '}';
  } else if (j.IsNumber()) {
    Check(!j.str.empty(), "missing exact number");
    out += j.str;
  } else {
    out += j.IsNull() ? "null" : j.boolean ? "true" : "false";
  }
  Check(out.size() <= 2 * kMiB, "recovery metadata exceeds byte limit");
}

std::string Canonical(const Json& j) {
  std::string bytes;
  Append(j, bytes);
  return bytes;
}

void Same(const Json& a, const Json& b) {
  Check(Canonical(a) == Canonical(b), "recovery binding differs");
}

void Remove(Json& j, std::string_view key) {
  Check(std::erase_if(j.object, [&](auto& e) { return e.first == key; }) == 1,
        "missing qualified field");
}

OwnedFd Directory(const std::string& path) {
  const std::filesystem::path p(path);
  Check(p.is_absolute() && path.find('\0') == std::string::npos &&
            p.lexically_normal().string() == path && !p.filename().empty() &&
            path.size() <= 4096,
        "expected absolute canonical directory");
  // A service user only needs traversal permission above the named root.
  // Keep the read requirement on the final directory and reject symlinks
  // at every component, including ancestors.
  constexpr auto walk = O_PATH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
  OwnedFd dir(open("/", walk));
  for (const auto& part : p.relative_path()) {
    dir.Reset(openat(dir.Get(), part.c_str(), walk));
    Check(dir.Get() >= 0, "recovery directory unavailable");
  }
  dir.Reset(openat(dir.Get(), ".", kRead | O_DIRECTORY));
  Check(dir.Get() >= 0, "recovery directory unavailable");
  return dir;
}

bool SameFile(const struct stat& a, const struct stat& b) {
  return a.st_dev == b.st_dev && a.st_ino == b.st_ino &&
         a.st_size == b.st_size && a.st_mode == b.st_mode &&
         a.st_ctim.tv_sec == b.st_ctim.tv_sec &&
         a.st_ctim.tv_nsec == b.st_ctim.tv_nsec &&
         a.st_mtim.tv_sec == b.st_mtim.tv_sec &&
         a.st_mtim.tv_nsec == b.st_mtim.tv_nsec;
}

void VerifyFile(int fd, const struct stat& start, const std::string& sha,
                size_t limit, std::string* raw) {
  Check(start.st_size > 0 && uint64_t(start.st_size) <= limit &&
            (raw || (start.st_mode & S_IXUSR)),
        kInvalid);
  trace::Sha256Stream hash(start.st_size);
  std::array<uint8_t, 65536> buffer;
  for (;;) {
    const auto n = read(fd, buffer.data(), buffer.size());
    if (n < 0 && errno == EINTR) continue;
    Check(n >= 0, kInvalid);
    if (n == 0) break;
    Check(hash.Add({buffer.data(), size_t(n)}).ok(), kChanged);
    if (raw) raw->append(reinterpret_cast<char*>(buffer.data()), n);
  }
  struct stat end {};
  Check(fstat(fd, &end) == 0 && SameFile(start, end) &&
            hash.bytes() == uint64_t(start.st_size),
        kChanged);
  Check(trace::HexDigest(hash.Snapshot()) == sha,
        "recovery file differs from approved digest");
}

void VerifyImage(int fd, const struct stat& start, const std::string& sha) {
  unsigned char magic[4]{};
  Check((start.st_mode & 07777) == 0700 && start.st_nlink == 1 &&
            pread(fd, magic, 4, 0) == 4 && magic[0] == 127 && magic[1] == 'E' &&
            magic[2] == 'L' && magic[3] == 'F',
        kInvalid);
  VerifyFile(fd, start, sha, 64 * kMiB, nullptr);
}

struct Entry {
  int parent;
  std::string name;
  struct stat info;
};

// Each child name is a fixed single component. Keep the three directory
// descriptors alive and check the bindings again after reading both records.
class Package {
 public:
  explicit Package(const std::string& path) : root(Directory(path)) {
    Check(fstat(root.Get(), &identity_) == 0 && Safe(identity_), kInvalid);
    engine = Open(root.Get(), "engine", true);
    bin = Open(root.Get(), "bin", true);
  }
  void Finish(const std::string& path) const {
    struct stat observed {};
    Check(fstat(Directory(path).Get(), &observed) == 0 &&
              SameFile(identity_, observed),
          kChanged);
    for (const auto& entry : entries_)
      Check(fstatat(entry.parent, entry.name.c_str(), &observed,
                    AT_SYMLINK_NOFOLLOW) == 0 &&
                SameFile(entry.info, observed),
            kChanged);
  }

  Json Read(int dir, const std::string& name, const std::string& sha,
            bool evidence = false) {
    std::string raw;
    Verify(dir, name, sha, evidence ? 8 * kMiB : 2 * kMiB, &raw);
    io::JsonParseLimits limits;
    // The reviewed business source chain exceeds 128 nested containers.
    // Only discarded history may exceed the usual metadata depth.
    if (evidence) limits.max_depth = 256;
    limits.max_values = 1 << 20;
    limits.max_string_bytes = raw.size();
    limits.reject_duplicate_keys = true;
    Json parsed;
    auto retain = [evidence](std::span<const std::string_view> path) {
      Check(path.size() <= 64, "recovery metadata depth limit");
      if (!evidence || path.size() < 2) return true;
      if (path[0] == "reused_business") return path[1] == "format";
      if (path[0] != "business") return true;
      if (path[1] != "live") return false;
      return path.size() == 2 || path[2] == "workers" ||
             path[2] == "evidence_sha256" || path[2] == "acceptance_sha256";
    };
    Check(io::ParseJsonProjection(raw, &parsed, retain, limits).ok() &&
              parsed.IsObject(),
          "invalid recovery JSON");
    return parsed;
  }

  void Binary(int dir, const std::string& name, const std::string& sha) {
    Verify(dir, name, sha, 512 * kMiB, nullptr);
  }

  void NativeFiles(const Json& service, const Json& payload) {
    // This layout is closed. There is no interpreter, script tree or
    // executable selected by an arbitrary pathname in package metadata.
    auto images = package::Binding(service, payload);
    const auto& files = Member(service, "files");
    const auto& binaries = Member(payload, "files");
    Same(images,
         Read(root.Get(), "images.json", Sha(service, "images_sha256")));
    const auto exact = [&](int dir, std::set<std::string> expected) {
      DIR* entries = fdopendir(openat(dir, ".", kRead | O_DIRECTORY));
      Check(entries, kInvalid);
      auto close = [](DIR* d) { closedir(d); };
      std::unique_ptr<DIR, decltype(close)> handle(entries, close);
      for (;;) {
        errno = 0;
        auto* row = readdir(entries);
        if (!row) {
          Check(!errno && expected.empty(), kInvalid);
          break;
        }
        const std::string name = row->d_name;
        if (name != "." && name != "..")
          Check(expected.erase(name) == 1, kInvalid);
      }
    };
    exact(root.Get(), {"bin", "engine", "manifest.json", "images.json",
                       "profile-primary.json", "profile-light.json",
                       "gateway-policy.json"});
    exact(bin.Get(), {package::kControl.begin(), package::kControl.end()});
    std::set<std::string> expected{"manifest.json"};
    for (const auto& [key, digest] : binaries.object) expected.insert(key);
    exact(engine.Get(), expected);
    const auto image = [&](int dir, const char* name,
                           const std::string& digest) {
      auto fd = Open(dir, name, false);
      VerifyImage(fd.Get(), entries_.back().info, digest);
    };
    for (auto name : package::kControl)
      image(bin.Get(), name, Sha(files, (std::string("bin/") + name).c_str()));
    image(engine.Get(), "q4t", Sha(binaries, "q4t"));
    for (auto name : package::kLive)
      image(engine.Get(), name, Sha(binaries, name));
  }

  Json GatewayPolicy(const std::string& sha) {
    auto policy = Read(root.Get(), "gateway-policy.json", sha);
    const auto& info = entries_.back().info;
    Check(
        info.st_nlink == 1 && !(info.st_mode & 0077) && info.st_size <= 131072,
        kInvalid);
    return policy;
  }

  std::string PolicyFile(const std::string& name, const std::string& sha) {
    std::string bytes;
    auto fd = Open(engine.Get(), name, false);
    const auto& info = entries_.back().info;
    Check(info.st_nlink == 1 && !(info.st_mode & 0077), kInvalid);
    VerifyFile(fd.Get(), info, sha, server::kClientPolicyBytes, &bytes);
    return bytes;
  }

  OwnedFd root, engine, bin;

 private:
  static bool Safe(const struct stat& info) {
    return info.st_uid == geteuid() && !(info.st_mode & (S_IWGRP | S_IWOTH));
  }
  OwnedFd Open(int parent, const std::string& name, bool directory) {
    OwnedFd fd(
        openat(parent, name.c_str(), kRead | (directory ? O_DIRECTORY : 0)));
    Entry entry{parent, name, {}};
    Check(fd.Get() >= 0 && fstat(fd.Get(), &entry.info) == 0 &&
              Safe(entry.info) && (directory || S_ISREG(entry.info.st_mode)),
          kInvalid);
    entries_.push_back(entry);
    return fd;
  }
  void Verify(int dir, const std::string& name, const std::string& sha,
              size_t limit, std::string* raw) {
    auto fd = Open(dir, name, false);
    VerifyFile(fd.Get(), entries_.back().info, sha, limit, raw);
  }
  struct stat identity_ {};
  std::vector<Entry> entries_;
};

void Policy(const Json& config) {
  struct Limit {
    const char* field;
    uint64_t low, high;
  };
  constexpr Limit limits[] = {{"version", 1, 1},
                              {"degrade_below_mib", 2048, 65536},
                              {"recover_above_mib", 2049, 131072},
                              {"pressure_seconds", 2, 300},
                              {"recovery_seconds", 30, 1800},
                              {"minimum_light_seconds", 60, 86400},
                              {"cooldown_seconds", 60, 3600},
                              {"switches_per_hour", 1, 2},
                              {"switches_per_day", 1, 4}};
  for (auto [key, low, high] : limits) {
    auto value = Integer(config, key);
    Check(low <= value && value <= high, "invalid recovery policy limit");
  }
  Check(config.object.size() == std::size(limits) &&
            Integer(config, "recover_above_mib") >
                Integer(config, "degrade_below_mib") &&
            Integer(config, "switches_per_day") >=
                Integer(config, "switches_per_hour"),
        "invalid recovery policy");
}

Json ModelCapacity(Json capacity) {
  Remove(capacity, "name");
  Remove(capacity, "host");
  Check(!capacity.Has("version"), "invalid managed capacity");
  capacity.object.emplace_back("version", Unsigned(2));
  return NormalizeCapacity(capacity);
}

void Configuration(Json capacity, const Json& observed, bool primary) {
  Check(Text(capacity, "name") == "native-managed-capacity-v2" &&
            Text(capacity, "host") == "127.0.0.1" &&
            Flag(capacity, "mtp_enabled") == primary &&
            Flag(capacity, "allow_media") == Flag(observed, "media_enabled") &&
            Flag(observed, "structured_backend") &&
            Flag(observed, "mtp_enabled") == primary,
        "recovery execution settings differ");
  const auto normalized = ModelCapacity(capacity);
  constexpr std::pair<const char*, const char*> pairs[] = {
      {"max_len", "max_context_tokens"},
      {"max_seq", "max_sequences"},
      {"max_prefill", "prefill_chunk_tokens"},
      {"max_tokens", "default_output_tokens"},
      {"max_inflight_requests", "max_inflight_requests"},
      {"max_queued_requests", "max_queued_requests"},
      {"request_deadline_ms", "request_deadline_ms"},
      {"startup_memory_headroom_mib", "startup_memory_headroom_mib"},
      {"min_available_memory_mib", "memory_floor_mib"}};
  for (const auto& [key, actual] : pairs)
    Check(Integer(capacity, key) == Integer(observed, actual),
          "recovery effective capacity differs");
  const auto floor = Integer(capacity, "min_available_memory_mib");
  const auto margin = Integer(capacity, "memory_recovery_margin_mib");
  const auto k = Integer(capacity, "mtp_k");
  Check(Flag(observed, "memory_enabled") == (floor != 0) &&
            Integer(observed, "memory_recovery_mib") ==
                (floor ? floor + margin : 0) &&
            (primary ? Integer(observed, "mtp_k") == k
                     : Member(observed, "mtp_k").IsNull()),
        "recovery memory or MTP observation differs");
  for (const auto* key : {"cuda_allocation_limit_mib",
                          "cuda_async_pool_limit_mib", "require_cuda_mps"}) {
    if (capacity.Has(key) || observed.Has(key)) {
      if (std::string_view(key) == "require_cuda_mps" && !observed.Has(key))
        Check(!Flag(normalized, key), "missing MPS requirement");
      else
        Same(Member(observed, key), Member(normalized, key));
    }
  }
  Check(!observed.Has("owned_cuda_mps_limit_mib") &&
            !observed.Has("owned_cuda_mps_next_client_limit_mib"),
        "unexpected private MPS observation");
}

uint64_t Memory(const Json& memory, const Json& capacity) {
  const auto estimate = Integer(memory, "estimate_bytes");
  const auto headroom = Integer(memory, "headroom_bytes");
  const auto required = Integer(memory, "required_bytes");
  const auto available = Integer(memory, "observed_available_bytes");
  Check(
      memory.object.size() == 6 && Text(memory, "state") == "admitted" &&
          estimate > 0 &&
          headroom == Integer(capacity, "startup_memory_headroom_mib") * kMiB &&
          required == estimate + headroom && required <= available &&
          available <= Integer(memory, "observed_total_bytes"),
      "invalid recovery startup memory receipt");
  return required;
}

void Environment(const Json& env) {
  Check(env.object.size() == 6 && Text(env, "status") == "PASS" &&
            !Flag(env, "env_abort") && Flag(env, "all_queries_ok") &&
            Flag(env, "cleanup_complete") && Integer(env, "nvml_queries") >= 1,
        "recovery environment or cleanup not accepted");
  Sha(env, "lease_result_sha256");
}

Json ModelSettings(const Json& settings, const Json& identity,
                   const Json& placement) {
  const auto resolved = placement.IsNull() ? ManagedModelProfile(settings)
                                           : NormalizeModels(placement);
  if (!placement.IsNull()) {
    Same(placement, resolved);
    Same(settings, PortableSettings(settings));
    if (settings.Has("model_names"))
      Same(Member(settings, "model_names"), Member(resolved, "model_names"));
    else {
      auto defaults = resolved;
      Remove(defaults, "model_names");
      Same(NormalizeModels(defaults), resolved);
    }
  }
  for (const auto& [name, config] : resolved.object) {
    if (name == "version" || name == "model_names") continue;
    const auto fixed = DescribeModels(config);
    Same(placement.IsNull() ? config : fixed, Member(settings, name.c_str()));
    Same(fixed, Member(identity, name.c_str()));
  }
  Check(resolved.object.size() == 7, "incomplete managed models");
  return resolved;
}

std::string_view ReuseFormat(const Json& record) {
  // The two retained composite releases and their immediately preceding
  // generation. This verifier does not qualify any new business records.
  struct Record {
    std::string_view type, source, decision;
  };
  constexpr Record formats[] = {
      {"q4t-profile-business-v226", "q4t-combined-delivery-fallback-v1",
       "COMBINED_DELIVERY_FALLBACK_TLS_PRIMARY_LIGHT"},
      {"q4t-profile-business-v227", "q4t-combined-delivery-primary-v1",
       "COMBINED_DELIVERY_PRIMARY_TLS_PRIMARY_LIGHT"},
      {"q4t-profile-business-v230", "q4t-tool-summary-fallback-v1",
       "TOOL_SUMMARY_FALLBACK_TLS_PRIMARY_LIGHT"},
      {"q4t-profile-business-v231", "q4t-tool-summary-primary-v1",
       "TOOL_SUMMARY_PRIMARY_TLS_PRIMARY_LIGHT"}};
  const auto type = Text(record, "format");
  const auto& origin = Member(record, "reused_business");
  Check(w::HasKeys(origin, {"format", "history", "previous"}),
        "missing recovery history");
  const auto source = Text(origin, "format");
  for (auto [a, b, decision] : formats)
    if (type == a && source == b) return decision;
  throw std::runtime_error("unrecognized recovery evidence origin");
}

Json Decision(Package& package, const Json& engine) {
  const auto& files = Member(engine, "files");
  const auto decision = Sha(files, "acceptance.json");
  auto receipt =
      package.Read(package.engine.Get(), "acceptance.json", decision);
  auto release = package.Read(package.engine.Get(), "q4t.release.json",
                              Sha(files, "q4t.release.json"));
  Check(Sha(release, "acceptance_decision_sha256") == decision &&
            Sha(release, "binary_sha256") == Sha(files, "q4t") &&
            Sha(receipt, "binary_sha256") == Sha(files, "q4t") &&
            Sha(receipt, "protocol_sha256") == Sha(engine, "protocol_sha256") &&
            Text(release, "source_commit") == Text(receipt, "source_commit") &&
            Text(release, "acceptance") == Text(receipt, "acceptance"),
        "engine release and qualification decision disagree");
  Same(Member(receipt, "live_workers"), Member(engine, "live_workers"));
  return receipt;
}

std::string CompareCapabilities(Json caps, const Json& receipt,
                                const Json& capacity,
                                const std::string& protocol, bool primary) {
  auto runtime = Member(caps, "runtime");
  Check(Flag(runtime, "mtp_enabled") == primary &&
            Flag(runtime, "media_enabled") == Flag(capacity, "allow_media") &&
            Sha(caps, "protocol_source_sha256") == protocol,
        "recovery capabilities observation differs");
  Remove(runtime, "mtp_enabled");
  Remove(caps, "runtime");
  caps.object.emplace_back("runtime", std::move(runtime));
  Check(Digest(Canonical(caps)) == Sha(receipt, "capabilities_sha256"),
        "recovery application capabilities differ");
  // Implementations retain their own protocol digest. The automatic
  // migration contract compares every remaining advertised feature.
  Remove(caps, "protocol_source_sha256");
  return Digest(Canonical(caps));
}

Json Profile(Package& package, const Json& files, const Json& registry,
             const Json& decision, const char* name, std::string& semantics,
             unsigned& interruption) {
  const bool primary = std::string_view(name) == "primary";
  const auto& identity = Member(registry, "identity");
  const auto& capacity = Member(Member(registry, "profiles"), name);
  const auto& receipt = Member(Member(registry, "qualifications"), name);
  const std::string file = std::string("profile-") + name + ".json";
  auto digest = Sha(files, file.c_str());
  Check(receipt.object.size() == 6 && Text(receipt, "profile") == name &&
            Sha(receipt, "identity_sha256") == Digest(Canonical(identity)) &&
            Sha(receipt, "capacity_sha256") == Digest(Canonical(capacity)) &&
            Sha(receipt, "evidence_sha256") == digest,
        "recovery receipt differs from registry");
  const auto record = package.Read(package.root.Get(), file, digest, true);
  auto fields = record;
  if (decision.Has("images_sha256")) {
    Check(Sha(fields, "images_sha256") == Sha(decision, "images_sha256"),
          "profile does not cover the managed images");
    Remove(fields, "images_sha256");
  }
  Check(w::HasKeys(fields, {"format", "profile", "identity", "capacity",
                            "capabilities", "configuration", "startup_memory",
                            "business", "environment", "reused_business"}) &&
            Text(record, "profile") == name,
        "wrong recovery evidence record");
  std::string scope;
  if (decision.Has("images_sha256")) {
    const auto origin = Text(Member(record, "reused_business"), "format");
    Check(Text(record, "format") == "q4t-profile-business-native-v1" &&
              (origin == "q4t-native-primary-v1" ||
               origin == "q4t-native-fallback-v1"),
          "native service requires its own profile evidence");
    scope = origin == "q4t-native-primary-v1"
                ? "NATIVE_PRIMARY_TLS_PRIMARY_LIGHT"
                : "NATIVE_FALLBACK_TLS_PRIMARY_LIGHT";
  } else {
    scope = ReuseFormat(record);
  }
  Check(Text(decision, "status") == "PASS_" + scope &&
            Text(decision, "acceptance") == "ACCEPT_" + scope,
        "engine decision does not accept this profile pair");
  Same(Member(record, "identity"), identity);
  Same(Member(record, "capacity"), capacity);
  // Verify the retained sections by name. Their content is covered by the
  // original externally pinned byte digest, not rejudged in this importer.
  const auto& business = Member(record, "business");
  Check(w::HasKeys(business, {"asr",
                              "asr_auxiliary",
                              "chat_audio",
                              "conversation",
                              "embedding",
                              "live",
                              "media",
                              "prompt",
                              "prompt_voice",
                              "realtime",
                              "realtime_duplex",
                              "realtime_mcp",
                              "realtime_speech",
                              "realtime_tracing",
                              "schema",
                              "semantic_vad",
                              "separator",
                              "speaker",
                              "tool_call",
                              "tool_reply",
                              "tool_result",
                              "tool_source",
                              "tts",
                              "voice"}),
        "missing recovery business section");
  const auto& live = Member(business, "live");
  Check(w::HasKeys(live, {"acceptance_sha256", "evidence_sha256", "observation",
                          "workers"}),
        "missing live qualification");
  Same(Member(live, "workers"), Member(decision, "live_workers"));
  const auto live_acceptance = Sha(live, "acceptance_sha256");
  const auto protocol = Sha(identity, "protocol_sha256");
  const auto& observed = Member(record, "configuration");
  Check(Sha(observed, "protocol_sha256") == protocol,
        "recovery protocol differs");
  Configuration(capacity, observed, primary);
  const auto observed_caps = CompareCapabilities(
      Member(record, "capabilities"), receipt, capacity, protocol, primary);
  if (primary) semantics = observed_caps;
  Check(semantics == observed_caps, "recovery profile capabilities differ");
  const auto& support = Member(live, "evidence_sha256");
  Check(support.IsObject(), "missing live evidence inventory");
  if (support.Has("interruption.json")) {
    Sha(support, "interruption.json");
    interruption |= primary ? 1u : 2u;
  }
  Environment(Member(record, "environment"));
  const auto bytes = Memory(Member(record, "startup_memory"), capacity);
  Check(Integer(receipt, "startup_required_bytes") == bytes,
        "startup requirement differs from recorded observation");
  return Object({{"record_format", String(Text(record, "format"))},
                 {"live_acceptance_sha256", String(live_acceptance)},
                 {"qualification", receipt}});
}

void Programs(Package& package, const Json& files, const Json& engine,
              const Json& identity, bool current) {
  const auto binary = Sha(identity, "binary_sha256");
  const auto& live = Member(engine, "live_workers");
  Check(Sha(Member(engine, "files"), "q4t") == binary &&
            Sha(live, "engine_sha256") == binary &&
            Text(live, "profile") == "q4t-live-workers-v1" &&
            Sha(engine, "protocol_sha256") == Sha(identity, "protocol_sha256"),
        "qualified engine identity differs");
  if (current) return;  // NativeFiles already checked all eleven images.
  package.Binary(package.engine.Get(), "q4t", binary);
  const auto& workers = Member(live, "files");
  Check(
      w::HasKeys(workers, {"q4t-live-sip", "q4t-sip-media", "q4t-live-webrtc"}),
      "qualified live workers differ");
  for (const auto& [key, value] : workers.object)
    package.Binary(package.engine.Get(), key, Sha(workers, key.c_str()));
  for (const auto* key :
       {"q4t-ingress", "q4t-guardian", "q4t-cuda-probe", "q4t-device-control"})
    package.Binary(package.bin.Get(), key,
                   Sha(files, (std::string("bin/") + key).c_str()));
}
// Reproduce the startup snapshot used by the existing quota manager.
// Keep neither the original credential nor any generation credential.
Json ManagedClients(Package& package, const Json& engine,
                    std::string& token_hash) {
  const auto& client = Member(engine, "client_policy");
  const auto sha = Sha(Member(engine, "files"), "client-policy.json");
  const auto bytes = package.PolicyFile("client-policy.json", sha);
  server::GatewayClientPolicy policy;
  Check(server::ParseGatewayClientPolicy(bytes, &policy).ok() &&
            Flag(client, "enabled") && Sha(client, "sha256") == sha &&
            Integer(client, "clients") == policy.clients.size(),
        "invalid managed client policy");
  if (policy.version >= 3) {
    Check(
        w::HasKeys(client, {"enabled", "clients", "sha256", "mutable",
                            "snapshot", "revision", "content_sha256"}) &&
            Flag(client, "mutable") && Text(client, "snapshot") == "startup" &&
            Integer(client, "revision") == policy.revision &&
            Sha(client, "content_sha256") == server::ClientPolicyDigest(policy),
        "invalid revisioned client policy binding");
  } else {
    Check(w::HasKeys(client, {"enabled", "clients", "sha256"}),
          "invalid fixed client policy binding");
  }
  token_hash = Digest(policy.gateway_token);
  Json input;
  Check(w::Parse(bytes, &input).ok(), "invalid managed client policy");
  auto clients = Member(input, "clients");
  if (policy.version == 1) {
    for (auto& row : clients.array) {
      row.object.emplace_back("requests_per_minute", Unsigned(0));
      row.object.emplace_back("tokens_per_minute", Unsigned(0));
    }
  }
  return Object({{"version", Unsigned(std::max(3u, policy.version))},
                 {"revision", Unsigned(0)},
                 {"fair_queue", Boolean(policy.fair_queue)},
                 {"clients", std::move(clients)}});
}

// These are the only policy switches emitted by the packaged serve command.
// Both the declaration and the exact payload must agree with the approved
// engine manifest. Never convert a manifest key directly to an argv flag.
std::vector<std::string> ManagedOptions(Package& package,
                                        const std::string& path,
                                        const Json& engine,
                                        const Json& models) {
  const auto& files = Member(engine, "files");
  const auto& workers = Member(Member(engine, "live_workers"), "files");
  // This order is part of the server option protocol, independent of the
  // key order of the JSON object.
  std::vector<std::string> args{"--live-worker-sha256",
                                Sha(workers, "q4t-live-webrtc") + "," +
                                    Sha(workers, "q4t-live-sip") + "," +
                                    Sha(workers, "q4t-sip-media")};
  if (const auto* live = engine.Find("live_transport")) {
    const bool trunks = live->Has("sip_trunks_file");
    Check(live->object.size() == (trunks ? 4u : 2u) &&
              Text(*live, "profile") == "q4t-live-transport-v1",
          "invalid managed live transport");
    args.insert(args.end(),
                {"--live-webrtc-address", Text(*live, "webrtc_address")});
    if (trunks) {
      const auto file = Text(*live, "sip_trunks_file");
      const std::filesystem::path absolute(file);
      Check(absolute.is_absolute() && absolute.has_filename() &&
                absolute.lexically_normal().string() == file,
            "invalid managed SIP path");
      // The runtime loads the external operator file against this pin.
      args.insert(args.end(), {"--sip-trunks-file", file, "--sip-trunks-sha256",
                               Sha(*live, "sip_trunks_sha256")});
    }
  }
  struct PolicyFile {
    const char* key;
    const char* file;
    const char* flag;
    const char* profile;
    const char* digest = "sha256";
  };
  constexpr PolicyFile policies[] = {
      {"access_program_policy", "access-program-policy.json",
       "--access-program-policy-file", "q4t-access-program-policy-v1"},
      {"file_input_policy", "file-input-policy.json",
       "--file-input-policy-file", "q4t-file-input-policy-v1"},
      {"mcp_policy", "mcp-policy.json", "--mcp-policy-file",
       "q4t-mcp-deployment-policy-v1"},
      {"web_policy", "web-policy.json", "--web-policy-file",
       "q4t-web-deployment-policy-v1", "source_sha256"},
      {"shell_network_policy", "shell-network-policy.json",
       "--shell-network-policy-file", "q4t-shell-resource-v1"},
      {"webhook_policy", "webhook-policy.json", "--webhook-policy-file",
       "q4t-webhook-delivery-policy-v1"}};
  for (const auto& entry : policies) {
    const auto* declaration = engine.Find(entry.key);
    Check(bool(declaration) == files.Has(entry.file),
          "incomplete managed policy binding");
    if (!declaration) continue;
    const auto digest = Sha(files, entry.file);
    Check(Text(*declaration, "profile") == entry.profile &&
              Sha(*declaration, entry.digest) == digest,
          "managed policy pin differs");
    if (std::string_view(entry.key) == "access_program_policy") {
      Check(Text(*declaration, "authority") == "q4t-local" &&
                Text(*declaration, "model") ==
                    Text(Member(models, "model_names"), "name"),
            "managed access policy binding differs");
    } else {
      Check(Flag(*declaration, "configured") &&
                !Flag(*declaration, "request_override"),
            "invalid managed policy scope");
    }
    package.PolicyFile(entry.file, digest);
    args.insert(args.end(), {entry.flag, path + "/engine/" + entry.file});
  }
  return args;
}
}  // namespace profiles

std::string ManagedProfiles::ProcessLease(const std::string& path,
                                          const std::string& approved,
                                          Actor actor) {
  using namespace profiles;
  Package package(path);
  auto manifest = package.Read(package.root.Get(), "manifest.json", approved);
  if (package::Native(manifest) && actor != Actor::kInspect) {
    const auto* image =
        actor == Actor::kGuardian ? "bin/q4t-guardian" : "bin/q4t";
    Check(Hash("/proc/self/exe") == Sha(Member(manifest, "files"), image),
          "managed operator differs from approved image");
  }
  const auto lease = Text(manifest, "lock_path");
  Check(Text(manifest, "ingress_mode") == "native" &&
            Text(manifest, "resource_mode") == "process" &&
            !Flag(manifest, "require_hard_memory_limit") &&
            lease.starts_with('/'),
        "managed resource or lease binding mismatch");
  package.Finish(path);
  return lease;
}

ManagedProfiles ManagedProfiles::Read(const std::string& path,
                                      const std::string& expected,
                                      const std::string& model,
                                      const std::string& state,
                                      const Json& offline_models) {
  return Inspect(path, expected, model, state, offline_models, false);
}

ManagedProfiles ManagedProfiles::Inspect(const std::string& path,
                                         const std::string& expected,
                                         const std::string& model,
                                         const std::string& state,
                                         const Json& offline_models,
                                         bool retired) {
  using namespace profiles;
  Check(AccessHash(expected), "supply an approved manifest SHA-256");
  Package package(path);
  auto manifest = package.Read(package.root.Get(), "manifest.json", expected);
  const bool current = package::Native(manifest);
  Check(Text(manifest, "ingress_mode") == "native", "expected native ingress");
  const auto& files = Member(manifest, "files");
  const auto& registry = Member(manifest, "recovery_profiles");
  const auto& policy = Member(manifest, "recovery_profile_policy");
  Policy(policy);
  const auto raw = Canonical(registry);
  Check(raw.size() <= 64 * 1024 &&
            w::HasKeys(registry,
                       {"format", "identity", "profiles", "qualifications"}) &&
            Text(registry, "format") == "q4t-recovery-profiles-v1",
        "invalid recovery registry");
  const auto& identity = Member(registry, "identity");
  const auto& capacities = Member(registry, "profiles");
  const auto& receipts = Member(registry, "qualifications");
  Check(identity.object.size() == 9 &&
            w::HasKeys(capacities, {"primary", "light"}) &&
            w::HasKeys(receipts, {"primary", "light"}),
        "incomplete recovery registry");
  auto light = Member(capacities, "primary");
  Remove(light, "mtp_enabled");
  light.object.emplace_back("mtp_enabled", Boolean(false));
  Same(light, Member(capacities, "light"));
  const auto engine_sha = Sha(manifest, "engine_manifest_sha256");
  auto engine = package.Read(package.engine.Get(), "manifest.json", engine_sha);
  if (current) package.NativeFiles(manifest, engine);
  const bool portable = Integer(manifest, "version") == 30;
  if (retired) {
    Check((expected == registration::kRev798Primary ||
           expected == registration::kRev798Fallback) &&
              Integer(manifest, "version") == 29 && !state.empty() &&
              model.empty() && offline_models.IsNull(),
          "invalid retired release");
    struct stat info {};
    Check(
        lstat(Text(engine, "model_dir").c_str(), &info) < 0 && errno == ENOENT,
        "retirement requires absent legacy weights");
  }
  Check(offline_models.IsNull() || (portable && state.empty()),
        "unexpected model profile override");
  Check(Integer(engine, "version") == (portable  ? 13
                                       : current ? 12
                                                 : 11) &&
            (portable || retired || Text(engine, "model_dir") == model),
        "wrong engine manifest or model directory");
  Programs(package, files, engine, identity, current);
  const auto& settings = Member(engine, "settings");
  Same(Member(settings, "profile"), Member(capacities, "primary"));
  // Supervision fields stay with the controller. Never silently discard a
  // new launch setting from a differently shaped package.
  constexpr std::string_view fields[] = {"profile",
                                         "port",
                                         "operations_port",
                                         "model_names",
                                         "application_state",
                                         "native_embedding",
                                         "native_asr",
                                         "native_tts",
                                         "native_tts_base",
                                         "native_tts_design",
                                         "critical_memory_mib",
                                         "kill_seconds",
                                         "log_bytes",
                                         "log_files",
                                         "memory_low_seconds",
                                         "memory_poll_seconds",
                                         "memory_unknown_seconds",
                                         "nvml_policy",
                                         "poll_seconds",
                                         "restart_delay_seconds",
                                         "restart_limit",
                                         "startup_seconds",
                                         "stop_seconds",
                                         "unavailable_seconds"};
  for (const auto& entry : settings.object)
    Check(std::ranges::find(fields, entry.first) != std::end(fields),
          "unknown managed setting");
  Same(Member(engine, "model_files"), Member(identity, "model_files"));
  Same(Member(manifest, "model_assets"), Member(identity, "model_assets"));
  const auto decision = Decision(package, engine);
  if (current) {
    Check(Sha(decision, "images_sha256") == Sha(manifest, "images_sha256"),
          "acceptance does not cover the managed images");
  } else
    Check(!decision.Has("images_sha256"), "mixed acceptance formats");
  ManagedProfiles result;
  auto selected = Profile(package, files, registry, decision, "primary",
                          result.capabilities_, result.interruption_);
  auto reduced = Profile(package, files, registry, decision, "light",
                         result.capabilities_, result.interruption_);
  const auto& a = Member(receipts, "primary");
  const auto& b = Member(receipts, "light");
  Check(Text(selected, "record_format") == Text(reduced, "record_format") &&
            Sha(selected, "live_acceptance_sha256") ==
                Sha(reduced, "live_acceptance_sha256") &&
            Sha(a, "capabilities_sha256") == Sha(b, "capabilities_sha256") &&
            Sha(a, "evidence_sha256") != Sha(b, "evidence_sha256") &&
            Integer(a, "startup_required_bytes") >
                Integer(b, "startup_required_bytes"),
        "recovery pair has inconsistent evidence or no memory benefit");
  if (!retired) Directory(model);
  const auto& assets = Member(identity, "model_assets");
  auto deployment = offline_models;
  Json inventory;
  if (retired) {
    // No current inventory exists. Only the signed historical bindings
    // are available to the STOPPED publication and archive operators.
    Check(assets.IsObject() && Member(identity, "model_files").IsObject(),
          "missing retired model evidence");
  } else if (!portable) {
    inventory = ModelInventory(model);
    Check(Text(inventory, "model_assets_sha256") == Digest(Canonical(assets)),
          "legacy model files differ from qualification");
  } else if (state.empty()) {
    // Offline qualification cannot assume the administrator has already
    // approved this installation. Inspect the bytes, never a local cache.
    inventory = VerifyModelContent(model, assets);
  } else {
    const auto bound = registration::VerifyModelBinding(state, model, assets);
    inventory = Member(bound, "inventory");
    deployment = Member(bound, "models");
    result.content_ = assets;
  }
  Check(!portable || !deployment.IsNull(),
        "portable package requires a deployment model profile");
  const auto models = ModelSettings(settings, identity, deployment);
  if (!retired)
    Check(Text(inventory, "model_files_sha256") ==
              Digest(Canonical(Member(identity, "model_files"))),
          "main model inventory differs from qualification");
  std::string token_hash;
  const auto clients = ManagedClients(package, engine, token_hash);
  const auto options = ManagedOptions(package, path, engine, models);
  result.probe_ = {path + "/bin/q4t-cuda-probe",
                   Sha(files, "bin/q4t-cuda-probe")};
  auto prepare = [&](const char* role, ManagedModel& plan) {
    auto& backend = plan.backend_;
    backend.engine = path + "/engine/q4t";
    backend.engine_hash = Sha(identity, "binary_sha256");
    // Validate the historical argv with the sealed path. The parser never
    // opens the directory. A retired inspection cannot supply a launch path.
    backend.model = retired ? Text(engine, "model_dir") : model;
    backend.models = models;
    if (portable) {
      backend.lease = Text(manifest, "lock_path");
      Check(backend.lease.starts_with('/'), "missing deployment lease");
    }
    const auto& capacity = Member(capacities, role);
    backend.capacity = ModelCapacity(capacity);
    auto active = settings;
    Remove(active, "profile");
    active.object.emplace_back("profile", capacity);
    plan.faults_ = managed::FaultKeys::From(
        backend.engine_hash, Member(manifest, "model_assets"), active);
    plan.legacy_ = {settings.Has("model_names"),
                    capacity.Has("cuda_allocation_limit_mib"),
                    capacity.Has("cuda_async_pool_limit_mib")};
    backend.port = Integer(settings, "port");
    backend.operations = Integer(settings, "operations_port");
    Check(backend.port >= 1024 && backend.operations >= 1024,
          "invalid managed ports");
    if (const auto* app = settings.Find("application_state")) {
      Check(app->IsObject(), "invalid managed application settings");
      plan.application_ = *app;
    }
    plan.options_ = options;
    plan.policy_ = clients;
    plan.original_token_hash_ = token_hash;
    // Preflight the original policy. An uninstalled package has no state
    // path yet. The parser-only base below is never retained or opened.
    plan.Compile(state.empty() ? "/unbound" : state,
                 path + "/engine/client-policy.json",
                 Sha(Member(engine, "files"), "client-policy.json"));
    if (retired) backend.model.clear();
  };
  prepare("primary", result.primary);
  prepare("light", result.light);
  package.Finish(path);
  result.bindings =
      Object({{"format", String("q4t-profile-bindings-v1")},
              {"manifest_sha256", String(expected)},
              {"engine_sha256", String(Sha(identity, "binary_sha256"))},
              {"ingress_sha256", String(Sha(files, "bin/q4t-ingress"))},
              {"registry_sha256", String(Digest(raw))},
              {"capacity_qualification",
               String(Sha(decision, "capacity_qualification"))},
              {"decision_sha256",
               String(Sha(Member(engine, "files"), "acceptance.json"))},
              {"policy_sha256", String(Digest(Canonical(policy)))},
              {"primary", std::move(selected)},
              {"light", std::move(reduced)},
              {"model_inventory", std::move(inventory)},
              {"business_requalified", Boolean(false)},
              {"model_actions", Boolean(false)},
              {"launch_authorized", Boolean(false)}});
  return result;
}

// This projection contains private client credentials. Build it only for
// the launch owner. Keep it separate from every CLI inspection result.
Json ManagedProfiles::Gateway(const std::string& path) const {
  using namespace profiles;
  Package package(path);
  const auto manifest = package.Read(package.root.Get(), "manifest.json",
                                     Sha(bindings, "manifest_sha256"));
  const auto& registry = Member(manifest, "recovery_profiles");
  const auto& identity = Member(registry, "identity");
  const auto& files = Member(manifest, "files");
  const auto& tls = Member(manifest, "tls_configuration");
  const auto policy = package.GatewayPolicy(Sha(files, "gateway-policy.json"));
  const auto& settings = primary.backend_;
  Check(
      settings.engine == path + "/engine/q4t" &&
          Sha(bindings, "registry_sha256") == Digest(Canonical(registry)) &&
          Sha(identity, "binary_sha256") == settings.engine_hash &&
          Sha(files, "bin/q4t-ingress") == Sha(bindings, "ingress_sha256") &&
          Integer(policy, "upstream_port") == settings.port &&
          Integer(policy, "upstream_operations_port") == settings.operations &&
          Flag(manifest, "tls") == !tls.IsNull() &&
          Flag(manifest, "quota_enforced"),
      "gateway and model inputs differ");
  auto backend = primary.policy_;
  backend.object.emplace_back("gateway_token", String(std::string(64, '0')));
  package.Finish(path);
  return Object(
      {{"version", Unsigned(4)},
       {"native_ingress", String(path + "/bin/q4t-ingress")},
       {"native_ingress_sha256", Member(files, "bin/q4t-ingress")},
       {"binary_sha256", String(settings.engine_hash)},
       {"protocol_sha256", Member(identity, "protocol_sha256")},
       {"policy", policy},
       {"backend_policy", std::move(backend)},
       {"tls", tls},
       {"capacity_profile", Member(Member(registry, "profiles"), "primary")},
       {"recovery_profiles", registry}});
}

Json VerifyProfiles(const std::string& path, const std::string& expected,
                    const std::string& model) {
  return ManagedProfiles::Read(path, expected, model, {}).bindings;
}
}  // namespace q4t::service::native
