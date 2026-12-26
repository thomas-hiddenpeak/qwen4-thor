# Resuming a managed process installation · #1614

[Operator procedure](../../SERVE_ACCESS.md#源码版托管续跑) · [Prior supervisor](../native-managed-owner-20261227/README.md)

The source build distinguishes explicit activation from resuming an existing
RUNNING decision. The latter requires both observed journal revisions, the
qualified publication, the original locks and normal admission. Cleanup
cannot authorize model work. Same-boot custody loss and resource-bound
attempts still require separate proof.

## Scoped evidence on Thor

* [CPU](cpu.json) covers 12 offline histories, five injected writer exits,
  20 process custody fixtures and 78 management calls. The first interrupted
  outer checkpoint exposed an UNKNOWN status with no readable revisions.
  Added an explicit replay command for staged writes and required an existing
  v2 service ledger. Repeated replay is idempotent. Both outer renames and
  all three role retirements now recover after an actual writer exit.
* [Device](device.json) uses the first build for two scenarios. A new
  monotonic clock origin is committed once even with no pending attempt,
  then the original 30 second cooldown elapses. The occupied backend case
  starts no model. An isolated previous attempt with three outstanding
  roles recovers into generation two and serves one authenticated Chat.
* [Journal replay build](final.json) repeats only the affected prior-boot resume on the
  stricter ledger path. Resume from STOPPED, stale revisions and a new
  resume after durable stop are all refused. The actual service remains
  stopped.
* [Review correction](stop.json) holds the real writer lock during cooldown.
  The supervisor stays present with PROTECTED status until the lock is
  released. No owner charge or model is added. The five interruption cases
  and the custody contract were repeated. All three builds passed the five
  direct link checks. No model run was needed for the stop-only correction.

The tests synthesize only the earlier boot and its journal history. The
production process reads the current boot ID itself. All mutable state and
publication links are private fixtures. The qualified v28 package supplies
the engine and ingress. The GPU runs are separately leased. No actual host
reboot, cold-device maintenance, automatic boot registration, device
publication, full release qualification, performance or soak is claimed.

## Reproduce

Use the native production build with matching sibling executables, the
approved manifest digest and a new absolute scratch directory under
`.q4t-work`. Run `tests/managed_generation/resume_contract.py` with the engine,
package directory, digest and scratch arguments. For `resume_interrupt.py`
add the path to the test-only `tests/native_service_host/custody.cpp` adapter
linked with `--wrap=renameat,--wrap=fork,--wrap=open`. The adapter exits
before each selected rename. Only the production CLI opens these journals
afterward. Use the existing custody and managed control contracts for lock
and live state checks.

For `owner_contract.py` append `cooldown`, `resume` or `stop-writer` under a single
`gpu_exclusive.py --nvml-session --inherit-lease` driver per build. Use a
fresh directory for each case. Never use the installed state as scratch.
After confirmed stop, source rollback is a first-parent revert. Preserve the
v28 journals and original management package.
