#include <fstream>
#include <iostream>
#include <chrono>
#include "q4t/server/file_audio.h"
#include "src/server/file_audio_protocol.h"

using namespace q4t::server;
using namespace std::chrono_literals;
int main(int argc, char** argv) {
  if (int s = MaybeRunFileAudioWorker(argc, argv); s >= 0) return s;
  for (int i = 1; i < argc; ++i) {
    std::ifstream file(argv[i], std::ios::binary);
    if (!file) return 2;
    const std::string src{std::istreambuf_iterator<char>(file), {}};
    auto begin = std::chrono::steady_clock::now();
    FileAudioPcm pcm;
    FileAudioLimits limits;
    limits.timeout_ms = 1800;
    GrammarControl control;
    control.counters = std::make_shared<GrammarWorkerCounters>();
    auto result = DecodeAudioContainer(src, limits, {"client:probe", begin + 2s, {}}, &pcm, control);
    const double ms = std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
    detail::PollRequestWorkers();
    std::cout << argv[i] << " " << int(audio_detail::Detect(src)) << " " << result.http_status << " " << (result.code.empty() ? "-" : result.code)
              << " " << pcm.samples.size() << " " << (pcm.samples.empty() ? "-" : pcm.conversion.GetString("pcm_sha256"))
              << " " << ms << " " << control.counters->started << " " << control.counters->reaped << " " << control.counters->active << std::endl;
  }
}
