// Dedicated entry for managed releases. The model runs from its own payload.
#include <cstdio>
#include <string_view>

#include "q4t/service/service_cli.h"

int main(int argc, char** argv) {
  if (argc < 2 || std::string_view(argv[1]) != "service") {
    std::fputs("Use q4t service --help for managed operations.\n", stderr);
    return 2;
  }
  return q4t::service::RunService(argc, argv);
}
