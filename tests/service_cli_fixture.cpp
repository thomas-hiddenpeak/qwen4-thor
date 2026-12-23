#include <cstring>

#include "q4t/server/live_worker.h"
#include "q4t/server/sip_service.h"
#include "q4t/service/service_cli.h"

int main(int argc, char** argv) {
  if (argc < 2) return 2;
  if (std::strcmp(argv[1], "service") == 0)
    return q4t::service::RunService(argc, argv);
  if (std::strcmp(argv[1], "live-transport-check") == 0)
    return q4t::server::RunLiveTransportCheck(argc, argv);
  if (std::strcmp(argv[1], "--live-worker-exec") == 0)
    return q4t::server::RunPinnedLiveWorker(argc, argv);
  return 2;
}
