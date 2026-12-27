#include "internal.h"
#include <algorithm>
#include <iterator>
namespace q4t::server::regex {
namespace {
struct Property {
  std::string_view key;
  size_t offset, count;
};
#include "unicode.inc"
}  // namespace
bool Scalar(uint32_t c) { return c <= kLast && (c < 0xd800 || c > 0xdfff); }
std::u32string Decode(std::string_view input) {
  std::u32string out;
  out.reserve(input.size());
  for (size_t i = 0; i < input.size();) {
    uint32_t c = static_cast<uint8_t>(input[i++]);
    if (c >= 128) {
      Require(c >= 0xc2 && c <= 0xf4);
      const int n = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
      c &= 0x3f >> n;
      for (int j = 0; j < n; ++j) {
        Require(i < input.size());
        const auto b = static_cast<uint8_t>(input[i++]);
        Require((b & 0xc0) == 0x80);
        c = (c << 6) | (b & 63);
      }
      Require(Scalar(c) && (n < 2 || c >= 0x800) && (n < 3 || c >= 0x10000));
    }
    out.push_back(c);
  }
  return out;
}
bool Contains(const Ranges& ranges, uint32_t c) {
  auto it = std::lower_bound(ranges.begin(), ranges.end(), c,
                             [](Range r, uint32_t v) { return r.second < v; });
  return it != ranges.end() && it->first <= c;
}
Ranges Unite(Ranges ranges) {
  std::sort(ranges.begin(), ranges.end());
  size_t used = 0;
  for (auto [lo, hi] : ranges) {
    if (used && ranges[used - 1].second + 1 >= lo) {
      auto& end = ranges[used - 1].second;
      end = std::max(end, hi);
    } else
      ranges[used++] = {lo, hi};
  }
  ranges.resize(used);
  return ranges;
}
Ranges Intersect(const Ranges& a, const Ranges& b) {
  Ranges result;
  size_t i = 0, j = 0;
  while (i < a.size() && j < b.size()) {
    auto lo = std::max(a[i].first, b[j].first),
         hi = std::min(a[i].second, b[j].second);
    if (lo <= hi) result.emplace_back(lo, hi);
    if (a[i].second < b[j].second)
      ++i;
    else
      ++j;
  }
  return result;
}
Ranges Subtract(const Ranges& a, const Ranges& b) {
  Ranges result;
  size_t i = 0;
  for (auto [lo, hi] : a) {
    while (i < b.size() && b[i].second < lo) ++i;
    for (size_t j = i; j < b.size() && b[j].first <= hi; ++j) {
      if (b[j].first > lo) result.emplace_back(lo, b[j].first - 1);
      lo = std::max(lo, b[j].second + 1);
    }
    if (lo <= hi) result.emplace_back(lo, hi);
  }
  // Class differences must skip surrogates at either cut. An interval
  // spanning the gap can also lose both of its only scalar endpoints.
  for (auto& [lo, hi] : result) {
    if (lo == 0xd800) lo = 0xe000;
    if (hi == 0xdfff) hi = 0xd7ff;
  }
  std::erase_if(result, [](Range r) { return r.first > r.second; });
  return result;
}
Ranges Complement(const Ranges& ranges, bool unicode) {
  return Subtract({{0, unicode ? kLast : 255}}, ranges);
}
Ranges Fold(Ranges ranges, bool unicode) {
  Ranges extra;
  for (auto [lo, hi] : ranges) {
    auto it =
        std::lower_bound(std::begin(kFolds), std::end(kFolds), Range{lo, 0});
    for (; it != std::end(kFolds) && it->first <= hi; ++it)
      if (unicode || (it->first < 128 && it->second < 128))
        extra.emplace_back(it->second, it->second);
  }
  if (extra.empty()) return ranges;
  ranges.insert(ranges.end(), extra.begin(), extra.end());
  return Unite(std::move(ranges));
}
std::span<const Range> CaseTable() { return kFolds; }
std::span<const Range> PropertyTable(std::string_view key) {
  auto it = std::lower_bound(
      std::begin(kProperties), std::end(kProperties), key,
      [](const Property& p, std::string_view k) { return p.key < k; });
  if (it == std::end(kProperties) || it->key != key) return {};
  return {kIntervals + it->offset, it->count};
}
Ranges PropertyRanges(std::string_view key) {
  auto values = PropertyTable(key);
  Require(values.data() != nullptr);
  return {values.begin(), values.end()};
}
}  // namespace q4t::server::regex
