# Native qualification of the registered v28 pair

[Issue #1634](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1634)
adds a read-only C++ operation. It derives the two ordered migration permits
and binds the fallback acceptance record and both profiles for each direction.
Registration and startup independently compare the result to reviewed hashes.
The comparison does not issue an approval. It also does not create a new
package, certify the v28 scripts as native or change the default deployment.

## L2 checks on Thor

- [Generation](generation.json) records both directions against the two
  approved registries. Swapping the inputs reverses the records. Relocating
  the fallback receipt changes its proof alone. Nine invalid invocations
  include a rehashed failed decision, identical engines and a write option.
  The first build preceded the additional live worker and outcome checks.
  Each pass left all 472 paths unchanged.
- [Policy changes](changes.json) cover both directions and 27 changes to
  permissions, resource identities, interruption coverage and profiles.
  [Host checks](cpu.json) cover selection, journal interruptions and
  deployment. Strict direct ELF checks cover five roles. They do not cover
  static, dynamic or subprocess dependencies.
- [Timing](timing.json) retains the first failure. The primary answered,
  then takeover was still pending at the fixture's 142 s deadline. There
  were 112 consecutive idle GPU samples between the programs. Available
  memory at allocation exceeded the requirement by about 0.5 GiB. The
  original trace did not capture the wait reason. After closed build copies
  were archived from shared memory, the same binary and time limit yielded
  seven idle samples and over 1 GiB of margin. This observation does not
  establish the cause of the first timeout.
- [Business](business.json) records the completed private deployment,
  observer replacement, two authorized answers of 42, revoked key rejection,
  gateway fault, takeover, repeated fault protection and stopped rollback.
  The registered installation stayed STOPPED at publication 796 and version
  327. No device rollback is required.

## Reproduction

Run `python3 -IB docs/evidence/native-release-20261227/verify.py` for the
offline receipts. On the host use the [operator invocation](../../SERVE_ACCESS.md#原生修复登记和设备部署)
with both original release paths and approved hashes. For development use
a fresh private work directory under `.q4t-work` and the GPU lease with
`--nvml-session --inherit-lease`, even for the read-only installation checks.
The drivers `tests/managed_generation/qualification_contract.py` and
`tests/managed_generation/repair_contract.py` take the native executable,
work directory and private two-entry approval array. Append `business` to the
second command. Link `qualification_changes.cpp` with the native state and
guardian libraries. Supply the model directory, each package and digest,
then both compatibility hashes. Never use the registered state as test output.
Retain both registered versions and the existing manager until a native
pair satisfies the separate integrated release gates.
