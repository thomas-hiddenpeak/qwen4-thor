#pragma once

#include "grammar.h"
#include "syntax.h"

namespace q4t::server::grammar {
struct Instruction {
  enum Kind : uint8_t { kReturn, kByte, kCall, kFork, kJump, kFail };
  Kind kind = kFail;
  uint8_t low = 0;
  uint8_t high = 0;
  int next = 0;
  int other = 0;
};

struct Program {
  // Returning to the outermost continuation is the sole accepting state.
  std::vector<Instruction> code{{Instruction::kReturn}};
  int start = 0;
};

class Builder {
 public:
  using View = std::string_view;
  int Add(Instruction instruction);
  int Reserve();
  void Bind(int location, int target);
  int Jump(int start, int after);
  int Fork(int left, int right);
  int Literal(View bytes, int after);
  int Byte(int low, int high, int after);
  int Emit(const Syntax& syntax, int after);
  Compiled Finish(int root);

 private:
  Program program_;
};
}  // namespace q4t::server::grammar
