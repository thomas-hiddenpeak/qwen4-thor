#include "q4t/server/responses_websocket_session.h"

#include <chrono>
#include <thread>

#include "../src/server/object_protocol.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/responses_websocket_steering.h"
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

Q4T_TEST(responses_websocket_steer_preserves_user_input_and_rejections) {
  const auto request = [](Json input) {
    return Object({{"type", String("response.steer")},
                   {"previous_response_id", String("resp_previous")},
                   {"input", std::move(input)}});
  };
  ResponsesSteerInput steer;
  Q4T_CHECK(
      ParseResponsesSteer(request(String("use the latest record")), &steer));
  auto items = Array();
  AppendResponsesSteerInput(steer.input, &items);
  Q4T_CHECK(items.array.size() == 1 &&
            items.array.front().GetString("role") == "user");
  auto message = Object({{"role", String("user")}, {"content", Array()}});
  for (auto part :
       {Object({{"type", String("input_text")}, {"text", String("read")}}),
        Object({{"type", String("input_image")},
                {"detail", String("auto")},
                {"file_id", String("file_image")}}),
        Object({{"type", String("input_file")},
                {"file_id", String("file_doc")}})}) {
    Field(message, "content").array.push_back(std::move(part));
  }
  items.array = {message};
  Q4T_CHECK(ParseResponsesSteer(request(items), &steer));
  for (const auto* key : {"stream_id", "metadata", "model"}) {
    auto event = request(items);
    Set(&event, key, String("other"));
    Q4T_CHECK(!ParseResponsesSteer(std::move(event), &steer));
    auto error = steer.Failed("invalid_input", "Invalid user input");
    const auto* returned = error.Find("steer");
    Q4T_CHECK(returned && !returned->Has("id") &&
              returned->GetString("previous_response_id") == "resp_previous" &&
              OutputJson(*returned->Find("input")) == OutputJson(items));
  }
  Set(&message, "role", String("assistant"));
  items.array = {message};
  Q4T_CHECK(!ParseResponsesSteer(request(items), &steer));
  Q4T_CHECK(!ParseResponsesSteer(request(Array()), &steer));
  Q4T_CHECK(SupportsResponsesSteer(Object()));
  Q4T_CHECK(!SupportsResponsesSteer(
      Object({{"conversation", String("conv_other")}})));
  Q4T_CHECK(!SupportsResponsesSteer(
      Object({{"multi_agent", Object({{"enabled", Boolean(true)}})}})));
  return true;
}

Q4T_TEST(responses_websocket_steer_requires_real_client_results) {
  auto calls = Array();
  calls.array.push_back(Object({{"type", String("function_call")},
                                {"call_id", String("call_read")},
                                {"name", String("read_release_record")}}));
  calls.array.push_back(Object({{"type", String("mcp_approval_request")},
                                {"id", String("approval_a")}}));
  calls.array.push_back(Object(
      {{"type", String("tool_search_call")}, {"execution", String("server")}}));
  const auto stubs = ResponsesSteerRequired(Object({{"output", calls}}));
  Q4T_CHECK(stubs && stubs->array.size() == 2);
  Q4T_CHECK(stubs->array[0].GetString("name") == "read_release_record" &&
            !stubs->array[0].Has("output"));
  Q4T_CHECK(stubs->array[1].GetString("approval_request_id") == "approval_a");
  auto results = Array();
  results.array.push_back(Object({{"type", String("function_call_output")},
                                  {"call_id", String("call_read")},
                                  {"output", String("754")}}));
  Q4T_CHECK(!HasResponsesSteerResults(*stubs, results));
  results.array.push_back(Object({{"type", String("mcp_approval_response")},
                                  {"approval_request_id", String("approval_a")},
                                  {"approve", Boolean(true)}}));
  Q4T_CHECK(HasResponsesSteerResults(*stubs, results));
  auto duplicate = results.array.front();
  results.array.push_back(std::move(duplicate));
  Q4T_CHECK(!HasResponsesSteerResults(*stubs, results));
  return true;
}

namespace {
enum class SteerCase { kAutomatic, kTools, kRefused, kExpiry };

// The two executors expose the actual native commit boundary. The parent is
// held after response.created so the client can submit two independent steers.
bool ExerciseSteer(SteerCase mode, bool pressure = false) {
  WebSocketOutput output;
  OptionalMemoryBudget memory([](uint64_t bytes) {
    return bytes <= OptionalMemoryBudget::kMargin + (1ULL << 20);
  });
  HttpBodyBudget plain(8ULL << 20);
  HttpBodyBudget guarded(8ULL << 20, memory,
                         HttpBodyBudget::Policy::kApplication);
  auto& inputs = pressure ? guarded : plain;
  std::atomic<bool> finish_parent = false;
  std::atomic<int> started = 0, released = 0;
  Json successor;
  ResponsesWebSocketBackend backend;
  backend.acquire = [&] {
    return std::make_shared<RequestControl>("req_" + std::to_string(++started),
                                            "", Clock::now() + 5s);
  };
  backend.release = [&](const auto&) { ++released; };
  backend.run = [&](const std::string& wire, ResponsesWebSocketHistory&,
                    const auto& control, NativeResponsesStream::Sink sink) {
    Json request;
    if (!q4t::io::ParseJson(wire, &request)) return Error(500, "parse", "body");
    const bool parent = !request.Has("previous_response_id");
    if (!parent) {
      successor = request;
      if (mode == SteerCase::kRefused)
        return Error(429, "client_rate_limited", "quota");
    }
    auto response =
        Object({{"id", String(parent ? "resp_parent" : "resp_child")},
                {"output", Array()}});
    auto emit = [&](std::string type) {
      return sink(
          Object({{"type", String(std::move(type))}, {"response", response}}));
    };
    auto created = emit("response.created");
    if (!created.ok()) return created;
    while (parent && !finish_parent && !control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (control->Cancelled()) return Error(409, "cancelled", "cancelled");
    if (parent && (mode == SteerCase::kTools || mode == SteerCase::kExpiry))
      Field(response, "output")
          .array.push_back(Object({{"type", String("function_call")},
                                   {"name", String("read_release_record")},
                                   {"call_id", String("call_read")}}));
    return emit("response.completed");
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  auto next = [&] {
    if (!Until(session, [&] { return !output.Front().empty(); }))
      throw std::runtime_error("Expected steering event");
    return Read(output);
  };
  auto send = [&](Json event) {
    return session.Message(WebSocketOpcode::kText, OutputJson(event));
  };
  auto create = Object({{"type", String("response.create")},
                        {"stream_id", String("main")},
                        {"input", String("parent")},
                        {"instructions", String("original settings")}});
  Q4T_CHECK(send(create));
  Q4T_CHECK(next().GetString("type") == "response.created");
  std::vector<std::string> ids;
  const std::vector<std::string> texts = {
      pressure ? std::string(40000, 'a') : "first",
      pressure ? std::string(40000, 'b') : "second"};
  for (const auto& text : texts) {
    Q4T_CHECK(send(Object({{"type", String("response.steer")},
                           {"previous_response_id", String("resp_parent")},
                           {"input", String(text)}})));
    auto receipt = next();
    Q4T_CHECK(receipt.GetString("type") == "response.steer.accepted" &&
              receipt.GetString("stream_id") == "main" &&
              receipt.GetInt("sequence_number") == int64_t(ids.size() + 1));
    ids.push_back(receipt.Find("steer")->GetString("id"));
  }
  Q4T_CHECK(!ids[0].empty() && ids[0] != ids[1]);
  finish_parent = true;
  auto terminal = next();
  Q4T_CHECK(terminal.GetString("type") == "response.completed" &&
            terminal.GetInt("sequence_number") == 3);
  if (mode == SteerCase::kTools || mode == SteerCase::kExpiry) {
    for (const auto& id : ids) {
      auto event = next();
      Q4T_CHECK(
          event.GetString("type") == "response.steer.pending" &&
          event.Find("steer")->GetString("id") == id &&
          event.GetArray("required_input")->array.size() == 1 &&
          event.GetArray("required_input")->array[0].GetString("call_id") ==
              "call_read");
    }
    if (mode == SteerCase::kExpiry) {
      session.Expire();
    } else {
      Set(&create, "previous_response_id", String("resp_parent"));
      Set(&create, "instructions", String("explicit settings"));
      Q4T_CHECK(send(create));
      Q4T_CHECK(next().Find("error")->GetString("code") ==
                "tool_outputs_required");
      auto results = Array();
      results.array.push_back(Object({{"type", String("function_call_output")},
                                      {"call_id", String("call_read")},
                                      {"output", String("754")}}));
      Set(&create, "input", std::move(results));
      Q4T_CHECK(send(create));
    }
  }
  if (mode == SteerCase::kRefused || mode == SteerCase::kExpiry || pressure) {
    for (size_t i = 0; i < ids.size(); ++i) {
      auto failed = next();
      Q4T_CHECK(failed.GetString("type") == "response.steer.failed" &&
                failed.Find("steer")->GetString("id") == ids[i] &&
                failed.Find("steer")->GetString("input") == texts[i]);
    }
    auto last = next();
    Q4T_CHECK(last.GetString("type") == "error");
    if (pressure) {
      Q4T_CHECK(last.GetInt("status") == 503 &&
                last.GetString("stream_id") == "main" &&
                last.Find("error")->GetString("code") ==
                    "body_capacity_exhausted");
      Q4T_CHECK(started == 1 && released == 1 && !inputs.Used() &&
                !memory.Used() && successor.IsNull() && output.Front().empty());
      return true;
    }
    Q4T_CHECK(last.Find("error")->GetString("code") ==
              (mode == SteerCase::kExpiry ? "websocket_connection_limit_reached"
                                          : "client_rate_limited"));
    Q4T_CHECK(!inputs.Used());
    return true;
  }
  auto committed = next();
  Q4T_CHECK(committed.GetString("type") == "response.created" &&
            committed.Find("response")->GetString("id") == "resp_child");
  Q4T_CHECK(next().GetString("type") == "response.completed");
  Q4T_CHECK(Until(session, [&] { return released == 2; }));
  const auto* items = successor.GetArray("input");
  Q4T_CHECK(items &&
            items->array.size() == (mode == SteerCase::kTools ? 3 : 2));
  Q4T_CHECK(items->array[0].GetString("content") == "first" &&
            items->array[1].GetString("content") == "second");
  if (mode == SteerCase::kTools)
    Q4T_CHECK(items->array[2].GetString("call_id") == "call_read");
  Q4T_CHECK(
      successor.GetString("instructions") ==
      (mode == SteerCase::kTools ? "explicit settings" : "original settings"));
  return true;
}
}  // namespace
Q4T_TEST(responses_websocket_steer_commits_automatic_successor) {
  return ExerciseSteer(SteerCase::kAutomatic);
}
Q4T_TEST(responses_websocket_steer_waits_for_explicit_tool_results) {
  return ExerciseSteer(SteerCase::kTools);
}
Q4T_TEST(responses_websocket_large_steered_requests_return_all_owned_inputs) {
  return ExerciseSteer(SteerCase::kAutomatic, true) &&
         ExerciseSteer(SteerCase::kTools, true);
}
Q4T_TEST(responses_websocket_steer_refused_successor_returns_original_input) {
  return ExerciseSteer(SteerCase::kRefused);
}
Q4T_TEST(responses_websocket_steer_returns_waiting_input_before_expiry) {
  return ExerciseSteer(SteerCase::kExpiry);
}

Q4T_TEST(responses_websocket_steer_keeps_slow_socket_drainable) {
  WebSocketOutput output(1U << 20, 1, 1U << 16);
  HttpBodyBudget inputs(1U << 20);
  std::atomic<bool> writing = false, released = false;
  ResponsesWebSocketBackend backend;
  backend.acquire = [] {
    return std::make_shared<RequestControl>("req_slow", "", Clock::now() + 5s);
  };
  backend.release = [&](const auto&) { released = true; };
  backend.run = [&](const std::string&, ResponsesWebSocketHistory&,
                    const auto& control, NativeResponsesStream::Sink sink) {
    const auto response =
        Object({{"id", String("resp_slow")}, {"output", Array()}});
    auto created = sink(
        Object({{"type", String("response.created")}, {"response", response}}));
    if (!created.ok()) return created;
    writing = true;
    auto running = sink(Object(
        {{"type", String("response.in_progress")}, {"response", response}}));
    while (running.ok() && !control->Cancelled())
      std::this_thread::sleep_for(1ms);
    return Error(409, "cancelled", "cancelled");
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  Q4T_CHECK(session.Message(WebSocketOpcode::kText,
                            R"({"type":"response.create","input":"start"})"));
  Q4T_CHECK(Until(session, [&] { return writing.load(); }));
  Q4T_CHECK(session.Message(
      WebSocketOpcode::kText,
      R"({"type":"response.steer","previous_response_id":"resp_slow","input":"wait"})"));
  Q4T_CHECK(!session.Ready());
  Q4T_CHECK(Read(output).GetString("type") == "response.created");
  std::set<std::string> events;
  for (int i = 0; i < 2; ++i) {
    Q4T_CHECK(Until(session, [&] { return !output.Front().empty(); }));
    const auto event = Read(output);
    Q4T_CHECK(!event.Has("stream_id") &&
              event.GetInt("sequence_number") == i + 1);
    events.insert(event.GetString("type"));
  }
  Q4T_CHECK(events.contains("response.in_progress") &&
            events.contains("response.steer.accepted") && session.Ready());
  session.Stop();
  const auto deadline = Clock::now() + 5s;
  while (!released && Clock::now() < deadline) std::this_thread::sleep_for(1ms);
  Q4T_CHECK(released);
  return true;
}

Q4T_TEST(responses_websocket_create_preserves_native_contract_and_warmup) {
  ResponsesWebSocketCommand row;
  auto parse = [&](std::string_view message) {
    return ParseResponsesWebSocketCommand(message, &row);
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
  const auto http_only =
      parse(R"({"type":"response.create","background_options":{}})");
  Q4T_CHECK(http_only.http_status == 400 &&
            http_only.value.GetString("param") == "background_options");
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

Q4T_TEST(responses_websocket_pressure_before_parse_and_at_dequeue) {
  static std::atomic<uint64_t> extra;
  extra = 0;
  OptionalMemoryBudget memory([](uint64_t need) {
    return need <= OptionalMemoryBudget::kMargin + extra.load();
  });
  HttpBodyBudget inputs(8ULL << 20, memory,
                        HttpBodyBudget::Policy::kApplication);
  WebSocketOutput output;
  std::atomic<bool> unblock = false;
  std::atomic<int> started = 0, released = 0;
  std::atomic<uint64_t> held = 0;
  ResponsesWebSocketBackend backend;
  backend.acquire = [&] {
    return std::make_shared<RequestControl>(
        "req_" + std::to_string(++started), "", Clock::now() + 5s);
  };
  backend.release = [&](const auto&) { ++released; };
  backend.run = [&](const std::string& body, ResponsesWebSocketHistory&,
                    const auto& control, NativeResponsesStream::Sink sink) {
    while (!unblock && !control->Cancelled())
      std::this_thread::sleep_for(1ms);
    if (body.size() > 65536) held = memory.Used();
    return sink(Object({{"type", String("response.completed")}}));
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  const auto send = [&](size_t bytes) {
    return session.Message(
        WebSocketOpcode::kText,
        OutputJson(Object({{"type", String("response.create")},
                           {"stream_id", String("main")},
                           {"input", String(std::string(bytes, 'x'))}})));
  };
  const auto next = [&] {
    if (!Until(session, [&] { return !output.Front().empty(); }))
      throw std::runtime_error("Expected a WebSocket event");
    return Read(output);
  };
  Q4T_CHECK(send(100000));
  const auto early = next();
  Q4T_CHECK(early.GetInt("status") == 503 && !early.Has("stream_id") &&
            !started && !inputs.Used() && !memory.Used());
  std::string dense = R"({"type":"response.create","input":[1)";
  for (int i = 1; i < 3000; ++i) dense += ",1";
  dense += "]}";
  Q4T_CHECK(dense.size() < 65536);
  Q4T_CHECK(session.Message(WebSocketOpcode::kText, dense));
  const auto rejected = next();
  Q4T_CHECK(rejected.GetInt("status") == 503 && !rejected.Has("stream_id") &&
            rejected.Find("error")->GetString("code") ==
                "body_capacity_exhausted");
  Q4T_CHECK(!started && !inputs.Used() && !memory.Used());
  Q4T_CHECK(send(1) && started == 1);
  extra = 4ULL << 20;
  Q4T_CHECK(send(100000) && started == 1 && memory.Used() == (1ULL << 20));
  extra = 1ULL << 20;
  unblock = true;
  Q4T_CHECK(next().GetString("type") == "response.completed");
  const auto late = next();
  Q4T_CHECK(late.GetInt("status") == 503 &&
            late.GetString("stream_id") == "main" &&
            late.Find("error")->GetString("code") == "body_capacity_exhausted");
  Q4T_CHECK(started == 1 && released == 1 && !inputs.Used() && !memory.Used());
  extra = 4ULL << 20;
  Q4T_CHECK(send(100000) && next().GetString("type") == "response.completed");
  Q4T_CHECK(Until(session, [&] { return released == 2 && !inputs.Used(); }));
  Q4T_CHECK(held > (1ULL << 20) && !memory.Used() && started == 2);
  return true;
}

Q4T_TEST(responses_websocket_history_pressure_keeps_same_lane_retryable) {
  static std::atomic<uint64_t> extra;
  extra = 2ULL << 20;
  OptionalMemoryBudget memory([](uint64_t need) {
    return need <= OptionalMemoryBudget::kMargin + extra.load();
  });
  HttpBodyBudget inputs(8ULL << 20, memory,
                        HttpBodyBudget::Policy::kApplication);
  WebSocketOutput output;
  std::atomic<bool> unblock = false;
  std::atomic<int> readers = 0, released = 0;
  std::atomic<uint64_t> held = 0;
  int started = 0;
  ResponsesWebSocketBackend backend;
  backend.acquire = [&] {
    return std::make_shared<RequestControl>("req_" + std::to_string(++started),
                                            "", Clock::now() + 5s);
  };
  backend.release = [&](const auto&) { ++released; };
  backend.run = [&](const std::string& body, ResponsesWebSocketHistory& history,
                    const auto& control, NativeResponsesStream::Sink sink) {
    if (!body.contains("previous_response_id")) {
      auto parent = std::make_shared<ResponsesWebSocketParent>(history.budget);
      parent->id = "resp_parent";
      parent->data =
          OutputJson(Object({{"history", String(std::string(200000, 'a'))}}));
      if (!parent->bytes.Acquire(parent->data.capacity()))
        return Error(500, "probe", "cache");
      history.next = parent;
    } else {
      if (!history.previous || history.previous->id != "resp_parent")
        return Error(500, "probe", "parent lost");
      held = memory.Used();
      ++readers;
      while (!unblock && !control->Cancelled())
        std::this_thread::sleep_for(1ms);
    }
    return sink(Object({{"type", String("response.completed")}}));
  };
  ResponsesWebSocketSession session(output, inputs, std::move(backend));
  const auto send = [&](std::string_view lane, bool read) {
    auto body = Object({{"type", String("response.create")},
                        {"stream_id", String(std::string(lane))},
                        {"input", String("next")}});
    if (read) Set(&body, "previous_response_id", String("resp_parent"));
    return session.Message(WebSocketOpcode::kText, OutputJson(body));
  };
  const auto drained = [&] {
    return Until(session, [&] {
      return !output.Front().empty() && released == started && !inputs.Used();
    });
  };
  Q4T_CHECK(send("main", false) && drained());
  Q4T_CHECK(Read(output).GetString("type") == "response.completed" &&
            !memory.Used());
  Q4T_CHECK(send("fork", true) && Until(session, [&] { return readers == 1; }));
  Q4T_CHECK(held >= 800000 && held == memory.Used());
  extra = held.load();
  Q4T_CHECK(send("main", true) && started == 2 && !output.Front().empty());
  auto denied = Read(output);
  Q4T_CHECK(denied.GetInt("status") == 503 &&
            denied.GetString("stream_id") == "main" &&
            denied.Find("error")->GetString("code") ==
                "body_capacity_exhausted" &&
            held == memory.Used());
  unblock = true;
  Q4T_CHECK(drained() && Read(output).GetString("stream_id") == "fork" &&
            !memory.Used());
  Q4T_CHECK(send("main", true) && drained());
  Q4T_CHECK(Read(output).GetString("type") == "response.completed" &&
            readers == 2 && started == 3 && !memory.Used());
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
