# Q4T v0.1.0 · Jetson AGX Thor

[English](README.md)

在单台 Thor 上使用 C++23 和 CUDA 运行 Qwen3.8-Flash-Next。可选择直接启动 HTTP 服务，或使用本机监护。两个示例都只监听回环地址。请在可信的单用户机器上独占 GPU 运行。本机入口没有鉴权。

## 运行条件

需要 Linux aarch64、Jetson AGX Thor（SM110a）、兼容的 NVIDIA 驱动、CUDA 13 运行库、cuBLASLt 13、兼容的 GNU C++ 运行库和本地 NVMe 存储。参考环境使用 Ubuntu 24.04 和 CUDA 13.3。Linux 需允许 io_uring。为模型、页缓存和服务预留充足内存。运行时保持其他 GPU 任务停止。

请按发布方的条款另行获取 [Qwen3.8-Flash-Next-NVFP4-SSD-Stream](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream)。保留分词器、模型分片、MTP 文件和 PLE 配套文件的原始目录结构。PLE 按需从 NVMe 读取 51.2 GB FP8 表。模型目录只读。

## 构建原生程序

使用 CMake 4.x、Ninja、g++-14、CUDA 13.3 工具链、Linux 头文件、pkg-config、OpenSSL 和 LibreOfficeKit 开发头文件。后两项在 Ubuntu 上对应 `libssl-dev` 和 `libreofficekit-dev`。从全新解压的源码根目录开始，按可用资源调整并行数。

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

XGrammar 开关选择项目原生约束解码器。构建使用包内 C/C++ 源码，无需工具仓或运行中的服务。本快照含原生源码、配套 CMake 输入、部分测试源码和必要的模板校验数据。如需完整测试、归档证据及可选流程，使用完整开发仓和固定版本的工具仓。

## 直接推理

以普通用户运行，设置只读模型的实际路径，使用全新私有目录保存应用状态。尝试本机监护前先用 Ctrl+C 停止这个服务。

```bash
umask 077
export MODEL_DIR=/opt/q4t/models/Qwen3.8-Flash-Next-NVFP4-SSD-Stream
./q4t serve --model-dir "$MODEL_DIR" --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 2048 --max-len 8192 \
  --object-store-dir "$PWD/objects"
```

在另一终端等待 `/readyz` 返回 HTTP 200，再提交请求。本机监护服务也可使用相同的检查。

```bash
curl -fsS http://127.0.0.1:8000/readyz
curl -fsS http://127.0.0.1:8000/v1/models
curl -fsS http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next","messages":[{"role":"user","content":"What is 19 + 23? Return only the number."}],"temperature":0,"reasoning_effort":"none","max_tokens":32}'
```

## 本机监护

保持 `q4t` 和 `q4t-guardian` 同目录。在模型目录之外选择新的状态路径。`GPU_LOCK` 应指向所有 GPU 使用方共同使用的已有普通文件。若是没有现有租约的专用主机，首次创建一次并保留。每个服务单独设锁无法协调访问。冷启动需用 NVML 确认设备空闲。

先设置 `MODEL_DIR` 和实际的 `GPU_LOCK` 路径。首次使用只初始化一次。使用 `run` 进行前台监护。

```bash
umask 077
: "${GPU_LOCK:?Set GPU_LOCK to the shared lease file}"
state="$(pwd -P)/local-state"
./q4t service init --state "$state" --model-dir "$MODEL_DIR" --port 8000 --lease "$GPU_LOCK"
./q4t service check --state "$state"
./q4t service run --state "$state"
```

在同一目录的另一终端查看就绪情况并停机，等待 `STOPPED`。以后用原状态目录再次执行 `run`。若停机未确认或发生隔离，保留状态目录和原程序。

```bash
state="$(pwd -P)/local-state"
./q4t service status --state "$state"
./q4t service stop --state "$state"
./q4t service status --state "$state"
```

## 范围与回退

本版提供本机推理和进程监护，不安装系统服务或设备登记主备包。二进制包不含权重、核准记录、私有配置、实时媒体工作进程和网络网关。可选功能有各自的依赖。内嵌 QuickJS 用于用户代码，用户 Python 程序需兼容的 CPython 运行时。服务和本机监护的生命周期管理无需 Python 或 Node.js。

切换前先停机并核实状态。保留旧安装、原状态和客户端日志。不要用旧版读取新版状态，也不要盲目重试结果不明的写入。此前的 rev796 预发行版仅支持直接推理。

尚未证明长稳、NVML 不可用时冷启动、跨宿主重启恢复、整服务 DRAM 硬上限或完整 OpenAI 应用 API 兼容性。实测组合见发行说明。

[发行页](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/v0.1.0) · [开发源码](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/5498a93a910db89d87d4e447d6d04964cf4dc93f) · [客户端工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/b62cc314117eea355708b3d7081ea4029766c48e) · [许可](LICENSE) · [第三方声明](third_party/licenses/)
