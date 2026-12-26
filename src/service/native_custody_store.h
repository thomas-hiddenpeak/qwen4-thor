// Private shared transaction scope. Keep both journals pinned across dispatch
// and across each model-first cleanup step, never during normal supervision.
#pragma once

#include "native_custody.h"

namespace q4t::service::native::outer {
class Tree::Journals {
 public:
  Journals(const std::string& path, const std::string& id, int pinned);
  ~Journals();
  const Json& Core() const;
  const Json& Outer() const;
  void Update(const Json& candidate);
  void Activate();
  void Retire(const char* role, const std::string& ticket);

 private:
  class Pair;
  std::unique_ptr<Pair> pair_;
};
}  // namespace q4t::service::native::outer
