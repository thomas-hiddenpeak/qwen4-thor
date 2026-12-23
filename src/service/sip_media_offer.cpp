#include "sip_media_offer.h"

#include <arpa/inet.h>
#include <string.h>

#include <algorithm>
#include <charconv>
#include <set>

namespace q4t::service {
namespace {
int Decimal(std::string_view value) {
  int n = -1;
  const auto [end, ec] =
      std::from_chars(value.data(), value.data() + value.size(), n);
  return ec == std::errc{} && end == value.data() + value.size() ? n : -1;
}
bool Token(const char* text) {
  if (!text) return false;
  std::string_view s(text);
  return !s.empty() && s.size() <= 64 &&
         s.find_first_not_of(
             "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./"
             "_+") == s.npos;
}
bool PeerAddress(const char* type, const char* address,
                 const std::string& peer) {
  if (!type || !address) return false;
  const int family = !strcmp(type, "IP4")   ? AF_INET
                     : !strcmp(type, "IP6") ? AF_INET6
                                            : 0;
  std::array<unsigned char, 16> a{}, b{};
  return family && inet_pton(family, address, a.data()) == 1 &&
         inet_pton(family, peer.c_str(), b.data()) == 1 && a == b;
}
bool FactoryAvailable(const char* name) {
  g_autoptr(GstElementFactory) factory = gst_element_factory_find(name);
  return factory != nullptr;
}
std::string AudioMapping(const LiveRtpCodec& codec) {
  return std::string(codec.name) + "/" + std::to_string(codec.rate) +
         (codec.rate == 48000 ? "/2" : "");
}
bool AnswerFormats(const GstSDPMedia* media, const SipLocalFormats& proposed,
                   SipMediaOffer* out) {
  std::set<int> payloads;
  for (guint i = 0; i < gst_sdp_media_formats_len(media); ++i) {
    int pt = Decimal(gst_sdp_media_get_format(media, i));
    if (pt < 0 || !payloads.insert(pt).second) return false;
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
    bool found = false;
    for (guint j = 0; const char* attr =
                          gst_sdp_media_get_attribute_val_n(media, "rtpmap", j);
         ++j) {
      std::string_view row(attr);
      const auto space = row.find_first_of(" \t");
      if (Decimal(row.substr(0, space)) != pt) continue;
      const auto start = row.find_first_not_of(" \t", space);
      if (found || start == row.npos ||
          g_ascii_strcasecmp(attr + start, mapping.c_str()))
        return false;
      found = true;
    }
    if (!found && pt >= 96) return false;
  }
  if (out->receive_codecs.empty()) return false;
  out->codec = out->receive_codecs.front();
  return true;
}
bool Crypto(const GstSDPMedia* media, SipMediaOffer* out) {
  std::set<int> tags;
  for (guint i = 0;
       const char* attr = gst_sdp_media_get_attribute_val_n(media, "crypto", i);
       ++i) {
    std::string_view v(attr);
    auto sep = v.find(' ');
    if (sep == v.npos || sep > 9) return false;
    const int tag = Decimal(v.substr(0, sep));
    if (tag < 1 || !tags.insert(tag).second) return false;
    v.remove_prefix(sep + 1);
    constexpr std::string_view suite = "AES_CM_128_HMAC_SHA1_80 inline:";
    if (out->tag || !v.starts_with(suite)) continue;
    v.remove_prefix(suite.size());
    // Exactly one full 128-bit key and 112-bit salt. Optional crypto
    // parameters need their own negotiated semantics before selection.
    if (v.size() != 40 ||
        v.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWX"
                            "YZ0123456789+/") != v.npos)
      continue;
    gsize size = 0;
    g_autofree guchar* raw = g_base64_decode(std::string(v).c_str(), &size);
    if (!raw || size != out->receive_key.size()) return false;
    memcpy(out->receive_key.data(), raw, size);
    explicit_bzero(raw, size);
    out->tag = tag;
  }
  return out->tag != 0;
}
template <class Get>
bool Direction(guint count, Get get, std::string_view* value) {
  bool found = false;
  for (guint i = 0; i < count; ++i) {
    const auto* attr = get(i);
    std::string_view key(attr->key);
    if (key != "sendrecv" && key != "sendonly" && key != "recvonly" &&
        key != "inactive")
      continue;
    if (found || (attr->value && *attr->value)) return false;
    *value = key;
    found = true;
  }
  return true;
}
bool Audio(const GstSDPMessage* msg, const GstSDPMedia* media,
           const std::string& peer, SipMediaOffer* out) {
  if (gst_sdp_media_connections_len(media) > 1 ||
      gst_sdp_media_get_num_ports(media) > 1)
    return false;
  const auto* conn = gst_sdp_media_connections_len(media)
                         ? gst_sdp_media_get_connection(media, 0)
                         : gst_sdp_message_get_connection(msg);
  if (!conn || !conn->nettype || strcmp(conn->nettype, "IN") ||
      !PeerAddress(conn->addrtype, conn->address, peer))
    return false;
  const auto port = gst_sdp_media_get_port(media);
  if (!port || port > 65535 || !SelectLiveRtpAudio(media, &out->codec, true))
    return false;
  const int pt = out->codec.payload;
  if (pt < 96 && !((pt == 0 && !strcmp(out->codec.name, "PCMU")) ||
                   (pt == 8 && !strcmp(out->codec.name, "PCMA"))))
    return false;
  std::string_view direction = "sendrecv";
  if (!Direction(
          gst_sdp_message_attributes_len(msg),
          [&](auto i) { return gst_sdp_message_get_attribute(msg, i); },
          &direction) ||
      !Direction(
          gst_sdp_media_attributes_len(media),
          [&](auto i) { return gst_sdp_media_get_attribute(media, i); },
          &direction))
    return false;
  out->transmit = direction == "recvonly" || direction == "sendrecv";
  out->receive = direction == "sendonly" || direction == "sendrecv";
  if (out->transmit || out->receive)
    out->dtmf = SelectSipDtmf(media, out->codec);
  out->rtp = port;
  out->mux = gst_sdp_media_get_attribute_val(media, "rtcp-mux") != nullptr;
  if (gst_sdp_media_get_attribute_val(media, "rtcp-mux-only") && !out->mux)
    return false;
  out->rtcp = static_cast<int>(port) + 1;
  if (const char* attr = gst_sdp_media_get_attribute_val(media, "rtcp")) {
    g_auto(GStrv) fields = g_strsplit(attr, " ", -1);
    const auto count = g_strv_length(fields);
    if ((count != 1 && count != 4) ||
        (count == 4 && (strcmp(fields[1], "IN") ||
                        !PeerAddress(fields[2], fields[3], peer))) ||
        gst_sdp_media_get_attribute_val_n(media, "rtcp", 1))
      return false;
    out->rtcp = Decimal(fields[0]);
  }
  if (out->mux) out->rtcp = out->rtp;
  return out->rtcp >= 1 && out->rtcp <= 65535 &&
         (out->mux || out->rtcp != out->rtp) && Crypto(media, out);
}
}  // namespace
SipMediaOffer::~SipMediaOffer() {
  explicit_bzero(receive_key.data(), receive_key.size());
}

bool ParseSipMediaOffer(std::string_view wire, const std::string& peer,
                        SipMediaOffer* out, const SipLocalFormats* proposed) {
  if (!out || wire.empty() || wire.size() > 65534 ||
      wire.find('\0') != wire.npos || !wire.starts_with("v=0"))
    return false;
  g_autoptr(GstSDPMessage) msg = nullptr;
  if (gst_sdp_message_new(&msg) != GST_SDP_OK ||
      gst_sdp_message_parse_buffer(reinterpret_cast<const guint8*>(wire.data()),
                                   wire.size(), msg) != GST_SDP_OK ||
      !gst_sdp_message_get_origin(msg)->sess_id ||
      g_strcmp0(gst_sdp_message_get_version(msg), "0") ||
      gst_sdp_message_medias_len(msg) > 16)
    return false;
  if (proposed && gst_sdp_message_medias_len(msg) != 1) return false;
  bool selected = false;
  for (guint i = 0; i < gst_sdp_message_medias_len(msg); ++i) {
    const auto* m = gst_sdp_message_get_media(msg, i);
    const auto* type = gst_sdp_media_get_media(m);
    const auto* proto = gst_sdp_media_get_proto(m);
    const auto* format =
        gst_sdp_media_formats_len(m) ? gst_sdp_media_get_format(m, 0) : nullptr;
    if (!Token(type) || !Token(proto) || !Token(format)) return false;
    if (!selected && !strcmp(type, "audio") && !strcmp(proto, "RTP/SAVP") &&
        gst_sdp_media_get_port(m)) {
      if (!Audio(msg, m, peer, out)) return false;
      if (proposed &&
          (out->tag != 7 || gst_sdp_media_get_attribute_val_n(m, "crypto", 1) ||
           !AnswerFormats(m, *proposed, out)))
        return false;
      out->media_lines.emplace_back();
      selected = true;
    } else
      out->media_lines.push_back("m=" + std::string(type) + " 0 " + proto +
                                 " " + format + "\r\n");
  }
  return selected;
}

SipLocalFormats SipLocalFormats::Installed() {
  SipLocalFormats result;
  const bool dtmf = FactoryAvailable("rtpdtmfsrc") &&
                    FactoryAvailable("rtpmux") && FactoryAvailable("funnel");
  for (const auto& c : kLiveRtpCodecs) {
    if (!FactoryAvailable(c.encoder) || !FactoryAvailable(c.decoder) ||
        !FactoryAvailable(c.pay) || !FactoryAvailable(c.depay))
      continue;
    result.codecs.push_back(c);
    if (!FactoryAvailable("rtpptdemux") || !FactoryAvailable("funnel")) break;
  }
  if (dtmf && !result.codecs.empty()) {
    // One negotiated event stream, including when Opus uses a separate
    // timestamp clock. Prefer the standard telephony event clock for G.711.
    const bool narrow = std::ranges::any_of(
        result.codecs, [](const auto& c) { return c.rate == 8000; });
    result.events.push_back(
        {narrow ? 101 : 102, narrow ? 8000 : 48000, 0xffff});
  }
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
  g_autofree char* encoded = g_base64_encode(key.data(), key.size());
  s += "a=rtcp:" + std::to_string(rtcp) +
       "\r\na=rtcp-mux\r\na=sendrecv\r\n"
       "a=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:";
  s += encoded;
  s += "\r\n";
  explicit_bzero(encoded, strlen(encoded));
  return s;
}

std::string SipMediaAnswer(const SipMediaOffer& offer, const std::string& local,
                           int rtp, int rtcp, const SipMediaKey& key,
                           uint64_t session_id) {
  const std::string address =
      "IN " + std::string(local.find(':') == local.npos ? "IP4 " : "IP6 ") +
      local;
  g_autofree char* encoded = g_base64_encode(key.data(), key.size());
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
  explicit_bzero(encoded, strlen(encoded));
  return s;
}
}  // namespace q4t::service
