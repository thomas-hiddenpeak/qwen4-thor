# Native recovery selection on Thor

The source CLI can compare a stopped installation's existing selection journal
with an independently approved pair. See the [operator guide](../../SERVE_ACCESS.md#源码版恢复资格核验).
The result omits service identity, clock samples, transaction identifiers,
private paths and model inputs. A pending switch in a committed policy is valid.
A pending file on disk requires an authorized writer to reconcile it first.

## Results

The Release build read rev796 revision 198 on Thor with an empty interpreter
search path. Its primary profile was selected. All 128 receipts were present.
The registered service, executable selection, marker, writer identity and policy
remained unchanged. The standalone check accepted both rev796 packages and
the retained rev794 package. Only the registered primary matched the journal.
The verifier compares all three sets of bindings with the original release
records, including the older primary retained for rollback.

The internal writer ran against disposable directories. A copy of the existing
history used a synthetic service ID and a fresh directory binding. After a
native resume, a legacy preparation and native generation confirmation, the
old manager read the same state and the last 125 former receipts plus three
new ones. Replaying the earlier request returned current state. No actual
model generation was started or confirmed.

The synthetic run made 482 successful comparisons and checked 175 refusals.
It exercised both directions across interrupted renames, loss of replies,
rolling receipt eviction, binding and permission errors, duplicate keys,
invalid clocks and memory samples, and historical retargeting. Eleven
existing model and CLI groups passed. The first local comparison driver
used the same keyword for an expected error and an input reason. Renaming
the test parameter fixed the driver before the full run.

Independent review identified a cross-release retry failure. The first native
writer rejected a retained request after a registry change. The original
manager accepted its exact fingerprint. The new regression reproduced that
difference before the fix. Both formats now return the current policy for an
exact retained request and reject modified requests or new writes with the
previous binding.

## Reproduce the isolated comparison

Run from the source tree with CMake, Ninja, a C++23 compiler and Python for
the old reference implementation. The test executable uses a fixed synthetic
identity and a new temporary directory. The production CLI has no write option.

```sh
b=.q4t-work/profile-selection-host
cmake -S tests/native_service_host -B "$b" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$b" --target selection_contracts native_contracts --parallel 5
python3 -IB tests/native_service_host/selection_contract.py "$b/selection_contracts"
"$b/native_contracts" --test-models
python3 -IB docs/evidence/native-selection-20261224/verify.py
```

The internal API assumes a trusted controller supplies fresh observations and
a verified pair. It validates exact transitions, the generation and capacity
claimed by that controller. Actual process identity, startup authority, cleanup,
resource proof and business qualification must still be established separately.
The writer requires an initialized store. Missing data or an invalid pending
file stops recovery. There is no automatic reset. The registered manager and
deployment remain unchanged. Revert this source change as one unit.
