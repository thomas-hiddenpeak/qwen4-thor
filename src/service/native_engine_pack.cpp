// Pre-qualification stage. The manifest is the existing Live selection,
// bound to one engine. It grants no release, model or deployment authority.
#include "native_image_pack.h"
#include "native_registration.h"

namespace q4t::service::native::registration {
namespace {
constexpr Program kImages[] = {
#include "q4t.inc"
#include "q4t_live_sip.inc"
#include "q4t_sip_media.inc"
#include "q4t_live_webrtc.inc"
};
static_assert(std::size(kImages) == 4);
static_assert(std::string_view(kImages[0].name) == "q4t" &&
              std::string_view(kImages[1].name) == "q4t-live-sip" &&
              std::string_view(kImages[2].name) == "q4t-sip-media" &&
              std::string_view(kImages[3].name) == "q4t-live-webrtc");

std::string Manifest() {
  auto files = Object({});
  for (const auto& [name, digest] : std::span(kImages).subspan(1))
    files.object.emplace_back(name, String(digest));
  return Canonical(Object({{"profile", String("q4t-live-workers-v1")},
                           {"engine_sha256", String(kImages[0].digest)},
                           {"files", files}})) +
         "\n";
}
}  // namespace
}  // namespace q4t::service::native::registration

int main(int argc, char** argv) {
  using namespace q4t::service::native::registration;
  return RunImageTool(argc, argv,
                      {"q4t-engine-pack", "engine", kImages, Manifest()});
}
