// The dispatcher and Guardian are different executables. The latter owns
// the controller state machine, including the automatic recovery budget.
#pragma once

#include <algorithm>
#include <array>
#include <string>

#include "native_selection.h"

namespace q4t::service::native::package {
using profiles::Canonical;
using profiles::Member;
using profiles::Sha;
using w::Boolean;
using w::Object;
using w::String;
inline constexpr auto kInvalid = "invalid managed program binding";
inline constexpr std::array kControl{"q4t",
                                     "q4t-guardian",
                                     "q4t-ingress",
                                     "q4t-cuda-probe",
                                     "q4t-device-control",
                                     "q4t-resource-control",
                                     "q4t-resource-enter"};
inline constexpr std::array kLive{"q4t-live-sip", "q4t-sip-media",
                                  "q4t-live-webrtc"};

inline std::string Pin(const Json& manifest) {
  return Digest(Canonical(manifest) + "\n");
}

inline Json Control(const Json& files) {
  auto pins = Object({});
  for (auto name : kControl) {
    auto key = std::string("bin/") + name;
    pins.object.emplace_back(key, String(Sha(files, key.c_str())));
  }
  return Object({{"format", String("q4t-managed-control-v1")},
                 {"entry", String("bin/q4t")},
                 {"tls", Boolean(true)},
                 {"files", pins}});
}

inline Json Images(const Json& control, const Json& live) {
  Check(Canonical(Control(Member(control, "files"))) == Canonical(control) &&
            w::HasKeys(live, {"profile", "engine_sha256", "files"}) &&
            Text(live, "profile") == "q4t-live-workers-v1",
        kInvalid);
  const auto& workers = Member(live, "files");
  Check(workers.IsObject() && workers.object.size() == kLive.size(), kInvalid);
  Sha(live, "engine_sha256");
  for (auto name : kLive) Sha(workers, name);
  const auto& files = Member(control, "files");
  return Object({{"format", String("q4t-managed-images-v1")},
                 {"control", control},
                 {"live_workers", live},
                 {"dispatcher_sha256", Member(files, "bin/q4t")},
                 {"controller_sha256", Member(files, "bin/q4t-guardian")},
                 {"control_manifest_sha256", String(Pin(control))},
                 {"engine_images_sha256", String(Pin(live))}});
}

// Never infer the format from a missing interpreter or an optional file.
inline bool Native(const Json& service) {
  const auto version = Integer(service, "version");
  const auto profile = Text(service, "profile");
  if (version == 28 && profile == "q4t-service-recovery-v28") {
    Check(!service.Has("images_sha256"), kInvalid);
    return false;
  }
  Check(((version == 29 && profile == "q4t-service-recovery-v29") ||
         (version == 30 && profile == "q4t-service-recovery-v30")) &&
            !service.Has("python"),
        kInvalid);
  if (version == 30) {
    CheckModelContent(Member(service, "model_assets"));
    Check(profiles::Flag(service, "weight_shards_rehashed"), kInvalid);
  }
  const auto& files = Member(service, "files");
  Check(files.IsObject() && files.object.size() == kControl.size() + 4,
        kInvalid);
  Control(files);
  for (auto key :
       {"gateway-policy.json", "profile-primary.json", "profile-light.json"})
    Sha(files, key);
  Check(Sha(service, "images_sha256") == Sha(files, "images.json"), kInvalid);
  return true;
}

inline Json Binding(const Json& service, const Json& engine) {
  if (!Native(service)) {
    Check(Integer(engine, "version") == 11, kInvalid);
    return {};
  }
  const bool portable = Integer(service, "version") == 30;
  Check(Integer(engine, "version") == (portable ? 13 : 12) &&
            !engine.Has("python") && !engine.Has("hosted_shell"),
        kInvalid);
  if (portable)
    Check(!engine.Has("model_dir") &&
              profiles::Flag(engine, "weight_shards_rehashed") &&
              Sha(engine, "model_content_sha256") ==
                  Sha(Member(service, "model_assets"), "sha256"),
          kInvalid);
  else
    Check(!engine.Has("model_content_sha256"), kInvalid);
  const auto& files = Member(engine, "files");
  constexpr std::array metadata{
      "q4t.release.json",       "acceptance.json",
      "client-policy.json",     "access-program-policy.json",
      "file-input-policy.json", "mcp-policy.json",
      "web-policy.json",        "shell-network-policy.json",
      "webhook-policy.json"};
  Check(files.IsObject(), kInvalid);
  for (const auto& [key, value] : files.object) {
    Check(key == "q4t" || std::ranges::find(kLive, key) != kLive.end() ||
              std::ranges::find(metadata, key) != metadata.end(),
          kInvalid);
    Sha(files, key.c_str());
  }
  for (auto name :
       {"q4t.release.json", "acceptance.json", "client-policy.json"})
    Sha(files, name);
  const auto& live = Member(engine, "live_workers");
  const auto images = Images(Control(Member(service, "files")), live);
  Check(Sha(service, "images_sha256") == Pin(images) &&
            Sha(files, "q4t") == Sha(live, "engine_sha256"),
        kInvalid);
  for (auto name : kLive)
    Check(Sha(files, name) == Sha(Member(live, "files"), name), kInvalid);
  return images;
}

inline std::string Controller(const Json& service) {
  return Sha(Member(service, "files"),
             Native(service) ? "bin/q4t-guardian"
                             : "source/tools/serve_recovery/controller.py");
}
}  // namespace q4t::service::native::package
