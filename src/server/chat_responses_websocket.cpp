#include "chat_server_internal.h"

#include "object_protocol.h"
#include "q4t/server/live_responses_execution.h"
#include "q4t/server/responses_websocket_session.h"

namespace q4t::server {
void ChatServer::HandleResponsesWebSocket(int fd,
                                          const HttpRequestHeaders& headers,
                                          std::string_view initial,
                                          std::string_view accept) {
  using namespace object_detail;
  using namespace std::chrono;
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed()) return;
  if (RejectUnhealthy(fd) ||
      !CheckMemoryAdmission(fd, MemoryCheckpoint::kPrepare))
    return;
  const auto client = http->Client();
  const auto current = [&] {
    return clients_.Authenticate(headers.client_id, headers.gateway_token);
  };
  const auto limit = [](const ClientIdentity& identity) {
    return identity.Scoped()
               ? std::min<size_t>(kWebSocketMessageLimit,
                                  identity.Limits()->max_body_bytes)
               : kWebSocketMessageLimit;
  };
  WebSocketSessionLimits limits;
  limits.message_bytes = limit(client);
  limits.idle = limits.session;
  HttpBodyLease memory(realtime_host_budget_);
  // Reserve the connection history and the bounded backlog of control frames.
  if (!memory.Acquire(kWebSocketOutputMaximumBytes + (96ULL << 20) +
                      limits.message_bytes)) {
    detail::SendError(fd, 503, "WebSocket memory unavailable", {},
                      "memory_pressure");
    return;
  }
  ResponsesWebSocketBackend backend;
  backend.acquire = [this, &client] {
    const auto id = detail::NewRequestId();
    return id.empty()
               ? nullptr
               : requests_.Register(
                     id, "",
                     steady_clock::now() + milliseconds(request_deadline_ms_),
                     client.Id());
  };
  backend.release = [this](const auto& control) { requests_.Remove(control); };
  const auto profile = headers.ResponsesProfile();
  backend.run = [&](const std::string& body, ResponsesWebSocketHistory& history,
                    const auto& control, NativeResponsesStream::Sink sink) {
    const auto identity = current();
    if (!identity.Allowed() || identity.Id() != client.Id())
      return Error(401, "client_authentication_failed",
                   "Client no longer authorized");
    if (identity.Scoped() && body.size() > identity.Limits()->max_body_bytes)
      return Error(413, "client_body_limit_exceeded",
                   "Request exceeds client body limit");
    ClientLease permit;
    if (!permit.Acquire(clients_, identity, ClientLane::kData))
      return Error(429, "client_capacity_exhausted",
                   "Client request capacity exhausted");
    return ExecuteOwnedResponses(
               body, identity, permit, control, std::move(sink),
               [&](const std::string& request) {
                 HandleChat(-1, request, GenerationApi::kResponse, control,
                            nullptr, nullptr, nullptr, nullptr, &history);
               },
               &profile, headers.responses_multi_agent)
        .reply;
  };
  WebSocketOutput output(kWebSocketOutputMaximumBytes, 64, 32ULL << 20);
  ResponsesWebSocketSession session(output, body_budget_, std::move(backend));
  if (!http->BeginWebSocket(accept, {})) return;
  WebSocketSessionCallbacks callbacks;
  callbacks.authorized = [&] {
    const auto identity = current();
    return identity.Allowed() && identity.Id() == client.Id();
  };
  callbacks.stopped = [this] { return stop_requested_.load(); };
  callbacks.cancel = [&] { session.Stop(); };
  const auto expire = steady_clock::now() + limits.session - limits.write;
  callbacks.tick = [&] {
    if (steady_clock::now() >= expire) session.Expire();
    return session.Tick();
  };
  callbacks.completed = [&] { return session.Expired(); };
  callbacks.message_ready = [&](size_t) { return session.Ready(); };
  callbacks.message = [&](auto opcode, auto message) {
    return message.size() <= limit(current()) &&
           session.Message(opcode, message);
  };
  RunWebSocketSession(fd, initial, output, callbacks, limits);
}
}  // namespace q4t::server
