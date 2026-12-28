#include "native_managed_inputs.h"

#include <fcntl.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <cerrno>

#include "native_access.h"
#include "native_approval.h"
#include "native_recovery.h"
#include "native_selection.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Canonical;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "managed launch input changed";
constexpr auto kWrite = "cannot publish private managed input";

struct stat Identity(int fd) {
  struct stat info {};
  Check(fd >= 0 && fstat(fd, &info) == 0 && S_ISDIR(info.st_mode) &&
            info.st_uid == geteuid() && (info.st_mode & 07777) == 0700,
        kBad);
  return info;
}

bool Same(int left, int right) {
  const auto a = Identity(left), b = Identity(right);
  return a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}

void Pinned(const std::string& path, int fd) {
  Check(Same(recovery::StateRoot(path).Get(), fd), kBad);
}

// Publish a single name only after its full contents are durable. Never
// replace a previous run's file or follow a symlink. An ambiguous result
// leaves the directory spent. Only the deployment owner may retire it.
void Publish(int directory, const char* name, std::string_view bytes) {
  OwnedFd file(openat(directory, ".", O_TMPFILE | O_WRONLY | O_CLOEXEC, 0600));
  Check(file.Get() >= 0 && !bytes.empty(), kWrite);
  while (!bytes.empty()) {
    const auto size = write(file.Get(), bytes.data(), bytes.size());
    if (size < 0 && errno == EINTR) continue;
    Check(size > 0, kWrite);
    bytes.remove_prefix(size);
  }
  // Follow the kernel's reference to this held, anonymous source only.
  // linkat with AT_EMPTY_PATH requires extra privilege on the target OS.
  const auto origin = "/proc/self/fd/" + std::to_string(file.Get());
  struct stat st {};
  Check(!fstat(file.Get(), &st) && st.st_nlink == 0 &&
            (st.st_mode & 07777) == 0600 && !fsync(file.Get()) &&
            !linkat(AT_FDCWD, origin.c_str(), directory, name,
                    AT_SYMLINK_FOLLOW) &&
            !fsync(directory),
        kWrite);
}

std::string Credential() {
  std::array<unsigned char, 32> data;
  ssize_t count;
  do {
    count = getrandom(data.data(), data.size(), GRND_NONBLOCK);
  } while (count < 0 && errno == EINTR);
  Check(count == ssize_t(data.size()), kBad);
  constexpr char digits[] = "0123456789abcdef";
  std::string token;
  for (auto byte : data) {
    token += digits[byte >> 4];
    token += digits[byte & 15];
  }
  Check(token != std::string(64, '0'), kBad);
  return token;
}
}  // namespace

Inputs Inputs::Prepare(const Source& source, ProcessIdentity self,
                       uint64_t gateway_generation,
                       std::optional<std::string> reopen) {
  Check(AccessUuid(source.service) && self.pid > 1 && self.start_ticks &&
            gateway_generation && gateway_generation <= INT64_MAX &&
            !Same(source.state_fd, source.directory_fd),
        kBad);
  Pinned(source.state, source.state_fd);
  Pinned(source.directory, source.directory_fd);
  const auto state = Identity(source.state_fd);
  auto profiles = ManagedProfiles::Read(source.package, source.manifest,
                                        source.model, source.state);
  auto input = profiles.Gateway(source.package);
  Json id;
  id.type = Json::Type::kArray;
  id.array = {Unsigned(state.st_dev), Unsigned(state.st_ino)};
  input.object.emplace_back("access",
                            Object({{"state_directory", String(source.state)},
                                    {"service_id", String(source.service)},
                                    {"state_identity", std::move(id)}}));
  input.object.emplace_back("directory", String(source.directory));
  const auto bytes = Canonical(input) + '\n';
  const auto digest = Digest(bytes);
  const auto file = source.directory + "/gateway.json";
  Check(bytes.size() <= 1024 * 1024 && file.size() <= 4096, kBad);
  Pinned(source.state, source.state_fd);
  Pinned(source.directory, source.directory_fd);
  if (reopen) Check(digest == *reopen, kBad);
  auto plan = gateway::CompilePlan(source.directory, bytes, source.service,
                                   self, gateway_generation);
  Check(Same(plan.run.Get(), source.directory_fd) &&
            Same(plan.root.Get(), source.state_fd),
        kBad);
  if (!reopen) Publish(plan.run.Get(), "gateway.json", bytes);
  gateway::ReadInput(plan.run.Get(), digest);
  Pinned(plan.state, plan.root.Get());
  Pinned(plan.directory, plan.run.Get());
  return Inputs(std::move(profiles), std::move(plan), digest);
}

void Inputs::Verify() const {
  Pinned(plan_.state, plan_.root.Get());
  Pinned(plan_.directory, plan_.run.Get());
  gateway::ReadInput(plan_.run.Get(), digest_);
}

void Inputs::VerifyPlacement(const std::string& capacity) const {
  Check(capacity == plan_.primary_sha || capacity == plan_.light_sha, kBad);
  if (profiles_.content_.IsNull()) return;
  const auto& model =
      capacity == plan_.primary_sha ? profiles_.primary : profiles_.light;
  const auto binding = registration::VerifyModelBinding(
      plan_.state, model.backend_.model, profiles_.content_);
  registration::CheckLaunchBinding(
      binding, profiles::Member(profiles_.bindings, "model_inventory"),
      model.backend_.models);
}

Launch Inputs::Model(uint64_t generation, const std::string& capacity,
                     managed_limits::Migration migration) {
  Check(generation > last_ && generation <= INT64_MAX, kBad);
  VerifyPlacement(capacity);
  const auto& model =
      capacity == plan_.primary_sha ? profiles_.primary : profiles_.light;
  const auto token = Credential();
  Launch result;
  result.faults = model.faults_;
  result.probe = profiles_.probe_;
  result.generation = generation;
  result.policy = model.PolicyBytes(token);
  result.capacity = capacity;
  result.migration = std::move(migration);
  const auto name = "model-" + std::to_string(generation);
  const auto directory = plan_.directory + "/" + name;
  const auto path = directory + "/client-policy.json";
  const int run = plan_.run.Get();
  Verify();
  Check(path.size() <= 4096 && !mkdirat(run, name.c_str(), 0700), kWrite);
  last_ = generation;
  OwnedFd target(openat(run, name.c_str(),
                        O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC));
  Pinned(directory, target.Get());
  Check(!fsync(run), kWrite);
  Publish(target.Get(), "client-policy.json", result.policy);
  result.args = model.Arguments(plan_.state, path, token);
  CheckArguments(plan_, result);
  Pinned(directory, target.Get());
  Verify();
  return result;
}
}  // namespace q4t::service::native::managed
