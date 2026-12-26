# Managed core fault receipts

Issue #1604, L2 on Thor, 2026-12-26. The native model launch carries two
digests computed from the approved engine binary digest, model assets,
engine settings with the selected runtime profile and cause. This matches
the original controller after profile selection. A committed model can report a
confirmed PLE or CUDA context failure once. A closed admission, unavailable
observer or operator stop alone cannot create a fault.

The session sends the existing Guardian transaction after closing admission.
A lost result cannot be retried. A terminal stop can still drain usage.
A recorded PLE incident leaves the next request subject to ordinary
preflight and the persistent ledger. Repeated faults and a full ledger
protect the service. The CUDA result requires an independent authorized
probe. The generic preflight cannot discharge that requirement. No probe
runner, restart policy override or new public launch entry is provided here.

## Checks

* Twenty-seven original package input scenarios passed. The three manifests
  yielded twelve matching digests across both profiles and both causes.
  The original journal distinguished a primary-to-light change from a
  repeated light fault. Review caught the first implementation sharing
  primary keys with light. The corrected input fixture rejected that build.
* In the isolated C++ Guardian, two generations under the same controller
  reported the same PLE incident. The second grant respected the stored
  cooldown. The second incident persisted repeated_model_fault through
  STOPPED, blocked a third launch and preserved both client totals.
  A CUDA context fault blocked a generic regrant after cleanup.
* The first CPU run exposed a missed usage seal after reporting PLE.
  Recording a fault had cleared model readiness and skipped the existing
  stop grace. The fix retains the bounded grace for an already committed,
  live managed model with a known fault. It leaves recovery and quarantine
  exclusions intact. The stop test allows zero or one recorded fault
  depending on journal timing. A second test holds the Guardian between
  sending operator_stop and signaling the controller. Before the fix the
  controller threw and skipped settlement. Both orderings now seal usage.
  The early rejection leaves zero new failures. Original failed runs are
  retained locally. No device faults were injected.
* Two disposable journals resume after acknowledgement, one with two
  unknown exits and one with sixteen existing failures. Each waits a full
  minute for the original quota window. A new PLE fault freezes recovery
  with unknown_exit_repeated or failure_history_full respectively. The
  latter leaves all sixteen entries intact. Both preserve client usage.
* The four observer cases and seven earlier session cases passed. The
  existing journal suite compared 339 transitions in 25 reference scenarios
  and exercised 167 denials. Five direct ELF checks passed. The 42 installed
  paths were unchanged and rev796 remained STOPPED. No model weights were
  loaded and no GPU or registration change was required.

## Reproduction

Use the [manual CPU Guardian setup](../native-managed-health-20261226/README.md).
Run session_contract.py with no options, with --observe-health and with
--fault-budgets. Use a separate private output per run. The last mode
requires the CPU peer and allows 200 seconds including both quota windows.
Run [package input checks](../native-managed-input-20261226/README.md)
against all three approved packages. Build recovery_contracts under
tests/native_service_host with GCC 14, then run the adjacent recovery_contract.py
with the adapter and a private scratch directory. Verify the redacted
results offline with verify.py here. Roll back by reverting the source.
No ledger migration or installed rollback is required.
