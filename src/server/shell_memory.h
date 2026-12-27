// Interpreter-owned allocations in one disposable, single-threaded worker.
// The caller's wire buffers and immutable input snapshot have separate caps.
#pragma once

#include <cstddef>
#include <exception>
#include <memory_resource>
#include <string>

namespace q4t::server::detail::shell {

struct Abort {};
class LiveMemory final : public std::pmr::memory_resource {
 public:
  static constexpr size_t kLimit = 32u << 20;

  // Installed only after the dedicated process enters its sandbox. No server
  // thread or other worker shares this process. Restore on every return path.
  LiveMemory() : previous_(std::pmr::set_default_resource(this)) {}
  ~LiveMemory() override { std::pmr::set_default_resource(previous_); }
  LiveMemory(const LiveMemory&) = delete;
  LiveMemory& operator=(const LiveMemory&) = delete;

  size_t used() const { return used_; }
  bool exhausted() const { return exhausted_; }

 private:
  void* do_allocate(size_t bytes, size_t alignment) override {
    if (exhausted_ || bytes > kLimit - used_) {
      exhausted_ = true;
      throw Abort{};
    }
    void* block = previous_->allocate(bytes, alignment);
    used_ += bytes;
    return block;
  }
  void do_deallocate(void* block, size_t bytes, size_t alignment) override {
    if (bytes > used_) std::terminate();
    previous_->deallocate(block, bytes, alignment);
    used_ -= bytes;
  }
  bool do_is_equal(const memory_resource& other) const noexcept override {
    return &other == this;
  }

  std::pmr::memory_resource* previous_;
  size_t used_ = 0;
  bool exhausted_ = false;
};

using Text = std::pmr::string;
template <class T>
Text Decimal(T n) {
  return Text(std::to_string(n));
}
}  // namespace q4t::server::detail::shell
