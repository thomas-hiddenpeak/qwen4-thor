// Bounded views into one signaling message. No ownership of SDES secrets.
#pragma once

#include <array>
#include <optional>
#include <string_view>
#include <utility>
#include <vector>

namespace q4t::service {
struct SipSdpFields {
  std::string_view connection;
  std::vector<std::pair<std::string_view, std::string_view>> attributes;
  bool Direction(std::string_view* direction) const;
  bool Attribute(std::string_view key) const;
};

struct SipSdpMedia : SipSdpFields {
  int port = -1, count = 1;
  std::string_view type, protocol;
  std::vector<std::string_view> formats;
  std::array<std::string_view, 128> mappings{};
};

struct SipSdp : SipSdpFields {
  std::vector<SipSdpMedia> media;
  bool Parse(std::string_view wire);
};

int SipSdpNumber(std::string_view value);
bool SipSdpEqual(std::string_view a, std::string_view b);
std::string_view SipSdpWord(std::string_view& text);
}  // namespace q4t::service
