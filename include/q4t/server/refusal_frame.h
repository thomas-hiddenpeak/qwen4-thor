// Model-output adapter, using ordinary vocabulary bytes, not special tokens.
#pragma once

#include <cstddef>
#include <string_view>

namespace q4t::server {

inline constexpr std::string_view kRefusalOpen = "<q4t_refusal>";
inline constexpr std::string_view kRefusalClose = "</q4t_refusal>";
inline constexpr size_t kRefusalWhitespace = 16;

inline constexpr std::string_view kRefusalInstruction =
    "# Response encoding\n\nWhen declining a request, enclose the reason "
    "for declining between <q4t_refusal> and </q4t_refusal>. For every "
    "answer that fulfills the request, begin directly with the answer and "
    "use the requested text, JSON, or tool format. Leave such answers "
    "unwrapped.";

enum class RefusalPrefix { kOrdinary, kPending, kRefusal };

inline bool RefusalSpace(char c) {
  return c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

// Only the initial final-answer prefix is reserved. After an ordinary byte,
// identical marker bytes are data. Lookahead is bounded even for whitespace.
inline RefusalPrefix ProbeRefusalPrefix(std::string_view text,
                                        size_t* whitespace) {
  *whitespace = 0;
  while (*whitespace < text.size() && RefusalSpace(text[*whitespace])) {
    if (++*whitespace > kRefusalWhitespace) return RefusalPrefix::kOrdinary;
  }
  text.remove_prefix(*whitespace);
  if (text.starts_with(kRefusalOpen)) return RefusalPrefix::kRefusal;
  return kRefusalOpen.starts_with(text) ? RefusalPrefix::kPending
                                        : RefusalPrefix::kOrdinary;
}

}  // namespace q4t::server
