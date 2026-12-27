// Standalone CPU-only research probe. Run through measure.py in scratch.
#include <fcntl.h>
#include <linux/aio_abi.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <map>
#include <random>
#include <set>
#include <string>
#include <vector>

namespace {
constexpr int kPage = 4096;
constexpr int kMax = 128 * 1024;
constexpr int kRandomStart = 448 << 20;
constexpr int kRandomSize = 16 << 20;
constexpr int kDepth = 64;
using Clock = std::chrono::steady_clock;
using Range = std::pair<int, int>;
using Batch = std::vector<Range>;
alignas(kPage) std::uint64_t buffers[kDepth][kMax / 8];

void Require(bool ok, const char* what) {
  if (!ok) {
    std::perror(what);
    std::exit(1);
  }
}

long Now() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
             Clock::now().time_since_epoch())
      .count();
}

std::map<std::string, Batch> ReadPlan(std::set<int>* pages) {
  std::ifstream in("requests.txt");
  std::map<std::string, Batch> cases;
  std::string key;
  int n;
  while (in >> key >> n) {
    Require(n > 0 && n <= 512 && !cases.contains(key), "plan size");
    for (int i = 0; i < n; ++i) {
      int start, size;
      Require((in >> start >> size) && start >= 0 && start < kRandomStart &&
                  size > 0 && size <= kMax && !(start % kPage) &&
                  !(size % kPage),
              "plan extent");
      cases[key].emplace_back(start, size);
      for (int j = start; j < start + size; j += kPage) pages->insert(j);
    }
  }
  Require(in.eof() && cases.size() == 36, "plan");
  for (int j = 0; j < kRandomSize; j += kPage) pages->insert(kRandomStart + j);
  Require(pages->size() <= 10240, "write budget");
  return cases;
}

void Prepare(int fd, const std::set<int>& pages) {
  const long t = Now();
  for (auto it = pages.begin(); it != pages.end();) {
    int offset = *it;
    int len = 0;
    while (it != pages.end() && *it == offset + len && len < kMax) {
      for (int j = 0; j < kPage; j += 8)
        buffers[0][(len + j) / 8] =
            std::uint64_t(*it + j + 1) * 0x9e3779b97f4a7c15ULL;
      len += kPage;
      ++it;
    }
    Require(pwrite(fd, buffers[0], len, offset) == len, "scratch write");
  }
  Require(fdatasync(fd) == 0, "fdatasync");
  std::cerr << "init_bytes " << pages.size() * kPage << " start_ns " << t
            << " end_ns " << Now() << "\n";
}

// Drain one wave before the next. Report userspace submit-to-reap time,
// including syscalls, and end-to-end batch time. No concurrent GPU work.
void Run(aio_context_t ctx, int fd, const std::string& key, int rep, int depth,
         const Batch& batch) {
  std::array<iocb, kDepth> cb{};
  std::array<iocb*, kDepth> ptrs{};
  std::array<io_event, kDepth> events{};
  std::vector<long> latency(batch.size());
  long bytes = 0;
  long tagged = 0;
  const long origin = Now();
  for (size_t i = 0; i < batch.size(); i += depth) {
    const int n = std::min<int>(depth, batch.size() - i);
    for (int j = 0; j < n; ++j) {
      auto [offset, len] = batch[i + j];
      cb[j].aio_data = j;
      cb[j].aio_lio_opcode = IOCB_CMD_PREAD;
      cb[j].aio_fildes = fd;
      cb[j].aio_buf = reinterpret_cast<uintptr_t>(buffers[j]);
      cb[j].aio_nbytes = len;
      cb[j].aio_offset = offset;
      ptrs[j] = &cb[j];
      bytes += len;
      if (offset < kRandomStart) tagged += len;
    }
    const long start = Now();
    Require(syscall(SYS_io_submit, ctx, n, ptrs.data()) == n, "io_submit");
    for (int left = n; left;) {
      int got = syscall(SYS_io_getevents, ctx, 1, left, events.data(), nullptr);
      long elapsed = Now() - start;
      Require(got > 0 && got <= left, "io_getevents");
      for (int k = 0; k < got; ++k) {
        int j = events[k].data;
        Require(j >= 0 && j < n && !latency[i + j] &&
                    events[k].res == batch[i + j].second && !events[k].res2,
                "completion");
        latency[i + j] = elapsed;
      }
      left -= got;
    }
    for (int j = 0; j < n; ++j) {
      auto [offset, len] = batch[i + j];
      for (int pos = 0; pos < len; pos += kPage)
        Require(buffers[j][pos / 8] ==
                    std::uint64_t(offset + pos + 1) * 0x9e3779b97f4a7c15ULL,
                "position tag");
    }
  }
  const long end = Now();
  std::cout << key << ',' << rep << ',' << depth << ',' << batch.size() << ','
            << bytes << ',' << tagged << ',' << origin << ',' << end;
  for (long dt : latency) std::cout << ',' << dt;
  std::cout << '\n';
}
}  // namespace

int main() {
  struct statvfs stat {};
  Require(!statvfs(".", &stat) && stat.f_bavail * stat.f_frsize > 2ULL << 30,
          "low space");
  std::set<int> pages;
  auto cases = ReadPlan(&pages);
  int fd = open(".", O_RDWR | O_TMPFILE | O_DIRECT | O_CLOEXEC, 0600);
  Require(fd >= 0, "O_TMPFILE O_DIRECT");
  Prepare(fd, pages);
  aio_context_t ctx = 0;
  Require(syscall(SYS_io_setup, kDepth, &ctx) == 0, "io_setup");
  std::mt19937 gen(1653);
  for (int depth : {1, 4, 16, 32, 64}) {
    for (int size : {8192, 32768}) {
      Batch random;
      for (int i = 0; i < kRandomSize; i += size)
        random.emplace_back(kRandomStart + i, size);
      std::shuffle(random.begin(), random.end(), gen);
      random.resize(512);
      Run(ctx, fd, "random_" + std::to_string(size), 0, depth, random);
    }
  }
  // Bounded foreground interference controls, never read actual expert files.
  const auto& base = cases.at("204841_1024_8_0");
  for (int shape : {1, 2, 3}) {
    Batch mix;
    if (shape & 1)
      for (int i = 0; i < 16; ++i)
        mix.emplace_back(kRandomStart + i * 37 * kPage, kPage);
    if (shape & 2) {
      constexpr int kExpert = (2764816 + kPage - 1) / kPage * kPage;
      for (int i = 0; i < kExpert; i += kMax)
        mix.emplace_back(kRandomStart + (4 << 20) + i,
                         std::min(kMax, kExpert - i));
    }
    mix.insert(mix.end(), base.begin(), base.end());
    cases["proxy_" + std::to_string(shape)] = mix;
  }
  std::vector<std::string> keys;
  for (const auto& x : cases) keys.push_back(x.first);
  for (int rep = 0; rep < 7; ++rep) {
    std::shuffle(keys.begin(), keys.end(), gen);
    for (const auto& key : keys) Run(ctx, fd, key, rep, 32, cases.at(key));
  }
  Require(syscall(SYS_io_destroy, ctx) == 0, "io_destroy");
  Require(close(fd) == 0, "close");
}
