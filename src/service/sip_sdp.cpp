#include "sip_sdp.h"

#include <algorithm>
#include <charconv>

namespace q4t::service {
int SipSdpNumber(std::string_view value) {
  if (value.empty() || value.front() == '-') return -1;
  int n = -1;
  const auto [end, ec] =
      std::from_chars(value.data(), value.data() + value.size(), n);
  return ec == std::errc{} && end == value.data() + value.size() ? n : -1;
}

bool SipSdpEqual(std::string_view a, std::string_view b) {
  const auto lower = [](char c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; };
  return std::ranges::equal(a, b, {}, lower, lower);
}

std::string_view SipSdpWord(std::string_view& text) {
  auto word = text.substr(0, text.find_first_of(" \t"));
  text.remove_prefix(word.size());
  text.remove_prefix(std::min(text.size(), text.find_first_not_of(" \t")));
  return word;
}

bool SipSdpFields::Attribute(std::string_view name) const {
  return std::ranges::any_of(attributes,
                             [&](auto a) { return a.first == name; });
}

bool SipSdpFields::Direction(std::string_view* direction) const {
  bool found = false;
  for (auto [key, value] : attributes) {
    if (key != "sendrecv" && key != "sendonly" && key != "recvonly" &&
        key != "inactive")
      continue;
    if (found || !value.empty()) return false;
    *direction = key;
    found = true;
  }
  return true;
}

namespace {
bool Token(std::string_view s) {
  return !s.empty() && s.size() <= 64 &&
         s.find_first_not_of(
             "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./"
             "_+") == s.npos;
}

bool Media(std::string_view line, SipSdpMedia& m) {
  m.type = SipSdpWord(line);
  auto ports = SipSdpWord(line);
  const auto slash = ports.find('/');
  if (slash != ports.npos) {
    m.count = SipSdpNumber(ports.substr(slash + 1));
    if (m.count < 1 || m.count > 65535) return false;
    ports = ports.substr(0, slash);
  }
  m.port = SipSdpNumber(ports);
  m.protocol = SipSdpWord(line);
  if (!Token(m.type) || !Token(m.protocol) || m.port < 0 || m.port > 65535)
    return false;
  std::array<bool, 128> used{};
  while (!line.empty()) {
    auto f = SipSdpWord(line);
    if (!Token(f) || m.formats.size() == 128) return false;
    if (m.type == "audio" && m.protocol == "RTP/SAVP" && m.port) {
      int pt = SipSdpNumber(f);
      if (pt < 0 || pt > 127 || std::exchange(used[pt], true)) return false;
    }
    m.formats.push_back(f);
  }
  return !m.formats.empty();
}
}  // namespace

bool SipSdp::Parse(std::string_view wire) {
  if (wire.empty() || wire.size() > 65534 || wire.find('\0') != wire.npos ||
      !wire.starts_with("v="))
    return false;
  bool origin = false, version = false;
  SipSdpFields* scope = this;
  while (!wire.empty()) {
    auto line = wire.substr(0, wire.find('\n'));
    wire.remove_prefix(line.size() + (line.size() < wire.size()));
    if (line.ends_with('\r')) line.remove_suffix(1);
    if (line.size() < 3 || line[1] != '=' || line.contains('\r')) return false;
    auto value = line.substr(2);
    switch (line.front()) {
      case 'v':
        if (version || value != "0") return false;
        version = true;
        break;
      case 'o':
        if (origin || !media.empty()) return false;
        for (int i = 0; i < 6; ++i)
          if (SipSdpWord(value).empty()) return false;
        if (!value.empty()) return false;
        origin = true;
        break;
      case 'm':
        if (!origin || media.size() >= 16 ||
            !Media(value, media.emplace_back()))
          return false;
        scope = &media.back();
        break;
      case 'c':
        if (!scope->connection.empty()) return false;
        scope->connection = value;
        break;
      case 'a': {
        auto key = value.substr(0, value.find(':'));
        if (key.empty() || scope->attributes.size() >= 512) return false;
        value.remove_prefix(key.size() + (key.size() < value.size()));
        scope->attributes.emplace_back(key, value);
        if (key == "rtpmap" && !media.empty()) {
          int pt = SipSdpNumber(SipSdpWord(value));
          if (pt < 0 || pt > 127 || value.empty() ||
              !media.back().mappings[pt].empty())
            return false;
          media.back().mappings[pt] = value;
        }
        break;
      }
      default:
        break;
    }
  }
  return origin && !media.empty();
}
}  // namespace q4t::service
