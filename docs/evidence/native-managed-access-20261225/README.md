# Managed access and live native gateway

Issue [#1590](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1590)
covers the source CLI and a C++ parent in the management library. The
test launches the actual production ingress on loopback. A CPU backend
and a fixture decision supply the two lanes. Live production Guardian
integration, TLS, operator writes and model approval remain under #1491.

## Reproduce the combined test on Thor

Set `q4t` and `ingress` to the two absolute paths from a source build of
`q4t_strict_direct_links`. Run from the repository root with no other
fixture using this test service ID. The scripts generate only temporary
keys and state. Python is used as the reference writer and test driver.

```sh
d=.q4t-work/managed-access-host
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target managed_access_contracts --parallel 6
python3 -IB tests/native_service_host/managed_access_contract.py \
  "$d/managed_access_contracts" "$q4t" "$ingress"
python3 -IB docs/evidence/native-managed-access-20261225/verify.py
```

## Evidence and limits

* [Cases](cases.json) cover 12 groups, 13 gateway launches, 55 HTTP
  requests and 148 transactions written by the v28 writer. The parent
  and ingress run with an empty executable search path. HTTP checks
  cover identity forwarding, open SSE, shared counters, key overlap,
  revocation, extra clients and separate approval of both lanes.
* Two additional cases failed before the final fix. When the admin
  channel lost replies, a replaced key returned 200. Admission now
  withholds the affected client (503), preserves other clients (200)
  and the gateway rejects the old key after publication (401).
  A stale status following a lost acknowledgement had displaced an
  intermediate revision. The parent now retains the uncertain identity
  until observed or until a fresh poll is initiated after the peer
  deadline. Independent review identified a third failure. Receiving a
  pre-deadline status after that boundary could still cause a stall.
  The new regression reproduces the stall and verifies the extra poll.
* Truncated multi-frame reads, 4,096 owners, 128 receipts, lock contention,
  interrupted writes, stale revisions and child replacement use the
  original journal and protocol. An installed child can keep its last
  confirmed policy on a read outage. A replacement needs a fresh read.
  A new controller cannot detect rollback of the entire external state
  to a valid older copy from the journal alone.
* [Device](device.json) records the read-only inspection of rev796.
  The five calls matched the reference result or refused invalid input.
  All 42 tracked files and links stayed unchanged. The service remained
  stopped. The five direct link checks, eight C++ access cases, 23 original
  tests, CLI, journal, policy, usage and custody regressions passed. The
  final library fix only changed the linked test parent. The five production
  executable hashes were identical before and after it.

Revert the source change to roll back. No production write, model startup,
package switch, release or device migration was performed.
