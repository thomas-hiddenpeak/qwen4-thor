#pragma once

namespace q4t::server {

// A target token can be final for the client before it enters the model KV.
// The next verification (or plain fallback) must still consume that token.
class MtpPublishedToken {
 public:
  explicit MtpPublishedToken(int token) : token_(token) {}

  int Pending() const { return token_ >= 0 ? 1 : 0; }

  bool Mark(int token) {
    if (Pending() || token < 0) return false;
    token_ = token;
    return true;
  }

  // Number of leading tokens already charged and delivered, or a mismatch.
  int Acknowledge(int token) {
    if (!Pending()) return 0;
    if (token_ != token) return -1;
    token_ = -1;
    return 1;
  }

 private:
  int token_;
};

// A speculative step consumes the pending bonus and k draft tokens. Use
// subtraction so malformed/near-limit positions cannot overflow the check.
inline bool MtpStepFits(int position, int max_len, int max_prefill, int k) {
  return position >= 0 && position < max_len && k > 0 &&
         k < max_prefill && k < max_len - position;
}

// Ordinary decode emits its last allowed token without consuming it. A full
// generation step needs room for its pending correction after k+1 inputs.
inline bool MtpGenerationStepFits(int position, int max_len, int max_prefill,
                                  int k, int output_remaining) {
  return MtpStepFits(position, max_len, max_prefill, k) &&
         output_remaining > 0 && k < output_remaining - 1 &&
         k < max_len - position - 1;
}

// A single plain input must leave room for a full speculative step and
// its pending output. Check before incrementing near the context limit.
inline bool MtpLeadFits(int prompt, int max_len, int max_prefill, int k,
                        int output_remaining) {
  return prompt > 0 && prompt < max_len && output_remaining > 1 &&
         MtpGenerationStepFits(prompt + 1, max_len, max_prefill, k,
                               output_remaining - 1);
}

// Compatibility name for existing sequential callers and diagnostics.
inline bool MtpSequentialStepFits(int position, int max_len, int max_prefill,
                                  int k, int output_remaining) {
  return MtpGenerationStepFits(position, max_len, max_prefill, k,
                               output_remaining);
}

}  // namespace q4t::server
