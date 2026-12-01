#include "sip_outbound_request.h"

#include <algorithm>
#include <iterator>

#include "file_fetch_internal.h"
#include "q4t/server/http_framing.h"

namespace q4t::server {
namespace {
using service::ingress::Address;

std::string_view Text(const io::Json& object, const char* field) {
  const auto* value = object.Find(field);
  return value && value->IsString() ? std::string_view(value->str)
                                    : std::string_view{};
}
bool E164(std::string_view value) {
  return value.size() >= 3 && value.size() <= 16 && value[0] == '+' &&
         value[1] >= '1' && value[1] <= '9' &&
         std::ranges::all_of(value.substr(2),
                             [](char c) { return c >= '0' && c <= '9'; });
}
bool Credential(std::string_view value, size_t byte_limit) {
  return !value.empty() && value.size() <= byte_limit &&
         value.find_first_of("\r\n\0", 0, 3) == value.npos;
}
bool Nonblank(std::string_view value) {
  // UTF-8 forms of the Unicode White_Space property above ASCII.
  static constexpr std::string_view spaces[] = {
      "\u0085", "\u00a0", "\u1680", "\u2000", "\u2001", "\u2002", "\u2003",
      "\u2004", "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200a",
      "\u2028", "\u2029", "\u202f", "\u205f", "\u3000"};
  while (!value.empty()) {
    if (value.front() == ' ' ||
        (value.front() >= '\t' && value.front() <= '\r')) {
      value.remove_prefix(1);
      continue;
    }
    auto it = std::ranges::find_if(
        spaces, [&](auto s) { return value.starts_with(s); });
    if (it == std::end(spaces)) return true;
    value.remove_prefix(it->size());
  }
  return false;
}
bool Provider(std::string_view uri, OutboundSipRequest* request) {
  if (uri.size() < 6 || http::Lower(uri.substr(0, 5)) != "sips:" ||
      uri.find_first_of("/?#") != uri.npos ||
      std::ranges::any_of(uri, [](unsigned char c) {
        return c <= 32 || c >= 127 || c == '\\';
      }))
    return false;
  uri.remove_prefix(5);
  const auto parameter = uri.find(';');
  if (parameter != uri.npos &&
      http::Lower(uri.substr(parameter)) != ";transport=tcp")
    return false;
  if (!file_detail::ParseAuthority(uri.substr(0, parameter), 5061,
                                   &request->host, &request->port))
    return false;
  auto& host = request->host;
  if (host.ends_with('.')) host.pop_back();
  const auto address = Address::Parse(host);
  if (address.family != AF_UNSPEC)
    return file_detail::AllowedAddress(address, {});
  // libc also recognizes abbreviated, octal and hexadecimal IPv4 spellings.
  in_addr legacy{};
  if (inet_aton(host.c_str(), &legacy) != 0) return false;
  return host.contains('.') && !host.ends_with(".localhost") &&
         !host.ends_with(".local") && !host.ends_with(".localdomain") &&
         host != "home.arpa" && !host.ends_with(".home.arpa");
}
Status Invalid(ChatPlanError* error, std::string field,
               std::string_view message) {
  if (error) *error = {"invalid_request", "transport." + field, 400};
  return Status::Fail(std::string(message));
}
}  // namespace

Status ParseOutboundSipTransport(const io::Json& transport,
                                 OutboundSipRequest* out,
                                 ChatPlanError* error) {
  // The graph checks exact keys and required fields.
  // Never include credentials or the caller's phone numbers in an error.
  if (out) *out = {};
  if (Text(transport, "type") != "sip")
    return Invalid(error, "type", "Expected a SIP transport");
  OutboundSipRequest request;
  request.destination = Text(transport, "destination");
  if (!E164(request.destination))
    return Invalid(error, "destination", "Expected an E.164 phone number");
  const auto* trunk = transport.Find("trunk");
  if (!trunk || !Provider(Text(*trunk, "provider_url"), &request))
    return Invalid(error, "trunk.provider_url",
                   "Expected a public TLS SIP provider endpoint");
  request.caller_number = Text(*trunk, "caller_number");
  if (!E164(request.caller_number))
    return Invalid(error, "trunk.caller_number", "Expected an E.164 number");
  const auto* auth = trunk->Find("auth");
  if (!auth || Text(*auth, "type") != "digest")
    return Invalid(error, "trunk.auth.type", "Expected SIP Digest credentials");
  request.username = Text(*auth, "username");
  request.password = Text(*auth, "password");
  if (!Credential(request.username, 256) || !Nonblank(request.username))
    return Invalid(error, "trunk.auth.username", "Invalid SIP Digest username");
  if (!Credential(request.password, 4096))
    return Invalid(error, "trunk.auth.password", "Invalid SIP Digest password");
  if (out) *out = std::move(request);
  return {};
}
}  // namespace q4t::server
