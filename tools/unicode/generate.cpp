// Regenerate offline from the Unicode 15.1.0 text files. No ICU or model data.
#include "q4t/text/unicode.h"

#include <algorithm>
#include <array>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using namespace q4t::text::unicode;
using Row = std::vector<std::string>;
using Codes = std::array<uint32_t, 3>;
using Table = std::map<uint32_t, Codes>;
uint32_t Hex(const std::string& s) { return std::stoul(s, nullptr, 16); }
Codes Mapping(std::string s) {
  std::istringstream in(s);
  Codes codes{};
  size_t count = 0;
  while (in >> s) codes.at(count++) = Hex(s);
  return codes;
}
void Rows(const std::string& path, auto action) {
  std::ifstream input(path);
  std::string line, field;
  if (!input) throw std::runtime_error("missing Unicode data");
  while (std::getline(input, line)) {
    std::istringstream data(line.substr(0, line.find('#')));
    Row row;
    while (std::getline(data, field, ';')) {
      field.erase(0, field.find_first_not_of(" \t"));
      field.erase(field.find_last_not_of(" \t\r") + 1);
      row.push_back(field);
    }
    if (row.empty() || row.front().empty()) continue;
    auto dots = row[0].find("..");
    auto first = Hex(row[0]);
    auto end = dots == std::string::npos ? first : Hex(row[0].substr(dots + 2));
    for (auto c = first; c <= end; ++c) action(c, row);
  }
  if (!input.eof()) throw std::runtime_error("Unicode input failed");
}
void Print(const char* name, const Table& rows) {
  std::cout << "constexpr Mapping " << name << "[] = {\n";
  for (const auto& [cp, m] : rows)
    std::cout << "  {" << cp << "," << m[0] << "," << m[1] << "," << m[2]
              << "},\n";
  std::cout << "};\n";
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 1;
  std::string folder = std::string(argv[1]) + "/";
  std::ifstream readme(folder + "ReadMe.txt");
  std::string text((std::istreambuf_iterator<char>(readme)), {});
  if (text.find("Version 15.1.0 ") == std::string::npos) return 2;
  std::vector<Properties> props(0x110000);
  Table decomposition, folds;
  uint32_t first = 0;
  Rows(folder + "UnicodeData.txt", [&](uint32_t cp, const Row& r) {
    if (r.at(1).ends_with(", First>")) {
      first = cp;
      return;
    }
    auto& cat = r.at(2);
    uint16_t flags = 0;
    if (cat.front() == 'L') flags |= kLetter;
    if (cat.front() == 'M') flags |= kMark;
    if (cat.front() == 'P') flags |= kPunctuation;
    if (cat.front() == 'N') flags |= kNumber;
    if (cat == "Nd") flags |= kDecimal;
    if (cat == "Cc" || cat == "Cf") flags |= kHidden;
    if (!r.at(5).empty() && r[5].front() != '<') {
      decomposition[cp] = Mapping(r[5]);
      flags |= kDecomposition;
    }
    auto cc = static_cast<uint8_t>(std::stoul(r.at(3)));
    for (auto i = r[1].ends_with(", Last>") ? first : cp; i <= cp; ++i)
      props.at(i) = {flags, cc};
  });
  Rows(folder + "PropList.txt", [&](uint32_t cp, const Row& r) {
    if (r.at(1) == "White_Space") props.at(cp).flags |= kSpace;
  });
  Rows(folder + "CaseFolding.txt", [&](uint32_t cp, const Row& r) {
    if (r.at(1) == "C" || r[1] == "F") {
      folds[cp] = Mapping(r.at(2));
      props.at(cp).flags |= kCaseFold;
    }
  });
  std::set<uint32_t> excluded;
  Rows(folder + "DerivedNormalizationProps.txt",
       [&](uint32_t cp, const Row& r) {
         if (r.at(1) == "Full_Composition_Exclusion") excluded.insert(cp);
         if (r[1] == "NFC_QC" && r.at(2) == "N")
           props.at(cp).flags |= kNotNormalized;
       });
  std::map<std::pair<uint32_t, uint32_t>, uint32_t> pairs;
  std::map<uint32_t, uint8_t> first_class;
  for (auto& [cp, m] : decomposition) {
    if (!m[1] || excluded.contains(cp)) continue;
    pairs[{m[0], m[1]}] = cp;
    props.at(m[0]).flags |= kJoinsRight;
    props.at(m[1]).flags |= kJoinsLeft;
    const auto cc = props.at(m[1]).combining;
    auto& lowest = first_class[m[0]];
    if (cc && (!lowest || cc < lowest)) lowest = cc;
  }
  for (uint32_t cp = 0x1100; cp < 0x1113; ++cp) props[cp].flags |= kJoinsRight;
  for (uint32_t cp = 0x1161; cp < 0x1176; ++cp) props[cp].flags |= kJoinsLeft;
  for (uint32_t cp = 0x11a8; cp < 0x11c3; ++cp) props[cp].flags |= kJoinsLeft;
  for (uint32_t cp = 0; cp < props.size(); ++cp) {
    auto& p = props[cp];
    auto start = cp, end = cp;
    while (decomposition.contains(start)) start = decomposition.at(start)[0];
    while (decomposition.contains(end)) {
      const auto& m = decomposition.at(end);
      end = m[1] ? m[1] : m[0];
    }
    if (props[start].combining || props[start].Has(kJoinsLeft))
      p.flags |= kJoinsLeft;
    if (p.Has(kJoinsLeft)) p.flags |= kJoinsRight;
    // A lower-class mark can reorder ahead of a precomposed accent.
    // Keep the starter in its edit span only when such a mark can
    // actually compose with an intermediate starter in the chain.
    if (p.Has(kNotNormalized)) {
      const auto cc = props[end].combining;
      if (cc > 1 || (!cc && props[end].Has(kJoinsRight)))
        p.flags |= kJoinsRight;
    } else if (props[end].combining) {
      for (auto base = cp; decomposition.contains(base);) {
        const auto& m = decomposition.at(base);
        const auto lowest = first_class[m[0]];
        if (lowest && lowest < props[m[1]].combining)
          p.flags |= kJoinsRight;
        base = m[0];
      }
    }
  }
  if (decomposition.size() != 2061 || pairs.size() != 941 ||
      folds.size() != 1530)
    throw std::runtime_error("unexpected Unicode 15.1 data");
  std::cout
      << "// Generated by tools/unicode/generate.cpp from Unicode 15.1.0.\n"
      << "// See third_party/licenses/unicode for copyright and permission.\n"
      << "constexpr Range kProperties[] = {\n";
  for (uint32_t cp = 0; cp < props.size(); ++cp) {
    const auto& p = props[cp];
    if (cp >= 128 && p.flags == props[cp - 1].flags &&
        p.combining == props[cp - 1].combining)
      continue;
    std::cout << "  {" << cp << ",{" << p.flags << "," << +p.combining
              << "}},\n";
  }
  std::cout << "};\nconstexpr Pair kPairs[] = {\n";
  for (auto& [pair, joined] : pairs)
    std::cout << "  {" << pair.first << "," << pair.second << "," << joined
              << "},\n";
  std::cout << "};\n";
  Print("kDecompose", decomposition);
  Print("kFold", folds);
  return std::cout.flush() ? 0 : 3;
}
