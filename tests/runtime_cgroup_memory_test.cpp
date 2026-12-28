#include "q4t/runtime/system_memory.h"

#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>

#include "q4t/test.h"

namespace {
using q4t::runtime::ReadCgroupMemoryHeadroom;
namespace fs = std::filesystem;

struct MemoryTree {
  fs::path directory;
  fs::path mount;
  MemoryTree() {
    const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto base = fs::absolute(output ? output : ".q4t-work/cgroup-memory");
    fs::create_directories(base);
    auto path = (base / "budget-XXXXXX").string();
    if (!mkdtemp(path.data()))
      throw std::runtime_error("temporary memory tree");
    directory = path;
    mount = directory / "group mount";
    fs::create_directories(mount / "jobs" / "runner");
  }
  ~MemoryTree() {
    std::error_code ignored;
    fs::remove_all(directory, ignored);
  }
  std::string MountInfo(std::string root = "/") const {
    std::string encoded;
    for (char ch : mount.string()) {
      if (ch == ' ')
        encoded += "\\040";
      else if (ch == '\\')
        encoded += "\\134";
      else
        encoded += ch;
    }
    return "15 12 0:29 " + root + " " + encoded +
           " rw,nosuid - cgroup2 cgroup2 rw\n";
  }
  void Write(std::string_view group, const char* key, std::string_view value) {
    const auto path = mount / group / key;
    std::ofstream out(path);
    if (!(out << value)) throw std::runtime_error("write cgroup fixture");
  }
};
}  // namespace

Q4T_TEST(optional_memory_observes_each_visible_ancestor) {
  MemoryTree tree;
  tree.Write("jobs", "memory.max", "1000\n");
  tree.Write("jobs", "memory.current", "923\n");
  tree.Write("jobs/runner", "memory.max", "200\n");
  tree.Write("jobs/runner", "memory.current", "85\n");
  const std::string member = "0::/jobs/runner\n";
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, tree.MountInfo()) == 77);
  tree.Write("jobs", "memory.current", "400\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, tree.MountInfo()) == 115);
  tree.Write("jobs/runner", "memory.current", "205\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, tree.MountInfo()) == 0);
  return true;
}

Q4T_TEST(optional_memory_avoids_reclaim_before_the_hard_limit) {
  MemoryTree tree;
  const auto mounts = tree.MountInfo();
  const std::string member = "0::/jobs/runner\n";
  tree.Write("jobs", "memory.max", "max\n");
  tree.Write("jobs", "memory.high", "1000\n");
  tree.Write("jobs", "memory.current", "960\n");
  tree.Write("jobs/runner", "memory.max", "200\n");
  tree.Write("jobs/runner", "memory.high", "180\n");
  tree.Write("jobs/runner", "memory.current", "100\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 40);
  tree.Write("jobs", "memory.high", "max\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 80);
  tree.Write("jobs/runner", "memory.high", "100\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 0);
  tree.Write("jobs/runner", "memory.high", "0\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 0);
  tree.Write("jobs/runner", "memory.high", "220\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 100);
  tree.Write("jobs/runner", "memory.high", "max\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) == 100);
  return true;
}

Q4T_TEST(optional_memory_validates_pressure_even_with_unlimited_max) {
  MemoryTree tree;
  const auto mounts = tree.MountInfo();
  const std::string member = "0::/jobs/runner\n";
  tree.Write("jobs/runner", "memory.max", "max\n");
  tree.Write("jobs/runner", "memory.high", "256\n");
  Q4T_CHECK(!ReadCgroupMemoryHeadroom(member, mounts));
  tree.Write("jobs/runner", "memory.current", "1\n");
  for (const auto* bad : {"-1\n", "max 1\n", "18446744073709551616\n", "\n"}) {
    tree.Write("jobs/runner", "memory.high", bad);
    Q4T_CHECK(!ReadCgroupMemoryHeadroom(member, mounts));
  }
  tree.Write("jobs/runner", "memory.high", "max\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom(member, mounts) ==
            std::numeric_limits<uint64_t>::max());
  return true;
}

Q4T_TEST(optional_memory_resolves_namespace_roots_and_bind_mounts) {
  MemoryTree tree;
  tree.Write("", "memory.max", "64\n");
  tree.Write("", "memory.current", "48\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom("0::/\n", tree.MountInfo()) == 16);
  Q4T_CHECK(ReadCgroupMemoryHeadroom("0::/team/jobs/runner\n",
                                     tree.MountInfo("/team")) == 16);
  Q4T_CHECK(!ReadCgroupMemoryHeadroom("0::/team2/jobs/runner\n",
                                      tree.MountInfo("/team")));
  return true;
}

Q4T_TEST(optional_memory_honors_limits_above_a_narrower_mount) {
  MemoryTree tree;
  tree.Write("jobs", "memory.max", "200\n");
  tree.Write("jobs", "memory.current", "192\n");
  tree.Write("jobs/runner", "memory.max", "max\n");
  const auto narrow = tree.MountInfo("/jobs/runner");
  const auto broad = tree.MountInfo();
  Q4T_CHECK(ReadCgroupMemoryHeadroom("0::/jobs/runner\n", narrow + broad) == 8);
  Q4T_CHECK(ReadCgroupMemoryHeadroom("0::/jobs/runner\n", broad + narrow) == 8);
  return true;
}

Q4T_TEST(optional_memory_preserves_unlimited_and_standalone_deployments) {
  MemoryTree tree;
  const auto unlimited = std::numeric_limits<uint64_t>::max();
  tree.Write("jobs/runner", "memory.max", "max\n");
  Q4T_CHECK(ReadCgroupMemoryHeadroom("0::/jobs/runner\n", tree.MountInfo()) ==
            unlimited);
  Q4T_CHECK(ReadCgroupMemoryHeadroom("4:memory:/jobs\n", tree.MountInfo()) ==
            unlimited);
  Q4T_CHECK(ReadCgroupMemoryHeadroom(
                "", "9 1 0:1 / /proc rw - proc proc rw\n") == unlimited);
  return true;
}

Q4T_TEST(optional_memory_rejects_incomplete_or_invalid_known_limits) {
  MemoryTree tree;
  const auto mount = tree.MountInfo();
  const std::string member = "0::/jobs/runner\n";
  tree.Write("jobs/runner", "memory.max", "200\n");
  Q4T_CHECK(!ReadCgroupMemoryHeadroom(member, mount));
  for (const auto* bad : {"-1\n", "200 0\n", "18446744073709551616\n", "\n"}) {
    tree.Write("jobs/runner", "memory.current", bad);
    Q4T_CHECK(!ReadCgroupMemoryHeadroom(member, mount));
  }
  tree.Write("jobs/runner", "memory.current", "3\n");
  for (const auto* bad :
       {"0::/jobs/../runner\n", "0::/jobs//runner\n", "0::/jobs/runner/\n",
        "garbage\n", "0::/\n0::/jobs/runner\n", "0::/gone\n"}) {
    Q4T_CHECK(!ReadCgroupMemoryHeadroom(bad, mount));
  }
  return true;
}
