// Linux/Thor host only. No CUDA initialization. Real ordered ids and HTTP
// counts are read from the archived #1653 receipts. Payloads are fixtures.
#include <cuda_runtime.h>
#include <sys/mman.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <set>

#include "q4t/d2/address.cuh"
#include "q4t/d2/admission.h"
#include "q4t/d2/pool.h"
#include "q4t/io/json.h"
#include "q4t/model/sequence.h"
#include "q4t/server/session_cache.h"
#include "q4t/server/server_options.h"
#include "q4t/test.h"

namespace {
using namespace q4t;
using namespace q4t::d2;
using namespace q4t::server;
constexpr int kSlots[] = {64, 64, 64, 64};
struct Host {
  int fail_after = -1;
  size_t touched = 0, returned = 0, drains = 0;
  bool fail_drain = false;
  std::byte* Allocate() {
    if (fail_after == 0) return nullptr;
    if (fail_after > 0) --fail_after;
    void* p = mmap(nullptr, kBytes, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) return nullptr;
    std::memset(p, 0x42, kBytes);
    const size_t os = sysconf(_SC_PAGESIZE);
    std::array<unsigned char, kBytes / 4096> resident{};
    if (os < 4096 || kBytes % os || mincore(p, kBytes, resident.data()))
      std::abort();
    for (size_t i = 0; i < kBytes / os; ++i)
      if (resident[i] & 1) touched += os;
    return static_cast<std::byte*>(p);
  }
  bool Failed() const { return false; }
  bool Release(std::byte* p) {
    if (munmap(p, kBytes)) return false;
    std::array<unsigned char, kBytes / 4096> bits{};
    if (mincore(p, kBytes, bits.data()) != -1 || errno != ENOMEM) return false;
    returned += kBytes;
    return true;
  }
  bool Copy(std::byte* dst, const std::byte* src) {
    std::memcpy(dst, src, kBytes);
    return true;
  }
  bool Drain() {
    ++drains;
    return !fail_drain;
  }
  bool Clear(int, size_t, size_t) { return true; }
  bool Publish(int, std::span<const Page>, size_t) { return true; }
};

// One tag byte per owner. Never access payloads or infer RAM from this mode.
struct Ledger : Host {
  std::byte* Allocate() { return new std::byte{}; }
  bool Release(std::byte* p) {
    delete p;
    return true;
  }
  bool Copy(std::byte*, const std::byte*) { std::abort(); }
};

Q4T_TEST(d2_admission_accounts_other_reservations) {
  runtime::CudaQuotaSnapshot quota;
  quota.enabled = true;
  auto& q = quota.memory;
  q.capacity = 16384 + kMaxBundles;
  q.entries = 2000;
  q.limit_bytes = 20 * kBytes;
  q.charged_bytes = 17 * kBytes;
  Stats s;
  s.reserved = 8;
  s.live = 5;
  uint64_t need = 0;
  Q4T_CHECK(Fits(s, quota, 500, &need) && need == 3 * kBytes + 500);
  q.charged_bytes++;
  Q4T_CHECK(!Fits(s, quota, 0, &need));
  q.charged_bytes--;
  q.entries = q.capacity - 2;
  Q4T_CHECK(!Fits(s, quota, 0, &need));
  q.entries = 2000;
  q.poisoned = true;
  Q4T_CHECK(!Fits(s, quota, 0, &need));
  quota.enabled = false;
  Q4T_CHECK(!Fits(s, quota, UINT64_MAX, &need));
  Q4T_CHECK(Fits(s, quota, 0, &need));
  std::printf("quota entries=%zu metadata_extra_B=%zu ref_B=%zu\n", q.capacity,
              sizeof(QuotaLedger) - sizeof(runtime::quota::Ledger<>),
              sizeof(Page));
  return true;
}

Q4T_TEST(d2_private_cancel_reset_generation) {
  Host device;
  Pool pool(device, kSlots, 4);
  Ticket a, b;
  Q4T_CHECK(!pool.Open(-1, 1, 0, &a));
  Q4T_CHECK(pool.Open(0, 45, 4, &a));
  Q4T_CHECK(pool.Get().reserved == 4 && !pool.Get().live);
  Q4T_CHECK(!pool.Open(1, 1, 0, &b));
  Q4T_CHECK(pool.Write(0, 0, 16) && pool.Get().live == 1);
  Q4T_CHECK(!pool.Write(0, 17, 18) && !pool.Write(0, 16, 50));
  device.fail_after = 1;
  Q4T_CHECK(!pool.Write(0, 16, 49));
  Q4T_CHECK(pool.Get().live == 1 && pool.Get().logical == 1);
  device.fail_after = -1;
  Q4T_CHECK(pool.Write(0, 16, 49) && pool.Get().peak == 4);
  Q4T_CHECK(pool.Reset(0) && pool.Get().live == 0 && pool.Get().reserved == 4);
  Q4T_CHECK(pool.Write(0, 0, 1) && pool.Close(a));
  Q4T_CHECK(pool.Open(0, 16, 0, &b) && !pool.Close(a) && pool.Close(b));
  Q4T_CHECK(a.generation != b.generation && !pool.Get().reserved);
  Q4T_CHECK(device.touched == 6 * kBytes && device.touched == device.returned);
  std::printf(
      "mmap resident_cumulative=%zu unmapped=%zu peak_payload=%zu "
      "live=%zu drains=%zu\n",
      device.touched, device.returned, pool.Get().peak * kBytes,
      pool.Get().live, device.drains);
  return true;
}

Q4T_TEST(d2_failed_last_reader_quarantines) {
  Host device;
  Pool pool(device, kSlots, 1);
  Ticket ticket;
  View view;
  Q4T_CHECK(pool.Open(1, 1, 0, &ticket) && pool.Write(1, 0, 1));
  Q4T_CHECK(pool.Snapshot(1, 0, 1, &view));
  std::byte* p = view.pages[0].get();
  device.fail_drain = true;
  Q4T_CHECK(!pool.Close(ticket) && pool.Get().poisoned);
  Q4T_CHECK(pool.Get().live == 1 && !device.returned);
  Q4T_CHECK(!pool.Open(0, 1, 0, &ticket));
  // Simulated device teardown. The pool must never free this pointer.
  Q4T_CHECK(device.Release(p));
  return true;
}

Q4T_TEST(d2_packed_rows_and_aborted_restore) {
  Host device;
  Pool pool(device, kSlots, 8);
  Ticket a, b;
  Q4T_CHECK(pool.Open(3, 64, 0, &a) && pool.Open(1, 64, 0, &b));
  const int ids[] = {3, 3, 1, 1, 1, 3};
  const int pos[] = {0, 1, 0, 1, 2, 2};
  Q4T_CHECK(pool.WriteBatch(0, ids, pos, 6));
  View x, y;
  Q4T_CHECK(pool.Snapshot(3, 0, 3, &x) && pool.Snapshot(1, 0, 3, &y));
  Q4T_CHECK(x.pages.front() != y.pages.front());
  Q4T_CHECK(!pool.WriteBatch(0, nullptr, pos, 1));
  Q4T_CHECK(pool.Reset(1) && pool.Reset(3));
  Origin from{std::make_shared<const Revision>(Revision{3, 4}), "tenant", "key",
              33, false};
  Q4T_CHECK(pool.Restore(1, 33, from) && pool.Seal(1, from));
  device.fail_after = 0;
  Q4T_CHECK(!pool.Restore(3, 33, from));
  Q4T_CHECK(pool.Get().live == 3 && pool.Get().logical == 3);
  device.fail_after = -1;
  Q4T_CHECK(pool.Restore(3, 33, from) && pool.Snapshot(3, 0, 33, &x));
  size_t attempted = 0;
  std::vector<std::byte> input(x.length);
  Q4T_CHECK(!x.Transfer(input.data(), 0, x.length, true,
                        [&](void*, void*, size_t n, bool) {
                          attempted += n;
                          return Status::Fail("cancel");
                        }));
  Q4T_CHECK(attempted == kRowBytes && pool.Reset(3));
  Q4T_CHECK(pool.Write(3, 0, 33) && pool.Get().live == 6);
  Q4T_CHECK(pool.Close(a) && pool.Close(b));
  return true;
}

Q4T_TEST(d2_mtp_accepted_only) {
  Host device;
  Pool pool(device, kSlots, 4);
  using Seq = model::ModelSequence;
  for (int a = 0; a <= 3; ++a) {
    Ticket lease;
    Seq seq;
    Seq* ptr = &seq;
    Q4T_CHECK(seq.Begin(0) && pool.Open(0, 20, 4, &lease));
    seq.history.assign(15, 37);
    seq.position = 15;
    const int32_t ids[] = {23, 7, 19, 32};
    Q4T_CHECK(pool.Write(0, 0, 15) && pool.Write(0, 15, 19));
    Q4T_CHECK(seq.Submit(ids, Seq::Stage::kDecode, 64));
    if (a < 3) Q4T_CHECK(pool.Reject(0, 3 - a));
    Q4T_CHECK(seq.RetainSubmittedPrefix(a + 1));
    Q4T_CHECK(seq.position == 15 && seq.HasPending());
    Q4T_CHECK(
        model::CompleteSequenceWork({&ptr, 1}, {}, [] { return Status{}; }));
    View view;
    Q4T_CHECK(seq.position == 16 + a && seq.history.back() == ids[a]);
    Q4T_CHECK(pool.Snapshot(0, 11, seq.position, &view));
    Q4T_CHECK(!pool.Snapshot(0, 11, seq.position + 1, &view));
    Q4T_CHECK(pool.Get().live == Pages(seq.position));
    Q4T_CHECK(pool.Write(0, seq.position, seq.position + 1));
    Q4T_CHECK(pool.Close(lease));
  }
  return true;
}

Origin Source(int prefix) {
  return {std::make_shared<const Revision>(Revision{7, 52}), "tenant-A",
          "tenant-A:prefix", prefix, true};
}
Q4T_TEST(d2_exact_origin_and_cow) {
  Host device;
  Pool pool(device, kSlots, 12);
  auto origin = Source(33);
  Ticket a, b;
  Q4T_CHECK(pool.Open(0, 64, 0, &a) && pool.Restore(0, 33, origin));
  Q4T_CHECK(pool.Open(1, 64, 0, &b) && pool.Restore(1, 33, origin));
  Q4T_CHECK(!pool.Get().shared && pool.Reset(1));
  Q4T_CHECK(!pool.Seal(0, Source(33)));
  Q4T_CHECK(!pool.Write(0, 0, 1));
  Q4T_CHECK(pool.Seal(0, origin) && !pool.Seal(0, origin));
  for (int i = 0; i < 5; ++i) {
    auto other = origin;
    if (i == 0) other.tenant += "-B";
    if (i == 1) other.key += "-different";
    if (i == 2) other = Source(33);
    if (i == 3) other.draft = false;
    if (i == 4) other.prefix = 32;
    Q4T_CHECK(pool.Restore(1, other.prefix, other) && pool.Get().shared == 0);
    Q4T_CHECK(pool.Reset(1));
  }
  Q4T_CHECK(pool.Restore(1, 33, origin) && pool.Seal(1, origin));
  Q4T_CHECK(pool.Get().live == 4 && pool.Get().logical == 6);
  View src, dest;
  Q4T_CHECK(pool.Snapshot(0, 11, 33, &src) && pool.Snapshot(1, 11, 33, &dest));
  Q4T_CHECK(src.pages[0] == dest.pages[0] && src.pages[1] == dest.pages[1]);
  Q4T_CHECK(src.pages[2] != dest.pages[2]);
  device.fail_after = 0;
  Q4T_CHECK(!pool.Write(1, 31, 32) && pool.Get().live == 4);
  device.fail_after = -1;
  Q4T_CHECK(pool.Write(1, 31, 32) && pool.Snapshot(1, 11, 32, &dest));
  Q4T_CHECK(pool.Get().cow == 1 && src.pages[1] != dest.pages[1]);
  Q4T_CHECK(!std::memcmp(src.pages[1].get(), dest.pages[1].get(), kBytes));
  dest.pages[1].get()[kBytes - 1] = std::byte{9};
  Q4T_CHECK(src.pages[1].get()[kBytes - 1] == std::byte{0x42});
  Q4T_CHECK(pool.Close(a) && pool.Get().live == 2);
  Q4T_CHECK(dest.pages[0].get()[0] == std::byte{0x42});
  Q4T_CHECK(pool.Write(1, 0, 1) && pool.Get().live == 1);
  Q4T_CHECK(pool.Write(1, 1, 2));
  Q4T_CHECK(pool.Close(b) && !pool.Get().live);
  return true;
}

Q4T_TEST(d2_session_cache_real_round_trip) {
  std::string dir = std::string(std::getenv("TMPDIR")) + "/cache-XXXXXX";
  Q4T_CHECK(mkdtemp(dir.data()));
  struct Remove {
    std::string path;
    ~Remove() { rmdir(path.c_str()); }
  } remove{dir};
  const auto active = [] { return false; };
  size_t copied = 0;
  const auto copy = [&](void* host, void* state, size_t bytes, bool restore) {
    std::memcpy(restore ? state : host, restore ? host : state, bytes);
    copied += bytes;
    return Status{};
  };
  for (bool incremental : {false, true}) {
    SessionCache cache(IsolatedWorkerDomain::kPrefixCache);
    auto ready = cache.Open(dir, 1, 96 << 20, incremental);
    if (!ready) std::printf("cache open %s\n", ready.message().c_str());
    Q4T_CHECK(ready);
    Host device;
    Pool pool(device, kSlots, 12);
    Ticket tickets[3];
    for (int i = 0; i < 3; ++i) Q4T_CHECK(pool.Open(i, 64, 0, tickets + i));
    const auto ranges = [&](int id) {
      std::vector<SessionRange> result;
      for (int l = 0; l < kLayers; ++l) {
        View view;
        if (!pool.Snapshot(id, l, 33, &view)) std::abort();
        result.push_back(
            {view.pages.front().get() + l * kLayerBytes, view.length, view});
      }
      return result;
    };
    Q4T_CHECK(pool.Write(0, 0, 33));
    auto original = ranges(0);
    for (int l = 0; l < kLayers; ++l) {
      for (int p = 0; p < 33; ++p) {
        auto* dst = original[l].target.pages[p / kRows].get() +
                    kLayerBytes * l + (p % kRows) * kRowBytes;
        for (size_t j = 0; j < kRowBytes; ++j)
          dst[j] = std::byte((113 * l + 43 * p + j) % 251);
      }
    }
    std::vector<int32_t> tokens(34, 7);
    const std::string key = "tenant-A:prefix";
    Q4T_CHECK(cache.AcquireNew(key));
    Q4T_CHECK(cache.Save(key, tokens, original, copy, active, 91));
    cache.Release(key, true);
    Q4T_CHECK(!cache.LeasedRevision(key));
    std::string found;
    Q4T_CHECK(!cache.MatchShared("tenant-B", tokens, &found));
    tokens[2] = 3;
    Q4T_CHECK(!cache.MatchShared("tenant-A", tokens, &found));
    tokens[2] = 7;
    tokens.back() = 9;  // Pending shifted draft is corrected independently.
    Q4T_CHECK(
        !cache.MatchShared("tenant-A", tokens, &found, SessionLayout::kTarget));
    std::shared_ptr<const Revision> prior;
    for (int id : {1, 2}) {
      Q4T_CHECK(cache.MatchShared("tenant-A", tokens, &found) == 33);
      Origin from{cache.LeasedRevision(found), "tenant-A", found, 33, true};
      Q4T_CHECK(from.Valid() && pool.Restore(id, 33, from));
      if (id == 1) prior = from.revision;
      Q4T_CHECK(prior == from.revision);
      int32_t d0 = -1, pending = -1;
      copied = 0;
      auto dest = ranges(id);
      Q4T_CHECK(cache.Restore(found, dest, copy, active, &d0, &pending));
      Q4T_CHECK(d0 == 91 && pending == 7 && pending != tokens.back());
      Q4T_CHECK(pool.Seal(id, from));
      cache.Release(found, true);
      Q4T_CHECK(copied == (id == 1 ? 33 : 1) * kLayers * kRowBytes);
      for (int l = 0; l < kLayers; ++l) {
        const size_t bytes = 33 * kRowBytes;
        std::vector<std::byte> first(bytes), next(bytes);
        Q4T_CHECK(
            original[l].target.Transfer(first.data(), 0, bytes, false, copy));
        Q4T_CHECK(dest[l].target.Transfer(next.data(), 0, bytes, false, copy));
        Q4T_CHECK(next == first);
        Q4T_CHECK(!dest[l].target.Transfer(next.data(), 1, bytes, true, copy));
      }
    }
    Q4T_CHECK(pool.Get().shared == 2 && pool.Get().live == 7);
    // Replace the very same key, tokens and layout. Incremental storage may
    // reuse the file. The replacement must always get a new page identity.
    Q4T_CHECK(cache.MatchShared("tenant-A", tokens, &found) == 33);
    Q4T_CHECK(cache.Restore(found, original, copy, active, nullptr));
    tokens.back() = 7;
    Q4T_CHECK(cache.Save(found, tokens, original, copy, active, 92));
    cache.Release(found, true);
    Q4T_CHECK(cache.MatchShared("tenant-A", tokens, &found) == 33);
    Origin next{cache.LeasedRevision(found), "tenant-A", found, 33, true};
    Q4T_CHECK(next.Valid() && next.revision != prior);
    if (incremental) Q4T_CHECK(next.revision->file == prior->file);
    Q4T_CHECK(pool.Reset(0) && pool.Restore(0, 33, next));
    Q4T_CHECK(pool.Get().shared == 2 && pool.Get().live == 7);
    int32_t d0 = -1;
    Q4T_CHECK(cache.Restore(found, ranges(0), copy, active, &d0));
    Q4T_CHECK(d0 == 92 && pool.Seal(0, next));
    cache.Release(found, true);
    for (auto t : tickets) Q4T_CHECK(pool.Close(t));
    Q4T_CHECK(device.touched == device.returned);
    std::printf(
        "cache incremental=%d rows=33 layers=12 restored=811008 "
        "second_copy=24576 pending=7 actual_next=9\n",
        incremental);
  }
  return true;
}

io::Json Read(const std::string& file) {
  std::ifstream stream("docs/evidence/hkv-1653/" + file);
  io::Json value;
  if (!io::ParseJson({std::istreambuf_iterator<char>(stream), {}}, &value))
    std::abort();
  return value;
}

Q4T_TEST(d2_recorded_qsa_addresses) {
  const auto rows = Read("rows.json");
  Q4T_CHECK(rows.array.size() == 2);
  for (const auto& row : rows.array) {
    const auto& h = row.GetArray("header")->array;
    const int last = h[3].AsInt();
    std::vector<int32_t> order;
    for (auto& g : row.GetArray("ordered_group_ids")->array)
      for (int j = 0; j < 4; ++j) order.push_back(g.AsInt() * 4 + j);
    for (int p = 4 * h[0].AsInt(); p <= last; ++p) order.push_back(p);
    Q4T_CHECK(order.size() == size_t(h[2].AsInt()));
    auto hash = trace::Sha256({reinterpret_cast<uint8_t*>(order.data()),
                               order.size() * sizeof(int32_t)});
    Q4T_CHECK(trace::HexDigest(hash) == row.GetString("selection_sha256"));
    // Materialize only selected pages for the host address comparison.
    // The engine itself maps every page through the current position.
    std::vector<uintptr_t> table(Pages(last + 1));
    std::vector<int> pt(last + 1);
    std::vector<std::unique_ptr<uint16_t[]>> data;
    for (const int p : order) {
      Q4T_CHECK(p >= 0 && p <= last);
      pt[p] = p / kRows;
      if (!table[p / kRows]) {
        auto page = std::make_unique<uint16_t[]>(kLayerBytes / 2);
        table[p / kRows] = reinterpret_cast<uintptr_t>(page.get());
        data.push_back(std::move(page));
      }
      for (int j = 0; j < 1024; ++j)
        reinterpret_cast<uint16_t*>(table[p / kRows])[(p % 16) * 1024 + j] =
            static_cast<uint16_t>(p * 37 + j * 91);
    }
    uint16_t marker = 0;
    for (int p : order) {
      int slot, fixed;
      auto* base =
          Resolve(static_cast<uint16_t*>(nullptr),
                  reinterpret_cast<const int*>(table.data()), p, &slot);
      Q4T_CHECK(Resolve(&marker, pt.data(), p, &fixed) == &marker);
      Q4T_CHECK(fixed == p && slot == fixed % kRows);
      for (int j = 0; j < 1024; ++j)
        Q4T_CHECK(base[slot * 1024 + j] ==
                  static_cast<uint16_t>(fixed * 37 + j * 91));
    }
    std::printf("qsa last=%d count=%zu pages=%zu fixture_bytes=%zu\n", last,
                order.size(), data.size(), order.size() * kRowBytes);
  }
  return true;
}

Q4T_TEST(d2_http_ledger) {
  std::printf(
      "columns,group,scenario,share,fixed_B,parent_B,logical_children_B,"
      "unique_children_B,transaction_peak_B,reserved_children_B,"
      "released_cumulative_B\n");
  const auto http = Read("raw/http.json");
  const auto& mixed = http.GetArray("mixed")->array;
  Q4T_CHECK(mixed.size() == 8);
  ServerOptions opts;
  opts.model_dir = "/unused";
  const std::vector<std::string_view> args{"--max-seq",
                                           "4",
                                           "--max-len",
                                           "208896",
                                           "--max-prefill",
                                           "2048",
                                           "--seq-capacities",
                                           "208896,65536,65536,65536",
                                           "--prefix-cache-checkpoints",
                                           "8192,32768",
                                           "--prefix-cache-dir",
                                           std::getenv("TMPDIR")};
  Q4T_CHECK(ParseServerOptions(args, &opts));
  Q4T_CHECK(!opts.no_mtp && opts.mtp_k == 3 && opts.seq_capacities.size() == 4);
  auto plain = args;
  plain.push_back("--no-mtp");
  ServerOptions off;
  off.model_dir = "/unused";
  Q4T_CHECK(ParseServerOptions(plain, &off) && off.no_mtp &&
            opts.seq_capacities == off.seq_capacities);
  plain[7] = "208896,65535,65536,65536";
  Q4T_CHECK(!ParseServerOptions(plain, &off));
  const auto& slots = opts.seq_capacities;
  const auto capacity = runtime::SequencePoolTokens(slots, slots[0], 4);
  for (const auto& row : mixed) {
    const auto& inputs = row.GetArray("inputs")->array;
    const auto& outputs = row.GetArray("outputs")->array;
    auto from = Source(row.GetArray("cached")->array.at(1).AsInt());
    for (const bool share : {false, true}) {
      Ledger ledger;
      Pool pool(ledger, slots, Pages(capacity));
      std::array<bool, 4> free{true, true, true, true};
      Ticket requests[4];
      size_t parent = 0;
      for (int i = 0; i < 4; ++i) {
        size_t n = inputs.at(i).AsInt() + outputs.at(i).AsInt();
        int slot = runtime::SelectSequenceSlot(slots, slots[0], free, n);
        Q4T_CHECK(slot == i);
        free[slot] = false;
        Q4T_CHECK(pool.Open(slot, n, 4, requests + i));
        size_t prefix = row.GetArray("cached")->array.at(i).AsInt();
        if (prefix) {
          Q4T_CHECK(prefix == size_t(from.prefix));
          Q4T_CHECK(pool.Restore(slot, prefix, share ? from : Origin{}));
          if (share) Q4T_CHECK(pool.Seal(slot, from));
        }
        Q4T_CHECK(pool.Write(slot, prefix, n));
        if (!i) {
          parent = pool.Get().live * kBytes;
          Q4T_CHECK(pool.Close(requests[0]));
          free[0] = true;
        }
      }
      const auto stats = pool.Get();
      for (int i = 1; i < 4; ++i) Q4T_CHECK(pool.Close(requests[i]));
      Q4T_CHECK(!pool.Get().live && !pool.Get().reserved &&
                pool.Get().allocated == pool.Get().released);
      std::printf("ledger,%s,%s,%d,%zu,%zu,%zu,%zu,%zu,%zu,%zu\n",
                  row.GetString("group").c_str(),
                  row.GetString("scenario").c_str(), share,
                  Pages(capacity) * kBytes, parent, stats.logical * kBytes,
                  stats.live * kBytes, stats.peak * kBytes,
                  stats.reserved * kBytes, pool.Get().released * kBytes);
    }
  }
  Ledger ledger;
  constexpr int single[] = {262144};
  Pool full(ledger, single, Pages(single[0]));
  Ticket ticket;
  Q4T_CHECK(full.Open(0, 262144, 4, &ticket) && full.Write(0, 0, 262144));
  Q4T_CHECK(full.Get().live * kBytes == size_t{6} << 30);
  Q4T_CHECK(full.Close(ticket) && !full.Get().live);
  std::printf(
      "single_full_model fixed_B=6442450944 peak_B=6442450944 saved_B=0\n");
  return true;
}
}  // namespace
