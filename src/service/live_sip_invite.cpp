#include "live_sip_invite.h"

#include <algorithm>
#include <cctype>
#include <charconv>
#include <set>

#include "q4t/server/http_framing.h"

namespace q4t::service {
namespace {
using server::http::Lower;
using server::http::Trim;

bool Token(std::string_view s) {
  return !s.empty() && std::ranges::all_of(s, [](unsigned char c) {
    return std::isalnum(c) || std::string_view("-.!%*_+\x60'~").contains(c);
  });
}
bool Line(std::string_view line) {
  return std::ranges::all_of(
      line, [](unsigned char c) { return (c >= 32 && c != 127) || c == '\t'; });
}
template <class T>
bool Number(std::string_view s, T* out) {
  const auto [last, error] =
      std::from_chars(s.data(), s.data() + s.size(), *out);
  return error == std::errc{} && last == s.data() + s.size();
}
std::string Name(std::string_view field) {
  auto name = Lower(Trim(field));
  if (name == "v") return "via";
  if (name == "f") return "from";
  if (name == "t") return "to";
  if (name == "i") return "call-id";
  if (name == "l") return "content-length";
  if (name == "m") return "contact";
  if (name == "c") return "content-type";
  if (name == "o") return "event";
  return name;
}
// Split outside quoted display names, quoted parameters and <URI>s.
bool Next(std::string_view* rest, char sep, std::string_view* item) {
  auto s = *rest;
  bool quoted = false, angled = false;
  size_t i = 0;
  for (; i < s.size(); ++i) {
    const char c = s[i];
    if (quoted && c == '\\') {
      if (++i == s.size()) return false;
    } else if (c == '"') {
      quoted = !quoted;
    } else if (!quoted) {
      if (c == '<') {
        if (angled) return false;
        angled = true;
      } else if (c == '>') {
        if (!angled) return false;
        angled = false;
      } else if (!angled && c == sep) {
        break;
      }
    }
  }
  *item = Trim(s.substr(0, i));
  *rest = i == s.size() ? std::string_view{} : s.substr(i + 1);
  return !quoted && !angled && !item->empty() &&
         (i == s.size() || !rest->empty());
}

bool Field(std::string_view value, std::string_view param, std::string* first,
           std::string* selected) {
  std::string_view part;
  if (!Next(&value, ';', &part)) return false;
  if (first) *first = Lower(part);
  while (!value.empty()) {
    if (!Next(&value, ';', &part)) return false;
    const auto eq = part.find('=');
    if (Lower(Trim(part.substr(0, eq))) != param) continue;
    if (!selected->empty() || eq == part.npos) return false;
    auto v = Trim(part.substr(eq + 1));
    if (!Token(v)) return false;
    *selected = v;
  }
  return true;
}

bool Address(std::string_view text, std::string* uri) {
  // Ignore angle brackets in a quoted display name.
  if (text.starts_with('"')) {
    size_t i = 1;
    while (i < text.size() && text[i] != '"') {
      if (text[i] == '\\') ++i;
      ++i;
    }
    if (i >= text.size()) return false;
    text = Trim(text.substr(i + 1));
    if (!text.starts_with('<')) return false;
  }
  auto start = text.find('<');
  auto end = text.find('>');
  if (start != text.npos) {
    if (end == text.npos || end <= start ||
        text.find('<', start + 1) != text.npos)
      return false;
    auto after = Trim(text.substr(end + 1));
    if (!after.empty() && !after.starts_with(';')) return false;
    text = text.substr(start + 1, end - start - 1);
  } else {
    text = text.substr(0, text.find(';'));
  }
  auto colon = text.find(':');
  if (colon == text.npos || colon + 1 == text.size() ||
      text.find_first_of(" \t<>\"\\") != text.npos)
    return false;
  auto scheme = Lower(text.substr(0, colon));
  if (scheme != "sips" && scheme != "sip") return false;
  *uri = scheme + std::string(text.substr(colon));
  return true;
}

bool Loose(std::string_view uri) {
  uri = uri.substr(0, uri.find('?'));
  uri.remove_prefix(uri.rfind('@') + 1);
  while (uri.contains(';')) {
    uri.remove_prefix(uri.find(';') + 1);
    if (Lower(uri.substr(0, uri.find_first_of(";="))) == "lr") return true;
  }
  return false;
}
bool Start(std::string_view line, SipMessage& sip) {
  if (!Line(line)) return false;
  if (line.starts_with("SIP/2.0 ")) {
    return line.size() >= 12 && line[11] == ' ' &&
           Number(line.substr(8, 3), &sip.status) && sip.status >= 100 &&
           sip.status <= 699;
  }
  if (!line.ends_with(" SIP/2.0")) return false;
  line.remove_suffix(8);
  auto space = line.find(' ');
  if (space == line.npos || space + 1 == line.size() ||
      !Token(line.substr(0, space)))
    return false;
  sip.method = line.substr(0, space);
  sip.uri = line.substr(space + 1);
  return sip.uri.find_first_of(" \t") == sip.uri.npos && sip.uri.contains(':');
}

bool Decode(SipMessage& sip, const std::string& name, std::string_view value) {
  if (name == "via") {
    if (sip.via.empty()) {
      std::string_view top;
      auto list = value;
      if (!Next(&list, ',', &top) ||
          !Field(top, "branch", &sip.sent_by, &sip.branch) ||
          !sip.sent_by.starts_with("sip/2.0/tls ") ||
          sip.sent_by.size() <= 12 || sip.branch.empty())
        return false;
    }
    sip.via += "Via: " + std::string(value) + "\r\n";
  } else if (name == "from" || name == "to") {
    const bool from = name == "from";
    std::string_view part;
    auto rest = value;
    if (!Next(&rest, ',', &part) || !rest.empty()) return false;
    (from ? sip.from : sip.to) = value;
    return Field(value, "tag", nullptr, from ? &sip.from_tag : &sip.to_tag);
  } else if (name == "max-forwards") {
    unsigned hops;
    if (!Number(value, &hops) || hops > 255) return false;
    sip.exhausted = !hops;
  } else if (name == "require") {
    while (!value.empty()) {
      std::string_view option;
      if (!Next(&value, ',', &option) || !Token(option)) return false;
      if (!sip.required.empty()) sip.required += ", ";
      sip.required += option;
    }
  } else if (name == "call-id") {
    if (value.find_first_of(" \t,") != value.npos) return false;
    sip.call_id = value;
  } else if (name == "cseq") {
    const auto end = value.find_first_of(" \t");
    if (end == value.npos || !Number(value.substr(0, end), &sip.cseq) ||
        sip.cseq > 0x7fffffff)
      return false;
    auto verb = Trim(value.substr(end + 1));
    if (!Token(verb) || (!sip.status && sip.method != verb)) return false;
    sip.method = verb;
  } else if (name == "contact" || name == "record-route") {
    if (name == "record-route")
      sip.record_route += "Record-Route: " + std::string(value) + "\r\n";
    // Only INVITE establishes a route set. Other responses may carry
    // alternate contacts, including lists on redirection.
    if (sip.method != "INVITE" && !sip.status) return true;
    if (sip.status && (sip.status < 200 || sip.status >= 300)) return true;
    while (!value.empty()) {
      std::string_view part;
      std::string uri;
      if (!Next(&value, ',', &part) || !Address(part, &uri)) return false;
      if (name == "contact") {
        if (!sip.contact.empty()) return false;
        sip.contact = std::move(uri);
      } else {
        if (sip.routes.size() == 16) return false;
        sip.routes.push_back(std::move(uri));
      }
    }
  } else if (name == "content-type") {
    sip.content_type = Lower(Trim(value.substr(0, value.find(';'))));
  } else if (name == "event") {
    return Field(value, "id", &sip.event, &sip.event_id);
  } else if (name == "subscription-state") {
    return Field(value, "expires", &sip.state, &sip.expires);
  } else if (name == "www-authenticate") {
    sip.authenticate.emplace_back(value);
  } else if (name == "proxy-authenticate") {
    sip.proxy_authenticate.emplace_back(value);
  }
  return true;
}
}  // namespace

std::optional<size_t> SipFrameSize(std::string_view bytes, size_t limit,
                                   size_t max_body) {
  const auto end = bytes.find("\r\n\r\n");
  if (end == bytes.npos) {
    if (bytes.size() >= limit) return {};
    return 0;
  }
  if (end + 4 > limit) return {};
  auto line = bytes.find("\r\n");
  if (line == 0) return {};
  std::optional<size_t> length;
  bool after_length = false;
  for (size_t i = line + 2; i < end; i = line + 2) {
    line = bytes.find("\r\n", i);
    auto field = bytes.substr(i, line - i);
    if (field.starts_with(' ') || field.starts_with('\t')) {
      if (after_length) return {};
      continue;
    }
    const auto colon = field.find(':');
    if (colon == field.npos) return {};
    after_length = Name(field.substr(0, colon)) == "content-length";
    if (!after_length) continue;
    size_t n = 0;
    if (length || !Number(Trim(field.substr(colon + 1)), &n) || n > max_body ||
        n > limit - end - 4)
      return {};
    length = n;
  }
  if (!length) return {};
  const auto n = end + 4 + *length;
  return bytes.size() >= n ? n : 0;
}

std::optional<SipMessage> ParseSip(std::string_view frame) {
  SipMessage sip;
  const auto end = frame.find("\r\n\r\n");
  const auto start = frame.find("\r\n");
  if (end == frame.npos || !Start(frame.substr(0, start), sip)) return {};
  sip.body = frame.substr(end + 4);
  std::set<std::string> seen;
  size_t fields = 0;
  for (size_t at = start + 2; at < end;) {
    const auto begin = at;
    auto eol = frame.find("\r\n", at);
    auto line = frame.substr(at, eol - at);
    const auto colon = line.find(':');
    if (++fields > 512 || !Line(line) || line.starts_with(' ') ||
        line.starts_with('\t') || colon == line.npos ||
        !Token(Trim(line.substr(0, colon))))
      return {};
    auto name = Name(line.substr(0, colon));
    std::string value(Trim(line.substr(colon + 1)));
    at = eol + 2;
    while (at < end && (frame[at] == ' ' || frame[at] == '\t')) {
      if (name == "content-length") return {};
      eol = frame.find("\r\n", at);
      line = frame.substr(at, eol - at);
      if (!Line(line)) return {};
      value += ' ';
      value += Trim(line);
      at = eol + 2;
    }
    if (name == "authorization" || name == "proxy-authorization") continue;
    if (!sip.status && sip.method == "INVITE")
      sip.headers.append(frame.substr(begin, at - begin));
    if (name == "max-forwards" || name == "to" || name == "from" ||
        name == "call-id" || name == "cseq" || name == "content-length" ||
        name == "content-type" || name == "event" ||
        name == "subscription-state") {
      if (value.empty() || !seen.insert(name).second) return {};
    }
    if (name == "content-length") {
      size_t n;
      if (!Number(value, &n) || n != sip.body.size()) return {};
    }
    if (!Decode(sip, name, value)) return {};
  }
  if (sip.from.empty() || sip.to.empty() || sip.via.empty() ||
      sip.call_id.empty() || !seen.contains("cseq") ||
      !seen.contains("content-length"))
    return {};
  return sip;
}

bool SipMessage::Route(bool outbound, std::string* target,
                       std::string* lines) const {
  if (contact.empty() || (outbound && !contact.starts_with("sips:")))
    return false;
  *target = contact;
  lines->clear();
  bool strict = false;
  for (size_t i = 0; i < routes.size(); ++i) {
    const auto& r = routes[outbound ? routes.size() - i - 1 : i];
    if (outbound && !r.starts_with("sips:")) return false;
    if (!i && !Loose(r)) {
      *target = r;
      strict = true;
    } else {
      *lines += "Route: <" + r + ">\r\n";
    }
  }
  if (strict) *lines += "Route: <" + contact + ">\r\n";
  return true;
}

std::string SipMessage::Reply(int code, std::string_view tag,
                              std::string_view local,
                              std::string_view answer) const {
  std::string out = "SIP/2.0 " + std::to_string(code) +
                    (code == 200   ? " OK"
                     : code == 180 ? " Ringing"
                                   : " Response") +
                    "\r\n" + via + "From: " + from + "\r\nTo: " + to;
  if (to_tag.empty() && !tag.empty()) {
    out += ";tag=";
    out += tag;
  }
  out += "\r\nCall-ID: " + call_id + "\r\nCSeq: " + std::to_string(cseq) + " " +
         method + "\r\n";
  if (code == 420) out += "Unsupported: " + required + "\r\n";
  if (method == "INVITE" && code < 300) {
    out += record_route;
    if (!local.empty())
      out += "Contact: <sips:q4t@" + std::string(local) + ">\r\n";
  }
  if (!answer.empty()) out += "Content-Type: application/sdp\r\n";
  out += "Content-Length: " + std::to_string(answer.size()) + "\r\n\r\n";
  out += answer;
  return out;
}
std::optional<std::string> SipInviteOffer(const SipMessage& sip) {
  if (!sip.body.empty() &&
      (sip.content_type != "application/sdp" || sip.body.contains('\0')))
    return {};
  return std::string(sip.body);
}
}  // namespace q4t::service
