#include "native_ingress.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <sstream>

#include "q4t/server/client_policy.h"

namespace q4t::service::native {
namespace {
namespace fs = std::filesystem;
using w::Object;
using w::String;
using w::Unsigned;

ProcessIdentity Current() {
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "cannot identify ingress manager");
  return self.identity;
}

std::string PrivateInput(const std::string& path) {
  OwnedFd fd(
      open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
  struct stat info {};
  Check(fd.Get() >= 0 && fs::canonical(path) == path &&
            fstat(fd.Get(), &info) == 0 && S_ISREG(info.st_mode) &&
            info.st_uid == geteuid() && info.st_nlink == 1 &&
            (info.st_mode & 0077) == 0 && info.st_size > 0 &&
            uint64_t(info.st_size) <= w::kMaxFrame,
        "invalid private ingress file");
  std::string bytes(info.st_size + 1, '\0');
  Check(read(fd.Get(), bytes.data(), bytes.size()) == info.st_size,
        "cannot read private ingress file");
  bytes.resize(info.st_size);
  return bytes;
}

server::GatewayClientPolicy BackendPolicy(const Settings& s) {
  server::GatewayClientPolicy policy;
  Check(!s.policy_path.empty() &&
            server::LoadGatewayClientPolicy(s.policy_path, &policy).ok() &&
            policy.sha256 == s.policy_sha256,
        "invalid ingress backend policy");
  return policy;
}

OwnedFd OpenBinary(const Ingress& input) {
  OwnedFd fd(open(input.binary.c_str(),
                  O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
  struct stat info {};
  Check(fd.Get() >= 0 && fs::canonical(input.binary) == input.binary &&
            fstat(fd.Get(), &info) == 0 && S_ISREG(info.st_mode) &&
            (info.st_uid == 0 || info.st_uid == geteuid()) &&
            (info.st_mode & 0022) == 0 &&
            access(input.binary.c_str(), X_OK) == 0 &&
            Hash("/proc/self/fd/" + std::to_string(fd.Get())) ==
                input.binary_sha256,
        "invalid pinned ingress program");
  return fd;
}

Ingress Decode(const Settings& s, const std::string& bytes,
               ProcessIdentity parent, uint64_t generation) {
  Json value;
  Check(
      w::Parse(bytes, &value).ok() &&
          w::HasKeys(value, {"version", "binary", "sha256", "policy", "tls"}) &&
          Integer(value, "version") == 1,
      "invalid ingress settings");
  const auto root = std::to_string(geteuid()) + "-" + s.id;
  Ingress result;
  result.binary = Text(value, "binary");
  result.binary_sha256 = Text(value, "sha256");
  result.config = ingress::DecodeConfig(Object(
      {{"version", Unsigned(2)},
       {"parent_pid", Unsigned(parent.pid)},
       {"parent_start_ticks", Unsigned(parent.start_ticks)},
       {"address",
        String("q4t-ingress-" + root + "-" + std::to_string(generation))},
       {"policy", *value.Find("policy")},
       {"tls", *value.Find("tls")},
       {"tls_lease", String("q4t-tls-" + root)}}));
  const auto& c = result.config;
  auto policy = BackendPolicy(s);
  Check(s.access_id.empty() ||
            ((!s.managed_limits || policy.version >= 3) &&
             s.internal_key_hash == Digest(policy.gateway_token) &&
             s.ingress_binary_hash == result.binary_sha256),
        "unexpected access identity");
  Check(c.backend == int(s.port) && c.clients.size() == policy.clients.size(),
        "ingress and model configuration differ");
  for (size_t i = 0; i < c.clients.size(); ++i) {
    Check(c.clients[i].id == policy.clients[i].id &&
              c.clients[i].key != policy.gateway_token,
          "invalid ingress client mapping");
  }
  return result;
}
}  // namespace

// Require the listening socket to be owned by the exact child. No unrelated
// server on the same port can satisfy the startup handshake.
bool Listener(pid_t pid, uint64_t port) {
  std::ifstream tcp("/proc/net/tcp");
  std::string line;
  char address[32];
  std::snprintf(address, sizeof(address), "0100007F:%04X",
                static_cast<unsigned>(port));
  std::string inode;
  while (std::getline(tcp, line)) {
    std::istringstream row(line);
    std::array<std::string, 10> columns;
    for (auto& part : columns) row >> part;
    if (!row.fail() && columns[1] == address && columns[3] == "0A") {
      if (!inode.empty()) return false;
      inode = columns[9];
    }
  }
  if (inode.empty()) return false;
  std::error_code error;
  fs::directory_iterator it("/proc/" + std::to_string(pid) + "/fd", error), end;
  for (; !error && it != end; it.increment(error)) {
    std::error_code ec;
    if (fs::read_symlink(it->path(), ec) == "socket:[" + inode + "]")
      return true;
  }
  return false;
}
OwnedFd OpenIngressExecutable(const Ingress& input) {
  return OpenBinary(input);
}

Ingress LoadIngress(const Settings& s, ProcessIdentity parent,
                    uint64_t generation) {
  const auto bytes = PrivateInput(s.ingress_path);
  Check(Digest(bytes) == s.ingress_sha256, "ingress configuration changed");
  auto input = Decode(s, bytes, parent, generation);
  Check(input.config.operations == int(s.operations),
        "ingress operations port changed");
  if (!s.release_ingress_hash.empty()) {
    input.binary = fs::path(s.engine).parent_path() / "q4t-ingress";
    input.binary_sha256 = s.release_ingress_hash;
  }
  return input;
}

void CheckIngressUpgrade(const Settings& current, const Settings& next,
                         bool supports_tls) {
  const auto parent = Current();
  const auto prior = LoadIngress(current, parent, 1);
  const auto candidate = LoadIngress(next, parent, 1);
  Check(supports_tls || !candidate.config.tls,
        "gateway upgrade requires TLS support");
  Check(!fs::equivalent(prior.binary, candidate.binary) &&
            !fs::equivalent(current.engine, candidate.binary) &&
            !fs::equivalent(current.guardian, candidate.binary) &&
            !fs::equivalent(prior.binary, next.engine) &&
            !fs::equivalent(prior.binary, next.guardian) &&
            !fs::equivalent(next.engine, candidate.binary) &&
            !fs::equivalent(next.guardian, candidate.binary),
        "install three separate release programs");
}

void PinIngress(Settings& s, const std::string& path, IngressBuild build) {
  s.ingress_path = fs::absolute(path).lexically_normal();
  Check(fs::canonical(path) == s.ingress_path, "invalid ingress path");
  const auto bytes = PrivateInput(s.ingress_path);
  const auto input = Decode(s, bytes, Current(), 1);
  // An older gateway cannot read the new inventory envelope. A digest
  // supplied by the config alone cannot establish reader compatibility.
  Check(!build.sha256.empty() && input.binary_sha256 == build.sha256,
        "use the native ingress built with this engine");
  Check(build.tls || !input.config.tls, "gateway requires TLS support");
  s.operations = input.config.operations;
  s.ingress_sha256 = Digest(bytes);
  s.access_id = SystemId("uuid");
  s.ingress_binary_hash = input.binary_sha256;
  const auto backend = BackendPolicy(s);
  s.internal_key_hash = Digest(backend.gateway_token);
  s.managed_limits = backend.version >= 3;
}

void VerifyIngress(const Settings& s) {
  OpenBinary(LoadIngress(s, Current(), 1));
}

// Execute the descriptor we verified. A replacement path is not a launch
// permit. The Guardian has already restricted the environment and descriptors.
int ExecIngress(const std::string& directory) {
  const auto s = Load(directory);
  Check(fs::equivalent(s.guardian, "/proc/self/exe") &&
            Hash("/proc/self/exe") == s.guardian_hash,
        "wrong ingress supervisor");
  const auto required = [](const char* name) -> std::string {
    const auto* value = getenv(name);
    Check(value && *value, "missing ingress launch parameters");
    return value;
  };
  ProcessIdentity parent{pid_t(Number(required("Q4T_GUARDIAN_PID"), INT32_MAX)),
                         Number(required("Q4T_GUARDIAN_START"), INT64_MAX)};
  const auto generation = Number(required("Q4T_GATEWAY_GENERATION"), INT64_MAX);
  Check(generation && s.id == required("Q4T_SERVICE_ID"),
        "wrong ingress launch parameters");
  CheckPeer(Number(required("Q4T_CONTROL_FD"), 1'000'000), parent);
  auto input = LoadIngress(s, parent, generation);
  auto fd = OpenBinary(input);
  char option[] = "--native-service";
  auto state = directory;
  char* args[] = {input.binary.data(), option, state.data(), nullptr};
  fexecve(fd.Get(), args, environ);
  return 1;
}

Json ModelBinding(const Settings& s, const std::string& protocol) {
  auto result =
      Object({{"port", Unsigned(s.port)},
              {"operations_port", Unsigned(s.operations)},
              {"gateway_token", String(BackendPolicy(s).gateway_token)},
              {"client_policy_sha256", String(s.policy_sha256)},
              {"binary_sha256", String(s.engine_hash)},
              {"protocol_sha256", String(protocol)}});
  if (!s.capacity.IsNull())
    result.object.emplace_back("capacity_sha256",
                               String(Digest(Encode(s.capacity))));
  return result;
}
}  // namespace q4t::service::native
