// Request-owned accounting for actual model work used to prepare inputs.
#pragma once

#include "q4t/server/actual_usage.h"
#include "q4t/server/client_policy.h"
#include "q4t/server/object_store.h"

namespace q4t::server {

class ModelPreparation {
 public:
  ModelPreparation(ClientAdmission& clients, ClientIdentity identity,
                   ClientRateLease& rate, uint64_t public_output,
                   uint64_t auxiliary_output, uint64_t preparation_output)
      : clients_(clients),
        identity_(std::move(identity)),
        rate_(rate),
        public_output_(public_output),
        auxiliary_output_(auxiliary_output),
        preparation_output_(preparation_output) {}
  // Actual tokenized input, before any model admission. The first call reserves
  // all output and one RPM; later calls extend input on that same lease.
  ObjectReply ReservePrompt(uint64_t tokens);
  // A native tool may return a spreadsheet after primary generation. The
  // owning handler has already reserved this preparation output on the same
  // RPM/TPM lease. Extend only input, preserving all previously observed work.
  bool ContinueReservation(uint64_t admitted_input,
                           uint64_t completed_output) noexcept;
  // Child generations spend the remaining public response output reservation.
  bool ContinuePublicGeneration(uint64_t admitted_input,
                                uint64_t completed_output) noexcept;
  bool StartStep() noexcept;
  // Native ASR observes encoder chunks and decoder tokens incrementally.
  // A cancelled clip may consume only a fraction of its reserved prompt.
  ActualUsage RateBase() const {
    return {prior_input_ + input_, prior_output_ + output_};
  }
  bool FinishMeasuredStep(const ActualUsage& actual) noexcept;
  // Cumulative tokens from the current step, including a failed/cancelled one.
  void ObserveOutput(uint64_t tokens) noexcept;
  void CloseStep() noexcept;
  bool Reserved() const { return reserved_; }
  uint64_t InputTokens() const { return input_; }
  uint64_t OutputTokens() const { return output_; }
  ClientRateLease& Rate() { return rate_; }
  bool ReadyForPrimary(const ClientIdentity& identity,
                       uint64_t output_limit) const {
    return reserved_ && !pending_ && !started_ && input_ &&
           output_ <= preparation_output_ &&
           rate_.StartedFor(clients_, identity) && output_limit &&
           output_limit <= public_output_ && clients_.OwnsIdentity(identity_) &&
           clients_.OwnsIdentity(identity) &&
           identity_.Index() == identity.Index() &&
           identity_.Id() == identity.Id();
  }

 private:
  ClientAdmission& clients_;
  ClientIdentity identity_;
  ClientRateLease& rate_;
  uint64_t public_output_, auxiliary_output_, preparation_output_;
  uint64_t input_ = 0, output_ = 0, pending_input_ = 0, step_output_ = 0;
  uint64_t prior_input_ = 0, prior_output_ = 0;
  bool reserved_ = false, pending_ = false, started_ = false;
  bool shared_public_output_ = false;
};
}  // namespace q4t::server
