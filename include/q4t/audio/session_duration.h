// The transport owner selects the wall/sample clock bound. Per-turn audio and
// allocation budgets are independent of the session lifetime.
#pragma once

#include <cstdint>

namespace q4t::audio {
enum class AudioSessionDuration { kRealtime, kOutboundSip };

constexpr uint64_t AudioSessionSeconds(AudioSessionDuration duration) {
  return duration == AudioSessionDuration::kOutboundSip ? 7200 : 3600;
}
}  // namespace q4t::audio
