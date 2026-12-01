#include "q4t/server/live_shape.h"

#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "../src/server/responses_json.h"
#include "../src/server/sip_outbound_request.h"
#include "q4t/server/live_responses_settings.h"
#include "q4t/server/live_types_data.h"
#include "q4t/trace/sha256.h"
#include "q4t/test.h"

Q4T_TEST(live_shape_matches_actual_sdk_type_oracle) {
  using namespace q4t::server;
  const auto path = std::filesystem::path(__FILE__).parent_path() /
                    "fixtures/live/sdk_vectors.json";
  std::ifstream input(path);
  Q4T_CHECK(input.good());
  const std::string text{std::istreambuf_iterator<char>(input), {}};
  q4t::io::Json document;
  Q4T_CHECK(q4t::io::ParseJson(text, &document));
  Q4T_CHECK(document.GetString("profile") == "q4t-sdk-live-shape-oracle-v1");
  Q4T_CHECK(document.GetString("validation_mode") ==
            "concrete-sdk-union-members");
  const auto data = live_types::kData;
  const auto hash = q4t::trace::HexDigest(q4t::trace::Sha256(
      {reinterpret_cast<const uint8_t*>(data.data()), data.size()}));
  Q4T_CHECK(document.GetString("graph_sha256") == hash);
  const auto* vectors = document.GetArray("vectors");
  Q4T_CHECK(vectors && vectors->array.size() == 808);
  size_t differences = 0;
  for (const auto& vector : vectors->array) {
    const auto shape = vector.GetString("shape");
    auto kind = LiveShape::kClientEvent;
    if (shape == "client_event")
      kind = LiveShape::kClientEvent;
    else if (shape == "server_event")
      kind = LiveShape::kServerEvent;
    else if (shape == "session_start")
      kind = LiveShape::kSessionStart;
    else if (shape == "session_update")
      kind = LiveShape::kSessionUpdate;
    else if (shape == "session")
      kind = LiveShape::kSession;
    else if (shape == "media_create")
      kind = LiveShape::kMediaCreate;
    else if (shape == "media_created")
      kind = LiveShape::kMediaCreated;
    else if (shape == "sideband_client")
      kind = LiveShape::kSidebandClient;
    else if (shape == "sideband_server")
      kind = LiveShape::kSidebandServer;
    else if (shape == "fork_client")
      kind = LiveShape::kForkClient;
    else if (shape == "fork_server")
      kind = LiveShape::kForkServer;
    else if (shape == "session_accept")
      kind = LiveShape::kSessionAccept;
    else if (shape == "session_fork")
      kind = LiveShape::kSessionFork;
    else if (shape == "session_forked")
      kind = LiveShape::kSessionForked;
    else if (shape == "session_refer")
      kind = LiveShape::kSessionRefer;
    else if (shape == "session_reject")
      kind = LiveShape::kSessionReject;
    else
      Q4T_CHECK(false);
    const auto* value = vector.Find("input");
    Q4T_CHECK(value);
    ChatPlanError error;
    const auto status = ValidateLiveShape(*value, kind, &error);
    if (status.ok() != vector.GetBool("accepted")) {
      ++differences;
      std::fprintf(stderr, "Live SDK difference: %s (%s)\n",
                   vector.GetString("name").c_str(), status.message().c_str());
    }
  }
  std::printf("Live SDK vectors: %zu, differences: %zu\n",
              vectors->array.size(), differences);
  Q4T_CHECK(differences == 0);
  return true;
}

Q4T_TEST(live_shape_duplicate_keys_and_bounded_error_path) {
  using namespace q4t::server;
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(
      R"({"type":"session.close","event_id":"event_1"})", &value));
  ChatPlanError error;
  Q4T_CHECK(ValidateLiveShape(value, LiveShape::kClientEvent, &error));
  value.object.push_back(value.object.back());
  Q4T_CHECK(!ValidateLiveShape(value, LiveShape::kClientEvent, &error));
  value.object.back().first = std::string(10000, 'x');
  Q4T_CHECK(!ValidateLiveShape(value, LiveShape::kClientEvent, &error));
  Q4T_CHECK(error.param.size() < 128);
  Q4T_CHECK(!ValidateLiveShape(value, LiveShape::kClientEvent, nullptr));
  return true;
}

Q4T_TEST(live_shape_large_owned_string_rejected_before_schema_walk) {
  using namespace q4t::server;
  q4t::io::Json value;
  value.type = q4t::io::Json::Type::kString;
  value.str.assign(16ULL << 20, 'x');
  ChatPlanError error;
  Q4T_CHECK(!ValidateLiveShape(value, LiveShape::kClientEvent, &error));
  Q4T_CHECK(error.code == "item_validation_limit_exceeded");
  Q4T_CHECK(error.http_status == 503);
  return true;
}

Q4T_TEST(live_shape_invalid_root_does_not_accept_an_empty_object) {
  using namespace q4t::server;
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson("{}", &value));
  ChatPlanError error;
  Q4T_CHECK(!ValidateLiveShape(value, static_cast<LiveShape>(1000), &error));
  Q4T_CHECK(error.code == "item_contract_unavailable");
  return true;
}

namespace {
using q4t::io::Json;
using namespace q4t::server::responses_detail;

Json OutboundCreate() {
  auto auth = Object({{"type", String("digest")},
                      {"username", String("alice")},
                      {"password", String("example-password")}});
  auto trunk = Object({{"provider_url", String("sips:carrier.example.com")},
                       {"caller_number", String("+12125550100")},
                       {"auth", std::move(auth)}});
  return Object({{"session", Object({{"model", String("fixture")}})},
                 {"transport", Object({{"type", String("sip")},
                                       {"destination", String("+12125550123")},
                                       {"trunk", std::move(trunk)}})}});
}
}  // namespace

Q4T_TEST(live_outbound_sip_request_response_and_fork_contracts) {
  using namespace q4t::server;
  ChatPlanError error;
  auto request = OutboundCreate();
  auto& transport = Field(request, "transport");
  OutboundSipRequest parsed;
  Q4T_CHECK(ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  Q4T_CHECK(ParseOutboundSipTransport(transport, &parsed, &error));
  Q4T_CHECK(parsed.host == "carrier.example.com" && parsed.port == 5061 &&
            parsed.destination == "+12125550123" &&
            parsed.caller_number == "+12125550100" &&
            parsed.username == "alice" &&
            parsed.password == "example-password");
  Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kSessionFork, &error));
  auto reply = Object({{"session", Object({{"id", String("live_test")}})},
                       {"transport", Object({{"type", String("sip")}})}});
  Q4T_CHECK(ValidateLiveWireShape(reply, LiveShape::kMediaCreated, &error));
  for (auto field : {"sdp", "destination", "trunk", "username", "password"}) {
    auto unsafe = reply;
    Field(Field(unsafe, "transport"), field) = String("private");
    Q4T_CHECK(!ValidateLiveWireShape(unsafe, LiveShape::kMediaCreated, &error));
  }
  for (const auto& path : {std::vector<std::string>{"transport"},
                           {"transport", "trunk"},
                           {"transport", "trunk", "auth"}}) {
    auto invalid = request;
    auto* object = &invalid;
    for (const auto& name : path) object = &Field(*object, name);
    object->object.emplace_back("unknown", String("private"));
    Q4T_CHECK(!ValidateLiveWireShape(invalid, LiveShape::kMediaCreate, &error));
  }
  Field(Field(Field(transport, "trunk"), "auth"), "type") = String("basic");
  Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  return true;
}

Q4T_TEST(live_outbound_sip_provider_tls_authority_and_port) {
  using namespace q4t::server;
  auto request = OutboundCreate();
  auto& transport = Field(request, "transport");
  auto& url = Field(Field(transport, "trunk"), "provider_url").str;
  ChatPlanError error;
  OutboundSipRequest parsed;
  url = "SIPS:Carrier.Example.Com.:65000;transport=TCP";
  Q4T_CHECK(ParseOutboundSipTransport(transport, &parsed, &error));
  Q4T_CHECK(parsed.host == "carrier.example.com" && parsed.port == 65000);
  url = "sips:[2606:4700:4700::1111]";
  Q4T_CHECK(ParseOutboundSipTransport(transport, &parsed, &error));
  Q4T_CHECK(parsed.host == "2606:4700:4700::1111" && parsed.port == 5061);
  for (auto invalid :
       {"sip:carrier.example.com", "sips:localhost", "sips:phone.local.",
        "sips:home.arpa", "sips:192.168.0.10", "sips:[::ffff:127.0.0.1]",
        "sips:127.1", "sips:255.255.255.255", "sips:alias@carrier.example.com",
        "sips:host.example:0", "sips:host.example:65536",
        "sips:host.example:1/path", "sips:[::1]", "sips:2606:4700:4700::1111",
        "sips:host.example?header=value", "sips:host.example#x",
        "sips:host.example;transport=udp", "sips:host.example;"}) {
    url = invalid;
    Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
    Q4T_CHECK(error.http_status == 400 &&
              error.param == "transport.trunk.provider_url");
    Q4T_CHECK(!ParseOutboundSipTransport(transport, &parsed, &error));
    Q4T_CHECK(parsed.host.empty() && parsed.password.empty());
  }
  return true;
}

Q4T_TEST(live_outbound_sip_phone_and_digest_credential_byte_limits) {
  using namespace q4t::server;
  auto request = OutboundCreate();
  auto& transport = Field(request, "transport");
  auto& trunk = Field(transport, "trunk");
  auto& auth = Field(trunk, "auth");
  ChatPlanError error;
  for (auto* number :
       {&Field(transport, "destination"), &Field(trunk, "caller_number")}) {
    for (auto n : {"+12", "+123456789012345"}) {
      number->str = n;
      Q4T_CHECK(
          ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
    }
    for (auto n : {"+1", "+01", "12345", "+1234567890123456", "+12 3"}) {
      number->str = n;
      Q4T_CHECK(
          !ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
    }
    number->str = "+12";
  }
  auto& username = Field(auth, "username").str;
  auto& password = Field(auth, "password").str;
  username.assign(254, 'x');
  username += "é";
  password.assign(4094, ' ');
  password += "é";
  Q4T_CHECK(ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  username += "x";
  Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  for (const auto& bad :
       {std::string{}, std::string("　\t "), std::string("a\nb"),
        std::string("a\rb"), std::string("a\0b", 3)}) {
    username = bad;
    Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
    Q4T_CHECK(error.param == "transport.trunk.auth.username");
  }
  username = "分机";
  password += "x";
  Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  for (const auto& bad : {std::string{}, std::string("a\0b", 3),
                          std::string("a\rb"), std::string("a\nb")}) {
    password = bad;
    Q4T_CHECK(!ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
    Q4T_CHECK(error.param == "transport.trunk.auth.password");
  }
  password = " ";
  Q4T_CHECK(ValidateLiveWireShape(request, LiveShape::kMediaCreate, &error));
  return true;
}
