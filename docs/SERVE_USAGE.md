# 直接运行与推理配置

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

[项目首页](../README.md) · [文档导航](README.md) · [设备登记](STATUS.md#当前实际默认) · [版本与限制](DELIVERY_QUEUE_2026-12-12.md)

命令从仓库根目录运行。示例涉及本机路径时，先检查对应的模型、密钥或发行包是否可用。
开发验证由[同一 GPU 租约](../AGENTS.md#硬性约定)覆盖整个阶段。历史回执只证明对应版本与场景。

先按[开发构建步骤](../README.md#构建)准备程序。
本页覆盖直接运行。已安装的主备包请使用[运维手册](SERVE_OPERATIONS.md)。

[启动参数](#使用) · [资料检索](#原生项目资料检索向量) · [草稿 head](#独立草稿-head-与启动校验) ·
[会话缓存](#完整会话缓存) · [公共前缀](#跨会话公共prefix共享) · [其他入口](#其他入口与验收范围)

## 使用

以下示例分别运行，均使用上一步构建的程序。开发验证时用
[GPU 独占工具](../tools/evalscope/README.md#跨会话-gpu-独占2026-10-16)
包住整个阶段的驱动程序，覆盖启动、请求和停止。直接运行服务不会启动 Guardian。

源码版沿用 Q4T_ENABLE_XGRAMMAR 选项。选择 ON 时由项目 C++ 编译语法并生成
词元掩码，无需下载或链接 XGrammar 和 DLPack。可在 /v1/capabilities 的
structured_output 中核对 backend 为 q4t_native，backend_revision 为 q4t-grammar-v1。
已登记的 rev796 仍使用旧后端。范围及逐步对照见[原生约束解码](evidence/native-grammar-20261224/README.md)。

自定义工具的 regex、
Lark 词法规则与 JSON Schema 字符串约束由[项目 C++](../src/server/regex_syntax/grammar.cpp)
处理，使用随源提供的 Unicode 16.0 数据。构建、启动和恢复均无需 Rust
或数据生成工具。原有 Rust 正则方言保留。为兼容 0.8.8，
`\p{gc!=L}` 与 `\p{gc=L}` 行为相同，请使用 `\P{gc=L}` 表达取反。
源码版已修正 Unicode 取反类的边界错误。如果分别列出 U+D7FF 和 U+E000
并取反，两者都会被排除。旧版可能错误地接受这两个字符。
扩展模式的行尾注释不会吞掉 Schema 搜索包装。
Lark 支持按组导入常用词法规则（如 %import common (WORD, INT)）、别名及
规则前缀。使用 %ignore 时，跳过空白的位置以整段词法单元的边界为准。
隔离编译工作器发现无效客户端正则或 Lark 语法（包括未知导入）时，Chat 在生成前返回
`400 constraint_compile_failed`，不回显表达式。资源上限仍为
`503 constraint_resource_exhausted`，工作器内部故障为 `502 constraint_worker_failed`。
旧登记包的行为以对应版本为准。发行时保留
[依赖声明](../third_party/licenses/structured_output/README.md)。
CMake 选项自身默认 OFF，公共 host 构建不联网；
OFF 构建遇到需要约束的请求会明确拒绝，不降级为普通生成。

```bash
# 版本与硬件探测
./.q4t-work/dev-build/q4t version
./.q4t-work/dev-build/q4t probe

# 独立 CLI 生成路径；不属于下述 HTTP MTP 验收范围
./.q4t-work/dev-build/q4t generate "用一句话解释统一内存。" --max-tokens 32

# Flash 文本单流测试配置。默认加载 MTP k=3
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896
# 普通 decode 回退：在上述 serve 命令末尾添加 --no-mtp
# 显式启用历史 suffix：在上述 serve 命令末尾添加 --mtp-suffix

# 显式使用已交付的 65536 行 BF16 独立草稿 head；仍为单流 MTP k=3
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 1 --max-prefill 8192 --max-len 208896 \
  --model-dir "$HOME/models/dev/llm/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream" \
  --mtp-subset-head .q4t-work/sha2-startup-20261023/delivery-package/artifact

# agent：1个长槽＋3个短槽；完整head，显式开启suffix
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 --mtp-suffix
# 使用上面的旧子集时，同时追加对应的 --model-dir 和 --mtp-subset-head
```

以上命令从仓库根运行。旧子集示例要求另行提供匹配的 SSD-Stream 权重，
参考设备已移除该模型，旧子集产物不能直接用于标准版。产物目录包含
`head.bf16`、`token_ids.bin` 和 `manifest.json`，不随 Git 克隆下载。
其他机器需准备与模型及 tokenizer 匹配的产物，并将参数替换为实际目录；
产物生成方法和固定候选边界见[转换工具说明](../tools/mtp_subset/README.md)。

[35B 源码服务](QWEN4_35B_NVFP4.md#普通解码与参考速度)必须传入 `--no-mtp`，
只接受文本，保留专家驻留和预算、启动检查。以下 MTP 选项与请求条件适用于 Flash。

使用 Flash 时，`serve` 默认加载 MTP。Chat 默认 `temperature=1`，会走采样路径。
要使用推测解码，选择纯文本、`temperature=0`、无惩罚、无 logit_bias、
不请求 logprobs 的普通生成。视觉、结构化约束和 prediction 等请求使用目标模型。
[请求分支](../src/server/chat_generation.cpp)还会检查运行时资源。

下表列出[直接启动的默认值](../include/q4t/server/server_options.h)与[参数限制](../src/server/server_options.cpp)。

| 参数 | 默认值 / 行为 |
|---|---|
| `--model-dir DIR` | 新构建默认查找标准 Flash NVFP4，指定此参数可选择旧版 SSD-Stream，详见[权重布局](MODEL.md) |
| `--host` / `--port` | `127.0.0.1` / `8000`；host 接受数字 IPv4 |
| `--max-seq` | `1` |
| `--max-inflight-requests` | 省略为max(32,2×有效槽数)；显式1..4096，共享chat/preflight，含准备/等待/输出 |
| `--max-queued-requests` | 省略为max(0,有效inflight−有效槽数)；显式0..4096且不超过inflight，0表示不等待 |
| `--seq-capacities` | 默认等长槽；显式逗号列表为每槽输入＋输出容量，须与max-seq/max-len匹配，预算不足时拒绝；推荐agent布局见上例 |
| `--max-prefill` | `0` 表示使用模型默认 `2048`；可显式设至 `8192` |
| `--max-len` | `0`，默认预算开启时自动推导有效长度 |
| `--max-tokens` | 请求省略输出上限时使用 `256` |
| `--mtp` / `--no-mtp` / `--mtp-k` | Flash 默认开启，k 默认 `3`，可设 1..16，验收仅覆盖 k=3。35B 必须指定 `--no-mtp` |
| `--mtp-subset-head DIR` | 默认不启用，草稿使用完整 head；指定产物目录启用固定 65536 行 BF16 子集，要求 MTP 开启且 k=3 |
| `--mtp-suffix` | 默认关闭；要求文本、greedy、MTP k=3、有效max-len≤262144，可配合完整或子集 head；交付覆盖单流及上述4槽布局 |
| `--session-cache-dir DIR` | 默认关闭。开启后用 `session_id` 选取私有会话，同进程最多 8 项、24 GiB SSD、30 分钟 TTL。显式缓存目录的组合限制见[完整会话缓存](#完整会话缓存) |
| `--prefix-cache-dir DIR` | 覆盖前缀缓存目录。省略时仍尝试打开应用对象目录加 `-prompt-cache` 后缀的目录。标准提示缓存和原生共享前缀共用 8 项、8 GiB 的池 |
| `--prefix-cache-checkpoints N,...` | 默认8192,32768,65536；1～4个严格递增的1024～131072边界，请求用prefix_cache_write_tokens选择最多一个写点 |
| `--request-deadline-ms` | `1200000`（20分钟）；含等待槽位和生成，显式范围1000～10800000；客户端超时需匹配 |
| `--allow-media` | 直接启动默认关闭。开启时要求单槽、启用预算、无专家卸载或路由追踪。可共同加载文本 MTP，含视觉 token 的请求使用普通解码 |
| `--embedding-model-dir` | 可选固定Qwen3-Embedding-0.6B资产绝对路径；原生执行，32～1024维、每条最多8192 token，独立延迟加载/健康，不要求外部推理服务 |
| `--mem-fraction` | `0.90`，启动分配估算占总内存的比例，不是物理预留 |
| `--cuda-allocation-limit-mib` | `auto`，生产wrapper请求字节额度为mem_fraction×MemTotal；0显式关闭，正整数指定MiB，独立于`--no-budget`。不覆盖DSO内部/host堆/driver/文件缓存/CUDA池保留，不是整机RAM硬限额；交付状态见STATUS |
| `--cuda-async-pool-limit-mib` | 默认 `0`，沿用设备分配策略。正整数（MiB）限制 q4t 链接的 `cudaMallocAsync` 私有池，例如 `1024` 表示 1 GiB。可在 `/v1/config` 中核对生效值。 [分配范围与监护配置](SERVE_CUDA_QUOTA_INTEGRATION_2026-11-04.md#服务异步内存池) |
| `--require-cuda-mps` | 外部使用 CUDA MPS 时可显式要求连接。q4t 在加载权重前向 CUDA 驱动核实本进程的连接，缺失则退出。生效时 `/v1/config` 返回 `require_cuda_mps: true`。受管容量可用同名布尔字段绑定经验证的程序。设备分配限额由 MPS 单独配置，整服务物理内存上限仍待验。[Thor 实测和部署边界](SERVE_RESOURCE_DOMAIN_2026-11-12.md#cuda-mps-客户端与主机内存) |
| `--owned-cuda-mps-limit-mib N` | 受管容量可写 `{"version":2,"owned_cuda_mps_limit_mib":98304}`。服务使用系统的 NVIDIA MPS 创建私有实例，按 MiB 设置本模型的 CUDA 客户端限额。原生程序需要随包启动器传入的私有连接。正常停止或模型退出后，监护者清理自己的驱动进程再释放租约。需要一次性预留设备内存的启动计划若超过此额度或 q4t 已配置的 CUDA 申请额度，会在首笔分配前报告所需字节及两项额度。主机内存另行计量。 [Thor 业务与故障验收](evidence/serve-owned-mps-20261213/README.md) |
| `--owned-cuda-mps-next-client-limit-mib N` | 受管容量可同时指定 `"owned_cuda_mps_limit_mib":98304` 和 `"owned_cuda_mps_next_client_limit_mib":1`。首个模型保留原额度，随后每个客户端最多使用 N MiB，N 为正整数且不超过首个额度。省略时沿用原额度。当前 Thor 上 1 MiB 会拒绝新连接的进程。已连入的模型 PID 可以创建额外上下文，多个上下文共用该进程原有的额度。rev790 主备包均含这两个选项。整服务物理内存硬上限仍待验证。 [后续客户端](evidence/serve-mps-aggregate-20261213/README.md) · [同进程上下文](evidence/serve-mps-driver-budget-20261213/README.md) |
| `--startup-memory-headroom-mib` | `2048`，大分配前要求真实MemAvailable容纳估算总量及余量；元数据前/ready前复查余量，0禁用，`--no-budget`同时绕过此估算检查 |
| `--min-available-memory-mib` | `2048`，运行时全局内存准入门限；0显式禁用，独立于`--no-budget` |
| `--memory-recovery-margin-mib` | `512`，正数；关闭后需达到门限+余量才恢复；门限0时忽略 |
| `--moe-resident-slots` | `0`，所有专家驻留；非零启用按需驻留 |
| `--startup-plan` | 默认`auto`；`off`保留旧分配路径，`required`要求支持并启用预留计划 |

完整参数解析见
[src/server/server_options.cpp](../src/server/server_options.cpp)。当前 main 使用
T>1 batch verifier；`--mtp-verifier` 已移除，sequential 实现在历史提交
`7f6a69c` 中保留。当前交付与基线见 [STATUS](STATUS.md)。

### 原生项目资料检索向量

显式配置`--embedding-model-dir /absolute/path/to/assets`后，
`/v1/models`增加`qwen3-embedding-0.6b`。固定资产提交、SHA和许可见
[专用嵌入说明](SERVE_NATIVE_EMBEDDING_BACKEND_2026-11-11.md)。
`POST /v1/embeddings`使用该模型名即可；支持文本/文本数组、raw token
及矩阵，`encoding_format`为`float`或`base64`，可选`dimensions`为32～1024。
文本使用其训练分词器并追加EOS，raw token保持调用者输入；检索查询
需显式提供`Instruct: <检索任务>\nQuery: <问题>`，文档直接提供原文。
`/v1/batches`也支持该模型。默认生成模型的原始向量接口继续保留。

资产缺失或损坏只使专用嵌入端点降级；修复后5秒冷却期结束，下一
请求可在同进程恢复。Chat与readiness不依赖该资产，真实CUDA故障
仍触发设备保护。配置/健康分别见`/v1/config`的`native_embedding`
和`native_embedding_health`；资产及工作区计入Thor统一RAM。
真实检索、取消和重启证据见[业务短验](evidence/serve-native-embedding-business-20261111/README.md)。

### 原生资料入库与 Responses 检索

配置上述专用嵌入资产及持久应用存储后，可通过标准 Files、Vector
Stores 和 Responses 接口完成资料查询。索引与查询在本机执行，无需
外部向量数据库；TLS 可使用原生入口。用独立 API Key 区分客户端，
文件、索引和结果均按客户端隔离。

```python
import os
from openai import OpenAI

client = OpenAI(base_url=os.environ["Q4T_BASE_URL"],
                api_key=os.environ["Q4T_API_KEY"])
with open("docs/SSD_OFFLOAD_CONTRACT.md", "rb") as source:
    document = client.files.create(file=source, purpose="user_data")
store = client.vector_stores.create(name="项目资料")
client.vector_stores.files.create_and_poll(
    vector_store_id=store.id, file_id=document.id)
response = client.responses.create(
    model="qwen3.8-flash-next", reasoning={"effort": "none"},
    max_output_tokens=256, max_tool_calls=1,
    tools=[{"type": "file_search", "vector_store_ids": [store.id]}],
    tool_choice={"type": "file_search"},
    include=["file_search_call.results"],
    input="按项目文档说明专家容量应卸载到哪里，并引用依据。")
print(response.output_text)
```

`Q4T_BASE_URL` 包含 `/v1`；私有 CA 按客户端证书配置使用，保持证书
校验。入库完成后再查询；`file_search_call.results` 返回实际检索片段，
回答中的 `file_citation` 绑定源文件。JSON/SSE、结构化答案及持久历史
使用同一执行链，历史回填不会再次执行已完成检索。当前交付、资源
上限与可回退证据见[原生检索说明](SERVE_NATIVE_FILE_SEARCH_2026-11-12.md)。

Assistants 客户端可以从工具步骤增量读取检索 ID，从消息增量读取
`file_citation`。按 Unicode 字符截取消息的 `[start_index, end_index)`
即为引用正文。rev772 的主包和独立回退包已通过[受管业务验证](evidence/serve-citations-provider-release-20261213/registration/managed.json)。
在四个已核验的 Python SDK 中，`on_tool_call_done` 会对同一 ID
重复回调。需要一次性处理结果时，可在 `on_run_step_done` 内取
`status == "completed"` 且 `step_details.type == "tool_calls"`
的步骤，再按调用 ID 处理。 [六版客户端与回调示例](evidence/serve-assistant-search-citations-20261213/README.md)

### 独立草稿 head 与启动校验

产物与来源权重和分词器绑定。标准版使用同一根目录的 `lm_head.weight` 生成独立子集，
不得沿用旧版产物。标准版来源分片为 5,679,113,808 字节，准入与文件校验均按
6 GiB 计入缓存上限，旧版仍为 4 GiB。校验覆盖整个来源分片。
[本次验证](evidence/flash-nvfp4-20261229/README.md)使用固定 ID 进行兼容检查。

`--mtp-subset-head` 是进程启动参数，不是 HTTP 请求参数。不能与
`--no-mtp` 或非 3 的 `--mtp-k` 同用。产物缺失、摘要或映射不合法时
明确启动失败，不静默改用完整 head。

移除该参数并重启即可回到完整草稿 head，MTP 仍开启；若要回到普通
decode，移除该参数后加 `--no-mtp`。这些切换不需要更换程序。
回退整个程序版本另见[两级回退包](MTP_SUBSET_MAIN_MERGE_2026-10-23.md#两级回退包)。

子集只裁剪草稿投影，主模型完整 head 继续驻留，新增权重和映射
320.25 MiB；加载中转和文件页缓存另占统一 RAM。BF16 保持，但草稿
候选和投影舍入可能变化，不承诺任意输入输出无损。受测收益、质量
和资源边界见[有界验收](MTP_SUBSET_RESUME_2026-10-23.md)。

SHA2 校验加速无需启动参数：支持时自动使用 ARM SHA2 指令，否则走
软件实现；源权重、tokenizer 和派生产物的完整 SHA-256 校验保留。
它减少子集加载时的校验耗时，不省略校验，也不改变 head 的默认选择。
实测启动成本见[SHA2 验收](SHA2_STARTUP_2026-10-23.md)。

### 固定 k3 历史 suffix 草稿

在上面的完整 head 或子集 head 服务命令末尾添加 `--mtp-suffix`，即可
尝试从本请求已提交历史中取三个草稿 token。选定匹配至少32 token，
须通过数字格式过滤且首候选与已计算的d0一致；否则继续使用神经草稿。
候选使用完整词表的全局ID，不要求都属于65536行子集；仍经过目标模型
四行验证及接受前缀状态更新。索引不跨请求保存。

移除 `--mtp-suffix` 后重启即关闭该功能，不改变 head 选择。它不能与
`--no-mtp`、非3的k、`--allow-media` 或超过262144的容量
同用，不支持的组合启动失败。输出或上下文不足时沿用普通decode尾部。
`generate` 不接受该开关，其验收范围不随HTTP扩展。

每请求索引动态内存上限2MiB，共享按需token属性缓存上限256KiB，另计
对象、tokenizer临时分配和allocator成本。1长＋3短重复代码/文本的
E2E吞吐收益为完整head约1.98%/1.83%、子集约1.12%/1.05%；decode收益
分别约5.44%/5.22%、2.99%/2.85%。子集未达原3%decode目标，用户接受
本次实测收益与小幅保护负点；统计总体非劣未建立。旧单流短重复收益
属于旧程序身份的证据，不替代这些并发长输入测量。

上述4槽配置按输入加最大输出选择最小可用合适槽：最多一个活动请求
超过65536 token预算，其余三个最多65536（输出也占容量）。prefill暂存
以4096 token分块消费。执行槽仍为4个，解析/排队/生成请求总数上限32；
16/32突发只验证了短请求，不保证32个长请求的完成时限。单请求body
上限96MiB、全局body预算192MiB，超限仍会拒绝。长prefill会影响其他请求
TTFT，客户端须为排队留足超时。使用、回退及健康检查见
[长短agent交付记录](MTP_SUFFIX_AGENT_DELIVERED_2026-10-27.md)。

### 完整会话缓存

为需要跨工具等待复用的长会话显式启用缓存：

```bash
install -d -m 700 .q4t-work/agent-session-cache
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 \
  --mtp-suffix --session-cache-dir .q4t-work/agent-session-cache
# 使用以下旧子集时，同时追加两项参数
# --model-dir "$HOME/models/dev/llm/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream"
# --mtp-subset-head .q4t-work/session-cache-20261027/delivery-package/artifact
```

需要私有缓存时，主代理和各子代理各自用 `secrets.token_hex(32)` 生成并保存
`session_id`（64 个小写十六进制字符）。同一会话串行复用这个 ID，每轮在请求
顶层传入，并提交包含新增工具结果的完整 `prompt` 或 `messages`。
普通短请求可省略 ID，此时不使用私有会话缓存，标准提示缓存
仍按自身策略生效。正常响应结束后释放执行槽。保存成功时，其他请求使用原槽
后，下一轮可以恢复到任意容量足够的槽。长于65536的请求仍只能使用长槽。

要稳定命中，客户端需保留原始模板文本及生成历史。本轮收益使用预渲染
`prompt`测量；`messages`恢复前也逐token检查，但模板会trim文本、重建
thinking和工具调用。带thinking的整段输出直接放回`content`可能被重复
包裹，结构化接入需保留响应选定的`reasoning_content`或`reasoning`、`content`和`tool_calls`。
历史被改写、压缩或模板选项改变时可能未命中并重新prefill。当前没有针对
某个agent SDK的即插即用适配验收。

检查响应的`usage.prompt_tokens_details.cached_tokens`；流式请求需同时传
`"stream_options":{"include_usage":true}`。大于0表示实际恢复的目标前缀
token 数，0 表示本次重新计算。此计数也可来自提示缓存。上述 k=3 请求走 MTP 时，
缓存保存最后一个完整 MTP 边界，最多 4 个旧
尾部输出token仍会重算。跨轮状态正确性以独立接受前缀参考和实际HTTP为准，
不承诺任意输入与fresh prefill位级相同。

首版同进程内最多8份快照、SSD总预算24GiB、30分钟TTL；淘汰/过期/进程
退出后正常重新prefill。目录需本用户私有0700、非tmpfs且支持O_DIRECT和
O_TMPFILE，匿名文件不会显示为普通缓存文件。新增RAM预算预留32MiB，
并不释放已分配GPU槽位内存。保存/恢复会占模型锁并影响其他请求等待。
显式指定任一缓存目录时不能同时启用路由追踪或专家卸载。开启 MTP 时还要求
k=3 和显式 `--seq-capacities`。关闭 MTP 或请求走普通解码时可使用目标模型快照，
其中媒体状态只能在完整视觉块边界复用。上例的 `--mtp-suffix` 仅适用于文本。
移除 `--session-cache-dir` 并重启即可关闭私有会话缓存，客户端同时停止传 ID。

受测1长＋3短两轮事务（含首次保存、其他请求占槽、恢复）的净耗时降低
27.5%～27.8%，恢复TTFT降低约95%；首轮写盘增加约8.8～9.4秒。数据是两种
head各一个代码/文本描述性配对，不保证任意agent工作流收益。完整结果、
保护负点、统计限制和回退见[会话缓存验收](SESSION_CACHE_RESULT_2026-10-27.md)。

对于反复恢复、续写再保存的长会话，在启动命令前加
`Q4T_SESSION_INCREMENTAL=1`可显式减少重复快照写入；程序默认关闭，
公共池不受该开关影响，客户端参数不变。两head受测生命周期吞吐分别
+5.01%/+9.43%，再存约3.4秒、重复写入−96.97%；首次仍全量，首次事务
保留−1.97%/−1.83%/−0.62%观察值。见[增量保存交付与回退](SESSION_INCREMENTAL_DELIVERED_2026-10-29.md)。

### 跨会话公共prefix共享

要同时启用suffix、完整会话缓存和公共prefix共享，按1长主agent＋3子代理
实际接入，见[完整启动与客户端示例](AGENT_CACHE_INTEGRATION.md)。
其中包含可运行的5请求Python流程：主保存→三子并发只读→主等待后恢复，
以及token容量检查、ID生命周期、流式usage/EOF、取消和messages适配说明。

主 agent 和子代理需要复用完全相同的系统提示、工具定义或共同历史时，
可以显式选择共享池目录和可写入的前缀长度。以下是两种缓存并用的示例。

```bash
install -d -m 700 .q4t-work/agent-session-cache .q4t-work/agent-prefix-cache
./.q4t-work/dev-build/q4t serve --host 127.0.0.1 --port 8000 \
  --max-seq 4 --max-prefill 4096 --max-len 208896 \
  --seq-capacities 208896,65536,65536,65536 \
  --mtp-suffix --session-cache-dir .q4t-work/agent-session-cache \
  --prefix-cache-dir .q4t-work/agent-prefix-cache \
  --prefix-cache-checkpoints 8192,32768,65536
# 使用以下旧子集时，同时追加两项参数
# --model-dir "$HOME/models/dev/llm/garnermccloud/Qwen3.8-Flash-Next-NVFP4-SSD-Stream"
# --mtp-subset-head .q4t-work/prefix-seed-20261028/delivery-package/artifact
```

为同一可信共享组生成并保存`secrets.token_hex(32)`作为
`prefix_cache_scope`；不同组使用不同scope，各会话的`session_id`仍分别
生成。客户端仍发送完整历史，各agent专属角色提示放在公共token前缀之后。
这个scope是共享缓存的能力凭据，应像私有session ID一样保护。

源请求在顶层明确指定一个种子边界，例如：

```json
{
  "prefix_cache_scope": "同组共享的64个小写十六进制字符",
  "prefix_cache_write_tokens": 8192
}
```

子请求使用同一个scope，省略`prefix_cache_write_tokens`或设为0，只读复用。
示例scope需替换为实际生成的值；上述字段加入正常chat请求体即可。
源请求成功结束后才发布种子，提前到达的子请求可能未命中而正常prefill。
没有指定正边界的请求不会自动写公共缓存，已有相同种子不重复覆盖。
私有会话恢复优先；已跨过所选边界时跳过补种子，不为了保存重新计算。

公共长度可以配置，不锁死业务场景。`--prefix-cache-checkpoints`允许1～4个
1024～131072之间的边界；请求的正边界必须在此列表中，且小于实际输入
长度，否则400。业务输入长度仍由槽位/上下文容量约束，不必等于边界。
当前收益验收点是8K和32K，其他配置不自动取得相同收益保证。命中取最长
精确token前缀；相同可见文字在模板或token发生变化后可能miss。
通过`usage.prompt_tokens_details.cached_tokens`检查实际恢复长度，流式需
`"stream_options":{"include_usage":true}`。

公共池最多 8 项、8 GiB SSD、32 MiB RAM 预算（含 8 MiB staging）。
原生共享前缀 TTL 为 30 分钟，标准提示缓存另按请求策略处理。公共池和私有池
分别有界，同进程有效，重启、过期或淘汰后重新预填充。目录要求与
私有池一致。恢复复制完整状态到独立槽，不释放预分配槽内存，也不是GPU
KV页物理共享。保存/恢复占模型锁，未测混合负载的等待时间不作保证。
停止传递 `prefix_cache_scope` 和 `prefix_cache_write_tokens` 即可退出原生共享组。
移除 `--prefix-cache-dir` 和 `--prefix-cache-checkpoints` 只会恢复默认目录与边界。
若要让一次 Chat 请求跳过标准提示缓存，选择 `explicit` 且不设置断点。
私有 `session_id` 独立生效。

受测1长主agent＋3子代理、两种head的事务净耗时：共享8K缩短3.85%～6.90%，
共享32K缩短21.72%～23.19%，包含第一次种子保存。8K种子约368MB、保存
0.358～0.384秒；32K约1.125GB、保存1.103～3.706秒。五档保护仍有小幅负向
观察，总体统计非劣未建立；完整数值、RAM成本、接受边界及回退见
[显式种子验收](PREFIX_SEED_RESULT_2026-10-28.md)。不自动打开缓存，
也不承诺任意agent SDK接入、任意前缀长度或32个长请求的延迟收益。

### 其他入口与验收范围

启动计划在`auto`下仅对明确不支持的模式在计划开始前选择旧路径；
元数据、预留或交付失败直接停止。支持范围与本次1K可靠性验证见
[正式交付记录](STARTUP_DELIVERY_2026-10-21.md)，不代表新增长输入、
并发或性能优化结论。

`generate` 是另一套调用路径：输出上限默认 64，默认尝试加载 MTP，
接受 `--mtp`、`--mtp-k`、`--mtp-subset-head DIR`、`--max-prefill`、
`--model-dir`、`--max-tokens`，指定子集时同样要求 k=3，
**目前不接受 `--no-mtp`**；不能将 serve 的参数或验收直接套用到它。

冻结验收范围为本机 Thor、既定 checkpoint、纯文本 greedy、单流 k=3、
`--max-seq 1 --max-prefill 8192 --max-len 208896`，以及上述显式1长＋3短
agent配置。其他 CLI、媒体、并发布局或 k 值不随此矩阵取得验收。
T>1 与普通 decode 的舍入路径不同，遵守
[EVALUATION](EVALUATION.md) 的 N=4 ULP 近 tie 合同；不承诺跨路径
逐位一致。默认监听 127.0.0.1。

性能评估使用 [tools/evalscope](../tools/evalscope/README.md) 的真实 HTTP E2E；
bench 不作为性能验收依据。归并方案、共用正确性修复与回退点见
[MTP 归并边界](MTP_MERGE_BOUNDARY_2026-10-15.md)。

`POST /v1/chat/completions` 使用 OpenAI 风格请求体，content 可为字符串或
parts 数组; 图像用 `image_url` (base64 data URL), 视频用 `video_frames`
(base64 帧数组)，仅在 `--allow-media` 下可接入。另有 `GET /healthz`、
`GET /v1/models`、`GET /metrics` 与 `POST /v1/requests/cancel`。

源码版的内联图像和有序帧支持 PNG、JPEG 和单帧 GIF。原生解码器按帧合计
输出与堆工作区，限额 256 MiB。损坏的 PNG 校验值返回 HTTP 400 和
`media_decode_invalid`。解码配额不足也按输入错误拒绝，实际主机内存
分配失败返回 503。取消在帧间及提交 GPU 前检查。文件上传的 WebP 和
视频容器另走各自的处理路径，详见[依赖边界](ARCHITECTURE.md#生产依赖边界)。

流式响应的每个SSE事件均为完整UTF-8。成功须有正常finish、按请求选项
返回的usage、`[DONE]`和完整EOF；HTTP 200或单独finish不能替代完整响应。
每次逻辑发送最多等待30秒，取消终态共用250毫秒预算；请求deadline是
合作式取消，在途GPU工作完成后才释放资源。已知发送失败不发布新缓存。

指标口径：`q4t_ttft_seconds`仅计流式首个非空内容完成本地发送；原首目标
token就绪时点保留为`q4t_target_ready_seconds`，完整本地响应为
`q4t_response_seconds`。这些指标不代表客户端已消费。可靠性结果、
旧指标迁移和回退见[Serve交付记录](SERVE_RELIABILITY_2026-10-30.md)。

**长上下文注意**: `--max-len` 按需最小 (如 44K 用 49152), 单请求场景
显式 `--max-seq 1`; 未 pin `--max-len` 时按 `--mem-fraction` 自动推导
(auto-length)。预算器可对部分超预算配置执行 CAPPED 回退；这不覆盖
系统其他进程、运行时异常输入或全部主机内存分配。
