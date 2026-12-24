# Managed limits and generation admission

[Issue #1588](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1588)
adds a read-only operator command and the C++ controller's limits and
usage coordinator. The registered service continues to use its paired
manager. The integration test calls the new coordinator after the point
at which a private model self-check would finish.

## Contract

The reader uses the original installation binding, private writer lock,
exclusive helper address and bounded journal history. The request and
envelope hashes cover canonical JSON. The last policy receipt uses the
engine's semantic digest. The disk credential stays masked. Only a
pinned helper may reconcile a complete pending transaction. The operator
command never promotes pending state.

Each model starts with revision zero. The controller verifies the peer,
bootstrap bytes, client slots and fair queue capacity. It reads the
current durable policy and uses a compare-and-swap against the observed
revision. It checks both the semantic digest and generation-specific
wire hash before recovering usage. If a reply is lost, a new status
query can identify the intermediate revision while the next revision
is pending. An exact handoff can complete early. Conservative recovery
requires a read initiated after the Guardian deadline and another matching
model acknowledgement. A later read failure leaves live counters intact.
A successor cannot inherit a cached read.

When the model missed a v4 alignment before a v3 downgrade, the coordinator
can replay the aligned v4 and first v3 by their actual revision numbers.
Both request and policy digests must match each transaction. A file-only
alignment can be recovered from the first v3 fields. If later changes
displace those fields, use the two saved masked proposals as library
inputs or the pair retained by the same controller. Missing proof,
including an evicted required receipt, keeps the model closed. There is
no change to model validation or the 128-receipt limit. The original manager
still owns interrupted initial creation without a committed head.

## Thor L2 records

[Eighteen isolated installations](cases.json) used the original writer and
the actual C++ policy administrator, admission queue, quota accounting
and journal workers. Twenty-five CPU backend children used private sockets
with no public port. Across 161 original transactions the suite exercised
a 128-receipt rollover, pending promotion, invalid prefixes, lock and
reader contention, missing files, a regressed revision, a credential
mismatch, live quota changes with outstanding work, and a capacity
conflict during the guard. The 64-client test retained two requests and
ten settled tokens in each pool after restart. It also retained a newly
appended client's usage. All three injected reply failures left usage closed
until the policy could be verified.

[Read-only inspection](device.json) verified the two-client v3 policy at
revision 2 and STOPPED rev796. The 39 tracked file and link identities
were unchanged. The original 28 CPU contracts, nine usage handoff cases,
ten journal cases, service CLI suite and regressions for the shared
journal and helper also passed. The direct dependency audit ran on the
five candidate programs. It does not certify dynamic libraries, spawned
programs, managed launch or a release pair.

Independent review found a stale final poll and a skipped downgrade
predecessor. Both failed on the original submission. The updated suite
checks cached and in-flight reads, lost alignment acknowledgement,
altered receipts, a saved predecessor and an invalid single-step downgrade.
A further review reproduced a restart stall after another v3 revision.
The fix covers two exact successors, a cold controller using both supplied
policies, four independent corrupt hashes and a live two-revision gap.

Local harness failures are also retained in the record. The previous
ambient checker rejected a maximum policy. Building the current source
and specifying its path fixed the mismatch. A concurrent relink of a
running test executable broke its own path lookup. The service suite
ran again with a frozen executable set and unchanged hashes. A test list
line continuation error was fixed before repeating the affected cases.
Service CLI and unrelated shared-family results refer to the initial PR
build. The updated build repeated the two managed quota suites, journal
contracts, direct link audit and device inspection.

## Reproduction

Set `q4t` to the absolute path of the source build. Use an owned build
directory on Thor. Finish linking all targets before
running the cases. Python drives fixtures and reference writers only.
The new controller and backend run with PATH set to /nonexistent.

```sh
d=.q4t-work/managed-limits-host
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target usage_handoff_contracts managed_usage_contracts native_contracts --parallel 6
ctest --test-dir "$d" -R '^native_service_contracts$' --output-on-failure
python3 -IB tests/native_service_host/managed_limits_contract.py "$d/usage_handoff_contracts" "$q4t"
python3 -IB tests/native_service_host/usage_handoff_contract.py "$d/usage_handoff_contracts"
python3 -IB tests/native_service_host/managed_usage_contract.py "$d/managed_usage_contracts" "$q4t"
cmake -S tests/host -B "$d/ref" -DCMAKE_CXX_COMPILER=g++-14 -DQ4T_CLIENT_POLICY_FIXTURE_ONLY=ON
cmake --build "$d/ref" --target q4t_client_policy_fixture --parallel 6
g++-14 -std=c++23 -Iinclude -O2 -Wall -Wextra -Werror -pthread \
  tools/serve_recovery/client_policy_check.cpp src/server/client_policy.cpp \
  src/server/client_rate_state.cpp src/trace/sha256.cpp src/io/json.cpp -o "$d/checker"
Q4T_LIMITS_CHECKER="$PWD/$d/checker" Q4T_LIMITS_FIXTURE="$PWD/$d/ref/q4t_client_policy_fixture" \
  python3 -B -m unittest tools.serve_recovery.test_quota_admin tools.serve_recovery.test_quota_runtime \
  tools.serve_recovery.test_quota_store tools.serve_recovery.test_quota_usage_admin tools.serve_recovery.test_usage_runtime
python3 -IB docs/evidence/native-managed-limits-20261225/verify.py
```

For an installed
service follow the [operator guide](../../SERVE_ACCESS.md#源码版托管限额核验).
Reverting the source change removes the inspector and coordinator.
Retain the original state and manager. Managed mutations by operators,
gateway authorization, real model launch and the combined release remain
under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
