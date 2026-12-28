// Operator pins are independent of any model build.
#include "native_business_pack.h"
#include "native_capacity_pack.h"
#include "native_image_pack.h"
#include "native_registration.h"
#include "native_package_format.h"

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
  return Canonical(package::Control(files)) + "\n";
}

}  // namespace
}  // namespace q4t::service::native::registration

int main(int argc, char** argv) {
  using namespace q4t::service::native::registration;
  const ImageKit kit{"q4t-control-pack", "bin", kImages, Manifest()};
  if (argc > 1 && (std::string_view(argv[1]) == "prepare-capacity" ||
                   std::string_view(argv[1]) == "prepare-capacity-v30"))
    return RunCapacityTool(argc, argv, kit);
  if (argc > 1 && (std::string_view(argv[1]) == "stage-pair" ||
                   std::string_view(argv[1]) == "stage-pair-v30"))
    return RunServiceTool(argc, argv, kit);
  const int status = RunImageTool(argc, argv, kit);
  if (status == 2) {
    PrintCapacityUsage(kit);
    PrintServiceUsage(kit);
  }
  return status;
}
