#include "../src/server/shell_memory.h"

#include <stdexcept>

#include "q4t/test.h"

namespace {
using q4t::server::detail::shell::Abort;
using q4t::server::detail::shell::LiveMemory;
using q4t::server::detail::shell::Text;

void Check(bool ok) {
  if (!ok) throw std::runtime_error("shell allocation contract");
}

void Denied(LiveMemory& memory, size_t bytes) {
  try {
    void* block = memory.allocate(bytes);
    memory.deallocate(block, bytes);
  } catch (const Abort&) {
    Check(memory.exhausted());
    return;
  }
  throw std::runtime_error("accepted over-budget allocation");
}

Q4T_TEST(shell_memory_exact_boundary_and_sticky_failure) {
  static_assert(LiveMemory::kLimit == 32 * 1024 * 1024);
  auto* previous = std::pmr::get_default_resource();
  {
    LiveMemory memory;
    Check(std::pmr::get_default_resource() == &memory);
    constexpr size_t size = LiveMemory::kLimit - 1;
    void* first = memory.allocate(size);
    void* last = memory.allocate(1);
    Check(memory.used() == size + 1 && !memory.exhausted());
    Denied(memory, 1);
    Check(memory.used() == size + 1);
    memory.deallocate(first, size);
    memory.deallocate(last, 1);
    Check(memory.used() == 0);
    Denied(memory, 1);
  }
  Check(std::pmr::get_default_resource() == previous);
  return true;
}

Q4T_TEST(shell_memory_reclaims_containers_and_unwinds) {
  auto* previous = std::pmr::get_default_resource();
  try {
    LiveMemory memory;
    for (int i = 0; i < 8; ++i) {
      Check(memory.used() == 0);
      Text text(6 << 20, 'x');
      Check(memory.used() >= text.size());
    }
    Check(memory.used() == 0);
    Denied(memory, static_cast<size_t>(-1));
    throw Abort{};
  } catch (const Abort&) {
    Check(std::pmr::get_default_resource() == previous);
  }
  return true;
}
}  // namespace
