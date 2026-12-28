// Text-format reader shared by the offline Unicode table generators.
#pragma once
#include <cstdint>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace q4t::ucd {
using Row = std::vector<std::string>;
inline uint32_t Hex(const std::string& s) { return std::stoul(s, nullptr, 16); }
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
}  // namespace q4t::ucd
