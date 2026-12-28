// Offline device approvals are installed by the administrator. No package,
// operator argument, process environment or recovery ledger can issue one.
#pragma once

#include "native_registration.h"

namespace q4t::service::native::registration {
// Device administrators pin a measured deployment separately from program
// approval. No path or stat fingerprint enters the portable package.
Json ModelBinding(const std::string& state, const std::string& model,
                  const Json& models);
Json ParseModelBinding(const std::string& bytes, const std::string& state,
                       const Json& content);
std::string BoundModel(const std::string& state, const Json& content);
Json VerifyModelBinding(const std::string& state, const std::string& model,
                        const Json& content);
void CheckLaunchBinding(const Json& verified, const Json& inventory,
                        const Json& models);

struct ApprovedPair {
  Json direction;
  std::string release;
  std::string alternate;
  std::string record_sha256;
};

// The input is an already verified native service manifest. Both copies of
// the external record must agree. An older root is a STOPPED-only bridge.
ApprovedPair ReadApproval(const std::string& manifest,
                          std::string_view previous = {});
// Called before staging and before any replay. True requires a second
// check against the actual staged or retained snapshot.
bool CheckPublication(const Request& req, const Bundle& source,
                      const Bundle& target);
void CheckApprovedRoot(const Json& snapshot, const std::string& manifest,
                       std::string_view expected_record = {});
void CheckUpgrade(const Request& req, const std::string& previous);
void CheckBridgePolicies(const Bundle& a, const Bundle& b);
void CheckRetiredTransfer(const Bundle& from, const Bundle& to);
void CheckApprovedPair(const Bundle& a, const Bundle& b, const Json& receipt,
                       const Json& payloads, const std::string& permit,
                       const std::string& qualification);
}  // namespace q4t::service::native::registration
