# Registered version decisions at native startup

[Issue #1628](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1628)
covers admission to the current primary-only C++ owner. The installed rev796
pair uses a separate durable selection. A switch consumes the one fallback
attempt before the selected field changes. The owner now checks that decision
under a shared writer lock and rechecks the retained history before dispatch.
It cannot start the primary on a pending, completed or exhausted switch.

## Evidence

* [Device](device.json) records the native binaries, 42 existing installation
  checks and 25 version paths. Revision 327 matched the previous reader.
  The two pools contained 18 registrations. Only the active pair went through
  full qualification. All checks on the installed service were read-only.
  The service remained stopped and the fallback remained unused.
* The same build ran one private daemon with a new service ID and the approved
  primary. It returned 401 for a revoked key and 200 with the answer 42 for
  the current key. Stop sealed 87 tokens of usage, preserved one charged
  attempt and left the version journal unchanged. No installed pointer moved.
* [Fault cases](faults.json) compare six reader results to the prior contract.
  The original writer supplied synthetic faults and completion proofs. The 39
  refusals cover journal contention, binding loss, in-flight transactions,
  substituted package and receipt inputs, missing generation progress,
  recovery after exhaustion, conflicting checkpoints and attempts to restore
  spent credit. No model generation or launch debit occurred in that fixture.
  The stop and replay paths remained available.
* [CPU checks](cpu.json) include the previous qualification verifier on the
  active intent, selection and deployment regressions, and the source inventory.
  The approved automatic permit is directional. It differs from the ordinary
  stopped migration permit. Twelve argument combinations reached the missing
  resource binding and eight were refused by the parser. A combined resource
  domain and registered-cycle model run remains unverified.

## Independent review corrections

The [final build](review.json) checked the live profile journal under a
short shared lock before activation and dispatch. It revalidated the
retained service and its business decision when an outer ticket became
eligible. No extra qualification work runs while a healthy tree serves.
Each of the six comparisons and 39 refusal cases passed again. This
build served one additional authenticated Chat after the original profile
writer staged a valid successor. Inspection left both files unchanged.
The controller replayed the receipt exactly once before serving. The
installed state, prior deployment checks and version observations matched.

The isolated test in `tests/managed_generation/version_review.py` invokes
the supervisor directly. Build `version_cut.cpp` as `version_cut.so`
in the parent of the test directory. The injector never runs with a model.
It exits at the first attempted core rename with code 75 or at the outer
ticket rename with code 76. The initial build reached 75 for mismatched
profiles, an unauthorized staged migration and a changed staged receipt.
It reached 76 when the test withheld the retained decision from later
reads after activation. The first run compared the outer hash to the
wrong snapshot index. That failed harness run is retained separately.
The corrected harness confirmed all four observations. The patched owner
rejected all four with exit code 1. Both builds allowed the legal staged
profile update to reach the first rename. All test instances were stopped,
with no model or committed debit in these injected cases.

## Reproduction and limits

Use the six matching programs from a strict Thor build. Run
`tests/managed_generation/version_contract.py` with the absolute path to q4t,
a fresh private work path under `.q4t-work`, the approved registration intent
and either `checks` or `business`. For each stage wrap the entire driver in
`tools/evalscope/gpu_exclusive.py` with `--nvml-session --inherit-lease` and
a fresh output directory. The test harness alone uses the Python fixture
writers. The native processes run with no usable program search path.
The optional argument check in `tests/managed_generation/version_entry.py`
takes the resource entry binary and uses an absent binding. Run `verify.py`
to check the exported receipts offline. No device configuration is included.

The pins cover the exact rev796 service manifests, automatic compatibility
decision and original qualification. Qualification of a different build,
writing runtime switch decisions, replacing the active payload, moving
checkpoints on root changes and device-associated operations remain on
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Retain the paired manager, original programs and state. Do not revert to an
earlier primary-only owner on a registered cycle. No L3 issuance, physical
power-loss test, throughput claim or soak was performed.
