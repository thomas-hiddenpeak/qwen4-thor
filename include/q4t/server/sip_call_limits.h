// Native outgoing SIP setup, connected media, and finite teardown deadlines.
#pragma once

#include <chrono>

#include "q4t/audio/session_duration.h"

namespace q4t::server {
inline constexpr auto kSipRingTimeout = std::chrono::minutes(3);
inline constexpr auto kSipConnectedLifetime = std::chrono::seconds(
    audio::AudioSessionSeconds(audio::AudioSessionDuration::kOutboundSip));
inline constexpr auto kSipByeTimeout = std::chrono::seconds(5);
// The recording stage opens before dialing and must survive the final drain.
inline constexpr auto kSipRecordingStageLifetime =
    kSipRingTimeout + kSipConnectedLifetime + std::chrono::minutes(1);
}  // namespace q4t::server
