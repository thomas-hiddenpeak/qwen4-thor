#include "live_sip_digest.h"

#include <openssl/evp.h>

#include <array>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>

#include "q4t/server/http_framing.h"

namespace q4t::service {
namespace {
namespace http = q4t::server::http;
std::optional<std::string> Value(std::string_view raw) {
  raw = http::Trim(raw);
  const bool quoted = raw.starts_with('"');
  if (quoted) {
    if (raw.size() < 2 || raw.back() != '"') return {};
    raw.remove_prefix(1);
    raw.remove_suffix(1);
  }
  std::string value;
  for (size_t i = 0; i < raw.size(); ++i) {
    const auto c = static_cast<unsigned char>(raw[i]);
    if (c < 32 || c == 127 || (!quoted && !http::IsToken(c))) return {};
    if (quoted && c == '\\') {
      if (++i == raw.size() || static_cast<unsigned char>(raw[i]) < 32 ||
          raw[i] == 127)
        return {};
    } else if (c == '"') {
      return {};
    }
    value += raw[i];
  }
  return value;
}
std::string Quote(std::string_view value) {
  std::string out = "\"";
  for (char c : value) {
    if (c == '\\' || c == '"') out += '\\';
    out += c;
  }
  return out + '"';
}
std::string Hash(const EVP_MD* digest,
                 std::initializer_list<std::string_view> parts) {
  std::unique_ptr<EVP_MD_CTX, decltype(&EVP_MD_CTX_free)> ctx(EVP_MD_CTX_new(),
                                                              EVP_MD_CTX_free);
  if (!ctx || !EVP_DigestInit_ex(ctx.get(), digest, nullptr)) return {};
  for (auto part : parts)
    if (!EVP_DigestUpdate(ctx.get(), part.data(), part.size())) return {};
  unsigned size = 0;
  unsigned char bytes[EVP_MAX_MD_SIZE]{};
  if (!EVP_DigestFinal_ex(ctx.get(), bytes, &size)) return {};
  constexpr std::string_view digits = "0123456789abcdef";
  std::string hex(size * 2, '0');
  for (unsigned i = 0; i < size; ++i) {
    hex[2 * i] = digits[bytes[i] >> 4];
    hex[2 * i + 1] = digits[bytes[i] & 15];
  }
  explicit_bzero(bytes, sizeof(bytes));
  return hex;
}
bool TokenListHas(std::string_view list, std::string_view wanted) {
  while (!list.empty()) {
    const auto sep = list.find(',');
    if (http::Trim(list.substr(0, sep)) == wanted) return true;
    if (sep == list.npos) break;
    list.remove_prefix(sep + 1);
  }
  return false;
}
}  // namespace

std::optional<SipDigestChallenge> SipDigestChallenge::Select(
    const std::vector<std::string>& headers) {
  std::optional<SipDigestChallenge> selected;
  int strength = 0;
  for (std::string_view h : headers) {
    auto space = h.find_first_of(" \t");
    if (space == h.npos || http::Lower(h.substr(0, space)) != "digest")
      continue;
    h = http::Trim(h.substr(space + 1));
    std::map<std::string, std::string> args;
    bool valid = true;
    while (!h.empty()) {
      size_t i = 0;
      bool quoted = false;
      for (; i < h.size(); ++i) {
        if (quoted && h[i] == '\\') {
          if (++i == h.size()) break;
        } else if (h[i] == '"') {
          quoted = !quoted;
        } else if (!quoted && h[i] == ',') {
          break;
        }
      }
      if (quoted || i + 1 == h.size()) {
        valid = false;
        break;
      }
      auto field = h.substr(0, i);
      h = i == h.size() ? std::string_view{} : http::Trim(h.substr(i + 1));
      const auto sep = field.find('=');
      if (sep == field.npos) {
        valid = false;
        break;
      }
      auto value = Value(field.substr(sep + 1));
      if (!value || !args.emplace(http::Lower(http::Trim(field.substr(0, sep))),
                                  std::move(*value))
                         .second) {
        valid = false;
        break;
      }
    }
    if (!valid || !args.contains("realm") || args["nonce"].empty()) continue;
    if (args.contains("charset") && http::Lower(args["charset"]) != "utf-8")
      continue;
    SipDigestChallenge c;
    auto algorithm =
        args.contains("algorithm") ? http::Lower(args["algorithm"]) : "md5";
    c.session = algorithm.ends_with("-sess");
    if (c.session) algorithm.resize(algorithm.size() - 5);
    int rank = 0;
    if (algorithm == "sha-512-256") {
      c.algorithm = "SHA-512-256";
      rank = 3;
    }
    if (algorithm == "sha-256") {
      c.algorithm = "SHA-256";
      rank = 2;
    }
    if (algorithm == "md5") {
      c.algorithm = "MD5";
      rank = 1;
    }
    if (rank <= strength) continue;
    c.realm = args["realm"];
    c.nonce = args["nonce"];
    c.has_opaque = args.contains("opaque");
    c.opaque = args["opaque"];
    c.userhash = http::Lower(args["userhash"]) == "true";
    if (args.contains("qop")) {
      const auto list = http::Lower(args["qop"]);
      if (TokenListHas(list, "auth"))
        c.qop = "auth";
      else if (TokenListHas(list, "auth-int"))
        c.qop = "auth-int";
      else
        continue;
    }
    strength = rank;
    selected = std::move(c);
  }
  return selected;
}

std::string SipDigestChallenge::Authorization(std::string_view username,
                                              std::string_view password,
                                              std::string_view method,
                                              std::string_view uri,
                                              std::string_view body,
                                              std::string_view cnonce) {
  const auto* md = EVP_get_digestbyname(
      algorithm == "SHA-512-256" ? "SHA512-256" : algorithm.c_str());
  if (!md || count == UINT32_MAX ||
      ((session || !qop.empty()) && cnonce.empty()))
    return {};
  std::string a1 = Hash(md, {username, ":", realm, ":", password});
  if (a1.empty()) return {};
  if (session) {
    auto value = Hash(md, {a1, ":", nonce, ":", cnonce});
    explicit_bzero(a1.data(), a1.size());
    a1 = std::move(value);
  }
  const std::string entity = qop == "auth-int" ? Hash(md, {body}) : "";
  auto a2 = qop == "auth-int" ? Hash(md, {method, ":", uri, ":", entity})
                              : Hash(md, {method, ":", uri});
  char nc[9]{};
  std::snprintf(nc, sizeof(nc), "%08x", ++count);
  std::string response;
  if (!a1.empty() && !a2.empty() && (qop != "auth-int" || !entity.empty())) {
    response = qop.empty() ? Hash(md, {a1, ":", nonce, ":", a2})
                           : Hash(md, {a1, ":", nonce, ":", nc, ":", cnonce,
                                       ":", qop, ":", a2});
  }
  explicit_bzero(a1.data(), a1.size());
  if (response.empty()) return {};
  auto user =
      userhash ? Hash(md, {username, ":", realm}) : std::string(username);
  if (user.empty()) return {};
  std::string header = "Digest username=" + Quote(user) +
                       ", realm=" + Quote(realm) + ", nonce=" + Quote(nonce) +
                       ", uri=" + Quote(uri) + ", response=" + Quote(response) +
                       ", algorithm=" + algorithm;
  if (session) header += "-sess";
  if (!qop.empty()) header += ", qop=" + qop + ", nc=" + nc;
  if (session || !qop.empty()) header += ", cnonce=" + Quote(cnonce);
  if (has_opaque) header += ", opaque=" + Quote(opaque);
  if (userhash) header += ", userhash=true";
  return header;
}
}  // namespace q4t::service
