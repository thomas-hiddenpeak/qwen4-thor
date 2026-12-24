#include "native_gateway_role.h"

#include <unistd.h>

#include <algorithm>
#include <set>

#include "native_usage.h"

namespace q4t::service::native::gateway {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "gateway admission unavailable";

std::string Identity(const Json& state) {
  return Digest(
      Canonical(Object({{"generation", Member(state, "model_generation")},
                        {"owner", Member(state, "model_owner")},
                        {"binding", Member(state, "binding")}})));
}

bool Live(int fd) {
  bool dead = true;
  return fd >= 0 && ProcessExited(fd, &dead).ok() && !dead;
}
}  // namespace

Authority::Authority(const Plan& plan, ProcessIdentity parent,
                     ProcessIdentity self, uint64_t generation, int channel)
    : plan_(plan),
      parent_(parent),
      self_(self),
      gateway_(generation),
      channel_(channel),
      boot_(SystemId("boot_id")) {
  settings_.id = plan.service;
}

void Authority::Event(const std::string& name, const char* reason) {
  auto message = Object({{"version", Unsigned(1)},
                         {"service_id", String(plan_.service)},
                         {"generation", Unsigned(gateway_)},
                         {"sequence", Unsigned(++sequence_)},
                         {"event", String(name)}});
  if (name == "bound")
    message.object.emplace_back("model_generation", Unsigned(model_));
  if (reason)
    message.object.emplace_back(
        "binding_failure", Object({{"model_generation", Unsigned(observed_)},
                                   {"reason", String(reason)}}));
  Send(channel_, message);
}

Json Authority::Snapshot() const {
  auto fd = OpenPrivateAdmin(
      "q4t-" + std::to_string(geteuid()) + "-" + plan_.service, parent_);
  Send(fd.Get(), Object({{"version", Unsigned(1)},
                         {"service_id", String(plan_.service)},
                         {"op", String("binding")}}));
  const auto reply = Receive(fd.Get(), 250);
  Check(getppid() == parent_.pid && Integer(reply, "version") == 1 &&
            Text(reply, "service_id") == plan_.service &&
            Integer(reply, "guardian_pid") == uint64_t(parent_.pid) &&
            Integer(reply, "guardian_start_ticks") == parent_.start_ticks &&
            Integer(reply, "gateway_pid") == uint64_t(self_.pid) &&
            Integer(reply, "gateway_start_ticks") == self_.start_ticks &&
            Integer(reply, "gateway_generation") == gateway_ &&
            Flag(reply, "gateway_ready"),
        kBad);
  return reply;
}

bool Authority::Matches(const Json& state) const {
  return Live(process_.Get()) && !Flag(state, "stop_requested") &&
         Flag(state, "model_ready") && Flag(state, "model_admission_open") &&
         Integer(state, "model_generation") == model_ &&
         Integer(state, "model_pid") == uint64_t(owner_.pid) &&
         Integer(state, "model_start_ticks") == owner_.start_ticks &&
         Identity(state) == key_;
}

void Authority::Reset() {
  verified_ = false;
  admin_.Reset();
  process_.Reset();
  // A transient outage must not permit a different binding or slot order
  // under the same generation. Only a verified new generation can reset it.
}

void Authority::Verify(const Json& state, const char*& reason) {
  const auto& binding = Member(state, "binding");
  const auto& owner = Member(state, "model_owner");
  const auto& cfg = plan_.entry.config;
  const auto key = Identity(state);
  const auto pid = Integer(owner, "pid");
  const auto start = Integer(owner, "start_ticks");
  const auto token = Sha(binding, "gateway_token");
  const auto token_hash = Digest(token);
  Check(w::HasKeys(owner, {"pid", "start_ticks", "boot_id"}) &&
            Text(owner, "boot_id") == boot_ && pid >= 2 && pid <= INT32_MAX &&
            start && Integer(state, "model_pid") == pid &&
            Integer(state, "model_start_ticks") == start && observed_ &&
            observed_ >= model_ &&
            (observed_ == model_ ? key == key_ : token_hash != token_hash_) &&
            w::HasKeys(binding, {"port", "operations_port", "gateway_token",
                                 "binary_sha256", "protocol_sha256",
                                 "client_policy_sha256", "capacity_sha256"}) &&
            Integer(binding, "port") == uint64_t(cfg.backend) &&
            Integer(binding, "operations_port") == uint64_t(cfg.operations) &&
            Sha(binding, "binary_sha256") == plan_.engine &&
            Sha(binding, "protocol_sha256") == plan_.protocol &&
            token != std::string(64, '0'),
        kBad);
  const ProcessIdentity candidate{pid_t(pid), start};
  OwnedFd guard;
  Check(OpenProcess(candidate, &guard).ok() && Live(guard.Get()), kBad);
  reason = "gateway_client_policy_mismatch";
  auto policy = plan_.backend;
  for (auto& [name, value] : policy.object)
    if (name == "gateway_token") value = String(token);
  Check(
      Sha(binding, "client_policy_sha256") == Digest(Canonical(policy) + '\n'),
      kBad);
  reason = "gateway_identity_mismatch";
  Probe(plan_, candidate, binding, reason);
  reason = "gateway_generation_changed";
  const auto current = Snapshot();
  Check(Flag(current, "model_ready") && Flag(current, "model_admission_open") &&
            !Flag(current, "stop_requested") && Identity(current) == key &&
            Integer(current, "model_pid") == pid &&
            Integer(current, "model_start_ticks") == start && Live(guard.Get()),
        kBad);
  if (observed_ > model_) {
    clients_.clear();
    eligible_ = 0;
    revision_ = 0;
    content_.clear();
    conflict_ = false;
  }
  owner_ = candidate;
  key_ = key;
  token_hash_ = token_hash;
  bootstrap_hash_ = Sha(binding, "client_policy_sha256");
  model_ = observed_;
  process_ = std::move(guard);
}

bool Authority::ObserveClients() {
  // The model administrator is the slot authority. Durable proposals
  // cannot grant access to a new slot before it is actually installed.
  const auto now = Now();
  try {
    if (admin_.Get() < 0) {
      admin_ = OpenAdmin(settings_, owner_, model_);
      Send(admin_.Get(), Object({{"op", String("status")}}));
      deadline_ = now + 750'000'000;
    }
    Check(now < deadline_, kBad);
    Json reply;
    if (ReceiveAdmin(admin_.Get(), reply, 8192)) {
      admin_.Reset();
      Check(w::HasKeys(reply, {"ok", "error", "status"}) && Flag(reply, "ok") &&
                Member(reply, "error").IsString() &&
                Member(reply, "error").str.empty(),
            kBad);
      // Decode the whole observation before changing the installed prefix.
      // A malformed reply says nothing about the model's current slots.
      const auto& status = Member(reply, "status");
      Check(w::HasKeys(
                status,
                {"profile", "configured", "mutable", "publisher_alive",
                 "revision", "sha256", "content_sha256", "global_inflight",
                 "global_queued", "credential_values_redacted", "clients"}) &&
                Text(status, "profile") == "q4t-native-client-policy-v1" &&
                Flag(status, "credential_values_redacted"),
            kBad);
      const auto& ids = Member(status, "clients");
      const auto revision = Integer(status, "revision");
      const bool configured = Flag(status, "configured");
      const bool writable = Flag(status, "mutable");
      const bool publisher = Flag(status, "publisher_alive");
      const auto inflight = Integer(status, "global_inflight");
      const auto queued = Integer(status, "global_queued");
      Check(inflight && inflight <= INT32_MAX && queued <= INT32_MAX &&
                revision <= ingress::kAccessRevisionLimit && ids.IsArray() &&
                ids.array.size() <= 64 && configured == !ids.array.empty(),
            kBad);
      std::set<std::string> distinct;
      std::vector<std::string> names;
      for (const auto& id : ids.array) {
        Check(id.IsString() && server::ValidClientId(id.str) &&
                  distinct.insert(id.str).second,
              kBad);
        names.push_back(id.str);
      }
      if (!configured)
        Check(!writable && !revision && Member(status, "sha256").IsString() &&
                  Member(status, "sha256").str.empty() &&
                  Member(status, "content_sha256").IsString() &&
                  Member(status, "content_sha256").str.empty(),
              kBad);
      const auto hash = configured ? Sha(status, "content_sha256") : "";
      const auto raw = configured ? Sha(status, "sha256") : "";
      Check(inflight == Integer(plan_.primary, "max_inflight_requests") &&
                queued == Integer(plan_.primary, "max_queued_requests") &&
                (!plan_.clients.fair_queue || names.size() <= queued),
            kBad);
      // A dead publisher cannot vouch for any new slots.
      if (configured && writable && !publisher)
        return eligible_ && Live(process_.Get());
      conflict_ = true;
      eligible_ = 0;
      const auto& base = plan_.clients.clients;
      Check(
          configured && writable && revision >= revision_ &&
              (revision || (hash == ClientPolicyDigest(plan_.clients) &&
                            raw == bootstrap_hash_)) &&
              (content_.empty() || revision != revision_ || hash == content_) &&
              names.size() >= base.size() &&
              (revision || names.size() == base.size()) &&
              (clients_.empty() || revision > revision_ ||
               names.size() <= clients_.size()),
          kBad);
      for (size_t i = 0; i < base.size(); ++i)
        Check(names[i] == base[i].id, kBad);
      // Never forget or recycle an installed slot. A truncated or
      // contradictory extension only closes the affected suffix.
      while (eligible_ < clients_.size() && eligible_ < names.size() &&
             clients_[eligible_] == names[eligible_])
        ++eligible_;
      if (eligible_ != clients_.size())
        return eligible_ && Live(process_.Get());
      clients_ = std::move(names);
      eligible_ = clients_.size();
      revision_ = revision;
      content_ = hash;
      conflict_ = false;
    }
  } catch (...) {
    admin_.Reset();
  }
  return eligible_ && Live(process_.Get());
}

void Authority::Step(bool open) {
  const char* reason = "gateway_control_unavailable";
  observed_ = 0;
  bool announce = false;
  try {
    Check(open, kBad);
    const auto state = Snapshot();
    observed_ = Integer(state, "model_generation");
    reason = "gateway_stopping";
    Check(!Flag(state, "stop_requested"), kBad);
    reason = "gateway_model_not_ready";
    Check(Flag(state, "model_ready") && Flag(state, "model_admission_open"),
          kBad);
    if (!Matches(state)) {
      Reset();
      reason = "gateway_verifying";
      const auto now = Now();
      Check(now >= retry_, kBad);
      retry_ = now + 1'000'000'000;
      reason = "gateway_identity_mismatch";
      Verify(state, reason);
    }
    reason = "gateway_client_policy_unavailable";
    verified_ = ObserveClients();
    if (conflict_) reason = "gateway_client_policy_mismatch";
    announce = verified_ && Integer(state, "gateway_bound_model") != model_;
  } catch (...) {
    Reset();
  }
  if (!verified_)
    Event("unbound", reason);
  else if (announce)
    Event("bound");
}

ingress::Decision Authority::Request(const std::string& client, bool control) {
  try {
    const auto state = Snapshot();
    if (Flag(state, "stop_requested")) return {0, {}, "service_stopping"};
    const auto phase = Text(state, "state");
    if (phase == "QUARANTINED") return {0, {}, "service_quarantined"};
    if (Integer(state, "quota_wait_ms")) return {0, {}, "service_quota_wait"};
    if (!Flag(state, "business_ready")) return {0, {}, "service_recovering"};
    if (!verified_ || (phase != "READY" && phase != "READY_DEGRADED") ||
        !Matches(state) || Integer(state, "gateway_bound_model") != model_ ||
        std::find(clients_.begin(), clients_.begin() + eligible_, client) ==
            clients_.begin() + eligible_)
      return {};
    const auto& cfg = plan_.entry.config;
    const auto port = control ? cfg.operations : cfg.backend;
    if (!OwnsListener(owner_.pid, "127.0.0.1", port) || !Live(process_.Get()))
      return {};
    return {port, Text(Member(state, "binding"), "gateway_token"), {}, model_};
  } catch (...) {
    return {};
  }
}
}  // namespace q4t::service::native::gateway
