# Native gateway actor in the managed service

[Issue #1592](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1592)
adds a private v28 role to the source build of `q4t-guardian`. An approved
supervisor supplies the parent image digest, exact configuration digest,
a connected event channel and a fresh gateway generation. The process
verifies that channel and its actual parent. The supervisor remains the
trust anchor for both digests and must qualify the complete package.

The role verifies the private state directory, reads the authorized
configuration, starts the pinned `q4t-ingress` and publishes current access
through the native reader. The role verifies model process identity, both
listener owners, live and ready observations, effective capacity, protocol,
startup token policy and current client slots before reporting a binding.
Each request requires fresh Guardian approval. An already confirmed slot
survives loss of the quota observation. An inconsistent extension cannot
replace an existing slot. Each new model process must establish its own
table. The gateway has no model grant or signal authority.

## L2 checks on Thor

* [Actor cases](cases.json) use production binaries and isolated Guardian
  and model peers. Eight groups include 73 HTTP requests, 16 refused
  starts, TLS with a disposable CA, live certificate reload, rotation,
  admission loss, primary and light observations, conflicting client slots,
  version exit attribution and child cleanup.
* A second check uses a compiled compatibility Guardian with its real
  private journal and model grant protocol on a temporary CPU lease.
  Python supplies the test controller, CPU HTTP backend and historical
  compatibility journal. The new gateway role and HTTP server run as
  native executables. Killing the test gateway produced a new gateway
  generation. The controller, model PID and start time were unchanged.
  Five requests verified forwarding and persistent revocation across
  recovery. Stop left no active grants and the test lease could be acquired.
* The production ingress also passed the 12 groups from #1590. The
  original admission and binding suites passed 21 plus four cases. Both
  standalone service and gateway contracts passed. All five production
  direct ELF checks passed.
* [Device inspection](device.json) read a temporary configuration generated
  by the original writer from the registered package. Policy, initial
  access, backend and both capacity projections matched. The registered
  gateway uses loopback without TLS. The installed service remained stopped
  and all 42 tracked files and links were unchanged.

An initial build had a poll call typo. Two fixture defects involved a
method name hidden by a path and reliance on a kernel children file
absent on this Thor. The fixture now verifies the actual socket peer.
A separate regression first showed an unaffected client receiving 503
after a conflict in a later slot. The final check accepts the unchanged
prefix and refuses the changed suffix. The installed order is retained.

Independent review identified incomplete quota observations that could
authorize an added slot or close a working one. Missing fields, a dead
publisher, a malformed digest and inconsistent capacity cannot add a
client. Previously established slots remain usable on observation loss.
The fixture now provides three queue places for three clients. Different
capability digests and both forms of insufficient fair capacity fail
before ingress starts. Listener checks bound TCP input to 1 MiB and
the descriptor walk to 4096 entries. Probe time includes both walks.

## Reproduce

Use the production binaries from `q4t_strict_direct_links`. Run from the
repository root on Thor. The fixture requires a writable private test
directory and a test OpenSSL executable for disposable certificates.
The failure test signals only its own pinned child. Disable core dumps.

```sh
ulimit -c 0
d=.q4t-work/gateway-role-contract
mkdir -p -m 700 "$d"
cmake -S tests/service_cli_host -B "$d/compat" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d/compat" --target q4t_guardian --parallel 6
python3 -IBu tests/native_service_host/gateway_role_contract.py \
  "$guardian" "$ingress" "$d"
python3 -IBu tests/native_service_host/gateway_guardian_contract.py \
  "$d/compat/q4t-guardian" "$guardian" "$ingress" "$d"
python3 -IB docs/evidence/native-gateway-role-20261225/verify.py
```

To compare a stopped, approved installation, build the
`managed_gateway_plan` target from `tests/native_service_host`. Run
`gateway_plan_contract.py` with that checker, a private temporary
directory, the managed state directory and approved service manifest
SHA-256. Do not upload the temporary configuration.

## Delivery and rollback

Revert this source change to remove the new role. No registered package
was edited. The original runtime still selects its original gateway
manager. Native managed launch, credentials, model supervision, package
selection and deployment acceptance remain under #1491. TLS still loads
OpenSSL. This work does not qualify a zero-dependency release.
