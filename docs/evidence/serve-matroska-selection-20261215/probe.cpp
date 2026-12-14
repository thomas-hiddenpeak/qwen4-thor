#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include "q4t/server/file_video.h"
#include "../src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  int status = MaybeRunFileVideoWorker(argc, argv);
  if (status >= 0) return status;
  for (int i = 1; i < argc; ++i) {
    std::ifstream f(argv[i], std::ios::binary);
    if (!f) return 1;
    std::string source(std::istreambuf_iterator<char>(f), {});
    FileVideoPixels out;
    FileVideoLimits limits;
    limits.sample_frames = 4;
    BinaryAccess access{"client:recording", std::chrono::steady_clock::now() +
                                                std::chrono::seconds(8), {}};
    GrammarControl control;
    control.counters = std::make_shared<GrammarWorkerCounters>();
    auto reply = DecodeVideoContainer(source, limits, access, &out, control);
    auto row = Object({{"path", String(argv[i])}, {"sha256", String(Digest(source))},
                       {"code", String(reply.code)}, {"http", Number(reply.http_status)},
                       {"valid", Number(reply.ok())}, {"count", Number(out.scanned_frames)},
                       {"workers",Number(control.counters->started)},{"duration", Number(out.duration_ns)}, {"frames", Array()}});
    if (reply.ok()) Set(&row, "frames", *out.conversion.GetArray("frames"));
    if (reply.ok()) Set(&row, "conversion", out.conversion);
    std::cout << OutputJson(row) << '\n' << std::flush;
  }
}
