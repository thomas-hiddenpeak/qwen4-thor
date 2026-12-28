#include "internal.h"

namespace q4t::server::regex {
// Exact divisibility by coefficient * 10^-scale. Intersection with the
// caller's number grammar independently enforces decimal spelling.
Graph Graph::Multiple(uint32_t coefficient, int32_t scale) {
  Require(coefficient > 0);
  Bound(coefficient <= 4096 && scale >= -16384 && scale <= 16384);
  Graph graph;
  auto digit = [&](size_t a, uint32_t c, size_t b) {
    graph.Character(a, b, {{c, c}});
  };
  auto row = [&] {
    std::vector<size_t> nodes;
    for (uint32_t i = 0; i < coefficient; ++i) nodes.push_back(graph.Node());
    return nodes;
  };
  auto modulo = row();
  graph.Assert(kStart, modulo[0]);
  digit(kStart, '-', modulo[0]);
  auto decimal_edges = [&](size_t from, uint32_t rem,
                           const std::vector<size_t>& targets) {
    for (uint32_t d = 0; d < 10; ++d)
      digit(from, '0' + d, targets[(rem * 10 + d) % coefficient]);
  };
  for (uint32_t rem = 0; rem < coefficient; ++rem)
    decimal_edges(modulo[rem], rem, modulo);
  if (scale < 0) {
    // Require a zero suffix after a divisible prefix without growing the
    // modulus exponentially. Signed zero also satisfies every multiple.
    const auto tail = graph.Node();
    size_t at = modulo[0];
    for (int i = 0; i < -scale; ++i) {
      auto next = i + 1 == -scale ? tail : graph.Node();
      digit(at, '0', next);
      at = next;
    }
    digit(kStart, '0', tail);
    const auto negative = graph.Node();
    digit(kStart, '-', negative);
    digit(negative, '0', tail);
    graph.Assert(tail, kEnd);
    const auto decimal = graph.Node();
    digit(tail, '.', decimal);
    digit(decimal, '0', decimal);
    graph.Assert(decimal, kEnd);
    return graph;
  }
  std::vector<uint32_t> powers{1 % coefficient};
  std::vector<std::vector<size_t>> fractions{row()};
  for (int i = 0; i < scale; ++i) {
    powers.push_back(powers.back() * 10 % coefficient);
    fractions.push_back(row());
  }
  for (uint32_t rem = 0; rem < coefficient; ++rem) {
    if (rem * powers[scale] % coefficient == 0) graph.Assert(modulo[rem], kEnd);
    digit(modulo[rem], '.', fractions[0][rem]);
    for (int i = 0; i <= scale; ++i) {
      auto at = fractions[i][rem];
      if (rem * powers[scale - i] % coefficient == 0) graph.Assert(at, kEnd);
      if (i < scale) decimal_edges(at, rem, fractions[i + 1]);
    }
  }
  digit(fractions[scale][0], '0', fractions[scale][0]);
  return graph;
}
}  // namespace q4t::server::regex
