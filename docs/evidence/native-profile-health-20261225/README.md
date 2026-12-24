# Live capacity decisions in the native controller harness

The C++ monitor connects the native profile journal to a running generation's
capacity digest, readiness, host memory and optional service cgroup samples.
The monitor returns one of four actions. It can wait, queue an intent, request
a drain or queue confirmation of a new generation. Only the service owner can
act on a drain. A durable request consumes switch budget exactly once.

A primary can degrade after sustained host pressure, high usage or new reclaim
events. For a configured group, promotion requires independent recovery
intervals, distinct fresh post-receipt samples and room below the group's high
threshold for the additional startup requirement. Memory and task allocation
failures interrupt recovery. Saturation of the task limit also interrupts
recovery. Host memory and group usage are separate measurements. Their values
are never added to estimate physical RAM. A new light generation earns its
own residency. Loss of the journal or observation continuity discards credit.

## Thor results

* 1,596 per-tick decisions matched the previous controller, including both
  directions and host-only recovery. The test also covers eleven pressure
  interruptions, ten malformed or mismatched observations, generation
  changes, a stopped worker, lock contention and lost replies. Additional
  negative checks do not count toward the differential total.
* All seven journal groups and 19 previous policy tests passed. An initial
  reference invocation omitted the repository import path. An early test
  observer contended with the real writer lock. It now watches the published
  revision and calls the old reader after reconciliation.
* The test uses a real private worker, file locks, on-disk transactions and
  child reaping. Generations, resource observations and clock intervals are
  synthetic. The Release build passed the three direct ELF checks. Its three
  executable digests match the [previous build](../native-profile-io-20261225/README.md).
  The monitor is exercised in the harness and remains outside the live
  production launch path.

## Reproduction

Run from the repository root with a C++23 compiler, CMake, Ninja and Python
for the previous implementation and test driver.

```sh
b=.q4t-work/profile-health-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target profile_runtime_contracts --parallel 5
python3 -IB tests/native_service_host/profile_health_contract.py "$b/profile_runtime_contracts"
python3 -IB tests/native_service_host/profile_runtime_contract.py "$b/profile_runtime_contracts"
python3 -B -m unittest tools.serve_recovery.test_profile_controller \
  tools.serve_recovery.test_resource_memory.PressureTests
python3 -IB docs/evidence/native-profile-health-20261225/verify.py
```

The owner must authenticate the kernel domain, running process, generation
and capacity independently. The collector, production switch, launch grants
and new program qualification remain open in
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
No model launch, pressure on the host, registration change or format change.
Revert source and matched programs together.

## Review correction

A monitoring tick can receive its own promotion receipt. Its input timestamp
was obtained before receiving that reply. In the first version two samples
one nanosecond later than the old timestamp incorrectly requested a drain.
The ninth regression first reproduced that failure, then verified rejection
of both cached samples. When the tick itself consumes the reply, the next tick
sets the baseline. A later pair of samples permits the drain. The 1,596
existing decision comparisons remain unchanged.
