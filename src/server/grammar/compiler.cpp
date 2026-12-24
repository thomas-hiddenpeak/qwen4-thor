#include "program.h"

#include <algorithm>
#include <array>
#include <bit>
#include <stdexcept>

#include "q4t/server/structured_admission.h"
#include "q4t/text/unicode.h"

namespace q4t::server::grammar {
using I = Instruction;
namespace {
void Limit(bool ok) {
  if (!ok) throw std::length_error("compiled grammar budget exceeded");
}
using E = Expression;
using View = std::string_view;
std::vector<Range> Merge(const E& node) {
  auto sorted = node.ranges;
  std::sort(sorted.begin(), sorted.end());
  int next = 0;
  std::vector<Range> result;
  for (auto [low, high] : sorted) {
    if (high < next) continue;
    if (node.negate) {
      if (next < low) result.emplace_back(next, low - 1);
    } else if (!result.empty() && next >= low) {
      result.back().second = high;
    } else {
      result.emplace_back(low, high);
    }
    next = high + 1;
  }
  if (node.negate && next <= 0x10ffff) result.emplace_back(next, 0x10ffff);
  return result;
}

class Compiler {
 public:
  Compiler(Builder& builder, const Syntax& syntax)
      : out_(builder), syntax_(syntax), entries_(syntax.nodes.size(), -1) {}
  int Compile(int after) {
    int result = Entry(syntax_.root, after);
    // Rule calls reserve a jump and queue the body. A recursive reference or
    // a long chain of aliases cannot recurse through the C++ call stack.
    for (size_t i = 0; i < pending_.size(); ++i) {
      int id = pending_[i];
      int address = Code(id, 0);
      out_.Bind(entries_[id], address);
    }
    return result;
  }

 private:
  int Entry(int id, int after) {
    if (entries_[id] < 0) {
      entries_[id] = out_.Reserve();
      pending_.push_back(id);
    }
    return out_.Jump(entries_[id], after);
  }
  int AnyTail(size_t count, int after) {
    while (count--) after = out_.Byte(128, 191, after);
    return after;
  }
  // Within a fixed UTF-8 width the byte representation is ordered. Split at
  // the first unequal byte. Only the two boundary suffixes need subdivision.
  int Interval(View lo, View hi, int after) {
    if (lo.empty()) return after;
    uint8_t first = lo.front(), last = hi.front();
    lo.remove_prefix(1);
    hi.remove_prefix(1);
    if (first == last) return out_.Byte(first, last, Interval(lo, hi, after));
    const bool lower = lo.find_first_not_of('\x80') != View::npos;
    const bool upper = hi.find_first_not_of('\xbf') != View::npos;
    int start = -1;
    if (first + lower <= last - upper)
      start = out_.Byte(first + lower, last - upper, AnyTail(lo.size(), after));
    if (lower) {
      std::string end(lo.size(), '\xbf');
      start =
          out_.Fork(start, out_.Byte(first, first, Interval(lo, end, after)));
    }
    if (upper) {
      std::string begin(hi.size(), '\x80');
      start =
          out_.Fork(start, out_.Byte(last, last, Interval(begin, hi, after)));
    }
    return start;
  }
  int Characters(const E& node, int after) {
    // Split by encoding width and omit isolated surrogate values. A lead
    // byte is admitted only if some in-range scalar can still complete it.
    constexpr Range spans[] = {{0, 127},
                               {128, 2047},
                               {2048, 0xd7ff},
                               {0xe000, 0xffff},
                               {65536, 0x10ffff}};
    int result = -1;
    for (auto [first, last] : Merge(node)) {
      for (auto [lo, hi] : spans) {
        if (first > hi || last < lo) continue;
        std::string a, b;
        text::unicode::Append(std::max(first, lo), &a);
        text::unicode::Append(std::min(last, hi), &b);
        result = out_.Fork(result, Interval(a, b, after));
      }
    }
    return result < 0 ? out_.Add({I::kFail}) : result;
  }
  int Repeat(const E& node, int after) {
    int child = node.children[0];
    // Shared powers keep counted schema strings compact even for large
    // limits. Ranges partition at the largest power of two with no overlap.
    std::array<int, 26> exact{}, below{};
    exact[0] = Entry(child, 0);
    int maximum = node.maximum, minimum = node.minimum;
    int end = after;
    if (maximum < 0) {
      int loop = out_.Reserve();
      out_.Bind(loop, out_.Fork(after, out_.Jump(exact[0], loop)));
      end = loop;
      maximum = minimum;
    }
    int extra = maximum - minimum;
    int largest = std::bit_width(static_cast<unsigned>(maximum));
    Limit(largest <= int(exact.size()));
    for (int k = 1; k < largest; ++k) {
      exact[k] = out_.Jump(exact[k - 1], exact[k - 1]);
      below[k] = out_.Fork(below[k - 1], out_.Jump(exact[k - 1], below[k - 1]));
    }
    for (int k = 0; k < largest; ++k)
      if ((extra >> k) & 1)
        end = out_.Fork(out_.Jump(below[k], after), out_.Jump(exact[k], end));
    for (int k = 0; k < largest; ++k)
      if ((minimum >> k) & 1) end = out_.Jump(exact[k], end);
    return end;
  }
  int Code(int id, int after) {
    auto& node = syntax_.nodes[id];
    switch (node.kind) {
      case E::kBytes:
        return out_.Literal(node.text, after);
      case E::kScalars:
        return Characters(node, after);
      case E::kCall:
        return Entry(syntax_.definitions.at(node.text), after);
      case E::kRepeat:
        return Repeat(node, after);
      case E::kSequence:
        for (auto it = node.children.rbegin(); it != node.children.rend(); ++it)
          after = Code(*it, after);
        return after;
      case E::kChoice: {
        int head = -1;
        for (int child : node.children)
          head = out_.Fork(head, Code(child, after));
        return head < 0 ? out_.Add({I::kFail}) : head;
      }
    }
    throw std::runtime_error("invalid grammar instruction");
  }
  Builder& out_;
  const Syntax& syntax_;
  std::vector<int> entries_, pending_;
};
}  // namespace

int Builder::Add(I item) {
  auto& code = program_.code;
  constexpr size_t count =
      (kCompiledGrammarLimit - sizeof(Program)) / sizeof(I);
  Limit(code.size() < count);
  if (code.size() == code.capacity())
    code.reserve(std::min(count, code.size() * 2));
  code.push_back(item);
  return static_cast<int>(code.size() - 1);
}
int Builder::Reserve() { return Add({I::kFail}); }
void Builder::Bind(int location, int target) {
  program_.code.at(location) = I{I::kJump, 0, 0, target};
}
int Builder::Jump(int start, int after) {
  if (start == 0) return after;
  if (after == 0) return start;
  return Add({I::kCall, 0, 0, start, after});
}
int Builder::Fork(int left, int right) {
  if (left < 0 || left == right) return right;
  if (right < 0) return left;
  return Add({I::kFork, 0, 0, left, right});
}
int Builder::Byte(int low, int high, int after) {
  return Add({I::kByte, uint8_t(low), uint8_t(high), after});
}
int Builder::Literal(View bytes, int after) {
  for (auto it = bytes.rbegin(); it != bytes.rend(); ++it) {
    unsigned char c = *it;
    after = Byte(c, c, after);
  }
  return after;
}
int Builder::Emit(const Syntax& syntax, int after) {
  return Compiler(*this, syntax).Compile(after);
}
Compiled Builder::Finish(int root) {
  program_.start = root;
  return std::make_shared<Program>(std::move(program_));
}
Compiled CompileEbnf(View source) {
  Builder builder;
  return builder.Finish(builder.Emit(ParseEbnf(source), 0));
}
}  // namespace q4t::server::grammar
