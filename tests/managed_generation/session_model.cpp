// CPU-only synthetic Chat. Real policy administrator and usage counters.
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>

#include "native_state.h"
#include "progress_packet.h"
#include "q4t/server/client_policy_admin.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using namespace q4t::server;

OwnedFd Listener(int port) {
  OwnedFd fd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  int flag = 1;
  Check(fd.Get() >= 0 &&
            !setsockopt(fd.Get(), SOL_SOCKET, SO_REUSEADDR, &flag,
                        sizeof(flag)) &&
            !bind(fd.Get(), reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) &&
            !listen(fd.Get(), 8),
        "fixture listener");
  return fd;
}

void Reply(int fd, bool operations, const std::string& config,
           ClientAdmission& admission, const std::string& token,
           const std::filesystem::path& root, OwnedFd& waiting) {
  OwnedFd peer(accept4(fd, nullptr, nullptr, SOCK_CLOEXEC));
  timeval timeout{2, 0};
  Check(peer.Get() >= 0 && !setsockopt(peer.Get(), SOL_SOCKET, SO_RCVTIMEO,
                                       &timeout, sizeof(timeout)),
        "peer");
  std::string raw;
  while (raw.size() < 16384) {
    std::array<char, 4096> piece;
    const auto n = recv(peer.Get(), piece.data(), piece.size(), 0);
    if (n <= 0) return;
    raw.append(piece.data(), n);
    auto end = raw.find("\r\n\r\n");
    if (end == raw.npos) continue;
    if (operations) break;
    auto size = raw.find("Content-Length: ");
    Check(size < end, "missing body");
    if (raw.size() >= end + 4 + std::stoul(raw.substr(size + 16))) break;
  }
  std::string body, status = "200 OK";
  bool extra = false;
  if (operations) {
    std::string mode;
    std::ifstream(root / "health-mode") >> mode;
    if (raw.starts_with("GET /v1/config ")) {
      body = config;
    } else if (raw.starts_with("GET /healthz ")) {
      body = R"({"status":"ok","gpu_healthy":true})";
      if (mode == "timeout") {
        waiting = std::move(peer);
        std::ofstream(root / "waiting") << "held\n";
        return;
      }
      waiting.Reset();
      if (mode == "ple" || mode == "cuda" || mode == "duplicate" ||
          mode == "contradiction" || mode == "extra" || mode == "truncated") {
        if (mode != "contradiction") status = "503 Service Unavailable";
        body = mode == "ple" ? R"({"status":"unhealthy","gpu_healthy":true})"
                             : R"({"status":"unhealthy","gpu_healthy":false})";
        if (mode == "duplicate") body.insert(1, R"("gpu_healthy":true,)");
        extra = mode == "extra";
        if (mode == "truncated") body.pop_back();
      }
    } else if (mode == "bad-ready" && raw.starts_with("GET /readyz ")) {
      body =
          R"({"live":true,"ready":true,"status":"ready","gpu_healthy":false})";
    } else if (mode == "bad-state" && raw.starts_with("GET /readyz ")) {
      status = "503 Service Unavailable";
      body = R"({"live":true,"ready":false,"status":"unknown"})";
    } else if (mode == "not-ready" && raw.starts_with("GET /readyz ")) {
      status = "503 Service Unavailable";
      body = R"({"live":true,"ready":false,"status":"memory_pressure"})";
    } else {
      body = R"({"live":true,"ready":true,"status":"ready"})";
    }
  } else {
    Check(raw.starts_with("POST /v1/chat/completions ") &&
              raw.contains("X-Q4T-Gateway-Token: " + token + "\r\n"),
          "model authorization");
    const auto key =
        raw.contains("X-Q4T-Client-Id: alpha\r\n") ? "alpha" : "beta";
    ClientRateLease lease;
    Check(lease.Reserve(admission, admission.Authenticate(key, token), 3, 5) ==
              ClientRateResult::kAllowed,
          "fixture allowance");
    lease.Start();
    lease.Completion(2);
    lease.Settle();
    const auto content =
        raw.contains("json_schema") ? R"({\"ok\":true})" : "42";
    body =
        std::string(R"({"id":"test","choices":[{"finish_reason":"stop",)") +
        R"("message":{"role":"assistant","content":")" + content +
        R"("}}],"usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}})";
  }
  std::string reply = "HTTP/1.1 " + status +
                      "\r\nContent-Type: application/json\r\nContent-Length: " +
                      std::to_string(body.size()) +
                      "\r\nConnection: close\r\n\r\n" + body;
  if (extra) reply += "x";
  Check(send(peer.Get(), reply.data(), reply.size(), MSG_NOSIGNAL) ==
            ssize_t(reply.size()),
        "reply");
}

int Serve(int argc, char** argv) {
  const auto get = [&](std::string_view key) {
    for (int n = 2; n + 1 < argc; ++n)
      if (key == argv[n]) return std::string(argv[n + 1]);
    throw std::runtime_error("missing fixture option");
  };
  const auto path = get("--client-policy-file");
  const auto root = std::filesystem::path(path).parent_path();
  const auto index = std::string(getenv("Q4T_MODEL_GENERATION"));
  std::ofstream(root / ("executed-" + index)) << "model\n";
  if (std::ifstream forced(root / "exit-status"); forced) {
    int code = 0;
    Check(bool(forced >> code), "fixture exit code");
    return code;
  }
  std::ifstream file(root / ("config-" + index));
  std::string config;
  std::getline(file, config);
  GatewayClientPolicy policy;
  ClientAdmission admission;
  Check(LoadGatewayClientPolicy(path, &policy).ok() &&
            policy.sha256 == get("--client-policy-sha256") &&
            admission.Configure(policy).ok(),
        "model policy");
  ClientPolicyStartup startup;
  auto admin = StartClientPolicyAdmin(
      admission, 8, 3,
      [](GatewayClientPolicy, uint64_t) {
        return q4t::Status::Fail("fixture is read only");
      },
      startup);
  Check(admin && startup.restore_required, "model administrator");
  auto data = Listener(std::stoi(get("--port")));
  auto ops = Listener(std::stoi(get("--operations-port")));
  OwnedFd waiting;
  // A journal resumed without a usage receipt waits a full minute before
  // the first request. Keep the ordinary peer's shorter idle bound.
  const int idle_ms = std::stoull(index) > 2 ? 80000 : 30000;
  const bool progress = std::filesystem::exists(root / "progress-mode");
  const bool stability = std::filesystem::exists(root / "stable-window");
  uint64_t sequence = 0, next = 0;
  const auto origin = Now();
  while (true) {
    pollfd pollers[] = {{data.Get(), POLLIN, 0}, {ops.Get(), POLLIN, 0}};
    if (progress && Now() >= next) {
      const char* field = getenv("Q4T_PROGRESS_FD");
      const auto limit = stability ? 680'000'000'000 : 45'000'000'000;
      Check(field && Now() < origin + limit, "private stream");
      const auto fd = Number(field, 1'000'000);
      char unused;
      Check(!recv(fd, &unused, 1, MSG_DONTWAIT), "permit not closed");
      std::string mode;
      std::ifstream(root / "progress-mode") >> mode;
      std::vector<progress_fixture::Row> rows;
      if (mode == "stalled" || mode == "waiting") {
        rows.push_back(progress_fixture::Delayed(origin));
        if (mode == "waiting") rows[0][4] = 9;
      }
      const auto frame = progress_fixture::Packet(
          ++sequence, Now(), std::stoull(getenv("Q4T_CONTROLLER_GENERATION")),
          std::stoull(index), getenv("Q4T_SERVICE_ID"), rows,
          mode == "successful" ? 1 : 0);
      if (mode != "paused")
        send(fd, frame.data(), frame.size(), MSG_DONTWAIT | MSG_NOSIGNAL);
      next = Now() + 100'000'000;
    }
    const auto n = poll(pollers, 2, progress ? 25 : idle_ms);
    Check(n > 0 || (progress && n == 0), "fixture timeout");
    for (const auto& p : pollers)
      if (p.revents & POLLIN)
        Reply(p.fd, p.fd == ops.Get(), config, admission, policy.gateway_token,
              root, waiting);
  }
}
}  // namespace

int main(int argc, char** argv) {
  try {
    return Serve(argc, argv);
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
