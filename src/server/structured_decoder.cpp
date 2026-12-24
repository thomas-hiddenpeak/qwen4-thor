#include "q4t/server/structured_decoder.h"
#include "q4t/server/structured_admission.h"
#include "q4t/server/sampling.h"

#include <time.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <exception>
#include <limits>
#include <utility>

#include "grammar_worker_internal.h"

namespace q4t::server {
#ifdef Q4T_ENABLE_XGRAMMAR
struct StructuredDecoder::Impl {
  using Clock = std::chrono::steady_clock;
  explicit Impl(int size) : vocab(size), mask((size + 31) / 32, -1) {}
  std::unique_ptr<detail::GrammarProcess> process;
  int vocab;
  std::vector<int32_t> mask;
  bool masked = false;
  bool terminated = false;
  std::vector<SchemaReceipt> receipts;
  GrammarFailure failure = GrammarFailure::kNone;
  StepTimeout timing;
  Clock::time_point started, phase_start, last_poll, next_sample;
  Clock::time_point first_sample;
  int64_t first_cpu_us = -1;

  static int64_t Micros(Clock::duration duration) {
    return std::chrono::duration_cast<std::chrono::microseconds>(duration)
        .count();
  }

  void BeginStep() {
    const uint64_t number = timing.step + 1;
    timing = {};
    timing.step = number;
    started = last_poll = Clock::now();
    next_sample = started + std::chrono::milliseconds(100);
    first_cpu_us = -1;
  }

  void Poll(Clock::time_point now) {
    timing.max_poll_gap_us =
        std::max(timing.max_poll_gap_us, Micros(now - last_poll));
    last_poll = now;
    if (now < next_sample) return;
    // Only sample an owned child during an unusually long transfer. Missing
    // CPU clocks do not cancel a request or constitute a zero-usage sample.
    next_sample = now + std::chrono::milliseconds(200);
    clockid_t id;
    timespec cpu{};
    if (process->Pid() <= 0 || clock_getcpuclockid(process->Pid(), &id) ||
        clock_gettime(id, &cpu))
      return;
    const int64_t us = cpu.tv_sec * 1000000 + cpu.tv_nsec / 1000;
    if (first_cpu_us < 0) {
      first_sample = now;
      first_cpu_us = us;
    } else if (us >= first_cpu_us) {
      timing.sampled_us = Micros(now - first_sample);
      timing.worker_cpu_us = us - first_cpu_us;
    }
  }

  Status Timeout(Clock::time_point when) {
    failure = GrammarFailure::kTimeout;
    if (timing.step) {
      timing.elapsed_us = Micros(when - started);
      timing.phase_us = Micros(when - phase_start);
    }
    if (process->Pid() > 0) process->Stop();
    return Status::Fail("grammar operation time limit exceeded");
  }

  Status Transfer(void* data, size_t bytes, bool write,
                  Clock::time_point deadline, const char* phase = "send") {
    if (timing.step) {
      timing.phase = phase;
      phase_start = Clock::now();
    }
    auto status = process->Transfer(data, bytes, write, deadline, [this] {
      if (timing.step) Poll(Clock::now());
      return false;
    });
    if (!status) {
      failure = process->Failure();
      // Transfer already stopped its child. Exclude cleanup time.
      if (failure == GrammarFailure::kTimeout)
        return Timeout(std::max(last_poll, deadline));
      return status;
    }
    // poll may wake in time, then the handler can be descheduled before
    // consuming the final bytes. A complete read alone cannot commit a step.
    const auto now = Clock::now();
    if (now >= deadline) {
      if (timing.step) Poll(now);
      return Timeout(now);
    }
    return status;
  }

  Status Receive(std::chrono::steady_clock::time_point deadline,
                 bool ready = false) {
    detail::GrammarReply reply;
    auto status = Transfer(&reply, sizeof(reply), false, deadline, "reply");
    if (!status) return status;
    if (reply.magic != detail::kGrammarWireMagic || reply.flags > 3 ||
        reply.reserved || reply.receipts > 128) {
      failure = GrammarFailure::kWorker;
      process->Stop();
      return Status::Fail("invalid grammar worker response");
    }
    if (reply.code != detail::WorkerCode::kOk) {
      if (!ready && timing.step == 0 && !reply.flags && !reply.words &&
          !reply.receipts) {
        if (reply.code == detail::WorkerCode::kInvalidRegex) {
          failure = GrammarFailure::kInvalidRegex;
          process->Stop();
          return Status::Fail("invalid regular expression in output constraint");
        }
        if (reply.code == detail::WorkerCode::kInvalidLark) {
          failure = GrammarFailure::kInvalidLark;
          process->Stop();
          return Status::Fail("invalid Lark grammar in output constraint");
        }
      }
      if (reply.code == detail::WorkerCode::kEmptyResponse && !ready &&
          timing.step == 0) {
        failure = GrammarFailure::kEmptyResponse;
        process->Stop();
        return Status::Fail("response schema has no valid value");
      }
      failure = reply.code == detail::WorkerCode::kResource
                    ? GrammarFailure::kResource
                : reply.code == detail::WorkerCode::kDependency
                    ? GrammarFailure::kDependency
                    : GrammarFailure::kWorker;
      process->Stop();
      return Status::Fail(
          failure == GrammarFailure::kResource
              ? "grammar worker resource limit exceeded"
          : failure == GrammarFailure::kDependency
              ? "structured output validation dependency unavailable"
              : "grammar worker compilation or matching failed");
    }
    process->ReportRss(reply.reported_rss_bytes);
    const bool done = (reply.flags & 1) != 0;
    const bool restricted = (reply.flags & 2) != 0;
    const size_t expected = (ready || done) ? 0 : mask.size();
    if (reply.words != expected || (ready && (reply.flags || reply.receipts)) ||
        (done && restricted)) {
      failure = GrammarFailure::kWorker;
      process->Stop();
      return Status::Fail("invalid grammar worker mask shape");
    }
    if (expected)
      status = Transfer(mask.data(), expected * sizeof(int32_t), false,
                        deadline, "mask");
    if (!status) return status;
    std::vector<SchemaReceipt> next(reply.receipts);
    if (!next.empty())
      status = Transfer(next.data(), next.size() * sizeof(SchemaReceipt), false,
                        deadline, "receipts");
    if (!status) return status;
    if (timing.step) {
      timing.phase = "verify";
      phase_start = Clock::now();
    }
    if (next.size() < receipts.size() ||
        !std::equal(receipts.begin(), receipts.end(), next.begin())) {
      failure = GrammarFailure::kWorker;
      process->Stop();
      return Status::Fail("grammar worker changed completed value receipts");
    }
    const auto now = Clock::now();
    if (now >= deadline) return Timeout(now);
    terminated = done;
    masked = restricted;
    receipts = std::move(next);
    return {};
  }
};
#else
struct StructuredDecoder::Impl {};
#endif

StructuredDecoder::StructuredDecoder(std::unique_ptr<Impl> impl)
    : impl_(std::move(impl)) {}
StructuredDecoder::~StructuredDecoder() = default;

GrammarFailure StructuredDecoder::Failure() const {
#ifdef Q4T_ENABLE_XGRAMMAR
  return impl_->failure;
#else
  return GrammarFailure::kUnavailable;
#endif
}

const StructuredDecoder::StepTimeout* StructuredDecoder::TimedOutStep() const {
#ifdef Q4T_ENABLE_XGRAMMAR
  if (impl_->failure == GrammarFailure::kTimeout && impl_->timing.step)
    return &impl_->timing;
#endif
  return nullptr;
}

Status StructuredDecoder::Create(const OutputConstraints& plan,
                                 const std::vector<std::string>& decoded_vocab,
                                 int model_vocab,
                                 const std::vector<int32_t>& stop_ids,
                                 std::unique_ptr<StructuredDecoder>* out,
                                 const GrammarControl& control,
                                 GrammarFailure* failure) {
  out->reset();
  if (failure) *failure = GrammarFailure::kNone;
#ifdef Q4T_ENABLE_XGRAMMAR
  if (!plan.active || plan.structural_tag.empty() ||
      plan.structural_tag.size() > detail::kGrammarDescriptionLimit ||
      model_vocab <= 0 ||
      model_vocab > 300000 || decoded_vocab.empty() ||
      decoded_vocab.size() > static_cast<size_t>(model_vocab) ||
      stop_ids.empty() || stop_ids.size() > 32)
    return Status::Fail("invalid grammar/vocabulary configuration");
  for (const int32_t id : stop_ids)
    if (id < 0 || static_cast<size_t>(id) >= decoded_vocab.size())
      return Status::Fail("grammar stop token is outside decoded vocabulary");
  auto check = [&]() -> Status {
    if (control.cancelled && control.cancelled()) {
      if (failure) *failure = GrammarFailure::kCancelled;
      return Status::Fail("grammar preparation cancelled");
    }
    if (std::chrono::steady_clock::now() >= control.compile_deadline) {
      if (failure) *failure = GrammarFailure::kTimeout;
      return Status::Fail("grammar compilation time limit exceeded");
    }
    return Status();
  };
  try {
    auto status = check();
    if (!status) return status;
    size_t size = 16 + plan.structural_tag.size() + stop_ids.size() * 4;
    VocabularyStorageBudget storage;
    if (!storage.Charge(decoded_vocab.capacity() * sizeof(std::string)))
      throw std::bad_alloc();
    for (const auto& token : decoded_vocab) {
      if (!storage.Charge(token.capacity() + 1) ||
          token.size() + 4 > detail::kGrammarInputLimit - size)
        throw std::bad_alloc();
      size += token.size() + 4;
    }
    std::vector<char> bytes(size);
    size_t offset = 0;
    auto integer = [&](uint32_t value) {
      std::memcpy(bytes.data() + offset, &value, sizeof(value));
      offset += sizeof(value);
    };
    auto string = [&](const std::string& value) {
      integer(static_cast<uint32_t>(value.size()));
      std::memcpy(bytes.data() + offset, value.data(), value.size());
      offset += value.size();
    };
    integer(model_vocab);
    integer(static_cast<uint32_t>(decoded_vocab.size()));
    integer(static_cast<uint32_t>(stop_ids.size()));
    string(plan.structural_tag);
    for (int32_t token : stop_ids) integer(token);
    for (const auto& token : decoded_vocab) string(token);
    status = check();
    if (!status) return status;
    auto impl = std::make_unique<Impl>(model_vocab);
    GrammarFailure start_failure = GrammarFailure::kNone;
    status = detail::GrammarProcess::Start("--q4t-grammar-worker", control,
                                           &impl->process, &start_failure);
    if (!status) {
      if (failure)
        *failure = start_failure == GrammarFailure::kNone
                       ? GrammarFailure::kWorker
                       : start_failure;
      return status;
    }
    const auto deadline =
        std::min(control.compile_deadline,
                 std::chrono::steady_clock::now() +
                     std::chrono::milliseconds(kGrammarCompileMilliseconds));
    status = impl->Receive(deadline, true);
    if (status && control.worker_ready) control.worker_ready();
    uint32_t wire_size = static_cast<uint32_t>(bytes.size());
    if (status)
      status = impl->Transfer(&wire_size, sizeof(wire_size), true, deadline);
    if (status)
      status = impl->Transfer(bytes.data(), bytes.size(), true, deadline);
    if (status) status = impl->Receive(deadline, true);
    if (status && control.compile_started) control.compile_started();
    if (status) status = impl->Receive(deadline);
    if (!status) {
      if (failure) *failure = impl->failure;
      return status;
    }
    out->reset(new StructuredDecoder(std::move(impl)));
    return Status();
  } catch (const std::bad_alloc&) {
    if (failure) *failure = GrammarFailure::kResource;
    return Status::Fail("grammar preparation storage budget exceeded");
  } catch (const std::exception&) {
    if (failure) *failure = GrammarFailure::kWorker;
    return Status::Fail("grammar preparation failed");
  }
#else
  (void)plan;
  (void)decoded_vocab;
  (void)model_vocab;
  (void)stop_ids;
  (void)control;
  return Status::Fail("structured decoding backend is not built");
#endif
}

Status StructuredDecoder::Select(std::span<const uint16_t> logits,
                                 int32_t* token, int32_t forced_token,
                                 TokenSampler* sampler, SampledToken* sample,
                                 std::span<const uint8_t> additional_mask) {
  *token = -1;
  if (sample) *sample = {};
#ifdef Q4T_ENABLE_XGRAMMAR
  if (impl_->failure != GrammarFailure::kNone ||
      logits.size() != static_cast<size_t>(impl_->vocab) || impl_->terminated ||
      forced_token < -1 || forced_token >= impl_->vocab ||
      (sampler && !sample) ||
      (!additional_mask.empty() && additional_mask.size() != logits.size()))
    return Status::Fail("invalid constrained decoding state/logit shape");
  try {
    if (sampler) {
      std::vector<uint8_t> allowed(impl_->vocab, 1);
      if (impl_->masked)
        for (int32_t i = 0; i < impl_->vocab; ++i)
          allowed[i] =
              (static_cast<uint32_t>(impl_->mask[i / 32]) >> (i % 32)) & 1;
      if (!additional_mask.empty())
        for (int32_t i = 0; i < impl_->vocab; ++i)
          allowed[i] = allowed[i] && additional_mask[i];
      auto selected = sampler->Select(logits, sample, allowed, forced_token);
      if (!selected) return selected;
      *token = sample->token;
    } else {
      float best = -std::numeric_limits<float>::infinity();
      for (int32_t i = 0; i < impl_->vocab; ++i) {
        if (forced_token >= 0 && i != forced_token) continue;
        if (!additional_mask.empty() && !additional_mask[i]) continue;
        if (impl_->masked && !(static_cast<uint32_t>(impl_->mask[i / 32]) &
                               (uint32_t{1} << (i % 32))))
          continue;
        const uint32_t bits = static_cast<uint32_t>(logits[i]) << 16;
        float value;
        std::memcpy(&value, &bits, sizeof(value));
        if (std::isfinite(value) && (*token < 0 || value > best)) {
          best = value;
          *token = i;
        }
      }
    }
    if (*token < 0) return Status::Fail("no finite grammar-allowed token");
    impl_->BeginStep();
    const auto deadline = impl_->started +
                          std::chrono::milliseconds(kGrammarStepMilliseconds);
    auto status = impl_->Transfer(token, sizeof(*token), true, deadline);
    if (status) status = impl_->Receive(deadline);
    if (!status) {
      *token = -1;
      if (sample) *sample = {};
      return status;
    }
    return Status();
  } catch (const std::exception& error) {
    *token = -1;
    if (sample) *sample = {};
    return Status::Fail(std::string("grammar selection failed: ") +
                        error.what());
  }
#else
  (void)logits;
  (void)forced_token;
  (void)sampler;
  (void)additional_mask;
  return Status::Fail("structured decoding backend is not built");
#endif
}

bool StructuredDecoder::Terminated() const {
#ifdef Q4T_ENABLE_XGRAMMAR
  return impl_->terminated;
#else
  return false;
#endif
}

const std::vector<SchemaReceipt>& StructuredDecoder::Receipts() const {
#ifdef Q4T_ENABLE_XGRAMMAR
  return impl_->receipts;
#else
  static const std::vector<SchemaReceipt> empty;
  return empty;
#endif
}

}  // namespace q4t::server
