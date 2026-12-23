// Private interface for the standalone loopback service. Never import a
// recovery-package ledger or auto-create a missing state file here.
#pragma once

#include <cstdint>
#include <string>

#include "q4t/service/guardian_process.h"
#include "q4t/service/guardian_wire.h"

namespace q4t::service::native {
using io::Json;
namespace w = wire;

void Check(bool ok, const char* reason);
uint64_t Number(const std::string& text, uint64_t limit);
uint64_t Integer(const Json& object, const char* name);
std::string Text(const Json& object, const char* name);
std::string Encode(const Json& value);
std::string SystemId(const char* name);
std::string Hash(const std::string& path);
std::string Digest(const std::string& bytes);
uint64_t Now();
bool RecoveryClear(const std::string& path);
void Send(int fd, const Json& value);
Json Receive(int fd, int timeout_ms);
void CheckPeer(int fd, ProcessIdentity parent);

struct Settings {
  std::string directory, id, engine, guardian, model, lease;
  std::string engine_hash, guardian_hash, model_hash;
  uint64_t port = 0;
  void Verify() const;
};

// A release changes only the two pinned programs. The previous snapshot
// is a flat v1 configuration so an old engine can read it after rollback.
struct Selection {
  Settings active;
  Json previous;
  std::string id;
};
Selection ReadSelection(const std::string& directory);
Json DescribeSelection(const Selection& selection);
Selection SwitchSelection(const std::string& directory,
                          const std::string& expected,
                          const std::string& engine_sha,
                          const std::string& guardian_sha, bool rollback);
Settings Load(const std::string& directory);
Settings Initialize(const std::string& directory, const std::string& model,
                    const std::string& lease, uint64_t port,
                    const std::string& guardian_sha);
OwnedFd Lock(const Settings& settings, const char* name, bool shared = false);
Json ReadState(const Settings& settings);
void Persist(const Settings& settings, const Json& state);
Json InitialState(const Settings& settings);
void Validate(const Settings& settings, const Json& state);
Json Apply(Json& state, const Json& request, uint64_t at,
           const std::string& boot);

int RunModel(int argc, char** argv);
int RunJournal(int argc, char** argv);
int RunController(const std::string& directory);
enum Observation { kIdle = 0, kBusy = 20, kUnknown = 21, kDeviceFault = 22 };
int ObserveDevice();
}  // namespace q4t::service::native
