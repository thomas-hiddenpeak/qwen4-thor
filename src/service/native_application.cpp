// Configuration only. The object worker retains exclusive responsibility
// for opening the private directory and isolating storage failures.
#include "native_state.h"

#include <filesystem>
#include <exception>

namespace q4t::service::native {
namespace {
struct Field {
  const char* key;
  const char* option;
};
constexpr Field kLimits[] = {
    {"max_object_mib", "--object-max-object-mib"},
    {"max_client_mib", "--object-max-client-mib"},
    {"max_total_mib", "--object-max-total-mib"},
    {"max_client_objects", "--object-max-client-objects"},
    {"max_total_objects", "--object-max-total-objects"},
    {"io_timeout_ms", "--object-io-timeout-ms"},
};
constexpr auto kProfile = "q4t-objects-v1";

bool Flag(const Json& obj, const char* name) {
  const auto* value = obj.Find(name);
  Check(value && value->IsBool(), "invalid application state flag");
  return value->boolean;
}
}  // namespace

Json NormalizeApplication(const Json& input, const std::string& state) {
  const bool recordings = input.Has("live_recordings");
  Check(input.IsObject() && input.object.size() == 8u + recordings &&
            Text(input, "profile") == kProfile && input.Has("directory") &&
            input.Find("directory")->IsString(),
        "invalid application state profile");
  std::string path = input.GetString("directory");
  if (path.empty()) path = state + "/application-objects";
  const std::filesystem::path directory(path);
  Check(directory.is_absolute() && directory.has_relative_path() &&
            path.size() <= 4096 && path.find('\0') == path.npos,
        "invalid application data path");
  for (const auto& part : directory)
    Check(part != "." && part != "..", "invalid application data component");

  const auto object = Integer(input, "max_object_mib");
  const auto client = Integer(input, "max_client_mib");
  const auto total = Integer(input, "max_total_mib");
  const auto per_client = Integer(input, "max_client_objects");
  const auto count = Integer(input, "max_total_objects");
  const auto timeout = Integer(input, "io_timeout_ms");
  Check(1 <= object && object <= 32 && object <= client && client <= total &&
            total <= 1048576 && 1 <= per_client && per_client <= count &&
            count <= 100000 && 1 <= timeout && timeout <= 30000,
        "invalid application state limits");
  auto result = w::Object({
      {"profile", w::String(kProfile)},
      {"directory", w::String(path)},
      {"live_recordings",
       w::Boolean(recordings && Flag(input, "live_recordings"))},
  });
  for (const auto& field : kLimits)
    result.object.emplace_back(field.key,
                               w::Unsigned(Integer(input, field.key)));
  return result;
}

void AppendApplication(const Json& profile, std::vector<std::string>* args) {
  if (profile.IsNull()) return;
  args->insert(args->end(), {"--object-store-dir", Text(profile, "directory")});
  if (Flag(profile, "live_recordings")) args->push_back("--live-recordings");
  for (const auto& field : kLimits) {
    args->emplace_back(field.option);
    args->push_back(std::to_string(Integer(profile, field.key)));
  }
}

Json DescribeApplication(const Json& profile) {
  auto description = w::Object({
      {"profile", w::String(kProfile)},
      {"live_recordings", w::Boolean(Flag(profile, "live_recordings"))},
      {"directory_source", w::String("explicit")},
      {"directory_redacted", w::Boolean(true)},
      {"isolated_io", w::Boolean(true)},
      {"core_readiness_dependency", w::Boolean(false)},
  });
  for (const auto& field : kLimits)
    description.object.emplace_back(field.key,
                                    w::Unsigned(Integer(profile, field.key)));
  return description;
}

bool MatchesApplication(const Json& expected, const Json& config) {
  const auto* app = config.Find("application_state");
  if (!app || !app->IsObject() || app->Has("directory")) return false;
  try {
    // Compare the engine's effective settings, never its I/O availability.
    for (const auto& field : kLimits)
      if (Integer(*app, field.key) != Integer(expected, field.key))
        return false;
    return Text(*app, "profile") == kProfile &&
           Text(*app, "directory_source") == "explicit" &&
           Flag(*app, "directory_redacted") && Flag(*app, "isolated_io") &&
           !Flag(*app, "core_readiness_dependency") &&
           Flag(*app, "live_recordings") == Flag(expected, "live_recordings");
  } catch (const std::exception&) {
    return false;
  }
}
}  // namespace q4t::service::native
