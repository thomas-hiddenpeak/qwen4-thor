# Resource-bound local service on Thor

A new local instance can pin an independent v2 installation at initialization.
The [entry program](../../SERVE_ACCESS.md#绑定资源组并启动) moves only itself.
It compares private and public records under the administrator lock, enters
the outer leaf, closes private handles and permanently assumes the runtime
identity before opening the service entry. It checks its sibling against a
build-time digest and executes the open file. Only check, start and run are
available. No command string, interpreter, external launcher or PID argument.

The CLI, Guardian, controller and final model permit check the authorized
binding. The initial state also constrains any boot successor. Existing
unbound state keeps its original format. Restore matched engine, Guardian,
entry program and applicable gateway together. An old CLI without this
binding format cannot launch a bound instance. No migration of registered
rev796, device-fence authority, automatic capacity switching or outer
supervisor recovery is claimed. Cgroup accounting does not represent all
physical DRAM usage on Thor.

## Evidence

* Five direct ELF checks passed. The resource administrator has no process
  launcher or library loader imports. Entry permits fexecve of the pinned
  image. Other application paths still have
  [external dependencies](../../ARCHITECTURE.md#生产依赖边界).
* The [CPU results](checks.json) cover five host groups, seven entry groups,
  15 installation cases, eight live kernel checks and 9 comparisons with 91
  refusals. Boot lineage used synthetic records. The bound upgrade test
  switches directories using the same program version and checks byte-exact
  rollback. The service and memory fixtures use a CPU model.
* [First attempt](attempt-1.json) returned 42 twice and cleaned up. The
  driver incorrectly expected a zero gateway generation. Unconfigured
  gateways have no ledger slot. [Retry](attempt-2.json) corrected only
  that assertion on the same binaries. Both records are preserved.
* Two fresh state directories can share an installation UUID. The CPU
  regression reproduced a stop sent to the other directory. The final CLI
  and Guardian also bind control to the state directory, instance lock
  identity and original binding. The CPU regression and
  [third run](attempt-3.json) refused status and stop from the second state.
* Independent review found a race between issuing a permit and executing
  the model. Temporarily hiding the publication at the final admission
  barrier reproduced an unknown fault for generation one. The CPU fixture
  now verifies that the unexecuted grant stays spent, the slot retires
  without a new failure and the controller waits. On restoration, that same
  controller used generation two for the only model execution. The final
  change reran the affected host service test, both control regressions,
  entry, administration, observation and the real foreground workload.
  The timing hook is linked only into the CPU fixture.
* The final [foreground service](business.json) ran under one
  [exclusive lease](lease.json). One model generation answered a greedy
  Chat request for 19 + 23 before and after withdrawal. The four observed
  processes remained in the service leaf under the intended identity.
  Their maps had no Python runtime and no administrative or cgroup handles
  were inherited. No privilege gains, group substitutions or model restarts
  were observed. Withdrawal blocked new entry. Normal stop released the
  port and all roles. Empty leaves were removed and history retained.

Four bounded runs in total. No performance conclusion, full capacity
matrix, power cycle, soak or production registration. The foreground
business check used the native loopback backend without an ingress.

## Reproduction

Review the code and executable identities before running the opt-in
administrator fixtures. Build the production programs as documented in
the main README. The second build below uses only a CPU fake model.

```sh
python3 -IB docs/evidence/native-resource-entry-20261225/verify.py
cmake --build .q4t-work/dev-build --target q4t_strict_direct_links
b=.q4t-work/entry-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --parallel 8
ctest --test-dir "$b" --output-on-failure
python3 -IB tests/native_service_host/resource_contract.py "$b/selection_contracts"
bin=$(realpath .q4t-work/dev-build)
sudo /usr/bin/python3 -IB tests/native_service_host/resource_admin_device.py "$bin/q4t-resource-control"
sudo /usr/bin/python3 -IB tests/native_service_host/resource_entry_device.py "$bin"
sudo /usr/bin/python3 -IB tests/native_service_host/resource_device.py "$bin/q4t" "$b/profile_runtime_contracts"
sudo /usr/bin/python3 -IB tests/native_service_host/resource_control_device.py "$b/native_contracts"
```

For a device run use the project exclusive GPU driver with one monitored,
inherited lease for the entire test. Follow the operator sequence above
with disposable state and the service limits in the receipt. The short
run used one sequence, 8192 tokens, 2048 prefill, MTP k=3, loopback,
temperature 0, no reasoning and a 32-token answer budget. Check the four
process identities, cgroups, effective capabilities, groups and mappings
before and after withdrawal. Stop through the original state only, verify
an empty tree and retry removal. The harness used sudo and Python to
arrange fixtures and transfer the existing test lease. Neither runs inside
the entry program or the service tree.
