#pragma once

#include <string>
#include <string_view>
#include <cstdint>

namespace q4t::server::markup {
// Before isolation, prepare the HTTP charset, or a bounded set of legacy
// encodings if only the (as yet unread) document can declare its charset.
void PrepareEncoding(std::string_view charset);
bool Decode(std::string_view input, std::string_view charset, bool xml,
            std::string* out, std::string_view* wide_encoding = nullptr);
bool Reference(std::string_view name, bool xml, uint32_t* code);
bool XmlCharacter(uint32_t c);
bool Space(char c);
std::string Lower(std::string_view value);
}  // namespace q4t::server::markup
