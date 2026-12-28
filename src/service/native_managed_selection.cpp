#include "native_managed_selection.h"

#include <sys/stat.h>

#include "native_deployment.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Canonical;
constexpr auto kChanged = "published managed selection changed";

PublishedBinding Capture(const deployment::View& view, const Inputs& inputs,
                         const RootPin& root, const std::string& payload) {
  const auto& plan = inputs.Plan();
  inputs.Verify();
  struct stat run {};
  const auto report = view.Verify();
  Check(!fstat(plan.run.Get(), &run) &&
            profiles::Sha(report, "engine_sha256") == root.engine,
        kChanged);
  auto identity = w::Object({{"publication", report},
                             {"package", w::String(root.package)},
                             {"manifest", w::String(root.manifest)},
                             {"payload", w::String(payload)},
                             {"engine", w::String(plan.engine)}});
  return {Digest(Canonical(identity)), inputs.GatewayDigest(), run.st_dev,
          run.st_ino};
}
}  // namespace

PublishedInputs PublishedInputs::Prepare(const Source& source,
                                         ProcessIdentity self,
                                         uint64_t gateway_generation,
                                         std::optional<PublishedBinding> reopen,
                                         std::optional<RootPin> root) {
  auto pin = root.value_or(RootPin{source.package, source.manifest, {}});
  deployment::View view(source.state, source.state_fd, source.service,
                        pin.package, pin.manifest,
                        deployment::Mode::kPublished);
  auto inputs =
      Inputs::Prepare(source, self, gateway_generation,
                      reopen ? std::optional(reopen->gateway) : std::nullopt);
  if (!root) pin.engine = inputs.Plan().engine;
  const auto payload =
      Digest(Canonical(w::Object({{"package", w::String(source.package)},
                                  {"manifest", w::String(source.manifest)}})));
  auto binding = Capture(view, inputs, pin, payload);
  Check(!reopen || binding == *reopen, kChanged);
  return PublishedInputs(std::move(inputs), std::move(binding), std::move(pin),
                         payload);
}

void PublishedInputs::VerifySelection(const Json& policy) const {
  Check(!unavailable_ && !pending_, kChanged);
  const auto& plan = Plan();
  deployment::View view(plan.state, plan.root.Get(), plan.service,
                        root_.package, root_.manifest,
                        deployment::Mode::kPublished);
  profiles::SelectionLease lease(
      {plan.state, plan.service, Profiles(), plan.root.Get()});
  Check(Canonical(lease.Current()) == Canonical(policy) &&
            Capture(view, inputs_, root_, payload_) == binding_,
        kChanged);
}

bool PublishedInputs::WithLaunch(uint64_t generation, Json policy,
                                 const Preflight& preflight,
                                 const managed_limits::Migration& migration,
                                 const Visitor& visit) {
  Check(!unavailable_ && visit && preflight, kChanged);
  const auto decision = preflight();
  if (!decision.ready) return false;
  const auto& plan = Plan();
  deployment::View view(plan.state, plan.root.Get(), plan.service,
                        root_.package, root_.manifest,
                        deployment::Mode::kPublished);
  Check(Capture(view, inputs_, root_, payload_) == binding_, kChanged);
  profiles::SelectionLease lease(
      {plan.state, plan.service, Profiles(), plan.root.Get()});
  const auto capacity = lease.Capacity(policy, generation, decision);
  const auto selection = Digest(Canonical(policy));
  // Once we might have published a file or a child identity, any exception
  // leaves the controller unable to retry an ambiguous operation.
  unavailable_ = true;
  if (!pending_) {
    pending_ = inputs_.Model(generation, capacity, migration);
    selection_ = selection;
  } else {
    // Memory admission may have deferred this exact request. Do not reuse
    // its old placement authorization or create a second grant.
    inputs_.VerifyPlacement(capacity);
  }
  const auto& request = *pending_;
  Check(selection_ == selection && request.generation == generation &&
            request.capacity == capacity &&
            Canonical(request.migration.aligned) ==
                Canonical(migration.aligned) &&
            Canonical(request.migration.legacy) == Canonical(migration.legacy),
        kChanged);
  auto verify = [&] {
    const auto current = preflight();
    if (!current.ready) return false;
    Check(Capture(view, inputs_, root_, payload_) == binding_ &&
              lease.Capacity(policy, generation, current) == capacity,
          kChanged);
    // Session checks again at the spawn barrier, before releasing the child.
    inputs_.VerifyPlacement(capacity);
    return true;
  };
  Check(Capture(view, inputs_, root_, payload_) == binding_ &&
            Digest(Canonical(lease.Current())) == selection,
        kChanged);
  const bool consumed = visit(request, verify);
  if (consumed) pending_.reset();
  unavailable_ = false;
  return consumed;
}

bool PublishedInputs::Start(Session& session, Json policy,
                            const Preflight& preflight,
                            const managed_limits::Migration& migration,
                            const Session::Guard& fresh) {
  Check(session.Uses(Plan()) && session.Granted() && preflight, kChanged);
  return WithLaunch(
      session.Generation(), std::move(policy), preflight, migration,
      [&](const Launch& request, const Session::Guard& verify) {
        return session.Start(request,
                             [&] { return verify() && (!fresh || fresh()); });
      });
}
}  // namespace q4t::service::native::managed
