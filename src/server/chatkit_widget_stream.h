#pragma once

#include "q4t/io/json.h"

namespace q4t::server::chatkit_detail {
bool ValidWidget(const io::Json& root, bool require_unique_ids);
// Serialize the JSON widget supplied by the action template for a browser.
io::Json BrowserWidget(io::Json widget);
// Targets a unique descendant in the current widget.
bool ReplaceWidgetComponent(io::Json* root, const std::string& target,
                            const io::Json& replacement);
// Each update applies to the widget produced by the preceding snapshot.
io::Json WidgetUpdates(const io::Json& before, const io::Json& after);
}  // namespace q4t::server::chatkit_detail
