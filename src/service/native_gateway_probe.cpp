// Verify one immutable model generation independently of the controller.
// These private observations never send caller data or authorization headers.
#include "native_gateway_role.h"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>

namespace q4t::service::native::gateway {
namespace {
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
constexpr auto kBad = "invalid gateway observation";

std::string Address(const std::string& host, int family, int port) {
  std::array<uint32_t, 4> words{};
  if (inet_pton(family, host.c_str(), words.data()) != 1) return {};
  std::array<char, 40> result{};
  int size = 0;
  for (int i = 0; i < (family == AF_INET ? 1 : 4); ++i)
    size += snprintf(result.data() + size, 9, "%08X", words[i]);
  snprintf(result.data() + size, 6, ":%04X", unsigned(port));
  return result.data();
}

Json Get(int port, const std::string& path, uint64_t deadline) {
  OwnedFd fd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  Check(fd.Get() >= 0 && (!connect(fd.Get(), reinterpret_cast<sockaddr*>(&addr),
                                   sizeof(addr)) ||
                          errno == EINPROGRESS),
        kBad);
  auto wait = [&](short events) {
    const auto start = Now();
    Check(start < deadline, kBad);
    pollfd p{fd.Get(), events, 0};
    Check(poll(&p, 1, (deadline - start) / 1000000 + 1) == 1 &&
              (p.revents & events) && Now() < deadline,
          kBad);
  };
  wait(POLLOUT);
  const auto request =
      "GET " + path +
      " HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
  Check(send(fd.Get(), request.data(), request.size(), MSG_NOSIGNAL) ==
            ssize_t(request.size()),
        kBad);
  const size_t limit = path == "/v1/config" ? 512 * 1024 : 8192;
  std::string data;
  size_t offset = 0, bytes = 0;
  for (;;) {
    wait(POLLIN);
    std::array<char, 8192> chunk;
    const auto n = recv(fd.Get(), chunk.data(), chunk.size(), 0);
    Check(n > 0 && data.size() + n <= limit + 16384, kBad);
    data.append(chunk.data(), n);
    if (!offset) {
      const auto split = data.find("\r\n\r\n");
      if (split == data.npos) {
        Check(data.size() < 16384, kBad);
        continue;
      }
      Check(split <= 16384 && data.starts_with("HTTP/1.1 200 "), kBad);
      offset = split + 4;
      size_t pos = data.find("\r\n") + 2;
      while (pos < split) {
        const auto end = data.find("\r\n", pos);
        const auto sep = data.find(':', pos);
        Check(end <= split && sep > pos && sep < end, kBad);
        auto name = data.substr(pos, sep - pos);
        for (auto& ch : name) {
          if (ch >= 'A' && ch <= 'Z') ch += 'a' - 'A';
          Check(
              (ch >= 'a' && ch <= 'z') || ch == '-' || (ch >= '0' && ch <= '9'),
              kBad);
        }
        Check(name != "transfer-encoding", kBad);
        if (name == "content-length") {
          const auto first = data.find_first_not_of(" \t", sep + 1);
          Check(!bytes && first < end, kBad);
          bytes = Number(data.substr(first, end - first), limit);
          Check(bytes > 0, kBad);
        }
        pos = end + 2;
      }
      Check(bytes > 0, kBad);
    }
    if (data.size() < offset + bytes) continue;
    Json result;
    const io::JsonParseLimits limits{.max_depth = 32,
                                     .max_values = 65536,
                                     .max_string_bytes = limit,
                                     .reject_duplicate_keys = true};
    Check(data.size() == offset + bytes &&
              io::ParseJson(data.substr(offset), &result, true, limits).ok() &&
              result.IsObject(),
          kBad);
    return result;
  }
}
}  // namespace

bool OwnsListener(pid_t pid, const std::string& host, int port,
                  uint64_t deadline) {
  if (!deadline) deadline = Now() + 250'000'000;
  if (port < 1024 || port > 65535 || pid < 2) return false;
  const auto family = host.find(':') == host.npos ? AF_INET : AF_INET6;
  const auto address = Address(host, family, port);
  if (address.empty()) return false;
  std::string inode, line;
  std::ifstream table(family == AF_INET ? "/proc/net/tcp" : "/proc/net/tcp6");
  size_t bytes = 0;
  while (std::getline(table, line)) {
    bytes += line.size() + 1;
    if (bytes > (1 << 20) || Now() >= deadline) return false;
    std::istringstream row(line);
    std::array<std::string, 10> fields;
    for (auto& field : fields) row >> field;
    if (row.fail() || fields[3] != "0A" || fields[1] != address) continue;
    if (!inode.empty()) return false;
    inode = fields[9];
  }
  if (!table.eof() || inode.empty() || inode == "0") return false;
  namespace fs = std::filesystem;
  std::error_code ec;
  fs::directory_iterator it("/proc/" + std::to_string(pid) + "/fd", ec), end;
  size_t count = 0;
  for (; !ec && it != end; it.increment(ec)) {
    if (++count > 4096 || Now() >= deadline) return false;
    std::error_code error;
    if (fs::read_symlink(it->path(), error) == "socket:[" + inode + "]")
      return true;
  }
  return false;
}

void Probe(const Plan& plan, ProcessIdentity owner, const Json& binding,
           const char*& reason) {
  const auto& cfg = plan.entry.config;
  const auto deadline = Now() + 1500'000'000;
  const auto identity = [&] {
    ProcessRecord process;
    Check(ReadProcess(owner.pid, &process).ok() && process.identity == owner &&
              OwnsListener(owner.pid, "127.0.0.1", cfg.backend, deadline) &&
              OwnsListener(owner.pid, "127.0.0.1", cfg.operations, deadline) &&
              Hash("/proc/" + std::to_string(owner.pid) + "/exe") ==
                  plan.engine &&
              Now() < deadline,
          kBad);
  };
  identity();
  reason = "gateway_observation_unavailable";
  for (const auto* path : {"/livez", "/readyz"}) {
    const auto body = Get(cfg.operations, path, deadline);
    reason = "gateway_backend_not_ready";
    Check(w::HasKeys(body, {"live", "ready", "status"}) && Flag(body, "live") &&
              Flag(body, "ready") && Text(body, "status") == "ready",
          kBad);
    reason = "gateway_observation_unavailable";
  }
  const auto body = Get(cfg.operations, "/v1/config", deadline);
  reason = "gateway_identity_mismatch";
  const auto& listeners = Member(body, "listeners");
  const auto& data = Member(listeners, "public");
  const auto& ops = Member(listeners, "operations");
  Check(Text(body, "profile") == "q4t-config-v1" &&
            Integer(body, "observability_version") == 5 &&
            Sha(body, "protocol_source_sha256") == plan.protocol &&
            Text(data, "host") == "127.0.0.1" &&
            Text(ops, "host") == "127.0.0.1" && Flag(ops, "enabled") &&
            Flag(ops, "unclassified_shares_operations_total") &&
            Integer(data, "port") == uint64_t(cfg.backend) &&
            Integer(ops, "port") == uint64_t(cfg.operations),
        kBad);
  reason = "gateway_capacity_mismatch";
  const auto& limits = Member(body, "limits");
  const auto business = Integer(limits, "business_connections");
  Check(!Flag(limits, "unclassified_shares_total") && business > 0 &&
            business <= INT32_MAX - 16 &&
            Integer(limits, "observation_connections") == 4 &&
            Integer(limits, "control_connections") == 4 &&
            Integer(limits, "public_connection_handlers") == business + 8 &&
            Integer(limits, "operations_connection_handlers") == 8 &&
            Integer(limits, "connection_handlers") == business + 16,
        kBad);
  const auto digest = Sha(binding, "capacity_sha256");
  Check((digest == plan.primary_sha && MatchesCapacity(plan.primary, body)) ||
            (digest == plan.light_sha && MatchesCapacity(plan.light, body)),
        kBad);
  reason = "gateway_client_policy_mismatch";
  const auto& policy = Member(body, "client_policy");
  Check(Text(policy, "profile") == "q4t-gateway-clients-v1" &&
            Flag(policy, "enabled") && Flag(policy, "mutable") &&
            Flag(policy, "credential_values_redacted") &&
            Text(policy, "snapshot") == "startup" &&
            Integer(policy, "clients") == plan.clients.clients.size() &&
            Integer(policy, "revision") == plan.clients.revision &&
            Sha(policy, "sha256") == Sha(binding, "client_policy_sha256") &&
            Sha(policy, "content_sha256") == ClientPolicyDigest(plan.clients),
        kBad);
  reason = "gateway_identity_mismatch";
  identity();
}
}  // namespace q4t::service::native::gateway
