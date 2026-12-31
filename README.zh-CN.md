# Qwen4-Thor

[English](README.md) · [部署和验收范围](docs/DELIVERY_QUEUE_2026-12-12.md) · [文档导航](docs/README.md) · [工程治理](docs/ENGINEERING_GOVERNANCE.md)

在 NVIDIA Jetson AGX Thor (SM110a, Blackwell) 上为
[Qwen3.8-Flash-Next-NVFP4](docs/MODEL.md)
构建的原生 C++23 (host + device, CUDA 13.3) 推理引擎与应用服务。
可直接运行 `q4t serve`。当前源码还提供 C++ 实现的 `q4t service`，用于本机推理与监护。
登记版另有配套的服务管理程序、HTTP 入口与回退流程。

**开发者**可仅用本仓构建、运行原生引擎。[客户端与研发工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/63523ab4304c70fe0db945aaf27eeed49d5094c5/README.zh-CN.md)
在独立仓库维护。开发测试、GPU 租约、历史验收与旧版构建请先
[准备固定版本的工作区](docs/DEVELOPMENT_WORKSPACE.md)，默认示例使用 `.q4t-work/qa`。
引擎及登记服务不会拉取这些工具。

[构建](#构建) · [直接运行与参数](#使用) · [托管服务](#原生服务入口与可选前置) ·
[设备登记](docs/STATUS.md#当前实际默认) · [接口矩阵](docs/APPLICATION_SERVICE.md#api-兼容矩阵) ·
[客户端版本](docs/SDK_METHOD_COMPATIBILITY.md) · [待办与验收](docs/DELIVERY_QUEUE_2026-12-12.md)

**[下载适用于 Thor 的 Q4T v0.1.0](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/v0.1.0)** ·
[校验和快速上手（英文）](docs/releases/v0.1.0.md)。
独立 Linux aarch64 包含 `q4t` 和 `q4t-guardian`。
可用 `q4t serve` 直接推理，或用 `q4t service` 在本机监护。模型需另行准备。
默认回环入口没有鉴权。[rev796 预发行版](docs/releases/serve-rev796-preview.1.md)仅支持直接推理。
到 rev796 为止，已登记服务包仍需要绑定的 Python 解释器。

**[参考设备 rev800 发行](docs/evidence/nvfp4-device-20261229/README.md)** 使用 NVIDIA 标准版 NVFP4
和两份已核准的原生包。设备已在认证 Chat 检查后停机。独立下载包与设备安装目录
应分开保管。管理员核准的模型位置独立于两份程序。请保留主备包和恢复账本。
托管操作使用核准包的 `bin/q4t service`。引擎、管理器和回退包分别核验身份。
仅隔离执行用户代码时可使用 CPython 或 QuickJS。相应功能仍需要经核验的
OpenSSL、GStreamer 等原生库。

**新构建的权重选择。** 主要适配 NVIDIA 标准版 NVFP4。直接运行时先查找
`$HOME/models/dev/llm/nv-community/Qwen3.8-Flash-Next-NVFP4`，
目录不存在时使用 `/opt/q4t/models/Qwen3.8-Flash-Next-NVFP4`。
用 `--model-dir` 显式指定其他只读目录，仍支持
[SSD-Stream 权重](https://modelscope.cn/models/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream)。
标准版的根索引包含 PLE 和 MTP，无需转换或另存整张嵌入表。
v0.1.0 和 rev798 仍需 SSD-Stream 权重。参考设备保留旧包和历史，旧权重已移除，
rev798 和 rev796 在本机均无法启动。恢复使用已核准的 rev800 主备。
用新源码构建并新建托管实例时需显式传入模型目录，
并使用新的状态目录。详见 [Thor 验证记录](docs/evidence/flash-nvfp4-20261229/README.md)。

**从源码使用 Qwen4-35B-A3B NVFP4。** [直接文本路径](docs/QWEN4_35B_NVFP4.md)
使用单独的只读 RadixArk 权重。开发时持有 GPU 租约后运行
`q4t serve --model-dir "$MODEL" --no-mtp --max-seq 1 --max-len 4096 --max-prefill 512`。
该模型默认服务名为 `qwen4-35b-a3b`。35B 服务要求显式指定 `--no-mtp`，
只接收文本，专家常驻，并要求开启内存预算与启动计划。启用 MTP 会在加载权重前被拒绝。
NVIDIA 导出仅核对元数据兼容。已有发行版和 Flash 托管安装不包含这项源码改动。
[Thor 文本短验](docs/evidence/qwen4-35b-20261229/README.md)覆盖贪心解码、思考预算、
流式响应和[工具回填](docs/evidence/qwen4-35b-20261229/tool-return.json)。
修正 FP32 累加顺序后，在一个 5 词元提示上与独立 CPU 递推比较，
两步全词表 logits 相对 L2 为 14.42% 和 14.75%，均满足 15% 上限。
原失败保留。

[Thor 五档对照](docs/evidence/qwen4-35b-read-overlap-20261231/README.md)
覆盖有序稀疏注意力及共享前缀读取和校验的重叠处理。两版均保留
FP32 累加顺序与 BF16 KV。
相对[上一版](docs/evidence/qwen4-35b-row-pair-20261231/README.md)，
普通解码中位提高 3.21%～6.13%。15 条请求的首词与整段均更快。
200K 首条首词从 199.86 秒降至 196.16 秒，两次命中恢复耗时中位缩短
37.52%。11 条检索均通过。两版均使用
`--max-len 208896 --max-prefill 8192 --request-deadline-ms 5400000`。

[第二组对照](docs/evidence/qwen4-35b-ordered-prefix-20270101/README.md)的两版均用
`--max-prefill 4096`，结合 GDN 无损权重布局、有序超连接投影、
预填卷积及无损前缀存储。五档普通解码中位提高 2.78%～3.15%。
15 条请求整段均缩短。8 次前缀缓存命中的首词等待增加约 10～133 毫秒。
两组实验预填上限不同，增益不能连乘。

同机 1K、4K、16K 自然文本、输出 256 个词元的对照中，q4t 解码为
36.38～37.39 词元/秒，[vLLM](docs/evidence/qwen4-35b-staging-20261230/README.md)
为 42.45～42.74 词元/秒。q4t 首词耗时为其 3.59～3.76 倍。
双方均关闭 MTP 和其他投机。通用长文质量与采样等价性仍未验证。

**PLE SSD Stream** 在主干第 2 层（从 0 计为 1）使用 51.2 GB FP8
n-gram 嵌入表。Linux `io_uring` 按需读取本地 NVMe 页面，避免主动常驻
约 47.68 GiB 的整表。主机等待读取和行重排完成后，再异步上传到 GPU。
文件页缓存、页池、pinned staging 和 GPU scratch 都占统一RAM；
读取是否被已提交GPU工作掩盖取决于实际调度，不保证固定重叠比例。

## 能力概览

| 入口 | 能做什么 | 使用前核对 |
|---|---|---|
| 原生引擎 | 文本生成、图像与视频理解、工具调用、结构化输出 | `serve` 默认只监听 127.0.0.1:8000，视觉输入需 `--allow-media` |
| 应用接口 | Chat、Responses、文件与检索、Batch、Assistants、Agents、实时会话等 | [发行 OpenAPI](docs/serve-openapi-bundle-v1.json)列出接口声明。[SDK 记录](docs/SDK_METHOD_COMPATIBILITY.md)列出实测组合。音频、检索和外部工具各有配置条件 |
| 源码版本机服务 | C++ 启动、进程监护、持久停止 | 仅可信主机回环访问。`q4t-guardian` 与 `q4t` 放在同一目录 |
| 已登记服务 | 原生鉴权、可选 TLS、配额、故障恢复、版本回退 | [登记包和回退包](docs/STATUS.md#当前实际默认)分别核验。rev800 控制面使用 C/C++，nginx 与 systemd 可选 |

模型上限、开发测试容量和设备配置分别记录。模型配置上限为 262144 token，
下文的 208896 是单流测试配置。部署时以[实际选中的服务包](docs/STATUS.md#当前实际默认)
和容量配置为准。
[已验范围与保留限制](docs/DELIVERY_QUEUE_2026-12-12.md#当前有限队列)包括尚缺后端的媒体方法、
整服务物理内存上限和待实跑的 24 小时长稳。

## 从哪里开始

| 目标 | 操作与验收 |
|---|---|
| 了解项目 | [模型结构](#目标模型) · [硬件与工具链](#硬件目标) · [架构](docs/ARCHITECTURE.md) |
| 接入已有服务 | [选择客户端](#离线核对客户端) · [API 示例](docs/SERVE_API_GUIDE.md) · [音频与实时会话](#原生音频) |
| 从源码运行 | [构建](#构建) · [使用](#使用) · [运行参数](docs/SERVE_USAGE.md) |
| 部署和故障处理 | [管理程序与入口](#原生服务入口与可选前置) · [监控与恢复](docs/SERVE_OPERATIONS.md) |
| 继续开发 | [当前状态](docs/STATUS.md) · [开发约定](AGENTS.md) · [评估](docs/EVALUATION.md) |

## 离线核对客户端

写入失联后，在工具仓 `b62cc3141` 使用[离线恢复指南](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#写入失联后先核对)。
按方法、含 beta 选择器的路径模板和完整 SDK 版本查询。后续 GET 只说明现状，结果未知时保留未决操作。
同版工具源码提供 20 个方法的首次发送入口。查表无需引擎或模型。

同版源码提供 [Batch 结果与 Evals](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#batch-结果与-evals)。
在工具仓根目录运行 `sha256sum -c batch-evals.sha256` 核对 18 项。
在途任务保留签发客户端、原请求、原键和断点，保持共享项目和租户配置不变。

只需要客户端的应用可以直接使用[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#chat-和-responses-客户端)的 `b62cc3141`。
用 `tools/client_handoff.py` 即可从浅克隆构建下文三套归档。
工具续答和项目标题包在返回普通和 beta 输入页前[检查工具调用 ID](docs/SDK_METHOD_COMPATIBILITY.md#查回动作工具声明和代理身份)。
遇到冲突时保留上一次确认的游标。
新建 Chat 与 Responses 发行记录查询还可选工具仓的 [`--release-lookup`](docs/SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)。
核准的记录需另行提供。Node 查询客户端需在客户机上使用 Python 3。已有操作保留原签发包、目录和断点。
新自动 Responses 查询使用 `responses-release-v7`。两轮接续都要保留包括 `poll-key` 的完整私有目录，旧版无法打开 v7。
四套客户端在派发或恢复前均核对提交、留存和返回的 Responses 工具结果中的图片和文件来源。
流中出现来源冲突，或已完成的工具结果缺少 `output` 时，客户端保留最后确认的断点，停止补查。
客户端也核对[实际生效的图像压缩策略](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文)。
服务报告[实际输出上限](docs/SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限)后，读取器用 `q4t_rc6` 断点记录该上限。
早于 `q4t_rc6` 的客户端无法打开这种格式。
[轮询后台响应](docs/SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)时，保存已核验的 `q4t_rp1` 回执，恢复后通过 `pending` 传入。只存 ID 无法还原先前观察结果。
已有操作继续使用原先签发断点的客户端。
续流和完整重放的 GET 保留显式[填充设置](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-原请求和续流参数)。保留原始请求，派发前核对控制字段。
使用 [Responses 回复朗读](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断)时，纯文本请求省略 `q4t_audio`。
遇到非法音频事件就停止，保留最近可信断点。
使用旧包请先核对[原件要求](docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-工具结果中的媒体)。

新任务需要[项目查询、日志对账、Files 分页与旧函数转换](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#项目查询日志对账与文件分页)时，请使用工具仓 `b62cc3141` 的源码检出。

使用 [Node SDK 多轮 Chat 查询](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)时，请取工具仓 `06b20eca9` 的源码。
客户端用 Python 核对响应原文并记录每次工具调用。如果续答断线，先核对原日志再决定如何处置。
服务可以独立于这些客户端运行。

新建[缓存分组与视觉查询](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/bb755f7b58b92277df1440cf44b8e7088de54957/README.zh-CN.md#缓存分组与视觉查询)时，请使用工具仓 `bb755f7b5` 的源码。准备缓存分组需本地分词器，视频采样使用 CPU 子进程。
这些示例随源码提供，四套客户端归档均不包含它们。请在应用端运行这些客户端，妥善保管核准的资料与私有日志。

在可信的**工具仓** `b62cc3141` 检出中，用 Python 3.11 或更新版、支持 `archive --mtime` 的 Git
和 GNU gzip 生成独立 Python、Node 客户端包并核对。
这一步无需模型、GPU 或运行中的服务。

```sh
package=$(python3 -IB tools/client_handoff.py --build |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["archive"])') &&
python3 -IB tools/client_handoff.py --check "$package"
```

成功时输出提交、归档路径、SHA-256 和 `files`。默认包有 8 个文件。核对工具续答还可用 [10 文件独立包](docs/SDK_METHOD_COMPATIBILITY.md#工具续答独立包)，在构建和校验两步都追加 `--tool-followup`。
需要 Chat、工具续答和项目标题核对时，两步均用 `--project-title` 选择 16 文件包。输出在 `build/clients/`，
不会切换服务端。解压后或改用源码时，按所选包[核对应用目录](docs/SDK_METHOD_COMPATIBILITY.md#核对应用目录)。需要使用已安装版本时，先按[随包与独立客户端差异](docs/SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)
确认调用场景。创建需要保存的请求时关闭 SDK 自动重试。断线后优先按已取得的资源 ID 查询。
未收到 ID 时，先查所用版本是否支持创建回执，结果未知时避免重复生成。

## 目标模型

- 架构: `qwen4_exp` (48 层: 36 linear_attention + 12 full_attention)
- MoE: 512 专家/层, top-10 路由 + shared expert, NVFP4 W4A4 量化
- 注意力: GQA 24Q/2KV, head_dim 256, MRoPE (interleaved)
- PLE: 每 token 16 次确定性查找, FP8 行 160 字节, 51.2 GB 嵌入表
- MTP: 1 层 full_attention 推测解码
- 视觉: 27 层 ViT (图像/视频输入)
- 模型配置最大上下文: 262144 token；当前正式 HTTP 矩阵最大名义档为 204800

## 硬件目标

| 项 | 值 |
|---|---|
| GPU | NVIDIA Thor, SM110a, 20 SM |
| 内存 | LPDDR5X 统一内存，本机 Linux 报告的 MemTotal 约 122.9 GiB |
| CPU | 14 核 ARM Neoverse V3AE |
| 存储 | NVMe SSD |
| 工具链 | CUDA 13.3, CMake 4.0+ (pip 装 4.4.3), g++-14 (apt) (aarch64) |

## 构建

默认 `q4t` 目标构建两个可执行程序，不执行 Python 管理脚本生成器。如果发行版的
CMake 启动器依赖 Python，可直接使用原生 CMake 程序。
[独立开发工具仓库](https://github.com/thomas-hiddenpeak/qwen4-thor-tools)提供
GDN、MRoPE 参考实现、预填充估算、图像与视频预处理夹具生成器、本机 Chat 负载工具和已验应用客户端。
引擎构建和运行均不会拉取该仓库。

首个正式版的目标是清除生产构建、部署、服务和恢复路径中 C/C++ 之外的语言依赖。
OpenSSL 等第三方 C/C++ 库经核验后可暂留，发行后再逐项自研替换。
操作系统、C/C++ 标准运行库和必需的 CUDA 接口构成平台基础。
[依赖清单](docs/ARCHITECTURE.md#生产依赖边界)记录剩余工作。默认构建拒绝新增
ELF 直接依赖。[原生分词扫描器](docs/evidence/native-text-20261224/README.md)
实现两套固定切分规则。[原生 Unicode 处理](docs/evidence/unicode-native-20261224/README.md)
提供 NFC、字符属性和大小写折叠。[日语和韩语音频对齐](docs/evidence/native-wordbreak-20261224/README.md)
使用内置分词器和固定[词典数据](third_party/licenses/unicode/word-break/README.md)。
引擎和 Guardian 均已通过直接 ELF 链接检查，无需 ICU。构建后可用
`q4t_strict_direct_links` 复核。
PLE 直接使用 Linux `io_uring`，构建时需要内核接口头文件，运行时需要创建队列的权限。
[Thor 验证](docs/evidence/ple-native-20261224/README.md)适用于当前源码构建。
旧版程序保留各自原有的依赖。
静态代码、按需加载的库与子进程须另行核对。

下面的开发构建及直接运行示例使用 `.q4t-work/dev-build`。在已部署设备上，
`build/q4t` 可能链接到正在管理的版本，不能用开发构建覆盖。开发验证按
[设备互斥约定](AGENTS.md#硬性约定)让整个阶段持有同一租约。

```bash
# 要求: CMake >= 4.0 (CMAKE_CUDA_STANDARD 23 仅在 4.x 映射 nvcc --std=c++23)
#   pip install --user --break-system-packages cmake==4.4.3
# 要求: g++-14 (nvcc 的 --std=c++23 需 host 编译器支持, GCC 13 会静默忽略)
#   sudo apt-get install g++-14 pkg-config \
#     libssl-dev libreofficekit-dev
# 原开关启用原生约束解码，不需要 XGrammar、DLPack 或 Rust。
cmake -S . -B .q4t-work/dev-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CUDA_HOST_COMPILER=g++-14 \
  -DQ4T_CUDA_ARCHITECTURES=110a -DQ4T_ENABLE_XGRAMMAR=ON
cmake --build .q4t-work/dev-build --parallel
```

开发测试先[准备配套工作区](docs/DEVELOPMENT_WORKSPACE.md)，再从引擎根目录执行。
整个测试阶段共用同一租约。默认 SKIP 也以非零状态退出。

```bash
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/qa/.q4t-work/manual-tests/lease -- \
  ctest --test-dir "$PWD/.q4t-work/dev-build" --output-on-failure
```

## 使用

从仓库根目录启动本机文本服务。示例使用开发构建，需先备妥[模型资产](docs/MODEL.md)。
请先确认设备和端口可用。直接使用可执行
`./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000`。
下列开发示例须先按上文准备 `.q4t-work/qa`，在同一租约内完成启动、请求与停止。

```bash
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/evalscope/gpu_exclusive.py --output .q4t-work/qa/.q4t-work/manual-serve/lease -- \
  "$PWD/.q4t-work/dev-build/q4t" serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896
```

在同一验证阶段，从另一终端用 `curl --fail http://127.0.0.1:8000/readyz` 检查就绪，
用 `curl --fail http://127.0.0.1:8000/v1/models` 查询模型。完成后停止本次启动的进程。
使用 Flash 时，`serve` 默认加载 MTP。[35B 服务](docs/QWEN4_35B_NVFP4.md)
必须指定 `--no-mtp`。Chat 默认温度为 1。Flash 使用推测解码需满足
[请求条件](docs/SERVE_USAGE.md#使用)。普通解码加 `--no-mtp`。
`--mtp-subset-head DIR` 的产物与回退见[独立草稿 head](docs/SERVE_USAGE.md#独立草稿-head-与启动校验)。

### 完整会话缓存

按[私有会话配置](docs/SERVE_USAGE.md#完整会话缓存)设置缓存目录与会话 ID。
Chat 内容块断点的字段和 TTL 见[提示缓存示例](docs/SERVE_API_GUIDE.md#chat-提示缓存)。

### 跨会话公共prefix共享

见[公共前缀的作用域与隔离](docs/SERVE_USAGE.md#跨会话公共prefix共享)。

## 原生服务入口与可选前置

### 从源码运行本机监护服务

仅在**可信主机**使用。默认回环端口没有鉴权，默认配置只适用于单用户主机。两个可执行文件
和模型须按停机核验流程变更。`MODEL_DIR` 指向只读模型目录，`GPU_LOCK` 指向整台设备上所有 GPU
使用方共享的已有普通锁文件，不要给各服务分别设锁。选择一个新建的私有状态目录，
`init` 只执行一次。

```bash
q4t=.q4t-work/dev-build/q4t
state=.q4t-work/local-service
"$q4t" service init --state "$state" --model-dir "$MODEL_DIR" --port 8000 --lease "$GPU_LOCK"
"$q4t" service check --state "$state"
"$q4t" service start --state "$state"
"$q4t" service status --state "$state"
"$q4t" service stop --state "$state"
```

前台运行时将 `start` 换成 `run`。开发验证按[互斥规则](AGENTS.md#硬性约定)，
使用 `--inherit-lease` 让整个测试到停机为止共用一把锁。本机默认单序列，
预填充上限 2,048、上下文上限 8,192。冷启动需要 NVML 确认设备空闲。
运行中单独失去监控不会重启健康模型。第二次原因不明的模型退出会进入持久隔离。
有未结清的启动授权或停止未确认时，保留状态目录供排查。

本机原生监护在授权新模型前要求新读数显示主机可用内存至少 4 GiB。
配额等待结束后，创建模型进程前还会复核余量。读数不足或缺失时保留原授权等待，
不会多扣一次重启预算。
若引擎因内存不足而拒绝启动，管理器保留已用预算并退避。验证报告后，
本次监护期间的 `model_launch_floor_mib` 可以提高。重试前请核对内存状态。
引擎每次都检查自身需求和预留余量。
用 `service status` 的 `model_launch_memory` 查看。运行时 `guardian_memory`
采用 1 GiB 临界值。连续 2 秒低于该值时回收所属控制器和模型。
网关可继续运行并拒绝请求，恢复仍受重启预算限制。`last_pressure_generation`
记录本次监护期间最近一次受影响的模型代号，未触发时为 0。
[内存压力保护](docs/evidence/native-memory-20261224/README.md)不预留内存，也不提供物理 RAM 硬上限。

模型目录保持只读，与对象存储隔离。状态目录和租约文件放在模型目录之外。
新源码的 `init` 会完整读取一次全部受管模型文件，需预留时间。
`service version-status --state "$state"` 显示模型内容 `model_content`
与当前位置的文件身份 `model_inventory`。每次启动核对文件身份及顶层 JSON。
核对失败会阻止新启动，仍可查询状态和停机。

迁移相同权重前，先停机并确认 `stop_durable` 和 `cleanup_confirmed`。
将 `selection` 设为 `version-status` 返回的当前选择，`new_model`
设为新目录的规范绝对路径。保留原件直到核验通过。

```bash
"$q4t" service rebind-model --state "$state" --expected-selection "$selection" --model-dir "$new_model"
"$q4t" service check --state "$state"
```

命令会完整核对副本并同时更新本机两个程序版本的模型位置，保留恢复历史。
旧实例已有文件清单时，首次迁移还需读取原件。清单为 `null` 的旧实例仅固定了
`config.json`，无法使用此命令。[登记版 v30](docs/SERVE_ACCESS.md#托管主备的模型部署记录)
由管理员另行核准新位置。原有 v28、v29 包（包括 rev798）保留原校验。

源码版支持[只读核对已批准的恢复包](docs/SERVE_ACCESS.md#源码版恢复资格核验)。
单独提供可信发行摘要。核对不会改变在用版本或启动权限。

若需调整容量，在**首次** `service init` 时增加 `--capacity-config FILE`。
使用不超过 16 KiB 的普通 JSON 文件。以下配置在启用结构化后端的 Thor 上验证过。

```json
{"version":2,"max_seq":2,"max_len":12288,"max_prefill":1536,"max_tokens":96,
 "max_inflight_requests":6,"max_queued_requests":3,"request_deadline_ms":90000,
 "min_available_memory_mib":1536,"memory_recovery_margin_mib":256,
 "startup_memory_headroom_mib":3072}
```

用 `service version-status --state "$state"` 查看补齐默认值后的配置。输入文件只读一次。
未编译结构化后端的构建会在初始化、升级或启动前拒绝显式容量。
每代模型首次报告业务就绪前，控制器会核对实际容量和结构化后端。确定不符时持久隔离。
请保留旧状态，用新目录初始化修正后的配置。支持 v1 和 v2 文本配置，v2 可开启单槽媒体。
私有 MPS 所有权仍由登记版管理。详见[容量合同与验证](docs/evidence/native-capacity-20261224/README.md)。

初始化时可以用 `--model-profile-config FILE` 指定 Chat 名称、别名和可选模型。
请把下面的目录替换为已安装的模型路径。管理器只导入一次，使用
`service version-status` 查看隐藏了目录的 `model_profile`。
可选模型按需加载。部署前请分别调用所需接口，核心就绪无法保证每个模型可用。
详见[配置和故障处理](docs/SERVE_ACCESS.md#源码版模型配置)。

```json
{"version":1,
 "model_names":{"name":"qwen3.8-flash-next","aliases":["thor-managed"]},
 "native_embedding":{"directory":"/opt/q4t/models/qwen3-embedding-0.6b"}}
```

托管安装停机交接时，可用只读命令
[`service verify-recovery`](docs/SERVE_ACCESS.md#源码版托管重启账本核验)
检查重启记录和隔离状态。仍由登记版管理器控制服务。如果发现未完成的事务，
保留原目录并按登记版恢复流程处理。

已配置外层监护的安装可加 `--outer required` 联合检查两份账本。
启用外层监护后，核心仍可保持停机。

已登记的 v28 包可以在[主轻档与选择账本核验](docs/SERVE_ACCESS.md#核对实际登记的默认程序)
中加入 `--deployment required`，确认默认链接、文件和发行记录与核准的包
一致。该检查只读，不发放启动许可。

管理员可以单独构建 `q4t_resource_control` 目标，用于
[独立 cgroup v2 安装](docs/SERVE_ACCESS.md#独立资源组管理)。
新建本机服务可[绑定资源组](docs/SERVE_ACCESS.md#绑定资源组并启动)，
通过配套的 `q4t-resource-enter` 启动。程序应放在 root 控制的可信路径下。
设备授权仍须单独处理。

初始化时需要固定应用对象存储，在 `service init` 命令中增加
`--application-state-config FILE`。配置文件只读一次。示例中的空目录选择
`$state/application-objects`。省略此选项会沿用原来根据环境变量确定的目录。
请使用本服务独占的私有目录。更换目录不会搬迁已有数据。切换程序时保留所选路径、
客户身份和限额。见[存储和回退检查](docs/evidence/native-objects-20261224/README.md)。

```json
{"profile":"q4t-objects-v1","directory":"","max_object_mib":16,
 "max_client_mib":64,"max_total_mib":256,"max_client_objects":1000,
 "max_total_objects":10000,"io_timeout_ms":2000}
```

如果可信网关需要连接本机后端，在 `service init` 增加 `--client-policy-file FILE`。
保持私有文件的原路径和内容。每代模型开放业务前复核策略。运维入口仍需可信主机。
移走文件不会撤销已加载的授权。严禁向客户分发网关内部凭据。
见[策略检查和回退](docs/evidence/native-policy-20261224/README.md)。

新建受监护网关须使用同一次构建的原生网关。初始化会拒绝不匹配的程序。
独立反向代理不受此限制。

如需同时监护网关，构建 `q4t_ingress`，以 0755 权限安装 `q4t-ingress`。
用新状态目录初始化，在客户策略参数旁增加 `--ingress-config FILE`。
在私有文件中固定程序绝对路径和 SHA-256。后端和运维端口保持回环，只开放网关监听。
非回环地址强制 TLS，当前仍会加载 OpenSSL 3。每个客户单独配置 Bearer 密钥。
详见[配置示例](docs/SERVE_ACCESS.md#源码版固定客户网关)和[恢复记录](docs/evidence/native-gateway-20261224/README.md)。
当前源码以 C++ 完成[应用加密和协议校验](docs/evidence/native-crypto-20261224/README.md)。
HTTPS 文件下载与 SIP 信令仍使用 OpenSSL。
[电话媒体进程](docs/evidence/native-sip-audio-20261227/README.md)以 C++ 处理 G.711、
电话按键、RTP、RTCP 和媒体保护，无需 GStreamer。Opus 仍需系统 libopus，
WebRTC 仍需 GStreamer。源码中[FLAC 语音输出](docs/evidence/native-flac-20261227/README.md)
的完整与流式编码均使用内置 C++ 实现，FLAC 输入解码仍需系统媒体库。
已登记程序保留原有依赖。
新建网关可以为已有客户[在线轮换或撤销密钥](docs/SERVE_ACCESS.md#源码版在线轮换和撤销)。
用 `version-status` 核对 `managed_access`。同一状态目录下使用 `access-propose`、
`access-apply` 和 `access-status`。确认 `live_applied` 后才能认定撤销生效。
运行中读盘失败会沿用上次已生效密钥。原 v1 网关保持固定密钥。
新网关搭配 v3 或 v4 后端策略时还可[在线调整客户限额](docs/SERVE_ACCESS.md#源码版在线调整客户限额)。
确认 `managed_limits` 后使用 `limits-propose`、`limits-apply` 和 `limits-status`。
新增客户需先确认后端已生效，再发放密钥。重启后用 `usage-status` 查验。
已有网关状态 v1 和 v2 保持固定后端限额。

v3 和 v4 策略在计划停机时将结清的用量保存在私有状态目录。
同次开机的下一代可接续当前分钟窗口。异常停机、主机重启或快照无效时，
留出完整一分钟恢复配额。v2 策略重启时始终执行这段保护。
直接运行 `serve` 没有管理器交接计数。见[用量交接与恢复](docs/evidence/native-usage-20261224/README.md)。

### 成对切换本机引擎与 Guardian

先停止本机服务，保留原来的两个文件。在单独目录安装新版 `q4t` 与配套的
`q4t-guardian`。将 `next` 设为新引擎路径，从可信构建记录取得两个 SHA-256。
先从查询结果读取当前 `selection`，赋给 `expected` 后执行升级。

```bash
"$next" service version-status --state "$state"
"$next" service upgrade --state "$state" --expected-selection "$expected" \
  --engine-sha256 "$engine_sha" --guardian-sha256 "$guardian_sha"
"$next" service check --state "$state"
```

同时托管网关时，上述双程序命令保留原配置中的网关。若要同步更换，在新目录以
0755 安装同版 `q4t-ingress`，升级命令追加 `--ingress-sha256 "$ingress_sha"`。
摘要来自同一份可信构建记录。核对 `active.gateway_sha256` 和
`active.gateway_source` 为 `release`。此后每次升级都需提供此参数。
保留原始私有配置、上版程序和最新状态。见[网关回退验收](docs/evidence/native-release-set-20261224/README.md)。

用选中程序显式启动。切换保留账本和一份上版选择。需要回退时再次停机，
从 `version-status` 刷新 `expected`，执行
`"$next" service rollback --state "$state" --expected-selection "$expected"`。
按原格式恢复上版配置后改用原程序。提交结果未知时先查明当前选择。
回退完成前请保留支持切换的新版管理命令。

### 管理已登记的服务

使用源码版 `q4t service verify-access --state DIR --service-id UUID`
核对[已持久化的密钥策略](docs/SERVE_ACCESS.md#源码版托管密钥核验)。
命令返回修订号、摘要和数量。密钥轮换或撤销是否生效，还需核对在线网关。

使用源码版 `q4t service verify-limits --state DIR --service-id UUID`
核对[已持久化的客户限额](docs/SERVE_ACCESS.md#源码版托管限额核验)。
命令返回修订号、摘要和数量，不显示客户身份或凭据。在线生效情况另需模型确认。

使用源码版 `q4t service verify-usage --state DIR --service-id UUID`
核对托管安装的[客户用量账本](docs/SERVE_ACCESS.md#源码版托管用量核验)。
命令返回最近一次持久化阶段，不修改配额或启动模型。

使用源码版[离线资格核验](docs/SERVE_ACCESS.md#源码版恢复资格核验)
检查已核准 v28 包的两档模型命令与私有策略绑定。命令只返回脱敏摘要，不启动服务。

源码版可在独立目录[初始化和发布托管服务](docs/SERVE_ACCESS.md#原生初始化与停机发布)。
`managed-init` 创建停机状态，`managed-publish` 选择核准的 v28 包，
`managed-rollback` 切回保留代。这些 C++ 命令保留客户与恢复记录。
写入中断后用同一请求 UUID 和原参数重试。在已登记的控制根之间停机切换时，
须提供两个周期 UUID。程序恢复目标最近的可信检查点，保留已消耗的回退机会和终止故障。

[核验已登记的版本周期](docs/SERVE_ACCESS.md#源码版版本周期核验)时，
向 `q4t service verify-versions` 提供核准的服务、状态目录、包、清单摘要和模型目录。
源码版启动和续跑已登记周期时须提供 `--version-cycle-id`。对于核准的主备对，
C++ Guardian 独立核实致命信号后可自动切换一次。控制器、模型和网关均已换代并
确认接管后才重新接流。再次核实版本故障后，该周期禁止继续启动。
核心隔离优先，迁移后继续保留。源码版增加
[停机登记和修复部署](docs/SERVE_ACCESS.md#原生修复登记和设备部署)。
[独立托管包](docs/SERVE_ACCESS.md#独立托管包)可独立于引擎构建管理入口。
其中 `bin/q4t` 接受托管和核验命令。直接推理和本机实例继续使用引擎。
网关 TLS 仍依赖 OpenSSL。
[组装并复核托管程序](docs/SERVE_ACCESS.md#托管程序组装)可按两份构建清单核对
全部 11 个可执行文件。生成的目录不含部署批准或模型配置。
用 `q4t service qualify-release` 从两份清单和各自验收记录生成双向资格摘要。
此命令只读，登记还须独立核准。
`managed-register` 登记首个周期，`managed-deploy` 部署不同的核准主程序。
升级到 v29 时使用本批核准备包，保留 v28 主备和原管理器供停机回退。
历史目录满额时使用 `managed-deployment-plan` 核查，归档须提供核准的计划摘要。
v29 和 v30 的主备清单均要求由管理员持有的匹配只读核准文件。

新权重使用 [v30 资格生成流程](docs/SERVE_ACCESS.md#生成原生容量记录)。
签发工具校验全量权重和每次实测的模型目录。每份安装还要有独立的
[管理员模型部署记录](docs/SERVE_ACCESS.md#托管主备的模型部署记录)。
切换为不同内容时须重新取得容量和业务证据。rev798 的停机迁移保留原历史，
无法使已退役的权重恢复运行。

已发布的 v28、v29 或 v30 安装可使用源码版 C++ [查询和停机命令](docs/SERVE_ACCESS.md#原生查询与停止登记服务)。
以服务所属账户运行 `q4t service managed-status`，从已核验的交接记录提供
`--state`、`--service-id`、`--package` 和 `--manifest-sha256`。
只有明确要停止这份安装时，才用同样的参数执行 `managed-stop`。
停机意图已持久化且清理得到确认才返回成功。收到 `UNKNOWN` 时先重新查询，
再决定是否重试。已完成资格核验、使用进程隔离并启用外层监护的 v28、v29 或 v30 安装，
可用源码版 [前台监护](docs/SERVE_ACCESS.md#源码版托管前台运行)
`q4t service managed-run`。提供上次停机查询的两项修订、核准模型目录和原 GPU
锁路径。已有登记的安装还要提供当前 `--version-cycle-id`。C++ 监护无需 Python、nginx 或 systemd。NVML 采集失联时推迟新启动，
保持健康业务。请求进度缺失也只会使监控降级。确认执行超时后关闭接流，
后续模型启动授权前必须通过 CUDA 探测。保留原管理器和主备包供回退。
中断后按[托管续跑](docs/SERVE_ACCESS.md#源码版托管续跑)用 `managed-resume` 延续
原有的 `RUNNING` 意图。无资源组的离线 `managed-reconcile` 仅清理可核验的上次开机记录。
这两个命令均保留操作员的停机决定。若写账本时在改名前中断，可用 `managed-replay`
完成已暂存的写入，再查询两份修订。

需要脱离终端运行时，在 `managed-run` 或 `managed-resume` 后立即加
`--daemon`。下文的资源组入口也支持该选项。调用方默认等待业务就绪 360 秒，
可用 `--startup-timeout-ms N` 指定 1 至 600000 毫秒。超时返回 `UNKNOWN`，
已启动的监护进程继续运行。先用 `managed-status` 核对状态，再决定是否重试。
[后台模式](docs/SERVE_ACCESS.md#源码版托管后台运行)将标准流接到 `/dev/null`，不安装开机启动服务。

经核准的[独立 cgroup v2 安装](docs/SERVE_ACCESS.md#托管服务的独立资源组)
可由管理员使用 `q4t-resource-enter managed-run` 或 `managed-resume`。
监护进程保留在外层资源组，Guardian 和各业务角色进入服务组。
资源采样缺失时暂停新准入，健康模型保持接流。原持有者丢失后，须核对原服务组
为空、原进程均已退出，才可用 `q4t-resource-enter managed-reconcile` 清理记录。
跨开机时先核验已续期的安装。原意图为 `RUNNING` 时可用同一入口的 `managed-resume`。
仍有成员或归属不明时保留现场。

入口策略、TLS、客户配额、升级及回退继续使用登记程序。复现旧版 Python 分发入口时，
请在配套研发工作区内的单独构建目录指定 `-DQ4T_ENABLE_LEGACY_SERVICE=ON`，同步构建配套的托管版 Guardian。
默认 Guardian 会在打开文件前拒绝旧版 `--config` 参数，托管版拒绝原生工作进程命令。
各构建分别使用自己的程序和状态。不要对登记状态使用本机入口，
也不要单独替换已验收组合里的程序。按[入口配置](docs/SERVE_ACCESS.md#原生服务入口与可选前置)
选择原生 TLS、鉴权与可选前置，先核对[运维和回退条件](docs/SERVE_OPERATIONS.md)。

### 核对实际执行的服务管理代码

按[管理程序身份核验](docs/SERVE_ACCESS.md#核对实际执行的服务管理代码)检查主包与回退包。

### 托管 shell 读取项目回执

使用[受限的项目回执读取示例](docs/SERVE_ACCESS.md#托管-shell-读取项目回执)。

## 原生音频

[音频与实时指南](docs/SERVE_AUDIO.md)说明所需的语音模型、授权、可选编解码组件和使用范围。

## 文档

- [AGENTS.md](AGENTS.md) — 开发入口, 面向 agent 的项目导航
- [docs/](docs/README.md) — 开发记录文档体系 (状态、架构、阶段计划、日志)
- [参考项目说明](docs/REFERENCE.md) — 本机 `reference/` 只读，不随 Git 分发，不参与构建

## 参考项目

| 项目 | 用途 |
|---|---|
| [qwen35-thor](https://github.com/thomas-hiddenpeak/qwen35-thor) | 同硬件 Qwen3.5 推理引擎, 架构模式参考 |
| [sglang-ssd-stream](https://github.com/garnermccloud/sglang-ssd-stream) | PLE SSD Stream 机制参考 |
| [vllm](https://github.com/vllm-project/vllm) | qwen4_exp 完整实现, MTP/QSA 权威参考 |
| [OpenAI tunnel-client](https://github.com/openai/tunnel-client) | Apache-2.0；参考固定版本的MCP隧道wire合同，原生broker/agent已交付，不引入其程序作为核心依赖，见[接入说明](docs/SERVE_MCP_TUNNEL_2026-11-16.md) |
| [Qwen3 Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | Apache-2.0专用嵌入权重及架构/分词合同；原生后端已完成针对性业务短验，权重不随代码仓库分发，见[实现与验收](docs/SERVE_NATIVE_EMBEDDING_BACKEND_2026-11-11.md) |
| [thor-probe](https://github.com/thomas-hiddenpeak/thor-probe) | 硬件探测方法 |
| [thor-bench](https://github.com/thomas-hiddenpeak/thor-bench) | 硬件性能基线 |
| [KVMem](https://github.com/kvmem/kvmem) | 会话身份、完整状态保存/恢复、存储租约与失败处理；借鉴到 SSD 会话缓存 |
| [NInfer](https://github.com/Neroued/ninfer) | MTP 执行组织、精确元数据与 scratch 复用、独立草稿 head；本项目采用显式 65536 行 BF16 子集 |
| [Strata](https://github.com/Niko1221/Strata) | suffix proposal（本项目固定 k3）、混合模型会话边界与槽位管理思路 |
| [Megatron-LM / Inference](https://github.com/NVIDIA/Megatron-LM) | MoE 固定 IDs/当前分数诊断、上传源所有权、数值负控与调度生命周期 |
| [ActKV 社区实现](https://github.com/melis2023/kvmem-actkv)、[actkv-open（非官方）](https://github.com/Maurya30/actkv-open) | LRFU、置信度预算与 KV 淘汰/搬移的源码研究；评分及近似淘汰未移植 |

本轮五个参考项目的学习已收尾；研究不等于整套移植或运行时依赖。
实际审阅版本、已吸收能力、验收边界与暂缓项重启条件见
[阶段收尾](docs/REFERENCE_LEARNING_CLOSEOUT_2026-10-29.md)，其他参考见
[参考项目说明](docs/REFERENCE.md)。

## 许可证

Unicode 15.1 字符表由 Unicode 字符数据库离线生成，
见[数据来源、摘要与许可](third_party/licenses/unicode/README.md)。

源码版 Evals 英文 METEOR 评分由隔离的 C++ 进程执行，使用固定的
[WordNet 3.0 词表](third_party/licenses/wordnet/README.md)和
[移植到 C++ 的 NLTK Porter 词干算法](third_party/licenses/nltk-porter/README.md)。
[离线 Python 参考](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/main/README.zh-CN.md#英文-meteor-评分参考)
独立维护。托管 Python 程序和用户提供的 Python 评分函数在隔离进程内使用
CPython 3.12。保留的 rev796 的 METEOR 评分器也仍使用 CPython。
源码版的[虚拟工作区和程序回放](docs/evidence/native-workspace-20261227/README.md)
由 C++ 管理。[托管 Shell](docs/evidence/native-shell-promotion-20261227/README.md)
默认使用隔离的 C++ 工作进程，解释器同时持有的分配限额为 32 MiB。
无需脚本或宿主 Shell，静态帮助文字保留 [just-bash 许可](src/server/contracts/shell_help.inc)。
在配套研发工作区内构建旧版作对照时使用 `-DQ4T_ENABLE_LEGACY_SHELL=ON` 并
[准备原固定资源](tools/serve_responses/shell_runtime/README.md)。
此选项替代原实验开关。保留的 rev796 主备包仍使用原工作进程。

MIT (项目代码)。模型权重遵循其发布方条款。

原生程序调用使用QuickJS 2026-06-04核心（MIT，Fabrice Bellard /
Charlie Gordon）；保留[来源和逐文件身份](third_party/quickjs/SOURCE.json)及
[原始许可](third_party/licenses/quickjs/LICENSE)。只在隔离worker内运行，
不携带qjs/Node或OS模块；实现与验收见[实施计划](docs/SERVE_PROGRAMMATIC_TOOLS_2026-11-13.md)。

隔离的技能工作进程使用[项目 C++](docs/evidence/native-skill-20261224/README.md)
读取 SKILL.md 头部。[ZIP 处理](docs/evidence/native-zip-20261224/README.md)
内置存储、DEFLATE、BZip2、LZMA、Zstandard、XZ 和 PPMd 读端。
[旧 ZIP 编码](docs/evidence/native-codecs-20261224/README.md)由同一隔离进程处理，无需 libarchive。
[Office XML 和网页 HTML](docs/evidence/native-markup-20261224/README.md)由 C++ 解析。
部分旧字符集使用操作系统的 iconv 接口。保留的 rev796 使用 libxml2 解析标记语言，
使用 libarchive 处理全部 ZIP，清单解析仍使用 LibYAML 0.2.5，保留[历史许可](third_party/licenses/libyaml/COPYRIGHT)。

Responses/Conversations的item与Realtime消息/事件/会话形状合同派生自OpenAI Node
SDK 7.47.0类型声明，遵循Apache-2.0，保留[原始许可与来源说明](third_party/licenses/openai-node/README.md)。
提取器使用固定TypeScript5.9.3，仅为开发工具；发行程序不携带或
运行Node、TypeScript或SDK服务。类型合同不代表对应业务接口已交付，
实际能力仍以[当前状态](docs/STATUS.md)与针对性验收为准。

本次原生服务入口复用q4t自有POSIX HTTP解析器及进程/JSON组件，未移植
nginx源码。可选隧道头转发参考了
[nginx 1.30.6头变量合并实现](https://github.com/nginx/nginx/blob/release-1.30.6/src/http/ngx_http_variables.c)，
据此编写独立配置与真实进程测试，没有复制其实现代码。
nginx仅用于可选前置互操作测试及显式旧网关模式；默认新包
不携带它。后续若引入第三方源码，将列明固定版本、来源、使用范围并
保留其许可要求的版权声明。

schema v2的格式回归使用
[JSON-Schema-Test-Suite固定测试数据](tests/fixtures/schema_formats/README.md)，
保留原始 MIT 许可。源码版在 C++ 中使用
[Unicode 15.1 数据](third_party/licenses/unicode/README.md#internationalized-domain-labels)
校验域名和邮箱中的国际化标签。请发送 `xn--bcher-kva.example` 这样的 ASCII 编码。
校验不查询 DNS。保留的 rev796 仍在这些检查中使用系统 libidn2 接口。
[schema v2](docs/SERVE_SCHEMA_V2_2026-11-08.md) 已有针对性业务验收与发行记录。
实际交付及剩余组合任务见[当前状态](docs/STATUS.md)。

源码版用[原生 C++ 编码器](docs/evidence/native-deflate-20261224/README.md)
计算转录压缩比和生成 PNG 预览。这两条路径已移除对系统 zlib 的加载。
隔离进程使用[原生 WebP 解码器](docs/evidence/native-webp-20261224/README.md)
处理静态图片和缩略图。源码版已移除 WebP 头文件和库依赖。
保留的 rev796 继续使用原有库。见[格式参考](docs/REFERENCE.md#webp)。

实时噪声抑制基础模块的频域处理方向参考
[SpeexDSP固定源码](https://github.com/xiph/speexdsp/tree/7a158783df74efe7c2d1c6ee8363c1e695c71226)，
q4t独立实现固定缓冲FFT/谱估计/Wiener处理，未复制或链接该项目。
[参考记录与使用边界](docs/evidence/serve-noise-reference-20261119/README.md)
区分基础模块与后续真实语音/接口验收，不增加运行依赖。
