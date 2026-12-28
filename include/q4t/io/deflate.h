#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace q4t::io {

// The isolated workers use one zlib stream (RFC 1950) at level 6. Leave the
// caller's buffer intact on a size failure. Allocation errors reach the
// worker's existing resource handler.
bool EncodeZlib(std::string_view input, size_t limit, std::string* output);
uint32_t PngCrc32(std::string_view input);

inline constexpr char kDeflateVersion[] = "q4t-deflate-1";
const char* DeflateSourceSha256();

}  // namespace q4t::io
