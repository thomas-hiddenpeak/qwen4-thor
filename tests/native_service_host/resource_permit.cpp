// A real resource reader paused at the launch boundary. No model or GPU.
#include "native_resource_observer.h"

#include <unistd.h>

#include <iostream>

int main(int argc, char** argv) {
  using namespace q4t::service::native;
  try {
    Check(argc == 4, "expected installation, service and digest");
    const auto binding = resources::Bind(argv[1], argv[2], argv[3]);
    resources::Service(binding, argv[2]);
    const auto authorized = resources::PinAdmission(binding);
    resources::Observer sample(argv[1], argv[2], argv[3]);
    const auto end = Now() + 2'000'000'000;
    sample.Step();
    while (sample.Busy() && Now() < end) {
      usleep(1000);
      sample.Step(false);
    }
    const auto* row = sample.Snapshot();
    Check(row && authorized() && !sample.Busy(), "missing original authority");
    const auto sampled = Integer(*row, "sampled_monotonic_ns");
    std::cout << "observed" << std::endl;
    std::string reply;
    Check(std::getline(std::cin, reply) && reply == "changed", "no withdrawal");
    Check(sample.Snapshot() == row && !authorized() && sample.Snapshot() == row,
          "old sample authorized or expired");
    const auto age = Now() - sampled;
    Check(age < 2'000'000'000 && sample.Close(), "cleanup or expiry");
    std::cout << age << std::endl;
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
