# Managed client usage on Thor

[Issue #1584](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1584)
covers the original v28 client-usage journal and its private I/O worker.
The source CLI exposes [read-only inspection](../../SERVE_ACCESS.md#源码版托管用量核验).
The registered manager still owns running model handoff and traffic admission.

## Recovery contract

Only a durable begin for the current owner can consume the immediately
preceding sealed generation. Same-boot recovery preserves both windows.
A reboot preserves lifetime totals and clears online and batch windows
using the new durable activation time. Skipped, unsealed or uncertain
predecessors cannot supply a window. The worker uses a dedicated abstract
socket claim, an independent restart budget and the original journal
lock. A missing marker, replaced root, pending conflict or unavailable
reader cannot authorize a reset.

If no durable answer is available after five seconds, the controller
prepares an unknown plan. Both unknown and cross-boot plans wait until
the deadline supplied by Guardian. A late reply cannot replace an offered
payload. The private worker never signals a model. A frozen snapshot needs
its matching durable receipt before the controller can report a seal.

## Review corrections

A prior writer may supply its own transaction UUID. The first candidate
rejected that valid history. Recovery now preserves the supplied UUID and
checks the exact receipt chain and fingerprint. New commands still derive
the same UUIDv5 as the original usage worker. One fixture initially expected
a new derived ID on replay and was corrected to require the original bytes.

A future activation timestamp could previously prevent any plan from being
offered. An unusable activation now follows the same timeout and full
conservative deadline as a missing reply. The tests wait for acknowledgement
by the parent before jumping the simulated clock. Both defects were
reproduced on the original PR. The additional changes are confined to the
usage family and reuse the earlier results for other journal families.

## Evidence and reproduction

The [device receipt](device.json) records the installed empty ledger,
five CLI cases and 36 unchanged file and link identities at STOPPED rev796.
The five direct ELF checks passed on a Release build with interpreter and
Rust traps on PATH. Dynamically loaded workers remain a separate release
concern. No installed journal was written. All populated stores in the
[ten scenarios](cases.json) are disposable fixtures.

The fixture explicitly checks 260 matches, 92 refusals and 155 changes of
durable head. This includes alternating original and C++ writers, exact
UUIDv5 receipts, both snapshot formats, 64 clients, 128 rolling receipts,
cross-version pending recovery and uncertain delivery. It uses real child
processes with controlled observation times. The first signal harness
assumed a kernel children list unavailable here. The corrected harness
checks the owned child through the project's process reader and signals
only its pidfd. Neither the test adapter nor the clock controls are in
the product. Shared code also passed the selection, live capacity, outer,
custody and deployment fixtures.

On Thor build the standalone program per the [project guide](../../../README.md).
Then run the host fixture in a private workspace. Python is the historical
writer and comparison driver. The C++ worker has no interpreter dependency.

```sh
d=.q4t-work/managed-usage-host
cmake -S tests/native_service_host -B "$d" -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build "$d" --target managed_usage_contracts --parallel 6
python3 -IB tests/native_service_host/managed_usage_contract.py \
  "$d/managed_usage_contracts" .q4t-work/dev-build/q4t
python3 -IB docs/evidence/native-managed-usage-20261225/verify.py
```

Revert the source change to remove the inspector. Keep every existing
usage directory, marker and receipt with its service. The original
controller can recover the same durable format. Active model freeze,
restore acknowledgements and the actual deployment switch still require
integration under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
