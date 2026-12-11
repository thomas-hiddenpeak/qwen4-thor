#include "q4t/server/responses_websocket_session.h"

#include <chrono>
#include <thread>

#include "../src/server/object_protocol.h"
#include "q4t/server/http_connection.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

Json Read(WebSocketOutput& output) {
  const auto frame = output.Front();
  WebSocketDecoder decoder(false, 1U << 20);
  size_t used = 0;
  if (frame.empty() ||
      decoder.Consume(
          {reinterpret_cast<const uint8_t*>(frame.data()), frame.size()},
          &used) != WebSocketRead::kEvent ||
      used != frame.size())
    throw std::runtime_error("Expected a complete server WebSocket event");
  Json value;
  if (!q4t::io::ParseJson(std::string(decoder.Event().payload), &value))
    throw std::runtime_error("Expected a JSON WebSocket event");
  output.Acknowledge();
  return value;
}

template <class Predicate>
bool Until(ResponsesWebSocketSession& session, Predicate predicate) {
  const auto until = Clock::now() + 5s;
  while (Clock::now() < until) {
    if (!session.Tick()) return false;
    if (predicate()) return true;
    std::this_thread::sleep_for(1ms);
  }
  return false;
}
}  // namespace

Q4T_TEST(responses_websocket_create_preserves_native_contract_and_warmup) {
  ResponsesWebSocketCreate row;
  auto parse = [&](std::string_view message) {
    return ParseResponsesWebSocketCreate(message, &row);
  };
  Q4T_CHECK(
      parse(
          R"({"type":"response.create","model":"cpu","input":"a","store":false})")
          .ok());
  Q4T_CHECK(row.lane.empty() && row.request.GetBool("stream") &&
            !row.request.GetBool("store") && !row.request.Has("type"));
  Q4T_CHECK(
      parse(
          R"({"type":"response.create","generate":false,"stream_id":"tool.1-A","previous_response_id":"resp_real","prompt_cache_options":{"ttl":"12h"}})")
          .ok());
  Q4T_CHECK(row.lane == "tool.1-A" && !row.request.Has("stream_id") &&
            !row.request.Has("generate") &&
            row.request.GetString("previous_response_id") == "resp_real" &&
            row.request.Find("prompt_cache_options")->GetBool("prewarm") &&
            row.request.Find("prompt_cache_options")->GetString("ttl") ==
                "12h");
  for (const auto* invalid : {"null", "\"\"", "\"a/b\"", "\"有\""}) {
    const auto error =
        parse(std::string(R"({"type":"response.create","stream_id":)") +
              invalid + "}");
    Q4T_CHECK(error.code == "invalid_stream_id" && row.lane.empty());
  }
  Q4T_CHECK(
      !parse(R"({"type":"response.create","stream_id":"main","stream":false})")
           .ok());
  Q4T_CHECK(row.lane == "main");
  Q4T_CHECK(!parse(R"({"type":"response.create","background":false})").ok());
  Q4T_CHECK(
      !parse(R"({"type":"response.create","type":"response.create"})").ok());
  Q4T_CHECK(
      !parse(
           R"({"type":"response.create","generate":false,"prompt_cache_options":{"prewarm":1}})")
           .ok());
  Q4T_CHECK(ClassifyHttpConnection("GET", "/v1/responses") ==
            HttpConnectionClass::kRealtime);
  Q4T_CHECK(!IsResponsesUpgrade("POST", "/v1/responses") &&
            !IsResponsesUpgrade("GET", "/v1/responses/resp_1"));
  return true;
}

Q4T_TEST(responses_websocket_orders_lanes_and_scopes_recoverable_errors) {
  WebSocketOutput output;
  HttpBodyBudget inputs(1U << 20);
  std::atomic<bool> release_first = false;
  std::atomic<int> registered = 0, released = 0;
  ResponsesWebSocketBackend backend;
  backend.acquire = [&] {
    return std::make_shared<RequestControl>(
        "req_" + std::to_string(++registered), "", Clock::now() + 5s);
  };
  backend.release = [&](const auto&) { ++released; };
  backend.run = [&](const std::string& body, ResponsesWebSocketHistory&,
                    const auto& control, NativeResponsesStream::Sink sink) {
    Json request;
    if (!q4t::io::ParseJson(body, &request)) return Error(500, "body", "body");
    const auto input = request.GetString("input");
    if (input == "first") {
      while (!release_first.load() && !control->Cancelled())
        std::this_thread::sleep_for(1ms);
    }
    if (input == "bad")
      return Error(429, "client_rpm_exhausted", "Limit reached");
    return sink(Object({{"type", String("response.completed")},
                        {"sequence_number", Number(4)},
                        {"input", String(input)}}));
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  auto send = [&](std::string lane, std::string input) {
    auto event =
        Object({{"type", String("response.create")}, {"input", String(input)}});
    if (!lane.empty()) Set(&event, "stream_id", String(lane));
    return session.Message(WebSocketOpcode::kText, OutputJson(event));
  };
  Q4T_CHECK(send("a", "first") && send("a", "second") && send("b", "bad"));
  auto next = [&] {
    if (!Until(session, [&] { return !output.Front().empty(); }))
      throw std::runtime_error("No event");
    return Read(output);
  };
  auto error = next();
  Q4T_CHECK(error.GetString("stream_id") == "b" &&
            error.GetInt("status") == 429 &&
            error.Find("error")->GetString("code") == "client_rpm_exhausted");
  Q4T_CHECK(registered == 2);
  release_first = true;
  const auto first = next(), second = next();
  Q4T_CHECK(first.GetString("input") == "first" &&
            second.GetString("input") == "second");
  Q4T_CHECK(second.GetString("stream_id") == "a" &&
            second.GetInt("sequence_number") == 4);
  Q4T_CHECK(send("", "fresh"));
  Q4T_CHECK(!next().Has("stream_id"));
  Q4T_CHECK(
      Until(session, [&] { return released == 4 && inputs.Used() == 0; }));
  return true;
}

Q4T_TEST(
    responses_websocket_bounds_names_and_reports_expiry_after_cancellation) {
  WebSocketOutput output;
  HttpBodyBudget inputs(1U << 20);
  std::atomic<int> started = 0, finished = 0;
  ResponsesWebSocketBackend backend;
  backend.acquire = [&] {
    return std::make_shared<RequestControl>("req_" + std::to_string(++started),
                                            "", Clock::now() + 15s);
  };
  backend.release = [&](const auto&) { ++finished; };
  backend.run = [&](const std::string&, ResponsesWebSocketHistory&,
                    const auto& control, NativeResponsesStream::Sink) {
    while (!control->Cancelled()) std::this_thread::sleep_for(1ms);
    return Error(409, control->Reason(), "Cancelled");
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  auto send = [&](const std::string& lane) {
    auto event = Object(
        {{"type", String("response.create")}, {"input", String("hello")}});
    if (!lane.empty()) Set(&event, "stream_id", String(lane));
    return session.Message(WebSocketOpcode::kText, OutputJson(event));
  };
  Q4T_CHECK(send(""));
  for (int i = 0; i < 32; ++i) Q4T_CHECK(send(std::to_string(i)));
  Q4T_CHECK(started == 16 && finished == 0 && send("overflow"));
  auto error = Read(output);
  Q4T_CHECK(error.GetString("stream_id") == "overflow" &&
            error.Find("error")->GetString("code") ==
                "websocket_stream_limit_reached");
  session.Expire();
  Q4T_CHECK(!session.Ready());
  Q4T_CHECK(Until(session, [&] { return session.Expired(); }));
  error = Read(output);
  Q4T_CHECK(!error.Has("stream_id") && error.GetInt("status") == 400 &&
            error.Find("error")->GetString("code") ==
                "websocket_connection_limit_reached");
  Q4T_CHECK(inputs.Used() == 0 && started == 16 && finished == 16);
  return true;
}
