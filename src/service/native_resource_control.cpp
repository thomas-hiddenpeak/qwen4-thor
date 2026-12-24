// Explicit standalone installation control. No command dispatch to children.
#include "native_resource_admin.h"

#include <unistd.h>

#include <cstdio>
#include <exception>

int main(int argc, char** argv) {
  using namespace q4t::service::native;
  if (argc == 2 && std::string_view(argv[1]) == "--help") {
    std::puts(
        "q4t-resource-control init --directory DIR --service-id UUID "
        "--runtime-uid UID --runtime-gid GID --memory-high-mib MIB "
        "--memory-max-mib MIB --tasks-max COUNT\n"
        "q4t-resource-control init-resume|status|renew|remove "
        "--directory DIR --service-id UUID");
    return 0;
  }
  try {
    // The public directory is 0755 from creation. Private objects use
    // explicit 0700 and 0600 modes even before their first write.
    umask(0022);
    uid_t real, effective, saved;
    Check(getresuid(&real, &effective, &saved) == 0 && !real && !effective &&
              !saved,
          "explicit administrative identity required");
    const auto reply = resources::admin::Dispatch(argc, argv);
    std::puts(profiles::Canonical(reply).c_str());
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "Resource operation failed. %s\n", e.what());
    return 1;
  }
}
