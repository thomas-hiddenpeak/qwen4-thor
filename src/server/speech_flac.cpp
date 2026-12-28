// RFC 9639 sections 8 and 9. Fixed-size frames, independent mono channel,
// constant, fixed predictor or verbatim subframes. No codec or file handles.
#include "speech_flac.h"

#include <algorithm>
#include <array>
#include <bit>
#include <span>

#include "object_protocol.h"

namespace q4t::server::speech_encode_detail {
namespace {
using namespace object_detail;
constexpr size_t kBlock = 1024;
constexpr auto kSource = Q4T_FLAC_SOURCE_SHA256;
static_assert(std::string_view(kSource).size() == 64);

std::span<const uint8_t> Bytes(std::string_view bytes) {
  return {reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size()};
}

void Word(std::string& out, unsigned value) {
  out.push_back(static_cast<char>(value >> 8));
  out.push_back(static_cast<char>(value));
}

template <class T, unsigned polynomial>
T Crc(std::string_view data) {
  constexpr auto top = 1u << (sizeof(T) * 8 - 1);
  T value = 0;
  for (unsigned char byte : data) {
    value ^= unsigned(byte) << (sizeof(T) * 8 - 8);
    for (int i = 0; i < 8; ++i)
      value = (unsigned(value) << 1) ^ ((value & top) ? polynomial : 0);
  }
  return value;
}

void Header(std::string& out) {
  out.append("fLaC\x80\0\0\x22", 8);
  Word(out, kBlock);
  Word(out, kBlock);
  out.append(6, '\0');  // Unknown minimum and maximum compressed frame sizes.
  const uint64_t info = (uint64_t{24000} << 44) | (uint64_t{15} << 36);
  for (int i = 56; i >= 0; i -= 8) out.push_back(static_cast<char>(info >> i));
  // The total and MD5 cannot be backpatched on a stream. The terminal
  // receipt binds the complete input and encoded output with SHA-256.
  out.append(16, '\0');
}

void FrameNumber(std::string& out, uint32_t n) {
  // The sample limit permits at most 30720 frames.
  if (n < 128) {
    out.push_back(static_cast<char>(n));
    return;
  }
  if (n < 2048) {
    out.push_back(static_cast<char>(0xc0 | (n >> 6)));
  } else {
    out.push_back(static_cast<char>(0xe0 | (n >> 12)));
    out.push_back(static_cast<char>(0x80 | ((n >> 6) & 63)));
  }
  out.push_back(static_cast<char>(0x80 | (n & 63)));
}

class Bits {
 public:
  explicit Bits(std::string& out) : out_(out) {}
  void Put(unsigned value, unsigned count) {
    for (unsigned i = count; i; --i) {
      if (!offset_) out_.push_back(0);
      if ((value >> (i - 1)) & 1)
        out_.back() |= static_cast<char>(0x80 >> offset_);
      offset_ = (offset_ + 1) & 7;
    }
  }
  void Rice(unsigned value, unsigned k) {
    // The chosen partition must cost less than a verbatim subframe.
    auto zeros = value >> k;
    while (zeros >= 32) {
      Put(0, 32);
      zeros -= 32;
    }
    Put(0, zeros);
    Put(1, 1);
    Put(value, k);
  }

 private:
  std::string& out_;
  unsigned offset_ = 0;
};

using Samples = std::span<const int>;
unsigned Fold(Samples s, size_t i, unsigned order) {
  int error = s[i];
  if (order == 1) error -= s[i - 1];
  if (order == 2) error -= 2 * s[i - 1] - s[i - 2];
  return error < 0 ? unsigned(-2 * error - 1) : unsigned(2 * error);
}

void Subframe(std::string& out, Samples samples) {
  const auto count = samples.size();
  if (std::all_of(samples.begin(), samples.end(),
                  [&](int x) { return x == samples.front(); })) {
    out.push_back(0);
    Word(out, samples.front());
    return;
  }
  size_t cost = count * 16;
  unsigned order = 3, rice = 0;
  // A single residual partition keeps pending memory independent of duration.
  for (unsigned n = 0; n <= 2 && n < count; ++n) {
    unsigned sum = 0;
    for (size_t i = n; i < count; ++i) sum += Fold(samples, i, n);
    auto mean = unsigned(sum / (count - n));
    const auto center = std::min(14u, unsigned(std::bit_width(mean + 1) - 1));
    for (unsigned k = center ? center - 1 : 0; k <= std::min(14u, center + 1);
         ++k) {
      size_t size = 10 + n * 16 + (count - n) * (1 + k);
      for (size_t i = n; i < count && size < cost; ++i)
        size += Fold(samples, i, n) >> k;
      if (size < cost) {
        cost = size;
        order = n;
        rice = k;
      }
    }
  }
  if (order == 3) {
    out.push_back(2);
    for (int value : samples) Word(out, value);
    return;
  }
  out.push_back(static_cast<char>((8 + order) << 1));
  for (unsigned i = 0; i < order; ++i) Word(out, samples[i]);
  Bits bits(out);
  bits.Put(0, 6);  // Rice method 0 and partition order 0.
  bits.Put(rice, 4);
  for (size_t i = order; i < count; ++i)
    bits.Rice(Fold(samples, i, order), rice);
}

void Frame(std::string& out, uint32_t number, std::string_view pcm) {
  const auto start = out.size();
  const auto count = pcm.size() / 2;
  Word(out, 0xfff8);
  out.push_back(static_cast<char>(count == kBlock ? 0xa7 : 0x77));
  out.push_back(8);  // Mono, 16-bit, reserved bit clear.
  FrameNumber(out, number);
  if (count != kBlock) Word(out, count - 1);
  const auto crc = Crc<uint8_t, 0x07>(std::string_view(out).substr(start));
  out.push_back(static_cast<char>(crc));
  const auto bytes = Bytes(pcm);
  std::array<int, kBlock> values;
  for (size_t i = 0; i < count; ++i)
    values[i] = static_cast<int16_t>(bytes[i * 2] | (bytes[i * 2 + 1] << 8));
  Subframe(out, Samples(values.data(), count));
  Word(out, Crc<uint16_t, 0x8005>(std::string_view(out).substr(start)));
}

io::Json Modules() {
  return Array({Object({{"name", String("q4t-flac")},
                        {"version", String("1")},
                        {"sha256", String(kSource)}})});
}
}  // namespace

bool ValidCodecModules(SpeechFormat format, const io::Json* modules) {
  if (!modules) return false;
  if (format != SpeechFormat::kFlac)
    return modules->array.size() >= 3 && modules->array.size() <= 32;
  return OutputJson(*modules) == OutputJson(Modules());
}

Failure FlacEncoder::Append(std::string_view pcm, bool final,
                            std::string* packet) {
  if (done_ || pcm.size() % 2 || pcm.size() > kBlock * 4 ||
      (pcm.empty() && (!final || !input_.bytes())))
    return Failure::kInvalid;
  if (!input_.Add(Bytes(pcm))) return Failure::kCapacity;
  pending_.append(pcm);
  packet->clear();
  while (pending_.size() >= kBlock * 2 || (final && !pending_.empty())) {
    if (frame_ == 0) Header(*packet);
    const auto size = std::min(kBlock * 2, pending_.size());
    Frame(*packet, frame_++, std::string_view(pending_).substr(0, size));
    pending_.erase(0, size);
  }
  if (!output_.Add(Bytes(*packet))) return Failure::kCapacity;
  done_ = final;
  return Failure::kNone;
}

io::Json FlacEncoder::Receipt(bool streaming) const {
  if (!done_) return {};
  return Object(
      {{"format",
        String(streaming ? "q4t.speech_stream.v1" : "q4t.speech_encode.v1")},
       {"codec", String("flac")},
       {"samples", Number(input_.bytes() / 2)},
       {"sample_rate", Number(24000)},
       {"channels", Number(1)},
       {"source_pcm16_sha256", String(trace::HexDigest(input_.Snapshot()))},
       {"output_sha256", String(trace::HexDigest(output_.Snapshot()))},
       {"output_bytes", Number(output_.bytes())},
       {"modules", Modules()}});
}
}  // namespace q4t::server::speech_encode_detail
