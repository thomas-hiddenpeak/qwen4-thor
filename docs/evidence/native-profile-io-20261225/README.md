# Asynchronous profile journal on Thor

The source operator command pins the private state directory before it
reads the package. See the [operator guide](../../SERVE_ACCESS.md#源码版恢复资格核验).
The new asynchronous writer belongs to a single-threaded controller and is
exercised through an isolated host harness. It has no production write command.
It cannot authorize a model start.

## Observations

The native CLI accepted all three approved packages. Only the registered
primary matched the current private journal. The first and last reads of two
valid copies both succeeded. Substituting one directory for the other while
the process was reading the manifest failed the intervening check.

A disposable copy of the existing history used a new directory binding and
a synthetic service ID. The worker persisted a resume, a downgrade request,
another resume after reclamation, and confirmation of a simulated new
generation. The old reader verified revision 202, including the last 124
original receipts and four new ones. The registered journal at revision 198
kept its inode, metadata and digest. The installed rev796 stayed stopped.

Seven host scenarios exercised a lost commit reply, a lost resume reply, a
stopped worker, legacy claim contention, invalid and missing state, and
reselection on changed evidence. A delayed reply cannot grant credit for the
outage. A fresh observation must follow a tick after positive child reap.
A sample taken during the reap or at that tick fails the check. The first
harness expected a per-task children file absent on this Thor. The revised
harness verifies the direct child with the controller's process inspection
and sends signals through a test-owned pidfd. The two journal formats also
passed 482 matching comparisons and 175 rejection cases. Eleven model
configuration groups passed. The three direct ELF checks passed with Python
and Rust compiler lookups blocked on the build path.

## Reproduce the isolated tests

Use CMake, Ninja and a C++23 compiler on Linux. Python drives the old reference
implementation and the test harness. Neither is started by the native writer.

```sh
b=.q4t-work/profile-io-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target profile_runtime_contracts selection_contracts native_contracts --parallel 5
python3 -IB tests/native_service_host/profile_runtime_contract.py "$b/profile_runtime_contracts"
python3 -IB tests/native_service_host/selection_contract.py "$b/selection_contracts"
"$b/native_contracts" --test-models
python3 -IB docs/evidence/native-profile-io-20261225/verify.py
```

Tests against the installed packages and the cloned history require the local
operator's approved inputs. No private state or paths are included here.
The controller must own the wait status, retire its worker before shutdown,
and independently verify memory, cleanup, capacity and program identity.
Live launch control, resource observation and new qualification remain open
in [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
No GPU test, device registration or release change. Revert the matched
programs together and retain the original journal.

## Review correction

When the same worker retried a failed confirmation after 300 seconds of
lock contention, the original code allowed an immediate promotion. The
regression reproduced this before the fix. A failed response now breaks clock
continuity and preserves the same transaction. The original worker records
another resume before exposing its receipt. An immediate promotion is denied
and a fresh 300 seconds of simulated residency permits it. The old reader
agreed on the resulting revision.
