#include "sip_media_offer.h"

#include <arpa/inet.h>
#include <string.h>

#include <set>

#include "q4t/io/base64.h"
#include "sip_opus.h"

namespace q4t::service {
namespace {
bool PeerAddress(std::string_view conn, const std::string& peer) {
  if (SipSdpWord(conn) != "IN") return false;
  const auto type = SipSdpWord(conn);
  const int family = type == "IP4" ? AF_INET : type == "IP6" ? AF_INET6 : 0;
  std::array<unsigned char, 16> a{}, b{};
  return family && conn.size() < INET6_ADDRSTRLEN &&
         inet_pton(family, std::string(conn).c_str(), a.data()) == 1 &&
         inet_pton(family, peer.c_str(), b.data()) == 1 && a == b;
}
std::string AudioMapping(const LiveRtpCodec& codec) {
  return std::string(codec.name) + "/" + std::to_string(codec.rate) +
         (codec.rate == 48000 ? "/2" : "");
}
bool SelectAudio(const SipSdpMedia& media, LiveRtpCodec& selected) {
  for (const auto& codec : kLiveRtpCodecs) {
    const auto expected = AudioMapping(codec);
    for (auto format : media.formats) {
      const int pt = SipSdpNumber(format);
      if (pt < 0 || pt > 127) return false;
      const auto map = media.mappings[pt];
      if (pt < 96 && pt != codec.payload) continue;
      if (map.empty()
              ? pt >= 96
              : !SipSdpEqual(map, expected) &&
                    !(codec.rate == 8000 && SipSdpEqual(map, expected + "/1")))
        continue;
      if (codec.rate == 48000 && !SipOpus::Available()) continue;
      selected = codec;
      selected.payload = pt;
      return true;
    }
  }
  return false;
}

bool AnswerFormats(const SipSdpMedia& media, const SipLocalFormats& proposed,
                   SipMediaOffer* out) {
  for (auto format : media.formats) {
    int pt = SipSdpNumber(format);
    if (pt < 0 || pt > 127) return false;
    std::string mapping;
    for (const auto& c : proposed.codecs) {
      if (pt != c.payload) continue;
      mapping = AudioMapping(c);
      out->receive_codecs.push_back(c);
    }
    for (const auto& e : proposed.events) {
      if (pt != e.payload) continue;
      if (!ValidSipDtmfAnswer(media, e)) return false;
      mapping = "telephone-event/" + std::to_string(e.rate);
    }
    if (mapping.empty()) return false;
    auto row = media.mappings[pt];
    if (row.empty() ? pt >= 96 : !SipSdpEqual(row, mapping)) return false;
  }
  if (out->receive_codecs.empty()) return false;
  out->codec = out->receive_codecs.front();
  return true;
}
bool Crypto(const SipSdpMedia& media, SipMediaOffer* out, bool answer) {
  std::set<int> tags;
  for (auto [key, v] : media.attributes) {
    if (key != "crypto") continue;
    if (answer && !tags.empty()) return false;
    auto sep = v.find(' ');
    if (sep == v.npos || sep > 9) return false;
    const int tag = SipSdpNumber(v.substr(0, sep));
    if (tag < 1 || !tags.insert(tag).second) return false;
    v.remove_prefix(sep + 1);
    constexpr std::string_view suite = "AES_CM_128_HMAC_SHA1_80 inline:";
    if (out->tag || !v.starts_with(suite)) continue;
    v.remove_prefix(suite.size());
    // Exactly one full 128-bit key and 112-bit salt. Optional crypto
    // parameters need their own negotiated semantics before selection.
    if (v.size() != 40 || v.find_first_not_of(io::kBase64Alphabet) != v.npos)
      continue;
    std::string raw;
    if (!io::DecodeBase64(v, out->receive_key.size(), &raw)) return false;
    const bool complete = raw.size() == out->receive_key.size();
    if (complete) memcpy(out->receive_key.data(), raw.data(), raw.size());
    explicit_bzero(raw.data(), raw.size());
    if (!complete) return false;
    out->tag = tag;
  }
  return out->tag && (!answer || out->tag == 7);
}

bool Audio(const SipSdp& msg, const SipSdpMedia& media, const std::string& peer,
           SipMediaOffer* out, const SipLocalFormats* proposed) {
  if (!PeerAddress(media.connection.empty() ? msg.connection : media.connection,
                   peer))
    return false;
  if (proposed) {
    if (!AnswerFormats(media, *proposed, out)) return false;
  } else if (!SelectAudio(media, out->codec))
    return false;
  std::string_view direction = "sendrecv";
  if (!msg.Direction(&direction) || !media.Direction(&direction)) return false;
  out->transmit = direction == "recvonly" || direction == "sendrecv";
  out->receive = direction == "sendonly" || direction == "sendrecv";
  if (out->transmit || out->receive)
    out->dtmf = SelectSipDtmf(media, out->codec);
  out->rtp = media.port;
  out->mux = media.Attribute("rtcp-mux");
  if (media.Attribute("rtcp-mux-only") && !out->mux) return false;
  out->rtcp = media.port + 1;
  bool control = false;
  for (auto [key, row] : media.attributes) {
    if (key != "rtcp") continue;
    if (control) return false;
    control = true;
    out->rtcp = SipSdpNumber(SipSdpWord(row));
    if (out->rtcp <= 0 || out->rtcp > 65535 ||
        (!row.empty() && !PeerAddress(row, peer)))
      return false;
  }
  if (out->mux) out->rtcp = out->rtp;
  return out->rtcp <= 65535 && (out->mux || out->rtcp != out->rtp) &&
         Crypto(media, out, proposed);
}
}  // namespace
SipMediaOffer::~SipMediaOffer() {
  explicit_bzero(receive_key.data(), receive_key.size());
}

bool ParseSipMediaOffer(std::string_view wire, const std::string& peer,
                        SipMediaOffer* out, const SipLocalFormats* proposed) {
  SipSdp msg;
  if (!out || !msg.Parse(wire) || (proposed && msg.media.size() != 1))
    return false;
  bool selected = false;
  for (const auto& m : msg.media) {
    if (!selected && m.type == "audio" && m.protocol == "RTP/SAVP" && m.port) {
      if (m.count != 1 || !Audio(msg, m, peer, out, proposed)) return false;
      out->media_lines.emplace_back();
      selected = true;
    } else {
      out->media_lines.push_back("m=" + std::string(m.type) + " 0 " +
                                 std::string(m.protocol) + " " +
                                 std::string(m.formats.front()) + "\r\n");
    }
  }
  return selected;
}

SipLocalFormats SipLocalFormats::Installed() {
  SipLocalFormats result;
  for (const auto& c : kLiveRtpCodecs)
    if (c.rate != 48000 || SipOpus::Available()) result.codecs.push_back(c);
  result.events.push_back({101, 8000, 0xffff});
  return result;
}

std::string SipMediaProposal(const SipLocalFormats& formats,
                             const std::string& local, int rtp, int rtcp,
                             const SipMediaKey& key, uint64_t session_id) {
  if (formats.codecs.empty()) return {};
  const auto address =
      std::string(local.contains(':') ? "IN IP6 " : "IN IP4 ") + local;
  std::string s = "v=0\r\no=- " + std::to_string(session_id) + " 1 " + address +
                  "\r\ns=q4t\r\nc=" + address + "\r\nt=0 0\r\nm=audio " +
                  std::to_string(rtp) + " RTP/SAVP";
  for (const auto& c : formats.codecs) s += " " + std::to_string(c.payload);
  for (const auto& e : formats.events) s += " " + std::to_string(e.payload);
  s += "\r\n";
  for (const auto& c : formats.codecs)
    s += "a=rtpmap:" + std::to_string(c.payload) + " " + AudioMapping(c) +
         "\r\n";
  for (const auto& e : formats.events) {
    auto pt = std::to_string(e.payload);
    s += "a=rtpmap:" + pt + " telephone-event/" + std::to_string(e.rate) +
         "\r\na=fmtp:" + pt + " 0-15\r\n";
  }
  std::string encoded;
  if (!io::EncodeBase64({reinterpret_cast<const char*>(key.data()), key.size()},
                        40, &encoded))
    return {};
  s += "a=rtcp:" + std::to_string(rtcp) +
       "\r\na=rtcp-mux\r\na=sendrecv\r\n"
       "a=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:";
  s += encoded;
  s += "\r\n";
  explicit_bzero(encoded.data(), encoded.size());
  return s;
}

std::string SipMediaAnswer(const SipMediaOffer& offer, const std::string& local,
                           int rtp, int rtcp, const SipMediaKey& key,
                           uint64_t session_id) {
  const std::string address =
      "IN " + std::string(local.find(':') == local.npos ? "IP4 " : "IP6 ") +
      local;
  std::string encoded;
  if (!io::EncodeBase64({reinterpret_cast<const char*>(key.data()), key.size()},
                        40, &encoded))
    return {};
  std::string s = "v=0\r\no=- " + std::to_string(session_id) + " 1 " + address +
                  "\r\ns=q4t\r\nc=" + address + "\r\nt=0 0\r\n";
  for (const auto& line : offer.media_lines) {
    if (!line.empty()) {
      s += line;
      continue;
    }
    const auto payload = std::to_string(offer.codec.payload);
    s += "m=audio " + std::to_string(rtp) + " RTP/SAVP " + payload;
    if (offer.dtmf.payload >= 0) s += " " + std::to_string(offer.dtmf.payload);
    s += "\r\na=rtpmap:" + payload + " " + offer.codec.name + "/" +
         std::to_string(offer.codec.rate);
    if (!strcmp(offer.codec.name, "OPUS")) s += "/2";
    if (offer.dtmf.payload >= 0) {
      const auto pt = std::to_string(offer.dtmf.payload);
      s += "\r\na=rtpmap:" + pt + " telephone-event/" +
           std::to_string(offer.dtmf.rate) + "\r\na=fmtp:" + pt + " " +
           offer.dtmf.Parameters();
    }
    s += "\r\na=crypto:" + std::to_string(offer.tag) +
         " AES_CM_128_HMAC_SHA1_80 inline:" + encoded + "\r\n";
    s += offer.mux ? "a=rtcp-mux\r\n"
                   : "a=rtcp:" + std::to_string(rtcp) + "\r\n";
    s += offer.transmit ? (offer.receive ? "a=sendrecv\r\n" : "a=sendonly\r\n")
                        : (offer.receive ? "a=recvonly\r\n" : "a=inactive\r\n");
  }
  explicit_bzero(encoded.data(), encoded.size());
  return s;
}
}  // namespace q4t::service
