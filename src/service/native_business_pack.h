// Offline issuer only. Never linked into the programs it qualifies.
#pragma once

#include <array>
#include <filesystem>

#include "native_image_pack.h"
#include "native_registration.h"

namespace q4t::service::native::registration {
namespace evidence {
using Path = std::filesystem::path;
using Processes = std::array<uint64_t, 4>;
// Only the private qualification record contains the observed path and
// inventory. Neither is an authority for starting the installed service.
ModelProof CheckQualificationModel(const Json& model);
void CheckModelArguments(const Json& args, const Json& model);
Json Environment(const Json& receipt, const Path& directory,
                 const Processes& processes);
void Admission(const Json& row, const Json& profile, const Json& observed,
               const Json& prior, uint64_t expected);
Json Effective(const Json& cfg, const Json& capacity, bool primary);
void Quota(const Json& quota, const Json& config);

inline constexpr std::array kRoles{"primary", "fallback"};
inline constexpr std::array kProfiles{"primary", "light"};
struct Qualification {
  Json registry;
  std::array<std::string, 2> records;
};
Qualification Qualify(const Json& review, const Json& capacity,
                      const Json& images, const Json& previous,
                      const Path& base, const Path& live, const Path& app,
                      size_t role, const ModelProof* portable);
void CheckGroup(const Json& group, const Path& path);
}  // namespace evidence

void PrintServiceUsage(const ImageKit& kit);
int RunServiceTool(int argc, char** argv, const ImageKit& kit);
}  // namespace q4t::service::native::registration
