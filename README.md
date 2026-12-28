# Q4T v0.1.0 for Jetson AGX Thor

[简体中文](README.zh-CN.md)

Run Qwen3.8-Flash-Next on one Thor using C++23 and CUDA. Choose a direct HTTP server or a supervised local service. Both examples bind to loopback. Use a trusted, single-user machine with exclusive access to the GPU. The local endpoint has no authentication.

## Requirements

Linux aarch64, Jetson AGX Thor (SM110a), a compatible NVIDIA driver, CUDA runtime 13, cuBLASLt 13, a compatible GNU C++ runtime and local NVMe storage. The reference system uses Ubuntu 24.04 and CUDA 13.3. Linux must allow io_uring. Allow room for the model, the page cache and the server. Keep other GPU workloads stopped.

Obtain [Qwen3.8-Flash-Next-NVFP4-SSD-Stream](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream) separately under its publisher’s terms. Keep the tokenizer, model shards, MTP files and PLE sidecar in their original layout. PLE reads the 51.2 GB FP8 table from NVMe on demand. Treat the model directory as read-only.

## Build the native pair

Use CMake 4.x, Ninja, g++-14, the CUDA 13.3 toolkit, Linux headers, pkg-config and the OpenSSL and LibreOfficeKit development headers. On Ubuntu the latter packages are `libssl-dev` and `libreofficekit-dev`. Start at the root of a fresh source extraction. Choose a job count appropriate for your machine.

```bash
cmake -G Ninja -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=/usr/bin/g++-14 -DCMAKE_CUDA_HOST_COMPILER=/usr/bin/g++-14 \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda-13.3/bin/nvcc \
  -DQ4T_CUDA_ARCHITECTURES=110a -DQ4T_BUILD_TESTS=OFF \
  -DQ4T_ENABLE_XGRAMMAR=ON -DQ4T_ENABLE_NATIVE_TLS=ON \
  -DQ4T_ENABLE_LEGACY_SERVICE=OFF -DQ4T_ENABLE_LEGACY_SHELL=OFF
cmake --build build --target q4t q4t_guardian --parallel 8
cd build
chmod 755 q4t q4t-guardian
./q4t version
```

The XGrammar switch selects the native constrained decoder. The build uses the in-tree C/C++ sources. Neither the tools repository nor a running service is required. This export contains the native sources, supporting CMake inputs, selected test sources and the mandatory template fixtures. Use the full development checkout and pinned tools for the wider tests, archived evidence and optional workflows.

## Direct HTTP inference

Run as a regular user. Set the actual path to the read-only model. Reserve a fresh private directory for application state. Stop this server with Ctrl+C before trying supervision.

```bash
umask 077
export MODEL_DIR=/opt/q4t/models/Qwen3.8-Flash-Next-NVFP4-SSD-Stream
./q4t serve --model-dir "$MODEL_DIR" --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 2048 --max-len 8192 \
  --object-store-dir "$PWD/objects"
```

From another terminal, wait for HTTP 200 from `/readyz` before sending a request. The same check works for the supervised server.

```bash
curl -fsS http://127.0.0.1:8000/readyz
curl -fsS http://127.0.0.1:8000/v1/models
curl -fsS http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next","messages":[{"role":"user","content":"What is 19 + 23? Return only the number."}],"temperature":0,"reasoning_effort":"none","max_tokens":32}'
```

## Local supervision

Keep `q4t` and `q4t-guardian` together. Use a new state path outside the model directory. Set `GPU_LOCK` to the same existing regular file used by every cooperating GPU owner. On a dedicated host with no existing lease, create that file once and keep it. A separate lock per service does not coordinate access. Cold startup requires NVML to confirm the device is idle.

With `MODEL_DIR` set, initialize once. Set `GPU_LOCK` to the actual path before running this block. Use `run` for foreground supervision.

```bash
umask 077
: "${GPU_LOCK:?Set GPU_LOCK to the shared lease file}"
state="$(pwd -P)/local-state"
./q4t service init --state "$state" --model-dir "$MODEL_DIR" --port 8000 --lease "$GPU_LOCK"
./q4t service check --state "$state"
./q4t service run --state "$state"
```

From another terminal in the same directory, inspect readiness and stop the service. Wait for `STOPPED`. Use `run` again with the same state for a later start. Preserve the directory and the original executables if a stop is unconfirmed or a generation is quarantined.

```bash
state="$(pwd -P)/local-state"
./q4t service status --state "$state"
./q4t service stop --state "$state"
./q4t service status --state "$state"
```

## Scope and rollback

This release covers local inference and process supervision. It does not install a system service or the registered device pair. Weights, approval records, private configuration, live media workers and the network gateway are excluded from the binary. Optional features have separate dependencies. QuickJS is embedded for user code. User Python execution requires a compatible CPython runtime. The server and local supervisor do not use Python or Node.js to manage their lifecycle.

Stop and verify the current instance before switching. Keep the previous installation, original state and client journals together. Never restore new state into an older version or retry an uncertain write blindly. The earlier rev796 preview supports direct inference only.

Long-duration stability, cold startup without NVML, recovery across a host reboot, a service-wide hard DRAM ceiling and the complete OpenAI application API are not certified. See the release notes for the verified combinations.

[Release](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/v0.1.0) · [Development source](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/5498a93a910db89d87d4e447d6d04964cf4dc93f) · [Client tools](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/b62cc314117eea355708b3d7081ea4029766c48e) · [License](LICENSE) · [Third-party notices](third_party/licenses/)
