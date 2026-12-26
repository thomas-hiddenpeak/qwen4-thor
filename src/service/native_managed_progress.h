// Private observation of a single registered model. A missing stream
// provides neither an execution fault nor a stable-service receipt.
#pragma once

#include <array>
#include <map>
#include <optional>

#include "native_state.h"

namespace q4t::service::native::managed {
class Progress {
 public:
  void Attach(OwnedFd input, ProcessIdentity owner, uint64_t controller,
              uint64_t generation, const std::string& boot,
              const std::string& service) noexcept;
  void Ready(uint64_t now);
  void Poll() noexcept;
  bool Available(uint64_t now) const;
  bool Overdue(uint64_t now) const;
  bool Stable(uint64_t now) const;

 private:
#ifdef Q4T_MANAGED_PREFLIGHT_FIXTURE
  friend struct ProgressFixture;
#endif
  struct Row {
    uint64_t deadline, stage, stage_since, wait, wait_since;
    uint64_t work, id, since, completed, last, updated;
    uint64_t first_overdue = 0;
    bool Valid(uint64_t observed, unsigned version, const Row* prior) const;
    void Assess(uint64_t observed, unsigned version, const Row* prior);
  };
  bool Accept(std::string_view bytes, uint64_t now);
  void Unknown() noexcept;
  OwnedFd input_;
  std::array<uint64_t, 5> identity_{};
  std::string boot_, service_;
  std::map<uint64_t, Row> rows_;
  uint64_t sequence_ = 0, observed_ = 0, successes_ = 0, steps_ = 0;
  uint64_t ready_ = 0;
  std::optional<uint64_t> baseline_;
  bool complete_ = false, overdue_ = false;
};
}  // namespace q4t::service::native::managed
