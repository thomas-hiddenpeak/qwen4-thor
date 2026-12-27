# Native repair deployment on Thor

[Issue #1632](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1632)
covers the stopped C++ operator in a source build. It can register a first
cycle, deploy a changed primary with its predecessor as the fallback and
preserve the prior recovery outcome. The existing qualification pins cover
the two directions of the rev796 pair only. The test uses these real,
different programs to exercise the transition. It establishes no new
qualification for other binaries. The v28 packages still contain legacy
manager files. No Python worker runs the new operations.

## L2 checks on 2026-12-27

- [Contract](contract.json) starts with the reverse pair in a private
  installation. The first registration matches the existing reader's inputs.
  A synthetic terminal predecessor survives the repair, rollback and return.
  Six forced exits cover bootstrap publication, the completion marker, the
  operator input digest, the publication journal, the new registration and
  the selected descriptor. Thirteen negative cases cover identity, stale
  revisions, pending state, receipt substitution and attempts to issue a
  second cycle for a retained root. Publication revisions are 2, 4, 6 and 8.
- [Capacity](capacity.json) uses a private copy of the 18 existing v28
  registration records and version head with the installation identity
  rebound. Inert historical entries fill the publication pools. No simulated
  file is used to qualify or run a payload. The operator moves one record
  from each full pool, verifies the reverse move and applies the plan again.
  A process exit during each direction requires the original operation.
  A busy lock, a valid pending RUNNING write, an active path reference
  and stale plans prevent changes. A real qualified deployment then advances
  the private version head from 327 to 328. The old plan no longer applies.
- [Business](business.json) uses a new private state and the native operator
  with an empty executable search path. Both authenticated HTTP chats return
  42 and a revoked key gets 401. The observer is replaced. Two deliberate
  gateway faults trigger a switch and then protection. Admission requires all
  three roles at generation 2. A stopped rollback and return preserve the
  terminal outcome. Usage is sealed, grants are retired and the lease closes.
- [Device](device.json) is read-only. The reference installation remains
  STOPPED at publication 796 and version 327. The plan sees 128 intents,
  32 generations and 18 registrations. All 472 inventoried paths match
  before and after. Status, access and version checks match the prior
  [device review](../native-managed-version-20261227/review.json).
  No reference record moved and no default was switched.
- [Host](cpu.json) covers selection, version and deployment contracts and
  the source inventory. Five native direct ELF checks passed without
  compiler warnings. The program hashes include the separate CUDA probe.
- [Earlier attempts](initial.json) retain the failed link caused by a
  capacity source name collision, two test setup errors and a real read-only
  refusal. One synthetic fixture claimed a completed switch with no matching
  profile migration. The other lacked its comparison list. A reference scan
  assumed private journal mode 0600 for historical release metadata.
  Sealed 0400 metadata now requires the recorded digest too. The first
  successful service run preceded the new transaction guard. The guarded
  build repeated only that affected admission path. The two business runs
  used four model starts and four successful chats in total.

## Independent review follow-up

The [first review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1633#pullrequestreview-6520477661)
identified two stopped recovery gaps. The [mount check](mounts.json)
injects a different Linux mount ID for the generation directory without
changing its device number. Both plan and apply refuse before writing.
The private archive and restore sequence passes with normal identities.
The reference device plan again finds the same 472 unchanged paths.

[Stopped replay](replay.json) checks a staged version debit and a profile
migration constructed with the original approval. A foreign request with
recomputed checksums, a wrong cycle, a foreign migration, a read-only plan
with pending work and a stale revision all fail without writes. A forced
exit before profile rename leaves the same staged bytes. Recovery publishes
those exact bytes once and preserves the original debit through repair.
Run `tests/managed_generation/repair_replay.py EXE WORK PAIR` with the same
test library and exclusive driver as below. Neither follow-up starts a model.
The business receipt remains tied to the preceding runtime build. The
follow-ups exercise stopped operations only.

## Reproduce and recover

Build the native executables in an independent directory and keep the
matching Guardian and resource tools with q4t. Run the host contracts under
`tests/native_service_host` with the selection and custody adapters. For
the manual Thor fixtures retain the two independently qualified registration
objects in a private JSON array in primary and reverse order, with their
original packages and approvals available. Use a new private work path
under `.q4t-work` for each case. Compile `tests/managed_generation/publication_cut.cpp`
as `cut.so` with `g++-14 -std=c++23 -Wall -Wextra -Werror -fPIC -shared` in
the private parent directory. Only disposable operators use this test library.
Disable core dumps for the signal tests.

Use `python3 -IB tools/evalscope/gpu_exclusive.py --output DIR --nvml-session --inherit-lease --`
around each complete driver. Run `python3 -IB tests/managed_generation/repair_contract.py EXE WORK PAIR MODE`
with `contract` or `business`. Run `python3 -IB tests/managed_generation/deployment_capacity.py EXE WORK MODE PAIR`
with `capacity` for a private fixture or `live` for the read-only plan.
The capacity fixture requires the rev796 reference registration history.
Verify these redacted results offline with `python3 -IB docs/evidence/native-repair-20261227/verify.py`.

Follow the [operator procedure](../../SERVE_ACCESS.md#原生修复登记和设备部署).
Finish interrupted operations with the original binary and identical
arguments before changing managers. Restore an archived plan only while
the original state still matches. After publication use the retained
generation and both version cycles for rollback. Keep the paired manager,
registered rev796 packages, rev794, application data and journals intact.
New package qualification, device replacement, a privileged cold start
and long-duration testing remain separate.
