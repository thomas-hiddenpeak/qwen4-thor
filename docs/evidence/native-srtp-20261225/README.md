# Native SIP media protection on Thor

The source build supplies SRTP and SRTCP in the SIP media worker with no
libSRTP build header, direct dependency or library calls. The previously
installed worker still requires its original libraries. GStreamer and the
audio codecs remain necessary here. WebRTC uses a separate transport stack.
The combined legacy Debian package still includes libSRTP for that stack
and the old workers. SIP signaling still uses Sofia-SIP and OpenSSL.

## Device and scope

The [Thor build](device.json) produced the media program without system
libSRTP headers. The C++ implementation uses the
[negotiated standards and vectors](../../REFERENCE.md#sip-媒体保护) with
independent keys for each direction. The SDP contract, maximum datagram,
128-packet replay window, separate control indices and carrier source limits
are unchanged. Failed authentication leaves the input and replay state intact.
No plaintext fallback is available.

The [results](results.json) include 19 local UDP and control tests against
a separate pylibsrtp peer. They cover PCMU, PCMA, Opus, RTCP reports on
separate and shared ports, telephone events, bad keys, replay, IPv6,
negotiation, missing plugins, drain and shutdown. No trunk or model was
started. The first attempt to sample worker mappings returned no records.
The worker disables process dumps. That protection stayed enabled. Four
selected calls were repeated with loader diagnostics restricted to the
media process. All 43 distinct initialized modules are accounted for by
the direct libraries, dependencies and ten software plugins. No libSRTP,
GStreamer SRTP plugin, OpenSSL, Python or CUDA module was observed in the
worker. The independent test client does use libSRTP. These observations
apply to the exercised plugin set.

The [packet test](../../../tools/serve_live/srtp_interop.cpp) compares
2,630 packets byte for byte with the former library in both directions.
It covers extension headers, CSRC lists, variable lengths, rollover,
reordering, the replay boundary, independent sources and invalid inputs.
Each of the Arm, portable and Clang ASan/UBSan runs passed 47,142 checks.
An inventory check first caught the missing shared header in the protocol
identity. The corrected list passed all 42 inventory mutations. The
shared block routines also passed the existing 261-case comparison
against the earlier application and an independent implementation,
302 application tests and 21 gateway groups. No full model qualification
or independent security certification is claimed.

## Review corrections

The first version limited both directions to two synchronization source
identifiers. The delayed speech and key scenario passed with both the old
library and that version. With a separate rotation test the third local
source failed after two successful control packets. The corrected worker
accepts all 34 local sources in this test and retains their replay state.
The authenticated inbound limit remains two or fewer according to the
negotiated payloads. All three comparison builds, 19 peer tests and four
loader checks were rerun. The three other executable hashes were unchanged.

The [legacy management build](sources.json) read 103 distinct project
sources and headers according to Ninja. Its input set omitted the shared
header and 27 other transitive headers. The fresh snapshot now matches
all 114 declared inputs, including build files. Repackaging from a
verified parent also permits the two exact earlier sets, with the original
hashes. Both rev796 packages and the retained rev794 had the 86-entry set.
The 55 packaging tests include removal, modification, incomplete parent
inventories and old receipt reuse. The comparison with installed manifests
was read-only. The development snapshot uses the explicit legacy build
option. The default build does not enable the legacy dispatcher.

The first generic CI selection could not import pylibsrtp. The peer is
now imported when the real media worker is configured. The selected
suite always builds and exercises [eight fixed packets](../../../tools/serve_live/srtp_vectors.cpp)
in C++ without a system SRTP library. It checks receiver reports, telephone
events, rollover, sender rotation and rejection. Without a worker the
generic selection runs this test and skips ten UDP cases. On Thor all 19
UDP cases and the new standalone test ran together with no skips.

## Repeat the scoped checks

Build the source tree as in the [build guide](../../../README.md).
The test compiler alone needs libSRTP headers and the reference library.
Use the existing development Python environment with pylibsrtp, audioop
and libopus. Execute on a machine with the indicated software plugins.

```sh
b=.q4t-work/dev-build
cmake --build "$b" --target q4t_sip_media q4t_strict_direct_links
export Q4T_SIP_MEDIA_WORKER="$PWD/$b/q4t-sip-media"
mkdir -p "$b/sip-plugins"
for name in app coreelements audioconvert audioresample mulaw alaw opus dtmf rtp rtpmanager
do
  ln -sf "/usr/lib/aarch64-linux-gnu/gstreamer-1.0/libgst$name.so" "$b/sip-plugins/"
done
export GST_PLUGIN_PATH_1_0='' GST_PLUGIN_SYSTEM_PATH_1_0="$PWD/$b/sip-plugins"
export GST_REGISTRY_1_0="$PWD/$b/sip-registry"
python3 -B -m unittest -v tools.serve_live.test_sip_media tools.serve_live.test_sip_dtmf
g++-14 -O3 -Wall -Wextra -Werror -std=c++23 -Isrc/service \
  src/service/sip_srtp.cpp tools/serve_live/srtp_interop.cpp \
  -l:libsrtp2.so.1 -o "$b/srtp-interop"
"$b/srtp-interop"
Q4T_TEST_OUTPUT_DIR="$PWD/$b/package-tests" python3 -B -m unittest -v \
  tools.serve_recovery.test_native_bundle tools.serve_live.test_profile_workers
python3 -IB docs/evidence/native-srtp-20261225/verify.py
```

For the portable check add `-DQ4T_TEST_PORTABLE_AES`. For sanitizers use
`clang++-18 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all`
in place of `g++-14 -O3`. To inspect the worker only, set its test entry
to a private wrapper that exports `LD_DEBUG=libs`, directs `LD_DEBUG_OUTPUT`
to a fresh private prefix and executes the same binary with the original
arguments. Keep only initialized library names. Do not capture SDP or keys.

The last registration check from [the preceding delivery](../native-webp-20261224/README.md)
was reused and the installed engine hash rechecked. No service changes.
Rollback restores the previous qualified program set together. A new
release still needs matching program identities and business evidence.
