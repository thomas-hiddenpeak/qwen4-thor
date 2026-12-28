#include "q4t/text/voice_consent.h"

#include <string>

#include "q4t/text/unicode.h"

namespace q4t::text {
namespace {
Status Normalize(std::string_view source, size_t limit, std::string* out) {
  if (source.empty() || source.size() > limit)
    return Status::Fail("Consent text is empty or exceeds its byte budget");
  size_t at = 0;
  uint32_t cp;
  while (at < source.size()) {
    if (!unicode::Read(source, &at, &cp))
      return Status::Fail("Consent text contains invalid or hidden characters");
    const auto p = unicode::Lookup(cp);
    if (!cp || (p.Has(unicode::kHidden) && !p.Has(unicode::kSpace)))
      return Status::Fail("Consent text contains invalid or hidden characters");
  }
  std::string canonical, expanded, folded;
  auto status = unicode::Normalize(source, &canonical);
  if (!status) return status;
  at = 0;
  while (unicode::Read(canonical, &at, &cp)) unicode::Fold(cp, &expanded);
  status = unicode::Normalize(expanded, &folded);
  if (!status) return status;
  std::string retained;
  at = 0;
  while (unicode::Read(folded, &at, &cp)) {
    const auto p = unicode::Lookup(cp);
    if (p.Has(unicode::kSpace | unicode::kPunctuation)) continue;
    if (!p.Has(unicode::kLetter | unicode::kDecimal | unicode::kMark))
      return Status::Fail("Consent text contains a non-speech symbol");
    unicode::Append(cp, &retained);
  }
  if (retained.empty()) return Status::Fail("Consent text contains no speech");
  *out = std::move(retained);
  return {};
}
}  // namespace

Status MatchVoiceConsentTranscript(std::string_view transcript,
                                   std::string_view expected, bool* matches) {
  if (!matches) return Status::Fail("Missing consent comparison owner");
  std::string observed, trusted;
  auto status = Normalize(transcript, 64 * 1024, &observed);
  if (status) status = Normalize(expected, 16 * 1024, &trusted);
  if (!status) return status;
  *matches = observed == trusted;
  return {};
}
}  // namespace q4t::text
