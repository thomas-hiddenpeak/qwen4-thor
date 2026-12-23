#pragma once

namespace q4t::service {
// Connected private SOCK_SEQPACKET channel from the authenticated owner.
int RunOutboundSip(int owner);
}  // namespace q4t::service
