# Independent managed control package on Thor

[Issue #1636](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1636)
separates the managed operator and its privileged entry from the inference
executable. The engine build retains its local commands. The control kit
runs only the managed and inspection commands. Build it with the
[operator instructions](../../SERVE_ACCESS.md#独立托管包). Its seven program
identities form a deterministic manifest. Keep the matched verifier and
the approved SHA-256 outside the kit.

## L2, 2026-12-27

- [Host](host.json) covers 124 distinct compilation inputs with g++ 14,
  CUDA 13.3 and SM110a. A PATH trap recorded no Python or Rust invocation.
  No inference server, QuickJS, CPython, document conversion or media stack
  enters this build. The legacy dispatcher and disabling TLS were both
  rejected at configure time. The old inference build produced six
  byte-identical outputs after the change. The initial local build command
  omitted Ninja from PATH. Restoring the installed build tool resolved it.
- All seven programs passed direct ELF checks. The gateway still uses
  OpenSSL for TLS. Its development headers on this device were provided
  through the existing build cache paths. The observer still uses NVML.
  The control kit does not supply the engine or its optional workers.
  `tests/managed_generation/control_kit.py BUILD OUTPUT` tests sealing,
  hashes, program pins, links, permissions, interrupted assembly and the
  managed command boundary. The output must be under `.q4t-work`.
- [Review follow-up](recheck.json) adds four checks before any write into an
  existing publication. An attempt to pack under a sealed root or its bin
  directory preserves the directory timestamp and the old verification.
  Both Ninja and a clean Unix Makefiles build of the packager passed all
  26 rejections. The latter's build graph includes all seven link-time pins.
  Enable `CMAKE_EXPORT_COMPILE_COMMANDS` for the host audit. The updated
  Ninja tool generated the same seven hashes used for the Thor run.
  The first post-build Makefiles test command inherited the interpreter
  trap and exited 125 after linking. Running the development test explicitly
  with the host interpreter passed against those same outputs.
- [Device](business.json) records one inherited developer GPU lease. Run
  `qualification_contract.py` then `repair_contract.py` from
  `tests/managed_generation` using the packaged `bin/q4t`, separate private
  work paths and the original two-entry approval array. Add `business` to
  the latter. Both qualification directions match #1635. Two authenticated
  chats answered 42. A revoked key returned 401. Observer loss, deliberate
  gateway faults, fallback confirmation, repeated fault protection and
  stopped rollback passed. The test used the original v28 engine pair.
  No privileged device policy or production installation was changed.

Run `python3 -IB docs/evidence/native-control-kit-20261227/verify.py`
offline. The registered installation remained STOPPED on rev796 with
version revision 327. Retain the original manager and rev794. A new
combined release still needs independent payload and worker qualification,
dependency removal and actual registration.
