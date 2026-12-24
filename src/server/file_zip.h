#pragma once

#include "file_package.h"

namespace q4t::server::file_detail {
// Private worker result. Only a validated container using another method may
// request one compatibility worker under the original request deadline.
inline constexpr char kLegacyZipRequired[] = "legacy_zip_codec_required";
ObjectReply LoadLegacyZip();
bool LegacyZipReady();
ObjectReply DecodeLegacyEntry(std::string_view single_entry, size_t size,
                              const BinaryAccess& access, std::string* output);

ObjectReply WriteSkillZip(const Package& files, const BinaryAccess& access,
                          size_t limit, std::string* archive);
}  // namespace q4t::server::file_detail
