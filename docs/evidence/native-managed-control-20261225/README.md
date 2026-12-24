# Native control of a published managed service

[Issue #1580](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1580)
adds two C++ operator commands to the default source build. Both require
the selected package, its approved manifest hash, the original state
directory and service ID. See the [operator guide](../../SERVE_ACCESS.md#原生查询与停止登记服务).

## Evidence

The [Thor receipt](device.json) binds the programs, compatibility Guardian
and prior regressions. A read-only query against the actual rev796 installation
confirmed STOPPED, no live owner, zero pending attempts and zero active grants.
The 33 checked files and links retained their identities and contents. Only
the disposable registrations below received stop requests.

The [command results](control.json) cover direct Guardian control, an outer
owner between roots and that owner supervising a real compatibility Guardian
with CPU-only model and gateway fixtures. The C++ client ran with an empty
tool search path. Its responses contain only selected fields. A second
directory with the same service UUID could not stop the first service.
Interrupted v2 stop recovery was idempotent. Neither a lost response nor a
pending grant authorized a second live request or a claim of clean shutdown.

The first integrated trial reached the reference retirement code, where
the full bundle verifier rejected two synthetic manifests. The reference
fixture now reads those two manifests with their recorded digests and
checks each listed file. The actual client and original publication, decision,
process and journal checks run unmodified. This is a CPU control test.
Production package qualification and a live rev796 stop were outside it.

Four implementation failures were reproduced and fixed.

* The old runtime reads its deployment history with an exclusive inner
  lock at retirement. A client holding a shared inner lock across stop
  prevented that read. Live commands now keep both higher-level selection
  locks and verify journal identities, stable history and pending files
  without taking that inner lock. Offline commands keep the full lock set.
* An unfenced ledger with a pending transaction could advance before the
  service contract check rejected the request. The operator writer now
  checks the existing v2 head before resolving any pending transaction.
* Review found that the idle path assumed an initialized outer journal.
  A direct installation now works with just the original fenced ledger.
  Partial outer initialization still fails. Direct Guardian tests now cover
  installations both with and without an initialized outer journal.
* An online peer with real lock ownership reported a durable stop while the
  original ledger was RUNNING. Its claim is now separate from confirmation.
  The actual device check includes the original outer initialization file.

## Reproduce

Build the default targets and the compatibility Guardian in separate
directories. The latter is only a CPU test peer for the original protocol.
Use a normal service account with private scratch space.

```sh
d=.q4t-work/managed-control
mkdir -p "$d"
cmake --build .q4t-work/dev-build --target q4t_strict_direct_links --parallel
cmake -S tests/service_cli_host -B "$d/compat" -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build "$d/compat" --target q4t_guardian --parallel
export Q4T_GUARDIAN_BINARY="$PWD/$d/compat/q4t-guardian"
python3 -IB tests/native_service_host/managed_control_contract.py .q4t-work/dev-build/q4t "$d"
python3 -IB docs/evidence/native-managed-control-20261225/verify.py
```

Keep the installed program for managed startup and recovery. To roll back
the client, use that installation's matching tools. A completed stop remains
durable. Reverting the client must never restore a previous RUNNING ledger.
This change does not authorize startup, modify registration, replace the
installed manager or qualify a dependency-free release.
