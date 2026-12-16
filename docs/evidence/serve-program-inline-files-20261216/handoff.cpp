// Compile once against each independent set of headers and libraries.
#include <fstream>

#include "tests/server_responses_program_test.cpp"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int s = MaybeRunProgramWorker(argc, argv); s >= 0) return s;
  if (int s = MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  if (argc != 4) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  StateCipher cipher(objects);
  const std::string mode = argv[3];
  if (mode == "write") {
    auto parent = Create(cipher, "text(typeof file);");
    std::ofstream stream(argv[2]);
    stream << OutputJson(parent);
    return stream.good() ? 0 : 2;
  }
  std::ifstream stream(argv[2]);
  const std::string body(std::istreambuf_iterator<char>(stream), {});
  Json emitted;
  auto reply = Run(cipher, Array({Parse(body)}), &emitted);
  if (mode == "reject") {
    std::printf("reject %d %s emitted=%zu\n", reply.http_status,
                reply.code.c_str(), emitted.array.size());
    return reply.http_status == 400 && emitted.array.empty() ? 0 : 1;
  }
  if (!Ok(reply) || emitted.array.size() != 1) return 1;
  auto result = emitted.array[0].GetString("result");
  std::printf("expect=%s observed=%s\n", mode.c_str(), result.c_str());
  return result == mode ? 0 : 1;
}
