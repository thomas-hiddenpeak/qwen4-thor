// Parent of one isolated native RTP media worker, independent of model
// libraries.
#pragma once

#include <array>
#include <chrono>
#include <functional>
#include <stop_token>
#include <string_view>
#include <utility>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/object_store.h"

namespace q4t::server {
class LiveMediaProcess {
 public:
  static constexpr auto kDrainTimeout = std::chrono::seconds(3);
  LiveMediaProcess() = default;
  explicit LiveMediaProcess(LiveWorkerReservation reservation)
      : reservation_(std::move(reservation)) {}
  ~LiveMediaProcess();
  LiveMediaProcess(const LiveMediaProcess&) = delete;
  LiveMediaProcess& operator=(const LiveMediaProcess&) = delete;
  // Service-loop maintenance for workers whose exit outlasted teardown.
  static void ReapRetired();
  ObjectReply Negotiate(std::string_view offer, const std::string& address,
                        const std::function<bool()>& cancelled,
                        std::string* answer,
                        const std::string* sip_peer = nullptr,
                        const std::string& worker_sha256 = {},
                        bool outbound = false);
  ObjectReply OfferSip(const std::string& address,
                       const std::function<bool()>& cancelled,
                       std::string* offer, const std::string& worker_sha256);
  ObjectReply CompleteSip(const std::string& peer, std::string_view description,
                          bool remote_offer,
                          const std::function<bool()>& cancelled,
                          std::string* answer);
  bool Send(char type, std::string_view payload);
  bool Drain(std::stop_token stop);
  bool ActivateSip(const std::function<bool()>& cancelled);
  enum class Read { kPacket, kPending, kClosed };
  Read Receive(char* type, std::string_view* payload);
  int Fd() const { return fd_; }

 private:
  ObjectReply Launch(const std::string& address, const std::string* sip_peer,
                     const std::string& worker_sha256, bool outbound);
  ObjectReply WaitDescription(char expected,
                              const std::function<bool()>& cancelled,
                              std::string* result);
  int fd_ = -1, pid_ = -1, slot_ = -1;
  LiveWorkerReservation reservation_;
  std::array<char, 65536> buffer_;
};
}  // namespace q4t::server
