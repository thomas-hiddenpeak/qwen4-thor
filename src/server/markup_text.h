#pragma once

#include <string>
#include <string_view>
#include <cstdint>

namespace q4t::server::markup {
// An isolated page worker may prepare its explicit HTTP charset before
// entering the sandbox. No markup bytes are consumed by this step.
void PrepareEncoding(std::string_view charset);
bool Decode(std::string_view input, std::string_view charset, bool xml,
            std::string* out);
bool Reference(std::string_view name, bool xml, uint32_t* code);
bool XmlCharacter(uint32_t c);
bool Space(char c);
std::string Lower(std::string_view value);
}  // namespace q4t::server::markup
