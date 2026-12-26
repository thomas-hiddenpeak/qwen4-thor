# Managed launch observations on Thor

Issue #1610, L2, 2026-12-26. Source library only. The shipping binaries
are unchanged because the production managed owner still needs to call
this path. The registered rev796 service stayed STOPPED. No model started.

## Contract

The launch owner supplies the independent service ownership check and
the selected resource installation, or explicitly selects host-only
operation. The controller verifies its inherited lease and recovery marker.
It polls one same-image NVML worker with a 1.5 second deadline. Only an
idle result less than two seconds old, measured from dispatch, can pass.
A timed-out reader retains its slot until its actual exit. Denial and
shutdown continue to reap it. A positive device failure goes to the
Guardian even when observed late. A lost observation cannot quarantine a
model or initiate recovery.

For a bound installation the independent resource reader must have
finished. The profile, service, boot, memory and task limits are checked.
A missing observation never selects host-only operation. The controller
checks the backend and operations listener addresses on loopback.
The backend still has to bind them at startup. These checks extend through
the final exec barrier. A separate recovery decision and Guardian permit
remain mandatory for a CUDA probe.

## Evidence

* Twenty-five [isolated checks](guards.json) included late idle, late fault,
  worker error, timeout, cancellation, both port conflicts, a missing
  resource domain, a foreign service and a recovery marker placed after
  child registration. The registered test child received EOF. A confirmed
  device failure invalidated an outstanding grant. Losing and regaining
  visibility reused a single grant and the original policy bytes.
* One real idle NVML reading used the inherited exclusive development
  lease. The outside monitor completed three queries and released the
  lease. The test used an isolated rev796 publication, synthetic memory
  headroom and simulated Guardian replies. The parent denied both launch
  memory requests. The test child cannot execute an engine. The fixture
  was subsequently extended with the CPU restoration and retired-probe
  cases. The device reading was taken at b0d8866aa. The subsequent changes
  to post-fault probe renewal were exercised on CPU. Both adapter
  identities are recorded [here](device.json).
* Thirteen [preflight cases](../native-managed-preflight-20261226/README.md)
  and seventeen [probe cases](probe.json) matched their previous results.
  The original machine sample in preflight again waited below both floors.
  All five direct ELF checks passed. The original 42 paths were unchanged.
  A first local probe fixture was copied with mode 0775. The exec barrier
  rejected the writable file. Restoring the original 0755 mode allowed
  the cases to run. A first isolated Python invocation needed its explicit
  test module path. Both corrections were confined to the test setup.
* No cgroup installation, cold-device fallback, post-activation recovery,
  production controller dispatch or package replacement was attempted.
  A positive bound-domain launch and continuous operation still need
  integrated owner evidence. R07 remains deferred. Revert the source merge
  for rollback. No change to the persistent format or installed pair.

## Reproduction

Configure tests/managed_generation with the approved compiler and
Q4T_TEST_NVML_INCLUDE_DIR pointing to the CUDA toolkit include directory.
Build managed_preflight and session_probe and use the same four arguments as
[the preflight fixture](../native-managed-preflight-20261226/README.md)
with tests/managed_generation/launch_guard_contract.py. Use fresh scratch
directories below .q4t-work for each invocation. The default cases use
CPU peers. Run the final --device form only under gpu_exclusive.py with
--nvml-session and --inherit-lease. Use the [probe procedure](../native-managed-probe-20261226/README.md)
for the CPU probes. Run verify.py here for the offline comparison.


## Independent review correction

The initial attempt relied on the same two-second observation before and
after a permit exchange and a helper with a five-second deadline. A CPU
fixture delayed the exchange or a successful helper by 2.1 seconds.
The initial code spent the permit without running the helper in the first
case and lost the successful receipt in the second.

The controller now keeps the verified file descriptor and one permitted
or completed attempt in memory. At both boundaries it rechecks independent
authority, invalidates the old device and resource samples and polls for
new ones. An intermediate state cannot authorize a model or repeat the
helper. Before proceeding the controller rechecks the original inode, the
lease, the profile and the publication. No wait extends the observation
deadline. The state cannot be reconstructed by another controller.

The five new cases seed an already retired generation only in the manual
test build. Each reached exactly one permit and one execution of the CPU
substitute. Both 2.1-second cases and loss followed by recovery of the
new observation led to one simulated model grant. Withdrawal withheld
the grant. Replacing the helper with a byte-identical file after its
execution entered identity quarantine. The original 17 cases also passed
through the independent full Guardian retirement fixture. No further
device observation or model execution was needed for the correction.


Re-review found a second expiry window during the last read before
executing the helper or validating its result. Both 2.1-second delays
reproduced the loss on 181a1f909. The resumed operation now retains its
phase across another failed observation if independent authority remains
valid. Explicit withdrawal during this check is latched for the step.
Both additional scenarios reached one probe permit, one CPU execution
and one simulated model grant after four device observations. Synchronous
defer and post-probe refusals still passed in the 17-case regression.
