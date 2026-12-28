// Read-only host regression. Use the original rev798 approval on the device
// and a separately qualified v1 record in a private mount namespace.
#include "native_approval.h"

#include <iostream>
#include <stdexcept>
#include <string_view>

namespace {
using namespace q4t::service::native::registration;

void Reject(auto check) {
  try {
    check();
  } catch (const std::runtime_error&) {
    return;
  }
  throw std::runtime_error("retirement accepted a different identity");
}

void Run(bool device) {
  const auto primary = ReadApproval(kRev798Primary);
  const auto peer = ReadApproval(kRev798Fallback);
  if (primary.release != peer.alternate || primary.alternate != peer.release ||
      primary.record_sha256 != peer.record_sha256 ||
      (primary.record_sha256 == kRev798Approval) != device) {
    throw std::runtime_error("wrong test approval");
  }
  const auto actual =
      Object({{"manifest_sha256", String(kRev798Primary)},
              {"service_release_sha256", String(primary.release)}});
  CheckApprovedRoot(actual, kRev798Primary);
  auto retire = [&] {
    CheckApprovedRoot(actual, kRev798Primary, kRev798Approval);
  };
  if (device)
    retire();
  else
    Reject(retire);
  auto wrong = actual;
  Set(wrong, "service_release_sha256", String(peer.release));
  Reject(
      [&] { CheckApprovedRoot(wrong, kRev798Primary, primary.record_sha256); });
  Reject(
      [&] { CheckApprovedRoot(actual, kRev798Fallback, peer.record_sha256); });
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  const std::string_view mode = argv[1];
  if (mode != "device" && mode != "alternate") return 2;
  try {
    Run(mode == "device");
    std::cout << "PASS old approval and release binding " << mode << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
