#include "native_managed_selection.h"

#include <sys/stat.h>

#include "native_deployment.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Canonical;
constexpr auto kChanged = "published managed selection changed";

PublishedBinding Capture(const deployment::View& view, const Inputs& inputs,
                         const std::string& package,
                         const std::string& manifest) {
  const auto& plan = inputs.Plan();
  inputs.Verify();
  struct stat run {};
  const auto report = view.Verify();
  Check(!fstat(plan.run.Get(), &run) &&
            profiles::Sha(report, "engine_sha256") == plan.engine,
        kChanged);
  auto identity = w::Object({{"publication", report},
                             {"package", w::String(package)},
                             {"manifest", w::String(manifest)}});
  return {Digest(Canonical(identity)), inputs.GatewayDigest(), run.st_dev,
          run.st_ino};
}
}  // namespace

PublishedInputs PublishedInputs::Prepare(
    const Source& source, ProcessIdentity self, uint64_t gateway_generation,
    std::optional<PublishedBinding> reopen) {
  deployment::View view(source.state, source.state_fd, source.service,
                        source.package, source.manifest,
                        deployment::Mode::kPublished);
  auto inputs =
      Inputs::Prepare(source, self, gateway_generation,
                      reopen ? std::optional(reopen->gateway) : std::nullopt);
  auto binding = Capture(view, inputs, source.package, source.manifest);
  Check(!reopen || binding == *reopen, kChanged);
  return PublishedInputs(std::move(inputs), std::move(binding), source.package,
                         source.manifest);
}

void PublishedInputs::VerifySelection(const Json& policy) const {
  Check(!unavailable_ && !pending_, kChanged);
  const auto& plan = Plan();
  deployment::View view(plan.state, plan.root.Get(), plan.service, package_,
                        manifest_, deployment::Mode::kPublished);
  profiles::SelectionLease lease(
      {plan.state, plan.service, Profiles(), plan.root.Get()});
  Check(Canonical(lease.Current()) == Canonical(policy) &&
            Capture(view, inputs_, package_, manifest_) == binding_,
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
  deployment::View view(plan.state, plan.root.Get(), plan.service, package_,
                        manifest_, deployment::Mode::kPublished);
  Check(Capture(view, inputs_, package_, manifest_) == binding_, kChanged);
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
  }
  const auto& request = *pending_;
  Check(selection_ == selection && request.generation == generation &&
            request.capacity == capacity &&
            Canonical(request.migration.aligned) ==
                Canonical(migration.aligned) &&
            Canonical(request.migration.legacy) == Canonical(migration.legacy),
        kChanged);
  auto verify = [&] {
    // Validate the publication before taking the last live sample. Hashing
    // the selected files may outlast a device or memory observation.
    Check(Capture(view, inputs_, package_, manifest_) == binding_, kChanged);
    const auto current = preflight();
    if (!current.ready) return false;
    Check(lease.Capacity(policy, generation, current) == capacity, kChanged);
    return true;
  };
  Check(Capture(view, inputs_, package_, manifest_) == binding_ &&
            Digest(Canonical(lease.Current())) == selection,
        kChanged);
  const bool consumed = visit(request, verify);
  if (consumed) pending_.reset();
  unavailable_ = false;
  return consumed;
}

bool PublishedInputs::Start(Session& session, Json policy,
                            const Preflight& preflight,
                            const managed_limits::Migration& migration) {
  Check(session.Uses(Plan()) && session.Granted() && preflight, kChanged);
  return WithLaunch(session.Generation(), std::move(policy), preflight,
                    migration,
                    [&](const Launch& request, const Session::Guard& verify) {
                      return session.Start(request, verify);
                    });
}
}  // namespace q4t::service::native::managed
