// Offline stream probe. Each input is a complete public Chat resource.
#include <sys/socket.h>
#include <unistd.h>
#include <iostream>
#include <thread>
#include "q4t/server/chat_storage.h"
#include "q4t/server/http_response.h"
#include "q4t/server/request_json.h"
#include "q4t/server/output_schema.h"
int main() {
  using namespace q4t::server;
  using namespace std::chrono_literals;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json row;
    if (!q4t::io::ParseJson(line, &row, true, kApplicationJsonLimits) ||
        !row.Has("completion") || !row.Has("options")) return 1;
    int sockets[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets)) return 2;
    std::string wire;
    std::thread read([&] {
      char buf[8192];
      ssize_t count;
      while ((count = recv(sockets[0], buf, sizeof(buf), 0)) > 0)
        wire.append(buf, count);
    });
    {
      detail::HttpResponseContext http(sockets[1]);
      SendChatReplay(sockets[1], *row.Find("completion"), *row.Find("options"),
                     {"client:a", std::chrono::steady_clock::now() + 5s, {}});
    }
    shutdown(sockets[1], SHUT_WR);
    read.join();
    close(sockets[0]);
    close(sockets[1]);
    q4t::io::Json output;
    output.type = q4t::io::Json::Type::kString;
    output.str = std::move(wire);
    std::cout << OutputJson(output) << '\n';
  }
}
