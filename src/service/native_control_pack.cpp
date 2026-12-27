// Operator pins are independent of any model build.
#include "native_image_pack.h"
#include "native_registration.h"

namespace q4t::service::native::registration {
namespace {
constexpr Program kImages[] = {
#include "control.inc"
#include "guardian.inc"
#include "ingress.inc"
#include "cuda_probe.inc"
#include "device_control.inc"
#include "resource_control.inc"
#include "control_enter.inc"
};
static_assert(std::size(kImages) == 7);

std::string Manifest() {
  auto files = Object({});
  for (const auto& [name, digest] : kImages)
    files.object.emplace_back(std::string("bin/") + name, String(digest));
  return Canonical(Object({{"format", String("q4t-managed-control-v1")},
                           {"files", files},
                           {"entry", String("bin/q4t")},
                           {"tls", Boolean(true)}})) +
         "\n";
}

}  // namespace
}  // namespace q4t::service::native::registration

int main(int argc, char** argv) {
  using namespace q4t::service::native::registration;
  return RunImageTool(argc, argv,
                      {"q4t-control-pack", "bin", kImages, Manifest()});
}
