# Bounded resource sampling on Thor

The [operator command](../../SERVE_ACCESS.md#源码版资源组核验) now uses an
isolated C++ process. The same reader supplies a capacity monitor in the
controller harness. The owner polls a nonblocking socket and waitpid. Only
the direct child can read the installation. The child retains its result
socket and a UID and service claim. Its inherited standard streams, model
sockets, control descriptors and leases are closed before observation.

A query has two seconds to finish. The one-shot CLI allows up to 200 ms
of additional cleanup polling. Scheduler delays can extend elapsed time.
A pending kernel read retains the claim. The periodic owner retries one
second after success and five seconds after failure. It must call Close
until positive reap before using the empty-tree proof. A valid snapshot
expires after two seconds even when polling stops.

## Results

A temporary v2 installation on Thor produced two different real monotonic
timestamps. The original observer validated both native samples. The bound
monitor consumed the samples without changing the synthetic profile journal.
Both leaves were empty before removal. The CLI also passed the previous
membership, changed settings, permission and revocation cases.

The CPU fixture links a test reader in place of kernel I/O. It stopped its
own child, executed 100 responsive polls and checked contention, timeout,
retry intervals, cancellation, descriptor isolation, stale observations,
wrong bindings, dropped replies and size limits. The initial parent accepted
an incomplete reply with only type, timestamp and digest. A regression
reproduced the error. The reader now checks the full shape before caching
and the monitor independently checks the configured limits.

The seven journal groups, 1,596 decision comparisons, eight resource
comparisons, 84 refusals and eleven configuration groups passed. The
Guardian and ingress digests remained unchanged. The Release build passed
all three direct ELF checks. No GPU, model, host-wide changes or deployment.
Actual service ownership, admission, model drain, privileged installation
and qualification remain open in
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Revert the aligned program set together.

## Reproduction

```sh
b=.q4t-work/sampling-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target resource_observer_contracts profile_runtime_contracts selection_contracts native_contracts --parallel 5
"$b/resource_observer_contracts"
python3 -IB tests/native_service_host/profile_runtime_contract.py "$b/profile_runtime_contracts"
python3 -IB tests/native_service_host/profile_health_contract.py "$b/profile_runtime_contracts"
python3 -IB tests/native_service_host/resource_contract.py "$b/selection_contracts"
"$b/native_contracts" --test-models
python3 -IB docs/evidence/native-sampling-20261225/verify.py
```

The optional device test uses the same controlled administrator procedure
and disposable installation as the [first reader](../native-resource-20261225/README.md).
The additional argument runs the monitor harness inside the new service
leaf as the unprivileged test user. Review the trusted checkout first.

```sh
sudo /usr/bin/python3 -IB tests/native_service_host/resource_device.py "$q4t" "$b/profile_runtime_contracts"
```
