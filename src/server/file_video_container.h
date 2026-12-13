#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace q4t::server::video_detail {
inline constexpr std::string_view kEbmlHeader = "\x1a\x45\xdf\xa3";
enum class EbmlTiming { kInvalid, kDeclared, kPacketEnd };
EbmlTiming InspectEbml(std::string_view bytes);

inline uint64_t BigEndianValue(std::string_view bytes) {
  uint64_t value = 0;
  for (unsigned char byte : bytes) value = (value << 8) | byte;
  return value;
}

// A branded file can be classified from its header. Older QuickTime files
// have no ftyp. For those, require complete top-level movie and media atoms
// before routing the input to the isolated worker.
inline bool IsQuickTimeContainer(std::string_view bytes,
                                 bool validate_lengths = false) {
  if (bytes.size() < 8) return false;
  if (bytes.substr(4, 4) == "ftyp") {
    const size_t header = BigEndianValue(bytes.substr(0, 4)) == 1 ? 16 : 8;
    if (bytes.size() < header + 4) return false;
    const auto brand = bytes.substr(header, 4);
    for (auto image :
         {"avif", "avis", "heic", "heix", "hevc", "hevx", "mif1", "msf1"})
      if (brand == image) return false;
    if (!validate_lengths) return true;
  }
  bool movie = false, media = false;
  size_t atoms = 0, offset = 0;
  while (offset < bytes.size()) {
    const auto left = bytes.substr(offset);
    if (++atoms > 65536 || left.size() < 8) return false;
    auto size = BigEndianValue(left.substr(0, 4));
    size_t header = 8;
    if (size == 1) {
      if (left.size() < 16) return false;
      size = BigEndianValue(left.substr(8, 8));
      header = 16;
    } else if (size == 0) {
      size = left.size();
    }
    if (size < header || size > left.size()) return false;
    const auto type = left.substr(4, 4);
    if (type == "ftyp" && (offset != 0 || size < header + 8)) return false;
    movie |= type == "moov" && size >= header + 8;
    media |= type == "mdat" && size > header;
    offset += size;
  }
  return movie && media;
}
}  // namespace q4t::server::video_detail
