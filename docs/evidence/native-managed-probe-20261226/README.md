# One authorized CUDA check after managed retirement

Issue #1606, L2 on Jetson AGX Thor, 2026-12-26. This is a native controller
library change for the managed launcher in #1491. The installed rev796
service stayed STOPPED. No maintenance window or cold admission was used.

## Contract

A confirmed CUDA context fault closes admission and gives the current
Guardian a pending probe requirement. It survives controller replacement.
A retired session must pass independent live checks and hold the continuous
lease before requesting the existing one-shot permission. Guardian checks
the empty model tree, memory and lease. It charges the permit before sending
the reply. Missing monitoring alone never enters this path.

Each launch carries the path and digest of the selected package's C++
q4t-cuda-probe. Both capacities of all three package inputs were checked.
The controller matches the opened descriptor and named file before and
after authorization and again after successful execution. Only the pinned
executable runs. Its stdout goes to a private pipe. The controller maintains
heartbeats and checks the lease while waiting. A five-second execution limit
and up to one second for forced cleanup bound the helper. Retirement, an
empty child set, a single strict result of at most 4096 bytes and a zero
exit are required. Device code 214 preserves the device_failure quarantine.
Unconfirmed cleanup and identity changes have separate protective outcomes.

Success makes only a subsequent ordinary grant request eligible, identified
internally as authorize_after_probe. The Guardian requires the controller and
retired model generation that spent the permit. It still checks ordinary
launch prerequisites and submits the original v28 authorization to the
journal. The next grant clears this in-memory requirement. A replacement
controller cannot claim a previous controller's successful probe. This
mechanism is scoped to a live Guardian. Full Guardian replacement, cold
device custody, automatic scheduling and actual release installation remain
separate work.

## Evidence and reproduction

Use the [manual CPU Guardian build](../native-managed-health-20261226/README.md)
with the additional session_probe target. Use private scratch directories.
The manual root uses the real C++ Guardian, journal and gateway with a CPU
model peer. Neither the test launcher nor the CPU probe substitute is
compiled into production. The test harness uses Python only for validation.

* Run tests/managed_generation/probe_contract.py with the fixture Guardian,
  production ingress, CPU peer named peer, fresh output and session_probe.
  Seventeen CPU cases cover success and denial, duplicate keys, oversized
  and missing replies, exit status, numerical failure, timeout, operator
  stop, two preflight interruptions, identity and inode changes, injected
  ECC and a new controller after a successful probe. The initial identity
  test used a status reader that rejected any frozen state. The journal
  showed identity_invalid. The corrected test checks the exact reason,
  recovery freeze, absence of execution and final STOPPED state.
* Only the explicit --device form runs a real CUDA probe. Replace the last
  argument with the approved package directory and its independently
  trusted manifest SHA-256. Run the whole command under the repository GPU
  lease with --nvml-session and --inherit-lease. This run used a verified
  copy of the rev796 primary helper and one permit. The two model generations
  were CPU peers. Their customer usage survived retirement and stop.
  No physical device fault was induced. The helper digest in sessions.json
  identifies the executed package file. The fresh build digest in device.json
  identifies a separately compiled executable.
* Repeat the [17 session cases](../native-managed-faults-20261226/README.md)
  and the 27 original package input checks. Build tests/guardian_process_test.cpp
  with src/service/guardian_process.cpp and set Q4T_TEST_OUTPUT_DIR to a new
  scratch directory. All 19 tests passed, including output isolation.
  The five production direct ELF checks and the read-only comparison of
  42 installed paths passed. These checks do not qualify all dynamic workers.

## Review corrections

The first controller build at ca3a5f782 ran the actual package helper and
the initial fourteen CPU probe scenarios in sessions.json. Review found
that a complete ECC receipt could be discarded on a timeout, and an invalid
numeric ok flag could trigger device quarantine. Both were reproduced.
After confirmed reaping and EOF, the decoder now preserves a complete
typed CUDA 214 error even when driver teardown hangs. A late apparent
success cannot grant recovery, and an invalid flag cannot establish ECC.

The final CPU probe run in review.json covers all seventeen scenarios. The
three additional cases exercise the two defects and a stalled success.
The CUDA helper and its successful output contract did not change. The
actual device check was reused. All six freshly built executable digests
remained unchanged because the production launcher does not yet call this
controller method. The manual Guardian was relinked and its new digest is
in review.json.

Run verify.py here to compare the redacted receipts with the previous
baseline. Revert the source merge to roll back. No schema or deployment
migration is needed.
