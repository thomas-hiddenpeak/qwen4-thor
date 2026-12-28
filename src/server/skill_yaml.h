#pragma once

#include <map>
#include <string>
#include <string_view>

namespace q4t::server::skill_detail {
// Metadata is checked in the reader. Only the string fields are retained.
using SkillFields = std::map<std::string, std::string>;
bool ParseSkillHeader(std::string_view header, SkillFields* fields);
}  // namespace q4t::server::skill_detail
