// Build-specific image pins live in the external verifier, never in its input.
#pragma once

#include <span>
#include <string>

namespace q4t::service::native::registration {
struct Program {
  const char* name;
  const char* digest;
};

struct ImageKit {
  const char* tool;
  const char* directory;
  std::span<const Program> images;
  std::string manifest;
};

int RunImageTool(int argc, char** argv, const ImageKit& kit);
}  // namespace q4t::service::native::registration
