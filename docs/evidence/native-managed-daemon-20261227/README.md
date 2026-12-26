# Independent managed owner · #1624

For an approved v28 installation, put `--daemon` immediately after
`managed-run` or `managed-resume`. The pinned native entry also forwards
this option from the approved independent group. All ordinary launch
requirements still apply. The foreground path remains the default.

The supervisor takes the runtime lock before forking and the waiting
client drops its copies of the lock and GPU lease. The owner creates its
own session and redirects the standard descriptors to `/dev/null`. A
private socket reports the first business-ready Guardian observation.
Only the waiting client has a reply timeout. An unknown result cannot
cancel the independent launch. Query `managed-status` before taking action.
No boot registration or override of a host session eviction policy is
provided. Keep the installed manager and its rollback pair.

## Scoped L2 on Thor

* [Initial build](initial.json) passed ten negative CLI cases, seven
  standalone resource-entry checks and two authenticated Chats. A
  50 ms timeout let the caller exit before service readiness. The bound
  case waited for a positive receipt. This build acquired the runtime
  lock in the child, leaving a possible gap for an offline operation.
* [Final build](device.json) took the lock before fork. The fixture verified
  exclusion immediately after a 1 ms timeout. It then confirmed a separate
  session, detached standard streams, a healthy service, one authenticated
  Chat and a durable stop. The resume used existing RUNNING intent in a new
  private publication. The original STOPPED resume was refused. The second
  launch used the native resource entry. The driver verified membership
  and credentials for six roles, one Chat after a confirmed receipt,
  shutdown and empty-group removal. Each daemon consumed one attempt.
* The second lease also covered a killed waiting client. The backend
  listener was deliberately held to prevent a model start. The isolated
  supervisor, Guardian, controller and gateway remained the same and
  accepted a normal stop. A test-only subreaper kept all descendants in
  view. No test-only switches were added to production.

These builds used the approved engine and ingress under private service
identities. No device registration, live production takeover, host reboot,
performance or full dependency qualification is claimed. Repeat the
offline receipt check with
`python3 -IB docs/evidence/native-managed-daemon-20261227/verify.py`.
For live reproduction use `tests/managed_generation/daemon_contract.py`
with the native program, approved package, manifest SHA-256, new private
directory below `.q4t-work` and selector `lost`, `timeout` or `bound` under
the same inherited exclusive GPU lease. Only `negative` runs offline.
Confirm stop and cleanup before reverting the merge on its first parent.

## Review correction

A terminal signal around fork could reach a child before it established
a separate session. An early cancellation could then persist a stop without
checking either revision. The [review evidence](review.json) records both
original failures and the corrected outcomes. Each scenario used a new
private RUNNING history and a stale core revision. The original object
wrote STOPPED on SIGINT before fork and SIGHUP immediately before setsid.
The revised owner ignores those signals only during the session transition
and installs its handlers after detaching. A cancellation before admission
cannot change durable intent. Both original injection points and a SIGTERM
at owner handler installation preserved both journals byte for byte.
No role started in any signal scenario.

§tests/native_service_host/daemon_signal.cpp§ is a test-only adapter with
link wrappers for fork, setsid and sigprocmask. The same adapter linked
the pre-review and reviewed owner objects. Run
§tests/managed_generation/daemon_signals.py§ with the two adapters,
package, digest and a new work path under the exclusive lease. Its
expected negative controls require the original object. The initial
adapter link lacked the gateway specification object. Both adapters
used it in the successful comparison.

The reviewed production build repeated all ten CLI refusals, the lost
waiting client and the bound service with one authenticated Chat. The
1 ms timeout receipt belongs to the preceding revision.
