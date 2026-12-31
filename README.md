# Qwen4-Thor

[简体中文](README.zh-CN.md) · [Deployment and acceptance](docs/DELIVERY_QUEUE_2026-12-12.md) · [Documentation](docs/README.md) · [Engineering guidelines](docs/ENGINEERING_GOVERNANCE.md)

Qwen4-Thor is a native C++23 inference engine and application server for
[Qwen3.8-Flash-Next-NVFP4](docs/MODEL.md)
on NVIDIA Jetson AGX Thor (Blackwell, SM110a). Both host and device code use C++23 with CUDA 13.3.
Use `q4t serve` for direct inference. Current source builds also provide a C++
`q4t service` command for supervised local inference. Registered deployments have
their own service manager, HTTP gateway and rollback procedures.

**Developers** can build and run the native engine from this repository alone.
[Clients and development tools](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/63523ab4304c70fe0db945aaf27eeed49d5094c5/README.md) live in a separate repository.
For development tests, GPU leases, historic evidence or legacy builds,
[prepare the pinned checkout](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/63523ab4304c70fe0db945aaf27eeed49d5094c5/README.md#prepare-an-isolated-checkout)
under `.q4t-work/qa`. The engine and registered service do not fetch these tools.

[Build](#build) · [Run the server](#run-the-server) · [Managed deployments](#managed-deployments) ·
[Installed version](docs/STATUS.md#当前实际默认) · [API compatibility](docs/APPLICATION_SERVICE.md#api-兼容矩阵) ·
[Client versions](docs/SDK_METHOD_COMPATIBILITY.md) · [Acceptance queue](docs/DELIVERY_QUEUE_2026-12-12.md)

**[Download Q4T v0.1.0 for Thor](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/v0.1.0)** ·
[Checksums and quick start](docs/releases/v0.1.0.md).
The standalone Linux aarch64 archive includes `q4t` and `q4t-guardian`.
Run `q4t serve` directly or use `q4t service` for local supervision.
Supply the model separately. The default loopback endpoint has no authentication.
The [rev796 preview](docs/releases/serve-rev796-preview.1.md) supports direct inference only.
Registered packages through rev796 require their pinned Python interpreter.

**[Reference device release rev800](docs/evidence/nvfp4-device-20261229/README.md)** uses NVIDIA's
standard NVFP4 checkpoint and two approved native packages. The device was
stopped after an authenticated Chat check. Store this installation separately
from the standalone download. Its administrator-approved model location is
independent of both executables. Keep both packages and the recovery ledger.
Use the approved package's `bin/q4t service` for managed operations. The
engine, its service manager and its rollback package have separate identities.
Only isolated user code may use CPython or QuickJS. Reviewed native libraries
including OpenSSL and GStreamer are still required for the relevant features.

**Checkpoint selection for new builds.** NVIDIA's standard NVFP4 checkpoint
is the primary target. Direct commands look for
`$HOME/models/dev/llm/nv-community/Qwen3.8-Flash-Next-NVFP4` first and use
`/opt/q4t/models/Qwen3.8-Flash-Next-NVFP4` if that directory is absent.
Pass `--model-dir` to select a different read-only directory, including the
[SSD-Stream checkpoint](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream).
The standard checkpoint includes PLE and MTP in its root index. No conversion or
second copy of the embedding table is needed. The v0.1.0 binary and rev798
still require SSD-Stream. The reference device retains the earlier packages
and their history. The old weights have been removed, so neither rev798 nor
rev796 can start on that device. Recovery uses the approved rev800 pair.
For a new supervised instance built from source, supply the model
directory explicitly and use a fresh state directory. See the
[Thor checks](docs/evidence/flash-nvfp4-20261229/README.md).

**Qwen4-35B-A3B NVFP4 from source.** The [direct text path](docs/QWEN4_35B_NVFP4.md)
uses a separate read-only RadixArk checkpoint. For development, run
`q4t serve --model-dir "$MODEL" --no-mtp --max-seq 1 --max-len 4096 --max-prefill 512`
under the GPU lease. The default served ID for this model is `qwen4-35b-a3b`.
The 35B server requires `--no-mtp`, text-only input and resident experts.
Keep memory budgeting and startup planning enabled. The server rejects MTP
before loading weights.
The NVIDIA export has only been checked for metadata compatibility. The
existing release and managed Flash installation do not include this source
change.
The [Thor text checks](docs/evidence/qwen4-35b-20261229/README.md) cover
greedy decoding, reasoning budgets, streamed output and a [tool round
trip](docs/evidence/qwen4-35b-20261229/tool-return.json). On one five-token
prompt, full-vocabulary logit errors against an independent CPU trajectory
were 14.42% and 14.75% relative L2. Both met the 15% limit after correcting
the FP32 accumulation order. Earlier failures remain in the record.

The [five-tier Thor comparison](docs/evidence/qwen4-35b-read-overlap-20261231/README.md)
tested ordered sparse attention and overlapped shared prefix reads with
verification. Both builds preserved the FP32 accumulation order and BF16 KV.
Compared with the [previous engine](docs/evidence/qwen4-35b-row-pair-20261231/README.md),
median decode throughput rose by 3.21–6.13%. All 15 requests delivered the
first token and finished sooner. The first 200K request reached its first
token in 196.16 seconds, down from 199.86. Median prefix restore time
fell by 37.52% across the two 200K cache hits. All 11 retrieval checks
passed. Both builds used
`--max-len 208896 --max-prefill 8192 --request-deadline-ms 5400000`.

A [second comparison](docs/evidence/qwen4-35b-ordered-prefix-20270101/README.md) used
`--max-prefill 4096` for both builds. It combined lossless GDN weight
layouts, ordered hyperconnection projections, prefill convolution and
lossless prefix storage. Median decode throughput rose by 2.78–3.15%
across the five tiers. All 15 requests finished sooner. On the eight
prefix cache hits, time to first token rose by 10–133 ms. The prefill limits
differ between studies, so the gains cannot be combined.

On the same Thor with 1K, 4K and 16K natural prompts and 256 output
tokens, q4t decoded 36.38–37.39 tokens/s versus 42.45–42.74 for
[vLLM](docs/evidence/qwen4-35b-staging-20261230/README.md).
Time to first token was 3.59–3.76 times as long for q4t. Both engines
ran with MTP and all other speculation disabled. General long-context
quality and sampling equivalence remain unverified.

**PLE SSD Stream** reads pages of a 51.2 GB FP8 n-gram embedding table from local NVMe
using Linux `io_uring`. The second backbone layer (index 1) uses this table. Reading on
demand avoids pinning the entire 47.68 GiB table in memory. The host waits for reads and
row reordering to finish before submitting asynchronous GPU transfers. The file cache,
page pool, pinned staging buffers, and GPU scratch space all consume unified memory.
How much I/O overlaps with previously submitted GPU work depends on scheduling.

<a id="能力概览"></a>
## Capabilities

| Entry point | Features | Before use |
|---|---|---|
| Inference engine | Text generation, image and video understanding, tool calls, structured output | `serve` listens on `127.0.0.1:8000` by default. Visual input requires `--allow-media`. |
| Application APIs | Chat, Responses, files and retrieval, Batch, Assistants, Agents, and real-time sessions | The [OpenAPI bundle](docs/serve-openapi-bundle-v1.json) describes the API surface. Check [tested SDK combinations](docs/SDK_METHOD_COMPATIBILITY.md). Audio, retrieval, and external tools have separate configuration requirements. |
| Local service from source | C++ startup, supervision and durable stop on a trusted host | Loopback only. Keep `q4t-guardian` alongside `q4t`. |
| Registered service | Native authentication, optional TLS, quotas, fault recovery, and rollback | Verify the [registered primary and fallback packages](docs/STATUS.md#当前实际默认) separately. The rev800 control plane runs in C/C++. nginx and systemd are optional. |

The model configuration allows 262,144 tokens. The example below uses a single sequence
with a 208,896-token limit. For deployment, check the [selected package](docs/STATUS.md#当前实际默认)
and its capacity profile. The [acceptance queue](docs/DELIVERY_QUEUE_2026-12-12.md#当前有限队列)
tracks media operations awaiting backends, the outstanding service-wide physical memory limit,
and the pending 24-hour stability run.

<a id="从哪里开始"></a>
## Getting started

| Task | Resources |
|---|---|
| Understand the design | [Model](#model) · [Hardware](#hardware-and-toolchain) · [Architecture](docs/ARCHITECTURE.md) |
| Connect to a server | [Verify a client](#verify-client-packages-offline) · [API examples](docs/SERVE_API_GUIDE.md) · [Audio and real-time sessions](#native-audio) |
| Run from source | [Build](#build) · [Run](#run-the-server) · [Runtime options](docs/SERVE_USAGE.md) |
| Deploy and troubleshoot | [Service management](#managed-deployments) · [Monitoring and recovery](docs/SERVE_OPERATIONS.md) |
| Contribute | [Project status](docs/STATUS.md) · [Development conventions](AGENTS.md) · [Evaluation](docs/EVALUATION.md) |

<a id="离线核对客户端"></a>
## Verify client packages offline

If a write loses its reply, use the [offline recovery guide](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.md#check-a-lost-write-before-doing-anything-else)
in tools source `b62cc3141`. Match the verb, path template including the beta selector
and exact SDK version. A later GET reports current state. Keep the original operation
pending if its outcome is unknown. The same checkout provides 20 first-send methods
for new operations. No engine or model is needed for the lookup.

Use the [Batch and Evals clients](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.md#batch-results-and-evals)
from that checkout. Verify the 18 entries with `sha256sum -c batch-evals.sha256`
in the tools root. For ongoing jobs, keep the issuing client, original request,
key and checkpoints. Keep shared project and tenant settings unchanged.

Client-only applications can use the [independent tools repository](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.md#chat-and-responses-clients)
at `b62cc3141`. Its `tools/client_handoff.py` builds the three archives
below from a shallow checkout. The tools repository also offers
[`--release-lookup`](docs/SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包) for new Chat and Responses
lookups. Supply an approved record separately. The Node lookup client needs
Python 3 on the client machine. Keep the original package, directory and
checkpoints for each existing operation. New automatic Responses lookups
use `responses-release-v7`. Keep the entire private directory, including
`poll-key`, to verify progress across both turns. Older readers cannot open v7.
The tool continuation and project title packages [check tool IDs](docs/SDK_METHOD_COMPATIBILITY.md#查回动作工具声明和代理身份)
before returning ordinary or beta input pages. Keep the last confirmed cursor on an error.
All four clients check image and file
sources in submitted, retained and returned Responses tool results before
dispatch or recovery. If a stream contains conflicting sources or a
finished tool result omits `output`, the client keeps the last confirmed
cursor and stops without a fallback request.
The clients also check the [effective image compression mode](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文).
Once the service reports the [effective output limit](docs/SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限),
the readers save it in `q4t_rc6` checkpoints. Readers released before `q4t_rc6` cannot open that format.
When [polling a background response](docs/SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应), save the verified
`q4t_rp1` receipt and pass the restored notice as `pending`. An ID alone cannot recover earlier observations.
Resume each operation with the client that issued its checkpoint.
Streaming GETs preserve explicit [padding settings](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-原请求和续流参数) during resume and full replay.
Keep the original request and verify its controls before dispatch.
For [spoken Responses](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断),
omit `q4t_audio` for text alone. Stop on an invalid audio event and preserve the last trusted cursor.
Review the [input rules](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-工具结果中的媒体) before using an earlier package.

For new work involving
[project queries, journal inspection, Files pagination and legacy function conversion](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.md#project-queries-journal-inspection-and-files), use the tools source checkout at `b62cc3141`.

For [multi-round Chat queries with the Node SDK](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.md#query-project-records-with-the-node-sdk), use tools source `06b20eca9`.
Python on the client checks the captured response and records each tool call.
If the follow-up disconnects, inspect the original journal before deciding how to proceed.
The service runs independently of these clients.

For new [cache groups and visual queries](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/bb755f7b58b92277df1440cf44b8e7088de54957/README.md#cache-groups-and-visual-queries), use tools source `bb755f7b5`.
Preparing a group needs a local tokenizer. Video sampling runs in a CPU worker.
These examples require a source checkout and ship separately from the four
client archives. Run them on the application machine. Keep approved records
and journals private.

From a trusted **tools** checkout at `b62cc3141`, use Python 3.11 or later, Git with
`archive --mtime` support and GNU gzip to build and verify the
standalone Python and Node.js client archive. This operation requires no model, GPU,
or running service.

```sh
package=$(python3 -IB tools/client_handoff.py --build |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["archive"])') &&
python3 -IB tools/client_handoff.py --check "$package"
```

The output identifies the commit, archive path, SHA-256 digest, and `files`. The default
archive contains eight files. For the [ten-file tool follow-up package](docs/SDK_METHOD_COMPATIBILITY.md#工具续答独立包),
add `--tool-followup` to both commands. Choose `--project-title` for the sixteen-file
package with Chat, tool continuation and project title verification.
The tool writes to `build/clients/` and leaves
the server unchanged. After extraction, or when using source files, [verify the application directory](docs/SDK_METHOD_COMPATIBILITY.md#核对应用目录).
For installed clients, check [which operations each distribution supports](docs/SDK_METHOD_COMPATIBILITY.md#选择和核验客户端).

Disable automatic SDK retries when creating a stored resource. If the connection drops,
look up the resource by ID. If the ID never arrived, check whether that version can retrieve
the creation receipt. Avoid resubmitting a generation while its outcome is unknown.

<a id="目标模型"></a>
## Model

- `qwen4_exp` has 48 layers, with 36 linear-attention and 12 full-attention layers.
- Each MoE layer routes to 10 of 512 experts and uses a shared expert. Quantization is NVFP4 W4A4.
- Grouped-query attention uses 24 query heads, two key/value heads, a head dimension of 256, and interleaved MRoPE.
- PLE performs 16 deterministic lookups per token. Each FP8 row occupies 160 bytes in a 51.2 GB table.
- Multi-token prediction (MTP) uses a single full-attention layer for speculative decoding.
- A 27-layer vision transformer processes images and video.
- The model context limit is 262,144 tokens. The largest nominal context in the formal HTTP evaluation matrix is 204,800 tokens.

<a id="硬件目标"></a>
## Hardware and toolchain

| Component | Target |
|---|---|
| GPU | NVIDIA Thor, SM110a, 20 SMs |
| Memory | Unified LPDDR5X. Linux reports about 122.9 GiB of `MemTotal` on the development system. |
| CPU | 14 Arm Neoverse V3AE cores |
| Storage | NVMe SSD |
| Toolchain | CUDA 13.3, CMake 4.0+ (4.4.3 via pip), g++-14 via apt on aarch64 |

<a id="构建"></a>
## Build

The default `q4t` target builds both executables without invoking the Python service
builder. Use a native CMake executable if your distribution's launcher uses Python.
The [standalone development tools](https://github.com/thomas-hiddenpeak/qwen4-thor-tools)
provide GDN and MRoPE references, prefill estimates, image and video preprocessing
fixtures, a local Chat workload and the verified application clients.
Building or running the engine never fetches that repository.

The first formal release targets a C/C++ production stack. Reviewed C and C++
libraries such as OpenSSL may remain while we remove dependencies on other
languages from the build, deployment, service and recovery paths. We plan to
replace the remaining third-party libraries after that release. The OS, standard
C/C++ runtimes and required CUDA interfaces form the platform baseline.
The [dependency inventory](docs/ARCHITECTURE.md#生产依赖边界) tracks the remaining
work. The default build rejects new direct ELF dependencies.
The [native tokenizer scanner](docs/evidence/native-text-20261224/README.md)
implements both pinned split patterns. [Native Unicode processing](docs/evidence/unicode-native-20261224/README.md)
provides NFC, character properties and case folding. [Japanese and Korean
audio alignment](docs/evidence/native-wordbreak-20261224/README.md) uses
a built-in word splitter and fixed [dictionary data](third_party/licenses/unicode/word-break/README.md).
The engine and Guardian pass the direct ELF audit without ICU. Run
`q4t_strict_direct_links` to repeat it after a build.
PLE uses the Linux `io_uring` interface directly. It needs the
kernel headers at build time and permission to create a ring at runtime.
The [Thor check](docs/evidence/ple-native-20261224/README.md) covers builds
from current source. Older packages retain their original dependencies.
Static code, dynamically loaded libraries and subprocesses need separate checks.

The examples use `.q4t-work/dev-build`. On a deployed device, `build/q4t` may be a
symbolic link managed by the release transaction. Keep development builds separate.
For device tests, [hold one exclusive lease](AGENTS.md#硬性约定) for the entire stage.

```bash
# CMake 4.x maps CMAKE_CUDA_STANDARD 23 to nvcc --std=c++23.
#   pip install --user --break-system-packages cmake==4.4.3
# Use g++-14 as the nvcc host compiler. GCC 13 silently ignores this C++23 setting.
#   sudo apt-get install g++-14 pkg-config \
#     libssl-dev libreofficekit-dev
# The existing switch enables native constrained decoding. No XGrammar, DLPack or Rust is needed.
cmake -S . -B .q4t-work/dev-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CUDA_HOST_COMPILER=g++-14 \
  -DQ4T_CUDA_ARCHITECTURES=110a -DQ4T_ENABLE_XGRAMMAR=ON
cmake --build .q4t-work/dev-build --parallel
```

For development tests, [prepare the matching checkout](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.md#prepare-an-isolated-checkout)
first. From the engine root, keep the whole test run under one lease. Development
tests return a nonzero status on SKIP by default.

```bash
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/qa/.q4t-work/manual-tests/lease -- \
  ctest --test-dir "$PWD/.q4t-work/dev-build" --output-on-failure
```

<a id="使用"></a>
## Run the server

Prepare the [model assets](docs/MODEL.md), check that the device and port are available,
then start the local text server from the repository root. For direct use, run
`./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000`.
For the development example below, prepare `.q4t-work/qa` as above and keep startup,
requests, and shutdown within the same lease.

```bash
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/evalscope/gpu_exclusive.py --output .q4t-work/qa/.q4t-work/manual-serve/lease -- \
  "$PWD/.q4t-work/dev-build/q4t" serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896
```

While that lease is active, run `curl --fail http://127.0.0.1:8000/readyz` in a second
terminal to check readiness and `curl --fail http://127.0.0.1:8000/v1/models` to list models.
Stop the process you started when finished.

For Flash, `serve` loads MTP by default. The [35B server](docs/QWEN4_35B_NVFP4.md)
requires `--no-mtp`. Chat defaults to temperature 1. Speculative decoding on Flash
requires an [eligible request](docs/SERVE_USAGE.md#使用). Use `--no-mtp` for ordinary
decoding. See the [standalone draft head guide](docs/SERVE_USAGE.md#独立草稿-head-与启动校验)
for `--mtp-subset-head DIR` artifacts and rollback.

<a id="完整会话缓存"></a>
### Full session cache

Set the cache directory and session ID using the [private session configuration](docs/SERVE_USAGE.md#完整会话缓存).
The [prompt cache examples](docs/SERVE_API_GUIDE.md#chat-提示缓存) explain Chat content-block breakpoints and TTLs.

<a id="跨会话公共prefix共享"></a>
### Shared prefixes across sessions

Review the [scope and isolation requirements](docs/SERVE_USAGE.md#跨会话公共prefix共享) for public prefix reuse.

<a id="原生服务入口与可选前置"></a>
## Managed deployments

### Supervise a local server from source

Use a **trusted host**. The default loopback listener is unauthenticated.
Use it only on a single-user host. Keep both executables and the model in
place until you perform a verified, stopped change.
Set `MODEL_DIR` to the read-only model directory and `GPU_LOCK` to the existing
regular lock file shared by **all** GPU users on this device. Never create a
per-service substitute. Use a new private state path. Run `init` only once.

```bash
q4t=.q4t-work/dev-build/q4t
state=.q4t-work/local-service
"$q4t" service init --state "$state" --model-dir "$MODEL_DIR" --port 8000 --lease "$GPU_LOCK"
"$q4t" service check --state "$state"
"$q4t" service start --state "$state"
"$q4t" service status --state "$state"
"$q4t" service stop --state "$state"
```

Use `run` in place of `start` for foreground operation. Development tests must
hold the [shared lease](AGENTS.md#硬性约定) with `--inherit-lease` across the
whole test including shutdown. The default profile uses one sequence, a 2,048-token
prefill limit and an 8,192-token context. Cold start needs an idle NVML observation.
Once serving, loss of telemetry alone leaves a healthy model running. A second
unexplained model exit triggers persistent quarantine. Preserve the state directory
for investigation if a stop is unconfirmed or a grant remains active.

The native supervisor requires a fresh observation of at least 4 GiB of
available host memory before granting a new model launch. It verifies
headroom again before spawning, including after any quota delay. A low
or missing reading holds the existing grant without another debit. Check
`model_launch_memory` in `service status`. During operation,
`guardian_memory` tracks a 1 GiB critical floor. Two seconds of continuous
readings below that floor trigger cleanup of the owned controller and model.
The gateway can stay up and reject requests until recovery. Restart limits
still apply. `last_pressure_generation` identifies the last affected model
during this supervisor's lifetime, or zero if none. These checks provide
[pressure protection](docs/evidence/native-memory-20261224/README.md).
They do not reserve memory or enforce a physical RAM cap.

If the engine refuses startup for insufficient memory, the supervisor
keeps the launch debit and backs off. A verified refusal can raise
`model_launch_floor_mib` for the lifetime of the supervisor. Check
`model_launch_memory` before retrying. The engine always checks its own
memory needs, including the configured headroom.

Keep model directories read-only and separate from object storage. Place
the state directory and lease outside them. On new source builds, `init`
reads every managed model file in full once. Allow time for this operation.
`service version-status --state "$state"` reports `model_content` for the
checkpoint and `model_inventory` for its location. Each launch checks the
inventory and top-level JSON. A failed check blocks new launches. Status
and stop remain available.

To move an identical checkpoint, stop the local service and confirm
`stop_durable` and `cleanup_confirmed`. Set `selection` to the current
`version-status` selection and `new_model` to the new absolute, canonical
directory. Keep the original until the new location passes verification.

```bash
"$q4t" service rebind-model --state "$state" --expected-selection "$selection" --model-dir "$new_model"
"$q4t" service check --state "$state"
```

This rehashes the new copy and updates both local program selections
without resetting recovery history. An older instance with an inventory
also needs the original files for its first move. An instance with a null
inventory only pins `config.json` and cannot use this command.
For [registered v30 packages](docs/SERVE_ACCESS.md#托管主备的模型部署记录)
the administrator must approve the new location separately. Existing v28
and v29 packages, including rev798, keep their original checks.

For a previously approved recovery package, the source build offers a
[read-only profile check](docs/SERVE_ACCESS.md#源码版恢复资格核验).
Supply the trusted release digest separately. This check leaves the
active selection and startup permissions unchanged.

For a different capacity, add `--capacity-config FILE` to the **initial**
`service init` command. Use a regular JSON file of at most 16 KiB. For example,
the following profile was tested on Thor with the structured backend enabled.

```json
{"version":2,"max_seq":2,"max_len":12288,"max_prefill":1536,"max_tokens":96,
 "max_inflight_requests":6,"max_queued_requests":3,"request_deadline_ms":90000,
 "min_available_memory_mib":1536,"memory_recovery_margin_mib":256,
 "startup_memory_headroom_mib":3072}
```

`service version-status --state "$state"` shows the resolved settings. The file
is read once. Builds without a structured backend reject explicit profiles
before initialization, upgrade or startup. Each model generation must match
the stored limits and have a structured backend before the controller
reports business readiness. An actual
mismatch quarantines the service. Preserve that state and use a new directory
for corrected settings. Profiles support text v1 and v2, with single-slot
media available in v2. Private MPS ownership still requires the registered
manager. See the [capacity contract and checks](docs/evidence/native-capacity-20261224/README.md).

To set Chat names, aliases and optional backends, add
`--model-profile-config FILE` to `service init`. Replace the example path
with the installed model directory. The manager imports this file once.
Use `service version-status` to view `model_profile` with paths removed.
Optional models load on demand. Exercise each required endpoint before
deployment, since core readiness does not verify every model. See
[configuration and failure handling](docs/SERVE_ACCESS.md#源码版模型配置).

```json
{"version":1,
 "model_names":{"name":"qwen3.8-flash-next","aliases":["thor-managed"]},
 "native_embedding":{"directory":"/opt/q4t/models/qwen3-embedding-0.6b"}}
```

For a stopped managed installation, use the read-only
[`service verify-recovery` check](docs/SERVE_ACCESS.md#源码版托管重启账本核验)
to inspect restart history and quarantine. It keeps the registered manager
in control. Keep the existing directory and use its matching recovery
procedure if the check reports an interrupted transaction.

For installations with outer supervision, add `--outer required` to check
both journals. An enabled supervisor can coexist with a stopped core.

For a registered v28 package, add `--deployment required` to the
[profile and selection check](docs/SERVE_ACCESS.md#核对实际登记的默认程序).
It verifies that the default links, files and release records match the
approved package. This read-only check grants no launch permission.

Administrators can build the separate `q4t_resource_control` target for
[independent cgroup v2 installations](docs/SERVE_ACCESS.md#独立资源组管理).
New local instances can [pin a resource group](docs/SERVE_ACCESS.md#绑定资源组并启动)
and start through the matching `q4t-resource-enter` program. Use trusted
root-controlled paths. Device authorization remains separate.

To select object storage at initialization, add
`--application-state-config FILE` to `service init`. The manager reads the file
once. An empty directory in the example selects `$state/application-objects`.
Omitting the option keeps the existing environment-derived path. Use a
private directory dedicated to this service. Changing directories will not
move existing data. Preserve the selected path, client identities and limits
when switching programs. See the [storage and rollback checks](docs/evidence/native-objects-20261224/README.md).

```json
{"profile":"q4t-objects-v1","directory":"","max_object_mib":16,
 "max_client_mib":64,"max_total_mib":256,"max_client_objects":1000,
 "max_total_objects":10000,"io_timeout_ms":2000}
```

For the private connection from a trusted gateway, add `--client-policy-file FILE`
to `service init`. Keep this private file at its original path. Each generation
checks its contents before accepting traffic. The local operations endpoints
still require a trusted host. Removing the file does not revoke active access.
Keep gateway credentials private. See [policy checks and rollback](docs/evidence/native-policy-20261224/README.md).

Use the native gateway from the same build for new supervised gateways.
An incompatible program is rejected during initialization. This requirement
does not apply to an independent reverse proxy.

To supervise the gateway too, build `q4t_ingress`, install `q4t-ingress` with
mode 0755 and add `--ingress-config FILE` alongside the client policy at init.
Use a new state directory. Pin the absolute executable path and SHA-256 in
the private file. Keep the backend and operations ports on loopback. Only
expose the gateway listener. Non-loopback listeners require TLS, which still
loads OpenSSL 3. Use independent Bearer keys for each client. See the
[configuration example](docs/SERVE_ACCESS.md#源码版固定客户网关) and
[recovery results](docs/evidence/native-gateway-20261224/README.md).
[Application encryption and protocol checksums](docs/evidence/native-crypto-20261224/README.md)
run in C++ in this source tree. HTTPS file downloads and SIP signaling still use OpenSSL.
The [SIP media worker](docs/evidence/native-sip-audio-20261227/README.md)
handles G.711, DTMF, RTP, RTCP and media protection in C++ without GStreamer.
Opus still requires the system libopus library. WebRTC still uses GStreamer.
[FLAC speech output](docs/evidence/native-flac-20261227/README.md) uses
the built-in C++ encoder for both complete and streaming audio. FLAC input
decoding still uses the system media stack.
The registered binaries retain their original dependencies.
New gateway states support [live key rotation and revocation](docs/SERVE_ACCESS.md#源码版在线轮换和撤销)
for existing client IDs. Check `managed_access` in `version-status`. Use
`access-propose`, `access-apply` and `access-status` with the same private state.
Confirm `live_applied` before relying on a revocation. A running gateway
keeps the last applied keys if a read fails. Original v1 gateways keep fixed
keys. New gateway states with a v3 or v4 backend policy also support
[live client limits](docs/SERVE_ACCESS.md#源码版在线调整客户限额).
Check `managed_limits`, then use `limits-propose`, `limits-apply` and
`limits-status`. Confirm that new client slots are live before assigning
keys. Check `usage-status` after a restart. Existing gateway state formats
v1 and v2 keep their fixed backend limits.

For policy versions 3 and 4, a planned stop saves settled usage in the private
state directory. The next generation can resume the same minute on the same
boot. After an uncertain stop, a reboot or an invalid snapshot, allow a full
minute for the quota gate. Version 2 always observes that gate on restart.
A direct `serve` process has no manager to transfer its counters. See
[quota handoff and recovery](docs/evidence/native-usage-20261224/README.md).

### Change a local engine and Guardian together

Stop the local service first. Keep both original files in place. Install the
new `q4t` and its matching `q4t-guardian` in a separate directory. Set `next`
to the new executable path and obtain both SHA-256 values from a trusted build
record. Read the current `selection` into `expected` before upgrading.

```bash
"$next" service version-status --state "$state"
"$next" service upgrade --state "$state" --expected-selection "$expected" \
  --engine-sha256 "$engine_sha" --guardian-sha256 "$guardian_sha"
"$next" service check --state "$state"
```

For a gateway managed by the same service, the two-program command keeps
the executable from the original configuration. To change it, install the
matching `q4t-ingress` in the new directory with mode 0755. Add
`--ingress-sha256 "$ingress_sha"` to the upgrade command. Use the SHA-256
from the same trusted build. Check `active.gateway_sha256` and confirm
`active.gateway_source` is `release`. Keep supplying this option on later
upgrades. Preserve the original private files, previous executables, and
current state. See the [gateway rollback test](docs/evidence/native-release-set-20261224/README.md).

Start explicitly with the selected executable. A switch preserves the ledger
and keeps one previous selection. To roll back, stop again, refresh `expected` from
`version-status`, then run `"$next" service rollback --state "$state" --expected-selection "$expected"`.
This restores the previous profile in its original format. Use the original executable from
then on. If a commit is uncertain, inspect the selection before taking action.
Keep the upgraded CLI available until rollback is complete.

### Operate a registered deployment

Use `q4t service verify-access --state DIR --service-id UUID` from the source
build to inspect the [durable access policy](docs/SERVE_ACCESS.md#源码版托管密钥核验).
It reports a revision, digest and counts. Check the live gateway separately
to confirm that a rotation or revocation has taken effect.

Check [durable client limits](docs/SERVE_ACCESS.md#源码版托管限额核验) with
`q4t service verify-limits --state DIR --service-id UUID` from the source
build. It reports the revision, digest and counts without exposing clients
or credentials. Live enforcement requires a separate model acknowledgement.

Check a managed installation's [usage journal](docs/SERVE_ACCESS.md#源码版托管用量核验)
with `q4t service verify-usage --state DIR --service-id UUID`. The source
build reports the last durable phase without changing quotas or starting a model.

Use the source build's [offline profile check](docs/SERVE_ACCESS.md#源码版恢复资格核验)
to validate both model commands and private policy bindings in an approved
v28 package. It prints a redacted summary and never starts the service.

The source build can [initialize and publish a managed service](docs/SERVE_ACCESS.md#原生初始化与停机发布)
in a separate workspace. Use `managed-init` to create stopped state,
`managed-publish` to select an approved v28 package and `managed-rollback`
to return to a retained generation. These C++ commands preserve client
and recovery records. Retry interrupted writes with the same request ID
and arguments. For a stopped transfer between
registered roots, supply both cycle IDs. The manager restores the target's
last verified checkpoint, including any spent fallback or terminal fault.

To [inspect a registered version cycle](docs/SERVE_ACCESS.md#源码版版本周期核验),
run `q4t service verify-versions` with the approved service, state, package,
manifest and model directory. Supply `--version-cycle-id` on registered
starts and resumes. For a qualified pair, the C++ Guardian can
switch once after an independently verified fatal signal. It admits traffic
only after fresh controller, model and gateway generations confirm takeover.
A second verified version fault blocks further launches in that cycle.
Core quarantine takes precedence and survives a transfer. The source build adds
[stopped registration and repair deployment](docs/SERVE_ACCESS.md#原生修复登记和设备部署).
The [standalone control kit](docs/SERVE_ACCESS.md#独立托管包) builds the
managed operator independently of the engine. Its `bin/q4t` accepts
managed service and inspection commands. Use the engine for direct serving
and local instances. The gateway still requires OpenSSL for TLS.
[Assemble and verify the managed programs](docs/SERVE_ACCESS.md#托管程序组装)
to check all eleven executables against both build manifests. The resulting
directory has no deployment approval or model configuration.
Run `q4t service qualify-release` to derive both directions of a sealed
pair from the two manifests and their acceptance records. This is a
read-only comparison. Registration also requires independent approval.
Use `managed-register` for the first cycle and `managed-deploy` for a
different, qualified primary. The v29 upgrade installs its own approved
fallback. Keep the v28 pair and its manager for a stopped rollback.
Inspect full history pools with `managed-deployment-plan`. Archiving
requires the reviewed plan digest. Both v29 and v30 require matching
read-only approval files for the primary and fallback manifests.

For a new checkpoint, use the [v30 qualification procedure](docs/SERVE_ACCESS.md#生成原生容量记录).
The issuer verifies the full weights and the model directory observed on
every trial. Each installation also needs an independent, administrator-owned
[model binding](docs/SERVE_ACCESS.md#托管主备的模型部署记录). A different
checkpoint needs its own capacity and business evidence. The stopped rev798
transfer preserves its history. It does not make retired weights runnable.

For a published v28, v29 or v30 installation, the source build now provides a C++
[status and stop client](docs/SERVE_ACCESS.md#原生查询与停止登记服务).
Run `q4t service managed-status` as the service owner. Supply `--state`,
`--service-id`, `--package` and `--manifest-sha256` from the verified
handoff. Use `managed-stop` with the same arguments only when you intend
to stop that installation. It succeeds once the stop is durable and cleanup
is confirmed. If the result is `UNKNOWN`, check status again before retrying.
For a qualified v28, v29 or v30 installation with process isolation and an enabled outer
supervisor, the source build also supports [foreground supervision](docs/SERVE_ACCESS.md#源码版托管前台运行)
with `q4t service managed-run`. Supply both revisions from the last stopped
status, the approved model directory and the exact GPU lease path.
For registered installations, also supply the current `--version-cycle-id`. The C++
supervisor runs without Python, nginx or systemd. An unavailable NVML reader
holds new starts and leaves healthy traffic running. Missing request progress
also degrades monitoring. A confirmed execution deadline closes admission
and requires a CUDA probe before another model can be authorized. Keep the original manager
and rollback pair for recovery.
After an interruption, use [managed recovery](docs/SERVE_ACCESS.md#源码版托管续跑)
to resume existing `RUNNING` intent with `managed-resume`. The offline
`managed-reconcile` command can retire verified prior-boot records while
preserving operator intent. Neither command overrides a durable stop.
For an interrupted journal rename, `managed-replay` can finish already
staged writes before you query the two revisions again.

To run independently of the terminal, place `--daemon` immediately after
`managed-run` or `managed-resume`. The same option works with the resource
entry below. The caller waits up to 360 seconds for business readiness.
`--startup-timeout-ms N` changes the wait (1–600000 ms). A timeout returns
`UNKNOWN` and leaves the owner running if it started. Use `managed-status`
before deciding whether to retry. This [background mode](docs/SERVE_ACCESS.md#源码版托管后台运行)
connects standard streams to `/dev/null` and does not install a boot service.

For an approved [independent cgroup v2 installation](docs/SERVE_ACCESS.md#托管服务的独立资源组),
an administrator can run `q4t-resource-enter managed-run` or
`managed-resume`. The supervisor stays in the outer group. Its Guardian and
all service roles enter the service group. A missing resource sample blocks
new admission while a healthy model keeps serving. If the owner disappears,
`q4t-resource-enter managed-reconcile` can retire pending records once the
original service group is empty and the recorded owners are gone. After a
reboot, verify the renewed installation first. Use the same entry with
`managed-resume` for an existing `RUNNING` intent. Preserve the original
state if a member is still present or ownership cannot be verified.

Keep the registered executable for gateway policies, TLS, client quotas, upgrades
and rollback. To reproduce the older Python dispatcher, configure a separate
build directory inside the pinned qualification checkout with `-DQ4T_ENABLE_LEGACY_SERVICE=ON`. This builds the matching
packaged Guardian. The default Guardian rejects legacy `--config` arguments
before opening a file. The packaged Guardian rejects native worker commands.
Keep each build with its own state and executables. Never point the local
profile at registered state or replace one executable in a qualified pair.
The [gateway guide](docs/SERVE_ACCESS.md#原生服务入口与可选前置)
covers native TLS, authentication, and optional reverse proxies. Review [operations and rollback](docs/SERVE_OPERATIONS.md)
before switching versions.

<a id="核对实际执行的服务管理代码"></a>
### Verify the running service manager

[Check the manager identity](docs/SERVE_ACCESS.md#核对实际执行的服务管理代码) for both primary and fallback packages.

<a id="托管-shell-读取项目回执"></a>
### Read project records from a managed shell

See the [restricted project record example](docs/SERVE_ACCESS.md#托管-shell-读取项目回执).

<a id="原生音频"></a>
## Native audio

The [audio and real-time guide](docs/SERVE_AUDIO.md) lists voice models, consent requirements,
optional codecs, and supported use cases.

<a id="文档"></a>
## Documentation

- [AGENTS.md](AGENTS.md) introduces the project and its development conventions.
- [docs/](docs/README.md) covers status, architecture, milestones, and development logs.
- [Reference projects](docs/REFERENCE.md) live in the local, read-only `reference/` directory, outside the Git distribution and the build.

<a id="参考项目"></a>
## Reference projects

| Project | What we studied |
|---|---|
| [qwen35-thor](https://github.com/thomas-hiddenpeak/qwen35-thor) | Architecture of a Qwen3.5 engine on the same hardware |
| [sglang-ssd-stream](https://github.com/garnermccloud/sglang-ssd-stream) | PLE SSD Stream |
| [vLLM](https://github.com/vllm-project/vllm) | The `qwen4_exp` implementation, including MTP and QSA |
| [OpenAI tunnel-client](https://github.com/openai/tunnel-client) | The pinned MCP tunnel wire protocol under Apache-2.0. The [native broker and agent](docs/SERVE_MCP_TUNNEL_2026-11-16.md) work independently of this program. |
| [Qwen3 Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | Dedicated weights and architecture and tokenization contracts under Apache-2.0. The [native backend](docs/SERVE_NATIVE_EMBEDDING_BACKEND_2026-11-11.md) passed targeted application tests. Obtain weights separately. |
| [thor-probe](https://github.com/thomas-hiddenpeak/thor-probe) | Hardware probing |
| [thor-bench](https://github.com/thomas-hiddenpeak/thor-bench) | Hardware performance baselines |
| [KVMem](https://github.com/kvmem/kvmem) | Session identity, state restoration, storage leases, and failure handling for the SSD session cache |
| [NInfer](https://github.com/Neroued/ninfer) | MTP scheduling, exact metadata, scratch buffer reuse, and the separate draft head. This project uses an explicit 65,536-row BF16 subset. |
| [Strata](https://github.com/Niko1221/Strata) | Suffix proposals with fixed k=3 here, session boundaries in hybrid models, and slot management |
| [Megatron-LM / Inference](https://github.com/NVIDIA/Megatron-LM) | MoE diagnostics using fixed expert IDs and current scores, upload ownership, negative numerical controls, and scheduling lifetimes |
| [ActKV community implementation](https://github.com/melis2023/kvmem-actkv) and [actkv-open (unofficial)](https://github.com/Maurya30/actkv-open) | Research on LRFU, confidence budgets, and KV eviction and movement. Scoring and approximate eviction remain research topics. |

The [five-project review](docs/REFERENCE_LEARNING_CLOSEOUT_2026-10-29.md) records the revisions
examined, changes adopted, validation limits, and conditions for revisiting deferred work.
See [reference notes](docs/REFERENCE.md) for the remaining projects.

<a id="许可证"></a>
## License and third-party notices

The project code uses the MIT license. The terms set by each model publisher apply to its weights.

- Unicode 15.1 character tables are generated offline from the Unicode Character
  Database. See the [source digests and license](third_party/licenses/unicode/README.md).
- English METEOR grading in source builds runs in a sandboxed C++ worker with a
  fixed [WordNet 3.0 lexicon](third_party/licenses/wordnet/README.md) and a
  [C++ adaptation of the NLTK Porter stemmer](third_party/licenses/nltk-porter/README.md).
  The [offline Python reference](https://github.com/thomas-hiddenpeak/qwen4-thor-tools#english-meteor-reference)
  is maintained separately. Hosted Python programs and user-defined Python
  graders require CPython 3.12 in an isolated worker. The retained rev796
  METEOR grader also uses CPython.
- In source builds, C++ manages the [virtual workspace and program replay](docs/evidence/native-workspace-20261227/README.md).
  The [hosted shell](docs/evidence/native-shell-promotion-20261227/README.md)
  now runs in an isolated C++ worker by default, with a 32 MiB limit on live
  interpreter allocations. It needs no script or host shell. The static help
  text retains the [just-bash license](src/server/contracts/shell_help.inc).
  In the pinned qualification checkout, set `-DQ4T_ENABLE_LEGACY_SHELL=ON` and
  [prepare its pinned asset](tools/serve_responses/shell_runtime/README.md).
  This replaces the experimental switch. The retained rev796 pair still
  uses its original worker.
- Native programmatic tools use the QuickJS core dated 2026-06-04 (MIT, Fabrice Bellard and Charlie Gordon).
  See the [source inventory](third_party/quickjs/SOURCE.json) and [license](third_party/licenses/quickjs/LICENSE).
  The isolated worker excludes qjs, Node.js, and OS modules. See the [implementation and acceptance plan](docs/SERVE_PROGRAMMATIC_TOOLS_2026-11-13.md).
- The isolated skill worker reads SKILL.md front matter in
  [project C++](docs/evidence/native-skill-20261224/README.md).
  [ZIP processing](docs/evidence/native-zip-20261224/README.md) uses built-in
  readers for stored entries, DEFLATE, BZip2, LZMA, Zstandard, XZ and PPMd.
  [Legacy ZIP codecs](docs/evidence/native-codecs-20261224/README.md) run
  in the same isolated worker without libarchive.
  [Office XML and web page HTML](docs/evidence/native-markup-20261224/README.md)
  are parsed in C++. Some legacy character sets use the operating system's
  iconv interface. Retained rev796 uses libxml2 for markup, libarchive for
  all ZIPs and LibYAML 0.2.5 for manifests.
  See the [historical license](third_party/licenses/libyaml/COPYRIGHT).
- Responses and Conversations item definitions and Realtime message, event, and session schemas derive
  from the Apache-2.0 OpenAI Node SDK 7.47.0 [type declarations](third_party/licenses/openai-node/README.md).
  The development extractor pins TypeScript 5.9.3. The runtime does not bundle or run Node.js, TypeScript,
  or an SDK service. See [current status](docs/STATUS.md) for tested behavior.
- The native gateway uses the project's POSIX HTTP parser, process management, and JSON components.
  The optional tunnel header forwarding configuration and process tests draw on the
  [nginx 1.30.6 header variable implementation](https://github.com/nginx/nginx/blob/release-1.30.6/src/http/ngx_http_variables.c).
  No nginx code was copied. Default packages omit nginx. You need its executable only for optional
  nginx interoperability tests or if you explicitly select the legacy nginx gateway.
  Any future source imports must document their revision, origin, scope, and required copyright notices.
- Schema v2 format tests use [pinned JSON Schema Test Suite fixtures](tests/fixtures/schema_formats/README.md)
  under MIT. The source build checks internationalized hostname and email labels
  in C++ with [Unicode 15.1 data](third_party/licenses/unicode/README.md#internationalized-domain-labels).
  Send ASCII labels such as `xn--bcher-kva.example`. Validation never contacts DNS.
  The retained rev796 build still uses the system libidn2 interface for these checks.
  See the [schema v2 acceptance and release record](docs/SERVE_SCHEMA_V2_2026-11-08.md) and [current status](docs/STATUS.md).
- The source build uses [a native C++ encoder](docs/evidence/native-deflate-20261224/README.md)
  for transcription compression ratios and PNG previews. These paths no longer
  load the system zlib library. The [native WebP decoder](docs/evidence/native-webp-20261224/README.md)
  handles still images and thumbnails in the isolated file worker. The source
  build no longer needs WebP headers or libraries. Retained rev796 retains
  its original libraries. See the [format references](docs/REFERENCE.md#webp).
- The real-time noise suppression module drew on [this SpeexDSP revision](https://github.com/xiph/speexdsp/tree/7a158783df74efe7c2d1c6ee8363c1e695c71226).
  The FFT, spectral estimation, and Wiener filter implementation uses fixed buffers and was developed
  independently. It neither copies nor links SpeexDSP. The [reference notes](docs/evidence/serve-noise-reference-20261119/README.md)
  distinguish this module from later speech and API tests.
