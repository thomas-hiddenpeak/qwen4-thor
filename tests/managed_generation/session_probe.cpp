// Manual CPU-only substitute for the signed CUDA program in the test package.
#include <unistd.h>

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char**) {
  namespace fs = std::filesystem;
  const auto root =
      fs::read_symlink("/proc/self/exe").parent_path().parent_path();
  std::string mode;
  if (argc != 1 || !(std::ifstream(root / "device-mode") >> mode)) return 3;
  std::ofstream(root / "attempt", std::ios::app) << getpid() << '\n';
  constexpr auto good =
      R"({"version":1,"ok":true,"cuda_code":0,"stage":"complete"})";
  if (mode == "device-probe-slow" || mode == "device-probe-revoke")
    usleep(2'100'000);
  if (mode == "device-timeout" || mode == "device-stop") sleep(30);
  if (mode == "device-late") {
    std::cout << good << std::flush;
    sleep(30);
    return 0;
  }
  if (mode == "device-invalid-ecc") {
    std::cout << R"({"version":1,"ok":0,"cuda_code":214,"stage":"launch"})";
    return 1;
  }
  if (mode == "device-ecc" || mode == "device-late-ecc") {
    std::cout << R"({"version":1,"ok":false,"cuda_code":214,"stage":"launch"})"
              << std::flush;
    if (mode == "device-late-ecc") sleep(30);
    return 1;
  }
  if (mode == "device-empty") return 0;
  if (mode == "device-oversized") std::cout << std::string(4097, ' ');
  if (mode == "device-malformed")
    std::cout
        << R"({"version":1,"ok":false,"ok":true,"cuda_code":0,"stage":"complete"})";
  else if (mode == "device-numerical")
    std::cout
        << R"({"version":1,"ok":false,"cuda_code":0,"stage":"numerical"})";
  else
    std::cout << good;
  return mode == "device-exit" ? 1 : 0;
}
