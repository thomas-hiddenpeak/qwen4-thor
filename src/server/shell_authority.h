// Private live-request bindings. Only public declarations reach the model.
#pragma once

#include "q4t/server/shell_network.h"
#include "q4t/server/state_cipher.h"

namespace q4t::server {
ObjectReply CaptureShellAuthority(io::Json& request,
                                  const ShellNetworkPolicy* deployment,
                                  const StateAccess& access,
                                  io::Json* authority);
io::Json ShellExecutionEnvironment(const io::Json& declaration,
                                   const io::Json& authority);
const io::Json* ShellToolCredentials(const io::Json& declaration,
                                     const io::Json& authority);
inline StateCipherBinding ShellAuthorityBinding(const std::string& response) {
  return {"q4t-responses", response, "hosted-shell-credentials", response};
}
}  // namespace q4t::server
