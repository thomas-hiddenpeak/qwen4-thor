# Preparing private managed service inputs on Thor

[Issue #1598](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1598)
moves gateway configuration, per-generation client credentials and command
assembly into the C++ management library. The owner must supply an approved
manifest, the actual model directory, service identifier, and open private
state and run directories. The owner retains responsibility for deployment
selection, live resource and device checks and the Guardian grant.

The builder checks both capacity receipts, verifies the private gateway
policy and ties both upstream ports to the engine. It parses the planned
configuration before publication. On restart the owner must provide the
previous gateway digest. The reconstructed input and current private file
must both match. Each model receives a fresh policy in an exclusive
generation directory. The session rejects a mismatched generation.
The launcher keeps deferred requests in memory and abandons an ambiguous
directory until the deployment owner can retire it.

## Evidence

* [Package checks](packages.json) cover the registered primary, its fallback
  and the retained predecessor. The native and reference gateway objects
  matched on all three. Each real package yielded primary and light commands
  with the same options as the original builder. The test normalizes flag
  order while preserving the order of repeated aliases. It also compares
  policy bytes using the newly issued token. The original engine arguments
  and credentials stay local.
* The 27 checks include changed gateway bytes, stale open inputs, mismatched
  package, port and service identities, changed directory bindings, duplicate
  paths, symlinks, file permissions and TLS settings. The three real packages
  use loopback without TLS. A private modified copy exercised mTLS and CRL
  configuration only. No certificate operations or network claims follow
  from that copy. Three additional positive cases checked the project NVMe
  filesystem alongside the private temporary filesystem.
* [Device checks](device.json) on Jetson AGX Thor include all 42 earlier
  command cases, parsing the original deployed gateway, 73 HTTP requests
  against CPU peers including a separate TLS test, and five direct ELF
  checks. [Seven session cases](session.json) cover the new generation
  mismatch, model replacement and the three stop races. The 42 registered
  entries checked were unchanged. Rev796 stayed STOPPED.
* The initial unprivileged publication failed before creating a name.
  Publishing a synced anonymous file through its held procfs descriptor
  worked on both filesystems without replacing an existing name.
  An intermediate reader refactor also needed a local stat declaration.
  The final builds completed without compiler warnings.

## Verification

The offline receipt check needs no private inputs.

~~~sh
python3 -IB docs/evidence/native-managed-input-20261226/verify.py
~~~

For the manual adapter, use an ordinary non-root account, the path to one
approved package and its separately retained digest. Run the cases against
test copies and disposable directories. The adapter opens the approved
package and model read-only. Its PATH contains no programs.

~~~sh
umask 077
work=$(mktemp -d .q4t-work/managed-input-XXXXXXXX)
cmake -S tests/managed_generation -B "$work/build" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$work/build" --target managed_inputs --parallel 8
python3 -IB tests/managed_generation/inputs_contract.py \
  "$work/build/managed_inputs" "$PACKAGE" "$MANIFEST_SHA256" "$work"
~~~

This L2 change adds no operator command. The session fixture still supplies
synthetic profiles and exercises the transaction path separately. No model
was started and no installed package or journal was replaced. Revert the
source change to roll back.
