#include "sip_opus.h"

#include <dlfcn.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <string>

namespace q4t::service {
namespace {
// Isolate the pre-existing libopus ABI in this one-call worker. No plugin
// discovery, environment search, runtime headers or library path from SDP.
struct Api {
  OpusEncoder* (*encoder)(int32_t, int, int, int*) = nullptr;
  OpusDecoder* (*decoder)(int32_t, int, int*) = nullptr;
  void (*drop_encoder)(OpusEncoder*) = nullptr;
  void (*drop_decoder)(OpusDecoder*) = nullptr;
  int (*control)(OpusEncoder*, int, ...) = nullptr;
  int (*encode)(OpusEncoder*, const int16_t*, int, uint8_t*, int32_t) = nullptr;
  int (*decode)(OpusDecoder*, const uint8_t*, int32_t, int16_t*, int,
                int) = nullptr;
  void* handle = nullptr;
  Api() {
    const int fd = open(Q4T_SIP_SYSTEM_OPUS, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return;
    struct stat info {};
    if (fstat(fd, &info) == 0 && S_ISREG(info.st_mode) && !info.st_uid &&
        !(info.st_mode & (S_IWGRP | S_IWOTH)) && info.st_size > 0 &&
        info.st_size <= 128LL << 20) {
      const auto path = "/proc/self/fd/" + std::to_string(fd);
      handle = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
    }
    close(fd);
    if (!handle) return;
    const auto bind = [this]<class T>(T& target, const char* symbol) {
      target = reinterpret_cast<T>(dlsym(handle, symbol));
    };
    bind(encoder, "opus_encoder_create");
    bind(decoder, "opus_decoder_create");
    bind(drop_encoder, "opus_encoder_destroy");
    bind(drop_decoder, "opus_decoder_destroy");
    bind(control, "opus_encoder_ctl");
    bind(encode, "opus_encode");
    bind(decode, "opus_decode");
  }
  ~Api() {
    if (handle) dlclose(handle);
  }
};

const Api& Library() {
  static const Api api;
  return api;
}
}  // namespace

bool SipOpus::Available() {
  const auto& a = Library();
  return a.encoder && a.decoder && a.drop_encoder && a.drop_decoder &&
         a.control && a.encode && a.decode;
}
SipOpus::~SipOpus() {
  if (encoder_) Library().drop_encoder(encoder_);
  if (decoder_) Library().drop_decoder(decoder_);
}
bool SipOpus::Open(bool send) {
  if (!Available() || decoder_ || encoder_) return false;
  int error = 0;
  decoder_ = Library().decoder(24000, 1, &error);
  if (!decoder_ || error || !send) return decoder_ && !error;
  constexpr int kAudio = 2049, kGetLookahead = 4027;
  encoder_ = Library().encoder(24000, 1, kAudio, &error);
  return encoder_ && !error &&
         Library().control(encoder_, kGetLookahead, &delay_) == 0 &&
         delay_ >= 0 && delay_ <= 480;
}
int SipOpus::Encode(std::span<const int16_t> pcm, std::span<uint8_t> payload) {
  if (!encoder_ || pcm.size() != 480 || payload.size() > 8192) return -1;
  return Library().encode(encoder_, pcm.data(), 480, payload.data(),
                          payload.size());
}
int SipOpus::Decode(std::span<const uint8_t> payload, std::span<int16_t> pcm) {
  if (!decoder_ || payload.empty() || payload.size() > 8192 ||
      pcm.size() < 2880)
    return -1;
  return Library().decode(decoder_, payload.data(), payload.size(), pcm.data(),
                          2880, 0);
}
}  // namespace q4t::service
