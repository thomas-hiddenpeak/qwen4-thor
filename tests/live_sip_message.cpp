// Exercise the signaling grammar independently of the transport.
#include "live_sip_invite.h"
#include "live_sip_digest.h"

#include <cassert>
#include <string>

int main() {
  using namespace q4t::service;
  const std::string prefix =
      "INVITE sips:a@b SIP/2.0\r\n"
      "v: SIP/2.0/TLS b;branch=z9hG4bKwire\r\n"
      "f: \"a;tag=other\" <sips:a@b;tag=bogus>;tag=real\r\n"
      "t: <sips:c@d>\r\ni: one@b\r\nCSeq: 1 INVITE\r\n";
  const std::string suffix = "l: 0\r\n\r\n";
  const std::string frame =
      prefix +
      "m: \"<not-an-address>\" <sips:remote@b>\r\n"
      "Record-Route: <sips:loose@b;lr>, <sips:strict@c>\r\n"
      "Authorization : Digest field=1,\r\n more=2\r\n"
      "Proxy-Authorization: private\r\nX-Other: first\r\n folded\r\n" +
      suffix;
  for (size_t n = 0; n < frame.size(); ++n)
    assert(SipFrameSize(std::string_view(frame).substr(0, n)) == 0);
  assert(SipFrameSize(frame + frame) == frame.size());
  auto msg = ParseSip(frame);
  assert(msg && msg->from_tag == "real" && msg->to_tag.empty());
  assert(!msg->headers.contains("Authorization") &&
         !msg->headers.contains("more="));
  assert(msg->headers.ends_with("X-Other: first\r\n folded\r\nl: 0\r\n"));
  std::string target, routes;
  assert(msg->Route(false, &target, &routes) && target == "sips:remote@b");
  assert(routes == "Route: <sips:loose@b;lr>\r\nRoute: <sips:strict@c>\r\n");
  assert(msg->Route(true, &target, &routes) && target == "sips:strict@c");
  assert(routes == "Route: <sips:loose@b;lr>\r\nRoute: <sips:remote@b>\r\n");
  msg->routes[0] = "sip:plain@host";
  assert(!msg->Route(true, &target, &routes));
  for (const auto* invalid : {"Content-Length: 0\r\n", "l: 1234\r\n",
                              "l: 1\r\n 0\r\n", "l: 65536\r\n", "l: -1\r\n"})
    assert(!SipFrameSize(prefix + invalid + suffix));
  assert(!SipFrameSize(prefix + "\r\n"));
  assert(!SipFrameSize(prefix + "l: 49153\r\n\r\n", 81924, 49152));
  assert(SipFrameSize(prefix + "l: 49152\r\n\r\n", 81924, 49152) == 0);
  assert(!SipFrameSize(prefix + "l: 99999999999999999999999\r\n\r\n"));
  assert(!SipFrameSize(std::string(65535, 'a')));
  assert(!ParseSip(prefix + "l: 1\r\n\r\n"));
  for (const auto* invalid :
       {"From: <sip:a@b>\r\n", "Call-ID: two\r\n", "CSeq: 2 BYE\r\n",
        "Contact: <sip:a@b>, <sips:c@d>\r\n", "m: <sips:a@b>trailing\r\n",
        "X-Key: folded\nbad\r\n", "Max-Forwards: -1\r\n",
        "o: refer;id=2;id=1\r\n", "Authorization invalid\r\n",
        "Authorization: bad\nextra\r\n"})
    assert(!ParseSip(prefix + invalid + suffix));
  for (auto bad : {"2 CANCEL", "2147483648 INVITE", "1INVITE"}) {
    auto copy = prefix;
    copy.replace(copy.find("1 INVITE"), 8, bad);
    assert(!ParseSip(copy + suffix));
  }
  auto duplicate = prefix;
  duplicate.replace(duplicate.find("tag=real"), 8, "tag=real;tag=another");
  assert(!ParseSip(duplicate + suffix));
  assert(ParseSip(prefix + "Max-Forwards: 0\r\n" + suffix)->exhausted);
  auto required = ParseSip(prefix + "Require: example, feature\r\n" + suffix);
  assert(required &&
         required->Reply(420).contains("Unsupported: example, feature\r\n"));
  auto digest = SipDigestChallenge::Select(
      {"Digest realm=\"r\",nonce=\"a\",algorithm=MD5",
       "Digest "
       "realm=\"v,\\\"ue\",nonce=\"b\",qop=\"auth-int,auth\",algorithm=SHA-"
       "256"});
  assert(digest && digest->realm == "v,\"ue" && digest->nonce == "b" &&
         digest->qop == "auth" && digest->algorithm == "SHA-256");
  assert(!SipDigestChallenge::Select(
      {"Digest nonce=\"1\",realm=\"r\",nonce=\"2\""}));
  assert(!SipDigestChallenge::Select({"Digest nonce=\"1\",realm=\"r"}));
}
