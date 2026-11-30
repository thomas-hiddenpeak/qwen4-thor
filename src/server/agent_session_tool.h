#pragma once

#include <cstdint>

#include "q4t/server/responses_state.h"

namespace q4t::server::agent_detail {
// Zero denotes a session without hosted skills. Other values select a model
// function name distinct from the client's functions in these session settings.
uint16_t SkillReaderVariant(const io::Json& session);
std::string SkillReaderName(uint16_t variant);
io::Json SkillReaderTool(const io::Json& session, uint16_t variant);
bool IsManagedSessionToolItem(const io::Json& item);
ObjectReply ReadSkillFile(ObjectStore& objects, const StateAccess& access,
                          const std::string& session, const io::Json& args);
}  // namespace q4t::server::agent_detail
