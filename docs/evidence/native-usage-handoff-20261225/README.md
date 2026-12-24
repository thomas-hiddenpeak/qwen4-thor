# Controller and model usage handoff

[Issue #1586](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1586)
connects the C++ [journal worker](../native-managed-usage-20261225/README.md)
to the engine's private policy administrator. The implementation builds in
`q4t_native_state`. Its first caller is the isolated controller fixture.
Production activation remains part of the managed launch integration.
All five executable digests match the prior build.

The controller pins its direct child by PID, birth time and pidfd. It
checks the Unix peer before consuming a generation and again before sending
a canonical payload in bounded packets. A matching restore receipt is required before reporting success.
A timeout or damaged reply causes a retry with identical bytes. Only an
explicit refusal from the live model reporting unrecovered state after
three seconds allows fallback. The Guardian deadline still applies.
Freeze closes admission and waits for active leases to settle. A frozen
snapshot becomes sealed only after the journal acknowledges the commit.

## Thor L2 evidence

[Nine disposable installations](cases.json) used 20 owned CPU backend
processes running the real ClientPolicyAdmin and ClientAdmission. The
test controller advances its own clock to check deadlines. Model-side
accounting runs with the normal clock. Both quota pools recorded one
request and five settled tokens for the first client. After a clean
handoff of 64 clients the successor denied that client's next request
and admitted a different client. The test also covers an uncertain exit,
missing journal, policy mismatch, stale birth time and a lost owner.
Rejected peers left the journal byte-for-byte intact. The intended child
then restored both quotas in the same generation.

Eight reply faults were injected only in the test controller. For restore
and freeze, the harness discarded a reply, marked a message truncated,
corrupted a receipt or withheld it past the deadline. Each scenario preserved the restore identity and
committed one seal. The server and accounting code had no fault switches.
The previous 10 journal scenarios and 11 reference tests also passed.
[Device inspection](device.json) observed STOPPED rev796 and 36 unchanged
files and links. No CUDA work, model load or change to registration.

## Reproduce

Use the Thor host and an owned test directory. The legacy coordinator
and Python test driver remain development-only. The C++ controller, I/O
worker and backend processes run with PATH set to /nonexistent.

```sh
d=.q4t-work/usage-handoff-host
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target usage_handoff_contracts --parallel 6
python3 -IB tests/native_service_host/usage_handoff_contract.py "$d/usage_handoff_contracts"
cmake -S tests/host -B "$d/reference" -DCMAKE_CXX_COMPILER=g++-14 -DQ4T_CLIENT_POLICY_FIXTURE_ONLY=ON
cmake --build "$d/reference" --target q4t_client_policy_fixture --parallel 6
Q4T_LIMITS_FIXTURE="$PWD/$d/reference/q4t_client_policy_fixture" python3 -B -m unittest \
  tools.serve_recovery.test_quota_usage_admin tools.serve_recovery.test_usage_runtime
python3 -IB docs/evidence/native-usage-handoff-20261225/verify.py
```

Revert the source change to remove this bridge. Keep the original manager,
service state and receipts intact. Live limit publication, gateway routing,
managed launch, GPU business acceptance and the combined release remain
under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
