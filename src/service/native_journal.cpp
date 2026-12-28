#include "native_state.h"
#include "native_recovery.h"
#include "native_access.h"
#include "native_managed_version.h"
#include "native_registration.h"
#include "native_approval.h"

#include <poll.h>
#include <pthread.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstdlib>
#include <filesystem>
#include <memory>

#include "q4t/runtime/system_memory.h"

namespace q4t::service::native {
#ifdef Q4T_NATIVE_HOST_FIXTURE
runtime::SystemMemory FixtureMemory(const std::string& directory);
#endif
namespace {
// Process-lifetime sampler. It owns no journal state, authority or locks.
// At most one read is in flight. A blocked kernel read must not delay a
// durable stop behind a join or accumulate new workers on every timeout.
struct Sampler {
  int fd;
#ifdef Q4T_NATIVE_HOST_FIXTURE
  std::string directory;
#endif
};

void* SampleLoop(void* opaque) {
  std::unique_ptr<Sampler> job(static_cast<Sampler*>(opaque));
  for (;;) {
    const auto start = Now();
    runtime::SystemMemory info;
    try {
#ifdef Q4T_NATIVE_HOST_FIXTURE
      info = FixtureMemory(job->directory);
#else
      info = runtime::ReadSystemMemory();
#endif
    } catch (...) {
      info = {};
    }
    if (!info.valid || Now() - start > 100'000'000) info = {};
    const std::array<uint64_t, 3> frame{start, info.total_bytes,
                                        info.available_bytes};
    const auto sent =
        send(job->fd, frame.data(), sizeof(frame), MSG_DONTWAIT | MSG_NOSIGNAL);
    if (sent < 0 && errno != EAGAIN && errno != EINTR) return nullptr;
    usleep(100'000);
  }
}

bool StartSampler(int fd, [[maybe_unused]] const std::string& directory) {
  std::unique_ptr<Sampler> job;
  try {
    job = std::make_unique<Sampler>();
    job->fd = fd;
#ifdef Q4T_NATIVE_HOST_FIXTURE
    job->directory = directory;
#endif
  } catch (...) {
    return false;
  }
  pthread_attr_t attr;
  if (pthread_attr_init(&attr) != 0) return false;
  pthread_t thread;
  auto* input = job.release();
  const bool started =
      pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED) == 0 &&
      pthread_create(&thread, &attr, SampleLoop, input) == 0;
  pthread_attr_destroy(&attr);
  if (!started) delete input;
  return started;
}
}  // namespace

int RunJournal(int argc, char** argv) {
  const bool version = std::string_view(argv[1]) == "--managed-version-journal";
  Check(argc == (version ? 9 : 7), "invalid native journal invocation");
  const int fd = Number(argv[2], 1'000'000);
  CheckPeer(fd, {static_cast<pid_t>(Number(argv[3], INT32_MAX)),
                 Number(argv[4], INT64_MAX)});
  int type = 0;
  socklen_t size = sizeof(type);
  Check(getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size) == 0 &&
            type == SOCK_SEQPACKET,
        "invalid journal transport");
  Settings settings;
  OwnedFd lock;
  Json state;
  std::unique_ptr<recovery::Writer> managed;
  OwnedFd root, instance;
  std::unique_ptr<versions::Gate> gate;
  auto check_owner = [&] {
    Check(CheckInheritedLease(instance.Get(),
                              std::string(argv[5]) + "/guardian.lock")
                  .ok() &&
              getppid() == static_cast<pid_t>(Number(argv[3], INT32_MAX)) &&
              std::filesystem::equivalent(
                  "/proc/" + std::string(argv[3]) + "/exe", "/proc/self/exe"),
          "version owner unavailable");
  };
  if (version) {
    namespace r = registration;
    const std::string directory = argv[5], id = argv[6], cycle = argv[7];
    instance.Reset(Number(argv[8], 1'000'000));
    check_owner();
    Check(AccessUuid(cycle), "invalid version cycle");
    root = recovery::StateRoot(directory);
    auto desc = r::ReadJson(root.Get(), "service.json");
    deployment::Descriptor(desc, id);
    const auto package = Text(desc, "package");
    const auto sha = profiles::Sha(desc, "manifest_sha256");
    deployment::View view(directory, root.Get(), id, package, sha,
                          deployment::Mode::kPublished);
    view.Verify();
    const auto manifest = r::Decode(r::File(package + "/manifest.json", sha));
    const auto engine =
        r::Decode(r::File(package + "/engine/manifest.json",
                          profiles::Sha(manifest, "engine_manifest_sha256")));
    const auto model =
        Integer(manifest, "version") == 30
            ? r::BoundModel(directory,
                            profiles::Member(manifest, "model_assets"))
            : Text(engine, "model_dir");
    gate = std::make_unique<versions::Gate>(root.Get(), directory, id, package,
                                            sha, model, cycle);
    const auto& head = gate->Snapshot();
    state = w::Object({{"service_id", w::String(id)},
                       {"policy", profiles::Member(head, "format")},
                       {"revision", profiles::Member(head, "revision")},
                       {"state", head}});
  } else if (std::string_view(argv[1]) == "--managed-journal") {
    managed = std::make_unique<recovery::Writer>(argv[5], argv[6]);
  } else {
    settings = Load(argv[5]);
    Check(settings.id == argv[6] &&
              std::filesystem::equivalent(settings.guardian, "/proc/self/exe"),
          "wrong journal owner");
    lock = Lock(settings, "writer.lock");
    state = ReadState(settings);
  }
  const auto boot = SystemId("boot_id");
  const auto* observer = std::getenv("Q4T_GUARDIAN_MEMORY_FD");
  const int memory =
      observer ? static_cast<int>(Number(observer, 1'000'000)) : -1;
  uint64_t sequence = 0, next = 0;
  bool started = false;
  auto respond = [&](const char* key, const Json& payload) {
    Send(fd, w::Object({{"version", w::Unsigned(1)},
                        {"sequence", w::Unsigned(sequence)},
                        {"ok", w::Boolean(true)},
                        {key, payload}}));
  };
  respond("snapshot", managed ? managed->Snapshot() : state);
  for (;;) {
    if (!started && memory >= 0 && Now() >= next) {
      started = StartSampler(memory, argv[5]);
      next = Now() + 5'000'000'000;
    }
    pollfd pfd{fd, POLLIN, 0};
    const int status = poll(&pfd, 1, 100);
    if (status == 0 || (status < 0 && errno == EINTR)) continue;
    if (status < 0 || (pfd.revents & (POLLERR | POLLHUP | POLLNVAL))) return 0;
    // Reject ancillary handles as well as truncated payloads.
    std::array<char, w::kMaxFrame> data;
    iovec buffer{data.data(), data.size()};
    msghdr header{};
    header.msg_iov = &buffer;
    header.msg_iovlen = 1;
    const auto n = recvmsg(fd, &header, MSG_DONTWAIT);
    Json message;
    Check(n > 0 && !(header.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) &&
              w::Parse(std::string(data.data(), n), &message).ok(),
          "invalid journal packet");
    Check(w::HasKeys(message, {"version", "sequence", "request"}) &&
              Integer(message, "version") == 1 &&
              Integer(message, "sequence") == ++sequence,
          "invalid journal sequence");
    if (gate) {
      check_owner();
      respond("receipt", gate->Transact(*message.Find("request"), boot));
      continue;
    }
    if (managed) {
      respond("receipt", managed->Transact(*message.Find("request"),
                                            {boot, Now()}));
      continue;
    }
    auto result = Apply(state, *message.Find("request"), Now(), boot);
    Persist(settings, state);
    respond("receipt", w::Object({{"revision", *state.Find("revision")},
                                  {"result", result}}));
  }
}
}  // namespace q4t::service::native
