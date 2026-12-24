# Outer Guardian restart history

[Issue #1572](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1572)
adds [joint offline inspection](../../SERVE_ACCESS.md#源码版托管重启账本核验)
and an internal policy writer for already initialized journals. A private
writer pins the state directory and takes the outer lock before the core lock.
It checks the service contract on the same core writer that supplies the
snapshot. It rejects core facts supplied by a caller. Missing history,
a changed initialization record or an unresolved partial write blocks use.

The stored policy limits starts to three per 15 minutes with a 30-second
minimum interval. Protection stays latched across boots. The core journal
owns operator intent, quarantine and model tickets. An outer charge cannot
establish actual process exit, continuous custody or device readiness.

## Thor checks

The [receipt](device.json) records seven CLI checks with an empty program
search path. Both managers agree on an enabled outer policy at revision one
and a stopped core at revision zero. Seven file identities, modification and
change times and contents stayed unchanged.

The first host link pulled the real resource reader into the observation
fixture. Added a test-only throwing successor stub. The first delayed replay
after receipt eviction and cooldown expiration allowed charge four. No process
was started. The private writer now requires the original expected revision
under lock. Repeating the old request leaves all three charges unchanged.

The final outer driver includes 448 positive comparisons and 69 rejections.
It compares complete state and receipts, checks retained protection, recovers
a pre-rename file left by the older writer and rejects changed records.
Synthetic boot IDs cover interrupted cleanup and resource lineage. No actual
power cut or host reboot. The five standalone host groups preceded the outer writer
revision guard and path fix. Regressions for profile selection, runtime,
resource and core journals, the outer driver, production build, direct ELF
checks and CLI checks ran again after the fix.

Independent review identified a traversal-only parent directory. As a
non-root service account with a 0100 parent, the earlier program read
the core and failed joint inspection. Both checks and a private write
passed after sharing the core path traversal code. Run the reproduction
under an ordinary, unprivileged account.

```sh
out=.q4t-work/outer-test
cmake -S tests/native_service_host -B "$out" -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$out" --target selection_contracts
python3 -IB tests/native_service_host/outer_contract.py \
  "$out/selection_contracts" "$out"
```

Only the operator read path is exposed. The private writer ran with a host
test parent on disposable directories. Runtime tree custody, admission,
deployment and the [remaining dependencies](../../ARCHITECTURE.md#生产依赖边界)
are tracked in [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Keep the registered programs and data. Restore matched programs together.
