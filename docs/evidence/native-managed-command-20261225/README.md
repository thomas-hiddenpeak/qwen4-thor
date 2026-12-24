# Managed model command verification

[Issue #1582](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1582)
covers the arguments from the v28 package to the model process. The candidate
builds two plans from the qualified recovery pair and runs the current serve
parser on each. It accepts no free-form switches. The plans are internal and
the public result is still the original redacted profile binding.

The previous verifier accepted a missing client file, a zero model port,
two identical ports and an unspecified WebRTC address. Each was reproduced
on a separate input with refreshed enclosing hashes. The new verifier
rejects all four. The package reader checks private client bytes and fairness,
and the declared type, metadata digest, permissions and bytes of each optional
policy. Application-specific policy parsing stays with its engine reader.
An external SIP file is resolved by the SIP runtime when needed. Losing that
file must not block unrelated inference.

## L2 on Jetson AGX Thor

- The production build passed the five direct link checks. The build used
  the standalone configuration with interpreter and Rust traps on PATH.
  This covers direct dependencies only. Remaining runtime work is tracked
  under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
- All three [approved manifests](../native-profiles-20261224/bindings.json)
  matched the existing controller for both capacities. The comparison sorts
  switches stably, keeps alias order and checks every argument including the
  executable and each default omitted by the original manager. The v28
  argument list has no client digest switch. Preflight verifies the expected
  policy digest and any future launcher must check the observed digest
  before exposing traffic. Local launches still pass the digest switch.
- Five additional cases on disposable copies matched both commands, including synthetic
  names, recordings, SIP and six optional policy file bindings. The
  [34 negative cases](commands.json) ran on copies of the primary package.
  Each positive comparison also exercised a mismatched credential and a relative
  state directory on each capacity. The test uses a temporary rotated policy,
  performs no live policy publication and records no argument strings.
- The registered files use client policy v2. Synthetic v1, v3 and v4
  variants also exercised both plans. The original PR rejected valid v3/v4
  and accepted incomplete declarations and an optional request override.
  Reproduction against the initial candidate confirmed all five problems.
  The updated plans check the original revision and content digest. They
  reconstruct the same revision-zero startup bytes as the quota manager,
  including v4 file limits, and compare the actual per-run file against
  those bytes. The test sends ephemeral tokens over stdin. Launch plans
  preserve the 256-argument, 4096-byte argument and 65536-byte total limits.
- The 11 read-only deployment cases returned the expected results. The
  [device receipt](device.json) records 28 unchanged file and link identities,
  STOPPED rev796, the three local CTest contracts and 76 isolated status and
  stop calls. Local tests covered the shared builder before final changes
  confined to package policy verification. The managed comparisons used
  the final verifier. No model was started or installed.

## Reproduction and rollback

Use an operator-owned workspace on the device. Build the source version
using the [project instructions](../../../README.md), then supply the
approved package directory and independent manifest hash separately for
each package. Include the mutation option only for the original primary
fixture. Python runs the historical comparison in the test harness only.

```sh
d=.q4t-work/managed-model-host
cmake -S tests/native_service_host -B "$d" -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build "$d" --target managed_model_contracts native_contracts --parallel 6
ctest --test-dir "$d" -R '^(native_model_contracts|native_object_contracts|native_service_contracts)$'
python3 -IB tests/native_service_host/managed_model_contract.py \
  "$d/managed_model_contracts" .q4t-work/dev-build/q4t \
  "$package_dir" "$approved_manifest_sha256" "$d" --mutations
python3 -IB docs/evidence/native-managed-command-20261225/verify.py
```

Keep the original controller for credential rotation, runtime descriptors,
usage restoration, device admission and model supervision. The package
builder does not authorize a start. Revert the source change to restore
the previous verifier. No data conversion or device rollback is required.
