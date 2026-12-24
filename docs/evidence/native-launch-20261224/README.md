# Native launch with a concurrent status reader

[Issue #1542](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1542)
covers the source-built service on local Linux storage. An immediate
status query during [the earlier trial](../native-grammar-20261224/startup.json)
coincided with a rejected launch. The ledger remained at revision zero.
The host regression controls the interleaving with a held read lock.

The launcher reserves the transition on the existing instance file using
a Linux open file description lock. Existing observers may finish within
250 ms. During this interval, new offline reads, another launch, stop and
release switches receive a busy result. A concurrent offline stop already
holding its own reservation prevents the launch. No new ledger or lock
file is required. Only the whole-file flock passes to Guardian. The
selected programs, state, writer and lease are still checked separately.

## L2 results

* [Host and build results](checks.json) include the initial host failure.
  Carrying two locks to Guardian caused both suites to fail. Dropping the
  reservation after acquiring the exclusive flock preserved the original
  inherited descriptor validation. All 31 lifecycle and 21 gateway checks
  passed, including the deliberately stuck reader, transition priority,
  cold refusal, release rollback, telemetry loss and device faults.
  These are check groups. Three configurations share a switch test.
* [Thor](business.json) held both offline shared locks across the real
  foreground launch. After observing the kernel reservation the driver
  exercised status, duplicate start and stop for 106.988 ms in total.
  All three returned busy and the ledger was unchanged. After the reader
  exited, one controller and one model became ready. A further start
  was refused. Chat returned 42. Stop was durable, all four processes
  exited and the port closed. The [exclusive lease](lease.json) covered
  35.19 seconds of driver execution and 37 successful monitor samples.
  The test used an isolated service and an empty program search path.

Run <code>python3 -IB docs/evidence/native-launch-20261224/verify.py</code>
to verify the observations offline. Revert the lock and command changes
together to restore the old admission behavior. No state conversion is
needed. The registered rev796 pair and the retained rollback are unchanged.
