# Application crypto for #1548

This source change removes the application service's direct OpenSSL
dependency. Transport is separate. The gateway still loads system OpenSSL
for TLS. HTTPS file downloads and the SIP worker still require it.
The installed rev796 pair and its rollback remain unchanged.

## Contract and references

* [AES-256](https://csrc.nist.gov/pubs/fips/197/final) and
  [GCM](https://csrc.nist.gov/pubs/sp/800/38/d/final) keep the same
  96-bit nonce, 128-bit tag, AAD and stored envelopes. The existing owner
  issues fresh nonces and enforces key budgets. The application retains
  64 KiB AAD and 4 MiB payload limits. It checks a known answer before use,
  authenticates the complete ciphertext before decrypting, and leaves the
  caller's output untouched on failure. Arm AES dispatch uses Linux HWCAP.
  The portable implementation also runs on hosts without these instructions.
* [HMAC](https://www.rfc-editor.org/rfc/rfc2104.html) uses the project's
  SHA-256 implementation, with [RFC 4231](https://www.rfc-editor.org/rfc/rfc4231.html)
  test cases. Keys and intermediate pads stay private to the call.
* The [WebSocket upgrade](https://www.rfc-editor.org/rfc/rfc6455.html#section-4.2.2)
  confines [SHA-1](https://www.rfc-editor.org/rfc/rfc3174.html) to a fixed
  challenge. [MD5](https://www.rfc-editor.org/rfc/rfc1321.html) is a streaming
  wire checksum for Uploads only. Neither provides authentication.
  The capability value for `uploads.md5` is now `optional_native_request_local`.

## Targeted checks on Thor

[Host results](checks.json) record 286 initial passes and 13 failures. The
small test driver initially omitted command dispatch and the object worker's
test entry points. Adding these fixtures resolved all 13 failures without
product changes. Three added cases cover aliasing with partial blocks and
each tag byte, HMAC key normalization and seven MD5 padding lengths at
every input split. This gives 302 distinct passes. All 21 gateway groups
passed separately. An isolated plaintext gateway and service CLI fixture
built without OpenSSL discovery. The regular build retained TLS. All three
direct ELF checks passed. The standalone previous implementation required
the existing development headers to be provided explicitly on this device.

The [synthetic comparison](interop.cpp) emits a SHA-256 digest of ciphertext
and tag, a webhook MAC, a checksum and the handshake result. All 261 rows
matched the old OpenSSL application implementation at `f84d70d9d`, Python
cryptography 41.0.7 AESGCM with standard hmac and hashlib, Arm AES, portable
C++ and the ASan/UBSan build. Both programs opened the same bytes and
rejected modified tags. The comparison exercises the stored primitives.
The live test used new isolated storage. No registered keys were read.

The original local driver is identified by `inputs.interop.cpp` in the host
results. The public copy adds a comment, formatting and a compile-time guard
against disabled assertions. The `public_replay` entry records its source
and binary hashes. Rebuilding that copy on Thor produced 261 rows identical
byte for byte to the original reference output.

Run the following from the project root. Check the 261 lines and compare
the file hash with `comparison.reference` in the host results. Repeat with
`-DQ4T_TEST_PORTABLE_AES` to force the portable implementation.

```sh
d=.q4t-work/app-crypto-replay
mkdir -p "$d"
g++-14 -Wall -Wextra -Werror -O3 -std=c++23 -Iinclude \
  docs/evidence/native-crypto-20261224/interop.cpp \
  src/server/native_crypto.cpp src/trace/sha256.cpp -o "$d/check"
"$d/check" > "$d/rows"
wc -l "$d/rows"
sha256sum "$d/rows"
python3 -IB docs/evidence/native-crypto-20261224/verify.py
```

[One exclusive lease](lease.json) covered [one real service generation](business.json).
The loopback WebSocket returned 101 with the expected challenge and closed
cleanly. Multipart upload of `abc` with the matching digest yielded exactly
three bytes on GET. A stateless Responses request returned 42. The next
request omitted the original question and plaintext reasoning, supplied
the opaque item, and also returned 42. Its 183 input tokens matched the
separate count. Changing the last ciphertext digit returned 400 with
`invalid_encrypted_content`. Same-generation Chat then returned 42.
Five mapping snapshots of each long-lived process showed no OpenSSL.
Short-lived processes and intervals between samples are outside that
observation. Exit released the port, CUDA accounting and lease in 39.12 s
total. NVML answered 41 of 41 queries.

This is functional compatibility evidence. Independent security assurance,
transport migration, service package migration and release qualification
remain separate. For source rollback restore the previous matched binaries
and their original dependencies together. The storage format is unchanged.
Keep the installation stopped during the switch. Do not roll back keys.
