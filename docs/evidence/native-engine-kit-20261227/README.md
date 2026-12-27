# Native qualification input for one engine build

[Issue 1642](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1642)
replaces Python staging of the four executables with a build-specific C++
packager. [Operator instructions](../../SERVE_ACCESS.md#原生引擎验收目录)
cover assembly and verification. Keep the trusted tools and the accepted
digests outside the directories being checked. A stage has no permission to
load a model, write a registration, select a version or enable automatic
migration.

## Thor host checks

The [receipt](host.json) covers a real engine and three workers. The first
build lacked WebRTC headers and refused assembly. The second used the
existing matching GStreamer development headers for WebRTC. Both production
assemblies used the isolated compiler toolchain with Python and Rust traps.
The pack and verify commands ran with a nonexistent PATH. Only development
tests invoke the historical Python reader.

- Run `python3 -IB tests/managed_generation/engine_kit.py BUILD INPUTS OUTPUT`
  with the build and input directories from the instructions. Use a fresh
  output under `.q4t-work`. The existing reader accepted the four identities.
  Independent verification and repeated assembly agreed on the manifest.
  All 32 negative cases passed, including mixed programs and a modified
  inventory with its own digest. The component export also refused four
  existing or protected locations. No binaries or local configuration are
  published in this receipt.
- The unchanged control kit tests passed 26 negative cases. On the fresh
  build the CUDA probe differed in four bytes of the compiler temporary
  filename in the ELF string table. The resulting whole-file digest remains
  distinct. Compiling the shared writer against the original seven pins
  reverified the old kit and reproduced its exact original manifest.
- The engine bytes match the [speech worker run](../native-flac-20261227/business.json)
  and the SIP bytes match the [signaling run](../native-sip-20261227/host.json).
  This work changes packaging only. It has no new model, carrier or HTTP
  acceptance. The registered rev796 state and stopped intent were unchanged.

## Release remains blocked

The full direct dependency target stopped on `libssl.so.3`. Inspecting
each worker separately also rejected `libgstwebrtc-1.0.so.0` and
`libgstapp-1.0.so.0`. The receipt retains the complete import lists. A clean
direct link check alone would still leave static code, dynamic loading,
subprocesses, external services and the new pair's business and recovery
qualification to verify. Check the recorded boundary with
`python3 -IB docs/evidence/native-engine-kit-20261227/verify.py`.

Following independent review, the receipt matches both exact engine fields
in the earlier business record. Run the same direct ELF check on each
staged path with `cmake -DBINARY=FILE -DREADELF=/usr/bin/readelf
-DPROFILE=ROLE -P cmake/NativeLinkAudit.cmake`. Use `engine` for q4t and
`live` for the other three programs. Verify the kit immediately before and
after those checks. The same four digests and three dependency failures
were observed. An isolated CMake fixture removed one requirement at a time.
Each of the five omissions rejected assembly, strict checks and component
export. The first fixture command omitted Ninja from PATH and was corrected.
