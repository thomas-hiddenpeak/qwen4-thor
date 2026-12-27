# Native SIP signaling on Thor

[Issue 1640](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1640)
covers the source worker for a mutually authenticated TLS trunk and its
outbound dialing mode. [The host receipt](host.json) records the actual
worker, media program, publisher and parser test. The worker still links the
system TLS and digest provider. The managed rev796 pair and its older
dependencies remain intact. The installation here lacked the WebRTC worker.
No device deployment, public call or model run took place.

## Repeat the checks

Build `q4t_live_sip` and `q4t_sip_media` with the normal Thor CMake profile.
Use `cmake --install BUILD --component q4t-live-workers --prefix STAGE` in
an empty private directory. Compare its files with the build outputs and
inspect `readelf -d STAGE/q4t-live-sip`. No Sofia-SIP development files were
present in the build inputs.

Run `tests/live_sip_message.cpp` with assertions enabled. Compile it with
`src/service/live_sip_invite.cpp` and `src/service/live_sip_digest.cpp`,
`g++-14 -std=c++23 -O1 -Wall -Wextra -Werror -fsanitize=address,undefined`,
the project's `include` and `src/service` include directories, the TLS
provider's headers and `-l:libcrypto.so.3`. The initial test included the
blank separator between headers and body. The existing owner contract ends
at the final header CRLF. The corrected assertion checks that exact suffix.

Use an isolated network namespace with only loopback, an additional global
IPv4 literal assigned to that interface and no default routes. Drop privileges
before launching tests. Set `Q4T_ISOLATED_SIP_ADDRESS` to the literal,
`Q4T_SIP_WORKER` and `Q4T_SIP_MEDIA_WORKER` to the respective executables,
`Q4T_SIP_WEBHOOK_WORKER` to the matching q4t publisher program and
`Q4T_OPENAI_SDK_ROOT` to the SDK 7.47.0 directory containing `index.mjs`.
With Node, Python 3.12, pylibsrtp 0.8.0 and the test certificate tooling
available, run the following from the repository.

```sh
python3 -B -m unittest -v tools.serve_live.test_sip_trunk \
  tools.serve_live.test_sip_dialog tools.serve_live.test_sip_webhook \
  tools.serve_live.test_sip_outbound
```

All 44 cases passed, including the accelerated media deadline case.
Two authenticated connections cannot substitute for each other. Truncated
frames and invalid lengths stay local to their connection. Certificate
rejection, webhook redaction, cancellation, early and confirmed dialogs,
REFER receipts, transfer events, bidirectional audio and hangup use local
test peers. The SDK and media test peer are development tools. The existing
media worker still uses GStreamer. Production carrier interoperability and
full native TLS, media, engine and paired deployment remain separate work.

`python3 -IB docs/evidence/native-sip-20261227/verify.py` checks the recorded
scope and results offline. The first harness check stopped before launching
a worker because the mounted sysfs showed the host interfaces. The actual
runs validated the fresh namespace with its own interface and route tables.

The original change check rejected an entirely skipped trunk selection with
no externally supplied worker. The trunk fixture now builds the production
CMake target in that case. The 14 trunk cases require CMake, a C++23 compiler
and development headers for OpenSSL 3. Use CMAKE_INCLUDE_PATH if those
headers are outside the system include directories.

## Independent review

All three findings in the [first review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1641#pullrequestreview-6520849121)
failed on the original binary and passed after correction. Complete, uniquely
framed transactions can be discarded independently. Conflicting lengths
still retire a stream. A BYE response reports completion after the full TLS
write and reports loss on a prior disconnect. A declared response larger
than 48 KiB fails before any body is read. The standalone outbound selection
also builds the C++ stream and challenge tests. The full device run uses a
loopback namespace for the dial cases.
