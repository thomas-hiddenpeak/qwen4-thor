# Durable managed stop and retry

[Issue #1578](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1578)
covers the private process owner. The original child could receive TERM,
exit and be fully reaped while the managed core journal still said RUNNING.
An explicit operator stop now latches before signalling. A live child can
handle the request itself. After exit the owner confirms STOPPED under the
original fenced core writer before it releases the outstanding charge.
The charge stays spent. A busy writer or failed rename leaves the request
unconfirmed and prevents a new dispatch. The caller must keep the owner
alive and continue processing until durable stop and cleanup both succeed.

A normal root failure preserves RUNNING. The same owner can prepare for
another attempt only after full reconciliation and kernel ECHILD. Each
attempt retains the instance lock and token, gets a fresh scope and ticket,
and still requires a new policy decision. An early version accepted a pair
of older but individually valid journal files and dispatched twice while
charging once. The owner now retains verified revisions and counters across
attempts, checking content at equal revisions. This memory belongs to the
original process. It cannot prove continuity after loss of that process.

Review found two additional failures. A stale caller saw a newer disabled
policy but the owner then accepted an older enabled file. Replacing the
journal just after a start limit also allowed another write. Both start
and rearm now track verified revisions before deciding eligibility. A
persisted protection also advances the watermark. An injected EACCES on
the owner's process metadata originally lost the stop and allowed a launch.
The in-memory request now survives that failure. All signalling and storage
still require the original identity check.

Two additional mixed-revision cases failed on follow-up. Upon rearm a
stale outer policy suppressed observation of a valid core stop. During
retirement an old core hid a valid disable. Once the two snapshots have
been read under lock, the owner now remembers each independently after
checking its own continuity. An invalid observation never permits a write.

Core lock contention also used to hide a validated outer disable during
initial acquisition. The owner records the policy under its own lock first,
then acquires the core writer. Both are still required before dispatch and
retirement. Contention alone leaves valid later retries available.

## Thor results

The [receipt](device.json) records a real cooldown above 30 seconds and
two distinct CPU roots under one owner. The test also covers a lost charge
response, an interrupted STOPPED write, both busy journals, a previously
quarantined service and a stop between attempts. Six original controller
cases ran with a separate compatibility build and private CPU leases.

```sh
d=.q4t-work/test-native-intent
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target custody_contracts --parallel
python3 -IB tests/native_service_host/intent_contract.py "$d/custody_contracts" "$d"
python3 -IB tests/native_service_host/custody_contract.py "$d/custody_contracts" "$d"
python3 -IB tests/native_service_host/deployment_contract.py "$d/custody_contracts" "$d"
python3 -IB docs/evidence/native-intent-20261225/verify.py
```

Use an ordinary account. All mutations use throwaway state and test children.
The shared store changed the q4t build and the resource launcher that pins
it. The other three programs match the [previous build](../native-deployment-20261225/README.md)
byte for byte. Seven read-only CLI cases confirmed the selected installation
and unchanged identities for 28 files and links. The managed bootstrap and
external command path remain
under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
This adds no public switch, GPU authorization or release transaction.
Revert the private component and fixture together. The registered
rev796 programs and user data remain untouched.
