// Offline capacity evidence for an independently approved pair of images.
#pragma once

#include "native_image_pack.h"

namespace q4t::service::native::registration {
void PrintCapacityUsage(const ImageKit& kit);
int RunCapacityTool(int argc, char** argv, const ImageKit& kit);
}  // namespace q4t::service::native::registration
