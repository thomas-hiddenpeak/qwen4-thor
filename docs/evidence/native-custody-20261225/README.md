# Continuous ownership of a managed Guardian tree

[Issue #1574](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1574)
adds an internal C++ process owner. It takes both service locks, verifies
the private markers and captures the deployment. The outer journal spends
one attempt under the core writer lock before dispatch. Only the live
owner can account for the original tree. A lost receipt leaves a healthy
child running. A competing owner cannot use the same receipt to dispatch.

After an observed exit the owner reaps adopted descendants. It sends
signals only through pinned descriptors to verified direct children.
It requires the kernel to report ECHILD before retiring grants in model,
controller, gateway order. If cleanup times out, the attempt stays charged.
The original owner can finish after actual exit. Recovery retains operator
intent, protection, failures, generations and cooldowns.

## Thor reproduction

Run from a private checkout on Linux. The fixture uses real processes and
temporary files. The legacy Python writer creates and reopens the fixtures.
The child executes only the C++ test program. Each role grant is synthetic.

```sh
d=.q4t-work/test-native-custody
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target custody_contracts recovery_contracts selection_contracts --parallel
python3 -IB tests/native_service_host/custody_contract.py "$d/custody_contracts" "$d"
python3 -IB tests/native_service_host/recovery_contract.py "$d/recovery_contracts" "$d"
python3 -IB tests/native_service_host/outer_contract.py "$d/selection_contracts" "$d"
python3 -IB docs/evidence/native-custody-20261225/verify.py
```

The [receipt](device.json) records 20 scenarios, including a real root
crash, a double fork with a new session, an inherited instance lock and
a deliberately interrupted second retirement. The first same-content
replacement of service.json incorrectly retired three slots. After pinning
the original files, all seven substitutions block retirement. A missing
receipt and a pending rename are separate cases.

Review found two further failures. An unrelated unreadable stat prevented
orphan cleanup. Failing to open the newly forked child's stat left the
owner unable to wait for exit. Both failed under injected EACCES. The
repaired fixture skips unreadable candidates while requiring ECHILD,
and handles the fresh failed fork handoff with a direct nonblocking wait.
It never signals an unpinned PID during cleanup. Seventeen roots reached
the test bootstrap. Another fork failed before bootstrap. The twenty
scenarios passed with both faults injected. All five production binary
hashes remained unchanged after the review fix. Unchanged host and
journal regression results were reused.

The original instance tests could not find the default build. The native
binary correctly rejected their legacy entry point. All six passed with
a separate Guardian built from tests/service_cli_host with
Q4T_ENABLE_LEGACY_SERVICE=ON and selected by Q4T_GUARDIAN_BINARY.
Fourteen original ownership and reconciliation checks also passed.

## Delivery boundary

The public CLI retains its read-only checks. The self-exec bootstrap here
belongs to the test fixture. A production operator still needs the native
package selection, admission and supervisor integration tracked in
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
A cleanup receipt supplies no model start or device permission. The
registered rev796 installation remained stopped. No GPU actions, package
switch or release. Restore the prior matching binaries together to revert.
