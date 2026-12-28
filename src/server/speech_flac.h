// Native, bounded FLAC output for the existing mono PCM16 speech contract.
#pragma once

#include "q4t/trace/sha256.h"
#include "speech_encode_protocol.h"

namespace q4t::server::speech_encode_detail {
class FlacEncoder {
 public:
  explicit FlacEncoder(const SpeechEncodeLimits& limits)
      : input_(limits.max_samples * 2), output_(limits.max_output_bytes) {}

  // The caller provides at most 2048 samples per operation. A final empty
  // packet is valid only after real samples. The caller owns backpressure.
  Failure Append(std::string_view pcm, bool final, std::string* packet);
  io::Json Receipt(bool streaming) const;

 private:
  trace::Sha256Stream input_, output_;
  std::string pending_;
  uint32_t frame_ = 0;
  bool done_ = false;
};

bool ValidCodecModules(SpeechFormat format, const io::Json* modules);
}  // namespace q4t::server::speech_encode_detail
