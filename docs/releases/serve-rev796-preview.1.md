# Qwen4-Thor Serve rev796 · Preview 1

Run **Qwen3.8-Flash-Next** locally on NVIDIA Jetson AGX Thor (SM110a).
This preview ships a Linux aarch64 executable and the source snapshot used
to build it. The native C++23 and CUDA runner supports text generation,
streaming Chat, function calls and structured output. PLE SSD Stream reads
embedding pages from local NVMe on demand.

[Release assets](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/q4t-serve-rev796-preview.1) ·
[Build guide](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e/README.md#build) ·
[API guide](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e/docs/SERVE_API_GUIDE.md)

## Choose a download

| Asset | Purpose |
|---|---|
| `q4t-serve-rev796-preview.1-linux-aarch64-sm110a.tar.gz` | Direct runner, English quick start, internal file checksums and license notices |
| `q4t-serve-rev796-preview.1-source.tar.gz` | Fixed source archive with a published SHA-256 digest |
| `SOURCE_FILES.tsv` | Git file mode, byte count, SHA-256 and relative path for all 6,671 source files |
| `RELEASE_NOTES.md` | Offline copy of these notes |
| `SHA256SUMS` | Checksums for the four named downloads |

## Start a local server

The binary targets Ubuntu 24.04 on aarch64 with a compatible Thor driver,
CUDA 13.3, cuBLASLt 13, ICU 74, liburing 2 and a compatible C++ runtime.
Obtain [the model and sidecars](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream)
separately. The model publisher's terms apply. Keep the tokenizer, weights,
MTP files and PLE sidecar in their original layout.

Download the binary archive and `SHA256SUMS` into a new directory.
On a dedicated device, choose the actual path to the model and run the
following commands as a regular user. Keep the server on loopback.
For development on a shared Thor, use the
[repository GPU lease](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e/AGENTS.md)
for the whole session.

```sh
set -e
name=q4t-serve-rev796-preview.1-linux-aarch64-sm110a
grep -F "  $name.tar.gz" SHA256SUMS | sha256sum -c -
tar -xzf "$name.tar.gz"
cd "$name"
sha256sum -c FILES.sha256
./q4t version
MODEL_DIR=/opt/q4t/models/Qwen3.8-Flash-Next-NVFP4-SSD-Stream
./q4t serve --model-dir "$MODEL_DIR" --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 2048 --max-len 8192
```

In another terminal, wait for `/readyz` to return HTTP 200 before sending Chat requests.

```sh
curl -fsS http://127.0.0.1:8000/readyz
curl -fsS http://127.0.0.1:8000/v1/models
curl -fsS http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next","messages":[{"role":"user","content":"What is 19 + 23? Return only the number."}],"temperature":0,"reasoning_effort":"none","max_tokens":32}'
```

Stop the instance with Ctrl+C. Keep this directory separate from any managed
installation. You can remove the extracted directory after shutdown without
changing the model or an existing deployment.

## What was tested

On one Jetson AGX Thor, the executable extracted from the binary archive
passed readiness and model discovery, answered `42`, called the required
`lookup` function with `{"code":"THOR"}`, and streamed the test client's
result `7319` through a final `stop` and `[DONE]`. The server exited cleanly
and released the port. The test used one model start and three Chat requests
with a single 8,192-token slot. It made no throughput or long-duration claim.

The direct server ran with an intentionally unusable executable search path
(`PATH=/nonexistent`). No `libpython` mapping was observed in the server
at readiness, after Chat or after the streamed response. The test harness
itself used Python. Optional application tools can load additional runtimes.

## Scope and provenance

- The public tag `q4t-serve-rev796-preview.1` identifies the standalone
  [export commit](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/98c5b7df7e94ddf751cb5f85ae464b1ac290b60d).
  The CLI reports the underlying engine version `v0.1.0`.
- The export retains 6,671 files from
  [the development baseline](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e).
  It omits `docs/evidence/`, `docs/log/`, `docs/HISTORY_*` and `.github/`.
  Only `src/main.cpp` differs among retained files. Its four model directory
  defaults point under `/opt/q4t/models/`. Use the full development checkout
  for history, evidence links and tools that require Git or recorded fixtures.
- The build used CUDA 13.3, g++-14, Release mode, SM110a and XGrammar.
  The executable SHA-256 is
  `0c8a46de8174a4dba610bbc233923ae088e068bc7f425de8ab2030ea88839418`.
- The binary download supports **direct inference**. It omits weights,
  managed service packages, private configuration, hosted shell and live media
  workers. `q4t service` requires separately packaged management code and
  its pinned Python interpreter. Keep the installed primary and fallback
  executables intact.
- The [internal rev796 registration](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e/docs/evidence/serve-tool-registration-20261224/registration/README.md)
  covers different artifacts. The public preview has its own build and
  protocol identity. Review [API coverage and pending work](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/ccbf9d28eb0d7c71bdd96dfe1c4e844e45b8544e/docs/STATUS.md)
  before use. Media generation and provenance backends, service-wide memory
  limits, recovery scenarios and the 24-hour run remain open.
  Applications relying on Responses metadata should also review
  [issue #1485](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1485).
