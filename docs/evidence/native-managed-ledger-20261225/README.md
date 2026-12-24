# Managed restart journal on Thor

[Issue #1570](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1570)
covers existing installations with a private writer marker. The C++ worker
uses the original restart policy, logical clock, active tickets, last receipt,
file names, lock and checksum. The optional v2 service contract survives
updates. The writer only completes an interrupted contract upgrade from a
matching prefix. A partial grant record freezes recovery. A complete
successor must match the prior revision and digest.

The operator [check](../../SERVE_ACCESS.md#源码版托管重启账本核验)
only reads. An internal Guardian client can request the managed worker
over its private channel. Local services still select their own ledger.
The registered supervisor and original data remain in place. Deploy or
revert matching programs together. Do not transfer launch authority or
delete pending records based on this check.

## Reproduction

Use a disposable local directory on the device. No model is required.
The Python driver and old manager serve as development references only.

```sh
out=.q4t-work/managed-journal-test
cmake -S tests/native_service_host -B "$out" -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$out" --target recovery_contracts
python3 -IB tests/native_service_host/recovery_contract.py \
  "$out/recovery_contracts" "$out"
```

[Results](device.json) include both complete states and replies compared
in memory. No private snapshot, ticket, machine identity or path is
published. The first cross-boot test forgot to request RUNNING after
acknowledgement. Both implementations honored STOPPED. The corrected test
asserts this refusal before requesting RUNNING and changing the boot ID.

* The production CLI read the registered revision-zero ledger, which has
  no spent attempts. The test checked the contents, inodes and modification
  and change times of the descriptor, marker and ledger before and after.
* A private copy with a synthetic service UUID reached revision seven.
  Five transactions used the native private worker. The old store retired
  the two controller grants and verified the retained charge after stop.
  No controller or model was launched by these grant transactions.
* The host fixture links the same worker with a test parent. It exercises
  memory sampling, a suspended child, nonblocking polls, timeout using an
  advanced test deadline and confirmed reap. File tests cover a real
  pre-rename process exit and injected write, rename and sync failures.
  The five other host groups include the standalone service lifecycle.
* No GPU, reboot, physical power cut or registered package replacement.
  Activation by the managed supervisor, device authority, profile switching,
  package migration and [other dependencies](../../ARCHITECTURE.md#生产依赖边界)
  remain open under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
