// A direct CUDA owner and one private MPS consumer. Run via vmm_import.py.
#include <cuda.h>
#include <cuda_runtime.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>

namespace {
constexpr auto kPosix = CU_MEM_HANDLE_TYPE_POSIX_FILE_DESCRIPTOR;

void Require(bool ok, const char* what) {
  if (!ok) throw std::runtime_error(what);
}

void Check(CUresult code, const char* what) {
  if (code != CUDA_SUCCESS) {
    throw std::runtime_error(std::string(what) + "=" + std::to_string(code));
  }
}

size_t Available() {
  size_t free = 0, total = 0;
  Check(cuMemGetInfo(&free, &total), "quota");
  return free;
}

void Send(int socket, char tag) {
  Require(send(socket, &tag, 1, MSG_NOSIGNAL) == 1, "send");
}

char Receive(int socket) {
  char tag = 0;
  Require(recv(socket, &tag, 1, 0) == 1, "receive");
  return tag;
}

int Transfer(int socket, int fd = -1) {
  char marker = 'F';
  iovec data{&marker, 1};
  alignas(cmsghdr) char control[CMSG_SPACE(sizeof(int))]{};
  msghdr message{};
  message.msg_iov = &data;
  message.msg_iovlen = 1;
  message.msg_control = control;
  message.msg_controllen = sizeof(control);
  if (fd >= 0) {
    auto* header = CMSG_FIRSTHDR(&message);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(sizeof(fd));
    std::memcpy(CMSG_DATA(header), &fd, sizeof(fd));
    Require(sendmsg(socket, &message, MSG_NOSIGNAL) == 1, "send storage");
  } else {
    Require(recvmsg(socket, &message, MSG_CMSG_CLOEXEC) == 1 && marker == 'F' &&
                !(message.msg_flags & (MSG_CTRUNC | MSG_TRUNC)),
            "receive storage");
    auto* header = CMSG_FIRSTHDR(&message);
    Require(header && header->cmsg_level == SOL_SOCKET &&
                header->cmsg_type == SCM_RIGHTS &&
                header->cmsg_len == CMSG_LEN(sizeof(fd)),
            "missing storage");
    std::memcpy(&fd, CMSG_DATA(header), sizeof(fd));
  }
  return fd;
}

void Fill(CUdeviceptr address, size_t bytes, unsigned char value) {
  Check(cuMemsetD8(address, value, bytes), "fill");
  Check(cuCtxSynchronize(), "synchronize");
}

void Read(CUdeviceptr address, size_t bytes, unsigned char expected) {
  unsigned char first = 0, last = 0;
  Check(cuMemcpyDtoH(&first, address, 1), "first");
  Check(cuMemcpyDtoH(&last, address + bytes - 1, 1), "last");
  Require(first == expected && last == expected, "storage contents");
}

void Exchange(int socket, bool owner, CUdevice device, size_t bytes,
              bool discard, bool hold = false) {
  if (discard && !owner) {
    // Same descriptor transfer, deliberately no import or CUDA mapping.
    const auto before = Available();
    Require(close(Transfer(socket)) == 0, "discard descriptor");
    Send(socket, 'N');
    Require(Receive(socket) == 'R', "discard owner release");
    Send(socket, 'D');
    std::printf("discard %zu %zu %zu\n", bytes, before, Available());
    std::fflush(stdout);
    return;
  }
  CUmemAllocationProp prop{};
  prop.type = CU_MEM_ALLOCATION_TYPE_PINNED;
  prop.location = {CU_MEM_LOCATION_TYPE_DEVICE, device};
  prop.requestedHandleTypes = kPosix;
  size_t grain = 0;
  Check(cuMemGetAllocationGranularity(&grain, &prop,
                                      CU_MEM_ALLOC_GRANULARITY_MINIMUM),
        "granularity");
  Require(grain && bytes % grain == 0, "unsupported size");
  CUdeviceptr address;
  Check(cuMemAddressReserve(&address, bytes, 0, 0, 0), "reserve");
  CUmemGenericAllocationHandle storage{};
  const auto before = Available();
  CUresult result = CUDA_SUCCESS;
  const char* step = "import";
  if (owner) {
    Check(cuMemCreate(&storage, bytes, &prop, 0), "create");
  } else {
    int fd = Transfer(socket);
    result = cuMemImportFromShareableHandle(
        &storage, reinterpret_cast<void*>(static_cast<intptr_t>(fd)), kPosix);
    Require(close(fd) == 0, "close received fd");
  }
  const bool imported = result == CUDA_SUCCESS;
  const auto acquired = Available();
  if (imported) {
    step = "map";
    result = cuMemMap(address, bytes, 0, storage, 0);
  }
  const bool mapped = result == CUDA_SUCCESS;
  if (mapped) {
    step = "access";
    CUmemAccessDesc access{prop.location, CU_MEM_ACCESS_FLAGS_PROT_READWRITE};
    result = cuMemSetAccess(address, bytes, &access, 1);
  }
  const auto held = Available();
  char outcome = 'N';
  if (owner) {
    Check(result, step);
    Fill(address, bytes, 0x31);
    int fd = -1;
    Check(cuMemExportToShareableHandle(&fd, storage, kPosix, 0), "export");
    Transfer(socket, fd);
    Require(close(fd) == 0, "close exported fd");
    outcome = Receive(socket);
    Require(outcome == 'Y' || outcome == 'N', "consumer result");
    Read(address, bytes, outcome == 'Y' ? 0x52 : 0x31);
  } else {
    if (result == CUDA_SUCCESS) {
      Read(address, bytes, 0x31);
      Fill(address, bytes, 0x52);
      outcome = 'Y';
    }
    Send(socket, outcome);
  }
  if (hold) {
    // Both mappings must remain live until the supervisor explicitly lets
    // this pair drain. Re-read the modified storage after the overlap.
    Require(outcome == 'Y', "held exchange");
    std::printf("mapped %zu %zu %zu\n", bytes, before, held);
    std::fflush(stdout);
    Require(std::getchar() == 'R', "supervisor release");
    Read(address, bytes, 0x52);
  }
  if (!owner) {
    Require(Receive(socket) == 'R', "owner release");
    if (outcome == 'Y') Read(address, bytes, 0x52);
  }
  const auto alone = Available();
  if (mapped) Check(cuMemUnmap(address, bytes), "unmap");
  Check(cuMemAddressFree(address, bytes), "release address");
  if (imported) Check(cuMemRelease(storage), "release storage");
  const auto released = Available();
  if (owner) {
    Send(socket, 'R');
    Require(Receive(socket) == 'D', "release confirmation");
  } else {
    Send(socket, 'D');
  }
  std::printf("sample %zu %s %d %c %zu %zu %zu %zu %zu\n", bytes, step,
              static_cast<int>(result), outcome, before, acquired, held, alone,
              released);
  std::fflush(stdout);
}
}  // namespace

int main(int argc, char** argv) {
  try {
    Require(argc == 3 || argc == 4, "expected role and socket");
    const bool owner = std::string(argv[1]) == "owner";
    Require(owner || std::string(argv[1]) == "consumer", "invalid role");
    const int socket = std::stoi(argv[2]);
    timeval timeout{10, 0};
    Require(setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &timeout,
                       sizeof(timeout)) == 0,
            "socket deadline");
    Require(cudaSetDevice(0) == cudaSuccess, "CUDA context");
    int mps = -1;
    Require(
        cudaDeviceGetAttribute(&mps, cudaDevAttrMpsEnabled, 0) == cudaSuccess &&
            mps == (owner ? 0 : 1),
        "context mode");
    CUdevice device;
    Check(cuCtxGetDevice(&device), "device");
    std::printf("ready %d %d %zu\n", getpid(), mps, Available());
    std::fflush(stdout);
    const auto observe = [owner]() {
      if (!owner) return;
      Require(std::getchar() == 'P', "observer admission");
      std::printf("free %zu\n", Available());
      std::fflush(stdout);
    };
    if (argc == 4 && std::string(argv[3]) == "hold") {
      Require(std::getchar() == 'G', "supervisor admission");
      constexpr size_t kBytes = 16ULL << 20;
      Require(Available() >= kBytes, "insufficient device quota");
      Exchange(socket, owner, device, kBytes, false, true);
    } else if (argc == 4) {
      observe();
      // One transaction per disposable consumer. Both endpoints derive the
      // allocation size from this fixed test plan, never from an untrusted fd.
      const std::string plan = argv[3];
      Require(plan == "refuse" || plan == "guard" || plan == "small",
              "invalid single-import plan");
      const size_t bytes = (plan == "small" ? 16ULL : 128ULL) << 20;
      Require(std::getchar() == 'G', "supervisor admission");
      const bool discard = !owner && plan != "refuse" && bytes > Available();
      Exchange(socket, owner, device, bytes, discard);
      observe();
      observe();  // Consumer exited. The private server is still serving.
    } else {
      observe();
      int step = 0;
      for (int mib : {128, 128, 128, 128, 16}) {
        Require(std::getchar() == 'G', "supervisor admission");
        Exchange(socket, owner, device, static_cast<size_t>(mib) << 20,
                 step++ == 0);
        observe();
      }
      observe();  // Consumer exited.
      observe();  // Private server exited.
    }
    Require(std::getchar() == 'E', "exit admission");
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "%s\n", e.what());
    return 1;
  }
}
