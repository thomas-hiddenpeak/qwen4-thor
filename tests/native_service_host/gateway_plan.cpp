// Offline comparison only. This executable cannot bind or spawn a gateway.
#include <unistd.h>

#include <iostream>

#include "native_gateway_role.h"

int main(int argc, char** argv) {
  using namespace q4t::service;
  using namespace q4t::service::native;
  if (argc != 4) return 2;
  try {
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok(), "process identity");
    const auto plan =
        gateway::ReadPlan(argv[1], argv[2], argv[3], self.identity, 1);
    Json child;
    Check(w::Parse(plan.input, &child).ok(), "private input");
    const auto& cfg = plan.entry.config;
    Check(cfg.access_deferred && cfg.parent == self.identity &&
              plan.root.Get() >= 0 && plan.executable.Get() >= 0,
          "unexpected plan");
    // The driver compares private policy projections in memory. No key
    // material, individual key digest or path enters the device receipt.
    std::cout << Encode(w::Object(
                     {{"clients", w::Unsigned(cfg.clients.size())},
                      {"tls", w::Boolean(cfg.tls)},
                      {"policy", w::String(Digest(profiles::Canonical(
                                     profiles::Member(child, "policy"))))},
                      {"access", w::String(AccessPolicyDigest(plan.bootstrap))},
                      {"backend", w::String(ClientPolicyDigest(plan.clients))},
                      {"primary", w::String(plan.primary_sha)},
                      {"light", w::String(plan.light_sha)}}))
              << '\n';
    return 0;
  } catch (...) {
    return 1;
  }
}
