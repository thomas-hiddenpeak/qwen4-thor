# Published managed selection on Thor

Level 2, issue #1600. On 2026-12-26 the native management library read the
stopped rev796 publication. It matched descriptor revision 401, deployment
journal revision 802 and profile revision 198. The selected primary model
command and policy matched the original manager. Both the approved fallback
and retained predecessor failed selection before any run files were created.

The launcher captures the service and gateway identity, package and manifest,
publication and deployment revisions, generation and run directory identity.
A controller reopening the run checks all of them. Each attempt reads the
original capacity journal under a shared lease, checks the entire controller
snapshot and binds the actual qualified preflight decision. A pending
promotion can keep the original light profile when preflight explicitly
returns resume_light. No switch receipt is created by this read. The
session path requires its own grant and independent live checks, with a
second selection check after recording the child and before releasing exec.

## Measured boundaries

* Test scratch on tmpfs and NVMe gave the same ten results. The C++ adapter
  exercised preparation and a synchronous visitor. It rejected a substituted
  directory with identical bytes, altered gateway data at the last check,
  reuse after a lost reply, another generation and a changed migration, an invalid new target and a change during the barrier.
  The accepted case includes four incorrect reopen fields, a stale policy,
  deferral with identical credentials and command, and rejected reuse.
* The parent read five shared kernel lock records in each visit and zero at
  both returns. These cover deployment, publication and the three journal
  writers. A byte-identical replacement under a held lease and conflicting
  writers were exercised only in synthetic state.
* The original profile comparisons passed 512 matches and 205 denials across
  both schemas. Seven profile runtime scenarios passed. Independent review
  found the initial d49d41f72 returned primary during a charged promotion
  with only enough available memory for light. The original revision and review
  record remain available on PR #1601. Both schemas now select light for a
  low sample or a memory fault, and primary with sufficient memory. The deployment suite ran 14 private fixtures, 19 comparisons
  and 87 denials. Its two starts are synthetic CPU children. The original
  27 package input cases and seven CPU Guardian cases passed independently.
  All five production programs passed their direct ELF link checks.
* The registered status and access checks covered 42 paths with no changes.
  No GPU access, model start, installed writer or service transition was used.
  This does not exercise the new adapter with a real Guardian grant. The
  production launcher, device and resource preflight and runtime supervision
  must still be integrated. The existing service remains in place.

## Reproduction

Build managed_selection and managed_inputs under tests/managed_generation
using CMake, GCC 14 and Release. Use a private build under .q4t-work. With
the same stopped registration, run the following twice with separate private
scratch directories on tmpfs and NVMe. Supply the two original package
paths using device-local settings. Keep those settings private.

```bash
python3 -IB tests/managed_generation/selection_contract.py \
  "$fixture/managed_selection" "$state" "$scratch" "$fallback" "$retained"
```

Build profile_runtime_contracts, selection_contracts and custody_contracts under tests/native_service_host.
Run its profile_runtime_contract.py, selection_contract.py and deployment_contract.py with the matching
adapter and a private working directory for the latter. The [input checks](../native-managed-input-20261226/README.md)
and [session checks](../native-managed-session-20261226/README.md) use their
existing CPU drivers. Run verify.py here to check the saved receipts offline.
Revert the source change to roll back. No installed files need restoration.
