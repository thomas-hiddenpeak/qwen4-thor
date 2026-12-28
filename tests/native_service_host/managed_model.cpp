// Host-only test adapter. No command, token or path leaves this process.
#include "native_managed_model.h"

#include <iostream>

#include "managed_fingerprint.h"

int main(int argc, char** argv) {
  if (argc != 6) return 2;
  try {
    const auto plans =
        ManagedProfiles::Read(argv[1], argv[2], argv[3], argv[4]);
    std::string token;
    if (!std::getline(std::cin, token) || token.size() != 64) return 2;
    auto wrong = token;
    wrong[0] = wrong[0] == 'a' ? 'b' : 'a';
    for (const auto* plan : {&plans.primary, &plans.light}) {
      for (bool wrong_policy : {false, true}) {
        try {
          plan->Arguments(wrong_policy ? argv[4] : "relative", argv[5],
                          wrong_policy ? wrong : token);
          return 3;
        } catch (const std::runtime_error&) {
        }
      }
      std::cout << Fingerprint(plan->Arguments(argv[4], argv[5], token))
                << '\n';
    }
    return 0;
  } catch (...) {
    return 1;
  }
}
