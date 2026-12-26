# Managed launch preflight

Issue #1608. L2 on Thor, 2026-12-26. Source main delivers a C++ controller
operation combining the profile reader, post-reap memory check, pinned
publication, Guardian transaction, prepared launch and final exec barrier.
The production process that supplies device and resource observations and
schedules the operation is still pending under #1491. No installation,
model execution, GPU lease or cold device test took place.

## Sequence

1. The caller provides the previously observed generation, memory floors,
   fault classification and a live guard. A missing device or resource
   prerequisite withholds new work. Outstanding worker deadlines and child
   collection continue while the guard is closed.
2. The profile worker resumes the original journal. A needed switch must be
   persisted before launch. The controller waits for the worker to leave,
   takes a newer host memory sample and uses the policy that was actually
   selected. It checks the published revision, journal contents and empty
   child set before a grant. A CUDA context failure also requires a separate
   explicit probe guard.
3. One ticket stays bound to the controller and selected capacity on
   deferred attempts. Additional guard and memory checks run while preparing
   the command and after child registration before exec. Neither a stale
   sample nor a different current target can authorize execution. The caller
   must drive Close through confirmed cleanup on cancellation or failure.

## Observations

* Thirteen cases used an isolated synthetic publication and profile store with a
  random identity, a verified copy of the primary engine and read-only
  references to the approved rev796 package. All test-only acceptance files
  were temporary. The original installed journals were never used as writers.
  The controller and profile worker were real. A private same-image parent
  supplied the simulated Guardian replies. The adapter has no model dispatch.
* Synthetic measurements exercised normal primary selection, enough memory
  for light only, a confirmed memory fault, stale and insufficient samples,
  lost guard, changed gateway input, late stop and final revocation. Each
  applicable deferred attempt kept the same ticket and credential. The
  same-image child in the barrier case saw EOF after the registration guard
  was revoked. Five locks were available after each run.
* The real host sample was below both approved floors. No grant was requested
  and no model credential was published in that case. The result is specific
  to the observation window. A reproduction with more free memory may select
  a profile and still cannot run a model through the fixture.
* The first setup used a nonconsecutive deployment revision. The original
  writer rejected it. The private setup now advances from version 1 to the
  first revision. A stopped reader initially remained stuck while the guard
  was closed. The fix continues non-starting polls and the repeated scenario
  confirmed collection before allowing another attempt.
* Review identified two additional races. A reader that revoked eligibility
  during its own call previously allowed the first profile worker to start
  or the registered test child to receive an execution permit. Both failures
  reproduced against the initial implementation. A first correction checked
  publication before sampling and missed a rename during that final read.
  The final sequence checks the live guard after sampling, verifies the
  publication and profile, then tests eligibility and sample age again.
  The initial withdrawal left no worker. Both late withdrawal and the
  gateway file rename delivered EOF to the registered test child.
* Seven profile runtime cases and ten read-only publication cases passed.
  Five production ELF checks passed. The installed 42-path comparison
  remained unchanged and rev796 was STOPPED. Earlier real model and
  [CUDA helper evidence](../native-managed-probe-20261226/README.md) cover
  their original boundaries.

## Reproduction

Use the [manual managed build](../native-managed-health-20261226/README.md)
with targets managed_preflight and managed_selection. Run
tests/managed_generation/preflight_contract.py with the absolute adapter,
approved package directory, independently pinned manifest SHA-256 and a new
directory under the repository's .q4t-work. The private registration is
removed after each case. Run the [published selection checks](../native-managed-selection-20261226/README.md)
and tests/native_service_host/profile_runtime_contract.py with the
profile_runtime_contracts target. Run verify.py here for the redacted
offline receipts. Revert the merge for source rollback. No persistent format
or installed artifact changed.
