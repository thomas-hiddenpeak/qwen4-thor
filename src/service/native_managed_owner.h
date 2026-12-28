// Private roles of the same native Guardian executable. No command templates.
#pragma once

#include "native_state.h"

namespace q4t::service::native::managed {
struct Bootstrap {
  std::string state, id, lease, file, digest;
  int instance_fd, lease_fd;
  ProcessIdentity launcher;
  std::vector<std::string> controller;
  Json versions;
};

int Supervise(int argc, char** argv);
Bootstrap OpenRoot(int argc, char** argv);
int Control(int argc, char** argv);
}  // namespace q4t::service::native::managed
