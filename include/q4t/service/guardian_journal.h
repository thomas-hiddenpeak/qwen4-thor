// Nonblocking client for the isolated journal worker.
#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include "q4t/io/json.h"
#include "q4t/service/guardian_process.h"

namespace q4t::service {

enum class JournalState {
  kNew,
  kStarting,
  kReady,
  kBusy,
  kFrozen,
  kStopping,
  kStopped
};

// Separate instances/processes keep optional version-state failures from
// freezing the core role-authority journal.
// A managed store must be selected explicitly by the owning supervisor.
// Never infer a different store format from a missing or unreadable file.
enum class JournalDomain { kCore, kVersion, kManagedCore };

struct JournalReply {
  uint64_t sequence = 0;
  uint64_t revision = 0;
  std::string transaction_id;
  io::Json result;
};

class JournalClient {
 public:
  ~JournalClient();
  // Persistent directory initialization is a separate explicit operation.
  // Start is never retried on this object, even if the worker fails or stalls.
  Status Start(const std::string& python, const std::string& script,
               const std::string& directory, const std::string& service_id,
               int64_t now_ns, int64_t timeout_ns,
               JournalDomain domain = JournalDomain::kCore,
               bool observe_memory = false, bool native_core = false,
               int instance_fd = -1);
  // The independent channel carries observations only. Its loss cannot
  // freeze the role-authority journal. All reads here are nonblocking.
  void PollMemory(uint64_t critical_mib = 0);
  // A positive signal requires an uninterrupted sequence of actual samples.
  bool CriticalPressure(int64_t now_ns) const;
  std::optional<bool> MemorySafe(uint64_t floor_mib, int64_t since_ns,
                                 int64_t now_ns) const;
  int64_t MemorySampleTime() const { return memory_at_; }
  Status Submit(const std::string& operation, const io::Json& args,
                int64_t now_ns, uint64_t* sequence);
  // Tick, Submit and BeginStop contain no waits or ordinary filesystem writes.
  // A failure closes the channel and freezes new authority, not the model.
  Status Tick(int64_t now_ns);
  void BeginStop(int64_t now_ns, int64_t grace_ns);
  std::optional<JournalReply> TakeReply();
  JournalState State() const { return state_; }
  const io::Json& Snapshot() const { return snapshot_; }
  const ProcessIdentity& Worker() const { return worker_.identity; }
  int WorkerPidfd() const { return worker_.pidfd.Get(); }
  bool CleanupConfirmed() const { return reaped_; }
  const std::string& Failure() const { return failure_; }

 private:
  Status Freeze(std::string reason);
  Status Receive();
  JournalState state_ = JournalState::kNew;
  JournalDomain domain_ = JournalDomain::kCore;
  ChildProcess worker_;
  OwnedFd socket_;
  OwnedFd memory_socket_;
  int64_t memory_at_ = 0, low_since_ = 0;
  int64_t memory_required_after_ = 0;
  uint64_t total_bytes_ = 0;
  uint64_t available_bytes_ = 0;
  io::Json snapshot_;
  std::optional<JournalReply> reply_;
  std::string service_id_;
  std::string request_id_;
  std::string failure_;
  uint64_t sequence_ = 0;
  uint64_t revision_ = 0;
  int64_t timeout_ns_ = 0;
  int64_t deadline_ns_ = 0;
  int64_t cleanup_deadline_ns_ = 0;
  int64_t last_now_ns_ = 0;
  bool reaped_ = false;
  bool kill_sent_ = false;
};

}  // namespace q4t::service
