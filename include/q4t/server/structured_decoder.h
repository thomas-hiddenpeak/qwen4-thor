#pragma once

#include <cstdint>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "q4t/server/output_constraints.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/schema_receipt.h"
#include "q4t/status.h"

namespace q4t::server {

class TokenSampler;
struct SampledToken;

#ifdef Q4T_ENABLE_XGRAMMAR
inline constexpr bool kStructuredDecodingAvailable = true;
#else
inline constexpr bool kStructuredDecodingAvailable = false;
#endif
inline constexpr char kGrammarRevision[] = "q4t-grammar-v1";
// Source compatibility for existing clients of this header.
inline constexpr auto& kXGrammarRevision = kGrammarRevision;

// Called before CLI/model initialization; -1 means an ordinary invocation.
int MaybeRunGrammarWorker(int argc, char** argv);

// Host-only adapter. Immutable decoded token bytes must exactly match the
// response decoder; empty/special and padded ids are never normal text.
class StructuredDecoder {
 public:
  // Last observed transport phase. A reply wait includes matching and any
  // scheduling delay. CPU deltas cover only the sampled part of a slow step.
  struct StepTimeout {
    const char* phase = "send";
    uint64_t step = 0;
    int64_t elapsed_us = 0;
    int64_t phase_us = 0;
    int64_t max_poll_gap_us = 0;
    int64_t sampled_us = -1;
    int64_t worker_cpu_us = -1;
  };

  ~StructuredDecoder();
  static Status Create(const OutputConstraints& plan,
                       const std::vector<std::string>& decoded_vocab,
                       int model_vocab, const std::vector<int32_t>& stop_ids,
                       std::unique_ptr<StructuredDecoder>* out,
                       const GrammarControl& control = {},
                       GrammarFailure* failure = nullptr);
  // Masks before greedy or explicit sampler selection, then accepts the
  // selected token exactly once. No unmasked fallback on failure. A sampler
  // requires sample; caller commits its history after successful acceptance.
  // forced_token >= 0 must itself be grammar-allowed and finite. A rejected
  // forced token leaves the matcher unchanged; it is never substituted later.
  Status Select(std::span<const uint16_t> logits, int32_t* token,
                int32_t forced_token = -1, TokenSampler* sampler = nullptr,
                SampledToken* sample = nullptr,
                std::span<const uint8_t> additional_mask = {});
  bool Terminated() const;
  GrammarFailure Failure() const;
  const StepTimeout* TimedOutStep() const;
  // Read after Select/termination on the request's owning thread. Receipt
  // production never loads optional validation libraries in the parent.
  const std::vector<SchemaReceipt>& Receipts() const;

 private:
  struct Impl;
  explicit StructuredDecoder(std::unique_ptr<Impl> impl);
  std::unique_ptr<Impl> impl_;
};

}  // namespace q4t::server
