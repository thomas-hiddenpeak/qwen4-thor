#pragma once

#include <gst/sdp/sdp.h>

#include "rtp_formats.h"

namespace q4t::service {
bool SelectLiveRtpAudio(const GstSDPMedia* media, LiveRtpCodec* selected,
                        bool static_g711 = false);
}  // namespace q4t::service
