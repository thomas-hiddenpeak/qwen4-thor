# Published v28 foreground supervision · #1612

The source build can operate an existing, process-mode installation with
`q4t service managed-run`, `managed-status` and `managed-stop`. Use the
[operator procedure](../../SERVE_ACCESS.md#源码版托管前台运行) and a matched
CLI and Guardian. Only the registered engine and ingress are executed from the
approved package. The recovery-only CUDA probe is separately pinned. The
operator retains the published pair and its original management tools.

## What ran on Thor

All three successful runs used the standard native production targets, an
isolated publication with a fresh service identity, the real approved rev796
package, loopback traffic and the same read-only model. The publication
fixture creates its own links, acceptance records and journals. It has no
authority over the installed service. No fixture controller, scripted model,
Python dispatcher, nginx or systemd took part in these service trees. Python
prepared the disposable state, injected failures and verified the results.

| Receipt | Scope |
|---|---|
| [Owner](owner.json) | Pre-live-monitor build. Reject stale revisions, a different lease, duplicate options, direct private roles and a second owner. Hold on an occupied backend, lose the root, stop before retry. Replace the gateway without replacing the model. Replace the root and model after confirmed exit and cleanup. |
| [Live observation](monitor.json) | Production controller with a bounded NVML reader. Pause only its verified reader. Preserve business readiness and all four role identities during loss and recovery. Kill only the test controller and check its replacement under the same Guardian. |
| [Device](device.json) | Separate program hashes for each build, strict link checks, retained failures and read-only installed status. No run published a package. |
| [CPU](cpu.json) | Profile thresholds, acquired locks and process custody, authorization, observer timeouts, real-device error classification with simulated responses, startup exit codes and cleanup. |
| [Reviewed revision](review.json) | Fresh strict build. Repeated the control and business cases after correcting startup and owner transitions. The prior monitor run remains separate. |

The review regressions cover a profiler with a short invocation name, PLE
and CUDA faults before readiness, a positive device failure already available
when closing the reader, and a late adopted child while the recovery writer
is busy. The last case checks that the stop reaches the journal before the
last child exits, the second owner stays excluded and cleanup can finish
after the signal deadline. The CPU fixtures use short deadlines. The
production owner retains its 30 second and 5 second signal windows.

Each business sequence checks two model generations, private self-checks,
three authenticated Chat completions, token accounting, usage sealing, durable
stop, empty active roles and four released locks. The service launches a
model only after rechecking the approved capacity, host headroom, publication,
GPU lease, independent process observation, NVML and both model ports.
A missing observation during service does not authorize a model restart.

## Reproduction and limits

Build `q4t_strict_direct_links` and `q4t_cuda_probe` using the default native
configuration. Supply an explicitly approved, qualified v28 package and the
matching GPU lease path. Run `tests/managed_generation/owner_contract.py`
with the source engine path, package, manifest SHA-256, fresh absolute directory
under `.q4t-work` and mode. Use `negative` for offline cases. For `control`,
`business` and `monitor` run the whole driver under
`tools/evalscope/gpu_exclusive.py --nvml-session --inherit-lease` with a fresh
lease receipt directory. These tests intentionally signal their own role
processes. Never use an installed state directory as scratch. The source
profile and custody adapters use `tests/native_service_host`. The CPU reader
and exit fixtures use `tests/managed_generation`, including `session_probe`
and a private executable copy of `session_model` named `peer`. Avoid running
a fixture that tests the same ports alongside a real service.

The first collision fixture bound a reusable socket without listening. It
allowed a grant. The corrected listener held the model count at zero. The
first root replacement then encountered two allocation deficits. A 1 GiB
bootstrap allowance now applies before the independent engine check. Verified
archival also freed shared RAM. The successful rerun cannot attribute its
result to either change alone. Subsequent attempts to target a short-lived
reader failed on an absent procfs children file, a non-dumpable sibling and a
missed sample. The final driver inspects the exact controller's pidfds and
validates parent, image and arguments before signaling. All failed attempts
are retained separately. A CPU test first missed its helper target and a
later test hit port contention. The final run built the helper and repeated
the blocked cases with the ports free.

This is L2 evidence for the management path. No performance claim, long soak,
cold device maintenance, resource-domain entry, boot-time reconciliation of
a lost owner, release upgrade, registered rollback or public release was
tested. Source rollback uses a first-parent revert after confirmed stop.
Retain recovery history, the original manager and both installed packages.
