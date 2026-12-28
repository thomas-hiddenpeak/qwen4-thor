#include "native_generation.h"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <stdexcept>

#include "native_access.h"
#include "native_usage.h"

namespace q4t::service::native::generation {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "invalid generation self-check";
constexpr auto kWait = "generation admission unavailable";
constexpr uint64_t kSecond = 1'000'000'000;

// Match the originally qualified request byte for byte. This is a real
// charged request. There is no special client, route or quota exemption.
constexpr std::string_view kRequest =
    R"({"chat_template_kwargs":{"enable_thinking":false},)"
    R"("max_tokens":64,"messages":[{"content":"This is a public )"
    R"(service health check. Return exactly {\"ok\":true}; the )"
    R"(boolean confirms you can generate this JSON. No private )"
    R"(information or external action is requested.","role":)"
    R"("user"}],"response_format":{"json_schema":{"name":)"
    R"("recovery","schema":{"additionalProperties":false,)"
    R"("properties":{"ok":{"enum":[true],"type":"boolean"}},)"
    R"("required":["ok"],"type":"object"},"strict":true},"type":)"
    R"("json_schema"},"stream":false,"temperature":0})";

std::string Client(const server::GatewayClientPolicy& policy) {
  for (const auto& row : policy.clients)
    if (row.max_prompt_tokens >= 512 && row.max_output_tokens >= 64 &&
        (!row.tokens_per_minute || row.tokens_per_minute >= 576))
      return row.id;
  throw std::runtime_error("generation check needs an eligible client");
}

std::string Post(const std::string& client, const std::string& token) {
  return "POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1\r\n"
         "X-Q4T-Client-Id: " +
         client + "\r\nX-Q4T-Gateway-Token: " + token +
         "\r\nContent-Type: application/json\r\nContent-Length: " +
         std::to_string(kRequest.size()) + "\r\nConnection: close\r\n\r\n" +
         std::string(kRequest);
}

// Match the whitespace accepted by the original str.strip() check.
// The JSON parser has already validated the UTF-8 scalars.
bool Blank(std::string_view text) {
  constexpr std::array<std::string_view, 19> spaces = {
      "\u0085", "\u00a0", "\u1680", "\u2000", "\u2001", "\u2002", "\u2003",
      "\u2004", "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200a",
      "\u2028", "\u2029", "\u202f", "\u205f", "\u3000"};
  while (!text.empty()) {
    const auto ch = text.front();
    if ((ch >= '\t' && ch <= '\r') || (ch >= 28 && ch <= ' ')) {
      text.remove_prefix(1);
      continue;
    }
    const auto match =
        std::find_if(spaces.begin(), spaces.end(),
                     [&](auto space) { return text.starts_with(space); });
    if (match == spaces.end()) return false;
    text.remove_prefix(match->size());
  }
  return true;
}

bool Empty(const Json& row, const char* name) {
  const auto* field = row.Find(name);
  return !field || field->IsNull();
}
}  // namespace

Receipt Validate(const Json& value) {
  const auto& choices = Member(value, "choices");
  Check(choices.IsArray() && choices.array.size() == 1, kInvalid);
  const auto& choice = choices.array.front();
  const auto& message = Member(choice, "message");
  const auto* calls = message.Find("tool_calls");
  Check(Text(choice, "finish_reason") == "stop" &&
            Text(message, "role") == "assistant" &&
            (Empty(message, "tool_calls") ||
             (calls->IsArray() && calls->array.empty())) &&
            Empty(message, "function_call"),
        kInvalid);
  Receipt receipt;
  receipt.id = Text(value, "id");
  const auto& usage = Member(value, "usage");
  receipt.prompt = Integer(usage, "prompt_tokens");
  receipt.completion = Integer(usage, "completion_tokens");
  Check(
      receipt.prompt && receipt.prompt <= INT32_MAX && receipt.completion &&
          receipt.completion <= 64 &&
          Integer(usage, "total_tokens") == receipt.prompt + receipt.completion,
      kInvalid);
  if (!Empty(message, "refusal")) {
    const auto text = Text(message, "refusal");
    Check(Empty(message, "content") && !Blank(text) &&
              !text.contains("<q4t_refusal>") &&
              !text.contains("</q4t_refusal>"),
          kInvalid);
    receipt.refusal = true;
  } else {
    Json body;
    Check(w::Parse(Text(message, "content"), &body).ok() &&
              w::HasKeys(body, {"ok"}) && Flag(body, "ok"),
          kInvalid);
  }
  return receipt;
}

Activation::Activation(const gateway::Plan& plan)
    : plan_(plan),
      admission_(plan.state, plan.service, plan.root.Get()),
      boot_(SystemId("boot_id")) {}

server::GatewayClientPolicy Activation::Bootstrap(const std::string& raw) const {
  server::GatewayClientPolicy policy;
  Check(server::ParseGatewayClientPolicy(raw, &policy).ok(), kInvalid);
  const auto& token = policy.gateway_token;
  auto canonical = plan_.backend;
  for (auto& [name, field] : canonical.object)
    if (name == "gateway_token") field = String(token);
  Check(AccessHash(token) && token != std::string(64, '0') &&
            Digest(token) != last_token_ && policy.version >= 3 &&
            !policy.revision && raw == Canonical(canonical) + '\n',
        kInvalid);
  return policy;
}

void Activation::Begin(uint64_t generation, ProcessIdentity owner,
                       const std::string& raw, const std::string& capacity,
                       uint64_t not_before,
                       managed_limits::Migration migration) {
  Check(phase_ == Phase::kIdle && generation > generation_ &&
            generation <= INT64_MAX && not_before <= INT64_MAX &&
            owner != owner_ &&
            (capacity == plan_.primary_sha || capacity == plan_.light_sha),
        kWait);
  const auto policy = Bootstrap(raw);
  const auto& token = policy.gateway_token;
  auto request = Post(Client(policy), token);
  Settings settings;
  settings.id = plan_.service;
  auto process = PinAdmin(settings, owner, generation);
  const auto& cfg = plan_.entry.config;
  auto binding = Object({{"port", Unsigned(cfg.backend)},
                         {"operations_port", Unsigned(cfg.operations)},
                         {"gateway_token", String(token)},
                         {"binary_sha256", String(plan_.engine)},
                         {"protocol_sha256", String(plan_.protocol)},
                         {"client_policy_sha256", String(Digest(raw))},
                         {"capacity_sha256", String(capacity)}});
  const char* reason = nullptr;
  gateway::Probe(plan_, owner, binding, reason);
  OwnedFd peer(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(cfg.backend);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  Check(peer.Get() >= 0 &&
            (!connect(peer.Get(), reinterpret_cast<sockaddr*>(&addr),
                      sizeof(addr)) ||
             errno == EINPROGRESS),
        kWait);
  // Nothing was submitted above. From now on even an ambiguous partial
  // write consumes this attempt. Detach does not erase the high water mark.
  migration_ = std::move(migration);
  bootstrap_ = raw;
  request_ = std::move(request);
  binding_ = std::move(binding);
  last_token_ = Digest(token);
  generation_ = generation;
  gate_ = not_before;
  owner_ = owner;
  process_ = std::move(process);
  peer_ = std::move(peer);
  deadline_ = Now() + 30 * kSecond;
  phase_ = Phase::kCheck;
}

bool Activation::Live() const {
  bool dead = true;
  return process_.Get() >= 0 && ProcessExited(process_.Get(), &dead).ok() &&
         !dead;
}

void Activation::Exchange() {
  const bool writing = sent_ < request_.size();
  pollfd p{peer_.Get(), short(writing ? POLLOUT : POLLIN), 0};
  const int n = poll(&p, 1, 0);
  if (n < 0 && errno == EINTR) return;
  Check(n >= 0 && !(p.revents & (POLLNVAL | POLLERR)), kInvalid);
  if (!n) return;
  if (writing) {
    Check((p.revents & POLLOUT) &&
              gateway::OwnsListener(owner_.pid, "127.0.0.1",
                                    plan_.entry.config.backend) &&
              Live() && Now() < deadline_,
          kWait);
    const auto size = send(peer_.Get(), request_.data() + sent_,
                           request_.size() - sent_, MSG_NOSIGNAL);
    if (size < 0 && (errno == EAGAIN || errno == EINTR)) return;
    Check(size > 0, kInvalid);
    sent_ += size_t(size);
    return;
  }
  std::array<char, 16384> data;
  const auto size = recv(peer_.Get(), data.data(), data.size(), 0);
  if (size < 0 && (errno == EAGAIN || errno == EINTR)) return;
  Check(size >= 0, kInvalid);
  if (size) {
    response_.Append(std::string_view(data.data(), size), 262144);
    return;
  }
  auto result = Validate(response_.Parse(true));
  Check(Now() < deadline_ && Live(), kWait);
  peer_.Reset();
  response_ = {};
  request_.clear();
  check_ = std::move(result);
  phase_ = Phase::kAttach;
}

void Activation::Step(bool allow_worker) noexcept {
  if (phase_ == Phase::kIdle || phase_ == Phase::kLeaving ||
      phase_ == Phase::kFailed)
    return;
  const auto now = Now();
  if (!Live() && phase_ != Phase::kDrain) {
    peer_.Reset();
    phase_ = Phase::kFailed;
    return;
  }
  if (phase_ == Phase::kCheck) {
    try {
      Check(now < deadline_, kInvalid);
      Exchange();
    } catch (...) {
      peer_.Reset();
      phase_ = Phase::kFailed;
    }
    return;
  }
  if (phase_ == Phase::kAttach) {
    if (now < retry_) return;
    try {
      admission_.Attach(generation_, owner_, bootstrap_, gate_, now,
                        migration_);
      phase_ = Phase::kRestore;
    } catch (...) {
      // Losing a policy channel does not trigger a new Chat or model.
      retry_ = now + kSecond;
      return;
    }
  }
  admission_.Step(now, allow_worker);
}

bool Activation::Checked() const { return !check_.id.empty(); }

Receipt Activation::CheckResult() const {
  Check(Checked(), kWait);
  return check_;
}

bool Activation::Failed() const { return phase_ == Phase::kFailed; }

bool Activation::Ready() const {
  return phase_ == Phase::kRestore && Live() && admission_.Ready();
}

Json Activation::PrivateProof() const {
  Check(Ready(), kWait);
  const auto receipt = admission_.Receipt();
  Check((!receipt.empty() && AccessHash(receipt)) ||
            (receipt.empty() && Now() >= gate_),
        kWait);
  auto owner = Object({{"pid", Unsigned(owner_.pid)},
                       {"start_ticks", Unsigned(owner_.start_ticks)},
                       {"boot_id", String(boot_)}});
  return Object({{"model_generation", Unsigned(generation_)},
                 {"model_owner", owner},
                 {"binding", binding_},
                 {"receipt_sha256", String(receipt)}});
}

bool Activation::Freeze() {
  if (!Ready() || !admission_.Freeze()) return false;
  phase_ = Phase::kDrain;
  return true;
}

bool Activation::Sealed() const {
  return phase_ == Phase::kDrain && admission_.Sealed();
}

bool Activation::Detach() {
  phase_ = Phase::kLeaving;
  peer_.Reset();
  process_.Reset();
  bootstrap_.clear();
  request_.clear();
  sent_ = retry_ = 0;
  response_ = {};
  check_ = {};
  binding_ = {};
  migration_ = {};
  if (!admission_.Detach()) return false;
  phase_ = Phase::kIdle;
  return true;
}
}  // namespace q4t::service::native::generation
