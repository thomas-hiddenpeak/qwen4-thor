# Qwen4-Thor 文档与实现核对 · 2026-12-16

本次审计记录 rev790 和下列基准提交。后续的登记、读包和迁移结论查
[当前状态](STATUS.md)、[客户端选择](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)和[运维说明](SERVE_OPERATIONS.md)。

**结论为部分相符。** 模型结构、PLE 表规模、设备登记和接口声明数有代码或实物支持。
原文中最影响使用的是构建输出与发布入口同名、缓存示例会被拒绝，以及把源码中的
客户端更新当成设备能力的风险。推测解码和 SSD 读取也有几处描述会误导性能分析。
下文记录修订前的问题、修订依据和仍需实测的部分。

[现行文档入口](README.md#现行入口) · [设备登记](STATUS.md#当前实际默认) ·
[任务与缺口](STATUS.md#全部任务进展与剩余缺口) · [历史链接查找表](evidence/documentation-audit-20261216/README.md)

## 先确定在看哪个版本

| 对象 | 核对结果 |
|---|---|
| 原工作区 `codex/assistant-run-recovery` | `b1f7b7d90`，2026-11-24。已被本次主线基准包含，落后 2,433 个提交。该版 `STATUS.md` 第 10 行记录 rev462，第 460 行附近仍有 rev426。两处都不能确定今天在机的版本 |
| 本次修订基准 | 主线 `56013a5ee8850ec4c1e078677f288c8f4b4384cb`。下文原文行号均按该提交，链接打开修订后的入口。用 `git show 56013a5ee:README.md` 可读原文 |
| 设备发行 | [rev790 回执](evidence/serve-responses-group-20261215/issued.json) 的 `runtime_source` 为 `5dbeb20f5`。本机默认引擎及主备包清单的 SHA-256 分别以 `92327e511244`、`f1aea36cd491`、`2a55f246e7eb` 开头，完整摘要与登记一致。STOPPED 指登记时的服务意图 |
| 独立客户端 | [12 月 16 日 Chat 工具校验版](evidence/serve-chat-tool-identity-20261216/readback.json)的 8 个文件摘要与基准源码一致。两份服务包中的 Chat 和 [Responses](evidence/serve-mcp-approval-correlation-20261216/readback.json) 读取器仍是旧版。逐包比较了 Python、Node 实现及 Responses 类型声明 |

## 直接影响运行和接入的差异

| 原文位置与影响 | 代码或发行证据 | 修订后的用法 |
|---|---|---|
| `AGENTS.md` 第 78 行、`README.md` 第 700 行附近把开发输出放在 `build/q4t`。在已部署机器上重新构建可能改动发布入口 | [CMake 目标](../CMakeLists.txt)第 882 行生成同名程序。本机 `build/q4t` 链接到 `.q4t-publication/current/q4t` | [开发构建](../README.md#构建)使用独立的 `.q4t-work/dev-build`。生成语法约束所需的 [XGrammar](../cmake/StructuredOutput.cmake) 要显式开启 |
| `README.md` 第 73、767–768、1003 行给出 `cache_control`，并称省略目录即可关闭前缀缓存 | [Chat 字段检查](../src/server/chat_contract.cpp)、[断点策略](../src/server/prompt_cache_policy.cpp)和[启动逻辑](../src/server/chat_server.cpp)第 363–387 行 | 在内容块使用 `prompt_cache_breakpoint`。提示缓存默认尝试打开，显式模式无断点时跳过。私有缓存另需 `--session-cache-dir` 和 `session_id`。详见[缓存说明](ARCHITECTURE.md) |
| `README.md` 第 731、767 行附近的开发容量、MTP 配置容易被理解成每次请求的实际行为 | [服务选项](../include/q4t/server/server_options.h)、[采样默认值](../include/q4t/server/sampling.h)、[生成分支](../src/server/chat_generation.cpp)与四份实机容量配置 | 262144 是模型上限，208896 是单流测试例。rev790 主备两包均为单槽、上下文 8192、预填充分块 2048。默认档加载 MTP k=3，轻量档关闭。Chat 默认温度为 1，只有满足条件的贪心文本生成才使用 MTP |
| `README.md` 第 260–265 行仍称搜索未接入，`ARCHITECTURE.md` 第 141、185 行仍称 Live 待发行、音频 API 未发布 | [网页索引](../src/server/web_index.cpp)、[Chat 搜索](../src/server/chat_web_search.cpp)、[Responses 搜索](../src/server/responses_web_execution.cpp)、[搜索交付](evidence/serve-web-search-delivery-20261117/README.md)、[托管通话](evidence/serve-live-media-discovery-20261201/managed.json) | 已有受配置约束的搜索、音频与实时会话。两包均含三种 Live 媒体程序。所选资产、系统库、插件与权限决定实际可用组合，详见[架构](ARCHITECTURE.md#外部依赖与可选前置接入) |
| `SDK_METHOD_COMPATIBILITY.md` 第 7 行仍以 rev788 为当前随包版本，`SERVE_OPERATIONS.md` 第 8–14 行只提早期迁移路径 | [随包清单](evidence/serve-responses-group-20261215/registration/conditions.json)、[独立版本](evidence/serve-mcp-approval-correlation-20261216/README.md)、[六向迁移](evidence/serve-responses-task-continuity-20261216/README.md) | rev790 已核对已存流回放。Chat 工具 ID 和名称检查、Responses 的两轮工具回填修复和 MCP 审批关联要选[独立客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。rev788 到 rev790 有四个已验方向，rev790 两角色之间有两个。仅适用于相应只读任务和协议 |

## 模型和实现

- 只读模型配置确认主干 48 层，其中 36 层线性注意力、12 层全注意力，路由专家
  512 选 10，另有共享专家。视觉编码器 27 层。详见[模型说明](MODEL.md)。
- [第 2 层](../src/model/decoder_layer.cu)使用 320,001,536 行、每行 160 字节的 FP8 表，
  共 51,200,245,760 字节。每 token 逻辑读取 16 行。实际 SSD 流量受页对齐、去重及缓存影响。
  [模型循环](../src/model/model.cu)到层发起请求，[页读取器](../src/ple/page_reader.cpp)使用
  `io_uring_submit_and_wait`，之后[重排和上传](../src/ple/ple_embedding.cpp)。
  不能由异步 API 推断已有跨层预取。MoE 专家默认驻留，启用 SSD 卸载时仍须按
  [统一内存约定](SSD_OFFLOAD_CONTRACT.md)计入中转和缓存。
- `MODEL.md` 第 224–241 行把上游的 top-k 复用和另一条 CUDA 流写成本地行为。
  [MTP](../src/mtp/mtp.cu)第 413、2078 行附近使用独立的草稿 KV 和索引状态。
  [全注意力](../src/model/full_attention.cu)第 1456、1600–1675 行附近按当前查询重新选组。
  512 个完整组各含 4 个 token，加上未满组的 0–3 个，最多 2051 个。
- [命令分发](../src/main.cpp)将直接推理 `serve` 与管理已封装服务的 `service` 分开。
  [托管控制面](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/src/service/service_cli.cpp)仍使用 Python。直接文本推理不需要 Python，
  [Python 执行工具](../src/server/native_python.cpp)单独按需加载解释器。nginx 和 systemd 可选。

## 覆盖数字能证明什么

按[冻结范围](evidence/serve-scope-decision-20261120/endpoints.json)与回执固定的官方快照比较。
157 条范围内路径共有 232 个方法，排除管理操作 `DELETE /models/{model}` 后为 231 个。

| 用同一口径重算的声明 | 成功状态完全匹配 | 已声明但成功状态不同 | 缺少声明 |
|---|---:|---:|---:|
| 原工作区的引擎与服务包声明（每份） | 158 | 0 | 73 |
| 主线[引擎声明](serve-openapi-v1.json)和[服务包声明](serve-openapi-bundle-v1.json)（每份） | 219 | 0 | 12 |
| rev790 主包与回退包内的声明（每份） | 219 | 0 | 12 |

两份实物中的声明文件与主线服务包声明逐字节相同。缺项与回执的 `pending_methods`
一致，图像 3 项、视频 8 项、内容来源检测 1 项。**219 只计方法及 HTTP 成功状态匹配**。
字段组合、客户端兼容、真实生成和失败恢复须查[业务矩阵](APPLICATION_SERVICE.md#api-兼容矩阵)
及相应实测。源码清单自检覆盖 1,455 个来源位置和 41 项变异检查，输出明确为
`semantics_certified=false`。复核命令和快照要求见[审计工具说明](../tools/serve_audit/README.md)。

[任务表](serve-master-goals-v2.json)有 33 个不同任务，2,243 条证据引用指向 740 个不同的
已跟踪文件。核对时去掉片段，2,220 条以 `docs/` 为起点，23 条以仓库根为起点。
本次只检查引用可达性。13 项仍有 `remaining_required`，涉及 A01、A07–A12、R07–R09、
Q01–Q03。真实私有供应商、NVML 不可用时的冷启动、整服务物理内存硬上限、宿主重启接管、
听感和用户 24 小时长稳等继续以[交付队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)为准。

## 导航与历史资料

修订前的文档索引第 543 行才出现 10 月的“现行入口”，状态页第 3426 行才出现设备登记。
已将[现行入口](README.md#现行入口)和[当前登记](STATUS.md#当前实际默认)前移，保留发布工具
识别的标题及登记正文。总计划用于查验收条件，交付队列用于查排期。日志记录当时的操作。

对基准提交中的 2,380 份 Markdown 做结构扫描，排除 `third_party/`。解析 CommonMark
及表格中的 14,356 处本地链接或图片，按 Git 路径核对文件、目录和 183 个 Markdown 片段。
代码块、外部 URL 和普通文本中的路径不计入。发现 195 处路径在该位置无跟踪目标，
另有 2 个过期标题锚点和 1 个行号定位符 `#L1-L24`。行号定位符单列。

- 根 README 改指[参考项目说明](REFERENCE.md)，文档索引与总计划已修复两个失效锚点。
- 142 处旧日志及 7 处快照或阶段材料写错相对路径。按原文保留要求提供
  [149 处可点击目标](evidence/documentation-audit-20261216/README.md)。原文中的链接仍会失效。
- 另有 45 处依赖本机模型、外部参考或工作区产物，查找表列出来源。干净克隆无法保证可用。
- 状态、计划、专题仍有重复的阶段叙述。下次发行应优先维护登记、任务表和随包差异，
  并复核当前入口。历史文档中的“当前”“待实现”只适用于对应版本。

改动文档中 44 个 Shell、17 个 Python 和 4 个 JSON 示例通过语法检查，未执行其中命令。
README 参数表的 32 个选项名均能在解析代码中找到。

本次只改文档。业务结论沿用对应版本的证据，未启动模型、连接 HTTP 服务或执行 GPU、
性能及长稳测试。结构扫描覆盖上述文件，语义核对集中在现行入口和表中所列路径。
