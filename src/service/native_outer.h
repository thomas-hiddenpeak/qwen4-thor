// Outer recovery records the cost of another Guardian. An allowed decision
// never certifies tree cleanup or grants a model start or device access.
#pragma once

#include "native_selection.h"

namespace q4t::service::native::deployment {
class View;
}
namespace q4t::service::native::outer {
Json Initial(const std::string& service, const profiles::Stamp& stamp);
void Validate(const Json& value, const std::string& service);
Json Change(Json value, const std::string& operation, const Json& args,
            const profiles::Stamp& stamp);
void CheckTransition(const Json& previous, const Json& next);

// Existing, fully initialized managed state only. The outer writer takes
// the original locks and reads core facts itself. Never accept an external
// core snapshot or replay an old dispatch receipt.
Json Inspect(const std::string& path, const std::string& service,
             int pinned_root = -1);
// Absence requires an original direct installation with no outer history.
bool Installed(int pinned_root);
// The idle operator must hold the original instance and publication.
void StopOffline(const std::string& path, const std::string& service,
                 int pinned_root, int instance, const deployment::View& view,
                 bool installed);
Json Commit(const std::string& path, const std::string& service,
            int pinned_root, uint64_t expected_revision,
            const std::string& transaction, const std::string& operation,
            Json args, const profiles::Stamp& stamp);
}  // namespace q4t::service::native::outer
