// ZIP method 98, PPMd variant I. There is no serialized probability
// table. The allocation schedule, frequency updates and recovery choices
// are all part of the wire format. See the algorithm notes in the L2 report.
#include "q4t/io/zip_decode.h"

#include <algorithm>
#include <array>
#include <bitset>
#include <cstdint>
#include <cstring>
#include <memory>
#include <utility>

namespace q4t::io {
namespace {
struct Invalid {};
struct Exhausted {};
void Require(bool ok) {
  if (!ok) throw Invalid{};
}
using Id = uint32_t;
using Byte = uint8_t;

// A context occupies one unit and each symbol occupies half. Reference
// positions belong to one arena, with zero reserved for a missing link.
// Prefix bytes grow from the bottom, contexts from the top. Statistics
// grow upwards from the initial 1/8 boundary. Recycled blocks are LIFO.
class Arena {
 public:
  explicit Arena(unsigned capacity, const ZipActive& active)
      : end_(capacity + 12),
        bytes_(std::make_unique_for_overwrite<Byte[]>(end_)),
        active_(active) {}
  void Reset() {
    cursor = 12;
    ceiling_ = end_;
    floor_ = boundary = end_ - Capacity() / 96 * 84;
    free_.fill(0);
    recycled_ = delay = 0;
  }
  unsigned Capacity() const { return end_ - 12; }
  unsigned InUse() const {
    return Capacity() - (ceiling_ - floor_) - (boundary - cursor) - recycled_;
  }
  Byte& At(Id i) {
    Require(i >= 12 && i < end_);
    return bytes_[i];
  }
  template <class T = uint32_t>
  T Get(Id i) {
    Require(i >= 12 && i <= end_ - sizeof(T));
    T t;
    std::memcpy(&t, &bytes_[i], sizeof(T));
    return t;
  }
  template <class T = uint32_t>
  void Put(Id i, T value) {
    Require(i >= 12 && i <= end_ - sizeof(T));
    std::memcpy(&bytes_[i], &value, sizeof(T));
  }
  void Copy(Id dest, Id src, size_t n) {
    Require(n <= end_ && src <= end_ - n && dest <= end_ - n);
    std::memmove(&bytes_[dest], &bytes_[src], n);
  }
  Id Context() {
    if (ceiling_ > floor_) return ceiling_ -= 12;
    return Allocate(1);
  }
  Id Allocate(unsigned units) {
    unsigned n = Rounded(units);
    if (free_[n]) return Take(n);
    if (ceiling_ - floor_ >= 12 * n)
      return std::exchange(floor_, floor_ + 12 * n);
    if (!delay) {
      Coalesce();
      if (free_[n]) return Take(n);
    }
    for (unsigned j = n + 1; j <= 128; ++j) {
      if (!free_[j]) continue;
      Id start = Take(j);
      Split(start + 12 * n, j - n);
      return start;
    }
    --delay;
    if (boundary - cursor <= 12 * n) throw Exhausted{};
    return boundary -= 12 * n;
  }
  Id Resize(Id old, unsigned count, unsigned next) {
    const unsigned n = Rounded(count), m = Rounded(next);
    if (n == m) return old;
    if (m < n && !free_[m]) {
      Split(old + 12 * m, n - m);
      return old;
    }
    auto place = Allocate(m);
    Copy(place, old, 12 * std::min(count, next));
    Give(old, n);
    return place;
  }
  void Give(Id start, unsigned units, bool join = false) {
    const unsigned n = Rounded(units);
    if (join && start == boundary) {
      boundary += 12 * n;
      return;
    }
    Put(start, UINT32_MAX);
    Put(start + 4, free_[n]);
    Put(start + 8, n);
    free_[n] = start;
    recycled_ += n * 12;
  }
  Id Relocate(Id old, unsigned count) {
    unsigned n = Rounded(count);
    if (old - boundary > 16384 || old > free_[n]) return old;
    auto copy = Take(n);
    Copy(copy, old, count * 12);
    Give(old, n, true);
    return copy;
  }
  void ReclaimPrefix() {
    while ((boundary != floor_ || ceiling_ == floor_) &&
           Get(boundary) == UINT32_MAX) {
      unsigned n = Get(boundary + 8);
      Require(n && n <= 128);
      boundary += 12 * n;
      recycled_ -= 12 * n;
    }
    for (auto& head : free_) {
      Id prev = 0;
      for (Id p = head; p; p = Get(p + 4)) {
        Poll();
        if (p >= boundary)
          prev = p;
        else if (!prev)
          head = Get(p + 4);
        else
          Put(prev + 4, Get(p + 4));
      }
    }
  }
  void Poll() {
    if (!(++steps_ & 8191)) Require(!active_ || active_());
  }
  Id cursor = 0, boundary = 0;
  unsigned delay = 0;

 private:
  static unsigned Rounded(unsigned n) {
    Require(n && n <= 128);
    const unsigned interval = n <= 4 ? 1 : n <= 12 ? 2 : n <= 24 ? 3 : 4;
    return (n + interval - 1) / interval * interval;
  }
  Id Take(unsigned n) {
    Id p = free_[n];
    free_[n] = Get(p + 4);
    recycled_ -= 12 * n;
    return p;
  }
  void Split(Id p, unsigned count) {
    while (count > 128) {
      Give(p, 128);
      p += 128 * 12;
      count -= 128;
    }
    unsigned n = count;
    while (Rounded(n) > count) --n;
    if (n < count) Give(p + n * 12, count - n);
    Give(p, n);
  }
  void Coalesce() {
    delay = 8192;
    Id first = 0, last = 0;
    for (auto& head : free_) {
      for (Id p = std::exchange(head, 0); p; p = Get(p + 4)) {
        Poll();
        unsigned n = Get(p + 8);
        if (!n) continue;
        if (!first) first = p;
        if (last) Put(last + 4, p);
        last = p;
        for (;;) {
          Id adjacent = p + n * 12;
          if ((floor_ != ceiling_ && adjacent == floor_) ||
              Get(adjacent) != UINT32_MAX)
            break;
          unsigned m = Get(adjacent + 8);
          Require(m && m <= (end_ - adjacent) / 12);
          n += m;
          Put(adjacent + 8, 0u);
        }
        Put(p + 8, n);
      }
    }
    if (last) Put(last + 4, 0u);
    recycled_ = 0;
    while (first) {
      auto next = Get(first + 4);
      auto n = Get(first + 8);
      if (n) Split(first, n);
      first = next;
    }
  }
  const Id end_;
  std::unique_ptr<Byte[]> bytes_;
  const ZipActive& active_;
  std::array<Id, 129> free_{};
  Id floor_ = 0, ceiling_ = 0;
  unsigned recycled_ = 0, steps_ = 0;
};

class Interval {
 public:
  explicit Interval(std::string_view src) : src_(src) {
    for (unsigned i = 0; i < 4; ++i) Shift();
    Require(point_ != UINT32_MAX);
  }
  unsigned Locate(unsigned total) {
    total_ = std::min(total, width_);
    Require(total_);
    step_ = width_ / total_;
    auto pos = (point_ - base_) / step_;
    Require(pos < total_);
    return pos;
  }
  void Select(unsigned left, unsigned count) {
    Require(left < total_ && count && count <= total_ - left);
    base_ += step_ * left;
    width_ = step_ * count;
    for (;;) {
      if ((base_ >> 24) != ((base_ + width_) >> 24)) {
        if (width_ >= 32768) break;
        width_ = (-base_) & 32767;
      }
      Require(width_);
      Shift();
      base_ <<= 8;
      width_ <<= 8;
    }
  }
  void Escape(unsigned left) { Select(left, total_ - left); }
  bool Complete() const { return src_.empty() && point_ == base_; }

 private:
  void Shift() {
    Require(!src_.empty());
    point_ = (point_ << 8) | static_cast<Byte>(src_.front());
    src_.remove_prefix(1);
  }
  std::string_view src_;
  uint32_t point_ = 0, base_ = 0, width_ = UINT32_MAX, step_ = 0, total_ = 0;
};

// A context with one symbol stores the symbol in the context itself.
// Otherwise it has an ordered list and a total including escape mass.
struct Counts {
  uint16_t mass;
  Byte shift;
  Byte updates;
  unsigned Predict() {
    const unsigned prediction = mass >> shift;
    mass -= prediction;
    return std::max(1u, prediction);
  }
  void Hit() {
    if (shift < 7 && !--updates) {
      mass *= 2;
      updates = 3 << shift;
      ++shift;
    }
  }
};
struct Letter {
  Byte value;
  Byte frequency;
  Id edge;
};
constexpr Byte High(Byte b) { return b >= 64 ? 8 : 0; }
constexpr auto kGroup = [] {
  std::array<Byte, 260> result{};
  unsigned slot = 0;
  for (unsigned n = 0; n < result.size(); ++n)
    for (unsigned j = 0; j < (n <= 5 ? 1u : n - 4) && slot < result.size(); ++j)
      result[slot++] = n;
  return result;
}();

class Predictor {
 public:
  Predictor(unsigned order, unsigned capacity, unsigned mode,
            const ZipActive& active)
      : arena_(capacity, active),
        order_(order),
        prune_(mode != 0),
        initial_(-1 - static_cast<int>(std::min(12u, order))) {
    Reset();
  }
  int Next(Interval& stream) {
    std::bitset<256> seen;
    Id c = current_;
    const auto first = List(c);
    const auto count = Size(c);
    if (count == 1) {
      auto& score = Binary(c);
      auto mass = score;
      score -= (score + 32) >> 7;
      if (stream.Locate(16384) < mass) {
        stream.Select(0, mass);
        score += 128;
        hit_ = true;
        ++run_;
        if (Freq(first) < 196) ++Freq(first);
        return Advance(c, first);
      }
      stream.Escape(mass);
      constexpr Byte penalty[] = {25, 14, 9, 7, 5, 5, 4, 4,
                                  4,  3,  3, 3, 2, 2, 2, 2};
      initial_escape_ = penalty[score >> 10];
      seen.set(Symbol(first));
    } else {
      unsigned target = stream.Locate(Total(c)), left = 0;
      for (unsigned i = 0; i < count; ++i) {
        auto p = first + 6 * i;
        auto f = Freq(p);
        if (target < left + f) {
          stream.Select(left, f);
          hit_ = !i && 2 * f >= Total(c);
          run_ += hit_;
          Increase(c, p, 4);
          bool leader = i == 0;
          if (i && Freq(p) > Freq(p - 6)) {
            Swap(p, p - 6);
            p -= 6;
            leader = true;
          }
          if (leader && Freq(p) > 124) p = Rescale(c, p);
          return Advance(c, p);
        }
        left += f;
        seen.set(Symbol(p));
      }
      stream.Escape(left);
    }
    hit_ = false;
    // Back off to successively shorter contexts, excluding every symbol
    // previously offered. An escape from the root terminates the member.
    for (;;) {
      unsigned prior = Size(c);
      do {
        ++missing_;
        c = Parent(c);
        if (!c) return -1;
      } while (Size(c) == prior);
      Require(Size(c) > prior);
      auto base = List(c);
      unsigned n = Size(c), available = 0;
      for (unsigned i = 0; i < n; ++i) {
        Id p = base + 6 * i;
        if (!seen[Symbol(p)]) available += Freq(p);
      }
      auto* estimate = Estimate(c, prior);
      unsigned total = available + (estimate ? estimate->Predict() : 1);
      auto target = stream.Locate(total);
      if (target >= available) {
        stream.Escape(available);
        if (estimate) estimate->mass += total;
        for (unsigned i = 0; i < n; ++i) seen.set(Symbol(base + 6 * i));
        continue;
      }
      unsigned left = 0;
      for (unsigned i = 0; i < n; ++i) {
        Id p = base + 6 * i;
        if (seen[Symbol(p)]) continue;
        if (target < left + Freq(p)) {
          stream.Select(left, Freq(p));
          if (estimate) estimate->Hit();
          run_ = initial_;
          Increase(c, p, 4);
          if (Freq(p) > 124) p = Rescale(c, p);
          return Advance(c, p);
        }
        left += Freq(p);
      }
      throw Invalid{};
    }
  }

 private:
  Byte& Symbol(Id p) { return arena_.At(p); }
  Byte& Freq(Id p) { return arena_.At(p + 1); }
  Id Edge(Id p) { return arena_.Get(p + 2); }
  void Link(Id p, Id dest) { arena_.Put(p + 2, dest); }
  Letter Read(Id p) { return {Symbol(p), Freq(p), Edge(p)}; }
  void Write(Id p, Letter v) {
    Symbol(p) = v.value;
    Freq(p) = v.frequency;
    Link(p, v.edge);
  }
  void Swap(Id a, Id b) {
    auto t = Read(a);
    Write(a, Read(b));
    Write(b, t);
  }
  unsigned Size(Id c) { return unsigned(arena_.At(c)) + 1; }
  void SetSize(Id c, unsigned n) {
    Require(n && n <= 256);
    arena_.At(c) = n - 1;
  }
  Byte& Flags(Id c) { return arena_.At(c + 1); }
  Id Parent(Id c) { return arena_.Get(c + 8); }
  Id List(Id c) { return Size(c) == 1 ? c + 2 : arena_.Get(c + 4); }
  unsigned Total(Id c) { return arena_.Get<uint16_t>(c + 2); }
  void SetTotal(Id c, unsigned n) { arena_.Put<uint16_t>(c + 2, n); }
  void Increase(Id c, Id p, unsigned amount) {
    Freq(p) += amount;
    SetTotal(c, Total(c) + amount);
  }
  Id Lookup(Id c, Byte symbol) {
    Id p = List(c);
    for (unsigned i = 0; i < Size(c); ++i, p += 6)
      if (Symbol(p) == symbol) return p;
    throw Invalid{};
  }
  void Reset() {
    arena_.Reset();
    missing_ = order_;
    run_ = initial_;
    hit_ = false;
    current_ = arena_.Context();
    SetSize(current_, 256);
    SetTotal(current_, 257);
    Flags(current_) = 0;
    arena_.Put(current_ + 8, 0u);
    const auto list = arena_.Allocate(128);
    arena_.Put(current_ + 4, list);
    for (unsigned i = 0; i < 256; ++i)
      Write(list + 6 * i, {static_cast<Byte>(i), 1, 0});
    constexpr unsigned escape[] = {15581, 7999,  22975, 18675,
                                   25761, 23228, 26162, 24657};
    for (unsigned i = 0; i < binary_.size(); ++i) {
      const auto upper =
          std::upper_bound(kGroup.begin(), kGroup.end(), i) - kGroup.begin();
      for (unsigned j = 0; j < 64; ++j)
        binary_[i][j] = 16384 - escape[j % 8] / (upper + 1);
    }
    for (unsigned i = 0; i < estimates_.size(); ++i) {
      const auto n = std::upper_bound(kGroup.begin() + 3, kGroup.end(), i + 3) -
                     (kGroup.begin() + 3);
      estimates_[i].fill({static_cast<uint16_t>(8 * (2 * n + 5)), 3, 7});
    }
  }
  uint16_t& Binary(Id c) {
    unsigned n = Size(Parent(c));
    unsigned key = (n == 1    ? 0
                    : n == 2  ? 2
                    : n <= 11 ? 4
                              : 6) +
                   Flags(c) + hit_ + (run_ < 0 ? 32 : 0);
    Require(Freq(c + 2) && key < 64);
    unsigned row = kGroup[Freq(c + 2) - 1];
    Require(row < binary_.size());
    return binary_[row][key];
  }
  Counts* Estimate(Id c, unsigned hidden) {
    auto n = Size(c);
    if (n == 256) return nullptr;
    unsigned mask =
        Flags(c) + (Total(c) > 11 * n) + 2 * (2 * n < Size(Parent(c)) + hidden);
    unsigned row = kGroup[n + 1] - 3;
    Require(mask < 32 && row < estimates_.size());
    return &estimates_[row][mask];
  }
  static unsigned Units(unsigned n) { return (n + 1) / 2; }
  void Single(Id c, Letter letter) {
    SetSize(c, 1);
    Flags(c) = (Flags(c) & 16) | High(letter.value);
    Write(c + 2, letter);
  }
  Id Rescale(Id c, Id found) {
    const auto start = List(c);
    const auto count = Size(c);
    std::array<Letter, 256> ranked;
    unsigned escaped = Total(c), sum = 0, used = 0;
    // Promote the hit before the stable frequency sort.
    auto add = [&](Id p) {
      auto letter = Read(p);
      escaped -= letter.frequency;
      letter.frequency =
          (letter.frequency + 4 * (p == found) + (missing_ != 0)) / 2;
      if (!letter.frequency) {
        ++escaped;
        return;
      }
      sum += letter.frequency;
      unsigned index = used++;
      while (index && ranked[index - 1].frequency < letter.frequency) {
        ranked[index] = ranked[index - 1];
        --index;
      }
      ranked[index] = letter;
    };
    add(found);
    for (unsigned i = 0; i < count; ++i)
      if (start + 6 * i != found) add(start + 6 * i);
    Require(used && escaped);
    if (used == 1) {
      auto letter = ranked[0];
      letter.frequency =
          std::min(41u, (2 * letter.frequency + escaped - 1) / escaped);
      arena_.Give(start, Units(count));
      Single(c, letter);
      return c + 2;
    }
    Id base = arena_.Resize(start, Units(count), Units(used));
    for (unsigned i = 0; i < used; ++i) Write(base + 6 * i, ranked[i]);
    SetSize(c, used);
    arena_.Put(c + 4, base);
    SetTotal(c, sum + (escaped + 1) / 2);
    Flags(c) |= 4;
    return base;
  }
  enum class Learn { kPromote, kExtend, kRecover };
  Id Reinforce(Id c, Byte b, Learn kind) {
    Id p = Lookup(c, b);
    if (Size(c) == 1) {
      if (kind == Learn::kExtend) {
        if (Size(Parent(c)) == 1 && Freq(p) < 24) ++Freq(p);
      } else if (Freq(p) < 32)
        ++Freq(p);
    } else {
      if (kind == Learn::kPromote && p != List(c) && Freq(p) >= Freq(p - 6)) {
        Swap(p, p - 6);
        p -= 6;
      }
      if (Freq(p) < 115) Increase(c, p, kind == Learn::kExtend ? 1 : 2);
    }
    return p;
  }

  // Unseen successors point one byte past the prefix in the text log.
  // Materialize the suffix chain only on its next visit.
  Id Branch(Id c, Id p, Id prior, bool skip) {
    const auto prefix = Edge(p);
    const auto symbol = Symbol(p);
    std::array<Id, 17> path;
    unsigned depth = 0;
    if (!skip) path[depth++] = p;
    while (Parent(c)) {
      c = Parent(c);
      Id q = prior ? std::exchange(prior, 0)
                   : Reinforce(c, symbol, Learn::kExtend);
      if (Edge(q) != prefix) {
        c = Edge(q);
        Require(c >= arena_.boundary);
        if (!depth) return c;
        break;
      }
      Require(depth < path.size());
      path[depth++] = q;
    }
    Require(depth && prefix < arena_.cursor);
    Byte next = arena_.At(prefix);
    Byte f = Freq(List(c));
    if (Size(c) > 1) {
      unsigned hits = Freq(Lookup(c, next)) - 1;
      unsigned rest = Total(c) + 1 - Size(c) - hits;
      Require(rest);
      f = 1 + (2 * hits <= rest ? static_cast<unsigned>(5 * hits > rest)
                                : (hits + 2 * rest - 3) / rest);
    }
    while (depth) {
      Id child = arena_.Context();
      SetSize(child, 1);
      Flags(child) = High(symbol) * 2 + High(next);
      Write(child + 2, {next, f, prefix + 1});
      arena_.Put(child + 8, c);
      Link(path[--depth], child);
      c = child;
    }
    return c;
  }

  Id Backfill(Id c, Id p, Id prior) {
    const auto log = arena_.cursor;
    Id q = p;
    const bool top = c == current_;
    while (!Edge(q)) {
      Link(q, log);
      ++missing_;
      if (!Parent(c)) return c;
      c = Parent(c);
      q = prior ? std::exchange(prior, 0)
                : Reinforce(c, Symbol(p), Learn::kRecover);
    }
    if (Edge(q) <= log) {
      try {
        Link(q, Branch(c, q, 0, false));
      } catch (const Exhausted&) {
        Link(q, 0);
        throw;
      }
    }
    if (missing_ == 1 && top) {
      Link(p, Edge(q));
      --arena_.cursor;
    }
    return Edge(q);
  }

  void Append(Id c, unsigned known, unsigned residual, Letter l) {
    unsigned n = Size(c), sum = 0;
    Id base;
    if (n == 1) {
      auto old = Read(c + 2);
      old.frequency = old.frequency >= 30 ? 120 : 2 * old.frequency;
      base = arena_.Allocate(1);
      Write(base, old);
      sum = old.frequency + initial_escape_ + (known > 3);
    } else {
      base = arena_.Resize(List(c), Units(n), Units(n + 1));
      sum = Total(c) + (3 * (n - 1) + 1 < known - 1);
    }
    unsigned prediction = 2 * (sum + 6) * l.frequency;
    unsigned total = residual + sum;
    if (prediction < 6 * total) {
      l.frequency = 1 + (prediction > total) + (prediction >= 4 * total);
      sum += 4;
    } else {
      l.frequency = 4 + (prediction > 9 * total) + (prediction > 12 * total) +
                    (prediction > 15 * total);
      sum += l.frequency;
    }
    SetSize(c, n + 1);
    SetTotal(c, sum);
    Flags(c) |= High(l.value);
    arena_.Put(c + 4, base);
    Write(base + 6 * n, l);
  }
  int Advance(Id c, Id p) {
    const auto found = Read(p);
    Id next = found.edge;
    if (!missing_ && next >= arena_.boundary) {
      current_ = next;
      return found.value;
    }
    Id pending = current_;
    try {
      Id prior = 0;
      if (found.frequency < 31 && Parent(c))
        prior = Reinforce(Parent(c), found.value, Learn::kPromote);
      if (!missing_ && next) {
        try {
          current_ = Branch(c, p, prior, true);
          Link(p, current_);
        } catch (const Exhausted&) {
          Link(p, 0);
          throw;
        }
        return found.value;
      }
      arena_.At(arena_.cursor++) = found.value;
      if (arena_.cursor >= arena_.boundary) throw Exhausted{};
      Id dest = arena_.cursor;
      if (!next)
        next = Backfill(c, p, prior);
      else if (next < arena_.boundary)
        next = Branch(c, p, prior, false);
      Require(missing_ && next >= arena_.boundary);
      if (!--missing_) {
        dest = next;
        if (current_ != c) --arena_.cursor;
      }
      if (pending != c) {
        unsigned residual = Total(c) + 1 - Size(c) - found.frequency;
        for (; pending != c; pending = Parent(pending))
          Append(pending, Size(c), residual,
                 {found.value, found.frequency, dest});
      }
      current_ = next;
    } catch (const Exhausted&) {
      Restore(pending, c);
    }
    return found.value;
  }
  // Reduce a list in place. Discarded symbols contribute to the escape
  // estimate, so the old total is used until the last frequency is read.
  void Reduce(Id c, unsigned keep, bool halve, bool undo = false) {
    Id list = List(c);
    unsigned old = Units(Size(c));
    if (!keep) {
      arena_.Give(list, old);
      arena_.Give(c, 1, true);
      return;
    }
    if (keep == 1) {
      auto one = Read(list);
      one.frequency = (one.frequency + 11) / 8;
      Single(c, one);
      arena_.Give(list, old, undo);
      return;
    }
    list = arena_.Resize(list, old, Units(keep));
    arena_.Put(c + 4, list);
    SetSize(c, keep);
    unsigned rest = Total(c), sum = 0;
    Flags(c) &= halve ? 20 : 16;
    for (unsigned i = 0; i < keep; ++i) {
      Id p = list + 6 * i;
      Flags(c) |= High(Symbol(p));
      rest -= Freq(p);
      Freq(p) = (Freq(p) + halve) >> halve;
      sum += Freq(p);
    }
    SetTotal(c, sum + ((rest + halve) >> halve));
  }
  // Visit only real successors, in reverse rank order. At the maximum
  // order a successor can link back into the graph. Never follow it.
  Id Trim(Id c, unsigned level) {
    arena_.Poll();
    unsigned n = Size(c);
    if (n == 1) {
      auto next = Edge(c + 2);
      if (next >= arena_.boundary) {
        next = level < order_ ? Trim(next, level + 1) : 0;
        Link(c + 2, next);
        if (next || level <= 9) return c;
      }
      arena_.Give(c, 1, true);
      return 0;
    }
    Id list = arena_.Relocate(List(c), Units(n));
    arena_.Put(c + 4, list);
    unsigned keep = n;
    for (unsigned i = n; i > 0; --i) {
      Id p = list + 6 * (i - 1);
      auto child = Edge(p);
      if (child >= arena_.boundary) {
        Link(p, level < order_ ? Trim(child, level + 1) : 0);
      } else {
        // At order zero keep all 256 symbols, including absent ones.
        Id last = list + 6 * --keep;
        Swap(last, p);
        Link(last, 0);
      }
    }
    if (level && keep < n) {
      Reduce(c, keep, keep > 1 && Total(c) > 16 * (keep - 1));
      if (!keep) return 0;
    }
    return c;
  }
  void Restore(Id pending, Id known) {
    if (!prune_) return Reset();
    arena_.cursor = 12;
    // Undo the partial extension. Contexts not yet extended require an
    // escape adjustment instead. Both nonzero selectors use cut-off in
    // the existing ZIP reader.
    for (Id c = current_; c != pending; c = Parent(c))
      Reduce(c, Size(c) - 1, false, true);
    for (Id c = pending; c != known; c = Parent(c)) {
      if (Size(c) == 1)
        Freq(c + 2) = (Freq(c + 2) + 1) / 2;
      else {
        SetTotal(c, Total(c) + 4);
        if (Total(c) > 128 + 4 * (Size(c) - 1)) Reduce(c, Size(c), true);
      }
    }
    if (arena_.InUse() < arena_.Capacity() / 2) return Reset();
    while (Parent(current_)) current_ = Parent(current_);
    for (unsigned pass = 0;; ++pass) {
      Require(pass <= order_ + 1);
      Trim(current_, 0);
      arena_.ReclaimPrefix();
      if (arena_.InUse() <= 3 * arena_.Capacity() / 4) break;
    }
    arena_.delay = 0;
    missing_ = order_;
  }
  Arena arena_;
  const unsigned order_;
  const bool prune_;
  const int initial_;
  Id current_ = 0;
  int run_ = 0;
  unsigned missing_ = 0, initial_escape_ = 0;
  bool hit_ = false;
  std::array<std::array<uint16_t, 64>, 25> binary_;
  std::array<std::array<Counts, 32>, 24> estimates_;
};
}  // namespace

ZipDecoded ReadZipPpmd(std::string_view data, size_t size,
                       const ZipActive& active, std::string* output) {
  try {
    Require(output && data.size() >= 6 && (!active || active()));
    unsigned spec =
        static_cast<Byte>(data[0]) + 256u * static_cast<Byte>(data[1]);
    unsigned order = (spec & 15) + 1;
    unsigned memory = ((spec >> 4) & 255) + 1;
    unsigned mode = spec >> 12;
    Require(order >= 2 && mode <= 2);
    Interval stream(data.substr(2));
    Predictor model(order, memory << 20, mode, active);
    std::string out;
    for (size_t i = 0; i < size; ++i) {
      if (!(i & 8191)) Require(!active || active());
      int byte = model.Next(stream);
      Require(byte >= 0);
      out.push_back(static_cast<char>(byte));
    }
    Require(model.Next(stream) == -1 && stream.Complete());
    *output = std::move(out);
    return ZipDecoded::kOk;
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
}  // namespace q4t::io
