#pragma once
#include <cstdint>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace q4t::server::grammar {
struct Program;
using Compiled = std::shared_ptr<const Program>;
Compiled CompileEbnf(std::string_view text);
Compiled CompileFormat(std::string_view structural_tag);

// The worker owns the vocabulary for the lifetime of the matcher. The
// compiled program can be shared across independent validation attempts.
class Matcher {
 public:
  Matcher(Compiled program, const std::vector<std::string>& vocabulary,
          const std::vector<int32_t>& stops);
  Matcher(Compiled, std::vector<std::string>&&,
          const std::vector<int32_t>&) = delete;
  ~Matcher();
  bool AcceptToken(int32_t token);
  bool AcceptString(std::string_view bytes);
  bool IsTerminated() const;
  void Fill(std::vector<int32_t>& mask) const;

 private:
  class State;
  std::unique_ptr<State> state_;
};
}  // namespace q4t::server::grammar
