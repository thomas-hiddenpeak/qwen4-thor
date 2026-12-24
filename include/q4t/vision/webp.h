// Still WebP decoding inside the bounded file worker. The caller enforces
// its RIFF policy and pixel budget before requesting any allocation.
#pragma once

#include <cstdint>
#include <string_view>
#include <vector>

namespace q4t::vision::webp {
inline constexpr char kVersion[] = "q4t-native-webp-1";
const char* SourceSha256();
// Output is packed RGB for model input or straight RGBA for a preview.
bool Decode(std::string_view source, int width, int height, int out_width,
            int out_height, bool preview, std::vector<uint8_t>* output);
}  // namespace q4t::vision::webp
