#pragma once

#include "file_package.h"

namespace q4t::server::file_detail {
ObjectReply WriteSkillZip(const Package& files, const BinaryAccess& access,
                          size_t limit, std::string* archive);
}  // namespace q4t::server::file_detail
