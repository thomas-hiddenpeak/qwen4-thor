#include <sys/socket.h>

#include <iostream>

#include "native_managed_progress.h"
#include "progress_packet.h"

namespace q4t::service::native::managed {
struct ProgressFixture {
  static bool Accept(Progress& p, const std::string& frame, uint64_t now) {
    if (p.Accept(frame, now)) return true;
    p.Unknown();
    return false;
  }
};
}  // namespace q4t::service::native::managed

namespace {
using namespace progress_fixture;
using managed::Progress;
using managed::ProgressFixture;
constexpr auto id = "00000000-0000-0000-0000-000000000001";
constexpr auto t = 1000 * kSecond;
int checks = 0;
void Expect(bool ok) {
  ++checks;
  if (!ok) throw std::runtime_error("progress case " + std::to_string(checks));
}
struct Peer {
  Progress p;
  OwnedFd sender;
  Peer() {
    ProcessRecord self;
    int pair[2];
    Check(ReadProcess(getpid(), &self).ok() &&
              !socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair),
          "pair");
    sender.Reset(pair[0]);
    p.Attach(OwnedFd(pair[1]), self.identity, 2, 3, SystemId("boot_id"), id);
  }
  void Send(const std::string& frame) {
    Check(send(sender.Get(), frame.data(), frame.size(), MSG_NOSIGNAL) ==
              ssize_t(frame.size()),
          "send");
  }
  bool Accept(uint64_t seq, uint64_t at, Row row) {
    return ProgressFixture::Accept(p, Packet(seq, at, 2, 3, id, {row}), at);
  }
};

void Parsing() {
  const auto row = Delayed(t);
  const auto valid = Packet(1, t, 2, 3, id, {row});
  auto reject = [&](const std::string& v) {
    Peer peer;
    Expect(!ProgressFixture::Accept(peer.p, v, t) &&
           !peer.p.Available(t) && !peer.p.Overdue(t));
  };
  for (int i : {0, 7, 32, 40, 48, 56, 64, 72, 80, 88, 112, 148}) {
    auto wrong = valid;
    ++wrong[i];
    reject(wrong);
  }
  reject(valid.substr(0, 182));
  reject(valid.substr(0, valid.size() - 1));
  reject(valid + "x");
  reject(Packet(1, t, 2, 3, id, {row, row}));
  reject(Packet(1, t + 1, 2, 3, id, {row}));
  reject(Packet(1, t - 2 * kSecond - 1, 2, 3, id, {row}));
  for (auto [index, value] : std::vector<std::pair<int, uint64_t>>{
           {0, 0}, {0, UINT64_MAX}, {2, 21}, {3, 0}, {4, 11}, {5, 0},
           {6, 9}, {7, 0}, {8, t + 1}, {9, 1}, {10, 1}, {11, t + 1}}) {
    auto bad = row;
    bad[index] = value;
    reject(Packet(1, t, 2, 3, id, {bad}));
  }
  Peer peer;
  Expect(peer.Accept(1, t, row));
  Expect(!peer.Accept(1, t + 1, row));
  Expect(!peer.Accept(2, t, row));
  auto changed = row;
  ++changed[1];
  Expect(!peer.Accept(2, t + 1, changed));
  Expect(peer.Accept(3, t + 2 * kSecond, row));
  Expect(!peer.p.Overdue(t + 2 * kSecond));
  for (auto version : {'1', '2'}) {
    Peer old;
    auto frame = valid;
    frame[7] = version;
    Expect(ProgressFixture::Accept(old.p, frame, t));
  }
}

void Execution() {
  for (uint64_t work = 0; work <= 8; ++work) {
    for (uint64_t wait = 0; wait <= 10; ++wait) {
      Peer peer;
      auto row = Delayed(t);
      row[6] = work;
      row[4] = wait;
      Expect(peer.Accept(1, t, row) && !peer.p.Overdue(t));
      Expect(peer.Accept(2, t + 2 * kSecond - 1, row));
      Expect(!peer.p.Overdue(t + 2 * kSecond - 1));
      Expect(peer.Accept(3, t + 2 * kSecond, row));
      const bool eligible = work >= 3 && work <= 7 && (wait == 0 || wait == 4);
      Expect(peer.p.Overdue(t + 2 * kSecond) == eligible);
      Expect(!peer.p.Overdue(t + 4 * kSecond + 1));
    }
  }
  auto row = Delayed(t);
  row[6] = 8;
  row[2] = 10;
  row[1] = 0;
  row[8] = row[11] = t - 60 * kSecond;
  Peer loop;
  Expect(loop.Accept(1, t - 1, row) && loop.Accept(2, t, row));
  Expect(loop.Accept(3, t + 2 * kSecond - 1, row));
  Expect(!loop.p.Overdue(t + 2 * kSecond - 1));
  Expect(loop.Accept(4, t + 2 * kSecond, row) &&
         loop.p.Overdue(t + 2 * kSecond));
  for (int change = 0; change < 7; ++change) {
    Peer peer;
    auto item = Delayed(t);
    if (change == 0) item[1] = UINT64_MAX;
    Expect(peer.Accept(1, t, item));
    const auto now = t + 2 * kSecond + (change == 1);
    if (change == 2) ++item[0];
    if (change == 3) ++item[7];
    if (change == 4) ++item[9], item[10] = item[11] = now;
    if (change == 5) item[4] = 4;
    if (change == 6) item[5] = item[11] = now;
    Expect(peer.Accept(2, now, item) && !peer.p.Overdue(now));
  }
}

void Stable() {
  Peer peer;
  auto accept = [&](uint64_t n, uint64_t time, uint64_t successes) {
    return ProgressFixture::Accept(peer.p, Packet(n, time, 2, 3, id, {}, successes),
                                   time);
  };
  Expect(accept(1, t, 1));
  peer.p.Ready(t + 10);
  Expect(accept(2, t + 5, 2));
  const auto when = t + 600 * kSecond + 10;
  Expect(accept(3, when - 10, 3) && !peer.p.Stable(when));
  Expect(accept(4, when - 1, 4) && !peer.p.Stable(when - 1));
  Expect(peer.p.Stable(when));
  Expect(!peer.p.Stable(when + 2 * kSecond));
  Expect(!accept(5, when, 3) && !peer.p.Stable(when));
}

void Socket() {
  Peer peer;
  auto packet = [](uint64_t seq) { return Packet(seq, Now(), 2, 3, id, {}); };
  peer.Send(packet(1));
  peer.p.Poll();
  Expect(peer.p.Available(Now()));
  peer.Send("bad");
  peer.Send(packet(2));
  peer.p.Poll();
  Expect(!peer.p.Available(Now()));
  peer.p.Poll();
  Expect(peer.p.Available(Now()));
  for (int i = 3; i < 11; ++i) peer.Send(packet(i));
  peer.p.Poll();
  Expect(!peer.p.Available(Now()));
  peer.Send(packet(11));
  peer.p.Poll();
  Expect(peer.p.Available(Now()));
  peer.sender.Reset();
  peer.p.Poll();
  Expect(!peer.p.Available(Now()));
}
}  // namespace

int main() {
  Parsing();
  Execution();
  Stable();
  Socket();
  std::cout << "PASS progress checks " << checks << '\n';
}
