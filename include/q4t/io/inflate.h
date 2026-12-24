#pragma once

#include <cstddef>
#include <functional>
#include <span>
#include <string>
#include <string_view>

namespace q4t::io {
// One raw DEFLATE stream. The caller bounds the expected size and checks
// the container checksum. Never publish a partial result.
bool InflateRaw(std::string_view input, size_t expected,
                const std::function<bool()>& active, std::string* output);
// Decode one stream at the start of a container with a trailing checksum.
// On success scratch is full and consumed points just past the final block.
// On failure discard the whole buffer.
bool InflateRawPrefix(std::string_view input, std::span<char> scratch,
                      size_t* consumed);
}  // namespace q4t::io
