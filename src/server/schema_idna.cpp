#include "schema_idna.h"

#include <algorithm>
#include <cstdint>
#include <iterator>
#include <vector>

#include "q4t/text/unicode.h"

namespace q4t::server {
namespace {
namespace unicode = text::unicode;
using Label = std::vector<uint32_t>;

enum Kind : uint8_t { Denied, Valid, Context };
enum class Bidi : uint8_t { L, R, AL, AN, EN, ES, BN, NSM, ON };
enum class Join : uint8_t { L, R, D, T, U, C };
enum Script : uint8_t { Other, Greek, Hebrew, KanaOrHan };
struct Range {
  uint32_t start;
  Kind kind;
  Bidi bidi;
  Join joining;
  Script script;
};
constexpr Range kRanges[] = {
#include "schema_idna_data.inc"
};
const Range& Properties(uint32_t c) {
  return *std::prev(std::ranges::upper_bound(kRanges, c, {}, &Range::start));
}

// RFC 3492 sections 5 and 6. Only ASCII letters, digits and hyphens
// reach this decoder. A label has at most 59 bytes after the ACE prefix.
constexpr uint32_t kBase = 36;
constexpr uint32_t kInitialBias = 72;
uint32_t Threshold(uint32_t k, uint32_t bias) {
  return k <= bias ? 1 : std::min(26u, k - bias);
}
uint32_t Adapt(uint32_t delta, uint32_t length, bool first) {
  delta /= first ? 700 : 2;
  delta += delta / length;
  uint32_t bias = 0;
  while (delta > 455) {
    delta /= kBase - 1;
    bias += kBase;
  }
  return bias + kBase * delta / (delta + 38);
}
bool Decode(std::string_view encoded, Label* out) {
  if (const auto end = encoded.rfind('-'); end != encoded.npos) {
    if (end == 0 || end + 1 == encoded.size()) return false;
    out->assign(encoded.begin(), encoded.begin() + end);
    encoded.remove_prefix(end + 1);
  }
  uint32_t bias = kInitialBias, index = 0, cp = 128;
  while (!encoded.empty()) {
    const uint32_t previous = index;
    uint32_t weight = 1;
    for (uint32_t k = kBase;; k += kBase) {
      if (encoded.empty()) return false;
      const char c = encoded.front();
      encoded.remove_prefix(1);
      if (c == '-') return false;
      const uint32_t digit = c >= 'a' ? c - 'a' : c - '0' + 26;
      if (digit > (UINT32_MAX - index) / weight) return false;
      index += digit * weight;
      const auto t = Threshold(k, bias);
      if (digit < t) break;
      if (weight > UINT32_MAX / (kBase - t)) return false;
      weight *= kBase - t;
    }
    const uint32_t count = out->size() + 1;
    bias = Adapt(index - previous, count, previous == 0);
    if (index / count > 0x10ffff - cp) return false;
    cp += index / count;
    if (cp >= 0xd800 && cp <= 0xdfff) return false;
    index %= count;
    out->insert(out->begin() + index, cp);
    ++index;
  }
  return !out->empty();
}

std::string Encode(const Label& label) {
  auto digit = [](uint32_t x) {
    return static_cast<char>(x < 26 ? 'a' + x : '0' + x - 26);
  };
  std::string result;
  for (auto c : label)
    if (c < 128) result += static_cast<char>(c);
  const uint32_t basic = result.size();
  if (basic) result += '-';
  // Delta is bounded by (0x10ffff + 1) * (label.size() + 1).
  uint32_t handled = basic, bias = kInitialBias, cp = 128, delta = 0;
  while (handled < label.size()) {
    uint32_t next = 0x110000;
    for (auto c : label)
      if (c >= cp) next = std::min(next, c);
    delta += (next - cp) * (handled + 1);
    cp = next;
    for (auto c : label) {
      if (c < cp) ++delta;
      if (c != cp) continue;
      uint32_t q = delta;
      for (uint32_t k = kBase;; k += kBase) {
        const auto t = Threshold(k, bias);
        if (q < t) break;
        result += digit(t + (q - t) % (kBase - t));
        q = (q - t) / (kBase - t);
      }
      result += digit(q);
      bias = Adapt(delta, handled + 1, handled == basic);
      ++handled;
      delta = 0;
    }
    ++delta;
    ++cp;
  }
  return result;
}

// RFC 5892 Appendix A. A transparent mark can intervene on either side
// of a non-joiner. A virama must be immediately adjacent.
bool ContextAllowed(const Label& label, size_t i) {
  const uint32_t before = i ? label[i - 1] : 0;
  const uint32_t after = i + 1 < label.size() ? label[i + 1] : 0;
  auto neighbour = [&](int step) {
    for (int j = static_cast<int>(i) + step;
         j >= 0 && static_cast<size_t>(j) < label.size(); j += step) {
      const auto type = Properties(label[j]).joining;
      if (type != Join::T) return type;
    }
    return Join::U;
  };
  switch (label[i]) {
    case 0x200d:
      return unicode::Lookup(before).combining == 9;
    case 0x200c: {
      if (unicode::Lookup(before).combining == 9) return true;
      const auto left = neighbour(-1), right = neighbour(1);
      return (left == Join::L || left == Join::D) &&
             (right == Join::R || right == Join::D);
    }
    case 0xb7:
      return before == 'l' && after == 'l';
    case 0x375:
      return Properties(after).script == Greek;
    case 0x5f3:
    case 0x5f4:
      return Properties(before).script == Hebrew;
    case 0x30fb:
      return std::ranges::any_of(
          label, [](auto c) { return Properties(c).script == KanaOrHan; });
    default:
      // The two Arabic digit families are checked together below.
      return label[i] - 0x660 < 10 || label[i] - 0x6f0 < 10;
  }
}

bool ValidLabel(const Label& label, SchemaNfc normalize) {
  if (label.front() == '-' || label.back() == '-' ||
      (label.size() >= 4 && label[2] == '-' && label[3] == '-') ||
      unicode::Lookup(label.front()).Has(unicode::kMark))
    return false;
  const auto strong = [](Bidi b) { return b == Bidi::R || b == Bidi::AL; };
  bool rtl = false, ltr = false, european = false, arabic = false;
  Bidi last = Bidi::NSM;
  std::string utf8;
  for (size_t i = 0; i < label.size(); ++i) {
    const auto& p = Properties(label[i]);
    if (p.kind == Denied || (p.kind == Context && !ContextAllowed(label, i)))
      return false;
    rtl |= strong(p.bidi) || p.bidi == Bidi::AN;
    ltr |= p.bidi == Bidi::L;
    european |= p.bidi == Bidi::EN;
    arabic |= p.bidi == Bidi::AN;
    if (p.bidi != Bidi::NSM) last = p.bidi;
    unicode::Append(label[i], &utf8);
  }
  // RFC 5893 section 2 applied per A-label. The allowed property table
  // has no other disallowed RTL classes besides L. Extended Arabic digits
  // have class EN, so this also enforces RFC 5892 A.8/A.9.
  if (rtl &&
      (ltr || (european && arabic) || !strong(Properties(label.front()).bidi) ||
       !(strong(last) || last == Bidi::AN || last == Bidi::EN)))
    return false;
  std::string nfc;
  if (!normalize || !normalize(utf8, &nfc))
    throw SchemaDependencyUnavailable("IDNA2008 normalization failed");
  return nfc == utf8;
}
}  // namespace

bool CheckSchemaIdnaLabel(std::string_view label, SchemaNfc normalize) {
  if (label.size() < 5 || label.size() > 63) return false;
  std::string lower(label);
  for (char& c : lower) {
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    if (c != '-' && !(c >= 'a' && c <= 'z') && !(c >= '0' && c <= '9'))
      return false;
  }
  if (!lower.starts_with("xn--")) return false;
  const auto encoded = std::string_view(lower).substr(4);
  Label points;
  return Decode(encoded, &points) && Encode(points) == encoded &&
         ValidLabel(points, normalize);
}

bool CheckSchemaIdnaLabel(std::string_view label) {
  return CheckSchemaIdnaLabel(label, [](std::string_view s, std::string* out) {
    return unicode::Normalize(s, out);
  });
}
}  // namespace q4t::server
