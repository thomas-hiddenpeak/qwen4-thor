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
           ClientAdmission& admission, const std::string& token) {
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
  std::string body;
  if (operations) {
    body = raw.starts_with("GET /v1/config ")
               ? config
               : R"({"live":true,"ready":true,"status":"ready"})";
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
  std::string reply =
      "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
      std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body;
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
  while (true) {
    pollfd pollers[] = {{data.Get(), POLLIN, 0}, {ops.Get(), POLLIN, 0}};
    Check(poll(pollers, 2, 30000) > 0, "fixture timeout");
    for (const auto& p : pollers)
      if (p.revents & POLLIN)
        Reply(p.fd, p.fd == ops.Get(), config, admission, policy.gateway_token);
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
