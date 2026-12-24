# Native resource administration on Thor

[Operator instructions](../../SERVE_ACCESS.md#独立资源组管理) cover the
dedicated C++ executable for independent cgroup v2 installations. The
resource administrator accepts no PID or executable. The four direct ELF
checks passed. Dead sections from shared translation units initially brought
in process creation symbols. Section collection removed them and the new
import check rejected the original build. The final executable uses only
the system loader, C library and C++ runtime. The reference harness runs
the child with an unusable PATH. Python is used by the test driver.

## Results

Fifteen cases passed on new CPU domains. Both directions of record exchange,
configuration drift, authorization, live members, removal and interrupted
transitions used the existing v2 reader. The initial failures in
[device.json](device.json) cover an empty controller list returned as zero
bytes, partial first write and interruptions before that write. Explicit
init now resumes only the exact unpublished directory prefix. Unexpected
contents and missing published authority are rejected. The review also identified a path that can fit in argv but exceed the
8192-byte binding after Unicode escaping. The initial two failing path
fixtures left empty domains. Both were matched to this run and removed.
The fixture now tracks changed paths for cleanup. The program checks UTF-8
and the largest possible record before first publication and kernel work.
Malformed and oversized inputs leave no installation. A normal Chinese
directory works. Renewal also checks space for both revision increments
before a new checkpoint. A final review case reproduced exhaustion of
revision space after empty group deletion. Removal now reserves the remaining
steps at every checkpoint. All three insufficient budgets leave records and
leaves intact. An exact fit reaches the removed phase.

An active child
survived withdrawal. The fixture stopped its own child and verified both
leaves empty before removal. The original reader accepted the retained
private history. No fixture hierarchy remained.

Eight observation checks, eight comparisons and 84 denials passed. The last
preflight correction changed only the administrator binary. The hashes of
all three other programs matched the observation run. No reboot took place.
Only an isolated fixture used a synthetic prior boot ID. No GPU access,
model launch, global controller configuration or registration change.
Associated device domains, process admission, automatic profile switching
and production migration remain under
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Use the matched previous programs and retained v2 records for rollback.

## Reproduction

Run the receipt check without elevated privileges. For the separate device
test, review the checkout, test driver and executable first. Use a host with
the memory and pids controllers already enabled and an administrator who
can run the test from a non-root account via sudo.

```sh
python3 -IB docs/evidence/native-resource-admin-20261225/verify.py
b=.q4t-work/admin-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target q4t_resource_control selection_contracts --parallel 5
python3 -IB tests/native_service_host/resource_contract.py "$b/selection_contracts"
control=$(realpath "$b/q4t-resource-control")
sudo /usr/bin/python3 -IB tests/native_service_host/resource_admin_device.py "$control"
```

For the real bound observer use the
[previous reproduction](../native-sampling-20261225/README.md#reproduction)
with the matching new engine and host contracts.
