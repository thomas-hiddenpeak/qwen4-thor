# Registered deployment and selected generation

[Issue #1576](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1576)
extends the [read-only profile check](../../SERVE_ACCESS.md#核对实际登记的默认程序).
It compares an approved package with the actual descriptor, deployment
selection, publication history and the default aliases a user would follow.
A previous package can retain valid evidence after another package has
become the default. Inspecting that package alone cannot identify the
installed generation.

The native reader takes shared locks on existing files. It checks the
stable prepare/finish histories and the newest request against the
current policy. It verifies the publication owner and state directories,
intent, inventory, exact link destinations, four file digests, engine
identity and accepted service decision. It rechecks names after the
profile and model inventory inspection. No credentials, paths or service
identifiers appear in the [receipt](device.json).

## Thor results

The installed manager and this reader agree on publication revision 796,
deployment journal revision 802 and deployment number 401. The capacity
selection journal was at revision 198. Twenty-eight paths kept their
identities, times and contents or link destinations. The primary package,
its paired fallback and the separately retained rev794 package passed
individual profile checks. Only the primary matched the default.

A first fixture had invalid creation permissions. Two subsequent cases
exposed real issues. The reader accepted a changed final request digest
inside a rehashed publication envelope, and required directory listing
permission on ancestors. The reader now reconstructs the final request
and uses non-following traversal on ancestors. The test root must still
meet the original permission checks. The corrected fixture also checks
a running CPU child through alias replacement and recovery. No package
program is executed by inspection.

## Independent review

After rehashing individual journals the first reader accepted eight
single-sided substitutions of the previous package, manifest digest,
prepare or finish identifier. It also rejected a valid v2 installation
that had switched packages before adopting default publication. The
reader now compares the overlapping history and receipt suffixes. The
older deployment-only prefix remains valid. All 16 retained switch
records and 128 transaction IDs agreed on the installed device.

The internal owner has separate modes for the original v1 state, a
private v2 deployment and the published default. A private deployment
requires explicit selection by trusted code and the absence of all
publication records. No failed check can select a different mode.
The public flag always requires a completed publication.

## Reproduction

Use an ordinary account and a private work directory on Thor. The test
program only dispatches itself. Python creates throwaway journals using
the previous writers. The original CLI checks use a separate installed
package and require its independent manifest digest.

```sh
d=.q4t-work/test-native-deployment
cmake -S tests/native_service_host -B "$d" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$d" --target custody_contracts selection_contracts --parallel
python3 -IB tests/native_service_host/deployment_contract.py "$d/custody_contracts" "$d"
python3 -IB tests/native_service_host/custody_contract.py "$d/custody_contracts" "$d"
python3 -IB tests/native_service_host/outer_contract.py "$d/selection_contracts" "$d"
python3 -IB docs/evidence/native-deployment-20261225/verify.py
```

The [internal owner](../native-custody-20261225/README.md) checks the
registration before charging or retiring an attempt. It still depends on
a caller that has verified the package. The public command grants no
activation rights. The existing manager retains responsibility for
publication writes, recovery of interrupted transactions and rollback.
Keep the matched programs together when reverting this source change.
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)
tracks the remaining native migration. The stopped service was not
replaced and no GPU or model was started.
