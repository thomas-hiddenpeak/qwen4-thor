# Main model inventory for #1546

New local state binds the main model at initialization. The source manager
checks the stored fingerprints on explicit check, launch, controller
admission, model exec and offline version switches. A child requires the
same inventory in its generation permit. Offline status and operator stop
remain available after file drift. No model scan is added to a Chat request.
See [operations](../../SERVE_ACCESS.md#源码版模型配置).

## Two fingerprints

* The metadata map assigns the SHA-256 of each root JSON file to its name.
  The asset map covers recursive JSON, BIN, Safetensors, Tiktoken and TXT
  paths, recording device, inode, size, mtime and ctime in nanoseconds.
  Both maps use sorted keys and compact ASCII JSON for compatibility with
  the managed qualification ledger. Only the digests and counts are stored.
* Files are opened relative to verified directories without following links.
  The manager hashes metadata, samples both ends of other assets, checks
  descriptor identity and repeats the stat inventory. The operator must keep
  the model immutable during use. Shards retain the registered stat contract.
  This check cannot prove the integrity of every byte of the weights.
* Compared the two maps with the primary and light qualifications of the
  current rev796 package. All 223 asset identities and 11 metadata hashes
  matched. Synthetic names also covered non-ASCII text and JSON escapes.
  File paths, device identifiers, credentials and original records stay local.

## L2 observations

[CPU and build results](checks.json) include 33 lifecycle and 21 supervised
gateway groups on Thor. An isolated test with the previous executable
created local state, ran check and upgrade with the new CLI, then restored
the exact selection bytes and queried the previous CLI. The old reader
refuses new state. In two temporary trials the metadata file was
replaced or modified after an inotify read event. Both attempts failed
before creating state. No real model input was modified.

Two initial host suites timed out. Waiting for daemon readiness while
simulating an unavailable device blocked the first test. Foreground launch
now lets the test observe that wait. The other suite mixed a previous
gateway with new state. Initialization now verifies the supervised gateway
against the build pin and TLS capability before publication. An explicit
negative test used the previous binary with its own correct hash. An
independent reverse proxy remains optional. On the second run a test
looked up the durable quarantine field in the live status. The recorded
model generation was zero. The corrected assertion verifies the live
controller reason and the subsequent durable stop receipt separately.

[One isolated run](business.json) used an [exclusive GPU lease](lease.json)
with a private state directory, a search path without executables and the
real model. The inventory matched the registered observations before
startup, Chat returned 42, live check passed and one generation stopped.
All 1,606 startup allocations were released, CUDA accounting drained and
the monitored lease ended. Run
`python3 -IB docs/evidence/native-assets-20261224/verify.py` offline.

## Rollback

The installed rev796 pair remains stopped with automatic startup disabled.
Preserve each instance's configuration, state, model directory and matched
programs. Upgrading original local state retains its config-only scope.
New state requires an inventory-aware reader and its matching gateway if
supervised. To withdraw this change, revert the source change as a unit
and retain the new reader for those instances. Do not strip the envelope
or reuse a new ledger with a previous executable. Automatic profile
selection, legacy deployment migration and other production dependencies
remain open under #1491.
