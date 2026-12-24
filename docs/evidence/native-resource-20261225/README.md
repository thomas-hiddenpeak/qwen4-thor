# Read-only native resource verification on Thor

The [operator command](../../SERVE_ACCESS.md#源码版资源组核验) reads the
root-owned v2 public installation and checks both cgroup-v2 leaves. Sampling
requires a separately pinned binding, the assigned runtime identity and
membership in the service leaf. The timestamp precedes reading the counters.
Kernel identity, delegation, limits, membership and publication are checked
again before returning data. This command holds no launch or mutation rights.

## Device result

A new CPU-only hierarchy used a 128 MiB high threshold, 256 MiB maximum and
32 tasks. Only disposable test processes entered it. The existing installer
and native verifier agreed on the installation digest and empty state. Inside
the service leaf the earlier reader accepted the native sample, including
independent host memory, cgroup memory and task counters. The old collector
and native process agreed on the limits, host total and event counters.
Byte usage and observation times can change between the two processes.

An outside sample, an incorrect digest inside, an unrelated service, invalid
arguments, a changed limit, changed permissions and a revoked publication were
refused. The installer removed the hierarchy after both leaves emptied and
retained the removal record under the test's private administration directory
in /run. The test used no model, device access or GPU lease.

Eight reference comparisons and 84 refusals passed without privileges. The
previous eleven configuration groups, two journal formats and 1,596 monitor
comparisons also passed. The Release build passed three direct ELF checks.
Only the q4t executable changed relative to the previous source build.
The Guardian retains the same system memory object and the gateway is unchanged.

## Reproduction

The unprivileged tests use a C++23 host build and Python for the legacy
reference and fixture driver.

```sh
b=.q4t-work/resource-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target selection_contracts native_contracts profile_runtime_contracts --parallel 5
python3 -IB tests/native_service_host/resource_contract.py "$b/selection_contracts"
python3 -IB tests/native_service_host/selection_contract.py "$b/selection_contracts"
python3 -IB tests/native_service_host/profile_health_contract.py "$b/profile_runtime_contracts"
"$b/native_contracts" --test-models
python3 -IB docs/evidence/native-resource-20261225/verify.py
```

The separate opt-in device check requires a trusted checkout, a native Release
build, an authorized administrator and an existing host cgroup-v2 hierarchy
with memory and pids available. Inspect the fixture before running it. It uses
the existing privileged installer for a newly named hierarchy. The native
CLI always runs as the invoking non-root user with an empty executable search
path. The test changes limits and modes only in that disposable installation.

```sh
sudo /usr/bin/python3 -IB tests/native_service_host/resource_device.py "$q4t"
```

The C++ command is a one-shot reader. The old installation authority, privileged
entry, asynchronous scheduling and production launch remain separate work in
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Restore matched binaries for rollback. The registered pair and its state
remain unchanged.

## Review correction

The first pass used a 0755 parent. Review identified a compatible installation
where the administrator permits traversal while withholding directory listing.
A 0711 parent reproduced the failure and the fixture removed the empty hierarchy.
The current implementation uses O_PATH for each directory component and retains
the regular file, ownership, mode and identity checks. The complete device test
now passes with a 0711 parent. A non-traversable or writable ancestor is rejected.
