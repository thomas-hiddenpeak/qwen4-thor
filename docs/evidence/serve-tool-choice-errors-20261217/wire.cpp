// Send the original planner errors through the native HTTP writer.
#include <sys/socket.h>
#include <unistd.h>

#include <iostream>
#include <string>

#include "q4t/server/http_response.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!Parse(line, &row)) return 1;
    ObjectReply reply;
    reply.http_status = row.GetInt("status");
    reply.code = row.GetString("code");
    reply.message = row.GetString("message");
    reply.value = Object({{"param", String(row.GetString("param"))}});
    if (reply.ok() || reply.http_status < 400) return 2;
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair)) return 3;
    q4t::server::detail::SendError(pair[0], reply);
    close(pair[0]);
    std::string wire;
    char buffer[4096];
    for (;;) {
      const auto n = read(pair[1], buffer, sizeof buffer);
      if (n < 0 || wire.size() > 8192) return 4;
      if (!n) break;
      wire.append(buffer, n);
    }
    close(pair[1]);
    std::cout << OutputJson(String(wire)) << '\n';
  }
}
