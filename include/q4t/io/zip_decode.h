#pragma once

#include <cstddef>
#include <functional>
#include <string>
#include <string_view>

namespace q4t::io {
enum class ZipDecoded { kOk, kInvalid };
using ZipActive = std::function<bool()>;
ZipDecoded ReadBzip2(std::string_view data, size_t size,
                     const ZipActive& active, std::string* output);
ZipDecoded ReadZipPpmd(std::string_view data, size_t size,
                       const ZipActive& active, std::string* output);
ZipDecoded ReadZipLzma(std::string_view data, size_t size, bool end_marker,
                       const ZipActive& active, std::string* output);
ZipDecoded ReadZipXz(std::string_view data, size_t size,
                     const ZipActive& active, std::string* output);
ZipDecoded ReadZipZstd(std::string_view data, size_t size,
                       const ZipActive& active, std::string* output);
}  // namespace q4t::io
