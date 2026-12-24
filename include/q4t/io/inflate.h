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
// Fixed caller-owned scratch. On failure discard the whole buffer.
bool InflateRawInto(std::string_view input, std::span<char> scratch);
}  // namespace q4t::io
