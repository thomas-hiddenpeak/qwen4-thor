// Exercise the native HTTPS worker and HTTP writer without loading a model.
#include <chrono>
#include <cstdlib>

#include "q4t/server/http_response.h"
#include "q4t/server/shell_network.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  const int worker = MaybeRunShellResourceWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 3) return 2;
  ShellNetworkPolicy policy;
  if (!LoadShellNetworkPolicy(argv[1], &policy)) return 3;
  const int fd = std::stoi(argv[2]);
  BinaryAccess access{"client:alpha", std::chrono::steady_clock::now() +
                                         std::chrono::seconds(10), {}};
  const auto reply = ReadShellResource(policy, access, policy.endpoint,
                                       "controlled-provider-test");
  if (reply.ok()) {
    return detail::SendSimple(fd, 200, "OK", reply.value.str,
                              "application/json") ? 0 : 4;
  }
#ifdef Q4T_BASELINE
  detail::SendError(fd, reply.http_status, reply.ClientMessage(), {},
                    reply.ClientCode(), reply.value.GetString("param"));
#else
  detail::SendError(fd, reply);
#endif
  return 0;
}
