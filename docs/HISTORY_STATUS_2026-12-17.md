> **历史快照** · 以下为 `d8c3b5aa5` 的原文，保留当时的版本、计划、失败、路径与约束。
> 接续任务请读[当前状态](STATUS.md)与[有限队列](DELIVERY_QUEUE_2026-12-12.md)，核对实际工作区和用户决定。

# 当前状态（2026-12-17）

## 当前实际默认

本机已登记 **默认 rev792**。登记时服务意图为 `STOPPED`，模型启动 0 次，13 份客户与恢复状态通过复核。[rev792 发行回执](evidence/serve-storage-guard-release-20261216/issued.json)

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `cd5cc50f5bbf1a248ee8248ef9a1c22e6ebe98408722300aa1404643d6f53d1f` |
| 回退服务包清单 | `ca62959a2a0951f038e31b338e152c520c1dc34a71978f1ad7efa7e4018c4a1d` |
| 默认引擎 | `4db84ea677b2de1daa122d489a899dadad27d51858cdaa1b751e7a61a78bac20` |

发行包为范围内 231 个方法中的 219 个声明了预期成功状态。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。真实 24 小时运行由用户安排。

## 全部任务进展与剩余缺口

详细内容与原始证据以[任务表](serve-master-goals-v2.json)为准。

| 范围 | 当前状态 |
|---|---|
| G00 | 用户范围决定已落实；完整推理/应用服务必做，平台管理API不纳入 |
| A02—A06 | 消息模板语义、采样、工具控制、结构化输出及 Completions/Models 已交付 |
| A08 | Chat/Responses 持久对象和会话已交付，Agent 等应用资源仍在推进 |
| A01/A07/A09—A12 | 已有大量实际业务交付；剩余字段/媒体/内建后端、Live及完整客户端组合继续 |
| N01—N07 | 原生接入、TLS/CORS/Key/配额、HTTP、运维和发行已交付；nginx/systemd为可选集成 |
| R01 | 诊断日志读端退出、停读、写入失败与描述符耗尽已隔离；rev592 完成同一模型 Chat、主轻容量及托管恢复短验。 |
| R02—R06/R10 | 既有降级、自监护与恢复流程已交付，新增能力的恢复组合继续。 |
| R07—R09 | 冷准入、物理DRAM边界及压力/宿主组合仍需完成；未获维护交接不干预其他服务 |
| Q01 | 项目资料查询真实闭环已交付，新增后端/客户端/故障组合继续 |
| Q02/Q03 | 已登记的发行和回退包见上表。Q03 记录对应的长稳计划和运行状态。 |

辅助依赖失能不能连带停止健康核心业务；监控恢复不自动重启模型，
真正设备故障仍保留保护。真实云账户验证依赖部署方配置，不能把
本地合同测试写成真实账户验收。长稳工具/交接仍属本任务，实际长跑
由用户开展。

## 文档核对

[12 月 16 日审计](DOCUMENTATION_AUDIT_2026-12-16.md)按当时的 rev790 保留。
已复核当前源码中的 Chat 缓存断点、使用示例与客户端选择，登记与 SDK 以本页及
[客户端指南](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)为准。

## 工程治理首版

[治理规则](ENGINEERING_GOVERNANCE.md)沿用 Serve 总目标、验收分级和运行安排。
[主线生效复核](GOVERNANCE_ROLLOUT_2026-12-16.md#主线生效复核)接入 PR 的 `host-contracts`。
交接同时列出下次发行的单列条件，按场景核对迁移与工具选择。检查通过只证明相应快照一致。
[登记核对](../tools/ci/serve_handoff.py)以任务表和发行回执为准。登记摘要和任务表已前移。
[本地接续](GOVERNANCE_ROLLOUT_2026-12-16.md#在长任务中保留接续点)可提示待对账操作和人工暂停。
开发示例使用独立构建目录。可按需核对待随包验收回执的最近变更时间，长稳登记与 Q03 交叉检查。
[首轮试行](GOVERNANCE_ROLLOUT_2026-12-16.md#首轮试行结果)已核对登记、历史冲突和独立客户端。
下次相关发行复核合批等待、主备交接和误报，不启动用户的长稳计划。

## Responses 创建重试与后台任务

[Responses 创建](evidence/serve-response-creation-replay-20261217/README.md)收到 SDK 的正重试次数时，先核对是否会保存结果、排入后台或涉及上下文与工具。Thor 上后台 JSON 与前台 SSE 重发都返回 409，未重复生成。无状态前台对照、计数与已知 ID 查询正常。L2 源码短验通过，设备保持 rev792。

## 避免断线后重复生成已存 Chat

原生 TLS 入口现在转交重试标记。开启 [Chat 存储](evidence/serve-chat-creation-replay-20261217/README.md)时，带正重试次数的创建请求在生成前返回 409。Thor 上 Python 的 JSON 和 Node 的 SSE 各只生成一次，标记重发未增加 token，普通 Chat 正常。L2 源码验证通过。设备保持 rev792，外部代理可能丢弃标记，创建时仍须禁用自动重试。

## 断线后读回 Chat 回答

Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。四种持久任务状态可显式升级，无重复工具读取。当前独立包 `17d570fc8f1a`。设备保持 rev792，旧包和旧账本保留。

## Chat 保存失败时避免重复推理

修正[创建 Chat 时的保存错误](evidence/serve-chat-save-retry-20261216/README.md)。六版 SDK 的 36 组 503、409、429 对照由两次发送降为一次，另 24 组保持一次。504 现返回正确的 Gateway Timeout 状态行，保留已有业务错误码。响应头前断线仍要关闭创建的自动重试，并按原 ID 查询。404 保留结果未知。Thor 主机验证通过，设备仍登记 rev792。

## Chat 首次保存的内存保护

开启[Chat 保存](evidence/serve-chat-save-memory-20261216/README.md)时，密集历史在生成前预留内存，发布前再核对答案和快照。Thor 低余量下 JSON 和 SSE 都返回 503，未生成或落库。另一租户可保存并读回答案，恢复余量后原请求均成功。L2 源码验证通过。设备仍登记 rev792，R08 整机物理内存硬约束未完成。

## 已存 Chat 的页内工具关联与跨页续聊

仓库内的 [Python SDK 助手](evidence/serve-stored-page-turns-20261216/README.md)核对同页工具回填，并可用 `restore_stored_history` 读取完整续聊输入。四版 SDK 保留 96 个合法页面，拒绝前版放行的 160 个异常页面。整段读取保留 60 条历史，拒绝 168 条，其中 32 条只有联查多页才能识别。51 项定向测试通过，236 次原有读取判断不变。仓库内 L1 已交付，独立包仍为 `ad4b6a90f0cc`。设备保持 rev792，R07 继续暂缓。

## 多代理回答与签名检查点

Python 和 Node [Responses 客户端](evidence/serve-agent-result-readers-20261216/README.md)核对委派目标、可见子任务回答和流式回执。六版 SDK 保留 72 次正常读取，拒绝 270 个反例，其中前版误收 264 个。369 项定向测试通过，另 1,086 次工具回放判断不变。Thor 上 24 组续读、8 组跨版拒绝后独立读取符合预期。显式设置 `multi_agent` 的流须用原版本续读，或单独查询同 ID 的已存结果。不要重新发起生成。当前独立包 `ad4b6a90f0cc`，保留前版。设备仍登记 rev792，R07 继续暂缓。

## 网页检索与托管工具的执行结果

Python 和 Node [Responses 客户端](evidence/serve-hosted-output-readers-20261216/README.md)核对网页来源和图片、解释器日志、Shell 输出及退出状态。六版 SDK 离线保留 300 次正常读取，拒绝前版放行的 486 个反例，另 300 次文件检索判断不变。361 项定向测试通过。当前独立包 `5b014f4c930e` 可用，保留前版。设备仍登记 rev792，R07 继续暂缓。

## 文件检索结果和引用

Python 和 Node [Responses 读取器](evidence/serve-file-search-receipts-20261216/README.md)核对文件检索的查询、命中、引用及断线补查。六版 SDK 离线保留 72 次正常读取，拒绝 228 个异常回包，其中 222 个前版会放行。343 项定向测试通过。当前独立包 `3120c7abba4d` 已验证。隐藏结果时无法核对引用文件与命中的对应关系。设备仍登记 rev792，R07 继续暂缓。

## Python 客户端与任务共用 HTTP 传输检查

Python [独立客户端与持久任务](evidence/serve-http-framing-20261216/README.md)现在共用 HTTP 长度和分块检查。新旧归档对照保留 12 个正常回包，拒绝旧包放行的 40 个故障回包。177 项定向测试通过。#730、#731、#732 可直接规划到本版，Thor 上 12 组显式迁移均未重复读取资料。当前八文件归档 `39d868b764d8` 可用，保留旧包。设备仍登记 rev792，R07 继续暂缓。

## 持久任务的工具授权与旧账本迁移

[持久项目查询](evidence/serve-task-reply-integrity-20261216/README.md)现在拒绝有歧义或截断的 HTTP 回包。两版源码、每版四种任务状态通过显式升级验证。已保存的结果没有重复读取，未决任务没有自动重发。Thor 上通过 58 项定向测试，六个真实场景的离线回放保留 24 个完整回包，拒绝 60 个故障回包。L2 源码验收完成。安装独立客户端不会迁移任务。设备仍登记 rev792，R07 继续暂缓。

## 工具调用前核对 HTTP 响应完整性

独立包里的 Python 和 Node [Chat 客户端](evidence/serve-chat-reply-integrity-20261216/README.md)现在拒绝带范围标记或冲突媒体类型的成功回包。工具 JSON、SSE、已存历史和取消回执保留 12 个正常对照，拒绝旧版放行的 36 个反例。278 项定向测试通过。当前八文件独立包 `8ce212ca3ad1` 可用，设备仍登记 rev792。

## 已存消息的 HTTP 响应和引用位置

[Python 单页助手](evidence/serve-stored-page-http-20261216/README.md)现在校验完整的 200 JSON 响应及 UTF-8，引用位置在校验前不丢失精度。四版 SDK 均复现并拒绝 10 类异常，152 次原有分页回放的判断不变，45 项定向测试通过。仓库内 L1 已交付，独立客户端和设备 rev792 未变。

## 客户端重启后的写入恢复与配额释放

[已存写入回执](evidence/serve-stored-receipt-recovery-20261216/README.md)可在客户端重启后只查询原结果。修复了回执阻止同租户过期对象释放、导致创建返回 429 的问题。Thor 上六版 SDK 找回全部 11 次丢失确认，保留 6 次后续修改，3 次追加只增加 3 条。L2 源码验证通过，设备仍登记 rev792，保持停止意图。

## 长会话写入与低余量恢复

[会话写入内存保护](evidence/serve-conversation-write-memory-20261216/README.md)覆盖创建、追加、移除成员和压缩。Thor 低余量下四次大写入均在提交前返回 503。小会话可写，旧回执可读，另一租户答出 43。恢复余量后原历史未变，创建、追加、幂等回放和删除通过。L2 源码验证通过，设备仍登记 rev792。整服务物理内存硬上限仍待解决。

## 丢失写入确认后找回原结果

[四个已存写入接口](evidence/serve-stored-write-keys-20261216/README.md)现在可以通过同一租户的 `Idempotency-Key` 找回首次提交的结果。六版 SDK 在 Thor 上丢失 11 次确认后，均找回原回包，保留了 6 次后续更新，3 次追加只增加 3 条。L2 源码验证通过。设备仍登记 rev792，保持停止意图。下次综合发行配套更新原生入口和引擎。此前继续关闭这四种写入的自动重试。

## 已存消息的请求与回包核对

[Python 已存消息分页](evidence/serve-stored-page-identity-20261216/README.md)按 Chat ID、游标、方向和页长检查每个条目，拒绝重复 JSON 字段。四版 SDK 离线回放 152 次，保留 64 份合法页面和 8 次原生 404，拒绝 80 份错误页面。已知输入条数时还可检查首尾截断。49 项定向测试通过。仓库内辅助函数可直接使用。独立客户端与设备 rev792 未变。

## 网关测试的干净检出

[空构建目录验收](evidence/serve-stored-write-replay-20261216/README.md#全新源码目录的网关测试)已在本机通过。未配置 nginx 时执行 9 项，保留 3 项可选集成。指定 nginx 时执行全部 12 项。

## 已存写入的自动重试与 Agent 幂等键

[四个已存对象写接口](evidence/serve-stored-write-replay-20261216/README.md)会在 SDK 标明自动重试时阻止重复执行。六版 SDK 在 Thor 上模拟首次成功回包丢失，修复后 6 次更新保留后来写入的值，3 次追加各写一项，2 次创建未重复。两次 GET 重试正常。原生入口和受管 nginx 的重试计数与 Agent 幂等键转发结果一致。设备保持 rev792 和停止意图。源码 L2 已通过，随包交付留到综合发行。现用版本需关闭这四个 POST 的自动重试。

## 已存 Chat 和会话的元数据更新

[Chat 和 Conversations 的元数据更新](evidence/serve-stored-metadata-memory-20261216/README.md)会按整条历史预留内存。Thor 一次启动、20 条 TLS 请求、2 次生成。余量不足时两次大更新均在写入前返回 503，小更新和另一租户的问答正常。余量恢复后原值未变，再次更新成功，历史逐字节一致。32 项原生测试和六版 SDK 的 72 次离线操作通过。设备保持 rev792 和停止意图。随包交付留到综合发行。

## Responses 工具发现与调用参数

Python 和 Node 现在会核对[工具发现的参数、结果约束及语法](evidence/serve-discovery-bindings-20261216/README.md)，并按原请求推导出的严格默认值检查调用。六版 SDK 离线保留 78 次合法读取，拒绝旧版放行的 174 次错误变体。333 项定向测试通过。设备保持 rev792。

## 主备包新增协议文件的发行预检

[主备源码预检](evidence/serve-protocol-export-20261216/README.md)可分别核对 CMake 新增和移除的协议输入。用 rev792 两个实际父提交各核对 5,867 个文件，保留回退的三个专有文件。44 项测试通过，8 组不一致资料被拒。设备保持 rev792 和停止意图。下次综合发行须重新核对容量、六向项目续读及挂起程序回退。

## Conversations 读取与续答

[会话单项和分页](evidence/serve-conversation-read-memory-20261216/README.md)会在复制前按所选内容预留内存。Thor 实测 1 次启动、20 条 TLS 请求、2 次生成。低余量下三项大读取返回 503，另一租户仍能完成 Chat。恢复后重读逐字节一致，原会话续答正确读出登记版本 792。28 项原生测试和六版 SDK 的 102 次离线 GET 通过。设备保持 rev792 和停止意图。随包同步留到综合发行。

## 已存 Chat 消息的展示一致性

[已存消息的展示内容](evidence/serve-stored-projection-20261216/README.md)现逐项核对原始分段、文本、拒答、媒体和缓存标记。四版 Python SDK 离线回放 104 次读取，保留 36 次合法结果，拒绝 68 次不一致结果。普通声明仍须配套校验。设备保持 rev792。

## 已存 Chat 回答和列表的内存保护

[存储回答及列表](evidence/serve-stored-completion-memory-20261216/README.md)在低余量时先拒绝大结果，小查询和其他租户的问答仍可用。Thor 实测 1 次启动、13 条原生 TLS 请求、3 次生成，余量恢复后两份回包逐字节一致。25 项 CPU 检查及六版 SDK 的 54 次离线 GET 通过。rev792 设备保持停止，随包升级留到综合发行。

## Chat 视频输入和已存消息

[视频时间戳和视觉来源总数](evidence/serve-chat-video-contract-20261216/README.md)已在 Chat、预检及已存消息等五个入口核对。28 组 CPU 对照中，各入口原先漏过的 11 组现均被配套校验器拒绝。四版 Python SDK 离线读取 120 页，44 次通过，76 次拒绝。普通声明仍须配合校验器或原生预检。设备保持 rev792。

## Responses 跨进程恢复

Python 和 Node 可以通过[签名检查点](evidence/serve-response-checkpoint-20261216/README.md)跨进程续读 Responses。六版 SDK 保留 18 次合法续读，拒绝 72 次工具策略、读取模式、输出格式或模板变更。329 项定向测试和 TypeScript 检查通过。应用须保存可信原请求、最新位置和调用账本。设备保持 rev792。

## 工具调用断线恢复

Python 和 Node 在[断线重连](evidence/serve-tool-policy-resume-20261216/README.md)时核对原工具声明、选择、调用限制和 MCP 审批。原请求和回包同时放宽选择时，六版 SDK 均拒绝直接调用，游标保持在 1。321 项定向测试通过。单独保存数字序号的应用仍须从可信存储加载原请求和审批资料。设备保持 rev792。

## 程序化工具执行后的调用范围

[程序化工具选择](evidence/serve-program-choice-20261216/README.md)在续答时保留原范围。函数同时允许两类调用时，强制程序执行后仍不能直接调用它。13 项原生测试通过。Thor 实测一次启动、两次生成，读取真实发行记录并返回 792，18 个流式事件和同租户存储一致。Python 和 Node [独立客户端](evidence/serve-program-choice-20261216/README.md)在交出工具结果前检查选择范围。313 项测试通过。六版 SDK 保留 198 次合法读取，拦截旧版放过的 234 次异常调用。设备保持 rev792。必须保留双调用方且依赖服务端限制的部署等下一次综合发行。

## 程序状态升级和回退

[程序迁移检查](evidence/serve-program-state-migration-20261216/README.md)现要求完整声明新旧状态版本、输出上限和访问约束，数组中的布尔值也不能代替整数。68 组隔离样例中的 34 个误放行均已修复。101 项定向测试、四次 Thor 隔离账本迁移和九次挂起调用进程检查通过。设备仍为 rev792。启用 v2 前还须在新主备包上双向验证挂起调用。

## 程序化工具媒体结果的读取与续接

Python 和 Node [独立读取器](evidence/serve-program-media-reader-20261216/README.md)在交付程序化工具结果前核对文档、图片、视频帧和时间戳。六版 SDK 离线回放保留 120 次有效读取，拒绝了上一版放过的 504 次异常结果。原实机业务组的 156 个判定一致。307 项客户端测试通过。未改 rev792 和任务账本。

## 程序化工具的文档和视频回填

程序化工具可用 `file(dataURL)` 回填文档和视频。[Thor 短验](evidence/serve-program-inline-files-20261216/README.md)用 1 次启动、2 次生成核对工具回填、7 帧视频、首尾颜色、存储和跨租户隔离。23 项原生测试和六版 SDK 的 156 次离线读取通过。候选可续接 v1，rev792 不能执行新签发的 v2。设备保持 rev792，部署此功能前主备包都需验证两版接续。

## Responses 回显格式与续读

Responses [独立客户端](evidence/serve-response-format-identity-20261216/README.md)在提交游标或交出工具调用前，核对显式输出格式及详细程度。六版 SDK 离线回放保留了 48 次有效读取，拒绝了上一版放过的 252 次异常回包。303 项定向测试通过。设备随包版本仍为 rev792。

## 压缩窗口和本地工具历史

Responses [独立客户端](evidence/serve-reader-history-20261216/README.md)在压缩后保留可见的工具约束。遇到引用或省略的密封前缀，应用可提供同租户保存的原件。本地原件不随请求发送，不能批准 MCP 调用。19 条原生观察、297 项客户端测试和六版 SDK 的 80 轮离线恢复通过。Chat 和持久任务运行文件未变，设备保留 rev792。

## 工具派发前的字符串格式核对

Python 和 Node [独立客户端](evidence/serve-reader-formats-20261216/README.md)在交出严格工具参数和结构化回答前检查 9 种字符串格式与锚定字面量。Responses 使用模板时也保留本轮显式工具的约束。原生校验器补齐双向文字域名的数字检查。四条读取路径各通过 2,541 个样本，六版 SDK 离线恢复 200 次。Thor 隔离账本保留四种任务状态。rev792 随包版本保持不变，原生修改待综合发行。

## 结构化解码最后一段回包的截止检查

旧版在读取最后一段掩码后被延迟，2,050 毫秒仍交出令牌。[源码修复和 Thor 验收](evidence/serve-grammar-step-deadline-20261216/README.md)保持 2 秒上限，越时不再提交结果。受控暂停语法子进程后请求返回 503，原模型继续完成项目资料查询和 51 个流式事件。新增回包阶段和慢步骤 CPU 采样。最初自然超时原因仍待查，rev792 尚无此修改。

## Responses 工具回包与跨进程续读

Python 和 Node [独立客户端](evidence/serve-prompt-receipt-20261216/README.md)在交出 Responses 工具调用或推进游标前，核对模板 ID、变量及已选版本。新包拒绝了旧包放过的 30 个异常回包，6 个正常回包均选出正确工具。80 次原生 CPU 引用对照、315 项定向测试、六版 SDK 的 150 次离线恢复通过。持久任务的 18 个运行文件未变。rev792 随包版本未换。

另按授权无损归档 765 份已关闭的历史调试转储，逐文件校验并抽取 6 份恢复，净释放 646.47 MiB。转储与先前批次无重叠，路由进程未变。

## Realtime 与 Responses 的提示模板

独立应用声明已支持显式 Responses 和 Realtime 提示模板的创建、追加与版本读回。配套校验器检查变量替换、分段上限和 Responses 工具检索配对。[207 组 CPU 对照](evidence/serve-realtime-prompt-contract-20261216/README.md)与原生结果一致，45 项单测和 20 份历史回包通过。只使用普通 JSON Schema 仍会漏过 35 组错误。rev792 未改。

## 请求控制字段与模板回归

已对齐 Chat、Completions、Responses 创建及取消请求的控制字段，修正末尾换行、保留 ID 前缀、模型标签与文件标识等误收。[221 组 CPU 对照](evidence/serve-wire-string-boundaries-20261216/README.md)中原有 53 处差异，修正后均与原生结果一致。另核对 12 条历史模板和 33 项单测。模型别名仍需服务端确认，rev792 随包声明未变。

## Responses 在内存余量不足时的读取保护

源码已为 Responses 的快照、输入分页和 SSE 回放加入共享内存检查。低余量时大读取返回 `response_read_memory_exhausted`，已开始的订阅单独收到错误事件。[Thor 短验](evidence/serve-responses-read-memory-20261216/README.md)在同一进程完成 14 条 TLS 请求。小页、另一客户生成和恢复后续答均正常。六版 SDK 离线回放 30 组，拒绝错误结果后都能从已核验的游标续读。rev792 未替换，整服务物理内存硬上限仍待解决。

## 助理历史的离线校验

配套校验器现检查同一条助理消息的推理字段和引用位置。两种推理字段都是字符串时须完全相同。引用按原始正文和拒答分段的 Unicode 码点计数。[56 组 CPU 对照](evidence/serve-assistant-history-relations-20261216/README.md)在 7 个入口的接受结果和错误位置均与原生规划器一致。28 项定向测试通过。普通 JSON Schema 校验器会忽略扩展规则。rev792 仍使用原随包声明，服务端已执行这些检查。

## Chat 函数参数的执行与回放

Python 和 Node 的[独立客户端](evidence/serve-chat-argument-budgets-20261216/README.md)现按原生层数、键与值总数以及 UTF-8 字节数检查函数参数。整批参数合法后才调用校验回调。带 ID 的历史错误文本可原样回填，不直接执行。75 组原生对照、275 项定向合同、六版 SDK 的 102 次模拟重提通过。另在 Thor 完成 L2 源码迁移核对，四种旧任务状态保持不变，12 条原始 TLS 回包重放通过。离线核对 411 和 263 条历史归档记录无需原运行目录。rev792 随包客户端和服务未改。

## rev792 登记与交接

rev792 已登记，设备保持停止。主包 `cd5cc50f5bbf`，独立回退包 `ca62959a2a09`。两包都已更新工具历史校验、流式读取、文件引用、存储回执恢复和内存准入。服务析构时已结清 MoE 辅助流分配。 [设备回执](evidence/serve-storage-guard-release-20261216/issued.json) · [两组条件](evidence/serve-storage-guard-release-20261216/registration/conditions.json) · [六向续答](evidence/serve-storage-task-continuity-20261216/README.md)

主备各两档合计 52 条 TLS 请求、14 次生成。另在隔离回环口核实两份受管服务，8 条请求、4 次生成，均已停止。12 条 TLS Chat 验证了 6 个中断任务，每个只读一次项目资料。存储故障注入曾过早触发退避，同进程的 Eval 扫描错误计数也曾增加，缺少逐条关联。重新打开后两包计数均为零。两份失败记录保留在[专项复核](evidence/serve-storage-guard-release-20261216/README.md)。

随包客户端固定在 `74e3915e4`，管理程序固定在 `acc5808f9`。之后的[音频、文件与缓存标记](evidence/serve-stored-media-contracts-20261216/README.md)和[图片地址与跨页视觉预算](evidence/serve-stored-vision-contracts-20261216/README.md)仍通过独立客户端提供。需要这些校验的应用继续使用独立版。其他修复可独立开发。下一次综合发行未排期。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49687853249/job/153053680987) 用时 41.3 分钟，4,419 项合同通过，失败和跳过均为零。停机登记用时 47.0 分钟。从合格容量租约开始到登记完成共 112.9 分钟。受监护业务和任务迁移合计有 11.3 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.9 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-storage-guard-release-20261216/registration/registration-intervals.json)

登记本身未启动模型，13 份受保护记录未变。219/231 是成功响应声明数，不能据此认定完整接口兼容。私有供应商、R07 冷启动、R08 整服务物理内存硬上限、R09 宿主重启、12 个媒体及来源方法、语音听感和用户长稳继续开放。上一轮语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

rev790 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-storage-task-continuity-20261216/README.md)

## 长稳交接前的空间检查

为保留长稳入口需要的空间，归档 66 份重复构建产物和 913 份已关闭的转储，合计净释放 3,004,145,664 字节，约 2.80 GiB。所有文件逐一核验，构建产物全部试恢复，转储抽样恢复 12 份。四批转储清单无重叠，路由器进程未更换。登记准入记录只计入冻结前的两批共 401 份。后两批共 512 份单列。运行长稳前仍需检查可用空间。

## rev792 登记前的阶段记录

下文按当时进度记录。当前随包能力、尚缺的验证与安排见[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)。

## 读写保护与客户端合批的资格

[双包资格](evidence/serve-storage-guard-release-20261216/README.md)已覆盖两个独立引擎和四个容量组合，设备继续使用停止状态的 rev790。每包直接链接 104 项合同，四档共 52 条 TLS 请求、14 次生成。主备都实测了写入结果未知、重开不重放、Eval 展开准入、低余量分页、两种 Shell 下载隔离和退出记账。两次故障驱动失败及后续分项证据一并保留。

产品固定在 `74e3915e4`，两份候选清单为 `cd5cc50f5bbf` 和 `ca62959a2a09`。后续两次独立媒体读取修复保留在源码和独立客户端。本轮需继续核对精确提交阶段 CI、受管启动、六向续答、回退及登记。R07 暂缓，用户长稳未执行。

## 已存 Chat 的视觉项与图片地址

[独立客户端 L1](evidence/serve-stored-vision-contracts-20261216/README.md)补齐跨页图片与视频合计 8 项、图片地址及内联帧格式。73 组与原生逐项一致，保留旧版 55 组误接收。两端重放上一版 97 组全部通过，另通过 269 项合同。六版 SDK 模拟重提 126 次。未下载或解码图像，未改 rev790 和产品冻结范围。

## 已存 Chat 的媒体与缓存标记

[独立客户端 L1](evidence/serve-stored-media-contracts-20261216/README.md)补齐已存音频、文件和缓存标记。旧 Python 与 Node 各接受了原生拒绝的 70 组输入。修复后 97 组全部对齐，265 项合同通过，六版 SDK 模拟重提 180 次。验证覆盖字段及内联编码，未做媒体解码。rev790 和此前冻结的产品范围保持不变，后续随包分发另行合批。

## 两组随包需求的冻结范围

[发行准备 L1](evidence/serve-deployment-review-20261216/README.md)已将产品范围固定在主线 `74e3915e4`。直接比对登记主备源码，补上协议清单以外的量化头文件检查。44 项合同与实际两组源码导出通过，遗漏头文件和覆盖回退文件均被拒绝。独立包可继续使用。rev790 保持停止，综合发行尚未执行。两角色、各两档容量和六向任务迁移仍需验证。

## 停止服务时结清 MoE 辅助流工作区

[源码 L2 回执](evidence/serve-moe-stream-release-20261216/README.md)核实，原先留到进程退出的 6 笔、109,038,336 字节已在服务析构时结清。42 项 CPU 检查、真实权重释放重建和 12 条 TLS 请求通过。直接调用的输入用量相差 1 个 token，已用容器 ID 交叉对照复现。rev790 仍停止，主备清账留到综合发行。整服务物理内存硬上限仍开放，R07 继续暂缓。

## 独立客户端核对容器下载引用

[Python 和 Node L1 回执](evidence/serve-container-citation-checks-20261216/README.md)显示，旧包会接受流和存储中同时写错的引用。现核对地址、文件名、标识及可见的执行归属。六版 SDK 保留 80 次正确读取，拒绝 560 次反例，274 项针对性合同通过。中断恢复缺少原调用时只能部分核对归属。rev790 未变，没有新增设备请求。

## 托管 shell 的文件下载引用

[直接与程序化调用的 L2 回执](evidence/serve-shell-file-citations-20261216/README.md)已核实文件下载、租户隔离和中断重放。主线旧实现能写入文件但缺少下载引用。修复后 27 项 CPU 检查通过，Thor 两种调用完成 12 条 TLS 请求，六版 SDK 离线读取 80 次。首次驱动配置超限单列保留。rev790 仍停止，主备随包能力在综合发行核对，R07 继续暂缓。

## 已存 Chat 大页的内存准入

[源码 L2 通过](evidence/serve-chat-page-memory-20261216/README.md)。拒答或视频展开前先检查选中页的共享余量。26 项 CPU 检查通过，Thor 一次模型启动、10 条 TLS 请求，低余量时只拒绝大页，小页和独立 Chat 正常。恢复后同一记录逐字节一致，两页恢复后的续聊答出 43。rev790 仍处于停止状态，主备包在下次综合发行核对。整服务物理硬限额仍开放，R07 继续暂缓。

## 从已存 Chat 恢复输入历史

[Python 和 Node 入口](AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)能跨页还原工具历史、媒体和拒答，避免将存储字段直接发回模型。三种读取器各通过 55 例，六版 SDK 在内存中提交的 102 份消息均与预期一致，原生 CPU 规划对照通过。[独立包及 L1 回执](evidence/serve-stored-chat-replay-20261216/README.md)可直接交接。rev790 主备包未变，内置更新留到综合发行。R07 继续暂缓。

## 已存 Chat 的下游声明

协议生成器现核对应用声明的 35 个共享定义，再生成 OpenAPI。修正两处历史工具差异，分页读取仍可分开返回调用和结果。[原生两页与 L1 验证](evidence/serve-stored-chat-association-20261216/README.md)使用已归档回包。rev790 保持停止，应用与消息声明在同一综合发行核对。

## Chat 历史校验

文本、视觉、消息、Chat 与预检的离线配套校验已能检查批内调用和连续结果。六版 SDK 的 1,074 份请求体与原输入一致。179 组历史和另 45 项参数对照均匹配原生规划器。普通 JSON Schema 单独使用仍有 16 组跨消息错误无法拦截。[使用方式与 L1 回执](evidence/serve-chat-history-presence-20261216/README.md)

已修复五个过期的输入语义指纹并补入按影响选取的检查。rev790 两包的消息和 OpenAPI 声明未替换，下次与客户端、后台内存保护共同核对。R07 按用户决定继续暂缓。

## Responses 客户端的失败终态

Python 和 Node 拒绝混淆内部原因与公开错误码的回包，坏终态不会推进续读位置。六版 SDK 通过内存传输保留 190 次合法读取，拦住旧版放行的 320 次异常。已补齐仅在 Python SDK 扩展字段可见的存储标记。[独立包与复核记录](evidence/serve-response-terminal-diagnostics-20261216/README.md)沿用旧账本及工具恢复约束。rev790 未变，内置更新和后台内存改动共用下次综合发行。

## 后台 Responses 的回执丢失与资源回收

后台任务退出后会释放输入及预留，保留客户名额直到确认持久化结果。自动保存未获确认时，诊断保留存储原因和响应 ID。原实现两例复现，最终版 16 项合同通过。实机故障后，同一模型进程仍能为另一客户回答 42。独立进程重开原目录，原终态不变、双向越权均为 404，新请求回答 157。[原始失败与补验记录](evidence/serve-response-reconcile-memory-20261216/README.md)

rev790 主备包保持停止，尚未内置修复。下次综合发行一起核对后台内存与客户端两组变化。R07 按用户决定继续暂缓。

## 独立客户端交接

[接入说明](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)与[核验命令](../tools/ci/client_handoff.py)现从同一份交付记录定位八个文件。可用 `--build` 从已审提交生成包，或用 `--check` 复核收到的包。当前包可逐字节重建。上一版包在当前提交下被拒绝，在原提交下通过。Python 和 Node 均从新版独立包读取了六组历史续答和一次结构化超时恢复的原始记录。未派发工具，也未迁移旧账本。

rev790 主备包保留原样。新版客户端内置和后台评测准入仍等同一综合发行。R07 继续暂缓。

## 引用与工具恢复

Python 和 Node 读取器在工具派发前检查引用地址。Chat 校验历史分段的字符范围，Responses 对缺少原请求的消息也核对已收到的引用和存储结果。Python 的只读恢复工具同时检查初始历史和每轮回执。L1 的 561 项合同、252 次 Chat 原生对照和 340 次 Responses SDK 读取通过。 [独立客户端与验证记录](evidence/serve-client-citation-history-20261216/README.md) rev790 主备包均未替换，与 Eval 采样准入修复共用下次综合发行。

## 后台评测的输入内存

模型采样时，父运行、当前行和冻结请求现在计入后台队列。单个生成样本独占仍超限时，已创建的运行以 `eval_sample_too_large` 失败。临时压力保留原任务等待。22 项 CPU 合同与最终版 13 条实机 HTTP 通过，包括跨客户隔离、正常评分、Chat 和清理。[准入规则、失败记录与实机回执](evidence/serve-eval-sampling-memory-20261216/README.md)

rev790 主备包均未内置此修复。需这项保护的部署与新版客户端一起进入下次综合发行，其他已验路径仍可使用。R07 冷启动按用户决定继续暂缓。

## Chat 工具回填前的 ID 和名称检查

Python 和 Node 现按原生历史规则检查调用 ID、现代函数名、自定义工具名和旧式函数名。旧版会放行无法回填的调用。新版在工具执行前整批拒绝，错误反馈和恢复也不能绕过检查。每个入口 78 例，20 例通过，58 例被拒绝。Python 和两版 Node SDK 都与原生历史校验一致。 [独立包与原生对照](evidence/serve-chat-tool-identity-20261216/README.md) 保留此前 Responses 的三组修复。rev790 仍保持停止，随包更新留到下一次综合发行。

## MCP 审批与调用结果

Responses 读取器把 MCP 审批决定与回执一一核对。输入含原提案时自动检查服务器、工具和参数原文。通过 `previous_response_id` 续接时，应用可把已核实的原提案单独传给读取器。缺少提案时只能核对可见决定与结果。拒绝执行、工具失败和结果未知分开处理。 六版 SDK 的 240 次正常读取保留，550 次异常被拦截，其中 540 次曾被旧版接受。 [独立包与审批示例](evidence/serve-mcp-approval-correlation-20261216/README.md) 新包包含此前两组工具回填修复。rev790 的随包读取器留到下次综合发行核对。

## Responses 客户端的工具回填

函数与自定义工具的输出项 `id` 和调用 `call_id` 各限 256 个 UTF-8 字节。同一回答内，消息和工具不能共用输出项 ID。读取器会在派发前检查调用方和显式状态，过长的参数事件 ID 会立即中止读取。六版 SDK 模拟传输保留 130 次有效选择，拦下原先漏过的 190 次异常。 rev790 主备包保持原样，使用独立包可同时获得前后两组保护。 [独立包与字段验证](evidence/serve-tool-item-metadata-20261216/README.md)

Python 和 Node 现在会在派发前拒绝混用函数参数和自定义工具输入、超过 256 字节的调用 ID、无效名称和冲突的异步标记。六版 SDK 模拟传输中，130 次合法读取全部保留，290 次异常均被拒绝。首轮证据保留供复核。 [工具回填合同与独立包](evidence/serve-tool-history-handoff-20261216/README.md)

## 阶段 CI 的执行方式

阶段 CI 的公开主机合同改为两个进程并行，Batch 单独一组。仍共享 600 秒上限，按注册表逐项检查，漏跑、跳过、重名和进程失败都会拦截。Thor 已通过 5 项调度检查和 26 项原生合同。rev790 的完整 CI 使用原串行入口，首次超时记录已保留。新入口的完整运行和耗时留到下一次综合发行。 [覆盖检查与耗时依据](evidence/serve-host-contract-groups-20261216/README.md)

## 结构化解码超时的隔离与诊断

离线诊断可以区分语法编译超时与解码单步超时。8 份历史日志中仅首轮回退包轻量档命中单步超时。该包实机注入同类故障后，首个请求返回 503，原模型继续完成新的工具请求和流式回填。三个语法子进程都已回收。原始偶发超时的原因仍待定位。 [诊断与同进程恢复](evidence/serve-structured-timeout-ops-20261216/README.md)

## rev790 登记与交接

rev790 已登记，保持原停止意图。主包 `f1aea36cd491`，独立回退包 `2a55f246e7eb`。三组需求共用一次综合发行。两包都包含新版 Chat 与 Responses 读取器，已存流核对工具内容、消息归属和终态，受委派子代理的回答可返回独立 token 概率。 [设备回执](evidence/serve-responses-group-20261215/issued.json) · [三组部署条件](evidence/serve-responses-group-20261215/registration/conditions.json) · [六向续答](evidence/serve-responses-task-continuity-20261216/README.md)

四个容量组合在同一严格租约完成 28 条 TLS 请求、10 次生成。两份签封服务在隔离回环上另做 8 条请求、4 次生成。另有 12 条 TLS Chat 覆盖六次中断和恢复，实际读取六次。首次资格租约中回退包轻量档曾有一次语法单步超时 503，原配置补验通过，根因尚未确定。

[首轮作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152689976973) 运行 41.7 分钟，主合同在 600 秒处中止，已报告 4,211 项通过。[保留失败记录](evidence/serve-responses-group-20261215/registration/phase-incomplete.json)。原提交与时限均未变。[第二次阶段作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152724307724) 用时 39.6 分钟，4,407 项合同通过。签封业务与 CI 重叠 7.4 分钟。停止态登记用时 46.7 分钟。从合格容量租约开始到登记完成共 141.4 分钟。受监护业务和任务迁移合计有 11.5 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.7 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-responses-group-20261215/registration/registration-intervals.json)

登记时 13 份受保护记录保持一致，新增模型启动为 0。两包核对 219/231 个成功响应声明。12 个媒体生成和来源检测方法仍待真实资源，私有供应商、R07、R08、R09、听感和用户长稳继续开放。

rev788 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-responses-task-continuity-20261216/README.md)

## rev790 登记前的主线与验收记录

以下为各阶段当时的部署、待办与验收结果。查当前发行请回到[设备登记](#当前实际默认)，
查独立读取器请看[客户端说明](SDK_METHOD_COMPATIBILITY.md)。

[三组变更的主备资格](evidence/serve-responses-group-20261215/README.md)已通过。冻结 #664 至 #674，主备各自完成默认和轻量档真实工具回填。两次委派生成均核对了子代理及主回答的独立分数。首轮回退包轻量档曾触发结构化解码单步超时，未放宽 2 秒限制，保留原 503。第二轮同一严格租约内四组通过。下一步并行执行完整阶段 CI、托管业务和六向任务接续，登记前仍使用 rev788。

## 主线的子代理输出

[委派回答的 token 概率](evidence/serve-agent-probabilities-20261215/README.md)通过 L2。Thor 上 30 项原生回归通过。一次模型启动、三次真实委派均返回 37，主回答与子代理保留各自的原始采样分数。15 次查询覆盖 JSON、SSE、字段投影和跨租户隔离。独立客户端无需更新。rev788 缺少子代理分数，要求这项能力的部署须等综合发行。

## rev790 登记前的独立客户端

当时使用[Responses 终态一致性和截断回放](evidence/serve-message-terminal-20261215/README.md)中的独立包。截断前收到的正文、归属、推理摘要和概率片段仍需匹配终态。236 项客户端单测通过。六版 SDK 的 840 次模拟读取中，240 次正常通过，600 次冲突均被拦下。

**原生状态保护**　已在 Thor 完成 34 项针对性测试、22 份存储记录的前后对照和 90 次实际 SDK 本机查询。原生实现会拦截消息状态与资源终态矛盾的写入、读取和续聊，保留已截断子代理与成功主回答的正常组合。rev788 两包未切换，依赖该保护的部署需等综合发行。

该包继承[子代理结束后的主回答和结构化读取](evidence/serve-structured-agent-answer-20261215/README.md)的独立包。Python 和 Node 保留 SDK 原对象，可单独取出经检查的主回答 JSON。子代理不能代答或免除必选工具调用。上一版 228 项单测、TypeScript 严格检查和六版 SDK 的 520 次模拟读取通过。Python 保留原始汇总字段。Node 需要核对普通查询的原值时，请按[示例](../tools/serve_responses/README.md#visible-answers-and-resumable-streams)取原始 JSON。

**多代理部署限制**　最后一个工具名额耗尽时，rev788 两包可能将主回答接到已结束的子代理消息。客户端可拒绝冲突，不能拆回已混写的消息。原生写入修复通过 Thor 上 24 项调度与组合回归、108 次存储视图核对和 72 次本机 SDK HTTP 读取。需要此路径的部署须在综合发行中更新原生程序及随包读取器。设备未切换。

该包继承[交错引用与消息归属](evidence/serve-client-citation-order-20261215/README.md)的独立包。Python 和 Node 支持先引用再补充正文，核对引用出现时的字符位置，并将子代理正文、拒答和中断查询结果绑定到原发言者。L1 共 221 项单测通过。解包后六版 SDK 使用模拟传输核对 120 次正常读取和 150 次冲突拒绝。服务端保护见下节，设备 rev788 尚未随包更新。

该包继承[托管函数与客户端调用](evidence/serve-managed-stream-pairs-20261215/README.md)的联合包，保留原 Chat 功能与已验的 Responses 续读逻辑。Python 的 `response_client_calls` 和 Node 的 `responseClientCalls` 可从已核验的完整结果中选取函数和自定义工具，排除服务已处理的子代理操作、技能读取和自动化管理。同名客户端函数仍可选出。重读前后要按调用 ID 查业务账本。

托管函数版本的 213 项单测与 TypeScript 严格检查通过。六版 SDK 使用模拟传输完成 150 次正常读取、100 次异常拒绝和 50 次解包回放。旧客户端的 150 次正常误拒保留为对照。rev788 设备包未更新。下文旧独立包保留为历史证据及回退参考。

## 主线的 Responses 已存流保护

[Responses 文本、引用与音频回放](evidence/serve-response-replay-content-20261215/README.md)已完成 L2。核对正文、子代理拒答、推理与摘要、概率、引用、压缩和语音，涵盖被游标跳过的内容。Thor 上 86 项回归通过，18 段正常回放的两种视图保持一致，43 份冲突副本全部拦截，另验中文引用的前后边界。六版 SDK 共核验 156 次本机读取。保留夹具连接数和补验摘要打印两次命令失败的记录。设备仍为 rev788。

[内建工具与托管操作回放](evidence/serve-response-replay-builtins-20261215/README.md)完成 L2。先前的读取器会误拒一次性发布的托管函数，同时漏检内建工具的部分中间事件。已按写入端区分两类调用，补齐 MCP、解释器、Shell、文件及网页检索和工具发现的相关核对。Thor 上 74 项通过，18 段历史流回放摘要保持一致，29 份故障副本全部拒绝。六版 SDK 共 90 次回环读取。设备仍为 rev788，原生改动留到综合发行。

[Responses 已存流回放核对](evidence/serve-response-replay-integrity-20261215/README.md)通过 L2。11 个故障用例在旧源码中未被拦住。新源码在下发前检查整份事件，包括游标之前的进度、工具参数、完成项以及最终结果。63 项 Thor 回归通过。六版 SDK 共 96 次本机 HTTP 读取，18 次冲突流均被拒绝，18 次同 ID 的普通查询仍可读取原结果。7 份原始流正常，问题在故障副本上复现。

当前 rev788 主备包尚未包含该项原生保护。依赖回放执行工具的客户需保留应用侧核对和业务账本。发生冲突后停止相关工具派发，不要自动重提。按现有计划在下一次综合发行核验主备实包。

## rev788 后的独立客户端更新

[Chat 与 Responses 联合客户端](evidence/serve-chat-detail-20261215/README.md)可以直接用于应用侧。Chat 两种读取器现在拒绝不合法的用量明细。六份原始 JSON 与 SSE 派生出每端 18 个正常和 38 个异常用例。20 份隔离工具日志中，6 份正常记录可继续，14 份异常都没有暴露可执行工具。持久任务使用完整源码，已从主线 80a1ea9e6 的写入端验证四种状态升级，未重复读取工具。设备的 rev788 主备包仍待合批更新。

读取 Responses 流并据此调用工具的应用请使用[本次独立客户端](evidence/serve-responses-lifecycle-20261215/README.md)。rev788 随包版本在省略续读游标时可接受跳号，在进度损坏后也可能再次查询并返回成功。Python、Node 源码已修复，复用游标会保留验证过的进度。六版 SDK 的 120 次对照保留原结果，510 次异常均拒绝，其中 40 次坏前缀没有再触发 GET。205 项单测通过。设备保持原版本和停止状态，未增加综合发行。

## rev788 历史交付

rev788 已登记，服务按原意图保持停止。主包 61ed0dfe31a5 和独立回退包 5b43be44ca04 都已更新。登记未启动模型，13 份受保护文件和原有恢复预算保持不变。 [发行记录](evidence/serve-guardian-readers-20261215/issued.json) · [前后清单与证据](evidence/serve-guardian-readers-20261215/registration/installed-conditions.json) · [实机验收](evidence/serve-guardian-readers-20261215/README.md) · [交接回读](evidence/serve-guardian-readers-20261215/registration/operator-readback.json)

宿主确认停止后，在途的旧指令不能再把服务改回运行状态。关闭再开启宿主入口也不会恢复旧授权。Guardian 在首次心跳缺失时记录监控降级，健康模型继续运行。部署方如已选择独立受保护的宿主入口，需要按新包重新准备和核验副本。当前未启用宿主启动单元，也未重启宿主。

随包 Python、Node 读取器新增 Responses 推理与引用、MCP 目录、调用回执及审批条件核对，并检查 Assistants 消息正文、拒答和引用。调用方应传入原请求和实际选择的返回字段，保留同一 Run 的完整事件。若部分流后的查询返回 404，保留原响应 ID 和最后已核验的位置，核对租户与权限。不要自动重提可能包含工具的请求。 [两包六版 SDK](evidence/serve-guardian-readers-20261215/registration/readers.json) · [中断和跨租户错误](evidence/serve-response-lookup-errors-20261215/lookup.csv)

[Chat 媒体历史补验](evidence/serve-chat-media-planning-20261215/README.md)修正了早期“112 种正常输入”的表述。原来 112 份符合结构声明的请求中，84 份通过原生规划，28 份内联文本文件按 Chat 的 PDF 限制被拒绝，另有 8 份嵌套字段反例。新增的 56 份真实 PDF 规划均通过，56 次跨租户查询均为 404。复用 720 份 SDK 正文，新增 336 份。音频输入只检查到预处理预算。

登记前的 L2 实机短验中，主备各启动一次，共完成 4 次生成和 8 个隔离回环 HTTP 请求。实际读取项目文档并检查工具回填、流式终态、存储一致、跨租户拒绝和正常停止。同角色的引擎、模型、协议、默认和轻量配置均未改变，复用 4 份容量证据。任务接续的两个同角色方向身份未变，四个跨角色方向核对原许可，仍需显式迁移。

[本次阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49513871528) 4,363 项公共合同通过，用时 40.0 分钟。实机短验 7.4 分钟，与阶段 CI 重叠 7.4 分钟。停止态维护和登记共 51.6 分钟，分三类各归档一条非保护历史，保留原字节和文件身份。版本选择修订号从 322 升到 323。同角色均无需容量迁移，容量修订号保持 194。

按[回执落盘时间](evidence/serve-guardian-readers-20261215/registration/registration-intervals.json)估算，版本归档约 11.3 分钟，发布事务约 21.8 分钟。[5 个独立合并](evidence/serve-guardian-readers-20261215/registration/parallel-source-work.json)分别在阶段 CI 和登记期间完成。

首次复核时误用了新主线的接口清单，旧回执的摘要校验失败。改用原资格提交重放，133 个输入、37 份产物以及宿主策略的 64 个输入和 11 份产物均匹配。新版清单只修改两份长稳复核脚本的摘要。 [冻结输入复核](evidence/serve-guardian-readers-20261215/registration/qualification-replay.json)

截至本次登记，范围内 231 个方法中有 219 个成功状态声明已核对。其余 12 个仍等待真实生成或内容来源资源。R07 整机冷启动继续暂缓，24 小时长稳由用户执行。 [当前队列](DELIVERY_QUEUE_2026-12-12.md)

## rev788 登记前的逐项验证记录

Q03 [长稳停止与清理复核](evidence/serve-soak-stop-audit-20261215/README.md)已补齐服务身份、监护进程、停止持久化和三个活动槽位核对。五份历史短验的 87 条业务保持原结果，21 份冲突副本均被拒绝。原长稳入口和计划不变，实跑仍为 0 小时。

[停止态交接检查](evidence/serve-stopped-handoff-20261215/observed.json)在写入资料前复核版本和容量选择、服务描述、发行文件与活动进程。原机只读核对和 28 项检查通过。运行态的通用登记观察仍可使用。

[六版 SDK 的查询失败矩阵](evidence/serve-response-lookup-errors-20261215/lookup.csv)补入真实的跨租户 404 和中断恢复回放。六版客户端均保留原错误，拒绝错误 ID 和伪成功，未重新派发工具请求。

[主备容量证据复用](DELIVERY_QUEUE_2026-12-12.md#容量证据是否适用)已有只读入口。已在 rev786 和两份候选实物上核对四份记录，另有六组反例及合同检查。服务短验和登记仍独立把关。

[主备候选联合短验](evidence/serve-guardian-readers-20261215/README.md)已通过。主线 `15357e67a` 的宿主停止保护、Guardian 和新读取器共用一次综合发行。两个实际包完成 4 次生成和 8 个受管请求，复用 4 份容量证据。设备仍为 rev786，阶段 CI 及停止态登记完成前保留原有两项部署限制。

[Responses 与 Assistants 独立客户端](evidence/serve-readers-standalone-20261215/README.md)已可交付。主线 `f0bdfb599` 生成的独立归档在六版 SDK 上通过 120 个隔离回放，包含 60 个异常对照。使用者可固定此客户端并继续用 rev786。设备包、宿主入口和回退版本均未替换。

[Assistants 消息正文与引用](evidence/serve-assistant-content-20261215/README.md)已通过源码 L1。两个读取器各拒绝 20 个旧版误收的原始帧变体。六版 SDK 共 590 次本地回放，保留原有正常和未完成消息。新增异常中有 16 次在 Python SDK 内部提前报错，单列记录。rev786 主备仍使用旧客户端，需此保证时先用源码。本次仅更新预演中的两个客户端文件，与 Responses 同组发行。

[rev786 后两组随包差异](evidence/serve-rev786-handoff-20261215/README.md)已做 L1 预检。通用入口现在逐项比对主备文件、分发计划与分组证明，25 项单测通过，64 个异常登记副本均被拒绝。两包各有 9 个分发成员待更新，Guardian 另需构建。当前协议与接口声明未变，六版 SDK 各补核 73 个 MCP 场景。设备继续使用 rev786，两组共用下一次综合发行，R07 继续暂缓。

[宿主命令和自恢复策略版本](evidence/serve-host-policy-handoff-20261215/README.md)完成 Thor 源码 L2。手动启动、直接进入与自动恢复均保留初次准入的策略版本。19 个进程交错场景通过，CPU 服务外层接管保留四个角色 PID。rev786 使用者在切换策略前先阻止新启动并等待在途命令退出，随包更新并入宿主恢复组。

[Responses 推理、摘要与引用](evidence/serve-response-terminal-20261215/README.md)已通过源码 L1。每版 SDK 都保留 37 个正常场景，拒绝旧版误收的 93 个异常副本。Python 和 Node 共 189 项通过。需要核对推理与引用的应用使用源码读取器并传入原请求和查询选择。rev786 未更新，此项和 MCP 共用下一次综合发行的客户端核验。

[宿主停止与在途启动](evidence/serve-host-runtime-admission-20261215/README.md)已通过源码 L2。旧版两次在停止确认后又写入 RUNNING。修复后 11 个过期或被改写的请求均被拒绝，3 个有效对照通过。入口组 49 项，连同[首次心跳与失联](evidence/serve-host-runtime-admission-20261215/README.md#监护进程首次心跳和断联)去重后共 64 项。受管 Guardian 缺少首次心跳时会在 3 秒后报告降级并保持健康业务。rev786 两包和包外受保护入口尚未更新。使用旧包时先阻止新的启动，等在途命令退出，再停止并核对清理。实际宿主重启接管仍待部署窗口。

[MCP 选择与审批规则](evidence/serve-response-mcp-policy-20261215/README.md)已完成源码 L1。保持回包不变，六版 SDK 均保留 14 个正常场景并拒绝 27 个控制条件不匹配的反例。最终版本的 Python 94 项和 Node 89 项通过。目录、回执和审批三项合为一个预构建需求，rev786 不变。

[MCP 调用回执](evidence/serve-response-mcp-result-20261215/README.md)已完成源码 L1。第 29 帧工具结果与终态不同的回包已被拒绝。旧版字符串错误和新版对象错误均可读取。六版 SDK 各通过 15 个正常场景和 25 个反例。目录回放结果保持一致。rev786 的预构建差异与目录校验合为一组。

[Responses 的 MCP 目录与审批](evidence/serve-response-mcp-directory-20261215/README.md)已完成源码 L1。六版 SDK 各保留 10 个正常结果，拒绝此前误收的 23 个异常副本。Python 92 项、Node 87 项通过。需要此校验时使用源码读取器并传入原请求。rev786 主备包沿用旧读取器，随包更新并入下一次综合发行。

[私有 MCP 目录与项目记录](evidence/serve-mcp-private-read-20261215/README.md)已通过 Thor 本机 L2。rev786 原生进程验证了两页工具目录和两个临时租户的只读资源。第二页权限变化、游标循环、URI 错配、串读与断流均被识别。11 项离线合同和 17 个回环 TLS 场景通过。不需要更新设备发行。真实供应商授权和记录分页仍待运营环境。

停止态维护源码在一次版本池读取或一次部署比对内复用已核验的相同历史。四份登记的隔离扫描从 99.725 秒降到 33.884 秒，真实主包比对从 92.814 秒降到 24.568 秒。文件、当前容量和迁移许可仍逐项核对。单次主机观察不能推算完整发行耗时。rev786 主备沿用原管理器，源码改动留待下一次有实际部署需求的综合发行。 [现场对照和边界](evidence/serve-archive-scan-20261215/README.md)

## rev786 交付

rev786 主包与独立回退包已登记，服务按原意图保持停止。四组变更共用一次阶段发行。两包的默认与轻量配置共处理 20 个 TLS 请求，两个受管服务在隔离回环上另处理 8 个 HTTP 请求，合计 12 次生成。另用 12 条 TLS Chat 验证了 6 个中断任务，项目资料各读取一次。 [登记](evidence/serve-reader-provider-release-20261215/issued.json) · [四组证据](evidence/serve-reader-provider-release-20261215/registration/conditions.json) · [交接](evidence/serve-reader-provider-release-20261215/registration/operator-readback.json)

两包都更新了 Chat 和 Responses 读取器、Google、Dropbox 和 Graph 翻页以及宿主入口撤权。工具参数、结构化值和用量校验要传入原请求。已安装在包外的受保护宿主入口需按新包重新准备和核验，登记不会改写该副本。

发行声明覆盖 219/231 个范围内方法。真实媒体生成及来源检测的 12 个方法、私有供应商、R07 维护窗口、整服务物理内存硬上限、R09 重启接管、语音试听与 24 小时长稳继续保留。 [有限队列和验收级别](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)

## rev786 登记前的逐项验证记录

[随包差异对表](DELIVERY_QUEUE_2026-12-12.md#随包差异的核对)通过 15 项 L1 合同，按来源回执核对需求与主备两份证明，保留共享依赖。rev784 的 12 组历史记录已匹配。本轮 4 组只做了登记前核对。

rev784 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-reader-task-continuity-20261215/README.md)

[四组综合发行的双包资格](evidence/serve-reader-provider-release-20261215/README.md)已通过。主备各验证默认及轻量配置，合计 20 个原生 TLS 请求、8 次生成。两个引擎各只重编 23 个服务对象，原生连接器各通过 117 项回环用例。设备仍登记 rev784，保持停止。后续核对受管业务、六向任务迁移、宿主入口和最终管理器的阶段 CI。

[rev784 后的四组发行准备](evidence/serve-rev784-preflight-20261215/README.md)已核对到 ab301e151。每包 203 个分发位置中 7 个待同步，13 个原生协议输入变化，六个方向均未授权。普通部署继续使用 rev784。预构建部署需要这些修复时按一个综合窗口安排。未启动新一轮构建或登记。

[长稳 Chat 回执复核](evidence/serve-rev784-combined-20261215/README.md)已与在线客户端对齐。5 份原短验保持一致。50 个用量平衡但与请求不符的副本从全部误收到全部拒绝。已登记版本的 6 组中断续答回放也通过。用户负责的长稳尚未启动，交接和设备意图不变。

[Graph 续页](evidence/serve-graph-continue-20261215/README.md)在 Thor 上通过 50 项原生合同。Outlook 和 Teams 拒绝重复的请求目标，Outlook 续页当次核对条数，搜索不再返回超出工具范围的偏移量。保留四组原版失败。rev784 仍用旧实现，与 Google、Dropbox 一同等待综合发行。真实供应商账号、记录及权限仍待实测。

[映射控制进程退出后的额度回收](evidence/serve-mps-reclaim-20261215/README.md)已通过 L2。预先登记的观察者在三个进程均回收后只归还一次 32 MiB。25 项 CPU 检查通过，Thor 真实映射补位成功，故障前后同一模型的 JSON 和 SSE 都回答 42。仅用于隔离诊断，rev784 主备、冷启动交接与长稳计划保持原状。整服务物理内存硬上限仍待解决。

[宿主入口撤权](evidence/serve-manual-host-admission-20261215/README.md)已在源码修复。四个旧请求会误用重新授予的权限。Thor 临时安装上 8 项交错测试、11 项对照、一次私有 CPU 租约调度检查和 21 项设备管理合同通过。rev784 主备和已安装的旧入口仍需避免在旧请求完成前重新启用。修复随下次综合发行交付。没有改变设备意图或执行重启。

[双租户只读预检](evidence/serve-private-tenant-reads-20261215/README.md)已在 rev784 原生读取器上通过本机 L2。单账号入口保持不变。可选第二份审核文件在同一地址核对甲、乙、甲三次正文与首尾匿名拒绝。12 项单测、11 个回环 TLS 场景均通过。真实供应商账号、权限和分页仍需运营环境。

[原生连接器翻页](evidence/serve-provider-pages-20261215/README.md)在 Thor 本机 L2 通过 111 项。Drive、Gmail 和 Calendar 能续读最坏转义长度的 8,192 字节标记。Google 和 Dropbox 会拒绝不可用或立即重复的续页标记。保留两项原版失败。rev784 主备均未包含修复，按需要合入下一次综合发行。真实账户权限、分页与记录内容待运营环境。

Chat 源码客户端交出结果前核对显式推理字段、隐藏设置、思考预算和预测用量。Python 与 Node 6.34.0、7.47.0 各通过 9 个原始案例，拒绝 30 份不匹配的副本。工具恢复拒绝 5 份异常日志，4 种旧任务状态经显式迁移后保持不变。rev784 随包读取器仍缺少这项检查。 [报文、日志与任务迁移](evidence/serve-chat-reasoning-controls-20261215/README.md)

[长稳工具](evidence/serve-soak-business-audit-20261215/README.md)已在 Thor 上离线复核 5 份原短验的 87 条业务请求，含 6 对语音往返。重新计算摘要的 12 份错误副本均被拒绝。新版按原始转写检查 token 分项，并用就绪采样、请求顺序和租约核对运行时长。独立副本预检通过，rev784 交接目录未改。用户执行 24 小时长稳后可用[一次只读命令](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)复核全部 7,250 条请求。当前实跑 0 小时。

私有项目资料的[只读预检](evidence/serve-private-record-preflight-20261215/README.md)已在 rev784 原生 HTTPS 读取器上通过本机 L2。10 个场景共 12 次回环 GET，凭据只在确认匿名 401 后发送。预检只报告状态。真实供应商、租户隔离和分页仍待运营环境。

Chat 源码客户端在交出工具调用、结构化答案或恢复待执行工具前核对声明的字段值。Python 与两版 Node SDK 分别拒绝 20 个异常副本，保留 7 个对照及 47 个既有结果。22 份异常日志未交出工具，4 种旧任务状态显式迁移后保持不变。[回放与迁移](evidence/serve-chat-schema-values-20261215/README.md) rev784 主备仍使用旧客户端。

Responses 源码读取器现校验结构化答案的字段值与嵌套约束。六版 SDK 每版通过 8 个正常对照，拒绝 32 个类型错误的副本，120 个工具参数案例与游标不变。[项目查询的 43 帧与恢复记录](evidence/serve-response-schema-values-20261215/README.md) rev784 随包客户端仍需合批更新。

R08 诊断 L2 通过。两个独立启动的可信控制进程按 GPU 租约共用 64 MiB 固定映射额度。三次超额申请在端点启动前拒绝，释放后可补位。同一 rev784 引擎的 JSON 和 SSE 均回答 42。该机制只约束参与诊断的固定导入。外部进程、服务端及驱动分配仍缺少整服务物理内存硬上限。[实机记录](evidence/serve-mps-lease-admission-20261215/README.md)

Responses 源码读取器在提交游标前校验函数参数。六版 SDK 各保留 20 个正常案例、拒绝 100 个异常副本，44 个历史用量案例逐项一致。rev784 的实际调用正确，随包客户端尚缺这项校验。 [项目资料工具与回放](evidence/serve-function-arguments-20261215/README.md)

长稳单元测试可在干净检出中独立运行。此前因缺少临时目录失败的 13 项已修复，所属测试集 27 项通过。验收工具 3 份来源已更新，41 项接口清单变异检查通过。

长稳工具在 Thor 上通过[只读预检和历史复核](evidence/serve-soak-workload-20261215/README.md)。75 条 Chat 和 15 次工具续答与原计划一致，5 个错误计划、150 个异常副本被拒绝。rev784 交接目录保留，原报告通过后可从新源码做[只读复核](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。24 小时实跑仍由用户安排。

Responses 源码读取器在交出工具调用或提交游标前核对词元总数、缓存读写和推理用量。六版 SDK 各保留 20 个正常对照，拒绝 200 个异常副本，35 个历史案例逐项一致。rev784 的原始计数正确，随包读取器仍接受异常副本。 [用量与工具回放](evidence/serve-responses-usage-reader-20261215/README.md)

## rev784 交付

rev784 主包与独立回退包均已登记，意图为停止。12 组随包需求共用一次综合发行。两包四组 TLS 容量业务及两次受监护业务合计 42 个请求、14 次生成。另用 12 条 TLS Chat 验证 6 次任务中断续答，工具结果均只读取一次。 [发行](evidence/serve-runtime-safety-release-20261215/issued.json) · [12 组证据](evidence/serve-runtime-safety-release-20261215/registration/conditions.json) · [交接](evidence/serve-runtime-safety-release-20261215/registration/operator-readback.json)

接口声明覆盖 219/231。其余 12 个方法依赖真实媒体生成或来源服务。私有供应商、R07 维护窗口、全服务物理内存硬上限、R09 宿主接管、语音试听和 24 小时长稳也都保留。 [有限队列及依赖](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)

## rev784 登记前的逐项验证记录

以下记录涉及的 rev782 随包限制以登记时点为准。

rev782 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-runtime-task-continuity-20261215/README.md)

Q02 集中处理 12 组随包需求。主备两包各两档容量通过原生 TLS 工具业务，共 4 次启动、8 次生成、20 个请求。显式升级允许新增 MKV 与旧式工具并行选项，默认串行。自动接管仍要求能力等价。设备保留 rev782 停止态。 [容量与迁移证据](evidence/serve-runtime-safety-release-20261215/README.md)

[核对 rev782 至 #623 的源码和随包变化](evidence/serve-release-coverage-20261215/README.md)时发现旧式工具迁移有 4 个输入未关联到原验收。已补回记录，18 项工具测试和 16 项迁移回归通过。主备的 138 项源码或声明差异已定位。6 个迁移方向仍待综合发行实包核定。

Responses 源码客户端按原请求及 GET 选择器验证概率、候选和流式回放。六版 SDK 各通过 12 个正常案例，原主线和 rev782 都接受的 23 个异常变体已全部拒绝。已登记两包未变，要求此校验的客户可先使用源码读取器。[概率回包与游标](evidence/serve-responses-probability-reader-20261215/README.md)

[七项待办、影响和工期](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)已置顶。12 组预构建条件共用一次后续发行。rev782 主包长稳入口只读检查通过，零模型操作。R07 继续暂缓，原交接计划摘要一致。

同一 GPU 租约下的受控导入工具已修复派生进程重复准入。两个控制进程共享 64 MiB，三次超额申请均在启动前拒绝，回收后可补位。两次启动中首次检查权限失败，补验 JSON 和 SSE 均答 42。整服务物理上限仍待解决，rev782 未变，R07 继续暂缓。[范围及原始记录](evidence/serve-mps-shared-admission-20261215/README.md)

Responses 客户端在托管工具完成后检查结构化答案，保留等待审批和客户端回填。六版 SDK 各保留 12 项正常读取、拒绝 11 个缺答变体，游标仍可续读。rev782 仍使用旧版，依赖这项校验的客户先使用源码读取器。[回放与主备输入](evidence/serve-responses-hosted-answer-20261215/README.md)

对象写入已在入队前为大回执申请空间，外置字段在发布前准备返回内容。79 项原生用例、13 组对照、丢失回执与三个读取反例通过。Thor 上 40,183 字节追加触发存储层拒绝，原记录保持不变，恢复后重发只增加一项。rev782 保持原样。[10 条 TLS 和资源核对](evidence/serve-object-write-budget-20261215/README.md)

对象存储的非写入回包已在接收、解析和复制前检查共享余量。79 项原生用例、13 组对照、3 个故障反例和 Thor 双租户 8 条 TLS 请求通过。低余量只拒绝大读取，原工作进程保持就绪。rev782 未替换，整服务物理硬上限仍开放。[业务与故障记录](evidence/serve-object-reply-budget-20261215/README.md)

应用记录恢复大字段前已检查共享余量。41 项原生用例、8 组对照和一次 Thor 启动的 8 条 TLS 请求通过。低余量时大记录返回 503，小记录和独立 Chat 正常。余量恢复后原文逐字节相同。rev782 未变，整服务物理硬上限仍待解决。[范围和实测](evidence/serve-payload-read-budget-20261215/README.md)

已核对主备分发计划，两端各仅两份读取器变动。Responses 源码读取器现按原请求校验客户端补丁和本地命令。六版 SDK 各保留 15 个正常回放，拒绝 48 个异常变体。rev782 随包读取器在同组回放中接受全部 48 个异常变体，依赖此校验的客户请先使用源码读取器。应用仍负责执行授权和幂等。[回放与游标](evidence/serve-responses-action-reader-20261215/README.md)

Responses WebSocket 已为每次大历史解析检查共享余量。30 项原生检查通过。Thor 上低余量拒绝 700 字节工具回填，恢复后同通道原样重发答出登记版本 782，独立通道答出 42。只读工具调用一次，rev782 未变。整服务物理内存硬上限仍待解决。[探针、WSS 和清理](evidence/serve-socket-history-budget-20261215/README.md)

已核对主备分发清单，仅三份 Responses 客户端输入变动。Responses 源码客户端会用原请求的 `text.format` 检查完整对象、重复键及根字段。六版 SDK 各保留 23 项正常读取、拒绝 28 项异常回包，损坏终态可按原游标重读。rev782 两包仍使用旧读取器。服务端负责完整 Schema 值检查。[原始流、派生反例与范围](evidence/serve-responses-structured-reader-20261215/README.md)

MKV 和 WebM 多视频轨已通过源码 L2。七个原先被拒绝的样本现能选中启用的默认轨，时长与画面都来自该轨。24 项原生检查、一次 Thor 启动中的 12 条 TLS 请求和六版 SDK 离线回放通过。两次真实回答分别为红到蓝和蓝到红。rev782 未替换，依赖该能力的预构建部署随 MKV 组发行。[轨道对照与清理](evidence/serve-matroska-selection-20261215/README.md)

已复核结构化终态改动的双角色清单。相对上次计划，每个角色只更新两份客户端输入。后续需要随包能力时再执行综合发行。[清单差异](evidence/serve-chat-structured-receipt-20261215/plan.json)

源码 Chat 客户端和恢复读取器现在会检查结构化最终答案。Python 和两版 Node SDK 各验证 47 例，七份异常日志均未交出待执行工具。完整 Schema 约束仍由原生服务验证，rev782 随包客户端保留旧行为。[回包、候选和旧任务](evidence/serve-chat-structured-receipt-20261215/README.md)

后台 Responses 接管前现在核对共享内存，取消、执行结束或交接失败后归还。Thor 57 项定向检查通过。低余量下后台请求收到 503，另一客户在线回答正常，恢复后原请求成功。rev782 仍用原队列上限，本次没有更新登记包。[原生和 TLS 对照](evidence/serve-response-job-memory-20261215/README.md)

并发导入工具的验证也已列入综合发行的共享复核。12 个部署条件未增加。R08 受控导入工具已支持并发预留。Thor 上两组 CUDA 映射同时存活时，超额申请在创建进程前被拒。回收一组后补位成功，另一组数据保持，原模型的 JSON 和 SSE 均答出 42。首轮引导时序失败保留。限制只覆盖固定来源的映射，整服务物理上限仍待解决，rev782 未变。[实机记录](evidence/serve-mps-import-admission-20261215/README.md)

Responses WebSocket 与 Live 委托执行已把大请求解析计入共享余量。修复了工具回填失败后清单仍占用 1,217 字节的问题。34 项原生检查通过，Thor 上同一 TLS 连接经历一次 503 后仍可回填真实版本 782，重发原请求答出 42。登记程序未变，物理内存总上限仍开放。[对照、首次失败和实机](evidence/serve-responses-parse-memory-20261215/README.md)

Batch 读取大行、恢复原始输入和原生接口再次解析都已纳入共享内存检查。46 项原生检查通过，受限时返回 503，原待执行行恢复可读。一次 Thor 启动中，Batch 与另一客户的在线 Chat 均答出 42，独立结算并归还预留。rev782 未替换，整服务物理内存上限仍待解决。[原始对照、实机与回收](evidence/serve-batch-memory-20261215/README.md)

发行复核已能按部署条件分开检查文件内容、执行权限、同组与组外记录。#606 快照的 103 个变化输入中，82 个仅有其他依赖发生变化的记录，需要核对受影响行为。共享记录随冻结提交读取。14 项 L1 通过，未触发综合发行。rev782 继续保持停止，R07 冷启动按用户决定暂缓。[复核命令与统计](evidence/serve-release-impact-20261215/README.md)

Chat 源码客户端和工具恢复现在逐个核对概率开关、正文与拒答通道和备选数量。Python 与两版 Node 各接受 8 份真实回包，拒绝 42 份异常变体。六份异常日志没有给出待执行工具。四种旧任务显式升级后均保持状态。rev782 两包仍可能接受不符回包。[对照和约束](evidence/serve-chat-logprobs-binding-20261215/README.md)

大请求的 JSON 解析现在与其他任务共享内存预留。约 250 KiB 的嵌入输入实测可产生至少 12 MiB 的解析树。57 项原生测试和 Thor 双客户 TLS 短验通过。压力下大请求在解析前收到 503，小请求继续生成，恢复后定长与分块都成功。rev782 未替换，整服务物理上限仍待解决。[旧版对照与实机](evidence/serve-json-admission-20261215/README.md)

引擎接收应用正文时已按定长准备缓冲，分块扩容先核对新旧缓冲同时存在时的余量。Thor 复现了原来 3 MiB 预留对应 4 MiB 缓冲的缺口。修复后，受限上传收到 503，另一客户继续对话，恢复后两种传输都可用。首轮测试脚本错误与清理记录保留。当前 rev782 未更新。[容量对照与 TLS 短验](evidence/serve-body-growth-20261215/README.md)

Chat 源码客户端和工具恢复读取器现在按请求核对语音、转写和候选身份。Python 与两版 Node 各通过 6 份原始回包，拒绝 27 份异常回包。五份异常日志均未返回待执行工具。旧任务显式升级后四种状态保持，未重放工具。rev782 两份随包客户端仍有旧行为。[客户端对照](evidence/serve-chat-audio-binding-20261215/README.md)

原生网关分段转发大请求，结束前复核身份和完整性。Thor 同一份 16 MiB TLS 请求暂停时，网关常驻内存增量从约 16.25 MiB 降到 76 KiB。真实模型一次启动，三次成功、一次受控拒绝，另一次半途断开后预留全部释放。rev782 仍为原登记版本。该测量只覆盖入口进程。[分段转发与实机验收](evidence/serve-ingress-relay-20261215/README.md)

Responses 现在能把取消令牌缺失或无效指向 `cancel_token`。与 Chat、Completions 共用字段判断，显式取消要求保持不变。旧版错误已复现，Thor 七项受影响合同通过。当前 rev782 未更换。[字段对照和业务边界](evidence/serve-credential-param-20261214/README.md)

引擎的大请求体现在和可选模型、会话、工作进程共用内存准入。Thor 收紧临时组余量时，65,537 字节请求返回 503，另一客户的 65,536 字节请求仍答出 42。恢复后原请求答出 42，中断上传也归还了额度。保留 rev782，整服务物理内存硬上限仍待验证。[准入与回收](evidence/serve-body-headroom-20261214/README.md)

Chat 源码客户端已按原生上限接受最长 3 小时的请求预算，默认等待时间不变。Python 和两版 Node 各通过 12 个合法与 20 个非法回放。五份非法工具日志不再暴露待执行调用，四种任务显式升级后状态保持不变。rev782 两包未改。[边界与验证](evidence/serve-chat-deadline-20261214/README.md)

TLS 网关同样通过了描述符耗尽和恢复测试。原流收到唯一结束标志，排队连接在恢复后由同一进程接入，错误密钥被拒。使用独立 CPU 后端，未重复加载模型。两项改动共用一个综合发行窗口。[原生 TLS 对照](evidence/serve-ingress-pressure-20261214/README.md)

原生接入循环现能在临时任务和文件描述符耗尽后恢复。Thor 实测新业务与运维连接各拒绝一次，已有运维连接保持就绪，恢复名额后同一模型完成 JSON 和 SSE。已登记 rev782 仍可能在这些情况下停服。要求该保护的部署需更新两包，统一物理内存硬边界仍未闭合。[故障与恢复记录](evidence/serve-http-pressure-20261214/README.md)

Chat 客户端和中断恢复已对齐原生的凭据要求。Python 与两版 Node SDK 均在发送前拦截 52 组错误输入。6 份非法工具日志不再暴露待执行调用，4 种旧任务显式升级后状态不变。rev782 两包仍需随客户端组更新。[回放和升级](evidence/serve-chat-request-credentials-20261214/README.md)

可选任务准入现同时考虑逐级内存回收阈值和硬上限。Thor 实机只收紧临时组的 memory.high，严格 JSON 和向量请求各返回 503，普通 Chat 仍回答 42。恢复后两项均成功，未更换模型。设备保留 rev782，整服务物理内存硬上限仍待解决。[五个 TLS 回包和内核计数](evidence/serve-optional-high-20261214/README.md)

已修复资源组任务数满额时过早停掉轻量模型的风险。Thor 实测 16/16 时拒绝计数仍可为零。新版控制器等到有空位并重新满足 120 秒恢复条件才请求切换。停模在测试边界截获，未改动 rev782。需要这项保护的部署等下一次综合发行。[原始采样与控制器回放](evidence/serve-task-headroom-20261214/README.md)

修复隔离进程放宽部署方软限制、尝试提高硬限制的问题。Thor 旧版允许已映射 96 MiB 的进程越过 64 MiB 软限制，新版在读取请求前拒绝。已核对 12 个实际工作入口的内核限额，26 项语法与 PDF 回归通过。未加载模型或更换 rev782。[实机边界与对照](evidence/serve-worker-inheritance-20261214/README.md)

结构化输出、文件解析和模型文件读取等 12 类隔离进程已接入共享内存准入。Thor 低余量时结构化输出返回 503，普通 Chat 继续回答。恢复后严格 JSON、向量及两页 PDF 通过，已确认语法进程回收和额度归还。保留首次过早读数失败。已登记的 rev782 未更新。[隔离进程与业务验证](evidence/serve-isolated-worker-memory-20261214/README.md)

实时通话与可选模型现共用内存准入额度。Thor 对照中，新版在余量不足时拒绝加载向量权重和新建通话，原 WebRTC 连接、SIP 监听和 Chat 保持正常。恢复额度后两项重试均通过。rev782 两包未更新，整服务物理内存硬上限仍待解决。[实机记录与交付条件](evidence/serve-live-worker-memory-20261214/README.md)

已修复媒体进程延迟退出后在空闲或较后槽位滞留的问题。Thor 两组加密 SIP 音频回环、五次连续 WebRTC 协商和挂断、随后一条 TLS Chat 均通过。已发布的 rev782 保持不变。[故障、实机和交付边界](evidence/serve-media-retirement-20261214/README.md)

增量链接已能在申请 GPU 前核对主入口及接入层独立对象。旧缓存 6 件中有 3 件与父版本不同，替换后重链接的两个程序均与已验版本逐字节一致。35 项针对性合同通过，rev782 保持不变。[用法与复核](evidence/serve-native-relink-20261214/README.md)

已同步 SIP 恢复计数的独立与打包声明，更新输入语义清单 8 份源码摘要。对照 rev782 两包，各有 3 份 schema 待下次综合发行同步。[实际声明](evidence/serve-sip-recovery-20261214/declarations.json)

入站 SIP 中继现在由读取线程报告就绪，失效后按原配置和客户授权限次重建。Thor 实测线程资源恢复后两条中继均可接管，另一次测试中模型和 TLS 入口保持原 PID，两个来电和两条 Chat 通过。首轮增量构建错误与修复记录已保留。rev782 沿用旧版，依赖此保护的部署须升级服务包。[实测与边界](evidence/serve-sip-recovery-20261214/README.md)

已固定 12 组交付条件对应的分发输入。选择交付新版媒体程序时，两份包都需核对程序字节、引擎和验收决定。rev782 两包匹配旧版，均无法通过新版要求。32 项发行预检通过。未安排新的设备发行。[预演和使用方法](evidence/serve-live-distribution-20261214/README.md)

实时媒体子进程现限制虚拟地址空间。SIP 信令为 256 MiB，WebRTC 与 SIP 音频各 512 MiB，更严的部署限制保留。独立启动的线程创建失败已修复。Thor 回环验证覆盖 42 个进程、三次外呼入口握手和六项内核检查。rev782 未更新，整服务物理上限仍待解决。[通话与地址空间](evidence/serve-live-address-space-20261214/README.md)

Responses 源码读取器已将检索、MCP、程序及托管执行合并核算，并核对收到的参数、代码和命令。六版 SDK 的 636 次离线回放一致，18 份真实回包全部保留，拒绝 76 组构造异常。rev782 主备包须配合源码读取器才能获得本项保护。[混合工具与断流复核](evidence/serve-hosted-call-budget-20261214/README.md)

已修复内存采样期间加载结束、预留总数回到原值时的两类误放行。41 项合同、6 项内核对照和权重加载中的三次实时连接通过。首轮脚本计数错误保留，rev782 未更换。整服务物理上限仍待解决。[对照和补验](evidence/serve-memory-observation-20261214/README.md)

已隔离 CPU 辅助进程的默认 CUDA 设备发现。Thor 上 12 个隔离域的执行入口和 3 个信令、媒体子进程均从可见一块设备变为无设备，父进程仍可用。30 项合同与严格 JSON 实测通过。该措施只能防止误用，整服务硬上限仍待解决。[设备可见性实测](evidence/serve-worker-visibility-20261214/README.md)

文件读取等待、元数据解析和权重传输期间已复查在线连接预留。54 项合同和 6 项真实资源组检查通过。Thor 上转写因读取余量下降返回 503 后，Chat 和原连接持续可用。恢复限额后同一进程完整转写中文，模型未重启。[读取压力与转写恢复](evidence/serve-asset-transfer-20261214/README.md)

实时连接与辅助模型的内存申请已合并核算。277 项合同通过。Thor 上在同一内存上限下交换申请次序，超额一方得到 503，Chat 与已有连接继续工作，释放后均可重试成功。rev782 未更新，跨进程物理总量仍待解决。[双向实机验证](evidence/serve-auxiliary-reservations-20261214/README.md)

只读任务迁移可在构建新包前准备。rev780 到 rev782 的六条已有记录用两种方式回放一致。实时准入改动后的六条候选方向仍待实包验收，旧许可与设备状态未变。[预演与真实依赖](evidence/serve-transition-preparation-20261214/README.md)

实时连接已按合计预留检查整机与可见资源组余量。Thor 上两把 Key 验证了拒绝第二笔超额申请、释放后接手、Chat 保持可用及恢复后的双连接，195 项合同通过。rev782 保持原样，计入 11 组冻结基准后的第 1 项增量。整服务物理上限仍待解决。[实机与首轮失败](evidence/serve-realtime-headroom-20261214/README.md)

已冻结 rev782 后 11 组预构建需求的比对基准。两包各有 19 个分发位置、2 份声明和 13 项原生输入会改变。已核验原始回执与对应源码，实包组合仍待下次综合发行。R07 冷启动按用户要求继续暂缓。[输入与复用边界](evidence/serve-recovery-distribution-20261214/README.md)

Assistants 的源码客户端已核对流中的执行步骤与待调用函数。回填时可传入原请求 ID 及输出逐项核对。六版 SDK 共 370 次本机回放通过。rev782 两包需配合源码读取器使用这些校验。[Assistants 工具流对照](evidence/serve-assistant-stream-binding-20261214/README.md)

已修复有升档意图时只等主档的停服路径。Thor 在只够轻量档的实际内存窗口内先后启动两代模型，三条 Chat 均正确，重启后原意图和切换历史未变。源码已通过，rev782 两包仍需等主档余量。[升档中断实机记录](evidence/serve-pending-promotion-20261214/README.md)

Responses 源码读取器可在交付工具或正文前核对指定模型、上一响应和会话。70 组对照拒绝 52 组错配，另有九份真实程序工具记录全部保留，六版 SDK 一致。rev782 主备包仍须使用源码读取器进行这项核对。[模型与历史身份](evidence/serve-response-context-20261214/README.md)

R05、R08 的自适应升档现关注独立资源组的任务创建失败。真实 `pids.max` 拒绝后，原主线只等待一次新读数，新控制器等待完整恢复区间并沿用原切换预算。未实际停模。历史兼容测试已可离线取固定夹具。rev782 两包未更换，随现有资源压力项合批。[内核记录与四组时点](evidence/serve-pid-pressure-20261214/README.md)

源码 Chat 客户端现按原生合同将 `stream: null` 读作普通 JSON，拒绝非流式请求上的非空流选项。修复桥接端误报缺少用量与工具日志误列待执行项。24 组回放在 Python 与两版 Node 上一致，四种任务状态显式升级通过。rev782 旧包请传明确布尔值，普通请求不附加选项。[请求与回包对照](evidence/serve-chat-stream-projection-20261214/README.md)

R08 已验证隔离导入进程退出时核心服务可继续工作。驱动拒绝后多计的 128 MiB 随进程记录消失，提前按已知大小拦下时无增量。原模型两次算出 42，Python、Node 显式取消均从原流确认终态。整服务物理内存上限仍待解决。rev782 登记未改。[实机记录](evidence/serve-mps-client-lifetime-20261214/README.md)

Python 和 Node 源码客户端现可显式取消 Chat 请求，只接受原生 202 与严格受理回执。rev782 两包 Python 各误收 10 组异常，Node 未提供这个方法。新版三种读取组合在 16 组回放中判定一致，四种项目任务状态显式升级通过。202 仍只表示受理。随包更改并入现有客户端发行项。[原件与对照](evidence/serve-client-cancel-20261214/README.md)

R08 发现外部 CUDA 存储导入的计量反例。私有 MPS 的 256 MiB 客户端连续三次导入 128 MiB 均遭拒绝，自报余量未减，NVML 计量却增加 384 MiB。客户端退出后两档差异消失。rev782 主备程序未直接链接该入口，既有两次文本跟踪也未观察到调用。整服务物理硬上限仍待解决。两次独占租约已释放，13 份登记与恢复文件不变。[驱动、读数与对照](evidence/serve-mps-import-20261214/README.md)

R05、R08 已补齐升档意图落盘后、请求停掉轻量模型前的复核。复用真实组内 OOM 记录时，rev782 两包都在收到回执时立即请求停模，源码等到恢复条件重新满足，沿用同一笔切换预算。Thor 控制器与临时日志 L2 及 34 项检查通过，未实际停模。随包保护与上一项升档修复合批。[三组日志与对照](evidence/serve-promotion-handoff-20261214/README.md)

Python 的 `ChatClient.preflight` 现在按发送前记录的模型名、字段是否存在和用户录音段数检查回包。复用请求对象时，rev782 两份随包客户端及原主线各误收 8 组、误拒 10 组。新版 31 组判定符合原请求。四种持久任务状态可按原流程显式升级，已知工具结果没有重复读取。可直接采用源码，随包需求并入已有客户端发行条件。[原件与升级记录](evidence/serve-preflight-binding-20261214/README.md)

R05、R08 的轻量档升档条件已修复。资源组内存达到上限或出现 OOM 后，主机内存和资源组各自需要连续、足时的恢复证据。临时 64 MiB 资源组的 65 条真实读数中，rev782 主备控制器都在第 31 号样本提议升档，源码等到第 63 号。29 项针对性检查通过，未实际切换模型。依赖这种保护的预构建部署需合批更新，整服务物理内存硬上限仍待解决。[内核记录与回放](evidence/serve-pressure-recovery-20261214/README.md)

原生视频输入已在源码中声明 MKV。纯音频 Matroska 和未知 EBML 类型现于派发前返回 400，rev782 两包对此仍会启动视频进程并等到 408。九个有效样本的帧和时间轴保持一致。L2 已验证 26 项 C++ 合同、两项迁移测试、一次模型启动下的 12 个 TLS 请求及六版 SDK 离线回放。需要该行为的预构建部署纳入同一次综合发行。当前登记仍为 rev782 停止态，R07 真实冷启动按用户决定暂缓。[输入与实机证据](evidence/serve-matroska-input-20261214/README.md)

Responses 源码读取器已补上程序代码、指纹、执行结果与流式终态的比对，识别已结束或重复的父调用。保留 `tool_choice: "none"` 下合法的上轮回填。九份原件和 57 个中断位置通过，六版 SDK 对 78 组判定一致。需要随包使用时与工具发现一起升级。[程序调用与查询记录](evidence/serve-response-program-binding-20261214/README.md)

Responses 的 Python 和 Node 源码读取器现按原请求核对工具发现、按序加载和后续调用。实机留存的 9 份业务记录均可读取，63 个断流位置可恢复。三条读取路径与六版 SDK 对 76 组样本判定一致。rev782 两份随包读取器均缺此检查，现可将含 `input` 的原请求交给[源码读取器](evidence/serve-response-tool-discovery-20261214/README.md)。未启动模型或变更设备。

独立冷启动许可进程现会在设备观察前和扣减额度前核实共享租约的恢复状态。验收入口读取恢复标记失败时中止并保留上任持有者记录。外层验收的原用户检查已用 rev782 主包通过，6 个生产模块均来自封包。Thor 上通过 101 项针对性检查，未启动模型。rev782 两包仍须先确认恢复完成。[原失败与适用范围](evidence/serve-cold-lease-checks-20261214/README.md)

已补齐共享 GPU 租约的启动保护。存在未完成配置恢复标记时，源码入口暂停新启动、探测和重新加载，健康核心继续服务，仍能停止和撤销设备域。Thor L2 已核对 8 组准入和 120 项主机检查。rev782 两包均待合批升级，现有部署应先由原恢复流程持锁完成核实。未做实际 GPU 冷启动或整机重启。[证据与边界](evidence/serve-lease-recovery-marker-20261214/README.md)。

Responses 源码读取器现在按原请求核对整份完成结果中的直接工具调用次数，拒绝与成功状态冲突的错误或未完成详情。三条读取路径和六版 SDK 在 63 组回放中一致。rev782 两份随包客户端仍有缺口，使用[新版源码和原请求](evidence/serve-responses-call-limits-20261214/README.md)即可对接现有服务。仅限随包客户端的需求进入下次综合发行。

Chat 输入、采样、工具等 8 个验收驱动可共用一次 CPU 探针构建。Thor 在没有预配路径和 ensurepip 时，55 项选中检查只编译一次、准备一次 Schema 环境，另有 20 项 SDK 读取检查通过。仅影响开发验证。[共享请求探针](evidence/serve-shared-contract-probe-20261214/README.md)

旧函数业务套件可在干净检出中临时构建生产请求探针。独立构建与 Thor 已验候选的 59 条判定逐字节一致。[构建对照](evidence/serve-legacy-parallel-20261214/README.md#合并检查)

旧式函数声明显式开启并行现已通过源码 L2。JSON 和 SSE 均按 ID 关联两个同名调用，读取两份项目文档并正确回填。指定函数仍只允许一次。省略或关闭并行时保留旧回包。rev782 继续使用现代声明或迁移助手，原样接收旧声明随下次综合发行。[并行函数与真实回填](evidence/serve-legacy-parallel-20261214/README.md)

Chat 客户端、SDK 桥接与工具日志的改动现自动覆盖跨目录回执和项目资料查询测试。修复 4 处旧夹具失败，未声明工具的响应另列为拒绝反例。L1 只运行受影响的套件，不改变设备程序。[客户端跨目录回归](evidence/serve-client-receipt-binding-20261214/README.md)

旧式函数历史中未使用的 `tool_calls: []` 现在和省略时一致，非空混用继续拒绝。rev782 直接接收仍有差异，Python 和 Node 源码客户端可在构造历史时处理。158 组对照、三份真实请求的归一化复核及四种持久状态升级通过。未变更设备登记。[助手历史输入对照](evidence/serve-chat-nested-history-20261214/README.md)

Python 在线和日志恢复按相同规则核对候选数。多候选回包须明确保存选择，恢复器不会自动派发第一项。三份历史实机回包的六条选择路径与四种持久状态升级均已核验。rev782 未更新，继续使用新版源码客户端。[多候选恢复记录](evidence/serve-chat-choice-recovery-20261214/README.md)

Chat 的 Python、Node 源码客户端现在逐候选核对原请求允许的工具和数量。复用五份真实回包，每个读取器的 12 组有效配对均保留，18 组越界计划和 4 组缺少必选调用的回包均拒绝。四种持久状态显式升级通过。rev782 两份包内的旧客户端仍有此缺口，执行工具请用新版源码客户端。[工具选择与历史记录复核](evidence/serve-chat-selection-20261214/README.md)

Python 和 Node 可以显式将旧函数声明转换为现代请求，保留历史和严格参数。六版 SDK 回放通过。持久项目查询的单调用限制已修复，旧版可能对一次回包执行两次读取。现有任务需显式升级，六个旧现场均未追加读取。rev782 仍保持停止态。[旧函数迁移和任务恢复](evidence/serve-legacy-migration-20261214/README.md)

源码支持旧式 `functions[].strict`，保留单个 `function_call` 的 JSON 和 SSE 回包。Thor 回填模型总览后回答 2560，随后沿用旧历史并显式切换到现代并行工具，读回两份文档。rev782 主回退两包仍需用现代严格声明。L2 通过，未替换设备。[严格旧函数与实机回填](evidence/serve-legacy-strict-20261214/README.md)

工具声明、单次回填、并行回填和旧版函数历史中的 104 个顶层空值对照已通过。旧版并行开关和严格声明的差异均已在后续源码补齐。保留旧消息、下一轮使用现代工具声明的六组计划已验证。[工具字段与迁移矩阵](evidence/serve-chat-tool-presence-20261214/README.md)

Node 源码客户端在返回工具计划前核对 HTTP 200、媒体类型和错误字段，Python 源码客户端按发送时的模型名、请求 ID 和候选数核对回包。两份 rev782 随包客户端仍有旧行为。 已有持久项目任务可显式升级源码，协议授权不变。[回放与任务升级](evidence/serve-chat-http-contract-20261214/README.md)

原生宿主自动接管已修复两处状态判断。策略写锁冲突不会再误报已有接管者。准备期间停止、外层禁用、重授权或出现新持有者时，旧调用退出。Thor 上 CPU 实机通过，rev782 和现有宿主副本未更新，整机重启待验。[宿主接管实机对照](evidence/serve-host-policy-probe-20261214/README.md)

独立设备域在创建或撤销中断后，可以用新版管理源码重试撤销。rev782 两份管理器在缺少其中一个目录时都会遗留现场。四次原路径恢复均已通过，正常运行的服务和授权预算保持原状。全机 GPU 冷启动仍待维护窗口。[实机中断与恢复](evidence/serve-cold-path-20261214/README.md)

rev782 的 Node 客户端会接受 ID、类型或载荷为 `null` 的后续工具分片。新版 Node 源码客户端已与 Python 对齐，拒绝整个异常批次。两份已登记包保持原样。[单工具与并行工具回放](evidence/serve-chat-stream-identity-20261214/README.md)

助手历史的两个推理字段中仅一个有文本时，源码版 Chat、审核和 Evals 现能读到相同内容。Python 与 Node 源码客户端会在下一轮的请求副本里去掉与字符串配对的空字段。如果助手历史同时含有 `reasoning` 和 `reasoning_content`，且其中一个为 `null`，rev782 两份包的审核或 Evals 可能漏掉另一个字段的文本。使用新版源码客户端，或只发送有值的字段。允许不受控调用方直接提交这类历史且依赖审核的部署，需要先升级服务端或在入口验证字段。 [验证记录](evidence/serve-history-alias-projection-20261214/README.md)

rev782 主包与独立回退包均已登记。七组预构建需求已逐项核对。两份包各验证两种容量配置，加上两次受管业务，共完成 40 个原生 TLS 请求、14 次生成。停止态登记启动模型 0 次，13 份客户与恢复状态保持不变。原生预检可核对媒体输入、协议与模型名称。Chat 和 Batch 可在已转写的录音上设置缓存断点。Chat 支持历史语音引用、空工具字段与可空响应格式。Python 和 Node 客户端可以核对审核、语音、工具与流式文字。使用 Responses 时，只有在同一授权历史中能唯一匹配待回填函数，才可省略调用 ID 或传空值。未提供封装总时长的 WebM 需要可靠的末帧时间区间。 [设备回执](evidence/serve-inference-contract-release-20261214/issued.json) · [分组证据](evidence/serve-inference-contract-release-20261214/registration/conditions.json) · [长稳入口](evidence/serve-inference-contract-release-20261214/registration/operator-readback.json)

私有供应商、R07 的 NVML 不可用冷启动、R08 整个服务的物理内存硬上限、R09 宿主重启、缺少后端的 12 个方法、语音试听及用户执行的 24 小时长稳继续跟踪。

只读项目任务现可在主包和回退包的协议之间显式迁移。两份 rev780 的老任务也都可升级到任一新角色。新补的五个方向已做 L2，工具结果保存后中断再续答，每个任务只读了一次真实资料。新增只读预检同时报告六个方向，实际任务仍须逐项审核计划。 [五次中断及续答](evidence/serve-task-pair-continuity-20261214/README.md)

## rev782 登记前的逐项验证记录

以下版本限制对应当时的 rev780。rev782 的分发结论以上方登记材料为准。

Responses 源码客户端在传入含 `stream: true` 的原请求时，已能拒绝流中显示文字与完成消息冲突的回答。六版 SDK 均保留 6 组合法结果、拒绝 24 组反例。两份实机原件共 72 个中断位置均可恢复。rev780 可配合新版源码客户端。[工具回填后的标题、语音文字与断点](evidence/serve-response-text-replay-20261214/README.md)

Responses 的 Python 和 Node 源码读取器现按原请求核对直接工具选择、静态声明与程序归属。三条路径和六版 SDK 都保留 21 个合法样本、拒绝 29 个反例。动态工具仍需应用确认有效目录和权限。rev780 可配合新版源码客户端。[原请求与回包的对照](evidence/serve-response-tool-policy-20261214/README.md)

Responses 源码现可为缺省或空值的函数结果 ID 匹配唯一待回填调用。歧义、重复及跨客户访问均被拒绝，调用时的输出约束继续生效。原生 L2 一次启动完成 19 个 TLS 请求，JSON 和 SSE 均准确引用项目文档。随后只修正报错下标，在创建和计数入口做了定向验证。rev780 两包继续显式回传原 ID。主名只读任务已登记三条直达新源码的升级路径。[实机、六版 SDK 和恢复](evidence/serve-response-result-binding-20261214/README.md)

向 Responses 源码读取器传入原请求的非空 `tools` 后，函数和自定义工具的身份、参数及程序归属会在返回完成终态前核对。三条读取路径均拒绝 32 个异常样本，六版 SDK 和 128 个断流位置验证通过。调用方仍负责参数授权和去重。rev780 两包的旧读取器保留综合发行需求。[九份工具记录与断流恢复](evidence/serve-response-call-identity-20261214/README.md)

Responses 语音源码读取器现校验终态录音、分片、转录和最终助手消息。六版 SDK 均通过录音回放，三条读取路径各保留 12 个合法样本、拒绝 24 个反例，取消与预算终止可正常读取。rev780 仅用随包读取器时仍缺少这些检查。[录音、异常样本与 24 个中断位置](evidence/serve-response-audio-reader-20261214/README.md)

Responses 的 Python 和 Node 源码读取器现可按创建请求验证审核回执。流末、JSON 和历史查询均在交付结果前核对，失败保留可重读的游标。六版 SDK 读回了九份原生 HTTP 原件，三条读取路径各拒绝全部 27 个反例。应用须传入原请求并等待读取器返回后再执行工具。rev780 两包仍随附旧读取器，普通部署可单独更新源码客户端。[原件、异常样本与断流续读](evidence/serve-response-review-20261214/README.md)

q4t Python 和 Node 客户端在返回结果或交付工具前，现按请求核对审核报告、分类用量及拦截结果。9 份原始响应与派生测试合计 51 组，旧版三条路径各误收 32 个反例，修复后全部符合预期。工具日志与 #537 任务恢复通过。rev780 可搭配新版源码客户端。[原始回包、反例与旧任务](evidence/serve-review-terminal-20261214/README.md)

rev780 主包和名称发现候选上的主名只读项目任务，均已验证直接升级到 WebM 源码协议。两份任务在真实读取结果保存后中断，续答都准确引用了模型定义，未重复执行工具。#534 至 #536 相同的任务源码身份已登记，显式升级仍须核对精确绑定。设备保持 rev780。[两次接管与适用范围](evidence/serve-task-media-upgrade-20261214/README.md)

Chat 和预检的公开声明已修复 `response_format: null` 对原始提示及关闭解析请求的误拒。32 份请求共 64 个入口组合均符合预期，包含工具历史与媒体。rev780 两包的内置声明仍有该问题，可直接省略空值或采用新声明。[声明差分与使用边界](evidence/serve-chat-history-shapes-20261214/README.md)

源码现可读取缺少封装总时长、末帧仍有可靠区间的 VP8 和 VP9 WebM。Thor 一次模型启动验证 10 个请求，内联和文件 ID 均正确识别红转蓝，六版 SDK 读回通过。rev780 主包和回退包对此类文件仍返回 400，普通 WebM 可用。这一预构建需求与其他已验组一起排期。[时间轴、文件和流式读回](evidence/serve-webm-timeline-20261214/README.md)

保存的助手语音消息现可交给 Python 和 Node 源码客户端直接构造下一轮请求。五份历史回包、六个候选、六版 SDK 和 #533 旧任务的四种状态已核对。rev780 两包可直接使用音频 ID，保持当前登记。 [使用与验证](evidence/serve-audio-history-client-20261214/README.md)

已修复 Node 客户端对当前 v4 模板的误拒。rev780 可用新版源码客户端按主名发现。原生候选还支持配置的 32 个 Chat 别名，独立 ASR 条目只进入模型列表。旧主名任务跨协议续答和别名任务中断恢复均通过原生 TLS 实机短验，每项只读取一次项目文件。设备保持 rev780 登记，随包需求按有限队列合批。[真实恢复、六版 SDK 和安装限制](evidence/serve-model-discovery-20261214/README.md) · [队列](DELIVERY_QUEUE_2026-12-12.md)

Chat 预检已覆盖转写前的音频上界和已编码的精确提示。Thor 单段、双段录音返回 12,288 和 16,384 个 token 的容量上界，带审核的真实 PDF 返回 1,495 个 token IDs，经模型别名提交录音实际回答“交易”。新客户端能读取 rev780 的历史回包；需要固定音频预检协议摘要的部署待后续综合包。[实机、六版 SDK 与旧任务](evidence/serve-preflight-plans-20261214/README.md)

已从当前部署阻塞清单归档三项 rev776 限制，并核对 rev780 主包和回退包。当次复核的两项预构建包条件分别涉及原生音频缓存断点，以及客户必须使用随包的空工具字段读取器。交接按两份包的摘要判断历史观测能否复用。[包身份及客户端实读](evidence/serve-queue-conditions-20261214/readback.json) · [当前队列](DELIVERY_QUEUE_2026-12-12.md)

Batch 可从已冻结的 PDF 和录音行恢复。Thor 上删除原始 PDF 并重开对象存储后，模型提示中的录音断点随 PDF 展开从部件 2 移至 4，转写仍能追溯到原始部件，预留用量与公开输出预算分别核对。模型启动 0 次。[批处理原件与定向回归](evidence/serve-batch-audio-boundary-20261214/README.md)

主线候选已在 Thor 上完成真实录音的显式缓存写入与恢复。JSON 和 SSE 均回答“交易”，SSD 恢复的 2,250 个 token 与响应计数相同；项目工具回填返回实际发行号 780。Python、Node 已修复助手回复中空工具列表的续轮处理，前一主线的四种持久任务状态可显式升级。设备登记版本为 rev780，原生断点修复待下一次有部署需求的综合发行。[实机及客户端证据](evidence/serve-chat-audio-cache-20261214/README.md)

机器可读队列中的长稳入口、已登记源码和下一次综合发行父版本已与设备 rev780 核对。发行交接工具现在从核验过的安装身份和操作员计划同步这些字段。当前交接记录为 0 小时，24 小时实跑由用户安排。[当前操作入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口) · [登记回执](evidence/serve-observer-mov-release-20261213/issued.json)

近期四个精确源码版本创建的持久项目任务已能显式升级。Thor 上用四个历史运行器写出 16 个任务；迁移与重复应用均保留状态、答案和预算，4 份快照通过核验。已保存工具结果的任务可显式续答，结果未知的任务继续等待处置。Chat 客户端也能从普通 JSON、存储读回和多选择结果读取业务标签。[升级、快照和标签验收](evidence/serve-task-source-upgrade-20261214/README.md)

Chat 客户端已能返回服务端的创建时间和实际服务档位。Python、Node 及跨语言适配层保留两个字段；四版 Python SDK、两版 Node SDK 从六份原始回包读出相同值。三份曾读回失败的 SQLite 项目任务均恢复了已保存的答案与引用，一份旧任务又走完了显式升级和重复应用。设备部署使用 rev780，源码客户端可独立更新。[报文与恢复证据](evidence/serve-chat-envelope-20261214/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

工具执行计划与启动回执可保存高精度 JSON 数值。Thor 上三个写入进程在不同提交位置退出后，独立恢复器分别识别出待执行、结果未知和可继续。把阈值改成邻近数值的回执会被拒绝。这项源码改动可独立于设备发行使用。 [实机结果](evidence/serve-chat-journal-numbers-20261214/README.md)

Python、Node 源码客户端已支持分段文本工具结果、旧式函数的显式空结果，以及参数非法时按原调用 ID 回填错误。恢复读取器可识别已完成的回执。两份历史业务输入在 rev780 主包原生规划器上生成的提示与各自原件逐字节相同。设备部署继续使用已登记的 rev780，新客户端可从源码使用。 [客户端验收](evidence/serve-chat-tool-history-20261214/README.md) · [当前队列](DELIVERY_QUEUE_2026-12-12.md)

已登记 rev780。主包和独立回退包都能从实际安装的管理器生成 v6 资源域启动配置。两包均通过真实项目工具回填与旧式 MOV 上传、流式识别及持久读回，错误视频返回 400，其他租户读取返回 404。四组容量与两次受管业务共 40 个公开请求、14 次生成。停止态切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-observer-mov-release-20261213/issued.json) · [两份包](evidence/serve-observer-mov-release-20261213/registration/packages.json) · [已安装管理器](evidence/serve-observer-mov-release-20261213/registration/installed-resource.json)

Chat 的 37 个标准顶层字段已按普通用户消息逐个核对省略与显式空值。冻结规范允许为空的 26 个字段全部通过原生规划器，11 项非默认对照逐一改变了相应配置。70 种 CPU 请求中，62 种成功，8 种返回预期字段错误。 [字段表](evidence/serve-chat-null-contract-20261213/matrix.csv) · [条件与原件](evidence/serve-chat-null-contract-20261213/README.md)

公开 Responses SSE 兼容矩阵现覆盖 55/59 种原始事件、六版 SDK。复用已验原件补齐 36 个组合，明确两版旧 Python 读取托管 shell 输出时的回退类型。4 种图像生成事件仍需实际后端。 [逐事件矩阵](evidence/serve-audio-shell-event-matrix-20261213/matrix.csv) · [复核与证据](evidence/serve-audio-shell-event-matrix-20261213/README.md)

主包与独立回退包的正式程序已完成 Thor 四组容量验证。原生 TLS 上的项目工具回填、SSE、存储读回和租户隔离均通过，共 4 次启动、8 次生成、20 个公开请求。观测线程、资源域配置、旧式 MOV 和两份客户端改动共用本次综合发行。 两包均已随 rev780 登记。 [容量原件与源码包](evidence/serve-observer-mov-release-20261213/README.md)

辅助观测线程被内核拒绝时，Thor 上同一代模型仍能回答 JSON；内存监控恢复后，SSE 回答和终帧均正常。日志缺失持续对外报告，确认的低内存仍可触发保护。另修复了可选资源域对正式主、回退包的启动配置误拒。133 项去重定向检查通过。rev780 已随包提供这些修复。 [业务、首次失败与边界](evidence/serve-observer-thread-capacity-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

无 `ftyp` 的 QuickTime 视频已通过 Thor 单候选 L2。旧版的三项失败都已修复，13 项 CPU 合同通过。直接 JSON、上传后 SSE 和持久读回都识别出先红后蓝，源文件各自的输入计数与生成用量相等。rev780 两包均已交付此输入支持。 [原始业务、首次失败与复核](evidence/serve-quicktime-legacy-20261213/README.md) · [有限交付队列](DELIVERY_QUEUE_2026-12-12.md)

工具发现和异步调用已可从 Responses 输入历史、Conversations 会话历史按原 ID 与游标读回。四版 Python、两版 Node 完成 30 次原始页读取及 90 次独立分页合同请求。历史项、现场回包和 SSE 的客户端文件已随 rev780 交付。 [原始页面、对照与翻页](evidence/serve-tool-history-20261213/README.md)

异步工具与工具发现的严格客户端已完成 L1。已修复旧 Python 无法从 `async_` 读取真实异步标志、2.8.1 拒绝工具发现，以及旧 Node 缺少发现结果的子工具类型。四版 Python 和两版 Node 回放 13 个 Thor 原始请求，按原调用 ID 得到项目文档引用。rev780 两包均已包含这两份客户端文件。 [修复前后与业务证据](evidence/serve-async-tool-flags-20261213/README.md) · [交付队列](DELIVERY_QUEUE_2026-12-12.md)

Thor 已登记 rev778。长工具调用心跳、程序化工具严格读取与可选宿主定时器清理已进入主包和独立回退包。四组容量与两个受管包共处理 46 个公开请求、14 次生成。两包的真实视频调用耗时 138.5～138.8 秒，分别收到 27 和 27 个心跳，回放与下载一致。设备按 STOPPED 意图登记，切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-tools-stream-release-20261213/issued.json) · [原始受管业务](evidence/serve-tools-stream-release-20261213/registration/managed.http.tar.gz) · [长稳入口](evidence/serve-tools-stream-release-20261213/registration/operator-readback.json)

长工具流、严格工具读取与宿主清理的两个正式发行程序已在 Thor 验证 primary 和 light 容量。四次模型启动、8 次生成、20 个公开请求通过。两版官方 Python 客户端通过真实项目查询、SSE 回填、持久化及跨租户拒绝。设备仍登记 rev776，签封后受管业务和停止态切换属于同一次综合发行。 [正式程序与四组原始回包](evidence/serve-tools-stream-release-20261213/README.md)

下一次综合发行的三项产品改动已冻结。Thor 对 rev776 两份实包各核对 203 个分发文件，精确定位 3 个旧客户端文件和 1 个旧宿主管理模块。主包与回退包的原生来源均已从单一主线锚点独立恢复，各 1,151 个协议输入通过核对。主线保存两份可移交的源码包，设备登记仍为 rev776、STOPPED。 [双包读回及源码复现](evidence/serve-distribution-preflight-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

R09 已修复可选宿主定时器丢失或清理中断后无法卸载的问题。rev776 两种现场分别在 systemd 返回 5 和 1 后卡住。Thor 上通过公开管理入口完成清理，运行期间原生 Guardian、外层与三个 CPU 服务角色的进程身份保持一致，独立原生入口也保留显式停止意图。设备仍使用 rev776，预构建修复纳入同一后续综合发行。 [现场对照](evidence/serve-host-trigger-removal-20261213/README.md) · [交付队列](DELIVERY_QUEUE_2026-12-12.md)

程序化工具的严格客户端已修复。rev776 随包读取器在 Python 2.8.1 拒绝真实项目查询的命名空间，2.33.0 则会接受拼错的调用方。新源码在四版 Python、两版 Node 上完成 6 份真实回包的 60 次离线 SDK 请求，保留函数、自定义工具、shell 和补丁的父调用身份。rev776 已登记，这三份客户端文件随下一次综合发行更新。 [逐版结果](evidence/serve-program-tool-contract-20261213/README.md) · [交付队列](DELIVERY_QUEUE_2026-12-12.md)

长工具调用期间的 SSE 心跳和 HTTP 终态已修复。rev776 的 120 秒客户端曾断连，同一客户端在 Thor 候选上用 139 秒完成，收到 27 个心跳，按原 ID 读回的 41 个业务事件与实时流一致。两次下载及越租户拒绝均通过。设备继续使用 rev776，预构建修复随下次综合发行交付。 [实机与回归](evidence/serve-response-idle-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

rev776 的程序化 Python 在容器里读取项目 MP4，写出带标记的 1,888 字节视频。严格 JSON、文件引用、两次下载和持久回放均与原件核对。其他租户请求已有及缺失文件均得到 404。成功短验用了 1 次模型启动、9 个 HTTPS 请求，取得 41 个流事件，设备租约 173.1 秒。 [业务回执](evidence/serve-program-video-artifact-20261213/README.md)

Thor 已登记 rev776。主包和独立回退包均已通过交接写作、同线程续问与并行视觉工具回填。四组容量共 56 个公开请求，两次受管服务共 34 个请求。四版 Python 的同步、异步接口和两版 Node 对这两份包及选配恢复线程完成 60 次原始流读回。设备登记保持 STOPPED，模型启动 0 次，13 份客户和恢复文件均已核对。 [设备登记](evidence/serve-integrated-recovery-release-20261213/issued.json) · [实际包与回退](evidence/serve-integrated-recovery-release-20261213/registration/packages.json) · [可选 MPS](evidence/serve-integrated-recovery-release-20261213/registration/optional-mps.json) 普通部署使用直接 CUDA。另有显式选择的私有 MPS 文本配置，可复用同一主程序。私有计算服务退出后，守护进程在 63.5 秒恢复业务；恢复前、后的 JSON 和恢复后的 SSE 均成功。跨进程共享物理内存硬上限仍待设备强制接口。

常规 PR 现在会在运行配置投影、MCP 资格读取器或相应历史原件变化时执行 8 项历史绑定合同。旧选择器在 6 个直接输入上均漏选；新选择器通过 17 项规则测试，实跑这 8 项合同用时约 1.6 秒。同一 PR 已选择整组 MCP 单元时只运行一次。 [触发这次修复的历史资格](evidence/serve-integrated-recovery-release-20261213/phase-repair/verification.json)

## rev776 登记前的开发与验收记录

首次综合 CI 的 MCP 历史资格组有 2 项失败。现行观察器会读出旧原件里已经存在的 CUDA 自动额度，而 rev416 登记的投影未包含此字段。恢复工具核对原始配置摘要，按当时登记的字段复原；两档资格的字节数和 SHA-256 均匹配原件，21 项定向用例通过。主包与回退包的身份随修复一起固定，下次综合检查直接验证这对候选。 [复原回执](evidence/serve-integrated-recovery-release-20261213/phase-repair/verification.json)

Thor 综合发行已从 rev774 的两条父源码分别重建二进制，四组容量均通过 TLS 交接写作和同线程续问，共 56 个公开请求、8 次生成。随包配置与 OpenAPI 均已重封，主包、回退包各自的前向、反向及自动回退资格已核对。设备仍登记 rev774；本阶段进入实际受管业务与集成 CI。 [双包资格](evidence/serve-integrated-recovery-release-20261213/README.md)

R09 的源码已修复在途恢复请求越过管理员撤权的问题。两个真实 systemd 场景和一个原生场景均先复现了旧行为。修复后，旧调用被拒，同一安装的新调用可进入，独立原生接管保留四个服务角色的 PID。设备仍为 rev774、STOPPED，13 份受保护记录与登记一致。已核对下次综合发行的两个父包、13 个客户端读取器和两份有变化的 schema。 [Thor 回执](evidence/serve-host-trigger-admission-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

Responses 源码已修复两个并行工具回填问题。两次同名调用按原 ID 逆序返回图片后，真实模型正确区分两个面板；交换图片后答案随之交换。以前因两次调用之间的助手换行而返回 400 的已存会话，现在用原请求、原 ID 得到 20 帧完整 SSE。13 项定向 CPU 合同通过，四版 Python 和两版 Node 已复核逆序提交与列表读回。设备仍登记 rev774、STOPPED。 [Thor 业务与客户端回执](evidence/serve-responses-parallel-media-20261213/README.md)

R08 已修复私有 MPS 计算服务器退出后仍然就绪的问题。原实现四次返回 200，下一条 Chat 断连。现在同一故障使就绪和新 Chat 返回 503；只暂停管理接口时，Chat 继续答出 42。原生 Guardian 在私有测试包中通过设备探针、清理旧代，只替换一次模型，62.1 秒后经原网关恢复 JSON 和 SSE。受管容量也可显式选择 q4t 进程的 CUDA 分配额度。设备仍登记 rev774，预构建随阶段发行。 [Thor 回执](evidence/serve-mps-server-custody-20261213/README.md)

Thor 的空闲私有 MPS 服务器在两个客户端额度下均单独占用 NVML 计量的 47,984,640 字节。受管进程额度和整服务物理硬上限分列，后者保留为需要驱动侧强制接口的部署条件。 [交付队列](DELIVERY_QUEUE_2026-12-12.md)

R08 已修复私有 MPS 下小额度启动先占用数 GiB 再失败的问题。85,541,278,088 字节的真实启动计划原本在 8 GiB 配置下申请并回收四块内存，峰值 8,502,069,248 字节。现在私有 MPS 或 q4t 申请额度任一为 8 GiB，都在首笔计划分配前返回对应原因。96 GiB 的模型完成正常业务。另已实际分离 MPS 服务器与客户端的 Linux 域，验证服务器的主机内存受 memory.max 约束，同一 PID 的额外 CUDA 上下文共用该进程的驱动额度。另用 CUDA 模块全局存储验证了驱动隐式分配。256 MiB 客户端加载 288 MiB 模块返回 OOM，同一 PID 紧接着正常执行 32 MiB 模块。设备登记继续使用 rev774。 [驱动与业务回执](evidence/serve-mps-driver-budget-20261213/README.md)

R08 整服务上限已排除一种会少计的方案。在私有 MPS 上对两块独立的 16 MiB 分配和同一块的两个映射做了写入对照；两块独立存储的导出文件都指向同一设备 inode。本机在此模式下也未提供 DMA-BUF 范围导出。下一步按各分配通道是否有强制上限核算保守预算；该方案允许共享页被重复计费。此次零模型启动。 [驱动存储标识实测](evidence/serve-mps-backing-20261213/README.md)

R08 现可给首个模型和后来连接其私有 NVIDIA MPS 的客户端分配不同额度。真实模型在新客户端被拒以及第二个客户端持有 64 MiB、再申请越额被拒时，均保持就绪并正确生成。已修正在 MPS 下把客户端余量误算成设备已用量的日志。共享同一块 16 MiB 显存的两个客户端各被扣去 16 MiB，整服务物理上限仍待核算。源码通过 43 项针对性 CPU 检查、3 次模型启动和 5 次生成；设备继续使用已登记的 rev774。 [Thor 组合实测](evidence/serve-mps-aggregate-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

R08 的源码服务可按容量配置启动私有 NVIDIA MPS。Thor 上已验证真实模型的 JSON、SSE、正常停服和 SIGKILL 后的驱动清理。受管客户端的 MiB 额度同时写入私有驱动和实际模型进程。普通部署仍使用已登记的 rev774。需要跨客户端和主机总量的部署还缺整服务硬上限。 [启动、回包与租约证据](evidence/serve-owned-mps-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

R08 的 Thor 实测已补齐 CUDA MPS 客户端限额和原生启动检查。客户端限额 512 MiB 时，四种 768 MiB 设备申请均返回 OOM，同一进程随后仍能申请 32 MiB；只靠 MPS 时，锁页主机内存和匿名内存仍可申请 768 MiB。主机与 MPS 各限 512 MiB 时，同一进程实际同时占用两块各 320 MiB 的独立内存。源码新增可选 `--require-cuda-mps`，可在加载前发现 CUDA 直接回退；实际进程树也能识别同一 MPS 中的外部客户端。9 项原生与 19 项受管合同通过，设备登记保持 rev774。整服务物理硬上限、受管 MPS 模型运行和接管仍待验。 [实机回执](evidence/serve-mps-resource-limit-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

主线源码已在 Thor 通过两项业务修复。原来的输出格式说明使 rev774 对普通运维交接和发行记录误拒答；调整措辞后，Assistants 和直接 Chat 完整回答了原题，缺少时刻表时仍明确拒答。同一线程拒答后再发起 Run 的请求也已从 400 修至 200，公开读回保留原消息 ID、状态与拒答类型。32 项定向 CPU 合同通过，5 次 GPU 短验累计 3 分 52 秒，13 份客户和恢复状态逐份核对。部署若需要这两项行为，可在下次适用的阶段发行取得预构建包。 [源码验收与原失败](evidence/serve-handover-writing-20261213/README.md) · [交付队列](DELIVERY_QUEUE_2026-12-12.md)

Thor 已登记 rev774，主包与独立回退包均已交付 Assistants 的采样默认值、空线程、中断消息、失败步骤和随包读取器。四组容量及两次受管服务共启动 6 次模型、处理 82 个公开请求。六次取消均保留了部分拒答，同一进程随后均答出 42。设备登记保持 STOPPED，0 次模型启动，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-assistants-terminal-release-20261213/issued.json) · [双包及模型质量边界](evidence/serve-assistants-terminal-release-20261213/README.md)

此前 PR #497 修复了 Assistants 历史中拒答类型丢失与混合内容拆分，四次真实取消回包的 12 份渲染提示与直接 Chat 逐字节一致。14 项 Thor CPU 合同覆盖了渲染。此次穿过公开请求入口后，又发现并修复了上述第二次 Run 的输入校验错误。 [渲染对照](evidence/serve-assistant-refusal-history-20261213/README.md) · [输入校验和续问回包](evidence/serve-handover-writing-20261213/README.md)

Assistants 综合发行的两个独立候选已在 Thor 完成四个容量样本。四次在增量后取消，两个 Node SDK 读回部分消息、步骤和 Run；同一进程随后均答出 42。104 个原始资源对象通过固定官方 schema，两包现已通过受管业务并登记为 rev774。 [实机记录与模型拒答边界](evidence/serve-assistants-terminal-release-20261213/README.md)

Assistants 的项目客户端已修复部分消息丢失、空运行抛错及旧版 Node 快照停在进行中的问题。四版 Python 同步／异步与两版 Node 使用 19 个原始场景逐版回放，170 次读回成功，20 次正确拒绝了缺少消息终态的旧流。三份客户端文件已随 rev774 两包交付。 [客户端与两包输入](evidence/serve-assistant-client-readers-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

Assistants 的部分消息已能正确区分执行失败、客户端取消、内容过滤与预算用尽，按消息、步骤、Run 的顺序结束 SSE。12 项 Thor 定向合同通过，包含失败步骤的 7 种错误及别名。实机在首个可见增量后取消，同一模型随后回答 42。六版官方 SDK 都收到一次消息结束回调。源码修复与两项输入变更已随 rev774 两包交付。 [原始业务与 SDK 边界](evidence/serve-assistant-message-terminals-20261213/README.md)

两个 Run 入口的批量消息与工具附件已验证。八次请求失败后，线程、向量库、成员和响应的完整记录均保持原值；两个成功 Run 重开后消息顺序及文件关联正确。跨租户 404 与六版 SDK 已验回包相同。 已核对 rev772 两个角色的输入补丁，并随 rev774 登记。 [事务与发行输入](evidence/serve-run-message-atomicity-20261213/README.md)

Assistants 已修复两项输入写入错误。源码在保存 Assistant 时精确拒绝越界的采样默认值，创建空线程时区分无请求体与 JSON `null`。10 项 Thor 定向合同通过，两个 Run 入口 34 例、工具回填及两版 SDK 均已核对。两项输入修复已随 rev774 两包交付。 [直接证据](evidence/serve-run-sampling-contract-20261213/README.md)

Assistants 创建线程时的首条消息和向现有线程追加消息，均已核对 `metadata`、`attachments` 的省略值、显式 null 和畸形输入。12 例的字段值及错误位置与固定合同一致。三项定向 CPU 回归通过，模型启动 0 次。 [两个入口的输入合同](evidence/serve-message-field-contract-20261213/README.md)

Thor 已登记 rev772。主包与独立回退包均支持 Assistants 检索开始及文件引用增量，启用托管 shell 网络时都能在供应商返回 401 后阻止默认 SDK 重复提交。签封前后的成功短验共 76 个公开请求。设备登记保持 STOPPED，0 次模型启动，13 份受保护状态逐一核对。 [本轮登记](evidence/serve-citations-provider-release-20261213/issued.json) · [有限交付队列](DELIVERY_QUEUE_2026-12-12.md)

托管 shell 的供应商返回 401 时，源码版在 HTTP 错误上通知 SDK 停止重试。四版 Python、两版 Node 使用默认设置，每个客户端从 3 次 POST 降为 1 次，公开 502 正文逐字节一致。三类临时故障均可重试成功。Thor 上直接调用、程序子调用和按原调用续跑都收到了拒绝并回滚文件。两份预构建包已随 rev772 交付。 [前后对照与回执](evidence/serve-shell-provider-retry-20261213/README.md)

rev770 主包已通过 GitHub 公开发行记录的真实查询。程序化 shell 取回的 2,873 字节与租户下载一致，模型返回了本地 Git 对象中的源码树。上游拒绝凭据时 q4t 返回 502、丢弃临时文件，同一模型继续回答 42。六版 SDK 已离线核对成功响应及 403、404、502；私有账号授权另列待验。 [原始回包与首次失败](evidence/serve-public-project-provider-20261213/README.md)

Assistants 文件检索已补齐工具开始与引用增量。主线源码从实际项目资料回包重建的 82 个事件可由六版 SDK 读取；旧消息也可恢复与文件 ID 匹配的 Unicode 引用区间。两项旧版失败已复现，修复后七项定向合同通过。两份包已随 rev772 登记。 [实测与 Python 回调行为](evidence/serve-assistant-search-citations-20261213/README.md)

rev770 主包已验证程序化 Python 生成文件的完整下载路径。客户从严格 JSON 答案和按 ID 重放的 39 帧中取得同一引用，下载的 85 字节与真实发行记录逐字节相等，其他租户得到 404。此次 L2 使用 1 次启动和 8 个请求，设备登记保持 rev770。 [实机结果](evidence/serve-program-file-citation-20261213/README.md)

综合发行首轮阶段 CI 有一项对话历史合同失败。Thor 已单独复现。显式 Python 调用省略日志时需要按租户查回历史，原测试只预期 shell 查询。修正预期并新增完整输入、所有者、其他租户和身份冲突检查，六项 CPU 合同通过。原始失败已保留。设备已在修正提交的阶段 CI 通过后登记 rev770。 [失败与修正](evidence/serve-conversation-python-projection-20261212/README.md)

此前登记的 rev770 主包及独立回退包均可通过程序工具调用 Python，读取项目文件并返回严格 JSON。四个容量样本、两次受管服务共完成 6 次生成和 42 个公开请求。两个 Node 版本分别直连受管服务，四个 Python 版本用各包原始 JSON 和 SSE 验证了默认读取及随包严格类型。设备登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态均经核对。 [登记](evidence/serve-python-runtime-release-20261212/issued.json) · [容量和受管业务](evidence/serve-python-runtime-release-20261212/README.md)

程序化 Python 综合发行已冻结两条独立源码。两份增量源包分别应用同一组 17 个原生文件，并从各自的 rev768 父提交实际恢复；每份均核对 1,148 个输入。回退包保留三份独有的评分实现，随包 Node 声明也已绑定到通过严格编译的版本。本组已随 rev770 登记。 [双包源码和复建命令](evidence/serve-python-runtime-freeze-20261212/README.md)

直接 Python 工具执行前取消或丢失工作区时，JSON、SSE 及按原 ID 读取都能保留未完成的子项；已经执行的 Python 异常仍能读到真实日志。主线基线的两项回归已复现，修复后 12 项定向合同通过，Thor 实测 1 次启动、11 个公开请求；六版 SDK 回放了此次取消记录。该改动已随 rev770 的两份包登记。 [实机与原始回包](evidence/serve-direct-python-terminal-20261212/README.md)

长稳入口已核对 rev774 的脚本、计划和主包。 [操作命令](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)

## Python 工作进程退出后的恢复边界

程序化 Python 的实时进度与取消修复已合入主线。Thor 上另外验证了执行进程突然退出时的接手：原进程和解释器均已回收；原任务在 60 秒的执行权期限内返回 409，期间独立工作得到 42。到期后显式重试沿用原子调用并只写入一个字节。此次恢复验证启动模型 0 次。 [主线修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/478) · [恢复回执](evidence/serve-program-python-owner-20261212/README.md)

本组登记前的只读预检显示：主包、回退包各自的 11 份 schema 都与拟交付源码一致，原生程序身份均已变化。两条谱系的实际程序和容量已独立验证。 [两份签封包对照](evidence/serve-program-python-owner-20261212/next-package-preflight.json)

## Responses 工具运行进度与取消

程序化 Python 的 `interpreting` 事件现在先于执行发布。客户端可用同一响应 ID 查询运行状态和取消。取消后，新问题得到独立回答，显式重试复用同一子调用并只提交一次文件。Thor 短验共 1 次启动、11 个 HTTPS 请求，四版 Python 和两版 Node SDK 均从游标读回取消终态。程序化 Python 与此项修复已随 rev770 登记。 [实机与客户端证据](evidence/serve-program-python-progress-20261212/README.md)

## 输入计数修复的双包资格

输入计数回归修复已纳入主包和独立回退包。四个容量样本完成 4 次生成、31 个 HTTP 请求，测试租户上传的四份随机文件均由 Python 读回。复用主容量的同一次启动，携带与移除域凭据都计得 411 个 token，未授权 Shell 执行返回 503。两角色共拒绝 96 项篡改。 最终管理器提交、两份受管业务及设备登记已通过。 [证据](evidence/serve-container-count-release-20261212/README.md)

## 阶段 CI 检出输入计数回归

原候选 4,239 项原生合同有一项失败，该候选未登记，修复版已随 rev768 交付。计数现在只校验并渲染公开工具，生成仍执行租户与网络策略检查。两种 Shell 布局各通过 7 项 Thor 原生合同。 [回执](evidence/serve-container-count-fix-20261212/README.md)

Thor 已登记 rev768。主、回退两包均已交付工具与持久历史的凭据隔离、受控 HTTPS 工具读取以及 Code Interpreter 和 Evals 的授权修复。登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-container-count-release-20261212/issued.json) · [双包容量与受管业务](evidence/serve-container-count-release-20261212/README.md)

## 较早的源码进展

主线候选已完成程序化 Python 与严格 JSON Schema 的组合短验。工具读出真实项目发行记录的版本号及主包摘要前缀，程序结果、最终 JSON、按原 ID 读回的资源及 43 帧回放均一致。1 次模型启动、5 个请求。 [L2 业务证据](evidence/serve-program-record-schema-20261212/README.md)

两版 Node 的程序化 Responses 已增加严格 TypeScript 验证。6.34.0 的源码客户端可显式导入程序响应和事件类型，7.47.0 保留 SDK 原类型。两者均从同一实机原始回包读取父调用、Python 子调用和 36 帧。 [L1 回执](evidence/serve-program-python-sdk-20261212/node-types/node.json)

程序化 Python 的同一份真实响应已由四版 Python 和两版 Node 默认读取器读出，36 帧连续。Python 2.8.1 和 2.33.0 的原生严格类型各拒绝 7 帧，随包程序化类型可读详情与全部 36 帧，也能拒绝缺少父调用 ID 的反例。 [六版回放](evidence/serve-program-python-sdk-20261212/README.md)

程序化 Code Interpreter 已合入主线并通过独立 L2 验收。自动和显式容器支持真实 Python 执行，按同一程序前缀续跑只提交一次文件变更；另一进程读回原响应，并在后台工作进程运行期间成功取消。两次启动共 15 个请求。 [实机与两个 SDK](evidence/serve-program-python-20261212/README.md)

三组合并的工具隐私与受控联网变更已冻结。两条独立谱系均在 Thor 的主、轻容量读到真实租户文件，4 次生成覆盖 28 个请求，96 项恢复凭据反例被拒绝。该候选在首轮阶段 CI 检出输入计数回归，原受管结果保留。纠正后的设备版本见上。 [综合发行资格](evidence/serve-container-credential-release-20261212/README.md)

Code Interpreter 自动容器的域凭据已在 Responses、Live 和 Evals 的公开声明、恢复与采样中隔离。Thor 的 16 项定向合同通过；一次模型启动处理 15 个公开请求，Python、受控 HTTPS 端点和 Evals 均返回真实项目回执。两份 rev768 包已包含并实测该修复。 [业务、边界和 SDK 结果](evidence/serve-container-tool-credentials-20261212/README.md)

托管 shell 的直接调用和程序子调用已能读取部署方指定的一个 HTTPS 端点。Thor 上 13 项原生合同、4 项受管合同通过；两个成功租约共 28 个公开请求。按原 ID 重开和两个 SDK 读回时端点收到 0 次请求，取消期间的临时文件没有提交。受控读取随 rev768 交付。 [业务、源码与失败记录](evidence/serve-shell-resource-20261212/README.md)

托管 shell 的域凭据已从可复用提示、工具发现历史、公开 Responses 及事件回放中隔离。Thor 的 7 项定向合同通过，独立核对旧提示、工具项及会话三份实际磁盘记录。旧版本按原 ID 读回，下一次成功版本写入清理旧提示内的凭据。本段为联网接入前的凭据基线。 [证据](evidence/serve-shell-credential-privacy-20261212/README.md)

## 本次登记前的开发记录

离线程序化 shell 已通过原生 Responses 与恢复短验。模型从租户文件读回随机标识，按原调用 ID 续跑仅提交一个字节；后台取消后临时文件未写入。更换进程后六版 SDK 读回原响应，未再次生成。设备保持 rev764。源码交付、下一次统一发行和受控联网分别记录。 [验收与原失败](evidence/serve-program-shell-runtime-20261212/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

可选的离线托管 shell 已接入引擎封包、受管服务和独立默认程序。Thor 候选运行时移走模块，readiness 仍为 200，Chat 答出 42；恢复模块后，同一模型进程成功执行工具并回答。设备仍登记 rev764。源码及单包定向验收已完成，正式主包、独立回退包进入下一次综合发行。 干净构建的原生管理入口通过 21 项生命周期检查。 [封包与缺件实测](evidence/serve-hosted-shell-package-20261212/README.md)

托管 shell 的直接调用已通过单 Thor 的真实 Responses 验收。客户端在命令结束前 903.6 毫秒收到 stdout，模型读回租户文件中的随机发行标识。六版 SDK 对回原始增量和终态，取消后的临时文件未写回。标准事件实测 55/59，余下四种依赖图像生成。设备仍使用 rev764，程序化调用、受控联网和正式入包各有独立交付边界。 [业务与范围](evidence/serve-hosted-shell-output-20261212/README.md)

托管 shell 已接入原生租户容器事务。Thor 上的 shell 与 Python 可以交换二进制和中文文件，取消和超时均未写回半成品。并发上传胜出，原 ID 和文件内容在重开对象库后仍然一致。公开 Responses 还需接入命令内输出、调度和原 ID 续读，真实事件覆盖仍为 53/59。设备登记为 rev764。 [工作区实测](evidence/serve-shell-workspace-20261212/README.md)

托管 shell 的离线解释器已能从固定源码重建。在 Thor 的 q4t 受限工作进程中，正常执行、超时、取消和取消后再次执行四组均通过，4 个子进程均回收。两次独立构建的解释器和许可文件字节相同。下一步接入容器快照与事务写回，再验证 HTTP 的两种输出事件及按 ID 续读。 [模块与原生进程实测](evidence/serve-shell-worker-20261212/README.md)

Responses 的输入 token 计数已支持托管 shell 的自动容器和已有容器声明。在 Thor 上，六种声明都得到 412 个 token，本地 shell 为 404；8 个成功样本与独立 BPE 逐项一致。已有容器、未知容器和其他租户的容器引用均只参与提示计数，实际跨租户读取仍返回 404。17 项定向合同通过。独立 QuickJS 原型已取得真实管道输出、非零退出和有界回收。公开托管执行、事务写回、取消与 SSE 续读继续按 L2 推进，真实标准事件仍为 53/59。 [计数与执行原型](evidence/serve-hosted-shell-count-20261212/README.md)

当前源码的 Responses 已接入原生语音输出。六版官方 SDK 收到同一段 1.52 秒 PCM，按 ID 续读、跨租户拒绝、语音开始后取消和独立 ASR 均通过单 Thor 短验。真实标准事件覆盖 53/59。设备仍登记 rev764，音频候选等下一次综合发行入包。[验收和原始记录](evidence/serve-responses-audio-20261212/README.md)

容量文件的解析结果及 SHA-256 已绑定到同一次读取，受管验收的登记表也按同一字节串校验。rev386 和 rev764 的七个读取位置从共打开 14 次降为 7 次，两份停止态服务均返回与原件完全相同的检查结果。 设备默认版本为 rev764。 [证据](evidence/serve-capacity-snapshot-20261212/README.md)

同一次停止态维护查询可以复用已通过的相同容量历史。Thor rev764 的两个原生入口返回完全相同的字节，165 份状态文件一致；单次查询用时从 571.036 秒变为 165.194 秒。独立查询重新核验，归档与恢复仍检查自己的输入。 源码和独立管理快照已验证，设备默认仍是 rev764。 [验收与复核](evidence/serve-maintenance-status-20261212/README.md)

Python 同步、异步和 Node 的 Responses 终态读取器已修复默认模式误报成功的问题。实机原始 111 帧仍返回同一响应；三种读取方式均拒绝 6 类畸形中间帧，也能跳过带合法类型的新事件。已通过 14 项 Python 和 12 项 Node 定向用例。 此项只涉及源码客户端。 [回放结果](evidence/serve-response-event-type-20261212/after.json)

停止态登记的 CPU 原型已完成。两个真实包的容量证据相同，共用一次只读校验范围后，第二包的纯历史校验从 286 次降至 0 次，单次用时从 18.316 秒变为 0.259 秒。两份容量检查、程序绑定和四项拒绝反例均保留。 当前设备仍使用 rev764；正式管理器接入按 L2 单独验收。 [原型与结果](evidence/serve-registration-history-cpu-20261212/README.md)

Thor 已登记 rev764。主包、独立回退包均提供分块上传、助手混合正文与拒答、存储读回及工具回填。受管服务的 JSON 和 SSE 均答出验收时的发行号 762。消息声明修正后复核了 14 个原请求及 28 个畸形输入；登记保留停止意图和 13 份客户与恢复状态。 [设备回执](evidence/serve-chat-uploads-release-20261212/issued.json) · [业务实测与封包修正](evidence/serve-chat-uploads-release-20261212/README.md) · [完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48885749439)

两套程序各有两档容量资格。四组容量与两个受管服务合计 6 次成功启动、14 次生成、64 个公开请求；首次 NVML 超时中止单列记录。发布预检可在模型启动前指出哪一份随包声明偏离冻结源码。 [容量与业务](evidence/serve-chat-uploads-release-20261212/README.md) · [签封校验](evidence/serve-chat-uploads-release-20261212/registration/seal-preflight.json)

上一版单 Thor 常规部署基线为 rev762。已修复阻塞 rev760 升级的视频声明迁移问题，已核对原生 TLS、Chat 与 Responses 的 JSON/SSE、工具回填、停止和独立回退资格。此部署范围当前没有已知阻塞。主线按变更风险合入，已交接的独立管理入口曾完成 rev760 到 rev762 的实际事务。rev764 随包管理器也已核对这条显式迁移。 [有限队列](DELIVERY_QUEUE_2026-12-12.md) · [实际登记](evidence/serve-video-software-codecs-20261211/issued.json)

Thor 已登记可回退的视频输入发行 rev762。两份发行包均支持通过 Responses 提交 HEVC Main 和 AV1。实机共 6 次模型启动，12 次生成均读对了首尾颜色。登记时服务意图为停止，13 份客户与恢复状态核对一致。 [登记与操作入口](evidence/serve-video-software-codecs-20261211/issued.json) · [实测输入与复核](evidence/serve-video-software-codecs-20261211/README.md) · [随包业务](evidence/serve-video-software-codecs-20261211/managed.json)

首次登记在写入意图前被拒绝。两套封包都复现了旧管理器拒绝 MOV、HEVC 和 AV1 声明的行为。修复后的管理器通过 57 项 CPU 合同，也在两份真实封包上通过显式正向升级，拒绝自动、隐式和反向升级。设备最终用原事务完成登记。 [迁移验收](evidence/serve-video-profile-upgrade-20261212/measured.json) · [设备事务](evidence/serve-video-profile-upgrade-20261212/registration/transfer.json)

首次阶段 CI 查出服务清单的迁移器摘要过期。清单修正后，完整阶段 CI 通过。受影响的 PR 已在合并前执行此检查。 [首次失败](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48844996600) · [完成的阶段验收](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48851955645)

## 阶段记录（时间倒序）

Node 6.34 的 TypeScript 客户端现在可以按类型读取 Responses 的上下文压缩进度。两个官方版本分别用源码读取器回放同一份真实 Thor 流，111 帧的压缩项 ID、序号和终态一致。变更按 L1 验收，可独立用于客户端开发。 [兼容说明](SDK_STREAM_COMPATIBILITY.md#工具事件与跨版本历史回放) · [回放](evidence/serve-node-compaction-type-20261212/node.json)

下一次综合发行的源码范围已按 rev762 实际封包核对。两包需纳入 8 个共同的原生文件、2 个客户端文件及 1 个管理器文件。独立回退包有 3 个评分源码与主包不同，须从各自登记的源码构建。已冻结逐文件摘要，双包资格、相关业务与设备登记留给同一发行窗口。 [双包源码对照](evidence/serve-upload-media-parameters-20261212/release-scope.json)

分块上传现在接受带参数的媒体类型，例如 `text/plain; charset=utf-8`。此前相同的助手资料只在省略参数时能够创建。Thor 上的官方 Node 和 Python SDK 共发出 12 个原生 HTTPS 请求，从两块还原 9,103 字节的真实发行记录，重新打开存储副本后可按原 ID 完成重试并下载，另一客户读取返回 404。11 项原生合同通过。此次文件服务验证启动模型 0 次，设备登记仍为 rev762。 [SDK 接入说明](SDK_METHOD_COMPATIBILITY.md#分块上传的媒体类型) · [实测回执](evidence/serve-upload-media-parameters-20261212/thor.json)

Chat 输入和存储读回现支持同一条助手历史中的多段正文与拒答。工具回填后，JSON 和 SSE 都答出设备登记的发行号 762。实测使用官方 Node 7.47.0、一个隔离的轻量候选和 8 个请求，包含跨租户 404 和两个带片段位置的 400。旧实现的三项回归均失败，候选的 12 项原生合同全部通过。已登记的 rev762 仍使用旧实现，使用混合历史的部署随下次综合发行取得修复。 [SDK 合同](SDK_METHOD_COMPATIBILITY.md#chat-助手历史中的正文与拒答) · [实机回执](evidence/serve-chat-mixed-history-20261212/device.json)

Responses 的 59 种流事件中，49 种已有直接 HTTP 回包，较上一版增加 4 种。rev762 在隔离实例中完成 10 次原生 TLS GET，两条已存工具流都按原 ID 续读，跨租户读取均返回 404。源码已补齐 Node 6.34 的三个命令事件声明，两版 Node 通过严格编译和实际回放。六版 SDK、兼容读取器及编译后的消费者共回放 32 次。设备登记为 rev762，服务意图为停止。 [使用与边界](SDK_STREAM_COMPATIBILITY.md#工具事件与跨版本历史回放) · [逐项计数](evidence/serve-stored-tool-wire-20261212/summary.json)

A12 的 Node Chat 源码客户端已隔离响应写入回调对工具 JSON 的修改，并修复异步写入挂起后取消或超时无法返回的问题。7.47.0 的 74 项客户端合同全部通过，6.34.0 的 8 项受影响合同也通过。两版各回放 8 次本机 HTTP，使用 rev754 主包及独立回退包的真实回包。本次使用源码客户端即可取得修复，设备登记仍为 rev762。 [使用与边界](AGENT_TOOL_CLIENT_2026-11-02.md#node-客户端保存-chat-原始响应)

Node 传输层的 3 项 CA 与请求边界合同已可单独执行。从干净环境运行以及显式传入发行夹具均通过。 [传输合同](../tools/examples/js/test_node_transport.mjs)

Chat 输出解析器的 19 个既有合同已可独立编译、运行。实测包的控制与恢复源码按随包清单识别，局部客户端及验证准备可独立合入。

研发已切换为[风险分级与有限交付队列](DELIVERY_QUEUE_2026-12-12.md)。常规协议按影响选测，关键运行时按组合实测，完整主机 CI 与双包登记集中在综合发行。

四版官方 Python SDK 已用主包和回退包的 36 份实机视频回包完成 144 次本机 HTTP 回放，共读取 408 个 SSE 事件。四版均读到 HEVC 与 AV1 相反的首尾颜色、匹配的输入计数，以及截断视频的结构化 400 错误。原生 TLS 和受管入口的模型业务由两版 Node SDK 实测。 [Python 客户端回执](evidence/serve-video-software-codecs-20261211/python-sdk.json)

HEVC Main 与 AV1 候选已通过四组原生 TLS 配置及两份封装服务的真实 Responses 验收。共启动模型 6 次，40 次公开 HTTP 请求包含 12 次生成。每组都读对了先红后蓝的 HEVC 和先蓝后红的 AV1，输入预计数和实际用量均为 975 个 token。截断视频均返回 400，两份受管服务正常停止，20 份受保护文件核对一致。两份包现随 rev762 发行。 [实测视频与复核命令](evidence/serve-video-software-codecs-20261211/README.md) · [受管服务](evidence/serve-video-software-codecs-20261211/managed.json) · [双包身份](evidence/serve-video-software-codecs-20261211/packages.json)

Thor 已登记支持 ChatKit 可见条目反馈的主包和独立回退包 rev760。两份受管服务在验收时都读到了原登记 758，可见消息的投票各提交一次。重复请求和被拒绝的混合批次均保留了原记录的字节。登记时服务保持停止，已核对 13 份受保护状态。 官方 ChatKit 逐项复核了 6 次实机会话的 102 个流事件、6 页历史和 12 份反馈回执。 [登记与操作入口](evidence/serve-chatkit-feedback-visibility-20261211/issued.json) · [原生工具回填](evidence/serve-chatkit-feedback-visibility-20261211/device.json) · [受管业务](evidence/serve-chatkit-feedback-visibility-20261211/managed.json) · [官方协议复核](evidence/serve-chatkit-feedback-visibility-20261211/browser-reference.json)

ChatKit 在主程序和回退程序的标准、轻量配置上均完成真实工具回填。四次读取的设备登记都是 758，其中 4/4 个模型回答给出了原值。两份封装服务使用各自的正式入口运行，另有 2/2 个回答给出原值。每次测试均在浏览器可见的助手消息上投票，重复投票和包含不存在条目的批次都保留了已提交的记录。内部游标的 404 行为由原生 HTTP 和持久化 CPU 夹具验证。 这两份程序现随 rev760 发行。 [原生双包](evidence/serve-chatkit-feedback-visibility-20261211/device.json) · [受管业务](evidence/serve-chatkit-feedback-visibility-20261211/managed.json) · [回退包](evidence/serve-chatkit-feedback-visibility-20261211/packages.json)

Thor 已登记 Responses WebSocket 主包及独立回退包 rev758。两份受管服务在验收时通过原工具 ID 读回版本 756。登记期间服务意图为停止，13 份受保护状态通过核对。长稳和故障冷启动均已准备对应本版的操作入口。[实际登记与操作入口](evidence/serve-responses-websocket-20261211/issued.json) · [受管服务](evidence/serve-responses-websocket-20261211/managed-pair.json) · [官方 SDK](evidence/serve-responses-websocket-20261211/sdk-matrix.json)

Serve 源码审计清单现登记两份已经封装的 WebSocket 包实际使用的容量读取器。每包的主、轻配置均绑定独立实机观察，各通过 42 个拒绝用例。[随包记录](evidence/serve-responses-websocket-20261211/native-pair.json)

六版官方 SDK 的 Responses WebSocket 接入边界已核实。五版使用真实连接回放主包、独立回退包的 240 帧，工具调用 ID、续轮回答及预热计数均一致。Node 示例现等待连接打开，6.34.0 与 7.47.0 各复核两次。Python 2.8.1 使用常规 Responses HTTP。[兼容表](SDK_METHOD_COMPATIBILITY.md#responses-websocket)

Responses WebSocket 的主包与独立回退包均已通过 Thor 实际服务入口。两包分别基于自己的原生源码构建，各验证了主配置和轻量配置。官方 Python SDK 按原始调用 ID 回填真实项目登记，两包均答出当时的版本号 756；Node SDK 的预热均产生 0 个输出 token。这两份包现登记为 rev758。可从两个公开 Git 祖先还原构建源码，离线核对八份原始 SDK 事件。[双包业务](evidence/serve-responses-websocket-20261211/managed-pair.json) · [配置与原生 TLS](evidence/serve-responses-websocket-20261211/native-pair.json) · [复核方法](evidence/serve-responses-websocket-20261211/README.md)

Chat 存储的丢回执用例现先确认工作进程已就绪，故障后等待控制器完成回收，再按原 ID 取回已提交的对象。三组定向 CPU 验证均通过，记录修订数始终为 1。WebSocket 源码检查原先同时观察到超时和清理尚未完成。[原 CI 记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48752166094)

Thor 已登记 rev756。主包和回退包各自携带通过原配额迁移验收的管理代码。两份随包程序分别在独立停止态服务上完成旧版本到新版本的显式升级；其中一次先用旧管理程序复现拒绝，再沿用同一申请完成切换。每包更新两个管理文件，内层引擎、13 份客户端文件和 223 项模型资产身份均已核对。真实 Chat 录音工具验收沿用对应的原引擎记录。设备登记和本轮管理验收启动模型均为 0 次。 [随包升级与回退](evidence/serve-quota-profile-migration-20261211/installed-managers.json) · [设备与预检](evidence/serve-quota-profile-migration-20261211/issued.json)

Thor 的 rev754 主包和独立回退包均已登记。两个受管服务各通过真实工具回填从项目录音答出“交易”，第二个客户端均答出 710003。六条 Chat 覆盖 JSON 与 SSE，两种随包读取器均保留了转写计数和思考预算。登记时服务意图为停止，复核了 13 份受保护状态。[登记与回退](evidence/serve-chat-usage-contract-20261211/issued.json) · [双包业务回执](evidence/serve-chat-usage-contract-20261211/managed.json) · [六版 SDK 回放](evidence/serve-chat-usage-contract-20261211/official-usage.json)

Responses WebSocket 的 `response.steer` 已通过 Thor 原生 TLS 实机短验。应用服务矩阵已计入同一路径上的 `GET` 升级，当前公开合同共有 167 条路径、247 个方法。官方 Python SDK 收到 `response.steer.pending` 后，按服务返回的工具模板填入真实项目登记，后继答出 `754`。另一条输入自动产生后继并答出 `42`，重连提交则取回原始未提交输入。25 项 CPU 用例涵盖模型提示顺序、工具结果归属和慢连接。两包的后续验收见本页顶部。[实机记录](evidence/serve-responses-websocket-20261211/steering-native-tls.json)

Responses WebSocket 候选已在 Thor 原生 TLS 入口通过官方 Python 3.55.1 同步、异步客户端及 Node 7.47.0 短验。一次模型加载完成 6 次提交。Python 预热后请求工具，工具读取真实设备登记，跨流回填后模型答出 `754`。重新连接无法读取上一连接的 `store:false` 历史。原生入口和可选 nginx 均实测了同一路径上 WebSocket 与 HTTP POST 的并用。创建与预热记录覆盖 Python 同步、异步客户端及 Node 客户端。[实机记录](evidence/serve-responses-websocket-20261211/native-tls-sdk.json) · [CPU 记录](evidence/serve-responses-websocket-20261211/cpu.json)

Thor 已登记 rev752。主包和独立回退包都能转写 MCP 工具返回的真实录音，并保留历史关联。实际终止测试服务的 MCP 子进程后，SDK 收到 503，同一模型随后继续服务。两份包各通过一次真实客户端工具回填，从录音答出“交易”。六版 SDK 实发 8 次请求，WAV 和 MP3 均复原原句。损坏录音返回 response.failed 并可回读，同进程随后答出 42。此组累计启动 3 次，原估计为 2 次。六版 SDK 分别回放了 4 条设备原始流。59 种标准事件中已有 45 种保留原始 SSE。登记时服务意图为停止，模型启动 0 次，复核了 13 份客户与恢复状态。[登记与操作入口](evidence/serve-mcp-audio-results-20261211/issued.json) · [受管业务回包](evidence/serve-mcp-audio-results-20261211/managed.json) · [工具故障回包](evidence/serve-mcp-audio-results-20261211/catalog-worker.json) · [六版 SDK 音频流及失败终态](evidence/serve-mcp-audio-results-20261211/streaming.json) · [逐事件兼容矩阵](evidence/serve-mcp-audio-results-20261211/stream-events.csv)

Batch 恢复的回执丢失用例现用正常磁盘超时写入初始记录。此前一项 CI 在准备记录时失败。在 Thor 上连续三次让工作进程提交后扣留回执，均读回同一响应的四个有序事件。模型执行次数、已结算 token 和残留预留均为零；三个相邻恢复用例也通过。 [原 CI 和实机回执](evidence/serve-quota-profile-migration-20261211/batch-start-ci.json)

两份 Chat 用量服务包的随包管理入口复现了 rev748 到 rev750 配额升级被拒绝的问题。逐文件对照已处理过原申请的独立管理入口，每包 170 份管理源码中有 2 份仍是旧版。现在可以指定服务包和清单摘要，复核它对原申请的判定。下一步在隔离的停止态服务上，通过随包程序完成升级并检查回退包。 [包身份与复现](evidence/serve-quota-profile-migration-20261211/parent-managers.json)

Thor 已登记 rev750。主包和独立回退包均原生返回当前客户的 RPM、TPM 限额与余量。两份程序各自完成真实项目工具回填，核对当时的发行号 746。每份程序都在流结束时退回 88 token；一名客户触发 429 后，另一名客户仍能使用自己的额度。登记时服务意图为停止，模型启动 0 次，复核了 13 份客户与恢复状态。 设备原先拒绝了这次策略版本扩展。已用原申请和独立管理入口提交，旧包到新包的自动跨版仍被拒绝。 [发行与操作入口](evidence/serve-client-rate-headers-20261211/issued.json) [实际工具回包](evidence/serve-client-rate-headers-20261211/managed.json) [回退源码还原记录](evidence/serve-client-rate-headers-20261211/native-fallback-restore.json)

Thor 在 rev748 登记配额包时，显式迁移因策略版本列表增长而被拒绝，原事务未写入意图。容量验收与发行现在共用同一份配额扩展校验。主包和回退包的真实记录均允许显式升级，均拒绝隐式升级、自动跨版及回退到缺少这组能力的旧包。两份新包之间的自动回退许可摘要与原件一致。已通过 87 项 CPU 检查，设备登记在独立回执中核对。[迁移回放](evidence/serve-quota-profile-migration-20261211/migration.json)

六版官方 SDK 均通过本机 HTTP 读出真实 Chat 回包中的转写用量和流式思考预算，共 12 次回放。PR #428 的首次 push 检查在前台 Responses 检查点用例失败。用例现在等到第二次写入包含部分输出才中断回执。Thor 上 4 个相关用例连续 3 轮通过，修复后的两项 CI 通过。[回放结果](evidence/serve-chat-usage-contract-20261211/official-usage.json) · [CI 失败和复验](evidence/serve-chat-usage-contract-20261211/checkpoint-ci.json)

Chat 的转写用量和思考预算已加入 JSON、SSE 与已存储 Chat 的公开声明。Python 和 JavaScript 客户端均校验音频明细、转写与合成的合计，以及多选项的思考预算。30 份历史 HTTP 回包通过对应路由校验，其中 15 份 Chat 由两套客户端逐份复读。141 项针对性测试通过。[实机回包及反例](evidence/serve-chat-usage-contract-20261211/verification.json)

两份 MCP 音频发行包已通过受管服务短验。Node 6.34 和 7.47 各从原生网关请求一次项目工具，读取 134,570 字节的授权录音，并携原调用 ID 回填。两个模型均从录音答出“交易”，各计 355 token，其中 55 个为音频 token。第二个客户都能查询模型列表，停服后进程与端口已释放。短验时的设备登记号为 rev748。[六份原始回包与包身份](evidence/serve-mcp-audio-results-20261211/managed.json)

主服务包及独立回退包已封装。四种程序与容量组合均核对了实际启动参数、内存准入与能力声明。两个轻量服务用同一段项目录音各返回两次“交易”，每个请求共计 227 token。两份回退配置均可还原前版。[设备容量](evidence/serve-mcp-audio-results-20261211/native-capacity.json) · [封包身份](evidence/serve-mcp-audio-results-20261211/packages.json)

MCP 目录故障与工作进程的跨请求存活已通过双程序实测。真实终止测试服务自己的 MCP 子进程后，官方 SDK 收到 503。远端目录报错返回 502，健康目录缺少指定工具返回 400。两个模型进程都在故障后完成实际录音转写与普通 Chat。通过的租约有 2 次启动、9 个业务请求、107 次 NVML 采样。首次因夹具未定位到子进程而中止的 1 个请求另有记录。[设备记录](evidence/serve-mcp-audio-results-20261211/catalog-worker.json)

四版 Python SDK 和两版 Node SDK 已通过 MCP 音频回放。六版均能从两次工具结果还原原始音频，保留续聊关联并读取输入计数 381。损坏音频返回 502，后续普通 Chat 仍返回 42。共 36 次本机 HTTP 请求。[逐版本记录](evidence/serve-mcp-audio-results-20261211/sdk-audio.json)

MCP 音频的六份实机 JSON 回包已可离线复核。校验程序从公开工具结果解出 WAV 和 MP3，逐项核对音频摘要、续聊关联、输入计数、损坏音频错误及故障后的 Chat 回答。[回包校验](evidence/serve-mcp-audio-results-20261211/verify_replies.py)

MCP 会话修复已分别应用到通过配额验收的主程序与独立回退源码。回退源码从公开祖先和 69,635 字节的增量独立还原，全部 1,124 个构建输入逐文件匹配。两份候选均已构建，设备短验仍在等待发行租约。 [回退源码核验](evidence/serve-mcp-audio-results-20261211/worker-fallback.json)

MCP 跨请求会话的工作进程在创建它的 HTTP 线程退出时可能被 Linux 终止。已为长连接会话保留创建线程，关闭会话时一起回收。Thor 的 CPU 内核对照已复现父线程退出信号，真实 MCP 跨请求对照和双包仍待验收。

Responses 显式选择 MCP 工具时，候选会保留目录读取的故障类型。远端 JSON-RPC 错误映射为 502，本地工作进程失效映射为 503；成功读取目录后发现工具不存在仍返回 400。构建已完成，这项变更的设备短验等待上一项发行释放租约。

Responses 已用原生 ASR 转写 MCP 返回的 WAV 和 MP3。Thor 上两种格式与续聊均返回录音原句，续聊和输入计数共新增 0 次远端调用。损坏音频返回 502，同一进程随后回答 42。26 项 CPU 检查通过。候选等待发行。实机还发现工作进程故障被显示为工具选择错误，已留存原始失败。[实机与 CPU 记录](evidence/serve-mcp-audio-results-20261211/acceptance.json)

ChatKit 反馈接口已在 Thor 的 CPU 构建中按浏览器历史的可见范围筛选条目。客户端可用内部条目的游标继续翻页，并给下一页的可见消息提交反馈。以该游标投票时返回 HTTP 404，包含不可见条目的批次整批撤销。设备登记见 rev760。 [针对性验证](evidence/serve-chatkit-feedback-visibility-20261211/cpu.json)

Thor 已登记 rev748。主包和独立回退包都支持 ChatKit 浏览器历史大页。两份包都通过受管服务发起 read_release，回填后准确回答当时的登记号 746。浏览器用 101 条页长读回原来的三条记录，管理 SDK 得到相同 ID，跨客户查询返回 404。登记保持停止意图，复核了 13 份客户与恢复状态，模型启动 0 次。从公开主线祖先还原的独立回退源码，其 1,124 个输入与已验收二进制记录逐项一致。 [发行与操作入口](evidence/serve-chatkit-history-pages-20261211/issued.json) [实际工具回包](evidence/serve-chatkit-history-pages-20261211/managed.json) [回退源码还原记录](evidence/serve-chatkit-history-pages-20261211/fallback-source.json)

PR #425 的丢回执用例已改用事务日志精确触发取消。原检查的普通检索也受 250 毫秒超时影响。Thor 上 4 项针对性用例通过，确认原响应已提交、回执仍记为未知，回收旧子进程后可读回原终态。发行运行代码沿用已验收的双包。[失败现场与复验](evidence/serve-client-rate-headers-20261211/lost-receipt-ci.json)

主包与独立回退包都通过了随包配额与工具调用验收。每份程序经正常服务入口实际执行一次 `read_release`，回填后给出当时的发行号 746。限流客户的流式请求完成后按实际 207 token 结算，再次生成返回 429，另一客户仍可查询模型。两包共 22 个 HTTP 请求、6 次生成，结束时子进程、端口及 GPU 均已释放。 [托管请求与回包](evidence/serve-client-rate-headers-20261211/managed.json) · [首轮探针错误及清理](evidence/serve-client-rate-headers-20261211/managed-harness.json)

配额候选的主包与独立回退包均已封装。两份程序各实测默认和轻量容量，四份记录都能还原前驱。两份随包网关从保留的 86 个宿主源码文件重建，只更新了响应转发文件，二进制与实际 TLS 验证一致。两种轻量配置各完成一次真实生成。 [容量与回退](evidence/serve-client-rate-headers-20261211/packages.json) · [四组实测](evidence/serve-client-rate-headers-20261211/native-capacity.json)

客户端 RPM、TPM 反馈已通过 Thor 上两份原生程序的 TLS 实测。客户 alpha 开始流式生成时余量为 3,799 token，结算后升至 3,887。其下一次推理收到 429，客户 beta 仍有自己的 6,000 token，并成功生成。两次模型启动共 12 次公开请求、4 次生成，设备保持 rev746。 [逐请求记录](evidence/serve-client-rate-headers-20261211/native-tls.json)

已在 Thor 的 CPU 上验证客户端分钟配额响应头。固定长度响应返回结算后的余量，SSE 响应头计入在途预留。四版 Python SDK、两版 Node SDK 在旧版和候选上各发 18 次 HTTP 请求，均读到预期的模型列表和 429；只有候选给出了该客户的额度。8 项服务检查与 15 项原生网关检查通过。 [HTTP 对照](evidence/serve-client-rate-headers-20261211/sdk-http.json) · [CPU 验证](evidence/serve-client-rate-headers-20261211/cpu.json)

已修复 PR #424 的向量检索测试故障。上一个对象子进程尚待回收时，下一组夹具会在首次写入前有界等待。Thor 上 44 项 CPU 用例均通过，涵盖原 CI 的 40 个失败用例和真实子进程延迟回收。主包与独立回退包各自的 1,124 个构建输入均未变。 [测试记录](evidence/serve-chatkit-history-pages-20261211/vector-fixture.json)

独立回退程序的源码已从只含公开主线祖先的 Git 仓库还原。还原出的 1,124 个源码输入与回退程序的构建记录逐项匹配。主包与回退包所用容量校验器的摘要已同步到服务审计清单，1,426 个源码锚点和 41 项反例检查通过。 [还原记录](evidence/serve-chatkit-history-pages-20261211/fallback-source.json) [容量资格](evidence/serve-chatkit-history-pages-20261211/packages.json)

主包和独立回退包已用各自的 `q4t service run` 实际启动。两个模型都发起 `read_release`，在工具按原 ID 回填后返回严格 JSON `{"revision":746}`。浏览器以 101 为页长读到用户、工具和助手三项，Node 6.34 与 7.47 的管理接口读到相同 ID，另一客户均收到 404。共启动 2 次、生成 4 次、发出 14 个公开请求；关停后模型、网关和租约已释放。四份容量记录各自能还原前驱。首轮封包暴露的独立 application schema 不一致已修正，两份包均已重新核对。[托管业务回执](evidence/serve-chatkit-history-pages-20261211/managed.json) [双包声明与容量证据](evidence/serve-chatkit-history-pages-20261211/packages.json)

ChatKit 关闭 MTP 的轻量档已在主程序和独立回退程序上用原生 TLS 核对历史大页、游标、管理端 100 条上限及跨客户读取。两份程序的确定性 Responses 都从真实项目记录答出 746。默认采样的同一签发请求曾在主程序及回退程序各返回一次明确拒答，主程序复验答对。回退程序还实际发起一次 `read_release`，回填后答出 746，并按原 ID 读回用户、工具和助手三项。时钟提示的五组同种子对照均答对，沿用现有提示。两份轻量程序均以当时的设备登记 rev746 为查询基准。[原始拒答、分页和工具回执](evidence/serve-chatkit-history-pages-20261211/light.json)

双包的 ChatKit 真实历史短验已通过。主程序和独立回退程序各通过原生 TLS 建立一个线程，从项目发行记录返回 746，再通过浏览器 101 条大页、最大安全整数页长和管理 SDK 读回原来的消息 ID。两次模型启动共 24 个业务请求、2 次能力查询；76 次 NVML 查询覆盖整个租约。结束时两个测试进程退出，GPU 空闲。 [设备回包](evidence/serve-chatkit-history-pages-20261211/device.json)

ChatKit 浏览器历史查询已按官方服务的实际回包修复。请求 101 条可到达存储层，两类内部记录在分页后过滤，整页过滤为空时仍返回可续读的游标。管理 API 保留 100 条上限，并以可见记录的 ID 续页。5 项原生 CPU 检查、8 项公开声明检查及 9 组官方服务对照已通过。 [原生 HTTP 对照](evidence/serve-chatkit-history-pages-20261211/receipt.json)

已按主线源码重新计算公开输入合同中的五个 SHA-256，涉及会话状态、Responses 处理与 Python、Node 聊天示例。重新生成后核对了每个文件的 Git 内容，规则与字段未改动。 [输入语义来源](serve-input-semantics-v1.json)

Thor 已登记 rev746。主服务包与独立回退包各用随包读取器取回两份真实的持久结果。已完成的工具响应在最后一帧之后返回空流，随后一次 GET 读回相同调用和用量。另一项正在运行的作业由实际取消接口终止，一次 GET 读回原取消资源。两个服务共 14 条 HTTP 请求，设备登记期间模型启动 0 次。 [实机请求](evidence/serve-responses-stored-terminal-20261211/packaged-lookup.json) · [发行与长稳入口](evidence/serve-responses-stored-terminal-20261211/issued.json)

候选主包与独立回退包均已通过客户端终态回读短验。每包执行一次真实工具调用和一次后台取消，随包客户端按原 ID 读回持久结果，保留工具参数、用量和事件序号。两包共启动模型 2 次，发出 14 条 HTTP 请求，严格设备租约记录 407 次采样。[实机请求与租约](evidence/serve-responses-stored-terminal-20261211/packaged-lookup.json)

已修复 Responses 客户端验收工具的一处误报。此前 Python 开启优化时，空 SDK 清单也能生成成功回执。现在优化模式和缺少指定 SDK 的清单都会在启动夹具前报错。复核了原始失败和两条新反例，已有六版 SDK 的 126 条 HTTP 回执可按摘要查阅。[误报复现与修复验证](evidence/serve-responses-stored-terminal-20261211/audit-guard.json)

已生成可独立安装的 Responses 客户端归档。解出的读取器在六版 SDK 下完成 126 次原生 HTTP 查询，结果逐条与源码相同。前一版独立包可按摘要回退。 [分发记录](evidence/serve-responses-stored-terminal-20261211/standalone.json)

Responses 的 Python 同步、异步与 Node 读取器可以在取消或空续读后，按原 ID 查询一次持久终态。六个官方 SDK 的 18 种调用组合通过原生 CPU 读取接口完成 126 次 GET，均保留完整结果、用量及最后收到的序号。跨客户查询均返回原 SDK 的 404。rev744 已发行的客户端可手动查询，源码新增了可选回调。 [兼容矩阵与请求回执](evidence/serve-responses-stored-terminal-20261211/stored-lookup.json)

rev744 的主包与独立回退包已分别完成真实工具回填。两个后台响应都在序号 2 后断流，从序号 3 取回原调用，然后实际读取设备发行号，使用原调用 ID 和响应 ID 提交结果。两个最终回答都是 744，独立 GET 取回相同的输出和用量。共 2 次模型启动、10 条 HTTP 请求、324 次严格 NVML 采样。此前两次主包中断仍保留。 [原始请求及验收回执](evidence/serve-responses-stored-terminal-20261211/followthrough.json)

rev744 登记后的两轮实机工具回填均在首条 HTTP 请求前遇到严格租约的 NVML 进程采样超时。每轮启动一个主包模型，测试进程、端口和锁均已清理。随后两份程序在独立严格租约中完成了真实回填。 [两次租约及客户端回包](evidence/serve-responses-stream-recovery-20261210/followthrough-attempts.json)

Thor 已登记 rev744。主包和独立回退包随附的 Responses 客户端均从实际 HTTP 断流中续读了原工具调用。每包一次后台创建、一次按原 ID 续读、一次持久结果核对，共六条请求。设备登记期间模型启动 0 次，13 份客户与恢复状态复核通过。 [随包实测](evidence/serve-responses-stream-recovery-20261210/packaged.json) · [发行与长稳交接](evidence/serve-responses-stream-recovery-20261210/issued.json)

Responses 续读客户端已通过四种来源的相同回放。源码、独立归档、候选主包和独立回退包各完成 140 次 HTTP 交换。两份新服务包的原生程序分别与 rev742 的对应程序逐字节相同，均通过本包的停止态检查。 [分发与回退摘要](evidence/serve-responses-stream-recovery-20261210/distribution.json)

Thor 的 rev742 主程序和独立回退程序已验证真实后台工具调用的断流恢复。两次创建各自返回了原来的工具调用 ID 和参数，独立 GET 读回相同的持久输出和用量。首次回退启动的严格 NVML 采样超时，未发业务请求；清理后在新租约通过回退短验。两项服务均已正常停止。 [六条 HTTP 请求与三次启动记录](evidence/serve-responses-stream-recovery-20261210/native.json)

Responses 的 Python 和 Node 客户端现能在断连或写入结果未知时保留原响应 ID 与连续事件序号。六个官方 SDK 版本的 20 种调用组合各创建一次工具响应，在 TCP 断流后各发一次 GET，均取回了原工具调用、参数和用量。另有 20 次原始错误回包保留了错误前的序号。样本来自 Thor 留存的原生响应，验证使用本机 HTTP 回放。 [SDK 用法](SDK_METHOD_COMPATIBILITY.md#按原响应-id-恢复中断的流) · [逐版本回执](evidence/serve-responses-stream-recovery-20261210/http.json)

Thor 的 rev742 随包 WebRTC 进程已通过三种软件编码的双向音频和数据通道验收。在相机服务和 jtop 已停用的设备上，独立验收入口在仅有回环网卡的网络空间中完成 Opus、PCMU 和 PCMA 传输。每种编码的两个方向均至少收到 28,288 个解码采样，数据通道关闭后音频继续传送。 [随包媒体回执](evidence/serve-webrtc-fixture-discovery-20261210/acceptance.json)

Thor 上的独立 WebRTC 音频验收现使用私有 GStreamer 注册表。选择 PCMA 时，夹具只加入 A-law 和错误握手用到的 Opus。用普通视频测试插件复现了旧入口扫描无关模块的行为。五项定向 CPU 回归通过，涵盖用户目录优先级、跳过无权限的插件、显式空路径，以及调用方注册表为空或冻结的情形。 [回归用例](../tools/serve_live/test_webrtc_fixture_discovery.py)

Thor 已登记 rev742 的 ChatKit 中断修复及其独立回退程序。两个受管服务各调用一次 read_release，在只规定整数字段的 Agent JSON Schema 下，均答出工具读取的设备发行号 738。四组默认容量的自由文本仅一组符合单整数要求，受管回退程序原自由文本检查也失败，原始结果已保留。两个程序各自通过运行中超时、主动停止与跨客户隔离实测。设备登记期间模型启动数为零。 [设备发行回执](evidence/serve-chatkit-browser-deadline-20261209/issued.json) · [真实请求](evidence/serve-chatkit-browser-deadline-20261209/managed.json)

Thor 已登记 rev740。主程序的两个容量档和独立回退程序的主容量档均通过真实 ChatKit 工具回填。主包和回退包也各从随包服务入口执行一次 read_release，五次回答均为查询时的设备登记号 736。两个随包服务均隔离了其他客户的历史，并在同一代模型内完成回填。登记时设备保持停止意图。 [设备发行回执](evidence/serve-chatkit-content-terminal-20261209/issued.json) · [真实请求](evidence/serve-chatkit-content-terminal-20261209/managed.json)

Responses 文件快照的回执丢失用例已在 Thor 上复现并修正。旧用例给每次写盘只留 250 毫秒，健康写入延迟 450 毫秒就会提前进入故障路径。修复后，11 项相关 CPU 用例通过，两处慢写入均保留两个数据块、一个快照及指向该快照的持有记录。注入真实写盘错误仍会使验收失败。[复现与验证记录](log/2026-12-10.md)

受管监控的 CPU 测试现由子进程等待公开快照中的恢复计数。旧夹具在监控交付延迟 350 毫秒时可复现提前退出。修复后监控能在同一子进程运行期间记录故障和恢复，持续故障仍会在时限内令测试失败。 [针对性测试](../tools/serve_service/test_telemetry.py)

两份 ChatKit 封包均通过随包服务的结构化工具查询。主包和独立回退包各调用一次 `read_release`，均回答 `{"revision":738}`，与工具实际读取的设备登记一致。Agent 的 JSON Schema 仅规定一个必填整数字段，答案由工具提供。浏览器与官方 SDK 均读回相同的客户历史，跨客户读取返回 404。 在单独的自由文本验收中，四个默认容量组合仅 1 个严格回答单个整数。受管回退包的自由文本还夹带字面量 `</q4t_reasoning>`，随后按原条件停止，未启动该次主包。原生 Responses 增量、浏览器终态与保存的历史均可复现这些输出。 [结构化查询](evidence/serve-chatkit-browser-deadline-20261209/managed.json) · [四组自由文本](evidence/serve-chatkit-browser-deadline-20261209/qualified-tools.json) · [受管自由文本原始失败](evidence/serve-chatkit-browser-deadline-20261209/managed-plain-failure.json)

ChatKit 主程序和独立回退程序各在 Thor 上启动一次。浏览器请求在作业运行后超时，两份程序均于 5.004 秒收到终态。在另一条作业运行时向该进程发送 SIGTERM，两边也都收到完整终态。四次终态都禁止自动重试，四个持久作业均已取消。每个进程在超时后仍能服务原客户，独立 Chat 分别返回提示所引的设备登记号 736、738，另一客户读取作业均为 404。合计 16 个公开 HTTPS 请求、6 次推理，87 个浏览器事件全部通过官方 ChatKit 类型检查。5 秒是本次注入的请求期限。 [浏览器实机回执](evidence/serve-chatkit-browser-deadline-20261209/device.json) [原始 HTTP 响应](evidence/serve-chatkit-browser-deadline-20261209/device-http.tar.gz)

Thor 已登记 rev738，主包和独立回退包均支持按请求读取网页检索图片。四次实际检索读出的发行号均为当时的 732。随包网关对可选网页来源缺失返回 503，随后两份程序都在同一模型进程回答 42。设备保留停止意图。 [设备发行回执](evidence/serve-web-search-image-results-20261209/issued.json) · [真实请求](evidence/serve-web-search-image-results-20261209/managed.json)

ChatKit 浏览器请求在作业已接收后超时或遇到服务停止时，会在仍可写的连接上返回一次终态，并提示先查看线程。已发送响应头时使用 ChatKit SSE 错误，尚未发送响应头时使用禁止自动重试的 HTTP 错误。Thor 的 9 项 CPU 检查全部通过。回环 TCP 对照保留了旧版两次截断，修复版两次都在原连接完成了下一条请求。同一客户的排队作业正常完成，原作业取消并归还配额。此项为接入层源码验收，设备发行状态另行登记。 [原始 HTTP 帧、作业状态与复核程序](evidence/serve-chatkit-browser-deadline-20261209/observations.json)

ChatKit 浏览器超时修复已同步到服务审计清单。1,426 份源码记录和 41 项反例检查通过，9 项定向测试对应的服务与测试源码摘要保持一致。 [审计检查器](../tools/serve_audit/check_inventory.py)

两份 ChatKit 封包从各自的 `q4t service run` 入口完成了实际工具回填。主包和回退包各启动一次模型，各用原调用 ID 回填设备登记号 736；本客户历史与最终答案一致，异客户读取均返回 404。14 条 HTTP 请求和 4 次生成完成后，两个服务正常停止，端口与 GPU 均已释放。 [封包业务与清理证据](evidence/serve-chatkit-content-terminal-20261209/managed.json)

服务审计清单现已绑定 ChatKit 主包和回退包实际使用的容量验收读取器。Thor 上对 1,426 份源码和 41 项清单反例的检查均已通过。 [服务审计清单](../tools/serve_audit/inventory.json)

ChatKit 已在 Thor 完成三组真实工具回填。主程序的主容量和轻量档、独立回退程序的主容量档均由模型请求 `read_release`，客户端查询设备登记后按原调用 ID 回填，最终回答均为 736。21 次客户 HTTPS 请求和 3 次能力读取通过，两个 Node SDK 读到一致的历史，异客户读取均返回 404。39 帧通过官方 ChatKit 类型检查，其中 21 个助手消息帧与官方转换器逐项一致。主包与独立回退包均已封装，四份容量记录可复核；回退轻量档沿用已验收的 734 引用查询。设备切换单独登记。 [工具往返](evidence/serve-chatkit-content-terminal-20261209/qualified-tools.json) · [封包身份](evidence/serve-chatkit-content-terminal-20261209/packages.json)

ChatKit 默认配置的同一条项目记录查询出现了两种结果。主程序轻量档回答 734，独立回退程序主容量档返回拒答，两个程序都正常退出。回放原始浏览器流和已保存的 Responses 事件，确认最终文本逐字相同。普通回答的 7 帧与官方 ChatKit 转换器完全一致。拒答时 q4t 还发送了 181 个文本增量和一次内容段结束事件，两端的最终消息相同。两次请求均为温度 1，未指定种子，程序和 MTP 配置也不同。本次默认容量验收仍记失败，发行前待核对真实工具回填。 [原始回包与复核结果](evidence/serve-chatkit-content-terminal-20261209/default-attempt.json)

Thor 已登记 rev736。主包和独立回退包的随包服务各执行一次 Python，读出实测时的设备发行号 732。20 个客户端请求验证了即时输出、按 ID 查询、SSE 重放和跨客户隔离。两个服务均正常停止。 [随包服务原始回包](evidence/serve-responses-interpreter-visibility-20261209/managed.json) · [设备发行与回退](evidence/serve-responses-interpreter-visibility-20261209/issued.json)

音频测试夹具的 GStreamer 版本查询和编码现在都使用夹具自己的插件目录和注册表。Thor 上用一个普通 CPU 插件复现了旧版版本查询扫描调用方目录和写入其注册表的行为。修复后，七种压缩格式及 Chat 音频夹具均成功生成，调用方注册表未被创建。相机和 jtop 在验证前后均已停用，风扇控制持续运行。 [定向回归](../tools/native_asr/test_codec_fixtures.py)

主程序和独立回退程序各通过原生 TLS 检索了设备的项目记录，均答出实际发行号 734。两条浏览器 SSE 各含 42 个助手消息事件，逐项匹配官方转换器。两版 Node SDK 都从历史消息读回同一条引用，跨客户读取返回 404。 [原始 HTTP 与逐事件对照](evidence/serve-chatkit-content-terminal-20261209/business.json) 两次模型启动，12 条应用请求。设备默认包仍待登记。 [此前六条实际记录](evidence/serve-chatkit-content-terminal-20261209/terminal.json)

Thor 已登记 rev734 的 Responses 终态读取器。主包和独立回退包各完成一次项目记录工具调用，Python 取得调用参数，Node 从工具回填读回实测时的发行号 728，随后按响应 ID 读回相同输出。 [跨语言实机记录](evidence/serve-responses-terminal-readers-20261209/business.json) · [发行与回退](evidence/serve-responses-terminal-readers-20261209/issued.json)

网页检索图片结果的类型校验已与当前 Responses 数据结构同步。Thor 上用 OpenAI Node SDK 7.47.0 和 TypeScript 5.9.3 两次生成相同夹具，原有 659 个用例逐项保留。新增 6 个反例覆盖输入、输出和会话历史中的缺失来源页与非整数宽度。原生校验与 665 项客户端或 HTTP 合同全部吻合。 [原失败与修复复核](evidence/serve-web-search-image-results-20261209/shape-oracle.json)

网页图片检索的主包与独立回退包已通过实际服务入口短验。两包都能导入先前真实检索的结果，按客户选择隐藏或返回图片，跨客户读取返回 404。默认未配置网页来源时，两包都只在该搜索请求返回 503，同一模型随后回答 42。托管入口共 14 次 HTTP 请求、2 次模型启动，设备登记待交接。 [默认入口与服务回包](evidence/serve-web-search-image-results-20261209/managed.json) · [两份封包的来源与校验](evidence/serve-web-search-image-results-20261209/packages.json)

主程序和独立回退程序都通过原生 TLS 检索了按 Thor 实际登记生成的项目页面，取回真实测试图片的 URL、页址与说明，并回答发行号 732。四个程序与容量组合共启动 4 次模型、完成 28 个 HTTPS 请求，每次跨客户读取均返回 404。默认读取隐藏图片，后续显式读取、会话历史和 SSE 重放均可取回。读取历史期间来源站未收到重复访问。六版官方 SDK 另对原始 SSE 完成 24 次回放、逐字段核对 384 帧。设备默认包待登记。 [原始 HTTPS 回包与六版 SDK](evidence/serve-web-search-image-results-20261209/business.json) · [两档容量记录](evidence/serve-web-search-image-results-20261209/additional-capacities.json)

Responses 网页检索的图片现在由每次读取的 `include` 决定。授权客户可在创建、按 ID 查询、SSE 重放及会话历史中取得实际检索到的图片 URL、来源页与已有说明。Thor 上 20 项定向 CPU 检查通过，六版官方 SDK 用 12 次本机 HTTP 回放逐字段核对了 180 帧。本阶段模型启动为零，设备发行待验。 [旧版复现、原始回包与 SDK 实测](evidence/serve-web-search-image-results-20261209/source.json)

合并可选 MCP 目录故障和代码解释器的原始事件后，六版 SDK 的 354 个对照项中，59 种事件有 44 种保留直接 SSE、49 种有实测记录。10 种仍缺实测回包。 [累计事件矩阵](evidence/serve-responses-interpreter-visibility-20261209/events/combined.csv) · [来源与缺项](evidence/serve-responses-interpreter-visibility-20261209/events/combined.json)

Thor 已登记 rev732。主包与独立回退包各遇到一次可选 MCP 工具目录读取失败。两个 Responses 请求都结束并保留失败详情，随后同一模型进程均通过 Chat 回答 42。六版 SDK 已读到 49/59 种标准事件。 [实机回包和 SDK 对照](evidence/serve-optional-mcp-isolation-20261209/business.json) · [发行记录](evidence/serve-optional-mcp-isolation-20261209/issued.json)

两份原生服务的代码解释器流已由四版 Python 和两版 Node SDK 逐字段复读。12 次本机 HTTP 回放共读 216 帧，验证了代码分片、执行状态、终态日志选择和调用 ID。59 种标准事件中，有原始 SSE 字节的从 38 种增至 43 种。连同既有 SDK 捕获和服务日志，已有任一实测证据的仍为 48 种。 [事件矩阵与实测范围](evidence/serve-responses-interpreter-visibility-20261209/events/receipt.json)

主包和独立回退包已封装解释器日志修复。每包的发行校验器核对两档实机容量记录、13 个客户端文件和 38 份第三方许可文件，并拒绝 40 组篡改或缺证输入。回退主配置首次因内存不足而退出的原记录可随成功重验一并核查。 [封包与容量凭据](evidence/serve-responses-interpreter-visibility-20261209/packages.json)

解释器日志的选择已在 Thor 实机通过。主程序和独立回退程序各从上传的发行记录查到 730。4 次生成、30 个客户端 HTTP 请求覆盖即时 JSON、SSE、按 ID 查询和重放，默认日志为 `null`，显式读取取得 `730\n`，跨客户读取两次均为 404。另外两组容量配置各通过一次查询，四组累计 6 次生成、50 个客户端请求。回退主配置首次启动时可用内存低于准入要求，随后仅重验该配置并通过。设备默认版本待登记。 [追加容量与原始准入结果](evidence/serve-responses-interpreter-visibility-20261209/additional-capacities.json) [实机响应与回读](evidence/serve-responses-interpreter-visibility-20261209/business.json) · [两份程序与回退源码](evidence/serve-responses-interpreter-visibility-20261209/native.json)

Responses 代码解释器现在按每次请求的 `include` 返回运行日志。已在旧版复现默认 SSE 返回 Python 打印结果，修复后正常执行与 Python 异常在即时 JSON、SSE 及按 ID 重读中都遵循调用方选择。有权读取响应的客户端可稍后显式取回完整日志。Thor 上 7 项定向 CPU 检查通过，原生 HTTP 业务与设备登记待验。 [复现与定向验证](evidence/serve-responses-interpreter-visibility-20261209/source.json)

Thor 已登记 rev730。主包和独立回退包均用随包客户端读取了预算耗尽时的 JSON 和 SSE，四个截断响应均未执行工具。两次正常工具调用均查到发行记录 722，模型随后按记录作答。登记启动模型 0 次，13 份客户与恢复状态通过复核。 [实际发行与回退](evidence/serve-chat-tool-budget-20261209/issued.json)

主包与独立回退包均完成了跨 SDK 的项目发行记录查询。每包由 Python 接收工具调用，Node 回填真实记录并读回发行号 728，随后按响应 ID 取回相同的完整输出。两包共启动 2 次模型、执行 6 个 HTTP 请求，读取器随设备默认包的登记仍待完成。 [实机请求与结果](evidence/serve-responses-terminal-readers-20261209/business.json)

Responses 客户端可从成功、失败和截断流取回原始终态，也能在写入结果未知时保留错误码和取回提示。四版 Python 和两版 Node 通过 80 次本机 HTTP 回放，模型启动 0 次。另从主包、独立回退包、可单独分发的客户端各执行 80 次同样的回放。四组结果逐字节一致。独立包已可使用，设备默认包登记另行记录。 [终态与错误](evidence/serve-responses-terminal-readers-20261209/receipt.json) · [分发与校验](evidence/serve-responses-terminal-readers-20261209/distribution.json)

Thor 已登记 rev728 的随包 Chat 客户端。主包和独立回退包各通过默认流完成真实工具调用并答出资料中的发行号。两包均核对了四个请求的用量结算。登记时模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-chat-optional-usage-20261209/issued.json)

历史 Responses 读取器已补齐两种情况。Python 2.8.1 可以严格解析命名空间工具，2.8.1 和 2.33.0 可以读取省略函数名的参数结束事件。四版 SDK 已通过 16 次 HTTP 回放。发行包登记仍待完成。 [SDK 与原始记录](evidence/serve-historical-event-types-20261209/receipt.json)

Responses 客户端已补齐命令分片、跨版本缓存保留值及历史 MCP 错误的类型读取。增量复用了两条已验收的完整 Thor 记录，覆盖率累计为 48/59 种标准事件。四版 Python 对全部 73 帧通过严格校验。两份封包中的读取器也分别复读三条原始记录，共 24 个本机 HTTP 请求。设备登记待交接，11 种事件仍缺实际回包。[读取说明](SDK_STREAM_COMPATIBILITY.md#工具事件与跨版本历史回放)

Responses 已有 59 种事件与六版官方 SDK 的逐项对照。12 条实机记录经 72 个本机 SDK 请求读到 44 种事件。两版旧 Python SDK 将压缩进度构造成音频事件，修复后的项目读取器在四版 Python 中均保留正确类型及终态压缩项。主包和独立回退包中的读取器各通过四版 Python 的原始 SSE 复核，设备发行登记仍待交接。[逐事件兼容说明](SDK_STREAM_COMPATIBILITY.md#responses-压缩进度与逐事件验证)

Thor 已登记 rev726 的 ChatKit 动态组件与通知标题修复。主包和独立回退包均保留了管理记录原文，浏览器端按官方模板输出，真实 Chat 均回答 42。登记时模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-chatkit-widget-serialization-20261209/issued.json)

rev724 实机在 67 个输出 token 时返回正常工具调用，预算降至 66 时仍返回完整参数和 `length`。Python 读取 JSON、Node 读取 SSE，均保留该调用且执行次数为零。正常调用读出项目发行号 722，模型按工具结果续答。主包与独立回退包的客户端安装各通过 10 次原始响应回放。 当前验证覆盖源码与两份客户端安装，设备默认版本另行登记。 [五条实机请求与回放](evidence/serve-chat-tool-budget-20261209/business.json)

主包和独立回退包各从标准 Chat 流读到 42 和一次真实工具调用。客户端执行项目资料查询后，两包均从工具回填答出发行号 722。每包四个请求都按实际 token 结算，显式请求用量的响应与账本逐 token 相符，另一客户用量为零。 两次模型启动、八次 Chat，设备登记待完成。 [原始请求、回答与结算](evidence/serve-chat-optional-usage-20261209/business.json)

随包 Chat 读取器已进入主包和独立回退包。两份封包各用七种客户端入口重放 56 次 HTTP，与此前的两份客户端安装逐项得到相同结果。两轮共 224 次，其中 112 次按预期拒绝损坏或不完整的响应。 设备上的模型业务短验待完成。 [两份封包与读取器](evidence/serve-chat-optional-usage-20261209/sealed.json)

标准 Chat 流可以省略用量。随包 Python 和 Node 客户端按请求中的 `include_usage` 验证终态，未返回用量时给调用方保留空值。两份独立安装各校验 10 个客户端文件，使用真实的两项工具调用、文本及语音回包构造了 112 次 HTTP 回放，含 56 次预期拒绝。项目端实际默认流的设备短验与登记待完成。 [客户端安装与 HTTP 回放](evidence/serve-chat-optional-usage-20261209/installed.json)

Thor 已登记 rev724 的监护器停止修复。主包和独立回退包均通过真实 Chat 和首次停止确认；登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-guardian-stop-cleanup-20261209/issued.json)

冷启动与长稳准备已在 Thor 的同一封存包通过。输入缺失时会在创建私有服务前返回，补齐后可重试原路径。长稳先保存状态查询及停止命令，再发布计划。用户入口核对 751 份输入，保留 24 小时计划与 25 组语音任务。管理员也核对了冷启动的 746 份输入。42 项普通 CPU 检查与 2 项管理员检查通过。本轮预检启动模型 0 次，真实冷启动和 24 小时运行均待实跑。 [两种操作入口](evidence/serve-cold-plan-inputs-20261209/day-and-cold.json) · [原始工具请求与旧版失败](evidence/serve-cold-plan-inputs-20261209/preflight.json)

动态组件与可选通知通过两份真实服务验收。两份程序在主容量与轻量容量共完成 48 次客户端请求，两份封包从默认入口另完成 24 次。6 次真实 Chat 均回答 42，签名动作按实际发行记录 720 填充组件。6 组管理接口保留原始 JSON，其他客户读取均返回 404。官方 ChatKit 序列化器逐字段核对了 138 个浏览器对象。自定义动作覆盖省略、空值、空字符串与非空字符串四种通知标题。 [原始响应与回执](evidence/serve-chatkit-widget-serialization-20261209/business.json) · [两份封包](evidence/serve-chatkit-widget-serialization-20261209/packages.json)

Thor 已登记 rev722 。主包与独立回退包的 ChatKit 默认入口均查到发行号 510，回填实际提交的表单值，并通过跨客户隔离检查。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行与回退](evidence/serve-chatkit-workflow-browser-20261208/issued.json)

ChatKit 浏览器的动态组件已按官方模板序列化规则处理空值。新建组件、流式局部更新、同步结果和历史读取均保留非空扩展字段。管理接口和后续动作仍能读到原始 JSON。Thor 的 CPU 会话入口产生 5 份 HTTP 响应，官方 SDK 核对了其中 9 个对象。主程序与独立回退程序均已按生产配置构建，两个程序各有 1,124 个协议输入，均只有 5 个文件相对其前代改变。离线恢复了回退来源的 10 个提交。两包已完成模型业务，等待设备登记。 [构建与回退来源](evidence/serve-chatkit-widget-serialization-20261209/native-pair.json) [参考输入、回执和反例](evidence/serve-chatkit-widget-serialization-20261209/targeted.json)

监护器从可以清理子进程时开始计算停止宽限期。Thor 的 CPU 用例复现了旧版误报，也验证了子进程收到 TERM 后超期仍存活时会拒绝确认。修复后的主包和独立回退包各启动一次，各通过原生网关完成一条 Chat。主包私有日志延迟 526 毫秒，回退包使用普通停止命令，两者第一次停止回执均确认清理完成。两包均已封存，等待源码检查及前一项发行登记。 [CPU 复现和反例](evidence/serve-guardian-stop-cleanup-20261209/targeted.json) · [双包设备短验](evidence/serve-guardian-stop-cleanup-20261209/managed.json)

本次工作流与表单的两份封包均在通知标题修复前构建。合并两项源码后，10 项针对性 CPU 检查通过，已核对实际使用的合并测试文件和运行时源码树。自定义动作通知省略空标题的行为仍待在发行包中验证。 [源码与封包身份](evidence/serve-chatkit-workflow-browser-20261208/forms-notice-source-integration.json)

ChatKit 工作流与表单在主程序、独立回退程序的两档容量共执行 144 条业务请求，两份托管包通过各自的默认入口再执行 72 条。每组都用严格 JSON 对象返回工具实际读到的发行号 510，保留了用户提交的表单值和原始管理记录，独立 Chat 均答 42。 物理登记待发布。 [容量业务](evidence/serve-chatkit-workflow-browser-20261208/forms-native.json) · [默认服务](evidence/serve-chatkit-workflow-browser-20261208/forms-managed.json) · [主包和回退包](evidence/serve-chatkit-workflow-browser-20261208/forms-packages.json)

独立诊断程序在主容量下完成一次真实工具发起请求。加载 MTP 时，一次 1,600 MiB 的 cudaMalloc 耗时 1.838 秒。按模型张量头与源码中两次相邻分配的尺寸和顺序，该调用对应 512 个专家的 BF16 下投影权重。7 次采样在该调用期间观察到 NVML 等待 NVIDIA 资源管理器读锁，其中一次同时采到模型线程直接规整内存。首请求期间一次 6,524,928 字节的异步分配也与一次读锁等待重合。46 次 NVML 查询全部成功，最慢 1.762 秒。前两次超时的持锁方仍待定位，设备继续使用 rev720。 [调用区间、内核栈与真实响应](evidence/serve-chatkit-workflow-browser-20261208/fallback-allocator-observation.json)

用实际首请求的三份持久记录分别调用主程序和回退程序的提示构造代码，六次均得到同一段 2,525 字节的提示。两个可执行文件的摘要不同。逐一对照 35 个 SM110a 镜像，其中 231 段指令和 238 段常量在对应镜像中的字节集合相同。该差分未定位 NVML 等待的锁持有者。 [首请求与两套实际程序的 CPU 差分](evidence/serve-chatkit-workflow-browser-20261208/forms-first-request-program-comparison.json)

主程序已在主、轻两档通过结构化工作流实测。两档从同一个真实工具结果生成整数对象 {"publication_revision":510}，浏览器 SSE、管理页面、持久化 Responses 终态逐字节一致。两个表单分别读回 65255、49464。72 条客户请求、110 个浏览器对象、48 次管理 SDK 读回和 251 次 NVML 查询通过。 独立回退程序两次主配置启动均已就绪，首条工作流处理期间，NVML 计算进程查询都超过 5 秒。第二次的超时窗口内，监控进程有 5 次采样明确等在 NVIDIA 资源管理器读锁上。该次诊断器没有读出多行 JSON 中的模型 PID，未取得模型栈；修正的读法已用三组真实标记做 CPU 复核。两次均已释放端口，受保护文件一致。设备登记仍为 rev720，回退两档及封包验收待续。 [主程序两档与原始响应](evidence/serve-chatkit-workflow-browser-20261208/forms-primary-structured.json) · [回退监控现场](evidence/serve-chatkit-workflow-browser-20261208/forms-fallback-request-monitor.json)

rev720 停服期间，浏览器工作流候选在同一租约内完成主、轻配置两次启动和 72 条请求。两个表单分别读回 21498、67992，算术均答 42。查询历史发行号时，两档都收到了工具返回的 510，主配置按要求只答数字，轻配置额外给出说明。原结果保留为 INCORRECT_MODEL_ANSWER。原生库重建提示后，两组替换对照都只改变工具值；163 个浏览器对象及 48 次管理 SDK 读回通过。工作流验收客户端现可显式要求整数 JSON 字段，继续实机核对。 主配置用时 53.258 秒就绪，268 次 NVML 查询全部完成，最慢 2.838 秒。5 次同时采到模型在驱动分配页时做内存规整、NVML 进程等待 NVIDIA 资源管理器读锁。锁持有者和前两次超时的直接成因仍待确认。 [实际回答与提示复核](evidence/serve-chatkit-workflow-browser-20261208/forms-text-output-observation.json) · [启动等待栈](evidence/serve-chatkit-workflow-browser-20261208/mtp-startup-waits.json)

为定位主配置启动时的 NVML 超时，核对了本机 595.78 驱动。NVIDIA 驱动在系统页池借出和归还内存时都会更新 Linux 的非 slab 可回收页计数。上一次包含轻、主两次启动的记录中，该全机计数从 76.1 GiB 降到 0.5 GiB。另在停服登记期间实测，223 份模型资产合计驻留文件缓存 296.9 MiB。两个读数采于不同时点。本次等待位置与锁持有者仍待设备现场验证。 [本机内核模块与采样记录](evidence/serve-chatkit-workflow-browser-20261208/mtp-page-accounting.json)

主程序和独立回退程序在轻配置上各完成了 36 次 ChatKit 请求。工具查询均返回真实发行号 510，两个新表单分别回填 27853 和 84478，独立 Chat 均回答 42。官方浏览器序列化器分别复核 62 和 57 个对象，六版管理 SDK 各完成 24 次读回。独立回退的轻配置租约完整通过。主程序同租约内随后启动主配置，在 MTP 就绪前遇到 NVML 查询超时，整组结果为 ENV_ABORT。完整封包与切换等待主配置验收。 [主程序观测](evidence/serve-chatkit-workflow-browser-20261208/forms-light-observation.json) · [独立回退轻配置](evidence/serve-chatkit-workflow-browser-20261208/forms-fallback-light.json) · [前两次尝试](evidence/serve-chatkit-workflow-browser-20261208/forms-initial-attempts.json)

在 35 个历史测试线程中，两个已回答的结构化表单向浏览器多发了空的 `description`。待答表单还会多发空的 `answer`。修复只处理浏览器表示，保留显式空字符串和布尔值，管理接口仍可读回原始工具参数和结果。修复后，29 组业务记录中的 115 个条目全部与官方序列化一致，115 个管理条目也与修复前一致。旧库复现 4 项失败，新库通过 8 项针对性 CPU 检查。工作流与表单将共用同一轮主程序和独立回退实机短验。 [表单与历史线程核验](evidence/serve-chatkit-workflow-browser-20261208/structured-forms.json)

ChatKit 浏览器现在省略未生成的工作流摘要和未命名任务的标题。旧线程读回、新建线程的 SSE 和管理接口均已核对。Thor 两档容量各完成 18 次请求，通过工具查询答出历史发行号 510，并答出算术对照 42。两档各捕获三次任务更新。官方浏览器序列化器复核了 74 个事件和 6 份页面，六版管理 SDK 另读回 24 次。候选待独立回退封包与设备登记。 [实机和客户端记录](evidence/serve-chatkit-workflow-browser-20261208/business.json)

ChatKit 浏览器通知现在会省略缺失或显式为 null 的标题，同时保留空字符串和实际标题。在本机用签发的会话运行自定义动作，旧库在第 3 个 SSE 对象多发了 title，修复后的全部 5 个对象与官方序列化一致。传入数字标题时，两版都返回 502。该动作无需启动模型，设备发行仍为 rev720。 [原始 SSE 与官方回放](evidence/serve-chatkit-action-notice-20261208/receipt.json)

Thor 已登记 rev720 。主包与独立回退包的 ChatKit 默认入口均已验证工具回填、跨客户隔离及三次真实发行记录查询。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行与回退](evidence/serve-chatkit-tool-output-20261208/issued.json)

Thor 已登记 rev718 的 ChatKit 线程图片域名配置。主包与独立回退包均已从默认入口验证域名更新、清空、跨客户隔离及真实发行号查询。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行与回退](evidence/serve-chatkit-image-domains-20261208/issued.json)

ChatKit 工具回填已通过主程序和独立回退程序的真实查询。四组原生 TLS 短验共 86 次客户端请求，都从 rev716 读出缺失工单、布尔值和嵌套对象的版本号。两份封包经默认服务入口又用 42 次请求完成六次查询，均读出 rev716 的相应字段并正常停止。两份候选包等待设备登记。 等待回填和已回填空值的浏览器条目都省略顶层 `output`，可由 `status` 区分。布尔值 `false` 和对象内部的 `null` 按原类型保留。项目管理接口对已完成的结果使用 JSON 字符串。 [主程序与客户端](evidence/serve-chatkit-tool-output-20261208/compatibility.json) · [独立回退](evidence/serve-chatkit-tool-output-20261208/fallback.json) · [两包默认入口](evidence/serve-chatkit-tool-output-20261208/managed-qualification.json)

Thor 已登记 rev716 的 Realtime 凭据修复。主、回退服务均从默认入口签发凭据，模型应用更新后的会话预算并答出 `42`。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行与回退](evidence/serve-realtime-credential-response-20261208/issued.json)

停用 jtop 和 Argus 后，rev714 的 WebRTC 媒体程序在独立回环网络中完成了双向 Opus 通话。接收 28,768 个采样，发出方向的对端解码得到 28,288 个采样，数据通道也完成双向收发。短验前后两项服务均为停用状态，风扇控制正常。此次实测使用 12 个软件插件，当前 Realtime 主包和回退包的媒体程序均与实测文件逐字节一致。 [媒体实测](evidence/serve-realtime-credential-response-20261208/issued.json)

ChatKit 图片域名配置已在主程序和独立回退程序的两档容量上验证。四组原生 TLS 短验共完成 96 个客户端请求，两份受管包再从各自默认入口完成 48 个请求。每个线程在更新和清空策略后都能继续查到发行号 714，两个封包各自正常停止。设备登记待完成。 [正常启动与回退](evidence/serve-chatkit-image-domains-20261208/managed-qualification.json) · [主程序与回退包](evidence/serve-chatkit-image-domains-20261208/packages.json)

主程序与独立回退程序均已完成两档容量的 Realtime 凭据验证。三项补测在原生 TLS 上把会话预算从 64 调为 48，使用继承后的预算答出 `42`。回退轻配置复用原先六版 SDK 的 9 次签发记录。两份完整受管包还从各自默认回环入口签发凭据、更新会话并完成模型回答，随后正常停止。 设备登记待完成。 [封包身份](evidence/serve-realtime-credential-response-20261208/packages.json) · [受管业务](evidence/serve-realtime-credential-response-20261208/managed-qualification.json)

12 月 8 日复查，jtop 和相机服务均已停用并取消开机启动，风扇控制正常，/dev/media0 没有使用者。11 月的 127,680 份路由器调试转储已按天无损归档，净释放 85.34 GiB。真实 NVML 失能冷启动按用户安排继续暂缓。 [设备清理记录](evidence/serve-chat-sse-framing-20261208/host-maintenance.json)

Thor 已登记 rev714。两份受管包各用包内 Node SDK 7.47 客户端接收真实 PCM 音频流，再由 Python 客户端只凭音频 ID 续聊。两次启动共完成四个 Chat 请求。登记保留了 STOPPED 意图、13 份客户与恢复状态，以及可人工回退的 rev712 主包。 [实机回执](evidence/serve-chat-sse-framing-20261208/issued.json)

Realtime 凭据候选已通过 Thor 实机短验。六个官方 Python 和 Node SDK 均从
`POST /v1/realtime/sessions` 读到旧版字段及 OpenAPI 声明的输出模态、音频配置
和实际 token 预算。Node 使用签发的凭据建立 WebSocket，模型答出 `42` 并正常关闭。
一次模型启动共处理 9 次签发，20 份受保护文件一致。下一步验证独立回退包并登记发行。
[候选实测](evidence/serve-realtime-credential-response-20261208/candidate.json)

独立回退程序也已完成轻配置短验。六个官方 SDK 读到了两种格式的会话配置，新凭据连接真实模型并得到 `42`。一次启动处理 9 次凭据请求，38 次 NVML 采样均通过，退出后端口已释放。7,447 字节的源码包可从已合入主线的前置提交恢复六个回退提交。主、回退程序的发行封包和设备登记仍在进行。[回退实测与源码身份](evidence/serve-realtime-credential-response-20261208/fallback.json)

Thor 已登记 rev712。主包和独立回退包均能读取旧版 Word、返回一致的 421 个输入 token，并通过包内 Python 与 Node 客户端从语音 ID 续聊。登记保留 STOPPED 意图和 13 份客户与恢复文件。原 rev710 主包保留供人工回退。 [实机发行与回退](evidence/serve-word-prompt-parity-20261208/issued.json)

Chat 客户端修复也已装入主、回退两份完整受管候选包。每份校验 223 项模型资产和各自的恢复配置，封包内的客户端用留存音频完成 18 次本机 HTTP 回放。公开主机检查已纳入 Python 与 Node 客户端回归用例。[候选封包记录](evidence/serve-chat-sse-framing-20261208/sealed-services.json)

主包和独立回退包中的 Python 与 Node Chat 客户端已通过换行兼容短验。实际服务留存的 138,300 字节音频响应分别用 LF、CRLF、CR、开头 BOM 和混合换行回放。两个安装共 36 次本机 HTTP 请求，正常响应均还原出相同的 99,840 字节 PCM，6 次缺少终止空行的响应均报错。Node SDK 7.47 在有效期帧补出的空结束原因也已处理。这组客户端包待设备发行。[安装与回放记录](evidence/serve-chat-sse-framing-20261208/installed-http.json)

修复后的主程序和独立回退程序均已通过旧版 Word 到音频续聊的实机验收。两种程序各跑主、轻两档，收到 24 个 SDK 响应。四档的输入计数和生成用量均为 421 个 token，自由文本和结构化回答均读出原文第二段。两套发行包又各从 `q4t service run` 启动一次，共处理 12 条请求。包内 Python 客户端读取合成语音，Node 只回传音频 ID，两个服务均答对并正常停止。短验时 Thor 的登记版本为 rev710。 [主程序](evidence/serve-word-prompt-parity-20261208/primary-business.json) · [独立回退](evidence/serve-word-prompt-parity-20261208/fallback-business.json) · [两包托管业务](evidence/serve-word-prompt-parity-20261208/managed.json) · [包与容量身份](evidence/serve-word-prompt-parity-20261208/packages.json)

修复前曾上报 485 和 487 两个输入计数，自由文本请求曾收到 502。CPU 复现确认 LibreOffice 每次导出的容器摘要会改变模型提示。提示现在使用原件摘要、转换器信息和正文，快照继续保存实际转换产物的摘要。修复版用原失败请求复测成功，旧版 502 的原始生成 token 未留存。 [首次实测](evidence/serve-word-prompt-parity-20261208/http.json) · [提示差异定位](evidence/serve-word-prompt-parity-20261208/cpu.json)

Thor 已登记 rev710。主包和独立回退包均随附 Chat 流式客户端。两份实际服务各处理一条混合工具请求和一条结果回填请求，官方 Python SDK 从对应安装目录还原工具调用，用户收到的回答包含两份项目文档的实际内容指纹。登记期间模型启动 0 次，服务意图为 STOPPED。 [实机发行与回退](evidence/serve-chat-reader-delivery-20261207/issued.json)

Chat 主包和回退包已用常规打包入口装入 Python 与 Node 两种客户端。旧版 Python 双文件包可原样重封。两份新安装均通过 10 个客户端文件的校验，并用两种语言逐字节读回七路留存音频。设备登记与新原生程序的业务短验另行核对。[安装与回放证据](evidence/serve-chat-audio-readers-20261207/packages.json)

Python 与 Node 的 Chat 客户端现在会保留 JSON 和流式语音响应的音频、转写、有效期与用量，后续对话仅回传音频 ID。六份实机成功响应共七路 WAV、PCM 或 MP3 与留存音频逐字节一致，两端都拒绝了实机截断流。源码短验通过，发行包交付待验。[短验记录](evidence/serve-chat-audio-readers-20261207/summary.json)

向量快照丢失提交回执后，恢复读取现用正常对象存储时限。旧文档转换出错时，仍有效的请求可在自身时限内清理工作区。定向延迟复现了两个 CI 故障，修复后两项复现与三项相邻保护测试通过。发行包待验证。[故障与恢复证据](evidence/serve-worker-recovery-deadlines-20261207/result.json)

Thor 已登记 rev708，主包和独立回退包都支持隔离损坏的 ChatKit 历史。网关故障后，原三张浏览器凭据均能继续使用，原线程保留四个历史条目，前后续聊后共有八个条目，两次均答出原发行号 704。登记启动模型 0 次，服务意图为 STOPPED，13 份既有服务文件逐字节一致。原 rev706 主包与其发行记录可用于人工回退。 [实机发行](evidence/serve-chatkit-history-scope-20261207/issued.json)

审计清单已复核 Chat 客户端打包逻辑的源码摘要。原 CI 只报告这一处摘要过期；更新后，1,425 项源码摘要和 41 项变异检查全部通过。 [核对记录](evidence/serve-chat-reader-delivery-20261207/inventory.json)

新主包与独立回退包各自校验通过 8 个客户端文件。四版官方 Python SDK 均从对应安装目录读取了两项并行函数调用和一组函数／自定义工具调用，并拒绝截断或类型冲突的流。两包各以 9 份历史实机响应中的 114 个对象核对接口声明，五种损坏输出均被拒绝。两版官方 Node SDK 也逐对象复核了同一批响应。 本次未启动模型，两份新包待实机登记。[封包身份与复核步骤](evidence/serve-chat-reader-delivery-20261207/packages.json)

新准备的受管包可随支持用量终态的 Chat 服务分发标准库 Python 流读取器。原主包和回退包均缺少这两个文件。10 项 CPU 检查通过，包含从独立安装目录读取真实混合工具流、完整性检查以及从旧包重新打包。两份实际程序的封包与交付继续。[打包与旧版回退检查](evidence/serve-chat-reader-delivery-20261207/cpu.json)

Chat 完成响应、已存响应和 SSE 现在都有函数工具、自定义工具、推理字段和引用的类型声明。6 个官方 SDK 各读回 9 份历史 HTTP 响应中的 114 个 JSON 对象。4 版 Python 的严格模型拒收混合自定义工具流，使用同一个 SDK 的字节流和项目解析器可以按索引还原两项调用，并拒绝截断和类型不符的流。主包与回退包在私有副本上均通过声明校验，设备登记仍使用原声明。[实机响应回放与发行声明校验](evidence/serve-chat-wire-contract-20261207/result.json)

一次受控网关故障触发监护器切换到另一份已验收封包。切换前签发的三张浏览器凭据继续生效，真实线程的四个原始条目保留，前后两次续聊后共有八个条目。两次回答均返回此前查询的发行号 704，独立流式对话答出 42。切换短验共两次模型启动、25 条请求。独立回退包另以一次启动、14 条请求完成验收。 长稳和整机 NVML 冷启动入口已核对。 [切换实测](evidence/serve-chatkit-history-scope-20261207/candidate-managed.json) · [独立回退](evidence/serve-chatkit-history-scope-20261207/retained-managed.json) · [运维检查](evidence/serve-chatkit-history-scope-20261207/operator-checks.json)

主包与独立回退包各在常规和轻容量配置下通过原生 TLS 业务短验。四次启动共 84 条业务请求。每种配置均可访问健康对话，窗口外的归档线程返回 404，可见范围内的损坏记录返回 503。两包均从历史线程续答原发行号 704，保留原四条消息并新增两条。四版 Python 和两版 Node SDK 分别读回 24 个真实管理响应。设备短验时登记为 rev706。 [业务短验](evidence/serve-chatkit-history-scope-20261207/business.json) · [独立回退](evidence/serve-chatkit-history-scope-20261207/fallback-business.json) · [客户端读取](evidence/serve-chatkit-history-scope-20261207/sdk-readback.json)

主、轻两个实际模型就绪后分别检查了 23 和 23 个 GPU 设备描述符，内核在这些描述符上均未报告标准 DRM 内存字段。 两次采样均复用 ChatKit 短验。单进程物理硬限额仍待平台实证。 [内核与 NVML 实测](evidence/serve-resource-drm-fdinfo-20261207/device.json)

Thor 已登记 rev706。新主程序和独立自动回退程序都执行 ChatKit 的锁定、关闭和重新开放规则。实机网关故障后，回退程序继续拒绝四种输入，重新开放后从原线程答出当时的发行号 704。原 rev704 主包及其发行记录保留供人工回退。登记时服务为 STOPPED，启动模型 0 次，13 份客户与恢复文件逐字节一致。用户执行的 24 小时长稳与暂缓的 NVML 冷启动均已预检。四版官方 Python SDK 在严格验证模式下、两版 Node SDK 通过公开方法，均逐字段读回锁定状态和两页线程历史，并将外部客户的 404 抛为未找到异常。六版共离线回放 30 条已捕获的管理响应。 [六版客户端](evidence/serve-chatkit-thread-status-20261207/managed-six-sdk.json) [发行与回退回执](evidence/serve-chatkit-thread-status-20261207/issued.json)
R08 的运维工具可以按模型进程身份读取 Linux 显卡文件描述符公开的内存计数。五项 CPU 用例通过，覆盖缺值、实测零值、计量单位、读取上限与进程身份。采样程序缺失、超时或无法写入时，被观察的子进程均可正常退出。 已排入下一次模型业务短验，按进程实测内核返回的字段。 [CPU 记录](evidence/serve-resource-drm-fdinfo-20261207/cpu.json)

从两份真实项目对话的私有副本中各签发三张浏览器凭据，签发进程退出后，由新进程打开同一对象库。26 项读取和授权判断通过。两个读取器均保留原四个条目 ID，错误客户和公开会话 ID 均返回 401。归档窗口外返回 404，窗口内损坏记录返回 503。 [跨进程凭据回执](evidence/serve-chatkit-history-scope-20261207/signed-grants.json)

ChatKit 的用户筛选现在先确定记录归属，再校验可见线程的内容。用真实保留的项目对话和两条测试归档记录复核时，旧程序在 12 个应用入口调用上均返回 503。修复后，6 个健康读取成功，2 个不可见线程返回 404，4 个确实包含损坏记录的读取保留 503。同一用户即使能看到损坏记录，仍可直接打开自己的健康线程。6 项针对性 CPU 用例通过，Thor 常规发行配置构建零警告。 [CPU 记录](evidence/serve-chatkit-history-scope-20261207/cpu.json)

前台 Responses 的写入回执丢失用例原先允许 100 毫秒用于整个对象写入。一次远端任务在首次写入落盘前耗尽时限，后续读取返回 404。在 Thor 上仅延迟第一份 Response 的文件同步 300 毫秒，旧用例复现了同一失败。修复后的用例在已发布记录可见时中断等待，再从对象库读回失败终态，核对一次回收、零次模型执行。常规与慢写入各连续通过三次，另两项回执恢复用例通过。 [CPU 回执](evidence/serve-chatkit-thread-status-20261207/foreground-receipt-check.json)

网关异常后，同一监护进程自动启动独立回退程序。原浏览器凭据仍能读取锁定线程及原来的两个条目；四类输入均返回 409。已登记的工作流重新开放线程后，模型在原线程答出先前查询的发行号 704，管理 SDK 读回四个有序条目。跨客户读取返回 404，独立流式 Chat 答 42。此次短验共两次模型启动、19 个请求，20 份受保护记录一致。另一项前驱回退短验覆盖读取锁定历史。设备默认仍为 rev704。 [实际切换](evidence/serve-chatkit-thread-status-20261207/candidate-managed.json) · [前驱回退](evidence/serve-chatkit-thread-status-20261207/retained-managed.json)

ChatKit 主程序和独立回退程序均已封装。两份程序各自的主、轻配置都验证了锁定与关闭状态的四条输入拒绝路径，重新开放后均从原对话答出发行号 704。两个原生版本累计启动四次，处理 128 条业务请求。两包内的 Evals 客户端也已用四版 Python、两版 Node SDK 回放已登记的评分记录。实机默认登记为 rev704，托管切换另行验收。 [独立回退业务](evidence/serve-chatkit-thread-status-20261207/fallback-business.json) · [主包](evidence/serve-chatkit-thread-status-20261207/primary-capacity.json) · [回退包](evidence/serve-chatkit-thread-status-20261207/fallback-capacity.json) · [随包客户端](evidence/serve-chatkit-thread-status-20261207/sealed-clients.json)

ChatKit 工作流可以锁定、关闭和重新开放线程。主、轻两档各验证八次输入拒绝，覆盖新增消息、重试、工具结果和结构化输入。只读历史保持原条目 ID。重新开放后，模型从原线程再次答出发行号 704。六项 CPU 检查与 64 条实机业务请求通过。设备登记仍为 rev704，独立回退程序的状态继承和新包登记待验。 [定向检查](evidence/serve-chatkit-thread-status-20261207/cpu.json) · [Thor 业务记录](evidence/serve-chatkit-thread-status-20261207/business.json)

Python 的 Evals 分页读取器现在遵守非空末页的 `has_more=false`。显式请求下一页会在本地结束。同步、异步客户端都能识别服务器重发的游标，包括从原游标恢复后再次遇到它。同一页发起两次独立重试仍能读取下一页。四版 SDK 各通过 7 项针对性测试；循环和终页错误使用既有设备回包构造，在离线传输上复现。 当前独立客户端可搭配 rev704，设备包内保留签名时的版本。 [客户端验证](evidence/serve-eval-python-cursors-20261207/checks.json)

Thor 已登记 rev704，服务意图为 `STOPPED`，登记启动模型 0 次。实际主包和独立自动回退包均拒绝为旧的无效标签定义创建运行，都携带六版 SDK 已复核的客户端文件。原先两包同用时版本准备超出 30 秒。修复后，真实监护器启动主程序，网关故障后又启动独立回退程序。两次启动共完成 17 个 SDK 请求，原客户读回三条完整评分，另一客户收到 404，独立对话正确返回测试所查询的历史发行号 702。四版 Python 和两版 Node SDK 在离线回放中均读回完整评分，并保留 400 字段名和跨客户 404。原 rev702 主包及其发行凭据保留供人工回退。用户执行的 24 小时长稳和暂缓的设备级 NVML 冷启动均已核对入口。 [发行回执](evidence/serve-eval-label-selection-20261207/issued.json)

独立 Node Evals 读取器已补齐三个资源对象全部 31 个顶层必填字段，并检查评分、样本和用量计数。原版在缺失 17 个字段时仍会返回成功对象，包括缺少 Run 状态和缺少评分列表。官方 Node SDK 6.34.0 和 7.47.0 经修正版逐一拒绝缺字段反例，从 175 条设备成功回包中取得的 99 种不同正文均可逐字段读回。四版 Python 客户端原本已拒绝这 31 类缺失。 [针对性验证](evidence/serve-eval-node-required-20261207/checks.json)

隔离监护器同时使用两份新封包时，版本校验反复超时，463 次设备采样均未出现模型进程。两个程序从不同前代继承了相同的历史。修复后会核对新记录、实际重建的父记录和迁移内容，再复用本次已经验证的祖先。真实登记的校验由 35.7 秒降至 19.4 秒，监护器原有期限为 30 秒。独立回退包已经通过实际监护切换。该次诊断时设备登记 rev702，新主包随后通过顶部记录的启动与切换验收。 [故障与复核](evidence/serve-eval-label-selection-20261207/preparation.json) · [回退包](evidence/serve-eval-label-selection-20261207/eval-label-retained-managed.json)

两份常规 Thor 构建各自通过了主、轻容量，在两档均拒绝为旧的无效标签定义创建运行。第一轮测试在一条评分落盘后达到轮询上限。下一轮沿用原任务 ID，第一条评分逐字段一致，原任务的两条评分最终为 1、0；回退程序还实际执行了空通过集合的评分，结果为 0。四次启动结束后复核了 12 个测试端口和 20 份生产文件。两份独立封包均带有已用六版 SDK 验证的客户端。这轮容量验收时 Thor 登记 rev702。 [业务与构建记录](evidence/serve-eval-label-selection-20261207/capacities.json) · [双包客户端](evidence/serve-eval-label-selection-20261207/sealed-clients.json)

候选程序会在保存 Evals 标签评分器、或为旧定义创建新运行时检查候选标签和通过标签。rev702 对无效定义和随后的运行都返回 201。候选在原生 TLS 上返回带字段路径的 400，旧定义仍可读取，数据文件摘要相同。合法的旧定义完成两条真实模型评分，分别得到 1 和 0，另一客户随后通过 Chat 得到 42。这轮回归使用 rev702 作对照。 [针对性检查](evidence/serve-eval-label-selection-20261207/cpu.json) · [实机回执](evidence/serve-eval-label-selection-20261207/business.json)

rev702 已通过六版官方 SDK 的 Evals 严格读取和分页恢复短验。原生 TLS 上的 120 条 Evals 请求覆盖全部 12 个具名方法，响应均通过对应的官方 OpenAPI 合同。隔离网关故障后，六个原客户端进程各自继续读取原游标，合并两页得到原有的 2 个定义、3 个运行和 4 条评分。跨客户读取六次均返回 404。兼容矩阵累计有 65 个方法与 SDK 组合取得恢复后 HTTP 记录，其中包含按预期拒绝的请求。两次独立 Chat 均答出 42。客户端文件可独立用于已登记的主包和回退包。 [实机记录](evidence/serve-eval-client-contract-20261207/business.json) · [兼容矩阵](evidence/serve-eval-client-contract-20261207/matrix.csv) · [客户端校验清单](evidence/serve-eval-client-contract-20261207/client-files.sha256)

Thor 已登记 rev702，服务意图为 `STOPPED`，登记期间模型启动 0 次。主程序和独立自动回退程序均拒绝对 rev700 遗留的倒序评分区间启动新 Run，原有定义和已完成的评分仍可读取。rev700 的签名包保留供人工回退。24 小时长稳和设备级 NVML 冷启动均已核对操作入口。 [发行回执](evidence/serve-eval-score-range-20261207/issued.json)

向量索引已提交、确认消息丢失的测试曾在正常释放临时引用时超时。将该次删除的回执延后 350 毫秒后，旧夹具复现同一报错。使用对象库默认 2 秒时限的夹具确认了释放结果，四项无注入的正常恢复用例通过。 [针对性复核](evidence/serve-vector-ingestion-ack-20261207/cpu.json)

对真实评分记录的离线复核发现，四版 Python SDK 的内置严格类型都会拒绝成功样本的空错误字段。项目读取器可严格读取三个 Run 和八条评分，仍会拒绝缺失字段和不完整的错误对象。四版 Python 和两版 Node 共回放 84 个 SDK 请求，两版 TypeScript 的类型检查均通过。 [客户端回执](evidence/serve-eval-score-range-20261207/strict-clients.json)

最终主包和回退包在同一监护进程下完成网关故障切换。Python SDK 的 23 次请求覆盖切换前后的 400 字段错误、跨客户 404 和七条历史评分；回退后的新 Chat 答出 700。406 次设备采样覆盖两次启动，退出后所有测试端口已释放，20 份生产状态文件摘要一致。 [最终组合回执](evidence/serve-eval-score-range-20261207/eval-run-frozen-range-managed.json)

新主包和独立回退包均已封装。回退包单独完成监护切换，19 次 SDK 请求中跨租户读取返回 404，两份已完成 Run 的七条输出均可回读。设备仍登记 rev700。 [回退包实机切换](evidence/serve-eval-score-range-20261207/eval-run-admission-managed.json) · [新主包容量](evidence/serve-eval-score-range-20261207/eval-run-frozen-range-capacity.json)

rev700 写入的倒序评分定义在两个独立程序、各自两档容量下均返回同一 400 字段错误，新 Run 数始终为零。主程序写出的作业携带显式 [0, 1]，回退程序接着完成；反向接手的作业保留原省略写法，分数和首条记录均一致。已验证保留程序的独立封包。 [升级业务](evidence/serve-eval-score-range-20261207/upgrade.json) · [保留包容量](evidence/serve-eval-score-range-20261207/eval-run-admission-capacity.json)

新提交的 Evals Run 会把省略的默认区间 [0, 1] 固化到作业，外部取回的定义保留客户原文。显式长小数端点逐字保留。6 项主机回归通过，当前和保留版本正在准备真实升级与回退短验。 [作业持久化](evidence/serve-eval-score-range-20261207/frozen-score-ranges.json)

从旧版读入倒序评分区间后，新版会在创建 Run 时返回 400，保留原定义供查看和删除。主机复现的旧行为已修复，5 项针对性检查通过。 [旧定义准入](evidence/serve-eval-score-range-20261207/legacy-run-admission.json)

封包后的评分候选通过监护切换实测。隔离网关异常退出后，同一监护进程拉起实际 rev700，Python SDK 读取的两个 Run、五条评分与切换前完全相同，其他客户收到 404。rev700 对新倒序区间仍返回 201。已为评分候选生成可供后续发行引用的来源与业务回执，设备仍登记 rev700。 [监护切换](evidence/serve-eval-score-range-20261207/managed.json)

Evals 评分已通过主档到轻档的续跑。主档提交一条结果后停止，轻档按原 Run ID 完成四条，逐字段保留首条结果。实际 rev700 用原客户身份读回两次 Run，并能执行有效的新评分，但倒序区间仍返回 201。两档候选已封包，设备默认仍为 rev700。 [续跑记录](evidence/serve-eval-score-range-20261207/handoff.json) · [容量凭据](evidence/serve-eval-score-range-20261207/capacity.json)

Evals 的模型评分在省略 `range` 时采用闭区间 [0, 1]，自定义范围和通过阈值按原始十进制比较。旧进程留下的待结算越界分数会标记评分失败，恢复时复用原模型结果。主机复现的三项缺陷均已通过回归，另三项相关用例通过。Thor 上用官方 Node SDK 核对发布记录 700 与 698，两种评分分别得到 1、0 和 2.5、−1.5。隔离候选启动一次，13 次 SDK 请求，登记版本为 rev700。 [评分验收](evidence/serve-eval-score-range-20261207/business.json)

Thor 已登记 rev700，服务意图为 `STOPPED`，登记期间模型启动 0 次。Chat 和预检会指出非 PDF 文件所在的具体字段。自动回退包为原来登记的 rev698，它保留相同的 PDF、录音和客户边界，文件错误的参数仍为空。24 小时长稳与设备级 NVML 冷启动均已完成入口检查。 [发行回执](evidence/serve-chat-media-source-errors-20261207/issued.json)

已在封装后的新主包和实际 rev698 回退包上验证自动切换。新包的 Chat 与预检都能指出非 PDF 的输入字段。隔离网关退出后，rev698 读回同一客户的 PDF 和录音，再次答出版本 698 和下午 3 点，另一客户收到 404。rev698 的文件格式错误仍返回空参数。两次模型启动和 11 条 SDK 请求结束后，端口和模型进程均已释放。 [回退验收](evidence/serve-chat-media-source-errors-20261207/managed-candidate.json)

已为具有 Chat 媒体错误定位修复的独立服务包生成主、轻两档容量凭据。逐字节重建了 rev698 的两份前代凭据，26 项替换或缺失反例均被拒绝。另两次只读启动取回实际配置、能力声明及旧会话，在这两次启动中提交的生成请求为零。已登记的主包作为可回退版本保留，生产登记尚为 rev698。 [容量与包身份](evidence/serve-chat-media-source-errors-20261207/capacity.json)

已用 rev698 的实际主包和自动回退包验证旧 Chat 消息。隔离网关异常退出后，同一监护进程完成切换。六版 SDK 均通过原游标取回完整 PDF 和录音，跨客户均收到 404。接管程序根据取回的材料答出发行号 698 和会议时间 15 点。故障后有真实 HTTP 记录的方法与版本组合由 29 增至 35。 [恢复与请求记录](evidence/serve-chat-media-source-errors-20261207/media-recovery.json) · [矩阵](evidence/serve-chat-media-source-errors-20261207/matrix.csv)

Chat 和预检接口现可把非 PDF 文件的错误定位到具体消息、内容项和 `file_data` 或 `file_id`。rev698 的同一请求返回空字段。两档候选均通过原生 TLS 验证。四版 Python 与两版 Node SDK 用各自的分页方法读取了 rev698 留存的 PDF、录音和原始角色，另一客户各收到 404。三次真实回答均从文件读出发行号 698、从录音读出会议时间 15 点。登记包仍为 rev698。 [实机记录](evidence/serve-chat-media-source-errors-20261207/business.json)

已按原始请求和 WAV 核对九音色回归。Ryan 快、慢读在主配置和轻配置下都逐字转写正确，时长分别为 2.24 秒和 5.28 秒。九音色的 13 例中有 12 例逐字匹配，Vivian 中性问候中的“你好”被转写成“您好”。rev698 的音频源码目录、合成权重、编解码权重和转写权重与这些用例一致。本次复核读取了既有录音，新增模型启动 0 次。其他文本的表现、供应商音色一致性和正常播放听感仍待验。 [语音验收核对](evidence/serve-tts-sampling-20261205/quality-handoff.json)

Thor 上分别用 cudaMalloc 和保留型 CUDA 池分配 256 MiB，并由 GPU 写满。直接分配持有时该进程计数相对基线的增量为 0 字节，异步池持有时该进程计数相对基线的增量为 0 字节。释放与 trim 的池计数、系统总量及该 PID 的原始读数均已记录。全服务统一内存硬上限仍待独立证明。本次 NvMap 全局总量在所有检查点也为零，/proc/meminfo 缺少 NvMapMemUsed。CUDA 池自身记录了完整的 256 MiB，同步释放后仍保留 256 MiB，trim 后回到零。 [设备回执](evidence/serve-resource-nvmap-20261207/device.json)

Thor 已登记 rev698，服务意图为 `STOPPED`。MediaWiki 全文搜索的自动回退包与主程序均通过实机验收。原先登记的 rev696 已单独保留。网关故障后，原客户可读回同一来源与派生回答，另一客户收到 404。搜索上游副本延迟时，普通 Chat 在同一模型继续可用。四版 Python 和两版 Node SDK 各自从 Thor 读回同一条带引用的 37 事件流。首轮登记因回执属于隔离验收实例而在写入意图前被拒绝。第二轮为实际服务绑定发行回执，沿用原业务结论及摘要。登记启动模型 0 次。24 小时长稳与设备级 NVML 冷启动均已完成入口检查。 [发行回执](evidence/serve-mediawiki-fulltext-20261205/issued.json)

隔离网关异常退出后，同一监护进程已从修复副本延迟处理的程序切到另一份具备全文搜索的程序。原客户按 ID 读回相同的来源、引用和派生回答，另一客户读两条回答均收到 404，独立流式对话答出 42。两次模型启动、11 个 SDK 请求、401 次设备采样均有记录。rev696 的实际部署与本次自动回退包身份分别保留。下一步在主线检查通过后登记发行。 [跨版本实机回执](evidence/serve-mediawiki-fulltext-20261205/managed-versions.json) · [容量证据](evidence/serve-mediawiki-fulltext-20261205/replica-lag-capacity.json)

实机客户端已验证搜索源延迟只影响相应搜索。轻配置收到 503 后，同一模型继续回答 42。索引恢复后，在线 Chat 与离线流式 Responses 都答出 `continuation`，引用可独立下载的发行说明。默认主配置的两名客户也在搜索返回 503 后正常对话。两档共 8 个 SDK 请求、84 次设备采样。保留的全文搜索程序通过同程序崩溃恢复，两个不同程序之间的切换待验。 [搜索故障与恢复回包](evidence/serve-mediawiki-fulltext-20261205/replica-lag-business.json) · [保留程序的恢复记录](evidence/serve-mediawiki-fulltext-20261205/retained-program-recovery.json)

MediaWiki 的真实副本延迟响应返回 HTTP 200，正文才标明 maxlag。此前服务把这类响应报为 502。候选已能在标题与全文两种模式下向客户端返回 503，原站内部错误文本不会进入回包。旧实现的定向复现失败，新实现与相邻路径共 6 项 CPU 检查通过。下一步在模型运行期间验证客户端回包、同进程对话以及原站恢复后的搜索。 [原站响应与原生回归](evidence/serve-mediawiki-fulltext-20261205/replica-lag.json)

网页全文搜索候选已用默认发行参数补验。主、轻配置各有两个客户端在搜索返回 503 后继续对话，4 次回答均为 42。两份容量记录可还原 rev696，42 项改写检查被拒绝。rev696 缺少新搜索能力，实际配对被恢复控制器拒绝。设备仍登记为 rev696，待提供具备同一能力的第二个已验程序。 [真实容量与回退拒绝记录](evidence/serve-mediawiki-fulltext-20261205/capacity.json)

按正文搜索 MediaWiki 的候选已通过两档 Thor 实机短验。同一查询在标题索引中返回 0 条，在全文索引中找到 3 页。候选按相关性取得发行说明，原文的 147,525 字节与独立下载一致。主、轻两档的 Chat、在线 Responses 和离线流式 Responses 均答出 `continuation` 并引用该页。两次流式回包各有 37 个事件，4 次跨客户回读均为 404，2 次越权搜索均为 403，独立 Chat 均答 42。两次启动共用一把 GPU 锁，155 次监控采样通过。短验时设备登记为 rev696。 [CPU 与公开站点对照](evidence/serve-mediawiki-fulltext-20261205/cpu.json) · [实机客户端回执](evidence/serve-mediawiki-fulltext-20261205/business.json)

Thor 已登记 rev696，服务意图为 `STOPPED`，回退包为实测的 rev694。主、轻两档均从上传的登记文件读回版本号，同一附件进入两个线程时分别返回各自的线程 ID。隔离网关发生故障后，原浏览器凭据在旧版读回了相同的两条消息，独立流式 Chat 返回 42。四版 Python 和两版 Node SDK 均从原始管理回包读出了相同附件、预览和消息，24 条回环请求包括各版的 404。客户端总矩阵已补录语音 503 与此次回退 404 的 7 条设备记录和 18 条错误回放。回退版沿用其原有浏览器附件格式。三次图文混合提问保留了两次模型拒答。登记过程没有启动模型，24 小时长稳和设备级 NVML 冷启动已更新到本版并完成入口预检。 [发行回执](evidence/serve-chatkit-attachment-projection-20261205/issued.json)

ChatKit 附件修复已通过实际回退。候选程序读取上传的登记文件并答出 rev694，删除文件后，隔离网关故障触发同一监护进程切换到 rev694。原浏览器凭据读回相同消息，管理 API 的附件和消息内容一致，跨客户读取和已删文件均返回 404，独立流式 Chat 答出 42。旧版浏览器回包使用它原有的附件格式。两份容量记录可逐字节还原上一版，34 个改写反例均被拒绝。复验记录了监护进程启动的 CUDA 探针身份。设备登记在此次短验期间为 rev694。 [容量与托管回退回执](evidence/serve-chatkit-attachment-projection-20261205/qualification.json)

ChatKit 浏览器已能从流式消息和历史中取回文档、图片所属的线程 ID。同一文档发送到第二个线程时返回新线程 ID。删除原文件后，再读第一个线程仍得到原消息、附件 ID 和图片预览。主、轻配置通过 36 条真实客户端请求，单独查询项目登记文件均答出 rev694，另一用户和另一客户端均收到 404。图文混合提问三次中一次答对，两次在原生 Responses 中被模型拒答，原文已保留。此次短验期间设备登记为 rev694。 [业务与协议回执](evidence/serve-chatkit-attachment-projection-20261205/business.json) · [模型原始回答](evidence/serve-chatkit-attachment-projection-20261205/model-answers.json)

固定版本的官方 OpenAPI 有 15 个提供 SSE 的推理与应用服务方法。六版 SDK 已验证其中 13 个方法的全部 78 个组合，包括 60 个具名事件接口、12 个通用事件流和 6 个具名 Speech 字节流。图像生成与编辑的 12 个流式组合等待真实后端。发行包将两条 Responses Beta 流表示为标准路径上的 beta 查询参数。浏览器 ChatKit 的验收独立记录。Thor rev694 上，六条自由文本 Agent 请求有三条精确返回发行号 694，一条返回带标签的正确数字，两条答错。对这三版客户端单独改用整数 JSON Schema，三次都读回正确发行号。schema 不包含预期数值。六次跨客户读取均为 404。每个客户端随后从 Speech 事件重组 24 kHz WAV，将该音频原样送入转写，六次都读回“你好，会议下午三点开始”。最后的独立 Chat 答出 42。另核对 rev594 的 5 条 Responses Beta 完整流，在 rev694 补验 4 次创建与 3 次原 ID 回读，共 77 个事件，另一个客户的 3 次回读均为 404。 [实机回执](evidence/serve-session-speech-streams-20261205/session-speech.json) · [完整矩阵](evidence/serve-session-speech-streams-20261205/matrix.csv)

Thor 已登记 rev694，服务意图为 STOPPED，自动回退包为 rev692。新包带有与实际 ChatKit 回包一致的 OpenAPI。隔离网关异常退出后，同一监护进程切换到旧程序，原会话读取了相同线程、标题和消息，另一客户收到 404，独立流式 Chat 答出 42。四版 Python 和两版 Node SDK 已逐一回放真实的消息列表和越权拒绝响应。登记时模型启动零次。24 小时长稳入口和设备级 NVML 冷启动入口已完成静态预检，长稳实跑由用户安排，设备冷启动待验。 [发行回执](evidence/serve-chatkit-thread-metadata-20261205/issued.json)

在 Thor 的 rev692 上，六版官方 SDK 的三个 Assistants 流式入口均已实测。每个客户端新建线程并启动 Run，从真实模型收到工具调用，用原调用 ID 回填设备发行号 692，再在同一线程发起独立 Run 并答出 42。六次跨客户读取均返回 404。18 条流收到 210 个具名事件。矩阵中有实机流式证据的方法与 SDK 版本组合由 30 增至 48，已有成功回包的方法仍为 219/231。 [逐请求回执](evidence/serve-assistant-streams-20261205/assistant-streams.json) · [当前矩阵](evidence/serve-assistant-streams-20261205/matrix.csv)

公开主机检查在向量索引写入回执丢失后出现 5 项失败。Thor 的 CPU 复现确认，旧进程已启动 1 次、回收 0 次时，续读得到 503。回归用例现先核对这一拒绝，再等待操作系统确认回收，用原 ID 读回逐位相同的索引。10 项相关检查通过，未启动模型。 [失败记录与定向复验](evidence/serve-chatkit-thread-metadata-20261205/host-object-recovery.json)

Thor 已通过 ChatKit 线程标题与历史的原生 TLS 短验。主、轻配置各启动一次，28 次客户端请求覆盖直接改名、流式与同步工作流改名、按原 ID 取回消息和跨客户隔离。两档从真实发行记录各答出 rev692，改名前后的消息 ID 和内容一致。官方 ChatKit 1.6.5 与发布的 OpenAPI 均接受 12 个 JSON 回包和 39 个流式事件。末页省略游标，仅修改标题的同步操作返回空对象。设备登记仍为 rev692。 [设备回执](evidence/serve-chatkit-thread-metadata-20261205/business.json) · [原始回包](evidence/serve-chatkit-thread-metadata-20261205/wire.json.gz) 主、轻两份容量记录能还原 rev692 对应的原记录。候选包自带修正后的 OpenAPI，加载器拒绝了 32 个改写反例，已生成与实际 rev692 回退包的配对记录。 [配对回执](evidence/serve-chatkit-thread-metadata-20261205/capacity.json)

Thor 已登记 rev692，服务意图为 STOPPED，自动回退包为 rev690。隔离网关故障后，同一监护进程完成切换，旧版按原聊天 ID 取回逐字节一致的 180,524 字节 WAV，并仅凭原音频 ID 完成流式续聊。四版 Python 和两版 Node SDK 均已回放故障前后的真实回包。登记期间模型启动零次。新包的 24 小时长稳入口及设备级 NVML 冷启动入口均已完成静态预检，长稳实跑由用户安排，设备冷启动待验。 [发行回执](evidence/serve-chat-audio-history-parts-20261205/issued.json)

已把两组既有发行记录中的 SDK 流式结果纳入公开矩阵。六版客户端在 rev602 读到两个说话人的转写分段和终态，在 rev604 读到代码解释器完成事件并按原 ID 取回相同输出。共复核 12 条真实流，补齐 11 个版本组合。当前有 30 个方法与版本组合具备实机流式记录。 [逐请求来源](evidence/serve-issued-stream-matrix-20261205/issued-streams.json) · [当前矩阵](evidence/serve-issued-stream-matrix-20261205/matrix.csv)

兼容矩阵可用 `python3 -m tools.serve_audit.sdk_business_matrix` 直接重建。当前 1,386 行中，29 个方法与 SDK 版本组合有恢复后 HTTP 回执，12 个有恢复后流式回执。 [用法与历史快照](SDK_METHOD_COMPATIBILITY.md#按方法查真实业务回包)

同一监护进程切换到 rev690 后，四版官方 Python SDK 与两版 Node SDK 都能按原 Chat ID 取回故障前生成的 180,524 字节 WAV，跨客户读取均返回 404。六版只回填音频 ID 的流式续聊均复述原句，各收到 9 个文本增量、一次 `stop`、109 个输入 token 的用量和 `[DONE]`。实机共两次模型启动、21 条请求。 [逐请求回执](evidence/serve-stored-audio-sdk-20261205/observations.json) · [更新后的六版矩阵](evidence/serve-stored-audio-sdk-20261205/matrix.csv)

Thor 主、轻配置各生成了一段真实的 24 kHz WAV。客户端用返回的音频 ID 续聊，单段文本、拆分文本及相同拒答在原生预检中得到逐字节相同的提示和相同的 token ID。额外文字保留换行，不同的拒答也能回填。两档均经 SSE 复述原句，跨客户端访问返回 404，随后普通 Chat 答出 42。共两次模型启动、24 条 SDK 请求。四版 Python 与两版 Node SDK 另对原始响应完成 24 个回放请求。两份新容量记录均可还原原发行记录，34 个改写反例均被拒绝。 短验时设备登记为 rev690。 [真实语音与客户端回执](evidence/serve-chat-audio-history-parts-20261205/business.json)

设备已登记 rev690，服务意图为 STOPPED，自动回退指向实测的 rev686。两种程序之间取回了原 Batch 文件及已存聊天的逐 token 概率。独立的语音回退短验中，旧程序也成功转写了故障前生成的同一录音。长稳与冷启动检查入口均已绑定实际主包。24 小时实跑由用户安排，实际设备冷启动仍待验。 [登记、回退与操作入口](evidence/serve-version-prepare-history-20261205/issued.json)

Chat 语音续聊已修复三种历史消息处理错误。相同转写拆成多个文本片段时只进入提示一次，额外文字与转写之间保留换行，单独的拒答片段也能与音频 ID 一同回填。音频仍先按客户端和有效期查询。原版在同一组输入上复现三项失败，修复后八项 CPU 用例通过，含相邻的过期、跨客户端与原子性检查。 [原版失败与定向回归](evidence/serve-chat-audio-history-parts-20261205/cpu.json)

设备已登记 rev688，默认服务意图为 `STOPPED`，自动回退包为 rev686。七种错误在两档模型上均返回原请求的具体字段。隔离网关故障后，旧版接续了官方 Python SDK 默认序列化的真实工具调用，从真实 Files 工具回填中流式返回 rev682 和 STOPPED。随后独立 Chat 答出 42。主、轻配置共 20 条实机请求，托管切换另有 4 条。另有四版 Python SDK 的 12 条序列化对照。登记时启动模型 0 次，长稳和整机冷故障的操作入口已预检。 [发行与操作交接](evidence/serve-legacy-history-paths-20261204/delivery.json)

长稳交接会根据包内的容量记录选择语音请求。新采样器交替执行中文快读、慢读，并把合成的 WAV 原样交给 ASR。两种容量的四份真实录音经 8 次本机 HTTP 回放复核，旧包仍可重验原 MP3。38 项针对性 CPU 检查通过。24 小时实跑由用户安排。 操作入口已核对 738 项源文件与验收资料，以及 12 个编解码模块。 [计划与操作入口](evidence/serve-soak-sampled-speech-20261205/operator.json) [音频回放与反例](evidence/serve-soak-sampled-speech-20261205/cpu.json)

实机复现了跨四代容量记录的自动回退卡在模型启动前。相同登记在修复前校验用时 31.17 秒，超过原生 30 秒时限。修复后为 17.54 秒，登记及回退许可摘要相同。修复后新版完成两行 Batch，隔离网关退出，原监护进程切至 rev686。官方 Python SDK 用原 ID 取回相同批次和完整的 29,746 字节输出，后续 Chat 答 42。两次模型启动、10 个真实请求，另有六个 SDK 版本完成 42 个回放请求。实机短验时设备登记为 rev686。 [原始超时与版本校验](evidence/serve-version-prepare-history-20261205/cpu.json) [自动回退与客户端回执](evidence/serve-version-prepare-history-20261205/business.json)

Batch 创建与输入校验的修复已在 Thor 主、轻配置验证。官方 Python SDK 在每档创建后立即查询原批次，均返回 200，最终两行完成、失败为零，均可下载。两档合计 18 个请求、两次模型启动。每行 17 个 token 的全部 12 个候选概率与前一版一致。两档的存储工作进程都持续可用，独立 Chat 均答 42。450 毫秒延迟由 CPU 故障用例覆盖。此候选尚待登记。 [实机业务回执](evidence/serve-batch-admission-read-pins-20261205/business.json)

原生 Batch 创建和输入校验各复现了一次存储故障。私有读句柄已持久删除，确认延迟 450 毫秒，随后正常查询得到 object_cleanup_pending。已将成功操作释放读句柄的时限统一为本次请求剩余的 I/O 时限。真实确认丢失、提交结果不确定和失败退出仍走原有处理。原版两个用例都失败，修复版连同相邻场景共通过 10 项 CPU 检查。下一步用正式构建验证实际客户端。 [定向故障回归](evidence/serve-batch-admission-read-pins-20261205/cpu.json)

主配置在同一条消息的旧字段为空、现代工具参数出错时，返回了具体参数路径。随后 Node SDK 得到真实工具调用，经官方 Python SDK 默认序列化，保留了调用 ID 和七个消息字段。网关退出后，监护进程切换到已登记的 rev686。旧版接收该消息与 Files 工具的读数，通过 SSE 返回 rev682 和 STOPPED，普通 Chat 随后答出 42。这次切换共两次模型启动、四条 SDK 请求。 [工具回填、进程与租约回执](evidence/serve-legacy-history-paths-20261204/managed.json)

主、轻配置的同一候选均已通过跨接口回归。官方 SDK 在直接 Chat 和 Batch 中发送顺序一致的八个工具定义。每档两行输出都能从 Files 下载，每行 17 个 token 的全部 12 个候选概率与直接 Chat 相同。第二行从实际缓存恢复 1,104 个 token，批次用量也记录 1,104，之后独立 Chat 均答 42。两次启动共 18 个请求。首轮客户端在上传时递归排序 JSON，提示从 1,111 变为 1,119 个 token。保留了当时的 7 个请求和失败结果。两版原生渲染器已用上传原件复现差异。设备登记仍为 rev686，联合修复待发行。 [原生 TLS、概率和首次失败](evidence/serve-batch-finalize-cleanup-20261205/cache-batch.json)

Batch 读完输入、复核旧用量或拼接输出时，现在按正常对象 I/O 时限释放临时读取记录。Thor 上让已落盘的删除回执延迟 450 毫秒并暂缓进程回收，旧版返回 `503 object_cleanup_pending`。修复后两项新增回归与八项相关检查通过。通过原生 TLS 提交两行向量任务，下载的两行分别为 26,332 和 26,329 字节，四个 1,024 维向量与直接调用逐元素相同。一次模型启动、七次官方 SDK 请求，后续 Chat 答 42，同一存储进程继续运行。设备仍登记 rev686，等待公开检查和后续发行。 [实机与故障复现](evidence/serve-batch-finalize-cleanup-20261205/business.json)

同一份 1,111-token 文本提示在第 1,104 个 token 处分块时，原版会给最后七行选择解码内核，改变返回的 token 概率。修复后，官方 Python SDK 从整段、冷写入和热恢复三条路径取得的 17 行候选概率及完整 choice 事件逐项一致，热请求实际恢复了 1,104 个 token。两个程序的普通 Chat 都答出 42。两槽位跨过四个分块边界再解码一步，状态和输出均与同算术路径的独立调用逐位相同。定向对照使用 3 次模型启动、8 条 SDK 请求。此前另有 1 次启动、1 条请求因沿用研究分支 1,114-token 预期而停止；已用两版模板在 CPU 上定位到拒答格式提示的 3-token 差异。修复待登记，默认采样下的时钟拒答另行保留。 [数值、缓存与实机请求](evidence/serve-text-prefill-handoff-20261205/business.json)

两次公开检查在同一个签名 Ubuntu 镜像下载 LibreOffice 时耗尽 18 分钟，备用镜像都未被尝试。工作流现给每个镜像的索引更新和包下载分别留 60 秒和 330 秒。两处均失败时终止，全部包下载成功后才执行本机安装。本机用实际 timeout 和隔离的包命令复现原超时，五个正常、拒绝和慢速场景均按预期切换或终止。已提交等待同一版本的公开检查。 [超时与切换回执](evidence/serve-tool-history-error-paths-20261204/host-mirror-timeout.json)

设备已登记 rev686，默认服务意图为 `STOPPED`，自动回退包为 rev684。工具历史中的六类错误已能在两档模型上返回具体字段。隔离网关故障后，旧版使用新版刚生成的调用 ID，从真实 Files 工具回填中流式返回 rev682 和 STOPPED。随后独立 Chat 答出 42。主、轻配置共 18 条实机请求，托管切换另有 4 条。六版客户端另行完成 54 条回放。登记时启动模型 0 次，长稳和整机冷故障的操作入口已预检。 [发行与操作交接](evidence/serve-tool-history-error-paths-20261204/delivery.json)

用于发行的语音程序已在主、轻两档分别实跑。两档实际启动参数各有 114 项，唯一差异为 MTP 开关。每档用官方 Python SDK 合成并转写 Ryan 快读和慢读，又用普通 Chat 答出 42。四段 WAV 均与先前主档的对应音频逐字节相同，时长为 2.24 和 5.28 秒。两次启动共 10 条请求，设备原登记保持 rev684。九音色逐字结果仍按原来的 12/13 记录。 [两档实机记录](evidence/serve-tts-sampling-20261205/capacities.json)

原生 TTS 的主声学码与残差码现在共享同一请求的采样序列。九个音色经官方 SDK 和原生 TLS 完成了 13 次合成、13 次转写及一次普通 Chat。Ryan 快读从 9.20 秒缩至 2.24 秒，慢读为 5.28 秒，两段都准确转写；Vivian 的快慢指令也通过。逐字匹配由 10/13 升至 12/13。Vivian 中性语音的“你好”被识别为“您好”，独立上游生成和同一无文本提示的 ASR 重现这一处差异。九个音色的逐字门槛仍有一项未过，人工听感待验。本次保留实际受测二进制与原发行，后续签入可回退包。 [业务、采样与独立转写](evidence/serve-tts-sampling-20261205/business.json)

主配置生成查询 Files 发行记录的工具调用后，隔离网关退出。原监护进程切到已登记的 rev684，官方 Node SDK 将刚获得的调用 ID 和本机文件的读取结果回填。旧版在 SSE 中返回 rev682 和 STOPPED，随后普通 Chat 答出 42。指标记录了两次模型启动与四条业务请求，测试结束时端口和进程均已回收。两档容量记录可还原上一版，工具历史修复待设备登记。 [工具回填、进程与租约回执](evidence/serve-tool-history-error-paths-20261204/managed.json)

对 Ryan 的两条原始请求，官方 CPU 实现独立生成了 2.24 秒和 5.28 秒的语音。原生原版首次在第二帧选择了不同的声学码。改用请求内共享的采样序列后，原生候选在同一种子下独立生成，快读的 448 个码、慢读的 1,056 个码均逐项与官方一致。独立 ASR 没有收到原文，两段都转写为“你好，会议下午三点开始。”。原始错句仍保留；候选待服务入口验收，人工听感待验。 [音频、声学码与独立转写](evidence/serve-builtin-speech-20261204/upstream-generation.json)

主、轻两档各用 10 条官方 SDK 请求验证了工具回填。Python SDK 保留了空的 function_call 和真实 tool_calls；两档均读到本机发行记录，流式返回 rev682、STOPPED，随后独立 Chat 回答 42。两个旧的公开测试仍把孤立函数结果定位到整条消息。已在本机复现，并将两处期望改为实际返回的 messages[0].role，两项及三项相邻合同均通过。容量校验拒绝了 50 个篡改样例。接下来验证已登记旧包接手未完成的工具回合。 [两档实测](evidence/serve-legacy-history-paths-20261204/profiles.json) [公开用例复核](evidence/serve-legacy-history-paths-20261204/host-contracts.json)

Chat 客户端回放带有 `function_call: null` 的工具历史时，出错参数现指向实际填写的 `tool_calls`。缺少旧式函数结果会指向发起调用的消息，错误的后续角色会指向对应的 role。8 个定向反例中旧版错指 7 个，修正后全部命中。17 项原生用例通过。四版官方 Python SDK 默认序列化均会携带空旧字段。官方 Node SDK 在同一 Thor 进程收到 7 个带准确字段路径的 400，随后读取了项目实际发行记录。经 Python 3.55.1 默认序列化的工具回填通过 SSE 返回 rev682 和 STOPPED，独立 Chat 回答 42。候选待随包登记。 [反例与原生用例](evidence/serve-legacy-history-paths-20261204/cpu.json) · [实机业务](evidence/serve-legacy-history-paths-20261204/business.json)

设备已登记 rev684，默认服务意图为 `STOPPED`，rev682 已作为独立回退版本验证。两档模型各经过 6 次真实语音和 Chat 请求，监护进程又完成 9 次官方 SDK 请求。ASR 和 TTS 在内存写入受限时各返回 503，原模型均继续提供 Chat，余量恢复后完成转写和合成。网关切换后，旧版也完成转写、合成及 Chat。登记期间模型启动 0 次。Python 2.8.1 的三类接口共有 21 条实机记录。另有四版 Python 和两版 Node 对原始响应的 36 次本机回放，12 次 503 均保留了具体错误码。24 小时长稳和整机冷故障的操作入口已预检。 [发行与操作交接](evidence/serve-managed-weight-charge-20261204/delivery.json)

rev682 主档通过官方 Python SDK 合成了 9 个内置音色。13 次合成、13 次原始 WAV 无提示转写和 1 次独立 Chat 均成功，Chat 答 42。10 段转写与原文一致，Ono Anna、Dylan 的问候由“你好”变为“您好”。Vivian 快读和慢读分别为 2.16 和 6.48 秒，Ryan 快读为 9.20 秒、慢读为 3.04 秒，快读的转写偏离原句。13 个真实请求的 311 行提示构造与固定上游逐行一致。使用相同 ASR 权重的官方 CPU 实现也将两段问候识别为“您好”；Ryan 快读再次得到偏离原句的长文本。生成质量和正常播放听感仍分别待验。 [业务记录](evidence/serve-builtin-speech-20261204/business.json) · [独立转写](evidence/serve-builtin-speech-20261204/reference-asr.json)

已逐字节复现 rev682 的 Ryan 快读、慢读两段原始 HTTP 音频。固定实际生成的声学码历史，官方 CPU 模型对 155 个主预测和 210 个分组预测给出的分数全部符合现有 FP32 误差界，365 次比较的最高分码也全部一致。快读实际在第 115 帧结束，慢读在第 38 帧结束，两处官方结束概率分别为 99.79% 和 99.99%。原快读的内容偏差仍保留。本次比较覆盖已观测的历史，上游独立生成和正常播放听感仍待复核。 [声学码与原始音频对照](evidence/serve-builtin-speech-20261204/acoustic.json)

会话缓存故障短验现从暂停其 I/O 子进程时计时。Thor 给首个健康块加 450 毫秒延迟后，旧用例用时 2461 毫秒，触发 2300 毫秒断言；实际故障等待为 2000 毫秒，只复制了一块，后续状态未发布。相同延迟下修正后的用例完成了跨代重建，正式源码的四项定向 CPU 检查均通过。PR #323 已保留原始 CI 失败，下一步核对修正提交的两项公开检查。[测试记录](evidence/serve-managed-weight-charge-20261204/ci-cache-restore-deadline.json)

四版 Python 和两版 Node 官方 SDK 均能把 6 种工具历史错误解码为 BadRequestError，保留完整字段路径。六版客户端都解析出函数调用，回填真实发行记录后读完结构化 SSE，并收到独立回答 42。54 次本机 HTTP 回放逐项比对了来自同一真实主配置模型的请求内容及响应字节。两档直接访问 Thor 的 18 次请求由 Node 7.47.0 发出。待按已核对的主、轻配置封包。 [客户端逐项回执](evidence/serve-tool-history-error-paths-20261204/sdk-replay.json)

托管语音切换的前两次尝试也已归档。首次在启动模型前发现子进程的 core 文件限制不符；第二次遇到并行 CPU 用例，GPU 租约中止，收尾时核对并移除了已空的私有资源组。两次均未发出业务请求。错开用例后，第三次完成两次模型启动和 9 个 SDK 请求，生产登记保持 rev682。下一步按两项公开检查结果推进可回退发行。 [三次尝试回执](evidence/serve-managed-weight-charge-20261204/switch-attempts.json)

语音权重候选已完成两档容量校验和封包。已有的 12 次 SDK 请求覆盖了 ASR、TTS 在受压时各自返回 503、同一进程继续 Chat 及之后恢复。轻量档补录用了 1 次启动、0 次生成，两档各核对 114 项实际启动参数。40 个篡改样例被拒绝，新记录可以还原上一版。监护模式又实测了 9 个官方 SDK 请求、2 次启动。ASR 与 TTS 分别受压时，原进程均答出 42。网关故障切换后，独立的 rev682 进程完成转写、合成和 Chat。私有内存域已回收，内核 OOM 为零。设备仍登记 rev682，候选待发行。 [配置、封包和原始证据](evidence/serve-managed-weight-charge-20261204/capacity.json)

轻量配置也通过了工具历史短验。官方 Node SDK 在主、轻两档分别收到 6 个带具体字段的 400；随后两次工具回合均读到本机真实的 rev682 发行记录，流式回答与工具内容一致，独立 Chat 均答 42。两档共 2 次模型启动、18 个 SDK 请求，各核对 114 项启动参数。新容量记录可逐字节还原上一版，38 个篡改样例均被拒绝。此项修复尚待发行。 [两档实机回执](evidence/serve-tool-history-error-paths-20261204/profiles.json)

PR #320 的推送检查通过，PR 检查在 Responses 部分启动失败用例中超时。该用例原先比较整个进程的线程数量，较早线程退出会影响结果。Responses 和 Batch 的用例现逐个检查线程 ID。新增反例保留一条替代线程，确认它能被发现。Thor 用当前源码重建后，4 项 CPU 用例通过，覆盖实际任务恢复和扫描器重试。下一步复核本次提交的两项公开检查。 [CI 失败与本机验收](evidence/serve-managed-weight-charge-20261204/ci-thread-cleanup.json)

Chat 的工具历史现在能把错误定位到具体调用、参数或回填 ID。旧版的 21 个反例中，20 个只报 `messages`，另一个误指向 `content`。55 项定向 CPU 用例通过。实机官方 Node SDK 收到 6 个带准确字段的 400；随后模型调用只读工具，客户端读出 Files 发行回执，同一进程在 SSE 中返回版本 682 和状态 STOPPED，独立 Chat 答出 42。共 1 次模型启动、9 次 SDK 请求。这项工具历史修复已在候选程序验证，待随包登记。 [原生反例与回归](evidence/serve-tool-history-error-paths-20261204/cpu.json) · [实机工具闭环](evidence/serve-tool-history-error-paths-20261204/business.json)

设备已登记 rev682，默认服务意图为 `STOPPED`，回退版本为 rev680。Files 接受客户端两种过期策略编码。实际切回旧版时，原客户读回 3868 字节原文件和 7200 秒有效期，其他客户读取返回 404，两端的 Chat 均答出 42。首次登记在写入切换意图前发现清单缺少模型历史摘要。补齐后沿用原请求继续，13 份受保护的记录逐字节一致。登记过程启动模型 0 次。24 小时长稳和整机冷故障均已完成入口预检，实跑待安排。 [发行与操作交接](evidence/serve-file-expiration-form-20261204/delivery.json)

ASR 和 TTS 受压时，四版 Python 与两版 Node SDK 均将实机返回的 503 解码为 `InternalServerError`，并保留各自的资源耗尽错误码。36 次本机 HTTP 回放使用原始响应体，六版客户端均读回中文转写、24 kHz WAV 和 Chat 答案。另表记录 Python 2.8.1 在主、轻两档真实服务上的 12 次请求。 [客户端回放与原始响应摘要](evidence/serve-managed-weight-charge-20261204/sdk-replay.json)

Chat 嵌套字段报错已从 rev674 随默认包发行。核对 rev672 至 rev680 的五个登记包，rev672 使用旧实现，随后四包的请求校验和模板源码摘要均与已测修复一致。原候选的 14 次 SDK 请求包含 11 次带字段路径的 400 和 3 次正常流式回答。A01 已补登记首次发行版本，原始候选实测记录仍可查。 [登记包与 SDK 回执](evidence/serve-chat-field-paths-20261204/registered.json)

合入语音修复的清单后，Files 分支仍有一处差异。容量读取器已更新，清单还记录着旧摘要。现已核对封包内的实际读取器并更新这一项。Thor 的 1,423 个源码锚点及 41 项变异检查通过，换回旧摘要或全零摘要均会报错。 [清单与已测封包](evidence/serve-file-expiration-form-20261204/inventory.json)

语音权重改动的两项公开主机检查都发现 6 个服务源码摘要尚未更新。Thor 复现了同一差异；复核实现后补登记 1 个新头文件、更新 5 个原有条目。1,423 个源码锚点和原有 41 个变异检查均通过，逐项恢复任一旧值都会被拒绝。1,123 个编译协议输入和已测引擎的摘要均与业务短验一致。 [原失败与定向复验](evidence/serve-managed-weight-charge-20261204/inventory.json)

Files 的两个容量配置均能还原旧版记录，24 个错误样例被拒绝。真实监护实例从 Files 候选切回 rev680 后，另一进程读回同一份文件和 7200 秒有效期，跨客户读取返回 404。切换前后的 Chat 都答出 42。共 2 次模型启动、8 个 SDK 请求和 1 个原始上传请求，首轮客户端对文件 ID 格式作了额外假设，在注入故障前停止，原记录已保留。设备默认仍登记 rev680。 [切换、授权和容量记录](evidence/serve-file-expiration-form-20261204/managed.json)

主配置启用 MTP 后也通过了语音权重写入受压短验。主、轻配置各用同一进程完成 6 个官方 SDK 请求，两次内存拒绝后 Chat 均返回 42。恢复余量后，两档转写相同，合成 WAV 的摘要也完全一致。两份租约分别记录了 78 和 83 次设备采样。主配置另核对了实际进程的 114 项启动参数和 TLS 返回的能力声明。设备仍登记 rev680，整机物理硬限额还有待验证。 [双配置业务记录](evidence/serve-managed-weight-charge-20261204/profiles.json)

隔离配置上，ASR 和 TTS 的真实权重读取进程退出后，原模型的驻留内存又分别增长了 35.9 和 35.0 MiB。此时把可用余量收紧到 384 MiB，两次上传分别返回专属的 HTTP 503，已发布的辅助权重均为 0 字节。原进程在两次拒绝后都答出 42。恢复余量后，中文转写正确，语音合成返回 24 kHz、30,720 帧的单声道 WAV。整轮 1 次启动、6 个 SDK 请求、83 次严格采样，内核 OOM 为零。初次观测过早退出的记录已保留。设备默认仍登记 rev680。 [实机请求、内核计数与首轮记录](evidence/serve-managed-weight-charge-20261204/business.json)

在 Thor 独立的 128 MiB 内存域中，按生产 ASR 的 CUDA 路径写入 32 MiB 后，GPU 核对了全部 8,388,608 个字。256 MiB 分配也返回成功，进程却在写入阶段被内核终止。CPU 先写的对照出现同样结果。ASR 和 TTS 的候选实现现按最多 4 MiB 目标数据复查既有 512 MiB 余量，普通 CUDA 错误仍走设备故障路径。39 项定向主机检查通过，服务实际受压、同进程 Chat 和转写恢复待验。 [设备计量](evidence/serve-managed-weight-charge-20261204/device.json) · [主机回归](evidence/serve-managed-weight-charge-20261204/cpu.json)

主配置和轻量配置的真实模型均已通过 Files 过期策略业务短验。官方 Node SDK 的拆分字段和浏览器 JSON Blob 分别保存了 3600、7200 秒的有效期，按文件 ID 读回的项目记录逐字节相同。另一客户读取返回 404，混用编码返回 400，原模型继续答出 42。共 2 次模型启动、12 次 SDK 请求和 4 次原始 multipart 请求。另行离线采集的四个 Python 和两个 Node SDK 均产生拆分字段。短验时登记版本为 rev680，Files 候选待发行。 [模型业务记录](evidence/serve-file-expiration-form-20261204/business.json)

Files 上传的原生 TLS 入口已复现并修复过期策略解析缺口。旧版把 JSON 形式的 `expires_after` 返回为 HTTP 400。修复后的对象存储可以读回 SDK 拆分字段、JSON 对象和浏览器 Blob 上传的三个文件，过期时间与内容均相符。八种无效请求均返回 400，另一客户的三次读取返回 404。主机短验启动模型 0 次，模型业务短验及设备发行待办。 [原请求与定向验证](evidence/serve-file-expiration-form-20261204/cpu.json)

设备已登记 rev680，默认服务意图为 `STOPPED`，回退目标为已验收的 rev678。ChatKit 浏览器遇到写入结果不确定时保留原对象 ID 和重试指示。修复历史校验重复工作后，真实自监护切换保住了原客户的工具回答，另一客户访问得到 404。发行登记启动模型 0 次。24 小时长稳与整机 NVML 冷故障入口均完成预检，实跑仍待安排。 [发行与操作交接](evidence/serve-version-preparation-20261204/delivery.json)

修正后的 ChatKit 候选已由同一个自监护进程完成实际版本切换。主程序先就绪，隔离网关故障后，已登记的 rev678 旧程序接管。9 次 SDK 请求中，原客户读回已有工具回答 672，新问题答出 42，另一客户读取同一对象返回 404。两次模型启动均已清理，设备默认仍是 rev678。[实机启动与回退记录](evidence/serve-version-preparation-20261204/business.json)

ChatKit 候选首次通过自监护入口启动时，275 秒内没有取得模型启动许可。隔离实例随后按停止意图退出，430 次 NVML 采样均无计算进程。使用同一份登记做 CPU 对照，旧版版本准备耗时 29.69 秒，接近 30 秒限时。复用本次已完整核验的同一前版记录后耗时 16.50 秒，返回结果和持久状态逐字节相同。36 项定向用例通过，候选的实机启动与回退仍待复验。[CPU 对照与原启动记录](evidence/serve-version-preparation-20261204/cpu.json)

设备已登记 rev678，保留 STOPPED 意图。满盘后写入结果不确定时，服务向官方 SDK 返回原对象 ID 和重试指示。自动版本回退已登记为真正的 rev676 旧程序。两组隔离切换共完成 18 次 SDK 请求，原客户读回故障前的数据，跨客户访问返回 404。发行登记启动模型 0 次，长稳和整机冷故障操作入口均完成预检。 [设备发行与操作交接](evidence/serve-distinct-version-fallback-20261204/delivery.json)

主、轻配置的 ChatKit 写入恢复已进入可回退的容量验收记录。两次独立租约共 22 个业务请求，均在同一模型进程上读回唯一的一次线程提交。新读取器能逐字节还原两份旧记录，拒绝了 24 个错误样例，包括重复提交、混用租约和误报时钟质量通过。组合包尚待设备登记。[容量验收](evidence/serve-chatkit-uncertain-retry-20261204/capacity-qualification.json)

签发的 ChatKit 会话在主、轻配置都把 UTC 送进了模型。实际编码时，两档的开启请求仅相差当前时间，关闭请求的 178 个 token 逐个相同。把同一组 184 个输入 token 用同一种子重放，两档都拒答。一次关闭时钟的生成还复述了缺失提示。已为签发后的真实模板增加主机回归。补充时钟说明的对照仍答错两个时间，保留原模型行为和回答质量待验项。[实机记录](evidence/serve-agent-clock-context-20261204/comparison.json)

同一组合程序在轻量配置上也完成了 ChatKit 写入恢复。客户端只提交一次操作，遇到未知结果后从原线程读回版本 3，普通 Chat 在同一进程答出 42。时间回答仍有缺口。启用时钟时，第一次回答拒绝提供时间，换成日常问法后又返回了关于拒绝格式的文字；关闭时钟的对照正确返回 `NO_CLOCK`。两条错误答案均已保留，六个签发和排队时钟输入的 CPU 用例通过。轻量配置的时间回答及根因仍待解决。 [两次轻量实测和定向 CPU 结果](evidence/serve-chatkit-uncertain-retry-20261204/light.json)

已经从应用分支用标准 CMake 目标构建同时包含 ChatKit 写入恢复和工作流时钟的程序。1,350 份来源文件与 Git 逐一相符，1,122 项原生协议输入与应用分支全部一致。实机上，原会话读出正确的 03:51 UTC，关闭时钟后新签发的会话返回 `NO_CLOCK`。随后原线程的写入确认丢失，浏览器禁止重试，客户查回唯一一次更新，同一进程继续答出 42。合计 1 次模型启动、11 个 HTTP 请求，官方类型解析了 36 个流事件。设备登记仍为 rev676，组合候选等待可回退发行。 [构建来源与组合实测](evidence/serve-chatkit-uncertain-retry-20261204/joined.json)

在 Thor 隔离实例中，ChatKit 操作已保存线程标题，测试文件系统随后向对象进程返回一次目录同步错误。浏览器收到进度和一次 `allow_retry=false` 终态。原客户按原线程 ID 读回标题和原消息，版本从 2 升至 3，写入计数为 1。同一模型继续答出 42。短验共 1 次模型启动、8 个 HTTP 请求，20 个设备文件摘要一致。首次限盘时操作正常完成，已保留为对照。候选尚待发行，另一个候选验证过的工作流 UTC 修复仍需并入实际发行程序。 [线程回读、模型与租约回执](evidence/serve-chatkit-uncertain-retry-20261204/business.json)

ChatKit 已开始流式响应后，写入或工具调用结果未知时，客户端现在收到 `allow_retry=false`。从已存 Responses 终态继续读取时，浏览器会提示先查看原线程。原版在三条错误路径的六种组合中都给出了可重试提示。固定版本的官方 ChatKit 类型解析了修复前后共 32 个原生事件，十个对照保持原行为，包括仍可重试的限流。两项旧版回归失败已保留，修复后九项定向 CPU 用例通过。设备发行待验。 [原生事件与官方解析结果](evidence/serve-chatkit-uncertain-retry-20261204/cpu.json)

rev676 的公开 push 检查有三项二进制存储用例失败，日志给出 `object_cleanup_pending`。Thor 上延迟回收旧工作进程，复现了请求队列已空、退出尚未确认的窗口。测试现在等到对象域实际回收旧进程再读回原文件。13 项二进制存储用例和失败的 3 项复验均通过，重复写入的保护和设备程序保持原有合同。下一步复核更新提交的公开检查。 [原始 CI 与延迟回收复验](evidence/serve-object-store-initialization-20261204/binary-reap-ci.json)

自监护进程已在隔离实机验收中两次切换到不同的旧程序。设备登记的 rev676 回到 rev674，带登记保护的候选包回到 rev676。每次都只对本次测试拥有的原生网关发出一次致命信号。同一 Guardian 完成切换，原客户读回会话和回答，此前存储的工具结果仍为 672，跨客户读取返回 404，新 Chat 答出 42。两次租约共启动 4 个模型、完成 18 次 SDK 请求，端口及进程均已回收。另有两次驱动预备失败，均发生在模型启动前。下一步发行带登记保护的候选包。 [故障、程序与业务回执](evidence/serve-distinct-version-fallback-20261204/business.json)

发行候选引擎记录的 1,350 份源码已逐文件对照 Git 内容，全部摘要一致。推理程序和原生网关改动的两个 C++ 文件与已审主线逐字节相同。历史构建使用的源码可以从发行分支的提交历史中检出。下一步在隔离实例中验证真实旧程序的自动接管。 [源码与程序摘要](evidence/serve-distinct-version-fallback-20261204/core-source.json)

长稳与冷启动交接使用的源码校验器已核对候选网关的全部 86 个构建输入。已登记的旧源码与候选差一份网关文件，应用主线与独立构建在两份输入上有差异，两者均触发了预期的拒绝。与实测程序相符的源码提交为 `8bc7f1076e8605786340565a2a6f605cea93c70b`。对候选包和实际旧包内的 OpenAPI 声明重新比对，范围内 231 个方法有 219 个响应声明匹配，用户暂缓的 12 个方法仍列在清单中。此次预检启动模型 0 次。 [构建输入及方法清单](evidence/serve-distinct-version-fallback-20261204/operator-source.json)

两档满盘写入的实测记录已绑定到候选包。20 个反例覆盖重复 POST、错误的会话 ID、网关或租约，两份前版容量记录均可逐字节还原。已核对 262 个封包文件，并通过包内发行命令使用的代码验证，候选程序可登记 rev676 为自动回退，旧程序的客户与容量合同匹配。设备发行仍待完成。 [两档配置](evidence/serve-ambiguous-write-retry-20261204/qualification.json) · [封包与真实旧版本](evidence/serve-distinct-version-fallback-20261204/guarded-package.json)

自动版本回退登记现在核对推理程序、原生网关及随包服务代码。在两个真实封包上复现了原问题。只改变 native-build.json 的键顺序就能获得不同清单摘要，旧登记允许把同一程序作为自己的回退。新登记拒绝这组包，接受已验收的 rev674 程序作为 rev676 的回退。45 项定向 CPU 检查通过，包含旧登记重放和写到一半的旧意图续办。真实进程切换另行验收。 [登记、旧包与定向回归](evidence/serve-distinct-version-fallback-20261204/registration.json)

设备已登记 rev676，运行意图为 STOPPED。主包包含对象存储首次写入修复，自动回退登记指向已验收的 rev674 主包和不同的推理程序。两档实测均可在对象目录满盘时继续生成文本，空间恢复后原进程重新提供会话与 Responses 的持久化。自监护主包恢复了旧版留下的 7 字节标记，另行测试的同版副本读回主包写入的数据和前版工具结果 672，跨客户读取返回 404。两次封包业务启动共 9 次 SDK 请求。正式登记启动模型 0 次，13 份客户与恢复状态通过校验。rev674 的主包与回退包均已核验，并已更新长稳与整机 NVML 冷故障的操作入口。 [设备登记与交接](evidence/serve-object-store-initialization-20261204/delivery.json)

原生 TLS 下，主档和轻量档都在独立 4 MiB 文件系统只剩一个空闲块时写出了事务日志。官方 Node SDK 收到 503 和原会话 ID，两档各只发出一次创建请求。同一模型在满盘期间答出 42，释放空间后均按原 ID 读回新旧两条会话。两次通过的租约共 10 个 SDK 请求、192 次严格监控采样。首次主档在存储工作进程的 60 秒重启窗口结束前读回，收到三次只读 503，已单独保留。这项实测使用候选程序，设备当时登记为 rev674。 [实机请求、回读与原失败](evidence/serve-ambiguous-write-retry-20261204/business.json)

创建会话时，存储已提交但回执超时，旧版默认 Node SDK 一次调用会发出三次 POST，生成三个可读会话。修复后的核心在明确返回 `object_commit_unknown` 等结果时发送 `X-Should-Retry: false`，原生网关透传该指示。四版 Python 和两版 Node SDK 经原生网关及可选 nginx 的 12 个用例均只写入一次，随后均按原 ID 读回同一条记录。17 项原生 HTTP 与网关检查、6 项 Node 会话回归通过。当前完成 CPU 验证，下一步用发行候选作实机业务短验。 [SDK 请求与读回](evidence/serve-ambiguous-write-retry-20261204/wire.json) · [回归与程序来源](evidence/serve-ambiguous-write-retry-20261204/cpu.json)

服务清单已同步到两个封包内实测的 v139 配置读取器。1,422 份源码登记和 41 项清单反例通过复核。 [源码清单复核](evidence/serve-object-store-initialization-20261204/reader-inventory.json)

主、轻配置在对象目录写满时都能继续回答普通 Chat，释放空间后，官方 Node SDK 在原进程上创建并读回会话和 Responses。主包通过自监护入口启动后将旧版遗留的 7 字节格式标记恢复完整，写入新会话和回答。备用包读回这两条记录及前版工具结果 672，另一客户访问同一旧结果收到 404，独立 Chat 答出 42。两个封包共启动 2 次模型、执行 9 次 SDK 请求。20 个设备文件的摘要一致，可还原两份 rev674 配置。下一步登记这两个封包。 [配置与租约](evidence/serve-object-store-initialization-20261204/capacity-inputs.json) · [封包实测](evidence/serve-object-store-initialization-20261204/managed-recovery.json)

设备已登记 rev674，运行意图为 STOPPED。主档与轻量档均可整体裁剪历史代理调用，并向 Chat 和 Responses 客户端返回各自真实的错误字段。两个恢复包在已登记的客户端额度下共完成 34 次 SDK 请求、4 次模型启动，原客户的工具回填均取到发行号 672，独立 Chat 均答 42。登记期间启动模型 0 次。此前发行的 rev672 主包与回退包均已核验，已预检长稳和整机 NVML 冷故障的操作入口。 [设备登记与操作交接](evidence/serve-responses-budget-fields-20261204/delivery.json)

对象存储首次写入遇到磁盘满或短写时，格式标记现在原子发布。旧版遗留的标记前缀可在空库内恢复，含有客户对象、事务日志或未知数据的目录继续报告错误并保留原件。33 项 CPU 检查通过。在 4 MiB 独立文件系统实际写满时，同一模型进程的普通 Chat 仍回答 42。释放空间后，第二次只读探测确认对象存储可用，官方 SDK 成功新建并读回会话和回答 42 的 Responses 记录。本次在 rev672 登记期间验证候选程序，下一步完成主线审查与可回退发行。 [实机回执](evidence/serve-object-store-initialization-20261204/business.json) · [CPU 对照](evidence/serve-object-store-initialization-20261204/cpu.json)

设备登记的 4,096-token 客户端在两个候选包上都收到精确的 Chat 视频帧和 Responses 输出额度错误。模型重建与网关接管后，两个客户各自读回原工具调用，回填真实发行号 672，独立 Chat 均答出 42。恢复后错误的代理调用 ID 定位到原字段，合法的一对调用和结果可正常计数。两次短验共 4 次模型启动、34 次官方 SDK 请求。主档和轻量档的记录均能还原设备已登记的 rev672，包含新代码的发行登记仍待完成。 [实机恢复](evidence/serve-responses-budget-fields-20261204/managed-recovery.json) · [封包与回退证据](evidence/serve-responses-budget-fields-20261204/qualification.json)

Responses 上下文超限的错误现在返回公开字段 `input`。原先主、轻两档在关闭裁剪或保留当前结果时都会返回内部字段 `messages`。修复后，官方 Node SDK 在两档的创建、自动裁剪和 token 计数上均收到 `input`，相同输入走 Chat 仍返回 `messages`，输出额度拒绝返回 `max_output_tokens`。两档在裁掉旧工具历史后均答出 42，存储中保留全部原始输入。43 项定向 CPU 检查及 16 次实机 SDK 请求通过。 [实机对照](evidence/serve-responses-budget-fields-20261204/business.json)

主档和轻量档经官方 Node SDK 实测，超过 8,192 token 上下文的旧代理记录可整体裁掉，两个回答均为 42，保存的三条原始输入仍可完整读回。当前结果本身超限时返回上下文错误，错误的调用 ID 仍定位到原字段。共 2 次模型启动、10 次 HTTPS 请求，两种上下文超限还会把内部字段 `messages` 返回给 Responses 客户端，字段映射继续修复。设备登记为 rev672。首轮驱动误从运维端口读取能力，额外启动 1 次，业务请求数为 0。 [实机回执](evidence/serve-responses-agent-context-20261204/business.json)

PR #300 的媒体回归现分别检查整帧类型错误及帧内 URL 类型错误。首轮公开 CI 有一条旧断言失败，Thor 已复现。更新断言后的 28 项定向 CPU 用例通过，帧内 URL 的结果与已有 Python SDK 实机回执一致。 [媒体字段回归](evidence/serve-chat-field-paths-20261204/media-location-ci.json)

Responses 自动裁剪现在按调用 ID 将多代理历史调用和结果一起处理。旧版在两个回归输入上失败：一个本可裁剪的历史被拒绝，另一个超长的当前结果返回错误类型。修复后的 16 项定向 CPU 检查通过。 [CPU 与原生候选证据](evidence/serve-responses-agent-context-20261204/cpu.json)

现行 Chat 模板验收脚本已对齐发行中的回答编码提示、默认推理强度和嵌套错误路径。用同一原生预检程序和真实分词器，16 个合法输入的完整提示字节与 token ID 均匹配，3 个非法输入均返回预期字段。更新前后原生输出逐字节一致。 [模板与分词回执](evidence/serve-chat-field-paths-20261204/tokenizer.json)

轻量回退配置也通过了 Chat 错误定位实机验收。该配置实际关闭 MTP，Node SDK 收到精确的流式选项错误，随后在同一进程答出 42。两档合计 2 次启动、14 次 HTTPS 请求，GPU 租约均正常结束。当前测得的是候选程序。 [两档回执](evidence/serve-chat-field-paths-20261204/capacities.json)

Chat 请求里写错嵌套字段时，HTTP 400 和官方 SDK 的 `error.param` 现能指出具体字段，键名里的点和方括号按原样保留。旧实现在 16 个输入中有 14 个定位不准。修复后，Thor 上 35 项定向 CPU 检查通过。Python 3.55.1 和 Node 7.47.0 通过 TLS 共收到 10 次精确的类型化错误，两个合法流均答出 42。短验使用独立候选，设备当时登记为 rev670。 [CPU 对照](evidence/serve-chat-field-paths-20261204/cpu.json) · [实机回执](evidence/serve-chat-field-paths-20261204/business.json)

四版 Python 和两版 Node SDK 在实机主包上分别完成 3 次错误请求和 1 次正常 Chat 流式调用，首次共 18 个错误、6 次生成。第二次启动仅补录 12 个 Responses 原始查询串，共 36 次 SDK 调用、6 次生成。错误类别、字段名和请求 ID 均能从官方异常读取，六次回答均完整结束并返回 42。矩阵同时列出历史业务状态、实机流、接管后的续读及录制终态。测试时设备登记为 rev670，已核验同一主包随后随 rev672 发行。 [两次实机回执](evidence/serve-inference-sdk-matrix-20261204/business.json) · [兼容矩阵](evidence/serve-inference-sdk-matrix-20261204/matrix.csv)

设备已登记 rev672。两次真实故障接管都保留原客户的 Responses 历史及待回填的工具调用，原记录中保留发行号 668，新执行的工具读取当时的发行号 670，独立 Chat 答 42。共 4 次模型启动、26 次 SDK 请求，未重新执行历史托管工具。安装保持 STOPPED，rev670 的主包和回退包均已核对。长稳与整机 NVML 冷故障均只完成操作入口预检。 [设备登记与操作交接](evidence/serve-hosted-tool-history-20261203/delivery.json)

同一提交的 PR 检查通过，push 检查在 Responses 后台启动回执丢失用例超时。原用例给包括替换工作进程在内的每次存储操作仅 250 毫秒。在 Thor 上给替换进程启动增加 600 毫秒，复现了同一断言；远端日志未记录逐进程耗时。用例现使用正常存储时限，所有权释放仍须在 5 秒内完成，并核对实际提交的四个事件、连续序号、进程回收及执行器零调用。修订后的两次正常和三次延迟复验全部通过。下一步等待修订提交的两项主机检查。 [原失败与定向复验](evidence/serve-hosted-tool-history-20261203/unknown-start-ci.json)

PR #298 已合入主线。Thor 的 659 个原生输入对照全部符合预期，其中 3 个输入仅由 HTTP 规范接纳。在两个独立的封包上，模型进程重建与网关切换均保留原客户的 Responses 历史和待回填的调用 ID。旧工具结果仍是 668，新工具读取到实际版本 670，独立 Chat 答 42，跨客户读取均返回 404。修复资格校验后，两次接管共 4 次模型启动、26 次 SDK 请求，未重放历史托管工具，20 份受保护记录保持一致。已核对升级及回到 rev670 的部署目标，设备仍登记 rev670。下一步提交这两份封包的登记与运行交接。 [实机恢复](evidence/serve-hosted-tool-history-20261203/managed-recovery.json) · [主线与原生对照](evidence/serve-hosted-tool-history-20261203/main.json)

首次网关切换短验在故障注入前超时。启动期间先后观察到 6 个版本登记进程，未发出业务请求。在同一对实机包上独立重放，版本登记耗时由 30.23 秒降至 15.76 秒，生产限时仍为 30 秒。修复移除了读取每一代历史时重复执行的写入回读。登记内容、两份完整包资格和切换许可的摘要逐项一致。主、轻两档重新写出的记录均逐字节一致，同内容但不同编码的反例被拒绝。12 项 CPU 检查通过。此前备用包已实际完成模型重建和工具回填。修复后的两份独立封包继续验收，设备登记为 rev670。 [原失败与逐项对照](evidence/serve-hosted-tool-history-20261203/prepare-deadline.json)

A04 的最后一项已由 rev670 交付。原始 SDK 与 SSE 记录覆盖旧式、自定义和并行工具调用。模型进程替换及网关切换后，原客户均完成提交，重复回填被拒绝，另一客户无法读取原记录。主包、备用包和 rev668 的回退目标已核验。剩余的 Responses 托管工具与媒体历史组合继续归 A07 跟进。 [设备发行](evidence/serve-chatkit-terminal-history-20261203/delivery.json) · [Chat 协议回执](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json)

rev670 已登记。模型重建或主包切换到回退包后，原客户都能继续处理故障前的工具调用。两次实机回填均答出当时实际登记的发行号 668，重复回填返回 409，另一客户读取返回 404。设备发行意图为 STOPPED，保留 rev668 的两份回退产物。24 小时长稳与整机 NVML 冷故障均完成交接入口检查，实跑分别由用户安排和等待维护窗口。 [设备登记与操作交接](evidence/serve-chatkit-terminal-history-20261203/delivery.json)

公开 CPU 检查现在从 Chat 请求 schema 和发行 OpenAPI 计算兼容矩阵的三项数字。此前实际已有 53 个字段、167 个路径及 246 个方法，旧文档仍列 38 个字段和 10 条路由。3 项范围用例通过。5 个独立对照验证旧数字、新字段、新路径及新方法都会触发检查，路径级参数不会计作方法。下一步随恢复配置一起核对主线检查。 [应用矩阵](APPLICATION_SERVICE.md#api-兼容矩阵)

应用兼容矩阵现按发行 OpenAPI、Chat 请求 schema 和官方 SDK 的实际记录标明范围。Chat 有 53 个顶层字段，发行文档包含 167 个路径上的 246 个 HTTP 方法。rev668 在 231 个范围内方法中有 219 个成功状态码与官方一致。116 组历史业务记录覆盖这 219 个方法与六版 SDK 的 1,314 个组合。另回查三组实机工具业务的 22 次历史 Chat 和 90 份原始记录，确认旧式、自定义及并行工具的回填，取消与截断后工具均未执行。下一步在实机登记 ChatKit 恢复包，并验证 Responses 工具历史的跨进程续读。 [兼容矩阵](APPLICATION_SERVICE.md#api-兼容矩阵) · [工具调用回执](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json)

主档和轻量档的恢复配置已分别绑定到各自的实机程序、工具历史和独占租约。7 项配置读取测试通过。实际封装源码与前一实机版本相比有 2 个运行时输入变化，均与 PR #298 一致。与当前提交的全部 1,122 个运行时输入相比，另有 9 个签名工作流 UTC 相关文件不同。已核验两条旧租户记录，恢复客户端在 CPU 上通过 5 项接口检查和 7 项存储、HTTP 回执检查。下一步在发行包上验证进程替换后原客户回填同一调用。 [封装来源](evidence/serve-hosted-tool-history-20261203/package-source.json) · [恢复客户端检查](evidence/serve-hosted-tool-history-20261203/recovery-client-cpu.json)

PR #298 的两项公开检查都发现 Responses 对照文件仍引用旧类型图。已从固定的官方 SDK 和 HTTP 规范重建 659 个用例。原 647 个用例的 SDK 判定和诊断逐项一致。HTTP 允许缺少网页搜索动作的三种历史记录，显式空动作、未知动作、未知状态和缺少 ID 的 12 个反例均被独立校验拒绝。发行程序沿用主档和轻量档的实机结果。下一步核对修复后的原生测试与公开检查，再进行跨进程恢复验收。 [SDK、HTTP 与原失败记录](evidence/serve-hosted-tool-history-20261203/item-oracle.json)

Responses 现在能接收网页搜索和代码解释器产生的失败、进行中工具记录。已用 5 个失败用例复现旧行为，修复后 16 项定向检查通过。Thor 主档与轻量回退档各通过官方 Node SDK 发起 9 次 HTTPS 请求，原样回传两份实机历史后读出发行号 668，续聊答出 42。每档两回合均未再次执行工具，跨客户读取返回 404。设备在本次短验中保持 rev668 登记。下一步接续候选的合入与发行。 [原生回归](evidence/serve-hosted-tool-history-20261203/cpu.json) [实机回放](evidence/serve-hosted-tool-history-20261203/business.json)

故障前通过 OpenAI Node SDK 发起的 ChatKit 工具调用，在模型进程重建和主包切换后都能继续。同一客户用新会话回填一次，两次均得到真实发行号 668。重复回填返回 409，另一客户读取原记录返回 404，独立 Chat 均答出 42。两条恢复路径共启动模型 4 次、生成 6 次、发出 22 次 SDK 请求，严格租约采集 830 次。已核验升级及回到 rev668 的部署入口，当时设备仍登记为 rev668。 [两条恢复记录](evidence/serve-chatkit-terminal-history-20261203/managed-recovery.json)

实际封装程序与设备原版本相比，5 个 C++ 文件和 1 份来源清单发生变化。已逐一核对 1,350 个构建输入，实机程序绑定来源提交 74c43467faab。主线另有独立改动，实机证据以这份发行源码为准。 [封装来源](evidence/serve-chatkit-terminal-history-20261203/package-source.json)

主、轻两档的 ChatKit 发行配置已绑定到各自实机进程、模型程序、协议摘要和 GPU 租约。11 项针对性 CPU 检查通过，修改答案后重新计算摘要、互换容量或租约的反例均被拒绝。主包和回退包已分别封装，设备当前登记为 rev668。两包的 OpenAPI 声明覆盖范围内 231 个方法中的 219 个，另外 12 个仍待实际资源。[配置依据](evidence/serve-chatkit-terminal-history-20261203/registered-base.json)

旧版 ChatKit 线程可能在换题后继续展示早先截断的函数调用。已复现管理接口返回 200 并多给一项。现在按同一客户、线程及原始 Responses 回溯，逐项核对调用身份和参数，保留已经确认的历史项。来源已删除的未核实项在内部保留。21 项 CPU 检查通过。在两个独立的旧设备记录副本上，真实浏览器均保留了原有四项，恢复后答出 42，新工具会话按默认配置答出 668，共 6 次生成。 [旧线程迁移与两档短验](evidence/serve-chatkit-terminal-history-20261203/legacy-ancestry.json)

ChatKit 确认收到工具结果后，会提示模型用返回值按用户要求作答。公开工作流、历史和默认采样保持原样。登记程序上的同种子对照中，两项真实版本号共 6 次，原提示严格答对 2 次，补充说明后答对 6 次，也通过了记录缺失与应当拒答两个反例。候选在 Thor 主、轻两档分别从工具读取发行号，两次默认回答都是普通文本 668。每档均通过截断隔离、重复回填 409、跨客户 404 和同线程续聊，18 项 CPU 检查通过。两档实际提示均为 451 token，比原提示多 43。当前设备登记 rev668，候选的业务证据已就绪。 [同种子对照](evidence/serve-chatkit-terminal-history-20261203/tool-result-pairs.json) · [两档真实回填](evidence/serve-chatkit-terminal-history-20261203/tool-result-business.json)

ChatKit 在 Thor 主、轻两档均拒绝回填截断的函数调用，同一线程随后答出 42。已完成的只读调用以同一 ID 保存了实际发行号 668。重开进程后仍能读回主配置的原始拒答，两档的重复回填均返回 409。共启动两个隔离模型，生成 10 次，20 份设备状态摘要一致。默认温度的两次版本查询都没有按要求只返回 668，主配置误把公开整数判为凭据，轻配置输出了多余内容。两份原生程序重建的三条提示逐字节相同，均为 408 token；同一提示在温度 0 的官方 Responses 接口答出 668。工具协议通过本组检查，默认采样下的业务答案仍待修复，设备本轮登记的是前驱 rev668。 [两档业务与提示对照](evidence/serve-chatkit-terminal-history-20261203/business.json) · [主配置首次失败](evidence/serve-chatkit-terminal-history-20261203/primary-first.json)

ChatKit 现在能向浏览器区分输出上限、内容过滤和取消，并保留已经生成的正文。截断的函数参数即使恰好是合法 JSON，也不会交给客户端执行；不完整的 JSON 可以正常读取线程历史。老版本已保存的待回填项会用同一客户和线程的 Responses 记录核对。14 项定向 CPU 用例全部通过，包含有效调用只接受一次回填。原生构建逐字节复现了前驱程序，候选的 1,122 个来源输入仅改动两项。下一步经真实 TLS 和官方 SDK 对照输出上限、工具回填和同线程续聊。 [CPU 对照与原生构建](evidence/serve-chatkit-terminal-history-20261203/cpu.json)

rev668 已登记。可选语音资源遇到内存压力时返回 503，健康文本服务继续运行。正常 Responses 答案通过 output_text 返回，真正拒绝保留 refusal。主包和备用包均有真实跨进程回执，rev666 的包和回退入口已保留。发布按设备原意图停在 STOPPED，维护和登记均未启动模型。24 小时长稳和整机 NVML 冷故障计划已通过仅检查入口。 [设备登记、回退与操作计划](evidence/serve-model-asset-headroom-20261203/delivery.json)

两份监护发行包均通过真实接管。备用包重建模型，主包在独立设备探针成功后自动转至备用包。每次替换都重新加载 ASR，原客户读回故障前同一条 Responses 输出，另一客户读取为 404，新 Chat 答出 42。两次严格租约共 4 次加载、8 次生成请求，进程和端口均已释放。主、备包到已登记 rev666 的显式回退预检通过。下一步登记可回退发行并更新操作入口。 [跨进程业务、严格租约与回退检查](evidence/serve-model-asset-headroom-20261203/framing-managed.json)

一次托管检查中，上传和批处理的三个丢回执测试在准备或读取阶段失败，同一源码的另一次检查通过。在 Thor 将工作进程启动延迟 750 毫秒，三个旧用例均复现相同失败位置。三个用例改用对象存储默认 2 秒 I/O 时限后，正常调度与延迟调度各三项通过，实际丢回执、持久化与禁止重放断言均保留。发行程序和 1,122 项运行时输入不涉及改动。 [三个托管失败与有界对照](evidence/serve-model-asset-headroom-20261203/ci-receipt-setup.json)

未插桩的同一发行程序通过主、轻两档实机业务。12 次官方 SDK 请求覆盖内存不足时的 503、同进程 Chat、恢复后完整中文转写，以及两条普通 Responses 和一条真正拒绝在每档的字段。轻配置在权重已读入 34.0 MiB 时降额，两个内核域的 OOM 计数均为零。两份新记录可还原此前封装的内存保护记录，再还原设备登记的 rev666 配置。12 项定向读取器用例通过。下一步通过实际进程重建和版本接管验收发行包。 [两档发行程序实测](evidence/serve-model-asset-headroom-20261203/framing-registered.json)

在相同原生 HTTPS Responses 入口，用官方 Python SDK 对照一处格式说明。原版本把 42 放在 refusal 中，新版本通过 output_text 返回 42。两版在独立算术题均返回 63，对受保护标记的请求均返回真正的拒绝。每个进程先完成同一段中文转写，三条提示除了格式说明之外逐字节一致。11 项原生回归、8 项审核接口用例、21 条固定历史的 42 次提示与 token 对照通过。下一步用未插桩的发行程序核对两档配置、监护接管及回退。 [同入口对照及定向检查](evidence/serve-model-asset-headroom-20261203/native-format.json)

从设备登记的两档配置还原启动参数，分别封装主包和备用包。每档 114 个实测参数一致，9 项定向 CPU 检查通过。备用包首次接管短验完成中文转写，随后普通算术的 Responses 请求将 42 放在 refusal 字段，官方 Python SDK 的 output_text 为空。验收在注入故障前停止。207 次 NVML 采样完成，模型与监听已回收，20 份生产状态摘要一致，设备仍登记 rev666。下一步定位拒绝字段的来源，再验真实跨进程接管和回退。 [两档封包](evidence/serve-model-asset-headroom-20261203/packages.json) · [首次失败原始字段](evidence/serve-model-asset-headroom-20261203/managed-first.json) 在相同 Responses 入口再现时，解析器实际收到闭合的 <code>&lt;q4t_refusal&gt;42&lt;/q4t_refusal&gt;</code>。原始 Completions 重放在 48 个输出 token 处截断，下一组直接经 Responses 对照。 [解析器入口记录](evidence/serve-model-asset-headroom-20261203/refusal-source.json)

从设备登记的 rev666 单独移植两项内存保护。对照构建逐字节复现已发行引擎，1,122 个运行时输入中变更 26 项。主配置在请求开始前降额，轻配置在实际读取 33.8 MiB ASR 权重后降额。两档均返回可识别的 503，原进程保持就绪并答出 42，恢复额度后成功转写同一段中文录音。同一 GPU 租约内运行 2 个模型进程、6 次 SDK 请求，20 份生产状态摘要一致。设备仍登记 rev666。下一步封装候选并验证监护接管和回退。 [两档实机回执](evidence/serve-model-asset-headroom-20261203/registered-base.json)

在一条真实 TLS 转写请求中，ASR 子进程已从固定权重文件直接读入至少 35.0 MiB 后，才下调独立服务域的额度。该请求返回 503 和 asr_resource_exhausted，设备权重为 0 字节。原进程保持就绪，普通 Chat 答出 42。恢复额度并等待原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”。只启动 1 次模型、发送 3 次 SDK 请求，用时 39.4 秒，内核 OOM 计数为零，测试域和监听已回收。 下一步将通过业务短验的改动合入主线并保留可回退发行。 [实机业务回执](evidence/serve-model-asset-headroom-20261203/business.json)

后台 Responses 的丢回执用例在托管检查中提前停在首次正常写入。将该用例改回对象存储的默认 I/O 时限后，在 Thor 人为推迟工作进程启动 400 毫秒，旧用例稳定复现首次写入超时，修正用例能走到第二次持久化成功但回执丢失的分支。四项原生回归通过，1,122 个运行时输入逐一一致。 下一步从真实 ASR 权重传输中验证资源隔离。 [定向对照](evidence/serve-model-asset-headroom-20261203/ci-background-receipt.json)

可选模型在排队后、校验元数据后和传输权重时重新检查主机及 cgroup 剩余内存。在 Thor 的独立进程中，三个时点分别将实际内存上限从 3 GiB 降到 128 MiB，1,876,091,704 字节的 ASR 文件均得到资源不足错误，原输出保留。每次随后都在同一 PID、同一低额度读完并校验 VAD 权重。三个读取子进程和三个后续 VAD 子进程均已回收，内核 OOM 计数为零，另有 9 项接口回归通过。下一步用真实转写请求在权重已经开始传输时降低额度，复核 503、同进程 Chat 和恢复后的完整转写。CUDA 统一内存的物理硬上限仍待解决。 [实际内核与读取器回执](evidence/serve-model-asset-headroom-20261203/kernel.json)

Thor 已登记 rev666。浏览器遇到超长输入会提示修改请求，遇到分钟限流会提示稍后重试。两种故障恢复后，原凭据都能查看原失败回合并继续提问。发行时服务意图为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过复核。rev664 的主包和备用包均已保留。 [发行回执与操作入口](evidence/serve-chatkit-admission-20261203/delivery.json)

在隔离服务上，监护器先后通过两项真实故障验收。模型退出后，备用包能重建模型；主网关异常退出后，经一次设备探测，服务切换到同一份已验收的备用包。两种场景中，故障前的浏览器凭据都能读回原失败回合；再次提交超长输入得到具体错误，随后普通请求答出 42，撤销凭据后返回 401。主线已合入 PR #290，设备待从 rev664 发行。 [两项故障和接管记录](evidence/serve-chatkit-admission-20261203/managed.json)

从设备登记的 rev664 单独移植了浏览器准入修复。对照构建逐字节复现已安装引擎。1,122 个运行时输入只变更了一个源文件，两档实机再次通过超长输入、后续 Chat 及适用的实际 RPM 窗口恢复。主、轻配置均核对了进程的 114 个启动参数和真实内存准入。已封装可回退的候选，设备仍登记 rev664。 [设备基线实测](evidence/serve-chatkit-admission-20261203/registered-base.json) · [候选包身份](evidence/serve-chatkit-admission-20261203/packages.json)

浏览器现在能区分需要修改输入的超限和可以稍后重试的限流。基于主线 6e7b91a 的独立候选只改了一个运行时源文件。主、轻配置下超长输入均返回具体原因，同进程随后答出 42。主配置的一分钟配额实际经历成功、限流、61 秒后同凭据同请求再次成功。两档合计 7 次生成提交，设备登记仍为 rev664。 [浏览器、原生错误和租约回执](evidence/serve-chatkit-admission-20261203/business.json)

轻配置单独重放了曾被标为拒答的原始请求，并增加普通用户的问法。两次都在原生 output_text 中给出了请求期间的正确分钟。此前首轮拒答另行保留。主、轻两档的直接提问、真正完成等待的子助手和关闭态均有实际通过记录。两轮共 3 次模型启动、8 条浏览器请求，20 份设备登记与客户状态通过对照。候选尚待进入发行。 [业务记录](evidence/serve-chatkit-workflow-time-20261203/business.json)

两种容量都通过了关闭时钟和子助手等待。六条浏览器 SSE 均与 SDK 摘要一致。轻配置的一次直接回答给出了正确的 UTC 分钟，但原生消息及终止事件均标为 refusal，故六条中只有五条通过文本合同。原始类型与数值已保留，补验只运行轻配置，分别使用原提问和普通用户问法。 [六条双层核验](evidence/serve-chatkit-workflow-time-20261203/fourth-http.json)

关闭时钟的托管回合会在模型私有上下文中说明当前回合没有实时读数。用例分别核对了主助手、委派子助手、独立 Responses 及客户端历史。使用前三轮实测中四份已核验签名的直接请求，对修复前后的模板和词表做了 16 次投影。开启态除读数外逐字节相同，关闭态仅增加没有读数的说明。11 项定向 CPU 检查通过。下一步用原失败客户端在两种容量上核验真实回答。 [原生对照](evidence/serve-chatkit-workflow-time-20261203/unavailable.json)

同一客户端在修正后的主配置上正确取到 22:16 UTC，子助手经真实 wait 返回同一分钟，浏览器只看到父级答案。关闭时间感知的新凭据却得到 2026-03-10T07:01Z，未按要求说明无时钟。该错误答案与三个原生 Response 均保留。下一步验证服务能否在关闭态显式告知模型缺少实时来源，并继续要求关闭态回答与真实时间隔离。 [主配置的三个结果](evidence/serve-chatkit-workflow-time-20261203/third-http.json)

已签发工作流的指令与实时 UTC 现在进入同一个模型系统消息。服务按字节位置刷新自己的时间行，输入中的 developer 消息及时间示例分别保留。两轮真实请求在开启和关闭条件下重放，四种模板及分词结果均通过，10 项针对性 CPU 检查通过。下一步用第二轮失败时的完全相同客户端在两种容量下短验。 [原生回放和用例](evidence/serve-chatkit-workflow-time-20261203/joined.json)

第二次主配置短验中，已启用时钟的直接提问却回答 NO_CLOCK。用同一候选的实际模板和词表重放两轮真实入参，开启时均渲染出 UTC 时间，关闭时均消失。开启时，时间位于首个系统消息，签发的工作流指令位于第二个系统消息。重放时刻与原推理时刻分别记录。下一步验证将可信时间与已签发指令放进同一系统消息，并用原失败输入复验。 [真实答复与模板对照](evidence/serve-chatkit-workflow-time-20261203/second-http.json)

主配置真实 SDK 的第一个 UTC 回合答出了正确分钟。委派回合中，子助手和父助手最终答出同一分钟，父助手先公开了额外说明，并用短名 reader 等待，收到 Unknown agent 后转而从列表取得结果。这不满足单条答复和实际 wait 成功的验收要求。首轮失败保留，模型正常退出，20 份生产登记一致。复验将明确使用 spawn 返回的 root/reader，并要求在等待完成前仅发工具调用。 [首次真实 HTTP](evidence/serve-chatkit-workflow-time-20261203/first-http.json)

在一个实际的后台工作线程被占用时，已签发的 ChatKit 请求进入队列。旧可执行文件把入队时刻交给模型，新实现把服务自有的 UTC 提示刷新到工作线程接手之后。两次都通过浏览器套接字进入原生作业队列。九项 CPU 检查通过，包括原始及规范化两份模型请求、客户给出的时间示例和损坏的副本。原失败已保留，下一步在主、轻容量上核验真实模型回答。 [排队控制与 CPU 回执](evidence/serve-chatkit-workflow-time-20261203/queue.json)

ChatKit 时钟验收将浏览器读到的回答与服务保存的授权、线程、委派和等待结果逐项核对。五项针对验收程序的检查已通过，覆盖父助手代填时间、其他助手的等待结果、错误分钟及持久历史混入隐藏提示。实机阶段将分别检查直接询时、委派询时和关闭时钟的新授权。 [验收检查](../tools/serve_responses/test_chatkit_workflow_time_receipt.py)

原生 Agent 会话能读取服务提供的 UTC 时间，但 PR #284 的已签发 ChatKit 工作流会遗漏这个设置。修复后，同一线程的旧凭据继续启用时钟，新凭据可关闭时钟，排队恢复沿用受理时的设置。委派子助手也按自己的模型步骤采样 UTC，时间提示只进入模型输入。七项定向 CPU 检查通过，包括旧记录和损坏记录。接下来在原生 HTTP 服务验证实际回答。 [CPU 对照与恢复证据](evidence/serve-chatkit-workflow-time-20261203/cpu.json)

真实语音请求在服务祖先只剩约 1.5 GiB 余量时返回 503 和 asr_resource_exhausted。ASR 权重仍为 0 字节，独立文本请求在同一 PID 答出 42。恢复额度并经过原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”，设备上读取到 1,876,017,152 字节语音权重。官方 Python SDK 经原生 TLS 发出 3 次请求，模型共启动 1 次，耗时 40.294 秒。临时域及监听均已回收，20 份生产文件逐字节一致。下一步合入并制作可回退的服务包。 [原生 TLS 验证](evidence/serve-optional-memory-20261203/business.json)

22 个服务文件中的 32 处可选内存申请已同时检查整机可用量和可见 cgroup v2 祖先的剩余额度。在真实 128 MiB、无交换的服务域，旧的整机检查对 32 和 256 MiB 均放行，新入口放行 32 MiB、在分配前拒绝 256 MiB。无限额对照均放行，5 项 CPU 检查通过，OOM 计数未增加，临时内核域已删除。普通文本已有独立准入。下一步用同一真实服务进程验证语音受限、Chat 可用和额度恢复后的转写。 [内核实测](evidence/serve-optional-memory-20261203/kernel.json)

Thor 的 32 MiB 匿名映射经 CPU 初始化后，GPU 原地变换了 8,388,608 个字。GPU 同步后、CPU 再次访问前，两次内核采样均表明整段映射驻留，随后 CPU 逐字读回通过。同一资源叶的 256 MiB 请求在 CPU 填充阶段被内核回收。硬限额为 128 MiB，两个短进程和临时资源域均已回收，模型启动 0 次。后续把已实测的分配路径与实际应用的配额、释放和恢复接通。 [设备与内核回执](evidence/serve-resource-pageable-charge-20261203/device.json)

32 MiB 映射首次运行时，CPU 写入前后两次采样的驻留分别为 0 和 32 MiB。采集器随后把设备属性文件误读成 GPU 完成检查点，首轮中止，未得到 GPU 写入后的样本。探针现将完成检查点单独保存为 transformed.json。22 项针对性 CPU 检查通过，原始记录保留，下一步复验两种映射大小。 [首次设备记录和修复验证](evidence/serve-resource-pageable-charge-20261203/checkpoint.json)

Thor 已登记 rev664 主包和回退包。模型进程终止后，监护器重建了模型。主网关异常退出后，服务完成一次设备探测并切到已验收的备用包。两种故障前签发的同一凭据均能继续原子助手，追问和重试都返回 663。两次独立 Chat 均返回 42。隔离验收客户使用 8,192 token 输入配额，原始 4,096 与 6,144 的实际拒绝均已保留。发布时服务处于 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。rev662 主、备用包均可回退。 [故障与限额回执](evidence/serve-chatkit-agent-workflow-20261203/managed.json) · [发行与操作交接](evidence/serve-chatkit-agent-workflow-20261203/delivery.json)

已从实际 HTTP 业务的同一组二进制和声明封装主、轻运行包，并校验独立的主、备用 Guardian 包。每个运行包核对 1,350 个来源文件和 57 个启动选项。首次封包发现验收缺少 Live worker 绑定，首次 Guardian 校验发现入口程序摘要未登记。补齐后，12 项定向 CPU 检查通过，包含拒绝错误入口摘要。设备默认仍是 rev662，接下来检验服务进程退出后的子任务续接。 [已封装候选](evidence/serve-chatkit-agent-workflow-20261203/packages.json)

主、轻两份容量记录已绑定实际浏览器回合、引擎、协议和 GPU 租约，并能逐项恢复 rev662 记录。旧读取器能打开原记录，遇到新格式会拒绝；新读取器通过两种配置和篡改反例的定向验证。两种容量的线上部署仍登记为 rev662。 [容量回执](evidence/serve-chatkit-agent-workflow-20261203/qualification.json)

主、轻两种容量均通过原生 TLS 和 OpenAI Node SDK 验证已签发工作流的委派。子助手读取真实发行号 662，追问与重试各返回 663。新凭据关闭委派后返回 STOPPED。八份原生 Response 已逐项核对父子调用、等待结果、浏览器终态和重试后的历史。跨项目及跨用户均返回 404，撤销后返回 401，两条独立 Chat 均答 42。通过的租约有 138 次 NVML 采样。两次驱动前置失败另有记录，当前默认发行仍为 rev662。 [业务回执](evidence/serve-chatkit-agent-workflow-20261203/business.json)

已在 rev662 复现已签发的 ChatKit 工作流丢失委派设置和服务层级偏好，浏览器回合可用的委派工具数为 0。候选复用 Agent 入参转换并按用户消息保留子任务历史的前缀摘要。10 项 CPU 检查通过，覆盖旧凭据、关闭委派的新凭据、独立客户和删除旧 Response 后的重试。下一步在 Thor 上通过原生 TLS 验证模型的实际委派和浏览器回填。 [CPU 回执](evidence/serve-chatkit-agent-workflow-20261203/cpu.json)

Thor 已登记 rev662 主包和回退包，默认私有池为 0 MiB，显式配置可启用。新监护器已在三次独立故障中恢复业务，包括显式 1 GiB 服务的模型重建。发行保持 STOPPED，发布期间模型启动 0 次，13 份客户与恢复状态通过核对。首次发布因清单漏列模型历史摘要在切换前退出，复核旧版摘要后沿用原请求完成。rev660 回退入口保留，新版长稳与冷启动操作计划均已预检。 [发行与回退回执](evidence/serve-observed-startup-floor-20261202/delivery.json)

同一版监护器在默认配置的两份候选包上分别通过模型重建和网关接管。两位原客户都能取回故障前保存的回答并重放至流式终态，另一个客户读取同一记录都返回 404。两次恢复后的 Chat 均回答 42，四个模型进程的私有池上限均为零。13 项定向 CPU 检查通过，20 份生产登记和客户状态文件摘要保持一致。 [恢复与定向检查](evidence/serve-observed-startup-floor-20261202/default-recovery.json)

显式配置 1 GiB CUDA 私有池的独立服务在模型意外退出后，只启动了一次替代进程。监护器从上一次成功启动得到该容量的原生内存需求，待内核回收内存后再放行。两次启动都通过原有 2 GiB 余量检查。故障前后各有 562 次池内分配，原客户成功重放保存的回答，另一客户读取返回 404，新的 Chat 回答 42。 [原始失败与恢复验收](evidence/serve-observed-startup-floor-20261202/recovery.json)

发行资格读取器的服务清单已按实测源码更新。主、轻角色分别绑定自己的 GPU 租约与分配计数，回退可还原各自的旧记录。原 CI 失败保留在 PR #281。 [资格记录](evidence/serve-private-async-pool-20261202/qualification.json)

隔离实例分别完成了模型重建和网关故障接管。两次故障前保存的 Responses 均能按原 ID 取回，正文和流式终态与持久记录一致，其他客户读取均返回 404。两次恢复后的新 Chat 均返回 42。主包只探测一次即切到已验收的回退包；两包的默认私有池始终为零。两次租约正常释放，生产 rev660 的 20 份登记与状态文件摘要一致。 [故障与恢复记录](evidence/serve-private-async-pool-20261202/managed.json)

完成了 CUDA 私有池的主、轻配置发行资格验证。两份记录分别绑定正常结束的独占 GPU 租约，均能按原摘要还原 rev660 的同角色记录。显式升级保留容量阈值与恢复历史；自动接管会拒绝增减分配器能力。两个监护包均以主配置启动，并各自保留经过验证的轻配置。 [资格与迁移验证](evidence/serve-private-async-pool-20261202/qualification.json)

两种完整服务配置均用原有容量及默认 CUDA 分配策略完成原生 TLS 验证。两位客户的 4 条 Chat 均返回 42，2 次未配置的网页搜索分别返回 503。采用各角色原有 HTTP 声明对照后，唯一新增的能力为私有内存池。两个独立包均保留 5 个可选模型和 3 个实时媒体程序，能够重建实机命令；此次没有发起媒体请求。 [完整配置回执](evidence/serve-private-async-pool-20261202/complete-profiles.json)

两份独立文本验收包均由其自带源码重新核验，准确重建主、轻容量配置和 1 GiB CUDA 私有池上限。封包将原本为空的辅助进程清单显式固定为空。rev658 主包与回退包均可重建原命令，向旧包显式传入新参数时会在封包前被拒绝。设备仍登记完整功能的 rev660。 [封包记录](evidence/serve-private-async-pool-20261202/packages.json)

Thor 的 q4t 私有池在 32 MiB 上限下拒绝了第二条流的 12 MiB 申请，普通 CUDA 分配成功，40 MiB 进程配额独立生效。主、轻文本服务均使用 1 GiB 私有池，两个 JSON 和两个 SSE 请求均答出 42。请求期间实际从池内成功分配 1124 和 1596 次。8 项主机合同通过，结束时子进程和监听均已清理，rev660 的 20 份登记文件保持一致。 整机统一 DRAM 的硬限额仍为 R08 未完成项。 [设备回执](evidence/serve-private-async-pool-20261202/business.json)

主、轻配置的实际 `/v1/config` 都返回 VoiceDesign 健康状态。发行 schema 漏列该字段，已补齐模型身份、健康状态和扩展字段约束，并同步独立 OpenAPI。两份原始 HTTP 响应均通过修订后的两种声明，复核期间启动模型 0 次。 [配置与声明回执](evidence/serve-private-async-pool-20261202/config-publication.json)

修复后的 Thor 私有池探针已完成 60 MiB 逐字节核验，拒绝分配后调用方正常结束空图。随后验收客户端首次连接时因同名导入失败，未发出 Chat 请求。客户端已修复，两个真实回环用例通过。 [设备探针与客户端记录](evidence/serve-private-async-pool-20261202/http-transport.json)

Thor 的 CUDA 流正在录制计算图时，查询设备号会令调用方无法结束录制。q4t 私有内存池已改为先查询录制状态，再决定是否查询设备号。两种配额模式均有回归覆盖，32 项包装器检查通过；业务短验待用修复后的程序完成。 [设备查询与原失败](evidence/serve-private-async-pool-20261202/capture-fix.json)

CUDA 内存池实机驱动会先核对业务和运维两个回环监听端口的进程、套接字及候选程序摘要。新增 CPU 用例验证端口重复、错误进程和错误程序均被拒绝。 [监听归属与二进制符号](evidence/serve-private-async-pool-20261202/listener-binding.json)

生产 `q4t serve` 新增可选的 `--cuda-async-pool-limit-mib`。显式设置后，启动时核对 CUDA 实际接受的池上限，监护与轻量回退核对同一配置。保留的旧包仍按原参数启动。32 项分配器 CPU 用例和 28 项封包、观测及驱动用例通过。下一步在独占租约内核对池满拒绝、主轻配置的实际分配和 HTTP 回答。 [源码与 CPU 回执](evidence/serve-private-async-pool-20261202/cpu.json)

R08 已准备同一 128 MiB 资源域内的分页内存对照。探针用 CPU 填充 32 或 256 MiB 的匿名映射，再让 GPU 原地修改，逐字核对结果，并在 CPU 读回前采集映射驻留量。Thor 的命名映射接口返回 EINVAL，改用保护页界定精确地址范围。21 项定向 CPU 检查通过，设备上的 CUDA 结果待短验。 [开发与 CPU 记录](evidence/serve-resource-pageable-charge-20261203/cpu.json)

Thor 在同一 128 MiB 服务叶拒绝了逐页写入的 256 MiB 匿名分配，实际回收 1 个探针，oom_kill 计数为 2、组回收计数为 1。随后 GPU 写遍 256 MiB 的 CUDA 池分配，持有时服务叶两次读数分别为 54.41、54.09 MiB。同步释放后池还保留 256 MiB，trim 后实测 0 MiB。该内核上的 memory.max 无法单独限制这条 CUDA 路径。本次启动模型 0 次，两个探针和临时资源域已回收。 [内核与设备记录](evidence/serve-resource-pool-quota-20261202/memory-max.json)

Thor 在 128 MiB 服务叶内回收了匿名探针。内核日志对同一 PID 记录了两次回收，初版验收将计数增量固定为 1，未通过。驱动现在保存判定前的读数，并同时核对组回收次数、服务叶成员和退出信号。12 项针对性 CPU 检查通过，实际 GPU 写入的判定待复验。

R08 已增加同一资源域内的内存对照。两个探针依次使用同一 128 MiB 的 `memory.max` 和零交换额度，各申请 256 MiB。驱动会区分匿名内存触页触发的内核 OOM、CUDA 实际写入和池在释放后的保留量，并核对测试进程和资源域回收。11 项针对性 CPU 检查通过，包含 GPU 申请同样触发内核 OOM、以及同步后池立即退还内存的两种对照。下一步在当前发行交接完成后执行这组 Thor 短验。

Thor 已登记 rev660 主包和回退包。网页查询由部署方显式配置。模型重建和网关故障接管后，六版官方 SDK 均能取回此前的引用和流式终态。显式配置的部署在上游断连时仍可查询有效缓存。发布期间模型启动 0 次，13 份客户及恢复文件内容一致。24 小时运行计划和独立冷启动预检均已更新。 [发行与交接回执](evidence/serve-mediawiki-search-20261202/delivery.json)

显式配置 Wiki 搜索的服务在上游断连后对新在线查询返回 503。模型进程被终止并重建前后，客户都能从有效缓存查到 search 和正确引用，恢复后也能读回原回答。跨客户查询返回 403，读取他人的对象返回 404。两代模型均已回收，独立 Chat 答 42。 [实机记录](evidence/serve-mediawiki-search-20261202/configured-outage.json)

原生服务在模型重建和主网关故障接管后均能读回原 Wiki 引用。搜索索引已过期，客户仍可对保留的 Responses 追问参数名，得到 search，并从原游标续读最后两个事件。四版 Python SDK 严格解析和两版 Node SDK 的读取通过；其他客户读取返回 404，独立 Chat 答 42。 [实机记录](evidence/serve-mediawiki-search-20261202/managed.json)

Thor 已登记 rev658 及独立回退包。模型重建和主网关退出后，原浏览器凭据均能读回故障前的线程和两条消息。两次恢复各拒绝了三次错误写入，合法改名写入持久存储，独立 Chat 均答 42。发布过程启动模型 0 次，13 份客户和恢复文件通过逐字节核对。 [发行与交接回执](evidence/serve-chatkit-browser-contract-20261202/delivery.json)

Wiki 搜索的主、轻独立发行包均重建了实机启动参数。两个配置在关闭网页搜索时对搜索请求返回 503，同一客户和另一客户的普通 Chat 都答出 42。两组包均拒绝错误摘要、被改写的声明和旧的网页 schema。两份自监护候选已绑定各自的上一版回退包。 [默认行为](evidence/serve-mediawiki-search-20261202/default.json) [封包回执](evidence/serve-mediawiki-search-20261202/packages.json)

Wiki 搜索的主、轻容量记录已分别绑定真实 TLS 回答、引用、GPU 租约及程序版本。两个记录均能完整重建对应的前版。15 项迁移与反例检查通过，包括篡改答案、交换角色以及仅一侧声明新提供方。下一步验证发行包默认关闭外部查询时的服务行为。 [容量与回退回执](evidence/serve-mediawiki-search-20261202/qualification.json)

两次 GitHub 主机检查在测试夹具跨过整秒时失败。批处理用例现由存储工作进程计算一秒 TTL，并按实际写回的到期时间验证保留与清理。向量任务用例让两个真实取得的所有权先到期，再验证恢复扫描保护存活和未知的所有者。三个关联用例均通过，未启动模型。 [原始检查与定向复验](evidence/serve-ci-expiry-20261202/targeted.json)

Thor 已登记 rev656 主包和回退包。浏览器可以只提交引文，在同一线程追问和重试。主、轻配置均通过真实资料查询；故障恢复后已签发的凭据也能完成指明字段的查询。首次含糊指令触发的模型拒答已保留。发布期间启动模型 0 次，13 份客户与恢复文件通过逐字节核对，长稳和独立冷启动的操作计划均已刷新。 [发行与交接回执](evidence/serve-chatkit-message-input-20261202/delivery.json)

常规发行的 `q4t serve` 默认启用 CUDA 申请配额。可从 `/v1/config` 查询生效上限。原独立探针说明已改为指向生产入口，并说明流同步后内存池仍可能保留物理内存。 [额度配置](../tools/serve_cuda_quota_integration/README.md) · [Thor 计量回执](evidence/serve-resource-pool-quota-20261202/device.json)

Thor 上的实测区分了两种内存不足。池内已有 24 MiB 时，32 MiB 的 CUDA 池拒绝了第二条流的 12 MiB 申请。池外 12 MiB 分配成功，再申请 8 MiB 才由 q4t 的 40 MiB 配额拒绝。匹配流同步后申请计数降为 12 MiB，池仍保留 32 MiB，trim 后降为 0。两个拒绝均可恢复，重新分配的数据已逐字节核对。探针启动模型 0 次，9 份发行与恢复文件摘要一致。整机统一 DRAM 上限仍待验证。 [设备验收](evidence/serve-resource-pool-quota-20261202/device.json)

资源配额的 CPU 验收夹具已恢复构建。语音权重改用托管内存后，旧夹具缺少三个 CUDA 符号，无法链接。修复后，6 项 CPU 用例通过，其中语音权重达到配额时会在申请前拒绝，释放后额度归零。用于联合验证 32 MiB 内存池与 40 MiB 申请配额的设备探针已构建，等待独占租约。 [针对性构建与 CPU 验收](evidence/serve-resource-pool-quota-20261202/cpu.json)

Thor 上主、轻两个配置均通过原生 TLS 的真实 Wiki 查询。OpenAI Node SDK 通过 Chat、在线 Responses 和离线 Responses SSE 得到正确参数名 `search`，六个回答的引用位置均与官方页面吻合。两次流各有 33 个连续事件。两名独立客户的越权搜索均返回 403，跨客户读取均返回 404，后续普通 Chat 均答 42。共启动两次模型，20 份登记文件逐项复核。下一步将这份能力纳入可回退发行。 [真实业务回执](evidence/serve-mediawiki-search-20261202/business.json)

原生网页搜索已接入部署方选定的 MediaWiki 标题索引。Thor 从公开服务取得 92 字节索引和 107106 字节页面，正文摘要与独立下载逐字节一致。重开存储后，离线查询和页内查找均复用了同一来源。8 项原生用例、6 项迁移及 2 项封包检查通过。已登记的 rev654 对同一配置返回错误，真实模型的 Chat 与 Responses 短验待执行。 [来源与验证回执](evidence/serve-mediawiki-search-20261202/cpu.json)

主、轻两个独立包迁移后均重建实测的 57 项启动选项。两份包内的应用 schema 和 OpenAPI 与已验收提交逐字节相同，替换成彼此一致的旧声明会被拒绝。两份自监护候选也已绑定各自的回退包。下一步登记发行并验证恢复。 [候选服务包](evidence/serve-chatkit-browser-contract-20261202/packages.json)

ChatKit 浏览器请求校验已生成主、轻两份容量记录。每份记录都绑定对应实机 TLS 请求、模型程序和 GPU 租约，并完整还原上一版本。8 项测试覆盖改写字段错误、角色或租约不匹配等情形。下一步将这两份记录装入可迁移的服务包。 [容量校验](evidence/serve-chatkit-browser-contract-20261202/qualification.json)

ChatKit 浏览器的 16 个操作已在 Thor 主、轻配置上通过真实 TLS 短验。每个配置都拒绝了 16 组错误参数以及 2 次携带错误 metadata 的写入，SDK 读回的原线程和两条历史消息一致。合法改名成功，跨项目读取返回 404，撤销后返回 401，独立 Chat 答 42。两次租约各启动一次模型，均已释放。此次验证时设备登记版本为 rev652。 [双配置验收](evidence/serve-chatkit-browser-contract-20261202/business.json)

ChatKit 浏览器的 16 个操作现在共用从参考实现生成的输入合同。旧入口收到数组型 metadata 后返回 200 并实际改写线程标题。新入口在同一请求上返回 400，线程内容保持一致，合法改名仍返回 200。96 项公开合同对照和 9 项原生用例已通过，下一步验证真实 TLS 客户端。 [输入合同验收](evidence/serve-chatkit-browser-contract-20261202/cpu.json)

浏览器沿用故障前签发的凭据，只提交一段实际发行记录的引文。模型重建后返回原记录的整数版本号；主网关退出、回退包接手后返回原记录的服务意图。两次均核对了浏览器事件、管理历史、原生 Responses 输入和终态；两项独立 Chat 均答 42。 [故障恢复记录](evidence/serve-chatkit-message-input-20261202/managed.json)

第一次恢复后的引文查询未答出版本号。持久化记录显示完整引文和严格 schema 均到达 Responses，模型将服务状态误解为控制请求并返回了带类型的拒答。模型重建、所有权检查、撤销和独立 Chat 均已复核。保留原回答，后续使用先前真实业务已验证的、明确命名查询字段的工作流作对照。 [原始拒答与核验](evidence/serve-chatkit-message-input-20261202/recovered-quote-refusal.json)

ChatKit 引文输入的主、轻服务包均通过迁移校验。两份包内工具能重建实机使用的 57 项启动选项，错误清单摘要和被改写的能力声明均被拒绝。两个自监护候选已分别绑定对应的上一版回退来源，下一步核验故障恢复后的原凭据和引文输入。 [发布候选回执](evidence/serve-chatkit-message-input-20261202/packages.json)

ChatKit 引文接入的主、轻容量记录已分别绑定实际模型程序、TLS 能力声明和各自的 GPU 租约。两份记录都能逐字节重建前一版资格；交换角色或改写历史、回答、租约的反例均被拒绝。11 项针对性 CPU 测试通过，组装与复核使用两次已有实机记录，新增模型启动为 0。下一步验证可回退服务包。 [容量与回退回执](evidence/serve-chatkit-message-input-20261202/qualification.json)

Thor 已登记 rev654 主包和回退包。ChatKit 现按签发时的工作流严格约束模型输出，模型重建和网关切换后原浏览器凭据均完成了实际请求。本次发布保持 STOPPED，13 份客户及恢复状态通过逐字节比对。24 小时长稳和设备级 NVML 冷启动的操作计划已刷新。 [发行与交接回执](evidence/serve-chatkit-output-format-20261202/delivery.json)

模型被终止和主网关致命退出后，两个原浏览器授权均能执行故障前签发的严格 schema。工作流已被修改，原授权分别得到原登记版本号和服务意图。另一个客户的读取、取消各返回 404，所有者撤销后的原凭据返回 401，两项独立 Chat 均答 42。第一次请求的会话有效期为 1800 秒，服务按官方上限 600 秒返回 400，记录已保留。 [受控故障回执](evidence/serve-chatkit-output-format-20261202/managed.json)

一次托管模型重建后，原授权、严格 schema 和历史都已确认。模型拒绝了没有登记资料查询指令的工作流，原始 Responses 内容和 `response.refusal.done` 事件均为拒答，ChatKit 管理接口按 SDK 格式呈现其文本。本次业务查询失败。同一判定器复核了此前四份实际 JSON 输出，四项 CPU 对照还会拒绝被重标的事件和伪装成拒答的无效输出。 [原始失败与对照](evidence/serve-chatkit-output-format-20261202/recovery-diagnostics.json)

ChatKit 结构化输出修复已生成两个独立服务包和两个自监护候选。独立包搬至另一目录后，包内工具生成的启动命令与实测命令的 57 项选项一致，两份校验器都拒绝了错误的清单摘要和被替换的能力声明。首次搬迁检查取错了前一版程序路径，已用原驱动、实际端口与候选程序重建命令并通过检查。 [发布候选回执](evidence/serve-chatkit-output-format-20261202/packages.json)

轻配置在新的进程里从原验收数据的私有副本读回两条 ChatKit 消息和两份 Responses。正文、严格 schema 和对象 ID 均相符，另一客户的四次读取均返回 404，独立 Chat 答 42。首次检查误用了浏览器事件的类型名，管理接口实际按 SDK 返回 `chatkit.assistant_message`，修正客户端后通过。主、轻配置均已保存实际 HTTPS 能力声明，两份容量记录可还原各自 v125 前身。11 项定向 Python 检查通过。 [实机与容量回执](evidence/serve-chatkit-output-format-20261202/qualification.json)

默认 MTP 主配置和关闭 MTP 的轻配置均已验证已签发工作流的严格 JSON 输出。四个独立会话得到各自的 schema、消息及持久化 Response，两项独立 Chat 均答 42。首次主配置的验收脚本误要求候选上报旧程序的源码摘要，在进入浏览器业务前退出。修正后逐项核对能力声明，只有已复算的源码摘要改变。 [容量实测](evidence/serve-chatkit-output-format-20261202/primary-light.json)

轻配置只凭引文读出 rev650。主配置从其 14 份对象文件的独立副本启动，读回三份原 Responses，使用新签发的浏览器凭据向原线程追加一条只有引文的 rev652 发布记录，模型答出 652。原始数据逐文件核对一致，其他客户对线程和三份回答的读取都是 404。两套配置各启动一次模型，独立 Chat 均答 42。候选仍待封包发行。 [两套容量实测](evidence/serve-chatkit-message-input-20261202/primary-light.json)

原生 TLS 上的 ChatKit 从用户单独提交的引文中读取了实际发布号。空白追问沿用同一条记录；重试原消息后，浏览器只保留原用户消息和新回答。三份持久化 Responses 均已核对原输入、回答及完成事件。无效引文返回 400，跨客户读取返回 404，撤销后返回 401，独立 Chat 答 42。旧输入处理器复现 HTTP 400，候选五项原生 CPU 检查通过。默认包尚待此次改动的发行。 [业务回执](evidence/serve-chatkit-message-input-20261202/business.json)

浏览器只提交选中的引文时，ChatKit 旧入口会在读取引文前返回 400。已修正创建线程和追加消息共用的输入检查。固定版本的上游实现对两条路由均接受空列表与可选引文，共验证 8 个合法请求和 8 个缺字段或类型错误的请求。下一步核对原生 HTTP、持久化、重试和实际模型读取发布记录。 [上游输入对照](evidence/serve-chatkit-message-input-20261202/reference.json)

Thor 已登记 rev652 主包和回退包。Agent 与 ChatKit 的程序可以调用已授权的客户端函数和 MCP 工具。两项实际故障中，原 Agent 轮次均在接管后完成了一次工具回填，独立 Chat 均答 42。发布时服务保持 STOPPED，13 份原有客户和恢复记录逐字节核对通过。24 小时长稳与 NVML 冷启动均已刷新预检。 [发行与操作交接回执](evidence/serve-application-programs-20261202/delivery.json)

同一 Agent 先后签发的两个 ChatKit 会话已通过原生 TLS 的真实结构化输出短验。工作流变更后，旧会话仍返回整数发布号，新会话返回服务意图。浏览器事件、管理接口和持久化 Responses 中的正文一致，两份实际执行的 schema 均开启严格约束。普通 Responses 缺少格式名仍返回 400，跨客户读取均返回 404，随后独立 Chat 返回 42。六项原生定向检查通过。 [实机记录](evidence/serve-chatkit-output-format-20261202/business.json)

ChatKit 已签发工作流的结构化回复此前直接传入 Agent 配置，合法 schema 因缺少 Responses 内部所需的名称而失败。现在浏览器与 Agent 会话复用同一转换，约束保留在服务端，已签发工作流仍保存客户提交的公开配置。正在验证已签发工作流、普通文本和实际浏览器输出。

回退包模型被终止、主网关致命退出后，两个隔离服务都保留了故障前等待中的 Agent 会话、轮次、工具调用 ID 和历史。两个所有者各回填了一次真实 rev650 发布记录，程序完成，随后的独立 Chat 均答 42。其他客户读取或回填均收到 404。模型退出由同一监护器重建；主网关退出后经一次探测切换回退包。两项实机短验合计启动四代模型。 [托管恢复证据](evidence/serve-application-programs-20261202/managed.json)

主、轻两个独立候选包从其他目录运行时均复现了 57 项启动选项。校验器拒绝了替换声明及错误清单摘要。两份自监护候选也已绑定对应的 rev650 回退来源，接下来验证故障发生时尚待回填的真实工具调用。 [打包回执](evidence/serve-application-programs-20261202/packages.json)

默认配置通过原生 TLS 完成了本机发布记录查询。主、轻两个 Agent 会话均在选定记录后收回函数授权，原回填仍能完成，两份回答均包含实际发行号 rev650。轻配置逐字返回发行号，主配置附加了对引用格式的疑问，未满足只输出发行号的要求。未配置的远端连接器返回 503，此后的普通 Chat 均返回 42。原轻配置在持续授权时重复发起查询的记录仍保留。 [默认模式证据](evidence/serve-application-programs-20261202/default.json)

未配置外部 MCP 的默认模式下，主配置经客户端函数取回实际发行号 rev650 并完成后续 Chat。轻配置的第一次程序也拿到 rev650，模型随后重新发起同一请求，两个父程序和子调用 ID 均不同；要求只查询一次的客户端中止。下一项定向复验使用官方会话工具更新，在选择资料后收回函数授权。 [初次默认模式记录](evidence/serve-application-programs-20261202/default-initial.json)

注册程序化工具的主、轻容量记录都已验证。每份记录绑定自己的模型程序、协议、SDK 业务和 GPU 租约，可逐字段还原 rev650 对应的原记录。八项定向检查通过，本步复用已有实机观测，新增模型启动为 0。默认发行仍为 rev650。 [容量证据](evidence/serve-application-programs-20261202/qualification.json)

Agent SDK 和 ChatKit 已在 Thor 主、轻两种配置分别完成程序化工具回填。四次业务调用均先取客户端所选文档，再通过已注册 MCP 读取实际内容，回答引用 [docs/MODEL.md:L1-L3]。已从各自持久化的 Response 复算四个 MCP 子调用 ID，确认它们绑定了实际回填。跨客户及撤销凭据请求返回 404，撤销后工具端无请求。16 项原生定向用例通过。短验使用 rev650 的两份容量配置和独立候选程序。 [业务回执](evidence/serve-application-programs-20261202/business.json)

Agent 和 ChatKit 的注册程序化工具已完成候选短验。两个入口均复用原生
Responses 程序执行器。客户端只提交工具结果，服务从所属会话的原调用恢复
父子关系。用户取消或另起一问时，新轮次关闭挂起程序，原始调用可供查阅。
回填期间若函数参数范围改变，新的子调用须同时满足原始和当前合同。
能力迁移的两项 Python 检查已通过。短验客户端已读取实际 Agent 轮次状态，
再按回填内容和调用 ID 核对浏览器、Agent 各自的 MCP 子调用。已通过四个
回执校验用例，包括独立 MCP 调用返回相同引用的反例。16 项原生回归全部
通过。首次 Thor 短验中，模型发出正确的客户端子调用，验收客户端却等待
流结束后才回填，最终超时。客户端已改为在原订阅内处理 `requires_action`，
并核对续接后的轮次终态。两项 Node 用例通过，实机复验已通过。
[首次实机记录](evidence/serve-application-programs-20261202/first-client-timeout.json)

Thor 已登记 rev650 的 ChatKit MCP 主包和回退包。模型重建和网关接管后，原浏览器授权均能取回实际工具查到的项目文档出处，其他客户和已撤销的凭据仍返回 404。未配置路由时，工具请求返回明确的 503，普通 Chat 正常。发行时服务保持停止，13 份客户及恢复状态已核对。 [发行与操作交接回执](evidence/serve-chatkit-registered-mcp-20261202/delivery.json)

回退包模型退出和主网关切换后，同一浏览器授权都取回了原工具查到的文档出处。故障前后的 Agent 工具记录和浏览器历史摘要一致，其他客户读取和已撤销凭据调用均返回 404。两次独立 Chat 均答 42。发行交接脚本也已修复，Q02 现与设备、Q03 和 R07 同指 rev648；原 rev646 条目已保留。ChatKit 候选待登记。 [故障验收](evidence/serve-chatkit-registered-mcp-20261202/managed.json) · [发行指针核对](evidence/serve-chatkit-registered-mcp-20261202/release-reference.json)

ChatKit 与 Agent 会话已在 Thor 主、轻配置上调用同一个已注册 HTTP MCP 工具。两个入口都返回了项目文档的准确出处。共执行 4 次工具调用和 4 次关联资源读取。跨客户访问和凭据撤销均返回 404，工具端请求计数保持不变。两份容量记录都能还原 rev648 的原始记录。当前默认仍是 rev648，ChatKit 候选待打包及受监护故障短验。 [业务回执](evidence/serve-chatkit-registered-mcp-20261202/business.json) · [容量记录](evidence/serve-chatkit-registered-mcp-20261202/qualification.json)

Thor 已登记 rev648 的自监护主包和回退包。两次独立故障分别触发模型重建和版本接管，两者恢复后都能生成与故障前逐字节相同的 3.6 秒语音，指出错误的 `voice` 字段，按客户取回原会话并完成新的 Chat。登记时服务保持停止，13 份客户与恢复状态通过复核。长稳和 NVML 失能冷启动的操作入口已针对新包复核。 [发行与交接回执](evidence/serve-speech-voice-discovery-20261202/delivery.json)

自监护候选已在两次故障后恢复业务。回退包的模型进程意外退出后重新就绪，主包的网关异常退出后经一次设备探测接管到回退包。两次均恢复原客户会话、拒绝其他客户读取，并生成与故障前一致的 86,400 样本音频。新的 Chat 都返回 `42`。 [进程恢复与接管回执](evidence/serve-speech-voice-discovery-20261202/managed.json)

在发行的主、轻配置上，Python 3.55.1 和 Node 7.47.0 分别经原生 TLS 验证了语音模型选择、错误字段和 WAV。两份独立引擎包在迁移目录后用包内程序复验通过，自监护主包、回退包均能还原 rev646 的两份资格记录。两次隔离故障短验随后通过，登记操作开始前设备版本为 rev646。 [SDK 回执](evidence/serve-speech-voice-discovery-20261202/capacity.json) · [候选包](evidence/serve-speech-voice-discovery-20261202/qualified.json)

语音能力发现候选已通过 Thor 短验。rev646 仅配置 Base 时仍列出九个内置音色，请求其中一个会把实际存在的模型报为 404。候选在该配置返回空列表，已配置模型与音色类型不匹配返回 400 并指出 `voice`，未知模型返回 404 并指出 `model`。CustomVoice 配置列出权重中的九个真实名称，使用 `ryan` 得到 3.6 秒单声道 WAV。三次启动、13 次业务 HTTP 和 105 次严格 NVML 查询均已核对。这次短验使用的对照发行是 rev646。[对照与候选回执](evidence/serve-speech-voice-discovery-20261202/checks.json)

Thor 已登记 rev646。两份包都在真实受监护故障后保留了客户的提示词音色，完成了 Live、独立转写、跨客户拒绝和所有者撤销。登记时服务意图为 STOPPED，13 份客户与恢复状态通过核对。长稳和冷启动的操作者入口均已预检。 [发行与交接回执](evidence/serve-prompt-voice-20261201/delivery.json)

PR #257 的能力清单检查发现 16 个语音与恢复源文件摘要已变化。已逐项核对权重身份、Live 音色消费、租户撤销、内存计量、恢复记录和操作者预检，更新原生入口和核心路由的能力说明。清单的 1,421 项源码摘要和 41 项反例检查均已通过。 [清单复核](evidence/serve-prompt-voice-20261201/source-inventory.json)

六版官方 SDK 在原生与可选 nginx 入口完成 36 个重试场景，实发 84 次 HTTP 请求。经上游接收后中断的 12 次写入各只提交一次；准入前的配额与恢复拒绝均能在条件恢复后重试成功。 [重试回执](evidence/serve-inference-http-errors-20261127/sdk-retries-six-20261201.json)

截至 2026-12-01，231 个范围内方法中有 219 个在六版官方 SDK 上均有已收录的成功回包，共 1,314 个方法与版本组合。逐格复核了 116 组记录的 3,256 次已归属请求，另有 1 次请求因缺少查询参数记录保留为未归属。剩余 12 个方法对应媒体生成或内容来源检测，待真实后端资源。 [逐格复核](evidence/serve-prompt-voice-20261201/sdk-coverage.json)

已验收两种真实恢复。备用包在其模型进程被终止后重建模型；主包的网关发生致命故障后，原 Guardian 选择已登记的备用包。两次都用故障前签发的音色返回 99,840 字节完整音频，独立转写正确，跨客户撤销返回 404，所有者成功撤销，新 Chat 返回 42。严格 NVML 查询分别通过 288 和 511 次。 [真实故障短验回执](evidence/serve-prompt-voice-20261201/managed.json)

预检现可分别绑定本次控制代码和原生程序的构建来源。两份候选包涉及的 86 个原生文件与历史提交逐一匹配；网关、守护进程、设备控制器与 CUDA 探针的二进制均通过摘要校验。37 项针对性 CPU 检查通过。 [预检回执](evidence/serve-prompt-voice-20261201/native-source-preflight.json)

Guardian 已封装独立的主包和回退包。恢复记录现在要求每档真实音色签发、Live 完整音频、独立转写、租户隔离、撤销及同次严格租约。两档记录均能还原 rev644 的全部旧证据。删除音色记录、篡改转写并重新计算摘要、借用另一档结果，六个反例均被正常校验入口拒绝。两份独立引擎包各有 57 项启动参数通过异目录核验。 [配置、包摘要与反例](evidence/serve-prompt-voice-20261201/qualified-packages.json)

提示词音色的完整 MTP 主配置和轻量配置均已通过 Thor 短验。原主配置 Live 播放时，单次 7,666,705,408 字节的 Talker 分配持续 6.58 秒，覆盖严格 NVML 查询超时。分块候选能播放，但在下一次签发音色时再次超时。修复仅在支持并发统一内存的集成 GPU 上对只读 ASR 和 TTS 权重使用按需映射，保留整份权重的 RAM 准入和 CUDA 配额。Python 与 Node SDK 各完成 7 次 HTTP 和 1 次 Live，主／轻量分别通过 98／78 次严格查询，两次完整 PCM 与旧轻量结果逐字节相同。默认发行仍为 rev644，受监护的主备交接待验。 [分配时间线、原始失败与业务回执](evidence/serve-prompt-voice-20261201/speech-weight-memory.json)

已按通过实机验证的完整轻量配置封装独立服务候选包。重新复制后，包自带的校验器核对了引擎、客户端文件及 57 个启动参数。删除音色模型或替换权重摘要的两个反例均被拒绝。原包可供后续受监护验收，默认发行仍为 rev644。 [清单与复核记录](evidence/serve-prompt-voice-20261201/sealed-light.json)

提示词音色已经过主配置签发、轻量配置重新读取的实机验证。三个语音模型共用经校验的文本分词器后，启动估算减少 512 MiB，MTP 主配置按登记的 8,192 上下文就绪并创建音色。进入 Live 时严格租约的第 72 次 NVML 查询超时。轻量配置从已停止主进程的对象库副本读取同一 ID，完成 Live、独立转写、撤销和 Chat，76 次 NVML 采样通过。原生迁移器也已验证可以显式启用该能力，反向丢失能力会被拒绝。另一次完整轻量配置的回答有多余文本，独立 ASR 确认音频也包含多余话语，原失败保留。默认仍为 rev644。 [设备与迁移回执](evidence/serve-prompt-voice-20261201/capacity-handoff.json)

六版官方 SDK 已通过原生 TLS 入口创建并删除提示词音色。三版使用具名方法，三版使用 SDK 通用请求。两版 Python 和一版 Node 复用同一音色，各自建立独立 Live 会话，正常关闭，各输出 99,840 字节 PCM。独立 ASR 三次均完整识别目标句。跨客户删除和重复删除返回 404。本轮使用媒体关闭、MTP 关闭的候选配置，默认发行仍为 rev644。 [实机明细](evidence/serve-prompt-voice-20261201/sdk.json)

服务和自监护包现在可选配提示词音色。包清单记录独立权重与编码器，验证与启动命令保留客户选定目录，升级检查会拦住丢失已启用音色模型的目标包。83 项打包与迁移用例、1 项 C++ 能力声明用例通过。默认发行仍为 rev644，主备实包与官方客户端验证待办。 [包合同](evidence/serve-prompt-voice-20261201/package-contract.json)

提示词音色候选已在 Thor 的轻量配置完成真实 HTTP 与 Live 往返。两次创建分别保存了指定台词和主模型生成的台词。重启候选后，同一音色 ID 在两个连续会话各输出 99,840 字节 PCM，独立 ASR 均逐字识别，两次正常关闭，删除后的请求返回 404。默认发行仍为 rev644，发行包绑定、回退与官方客户端的提示词音色验收继续。 [实机回执](evidence/serve-prompt-voice-20261201/business.json)

已登记的 rev644 轻量配置通过六版官方 SDK 的授权录音、自定义语音和撤销闭环。两版 Node 发出 26 个请求，四版 Python 发出 54 个。每版都将自己刚收到的 WAV 原字节交给独立 ASR，转写得到完整目标句。80 个响应中有 54 个成功、24 个预期 404、2 个预期 400。两个模型分别完成独立 Chat 并回答 42，两次严格租约累计 282 次 NVML 查询通过。客户端矩阵新增 34 个实际成功组合，目前范围内 231 个方法中，219 个均有六版实机成功证据，共 1,314 个组合；依赖外部资源的 12 项继续待交付。 [两轮实机回执](evidence/serve-voice-sdk-lifecycle-20261201/issued.json) · [客户端矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

语音验收现在记录官方 SDK 发送的 Accept，同时核对响应类型、SDK 读取的原始字节和解码后的 WAV。六版 SDK 的 60 次本机 TLS 请求通过，六版 Speech 都明确请求 application/octet-stream。使用登记轻量容量的候选引擎完成前三版 Python 客户端共 41 个请求，三次独立 ASR 均得到完整目标句，撤销后合成返回 404。第四版已收 7 个响应，下一次 Speech 期间严格验收器因 NVML 超时终止。合计有 48 个真实响应，CPU 协议验证和候选局部业务分别记录，正式发行矩阵仍待核验。 [六版客户端](evidence/serve-voice-sdk-lifecycle-20261201/cpu-accept.json) · [反例](evidence/serve-voice-sdk-lifecycle-20261201/accept-controls.json) · [设备现场](evidence/serve-voice-sdk-lifecycle-20261201/candidate-light-accept.json)

六版官方 SDK 的语音客户端通过 60 次本机 TLS 请求。三版较新客户端可直接调用八个语音方法，三版较旧客户端以通用请求调用七个授权录音和声音管理方法，Speech 均有具名方法。修正了 Node 6.34.0 独立安装目录的识别。测试核对了上传文件、合成音频字节、错误响应和 SDK 版本，使用已存响应回放；真实服务的六客户端业务覆盖数仍待本轮模型短验更新。 [客户端验证记录](evidence/serve-voice-sdk-lifecycle-20261201/cpu.json)

Thor 已登记 rev644 主备包。搜索结果经过模型重建和主网关切换后仍可按客户取回，未配置搜索来源时普通 Chat 可用。登记时服务意图为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。24 小时长稳入口和 NVML 冷启动计划均已完成预检。 [发行与交接回执](evidence/serve-web-preview-content-20261201/delivery.json)

网页搜索主、备包均已通过受监护恢复验收。模型进程退出后由原 Guardian 重建服务，主网关致命退出后由登记的回退包接管。两次恢复都读回了先前的两份搜索结果，所属客户查到版本 642，另一客户得到 404，新建 Chat 均答 42。两轮共 4 次模型启动、696 次完整 NVML 采样。原先的夹具错误和启动等待超时单独保留。 [故障、HTTP 与资源回执](evidence/serve-web-preview-content-20261201/managed.json)

网页搜索修复已生成独立的主包和回退包。两包核对了 1,331 份构建输入、1,120 份协议输入，以及实际随包的应用 schema 和 OpenAPI。原生引擎有 3 份源码变化。Serve 源码清单的 1,419 项摘要与 40 个变异检查均已通过。两个包仍待受监护恢复验收。 [包与源码核对](evidence/serve-web-preview-content-20261201/packages.json)

原生 VoiceDesign 现在按独立权重摘要选择模型，提示描述直接参与生成，语言前缀后省去预设说话人。41 项配置与生成用例、7 项真实元数据加载用例通过。官方生成代码在 CPU 上给出的 173 行预填充和 29 行后续文本与原生实现逐行一致。当前已检查模型头和元数据，完整权重、可复用的 Live 音色、跨客户隔离及真实发声仍待验收。 [配置与提示对照](evidence/serve-prompt-voice-20261201/conditioning.json)

PR #252 的两组源码核对发现，媒体进程、Guardian、NVML 租约验收器和容量历史记录共 4 个文件仍引用旧摘要。已按 rev642 的实机回执复核这 4 项。当前 1,419 项源码摘要一致，40 项清单反例均通过。 [主机检查记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46569940768/job/142378290958)

网页搜索候选的两套容量已取得发行资格。每份新记录均能重建 rev642 对应的原记录，9 项 CPU 检查通过，篡改引擎、容量、所属响应、结果数量、历史证据和入口的 7 项反例均被拒绝。按默认参数启动一次，未配置网站时搜索返回 503 和 web_search_not_configured，同一模型继续回答 42，就绪检查返回 200。此次短验共 35.392 秒，38 次 NVML 查询完整。 [容量资格](evidence/serve-web-preview-content-20261201/profiles.json) · [默认配置短验](evidence/serve-web-preview-content-20261201/default.json)

预览网页搜索通过登记主、轻两种容量的原生 HTTPS 短验。主配置从项目归档找到了 pdf-low-1.png。切到轻量配置后，所属客户读回了相同的输出，另一客户收到 404。轻量配置的空选择返回完整 SSE 终态 NO_RESULTS，期间没有请求网站。两次独立 Chat 均答 42，82 次 NVML 采样均成功，模型进程和端口已释放，20 份部署文件摘要一致。 [两套容量与租约回执](evidence/serve-web-preview-content-20261201/capacities.json) 登记默认版本仍为 rev642。

预览网页搜索候选通过 Thor 实际模型 HTTP 短验。模型从项目的 PDF 验收页面返回正确文件名 pdf-low-1.png，取回的 3696 字节 PNG 与仓库原件摘要一致。带日期别名的 SSE 请求选择空数组后没有访问网站，完整终态回答 NO_RESULTS。缺少位置类型返回 400 并指出具体字段，独立 Chat 答 42。本轮一次模型启动，耗时 57.05 秒，端口已释放，20 份部署文件保持原摘要。当前登记版为 rev642。 [HTTP 与租约回执](evidence/serve-web-preview-content-20261201/http.json)

修复了 Responses 两个 `web_search_preview` 名称的结果类型与位置参数。发行版在 40 组合同对照中符合 18 组，修复版和随包 schema 均符合 40 组。15 项 C++ 检查和 2 项请求 schema 检查通过。实取网页时，只选图片会跳过无图页，选空数组时不会发起网络请求。正式 CMake 构建核对了 1120 项来源，3 项原生实现有变动。候选等待模型 HTTP 短验。 [输入对照和本机验证](evidence/serve-web-preview-content-20261201/cpu.json)

六版官方 SDK 分别创建、读取、列出和取消 Batch。两个客户用真实发行资料各跑完一项任务，两个答案均为 642。另四项任务成功取消，六次跨客户读取均返回 404。实测 40 次 SDK 请求、16 次文件操作，独立 Chat 答 42。新增 18 个对应版本组合，当前 219/231 个方法有成功响应，其中 211 个已覆盖全部六版，累计 1280 个成功组合。 [设备回执](evidence/serve-issued-batch-sdks-20261201/issued.json)

六版官方 SDK 交叉写入和读取了六份 rev642 发行记录查询。六次模型回答均为 642，标准与 Beta 入口给出相同的输入 token 数，两条原始消息按提交顺序读回。跨客户删除和删除后读取分别 6 次返回 404，独立 Chat 回答 42。这 42 次原生 HTTPS 请求新增 20 个成功组合。219/231 个方法已有成功响应，其中 207 个覆盖全部六版 SDK，累计成功组合 1262 个。 [原始回执](evidence/serve-issued-response-records-20261201/issued.json)

rev642 已在 Thor 登记主包和独立回退包。模型重建和主网关切换后，指定的软件插件均能从空缓存建立加密通话，4 通电话和 2 次独立 Chat 均答 42。登记时启动模型 0 次，13 份客户与恢复状态完成核对。本版的 24 小时音频长稳入口与 NVML 不可用冷启动计划均已预检。 [发行回执](evidence/serve-live-media-discovery-20261201/delivery.json)

Thor 上的托管主包和回退包已通过故障恢复短验。主网关异常退出后，Guardian 切到登记的回退包。单独终止回退包的模型进程后，同一 Guardian 重建了模型。两轮合计 4 通加密通话、2 次独立 Chat 均答 42，4 次跨客户控制都返回 404。默认系统插件目录在隔离环境中为空，四代模型均从指定的 12 个软件插件建立了缓存。 [托管故障与清理回执](evidence/serve-live-media-discovery-20261201/managed.json)

托管回退包首次就绪后，实机发现 Guardian 启动控制器时丢失 GStreamer 搜索设置。该次验收失败，模型和端口已正常释放。修复后，两项真实 CPU 进程测试分别验证四个设置只到达控制器和模型，以及超长插件路径下核心仍可就绪。 [托管启动与 CPU 回执](evidence/serve-live-media-discovery-20261201/guardian-environment.json)

六版官方 SDK 已补齐分片上传、取消、文件列表和元数据读取的 22 个版本组合。40 次原生 HTTPS 请求传递真实发行记录。3 个两段上传均按指定顺序还原 11758 字节并通过摘要校验，5 个待处理上传成功取消，跨客户访问 4 次均返回 404。独立 Chat 答 42。现在有 219/231 个方法取得真实成功响应，1242 个成功组合，其中 200 个方法覆盖全部六版。 [上传与文件回执](evidence/serve-issued-upload-sdks-20261201/issued.json)

软件媒体插件修复已通过主、轻两种容量的发行资格核对。每套容量都保留上版业务记录，并绑定本次冷缓存、默认关闭录音的真实通话和独立 Chat。验收器现可核对同一 NVML 采样进程的每次真实查询及其最终退出。75 次查询完整，7 项 CPU 检查通过，篡改引擎、容量身份、历史回执、录音策略或入口的 5 项反例均被拒绝。 [容量资格回执](evidence/serve-live-media-discovery-20261201/profiles.json)

正式 CMake 构建已在登记的主、轻两种容量上各完成一次加密通话。系统插件目录为空时，两次工作进程均从 12 个指定软件插件建立新缓存，两次通话和两次独立 Chat 都答 42。两个配置实测报告新协议摘要，MTP 开关与各自的登记记录一致。模型与入口均已退出，端口全部释放。 [构建与两套容量回执](evidence/serve-live-media-discovery-20261201/capacities.json) 当前默认包为 rev640。

rev640 上，六版 SDK 均从真实录音恢复出独立的加密会话，并完成 Live 和 Realtime 接听及 Realtime 转接。12 通入呼收到 24 份签名通知，六次转接均由对端确认，两个独立 Chat 均答 42。公开矩阵已核对 219/231 个方法、1220 个方法与 SDK 版本组合。余下 12 个方法等待图像、视频生成或内容来源检测资源。 [设备与 SDK 回执](evidence/serve-live-incoming-fork-sdk-20261201/issued.json)

在 Thor 的隔离挂载中清空系统插件目录后，媒体候选使用指定目录的 12 个软件插件创建了新注册表。经原生 HTTPS 建立的加密 WebRTC 通话和独立 Chat 均答 42。创建、跨客户访问、挂断和释放后访问依次返回 201、404、200、404。单次模型启动、业务和退出共耗时约 40 秒，测试进程退出后端口已释放，20 份受保护文件摘要一致。 当前默认包为 rev640，候选待发布。 [业务回执](evidence/serve-live-media-discovery-20261201/http.json)

rev640 的六版 SDK 通过原生 HTTPS 各建了一通 WebRTC 并由原客户挂断。三份裸 SDP 和三份 multipart 请求均得到 201，六次跨客户和六次释放后挂断均得到 404。六条加密数据通道都完成会话更新。通话内的模型和另一客户的独立 Chat 均回答 42。累计 215/231 个方法、1196 个方法与 SDK 版本组合有成功响应。 [SDK 请求与释放回执](evidence/serve-realtime-call-controls-sdk-20261201/issued.json)

已修复 WebRTC 和 SIP 子进程丢失 GStreamer 系统插件目录和注册表冻结设置的问题。Thor 上六种启动组合中，原版四种丢失设置，候选六种均符合配置。一次从空注册表开始的真实 Opus 通话加载了 12 个软件插件，双向分别收到 28,768 和 28,288 个采样，进程树未访问 GPU 设备或 Argus。此项为 CPU 验证，发行包仍待业务短验。 [启动与通话回执](evidence/serve-live-media-discovery-20261201/cpu.json)

rev640 的六版官方 SDK 各完成一次本地 TLS 中继外呼、转接和挂断。6 次创建返回 201，所属客户的 12 次控制返回 200，另外 6 次跨客户转接均返回 404。真实中继回送转接通知和挂断应答，独立 Chat 返回 42。累计 213/231 个方法、1184 个方法与 SDK 版本组合取得真实成功响应。 [SDK 请求与中继回执](evidence/serve-live-outbound-sip-20261201/issued-dial-sdk.json)

rev640 已在服务停止时登记外呼主包和独立回退包。默认关闭录音，两个包均可通过部署命令显式开启录音。两种策略都通过了模型重建和网关故障接管，8 次本机隔离中继通话双向收发加密音频，4 次独立 Chat 都答 42。允许录音时原客户能按原摘要下载故障前的 WAV，默认策略在恢复前后均拒绝录音。登记期间启动模型 0 次，13 份客户与恢复状态通过核对。24 小时长稳已为用户准备操作入口，NVML 冷启动已预检。 [发行回执](evidence/serve-live-outbound-sip-20261201/delivery.json)

托管主包和独立回退包在默认关闭录音、部署显式开启录音两种策略下，分别通过网关接管与模型重建。8 通本机隔离中继电话均完成加密双向音频，4 次独立 Chat 都答 42。默认部署拒绝录音且故障前后均查不到录音。显式启用时，所属客户分别从两种故障后取回原 WAV，摘要一致，另一客户请求返回 404。4 次通过的短验合计启动模型 8 次，另有 3 次未通过的尝试，明细见回执。下一步在停止态登记发行包并检查运维入口。 [恢复回执](evidence/serve-live-outbound-sip-20261201/managed.json)

回退包在模型重建后读回原有的 547012 字节录音，所有者返回 200，另一客户返回 404。247 次 NVML 采样成功，监视进程正常退出。该轮业务验收因元数据整文件摘要变化而失败。下载时对象存储会在同一事务内固定音频分块并将源修订号加一。离线只回退该字段就精确还原了故障前的文件摘要。验收器现保存真实原始快照并校验预期的新摘要，内容、权限、有效期或修订次数有任何其他变动都会失败。3 项针对性 CPU 用例及原默认策略的 4 份调用回执通过。下一步复验录音策略的两个恢复入口。 [录音读事务证据](evidence/serve-live-outbound-sip-20261201/recording-read-pin.json)

独占验收器可按租约初始化一次 NVML，每次采样重新查询所有设备及计算进程。66 项 CPU 检查通过，覆盖初始化、查询和关闭超时，采样进程异常退出，竞争时只清理自有进程。Thor 无模型短验完成 5 次独立查询、1 次关闭，采样进程以 0 退出并回收。下一步用相同严格条件复验开启录音的模型重建与网关接管。 [验证记录](evidence/serve-live-outbound-sip-20261201/lease-nvml.json)

默认关闭录音的外呼主包和回退包已在真实模型重建与网关切换后分别完成双向通话和独立 Chat。4 通电话都拒绝显式录音，双方查询内容均为 404。开启录音的回退包在模型替换后，原客户成功下载 561024 字节的原录音，另一客户得到 404；两轮完整验收都被独占监视器的 nvmlInit 超时中止。两次随后复查均正常，未发现其他 GPU 进程。默认发行仍是 rev638、STOPPED。下一步针对监视器初始化等待做有界复核，再完成录音配置的故障验收。 [实机分项结果](evidence/serve-live-outbound-sip-20261201/managed-progress.json)

主包与回退包自带的服务命令均已在 Thor 成功开启录音。两份派生包逐项保留各自原包的模型、媒体程序、客户端和容量记录，设置只有 `application_state.live_recordings` 发生变化。默认策略关闭录音。下一步在托管服务验证两种策略的双向通话和故障恢复。 [运行记录](evidence/serve-live-outbound-sip-20261201/sealed-recording-deployments.json)

从托管候选包执行 `q4t service prepare --live-recordings` 时，原包在服务目录顶层查找 Responses 客户端，实机返回 FileNotFoundError。打包器现按服务清单校验内层引擎和两个客户端的摘要，再打包时复核实际复制的字节。13 项 CPU 检查通过。原容量短验显式允许录音，默认发行策略关闭录音。下一步从两个修复后的封包分别配置录音，再验证两种策略的实际通话与故障恢复。 [复现与修复](evidence/serve-live-outbound-sip-20261201/recording-deployment-repair.json)

外呼主包和独立回退候选包已构建。两份包都绑定已验引擎、三个媒体程序和各自的前序发行，1120 份协议源码已与编译清单核对。可选的 arm64 媒体包已解包核对三个可执行文件。当前默认仍是 rev638、STOPPED。候选的自监护程序与 CUDA 探针已重新构建，待实机验证模型重建和网关故障切换。 [候选包记录](evidence/serve-live-outbound-sip-20261201/packages.json)

托管主、轻两套容量已完成外呼业务短验。两通电话分别收发 440/720 Hz 和 620/860 Hz 的加密音频，所属客户挂断后能取回双轨录音。切换到轻量配置后，原客户读回了 537016 字节的相同录音，跨客户读取返回 404。两套配置的官方 SDK WebRTC 会话均正常关闭，后续 Chat 均答 42。81 次 NVML 采样通过，进程、端口与共享 GPU 锁已释放。主备容量记录已核验，当前默认发行仍是 rev638。下一步验证模型重建与网关切换，再登记两份发行包。 [实机及容量记录](evidence/serve-live-outbound-sip-20261201/profiles.json)

外呼信令已解除对 CUDA 头文件的编译依赖。PR #251 的两项主机检查都在同一处失败，Thor 按无 CUDA 的主机参数复现后，改用定义请求 ID 的 HTTP 头文件，同一编译命令已通过。下一步复核远端检查并完成主、轻容量外呼短验。 [主机编译记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46513789114/job/142183812907)

主线已合入 PR #249 和 #250。rev638 的两份发行包所绑定的 1491 份源码在实际合并树上逐项核对通过，发行业务矩阵为 210/231 个方法、1166 个方法与 SDK 版本组合。外呼候选已与这份主线合流，下一步在同一份源码上验托管主备包。 [凭据发行记录](evidence/serve-realtime-credential-contract-20261130/delivery.json)

外呼从应答时起拥有两小时音频时间，普通 Realtime 仍为一小时。Thor 上两次短通话都实际收到了 440 Hz 来音，发出了 720 Hz 音频，并从所属客户的 HTTP 接口下载了双声道录音。第二通在应用关闭后又收到 14 个加密媒体包，HTTP 挂断一直等到中继确认 BYE 才成功。71 项 CPU 用例和 14 项隔离中继用例通过，两小时的精确边界采用进程内测试时钟；实际 GPU 短验分别为 42.6、43.6 秒。下一步将候选并入发行源码并验证主备包。 [音频时间、通话与清理回执](evidence/serve-live-outbound-sip-20261201/connected-audio.json)

六版官方 SDK 均在 Thor 候选上创建了 SIP 外呼、完成转接并挂断。每通都在转接时响应新的代理认证，挂断时响应新的中继认证。六次跨客户转接均返回 404，18 次归属客户请求成功，独立 Chat 答 42。三个新版 SDK 使用命名方法，三个旧版使用各自 SDK 的通用 HTTP 方法。候选还需完成两小时音频边界与主备发行验收，发行矩阵继续沿用 rev638。 [24 条 SDK 请求与通话回执](evidence/serve-live-outbound-sip-20261201/candidate-sdk-dial.json)

设备复核确认 jtop 和 Argus 相机服务自 11 月 26 日停用后仍为 disabled、inactive，GPU 设备无人持有，风扇控制正常。这次短暂占用来自缺少 DTMF 插件的语音测试。测试重建插件注册表时曾枚举 Jetson 的硬件插件。现只加载 G.711 通话实际需要的七个软件插件；在跟踪完整子进程的情况下，双向语音和 SRTCP 通过，GPU 设备访问和 Argus socket 连接均为零。 [设备与系统调用回执](evidence/serve-live-outbound-sip-20261201/jetson-software-registry.json)

Live 外呼会在首个 INVITE 发送加密媒体描述。Thor 上，模拟中继在 183 和 200 中确认同一描述，q4t 用空 ACK 确认通话，随后转接、挂断和独立 Chat 均成功。另一通忙线在释放并发名额后才发布失败事件，同一客户收到事件后立即建立第二通。12 项外呼和 18 项入呼媒体检查验证了双向 SRTP、SRTCP、同一语音流切换 PCMA/PCMU，以及中继明确拒绝首个描述时的一次延迟协商。当前为候选，待验项目包括两小时音频边界、对话内认证、SDK 外呼和主备发行。 [协商与资源回执](evidence/serve-live-outbound-sip-20261201/initial-offer.json)

Live 外呼候选已在真实模型上跑通原生 TLS HTTP 和 WebSocket。两次创建均在对端应答前返回 201。忙线的 486 与 ACK 对应同一失败事件，媒体槽复用后仍能回放原事件 ID，跨客户端查询返回 404。第二通建立加密媒体、完成转接并挂断，随后 Chat 返回 42。最终短验只启动一次模型，所有端口与子进程已释放。 当前验证使用运营商在 200 响应中发送媒体描述的流程。初始 INVITE 携带媒体描述、超过一小时的音频时间线、对话内新认证挑战、SDK 外呼实测及主备发行仍在计划中。 [原生通话回执](evidence/serve-live-outbound-sip-20261201/native-http.json)

Live 外呼请求的输入与返回格式已在开发分支完成 CPU 验证。号码、TLS 中继地址和 Digest 凭据按字段和字节数校验，返回体只公开 SIP 传输类型。9 项原生检查通过，808 个原有 SDK 样例全部一致。实际拨号仍待实现，当前发行与业务成功矩阵沿用既有结果。 [验证记录](evidence/serve-live-outbound-sip-20261201/input-contract.json)

PR #249 的内存保护用例现给进程创建和归属登记独立的启动时间。Thor 在子进程身份读取处暂停 160 毫秒，复现了主机 CI 中的 100 毫秒启动超时。修正后，同一复现及 55 项内存和期限检查全部通过。用例仍要求压力生效后 1 秒内终止真实子进程，重启次数为零且清理完成。 [主机失败记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46496160634/job/142121510442)

rev638 上六版 SDK 用 12 通独立 TLS 入呼验证了 Live 与 Realtime 拒接。运营商确认收到 486 并回送 ACK 后，归属客户端成功 12 次，跨客户和释放后查询各返回 12 次 404。随后 Chat 返回 42。累计 210/231 个方法、1166 个方法与 SDK 版本组合有真实成功响应。 [入呼、SDK 与清理回执](evidence/serve-sip-disposition-sdk-20261201/issued.json)

主线合入录音和视频 SDK 证据后，与 rev638 的四项实时凭据记录逐项去重。合计 208/231 个方法、1154 个方法与 SDK 版本组合有真实成功响应。

rev638 的四项实时凭据签发方法均已通过六版 SDK 的真实业务核对。24 份凭据各自兑换了不同的 WebSocket 会话。21 次签发使用 SDK 命名资源方法，3 次翻译凭据签发使用旧版 SDK 的通用请求方法。四条辅助 HTTP 请求单列。累计 205/231 个方法、1136 个方法与版本组合有真实成功记录。 [业务签发与兑换](evidence/serve-realtime-credential-contract-20261130/candidate-wire.json) · [发行](evidence/serve-realtime-credential-contract-20261130/delivery.json)

rev638 已登记主包和独立回退包。六版 SDK 的 24 份实时凭据均已兑换，主、轻容量分别完成真实录音转写。模型退出以及入口故障切换后，旧凭据在到期前返回 401，恢复后的新凭据再次识别出原句，各自的独立 Chat 均答 42。停止态登记期间模型启动 0 次，13 份受保护状态一致。24 小时长稳和 NVML 失能冷启动的操作计划已预检。 [发行回执](evidence/serve-realtime-credential-contract-20261130/delivery.json)

在独立回退包上终止模型进程、在主包上触发入口故障后，监护进程均接手并重新就绪。两次都用同一客户的未到期旧凭据取得 401，再用新凭据转写原录音，独立 Chat 均答 42。四份凭据和四个会话均不同。 下一步通过停止态发布流程登记主包与回退包。 [恢复回执](evidence/serve-realtime-credential-contract-20261130/managed.json)

已核对 rev574 在主、轻两套容量下的 12 次 Live 通话录音下载。六版 SDK 各有两份独立响应，请求 ID、录音 ID 和 2,620,472 字节 WAV 的摘要均可复核。HTTP 方法与路径按原始会话及实际 SDK 调用还原。业务成功矩阵现覆盖 204/231 个方法、1130 个方法与版本组合。 [来源与请求身份](evidence/serve-sdk-method-matrix-20261127/recording-sdk-binding.json)

六版官方 SDK 在已登记的 rev636 上传并读取同一段项目原创机器人视频。六份引用各自保留原始 4468 字节，六次跨客户读取返回 404，四次同客户跨版本读取成功。模型按 ID 调用 get_video_character，工具回填后返回登记名称，另一客户的 Chat 答 42。28 条真实请求将 SDK 成功矩阵扩至 203/231 个方法、1124 个方法与版本组合。 [实机验收](evidence/serve-video-character-sdk-20261201/issued.json) · [SDK 请求](evidence/serve-video-character-sdk-20261201/sdk-wire.json)

批次状态正确性测试现使用发行对象存储的单次 I/O 时限。此前 PR #247 的主机检查在重启后追加批次行时返回 504，该分页用例继承了人为缩短到 500 ms 的时限。Thor 已通过全部 29 项批次状态测试，包括跨页重启、丢失回执和并发追加。[主机失败记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46469761590/job/142028125105)

PR #247 的主机检查在读取向量批次验收回执时加载了可选的 WebRTC 库。该检查现在直接读取同一份发行容量回执。在显式禁止加载 GObject 绑定的环境中，6 项回执与反例检查全部通过。接下来核对 GitHub 的两项主机检查。 [原始 CI 记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46462158490/job/142001012139)

主配置开启 MTP，轻配置关闭 MTP。两个独立客户通过官方 Python SDK 签发转写凭据，再用 Node SDK 经 WebSocket 发送同一段真实录音，两次均识别为“请查询当前项目版本号。”。各自凭据访问普通模型列表均返回 401，独立 Chat 均答 42。两次模型启动的业务短验分别用时 45.165 和 39.942 秒，81 次 NVML 采样成功。两份容量记录已登记，默认发行仍为 rev636。 下一步验证服务接手后重新签发的凭据与独立回退包。 [容量回执](evidence/serve-realtime-credential-contract-20261130/capacity.json)

六版官方 SDK 在实时凭据候选上签发了 24 份会话凭据，全部通过对应 WebSocket 完成兑换。真实录音转写为“请查询当前项目版本号。”，中文交易录音译为英文，输出语音由独立 ASR 复核。两个对话入口和独立客户的 Chat 均答 42，两次越权请求返回 401。本轮隔离实例关闭 MTP，预填充上限 2048，严格租约记录了 68 次正常 NVML 采样。首次开启 MTP、预填充上限 4096 的试验在 NVML 初始化时中止。该时段驱动记录了 128 条显存分配错误；15 份已签发、14 次已兑换的部分结果保留为诊断记录。两次均释放了测试资源，默认发行仍为 rev636。下一步验收主包、回退包与恢复后的凭据业务。 [候选实测](evidence/serve-realtime-credential-contract-20261130/candidate.json) · [原始中止记录](evidence/serve-realtime-credential-contract-20261130/monitor-abort.json)

rev636 的 SDK 业务矩阵新增了活动向量文件批次取消。六版官方 SDK 各自在工作进程认领后取消批次、核对终态并读回原文件。87 条 SDK 请求中 74 条成功，13 条租户或父资源隔离检查返回 404。四条普通 HTTP 请求单独核对。创建、取回与取消合计新增 11 个方法与版本组合，累计 201/231 个方法、1112 个组合有真实成功记录。 [发行与恢复](evidence/serve-vector-batch-presentation-20261130/delivery.json) · [原始请求](evidence/serve-vector-batch-presentation-20261130/sdk-wire.json)

rev636 已登记原生向量文件批次修复的主包和独立回退包。六版 SDK 均在索引运行时取消批次，12 个文件进入已取消终态，普通 HTTP 与各 SDK 分别取得其声明要求的类型。模型另行检索到发行号 634，另一客户的 Chat 答 42。同一批次和原文件在主容量、轻量容量、模型重启和原生入口切换后均可取回。停止态登记期间模型启动 0 次，13 份受保护状态一致。24 小时长稳和 NVML 失能冷启动的操作计划已预检。 [发行回执](evidence/serve-vector-batch-presentation-20261130/delivery.json)

回退包的模型退出后由原监护进程恢复，主包的原生入口异常退出后切换到独立回退包。两组分别完成 22 和 23 条文件批次请求。恢复后两种客户端回包均保留原批次、两个已取消文件及原文摘要，跨客户访问返回 404，独立 Chat 均答 42。第一次准备测试租户时遇到每分钟 30 条的限额，模型启动 0 次。通过配额接口设置隔离夹具后完成两组验收，20 份受保护文件校验一致。当前登记仍为 rev634。 [恢复回执](evidence/serve-vector-batch-presentation-20261130/managed.json)

主容量在索引期间取消项目资料批次，轻量容量重开同一批次，仍可用普通 HTTP 和 Node SDK 分别读取标准与兼容的对象类型。两个原文件的字节摘要一致，跨客户访问返回 404，两个容量下的独立 Chat 均答 42。两次模型启动分别完成 13、10 条专项请求，另有 78 次正常 NVML 采样。候选已取得容量资格，当前设备登记仍为 rev634。 [容量回执](evidence/serve-vector-batch-presentation-20261130/capacity.json)

原生向量文件批次的创建、读取和取消现在按客户端选择回包。普通 HTTP 返回上游 OpenAPI 声明的 `vector_store.file_batch`，六版官方 SDK 收到其类型声明要求的 `vector_store.files_batch`。同一历史批次可用两种方式读取，存储中的 ID、终态和文件计数均保留。可选 nginx 的独立与自监护配置共享同一转发规则。 Thor 候选在 52.751 秒内完成 91 个不同请求。六个 SDK 都在工作进程认领后取消了批次，12 个文件均已取消。后续独立批次成功索引发行记录，模型经 file_search 答出 634，另一客户通过 Chat 得到 42。登记的默认仍为 rev634，本次候选回执尚未计入发行矩阵。 [实机回执](evidence/serve-vector-batch-presentation-20261130/candidate.json) · [历史批次与 CPU 检查](evidence/serve-vector-batch-presentation-20261130/cpu.json)

实时转写凭据签发现在省略未配置的候选语言列表，手动提交音频时也省略 HTTP 回包中的断句器。WebSocket 仍用显式 null 表示手动提交，已配置的语言提示、服务端及语义断句参数按原值返回。原生候选通过 7 项注册测试，9 种签发响应通过冻结的上游 schema 校验，另核对 18 种 WebSocket 会话表示。六版 SDK 在本机 TLS 夹具上完成 24 次签发。已用最终候选 `3eafc59d4096` 复核同一组 7 项原生测试。下一步用候选程序兑现真实凭据并验证对话、转写和翻译。 [CPU 回执](evidence/serve-realtime-credential-contract-20261130/cpu.json)

六版 SDK 经 rev634 原生 TLS 读取了同一 Agent 工具回合发布的六份发行记录。模型先调用 read_release_record，回填后回答 634。各客户端列出产物、读取元数据、核对下载字节并删除各自的副本，六份工作区源文件仍可列出。24 次跨客户请求、6 次错绑会话下载和 18 次删除后访问均返回 404，独立 Chat 回答 42。100 条实机请求使成功回包覆盖增至 200/231 个方法、1101 个方法与 SDK 版本组合。 [实机回执](evidence/serve-session-artifact-sdk-20261130/issued-six-sdk.json)

六版官方 SDK 通过 rev634 原生 TLS 在标准与 Beta 入口分别创建后台发行审查。12 个任务均在输出文本后断线，按事件序号续读，再由原客户取消。重复取消和重新读取均保留已生成文本与实际用量，调度器逐个释放计算槽。12 次跨客户取消均返回 404，另一客户随后通过 Chat 得到 42。两轮共取得 81 个独立请求 ID，其中首轮保留了 JSON 模式创建后要求 SSE 续读的 400。业务矩阵达到 196/231 个方法、1077 个方法与版本组合。 [实机回执](evidence/serve-sdk-routes-20261126/background-cancel-20261130.json)

六版官方 SDK 通过已登记的 rev634 原生 TLS 接口各自压缩真实发行记录。12 个窗口均保留用户消息并生成密封摘要；六次同客户续写都从窗口恢复出发行号 634，六次跨客户尝试返回 400，独立 Chat 回答 42。两轮共 25 个不同的请求 ID。首轮四条保留原回包，修正旧 SDK 在创建 Responses 时的缓存期限校验后，续验只发送剩余 21 条。业务矩阵达到 194/231 个方法、1062 个方法与版本组合。 [实机回执](evidence/serve-sdk-routes-20261126/compact-six-sdk-20261130.json)

Responses 的七种 Beta 方法现在按请求实际选择的 OpenAPI 操作校验。修复前，标准版规则会误拒合法的 Agent 消息，也会放过类型错误的 Agent 名称。已用冻结的上游合同和六份原始 TLS 回包复核，包括应继续判定失败的两份旧回包。此次复核使用 CPU；业务矩阵计数仍沿用已测量的请求。 [选择器复核](evidence/serve-sdk-routes-20261126/responses-selector-contract-20261130.json)

六版官方 SDK 在已登记的 rev634 原生 TLS 入口上传同一段 2.88 秒的中文录音，均译为 “Please check the current project version number.”。五种输出格式已覆盖，SRT 与 VTT 的语音区间均为 0.640–2.800 秒。六次未知模型请求返回 404，另一客户的 Chat 回答 42。共 13 条真实请求，一次模型启动，整轮短验 53.332 秒，52 次 NVML 采样正常，端口与 GPU 租约已释放。SDK 业务矩阵累计 192/231 个方法、1050 个方法与版本组合有成功回包。 [实机回执](evidence/serve-audio-translation-20261124/issued-six-sdk-20261130.json)

复核 rev460 的真实语音翻译回复时，发现官方 OpenAPI 的两个 JSON 分支都接受带时长和语言的对象，默认 oneOf 校验因此拒绝合法的 verbose_json。验收器现在可以按上传表单里的 response_format 选择官方分支。原始 JSON 与 verbose_json、11 个反例及 8 项针对性 CPU 测试已复核。历史回执未保存请求 ID，此处按内容复核记录。 [格式复核](evidence/serve-audio-translation-20261124/response-formats-20261130.json)

复核了与 rev326 发行引擎和原生 TLS 入口相同的 19 条 Python 3.55.1 实机语音请求。18 条计入 SDK 矩阵，新增授权创建、改名、列表、建声和语音合成五个方法。两段流式输出均由独立 ASR 在无提示词条件下读回预期句子。历史删声回复的类型错误已单列，rev614 有修复后的回包。累计 191/231 个方法、1044 个方法与版本组合有成功记录；本次离线复核新增模型启动 0 次，原声听感仍待验。 [复核记录](evidence/serve-archived-voice-sdk-20261130/qualification.json)

公共主机重建 SDK 回执时，读取旧版缓存期限的版本表触发了缺少 referencing 的导入错误。已将版本表放回 SDK 矩阵模块。系统 Python 在未安装 referencing 的条件下通过 17 项矩阵和 3 项 Evals 检查，完整校验环境另通过 7 项合同检查。73 条实机回执继续使用。 [主机复核](evidence/serve-project-review-sdk-20261130/host-import.json)

六版官方 SDK 已用 rev634 完成项目复核。原告警、复核单和源回答 72 按 ID 读回，18 次跨客户读取均返回 404。六次 Decisions 均选出登记版本 rev634，六次 Moderations 均完成告警原文分类，独立 Chat 回答 42。两次启动合计 73 条真实 TLS 请求、13 次模型推理。首轮 3 条原始回复经版本校验直接复用，续验发送 70 条。业务矩阵累计 186/231 个方法、1039 个方法与 SDK 版本组合。 [业务回执](evidence/serve-project-review-sdk-20261130/issued-six-sdk.json)

rev634 实机的第三个请求读回了原回答 72。首次验收把 Python 2.8.1 的缓存期限拼写按新版 OpenAPI 校验而失败。已核对六版 SDK 声明，Python 2.8.1、Node 6.34.0 使用 in-memory，其余四版使用 in_memory。两种回复完整内容只差该字段。版本专属校验保留原始字节，42 项正反例复核通过，首轮 3 条真实请求将按其请求 ID 复用。 [复核记录](evidence/serve-project-review-sdk-20261130/client-contract.json)

六版官方 SDK 在本机 TLS 回放中分别解析了五种已有实机回复。三版旧客户端通过 SDK 通用方法读取 Safety 和调用 Decisions，六版都使用专用方法读取 Responses 和调用 Moderations。原始告警、复核单和模型回答 72 与旧运行回执一致。本次 30 个请求用于核对客户端解析，模型启动 0 次。下一步在已登记发行包验证客户隔离与两项实时分类。 [回放记录](evidence/serve-project-review-sdk-20261130/cpu.json)

六版官方 SDK 在已登记的 rev634 上通过八个接口读回旧模型生成的子代理历史。两轮回答为 576 和 577，按游标读取的父回合追踪、子回合及消息均匹配原记录。48 次跨客户请求和 12 次错绑父回合请求均返回 404。本轮 145 条 TLS 请求、一次模型启动，独立客户的新 Chat 回答 42。业务矩阵累计 182/231 个方法、1015 个方法与 SDK 版本组合。 [业务回执](evidence/serve-session-history-sdk-20261130/issued-six-sdk.json)

在公共主机检查中，链接器找不到 5 个技能读取符号。已在公共构建和 Thor 主机测试共用的源文件清单加入 agent_session_tool.cpp。本机按独立测试目标启用警告即错误编译，通过符号和链接命令核对。rev634 的模型、原生入口和协议仍对应实际业务验收的字节。 [主机构建记录](evidence/serve-hosted-skill-archives-20261130/host-build.json)

rev634 已登记托管技能工作区的主包和独立回退包。删除源模板和注册项后，真实模型通过只读工具读出发行号 628 和 632。两种容量配置、受监护模型恢复及原生入口切换均保留原会话和工具结果。登记时模型启动 0 次，13 份受保护状态校验一致。24 小时长稳及 NVML 失能冷启动的操作计划均已预检。 [发行回执](evidence/serve-hosted-skill-archives-20261130/delivery.json)

六版官方 Python 和 Node SDK 通过原生 TLS 读取了旧版真实模型留下的同一份子代理会话。八个读取方法共完成 144 次请求，两轮回答为 576 和 577，父子回合、分页与追踪对应一致。每个客户端的八次跨租户读取和两次错绑父回合查询均返回 404。原始对象及六份副本逐文件一致。本轮使用原生 CPU 处理器，下一步在登记发行包做业务短验。 [验证回执](evidence/serve-session-history-sdk-20261130/cpu.json)

托管技能通过两次受监护的真实故障验收。回退包的模型退出并恢复后、主包的原生入口异常退出并切换到独立回退包后，同一会话均保留首轮原始工具结果，模型再读另一份文件答出 632。两组各 25 条技能请求，独立 Chat 均答 42。运行结束端口释放、20 份受保护状态一致；下一步以停止态登记发行。 [恢复回执](evidence/serve-hosted-skill-archives-20261130/managed.json)

主容量模型从已删除源模板和注册项的托管技能读到 628。轻容量重开同一个会话，读回首轮原始工具结果，再从另一份文件读到 632。两次分别完成 14、11 条官方 Node SDK 请求，独立 Chat 均答 42。严格租约内启动两次模型，88 次 NVML 采样成功。两份新容量记录均可还原前版；当前默认仍为 rev632，下一步验证独立回退包的受监护恢复。 [容量回执](evidence/serve-hosted-skill-archives-20261130/capacity.json)

Thor 候选已通过官方 Python SDK 的真实托管技能查询。删除源技能和模板后，模型从工作区自有的技能归档读出原发行记录的 493 字节，回答 628。两次启动共 20 次原生 TLS 请求；重启后原会话、工具调用、结果与回答逐项一致，另一客户的 Chat 回答 42。首个验收脚本误要求工具结果出现 item.done，原失败保留。官方 schema 和原始流确认该输入项应为 item.added，随后只补验剩余事项。三个端口已释放，20 份受保护文件校验一致。候选的容量配置、受监护恢复及发行仍待验。[真实调用回执](evidence/serve-hosted-skill-archives-20261130/native-tool-call.json)

托管技能首次设备短验中，官方 Python SDK 收到三个真实 Agent 事件，随后在空的 SSE 消息上报 JSONDecodeError。已定位到订阅心跳额外写出的空行。修复保留事件 ID 和心跳频率。原生订阅回归复现并验证了修复；用同一份真实事件录制插入两次心跳，修复后四版 Python 和两版 Node 均逐项读回 13 个事件。首次设备短验已释放端口和租约，驱动停止模型后退出码为 0。真实技能查询留待修复后复验。[验证记录](evidence/serve-hosted-skill-archives-20261130/agent-sse-heartbeat.json)

托管环境现可安装内联技能及注册表的默认、最新和指定版本。工作区持有加密归档，删除模板和源技能后仍能读回原文件。Agent 会话的原生只读工具按技能序号列目录、分页读文件，和其他服务端工具共享调用预算。Thor 上旧版本四种创建请求均返回 503；候选 11 次 TLS 请求和 10 项 CPU 检查通过。真实模型调用、故障恢复与发行仍待验。[验证记录](evidence/serve-hosted-skill-archives-20261130/mounts-cpu.json)

环境模板现在通过隔离的技能归档解析器核对内联 ZIP 和 SKILL.md 中的名称、描述。旧实现对三种错误更新均返回 200。Thor 原生 TLS 和官方 Node SDK 验证了修复后的 13 个请求，三种错误均返回 400，原模板逐次读回一致。4 项原生回归通过，覆盖容器技能显示别名和从旧工作区恢复挂载。用修复前的进程创建了含错误归档的模板，关闭存储后由新进程重新打开，8 次请求验证了读取、改名、重新提交时校验、清空和删除。托管 Agent 实际安装和使用技能、发行包短验仍待完成。 [验证记录](evidence/serve-hosted-skill-archives-20261130/cpu.json)

六版官方 SDK 在已发行的 rev632 上从项目发行记录创建工作区，挂接会话并读写文件。六次事件提交均返回空体 202，六条实时订阅收到完成和空闲终态，流式文本与会话历史均答 628。共 163 条原生 TLS 请求、1 次模型启动，独立 Chat 答 42。业务矩阵新增 12 个有成功记录的方法和 75 个方法与版本组合，累计 174/231 个方法、967 个组合。 [业务回执](evidence/serve-environment-sdk-20261130/issued-six-sdk.json)

rev632 的 SDK 业务矩阵新增文件挂接、按 ID 读取挂接记录及解除挂接三项。六版 SDK 的 126 条请求在候选引擎上实测，随后按发行引擎、接入程序和两份包的摘要核对归属。另一次原生能力探测单列。范围内 231 个方法已有 162 个观察到真实成功，方法与 SDK 版本组合从 849 增至 892。 [发行回执](evidence/serve-vector-file-filters-20261130/delivery.json)

rev632 已登记发行文件检索修复的主包和独立回退包。六版官方 SDK 经原生 TLS 完成 127 条请求，托管 file_search 命中发行记录并答出 628。跨容量、模型重启和主网关切换均能按原 ID 检索；解除挂接后读回原始 493 字节，摘要一致。登记时服务为 STOPPED，模型启动 0 次，13 份受保护状态一致。24 小时运行计划及 NVML 失能冷启动计划均已预检。 [发行回执](evidence/serve-vector-file-filters-20261130/delivery.json)

独立回退包在模型进程退出后由原 Guardian 恢复，主包在网关致命退出后切至独立回退包。两次分别经官方 SDK 完成 17 和 16 条请求。变化前后的向量库与文件 ID、分块内容、租户隔离、筛选结果以及解除挂接后的 493 字节发行记录均通过核对。两次独立 Chat 均答 42，端口与子进程已清理。首次回退包短验在索引尚未完成时用尽 10 次查询，失败记录已保留。调整轮询间隔后完成验收，查询次数上限仍为 10。下一步在停止状态登记两包。 [故障恢复回执](evidence/serve-vector-file-filters-20261130/managed.json)

主容量用 11 条官方 SDK 请求写入并检索发行记录，轻容量重新打开同一磁盘目录，用 10 条请求核对原 ID、分块内容、租户隔离、过滤条件及解除挂接后的原文件摘要。两次独立 Chat 均答 42，81 次 NVML 采样均成功。新的两份容量记录可还原已发行 v114 记录，下一步制作主包与独立回退包。 [容量记录](evidence/serve-vector-file-filters-20261130/capacity.json)

Thor 真实模型和嵌入下，六版官方 SDK 经原生 TLS 验证 rev628 发行记录的挂接、筛选、解除挂接和源文件摘要。共 127 条 HTTP 请求、1 次模型启动。Responses 托管 file_search 经复合条件选中原文件并答 628，独立 Chat 答 42。测试结束后端口释放，20 项默认状态摘要一致。下一步完成候选发行与回退核对。 [实机回执](evidence/serve-vector-file-filters-20261130/native-tls.json)

六版官方 SDK 已通过原生 TLS 挂接真实的 rev628 发行记录，验证空键、空条件和长查询值，再解除挂接并逐字节读回源文件。108 条请求和 12 个错配反例通过。原版四个合法请求返回 400。第四个连续客户端曾触发 CPU 夹具的 30 RPM 配额，独立复核通过。当前检索使用夹具嵌入，真实模型及 Responses 托管文件检索待验。 [客户端回执](evidence/serve-vector-file-filters-20261130/sdk-fixture.json)

向量库可按空字符串属性键写入与查询。空的 and 匹配全部合格文档，空的 or 返回空集。查询键和比较值沿用 64 KiB 总预算，存储仍按 16 项、键 64 个字符、字符串值 512 个字符校验。旧版在三种合法输入上均拒绝。修复后 Thor 上 10 项原生 CPU 检查通过，17 组输入在官方正式与 Beta 定义、本地声明及独立 OpenAPI 包中的 68 个判定一致。下一步用真实发行记录完成文件挂接、过滤检索、解除挂接及源文件读回。 [针对性验证](evidence/serve-vector-file-filters-20261130/cpu.json)

六版官方 SDK 在 Thor 原生 TLS 和磁盘存储上完成 78 条工作区请求。创建和更新模板、准备环境、删除模板后按原 ID 读回复制文件的信息，均通过发布合同核对。另用本机 TLS 协议夹具核对 6 个空体 202 和 6 条 SSE 订阅，逐事件核对了 18 个 SDK 解码结果。两组共拒绝 12 个篡改回执，16 个针对性回归用例通过。真实模型的工作区绑定、发行记录问答与事件订阅待短验。 [CPU 回执](evidence/serve-environment-sdk-20261130/cpu.json)

rev630 已登记主包和独立回退包。保险库和凭据名称的原始 Unicode 上限、规范化后的 256 字节上限及凭据 16 项元数据边界已通过官方 SDK 验证。两档容量均返回与已发行版本一致的聊天模板声明。模型重启及主网关切换后，原保险库、凭据和两个名称均可读回，独立 Chat 回答 42。登记时服务为 STOPPED，模型启动 0 次，13 份受保护状态通过核对。两包均声明范围内 231 个方法中的 219 个。24 小时计划和 NVML 失能冷启动方案已完成预检。 同机停用两项可选服务后，功耗模式仍为 MAXN，风扇控制正常，启动来源与下一次整机重启后的时钟复核已记入冷启动手册。 [发行回执](evidence/serve-vault-name-bounds-20261130/delivery.json)

Thor 两次托管故障均按原 ID 读回同一保险库与凭据，两个 256 字节名称的摘要一致。原 Guardian 在模型退出后恢复服务，主网关发生致命故障后切至独立回退包。每个场景执行 16 条官方 SDK 请求及一条独立 Chat，跨客户读取返回 404，第 17 项元数据返回 400。两侧 Chat 均答 42，端口与子进程已清理。下一步在服务停止状态登记主包和回退包。 [故障恢复回执](evidence/serve-vault-name-bounds-20261130/managed.json)

主容量写入 256 字节名称的保险库与凭据，轻容量按原 ID 从磁盘读回，跨客户读取返回 404。两档分别完成 6、10 个 SDK 请求，独立 Chat 均答 42，74 次 NVML 采样成功。两份 v114 容量记录均能还原已发行 v113 的完整内容，并从真实 HTTP 确认聊天模板的参考与夹具摘要。下一步制作独立主包和回退包。 [容量记录](evidence/serve-vault-name-bounds-20261130/capacity.json)

修复构建后，Thor 原生 TLS 返回的完整聊天模板声明与 rev628 一致，协议摘要匹配本次源码。官方 Node SDK 在同一次启动完成 24 个保险库、凭据与 Chat 请求，独立回答 42。另一个请求直接读取能力声明，校验使用了 25 个不同的请求 ID。三端口已释放，20 个受保护文件字节一致。原候选的错误摘要和拒收记录已保留。下一步用这份新程序验证主、轻两档交接。 [真实响应](evidence/serve-vault-name-bounds-20261130/native-tls-corrected.json)

名称候选在主、轻容量均完成业务查询，但两侧公布的模板参考摘要为 NOTFOUND，夹具摘要为空。发行核对拒绝了该程序。构建工作区缺少模板夹具，使用了配置失败后留下的头文件。CMake 现先核对两份输入、参考摘要格式和 JSONL 内容摘要。四个反例在生成头文件前失败，完整输入的两项模板摘要与 rev628 一致。下一步重建并验证新程序。 [实测与构建回归](evidence/serve-vault-name-bounds-20261130/template-identity.json)

官方 Node SDK 在 Thor 原生 TLS 完成 24 个请求。保险库创建、改名和凭据创建均接受 1,048,576 个原始 Unicode 字符，在第 1,048,577 个字符返回 400；存储名的 256/257 字节边界、显式清空名称、凭据元数据第 17 项和跨客户读取的 404 均按预期。独立 Chat 回答 42，通过轮启动一次模型；此前一次启动因验证脚本缺少模块而在首个 SDK 请求前结束。20 份受保护状态校验一致，三个私用端口已释放。下一步交接可回退发行。 [HTTP 记录](evidence/serve-vault-name-bounds-20261130/native-tls.json)

名称校验涉及的 3 个原生源文件已逐项复核，3 个公开写入入口的限制已同步至能力清单。1404 项源码摘要和 40 项变更检查通过。实机 HTTP 验收仍待执行。 [清单复核](evidence/serve-vault-name-bounds-20261130/inventory.json)

凭据创建的 OpenAPI 声明现与运行时一致，元数据最多 16 项，键和值分别最多 64、512 个 Unicode 字符。官方创建、轮换和读取合同的 24 组对照一致，针对性声明测试通过 4 项。名称修复的生产候选已在 Thor 编译，重建的前版引擎逐字节一致。已备好 24 条原生 TLS 请求，实机验收待执行。 [构建与合同验证](evidence/serve-vault-name-bounds-20261130/native-build.json)

保险库创建、重命名和凭据创建现已先检查原始名称最多 1,048,576 个 Unicode 字符，再限制去除首尾空白后的名称为 1 至 256 个 UTF-8 字节。旧实现在三个入口都接受了超过原始长度上限的名称。修复后 Thor 上 6 项原生 CPU 测试、2 项声明测试通过，55 组官方 schema 对照一致。下一步在原生 HTTP 上检查合法请求、拒绝后的原件读回及独立 Chat。 [针对性验证](evidence/serve-vault-name-bounds-20261130/cpu.json)

六版官方 SDK 均在 Thor 已发行 rev628 上调用项目发行查询，使用原工具调用 ID 回填结果并读回模型答案 628；第二个 Run 均在等待工具时取消，独立 Chat 回答 42。一次模型启动，共 184 次 TLS 请求。真实成功的方法从 150 增至 159/231，方法与 SDK 组合从 795 增至 849。 [实机回执](evidence/serve-assistant-tool-sdk-20261130/issued-six-sdk.json)

发行 rev628 已通过六版官方 SDK 的手动和定时自动化验收。每个客户端都从同一会话读回两次模型回答（628、629），并验证租户隔离和一次性调度结束。一次模型启动，共 230 条原生 TLS 请求，独立 Chat 答 42。有成功业务证据的方法从 138 增至 150/231，方法与 SDK 组合从 723 增至 795。 [实机回执](evidence/serve-agent-automation-sdk-20261130/issued-six-sdk.json)

四版 Python 和两版 Node SDK 已在本机 TLS 夹具完成 192 条自动化调度请求。客户端分别等待调用交付和模型回合完成，复核手动与定时触发、一次性任务终态、同一会话的连续回答、租户隔离与原件删除。72 个反例均被拒绝，共享读取器另通过 186 条既有资源请求与 11 项针对性测试。下一步在实际登记的原生发行包完成相同业务。 [客户端验证](evidence/serve-agent-automation-sdk-20261130/cpu.json)

rev628 已登记保险库大元数据修复的主包和回退包。官方 SDK 在原生 TLS 上用 20,986,515 字节创建请求完成往返，低配额客户收到 413。模型重启和主网关切换后，按原 ID 取回的 1024 项元数据完整摘要一致，跨客户隔离、替换与归档均已验。登记时服务为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。两个实际发行包均声明 231 个范围内方法中的 219 个。24 小时计划和独立 NVML 冷启动方案已完成预检。 [发行回执](evidence/serve-vault-create-metadata-20261130/delivery.json)

Thor 两次托管故障短验均按原 ID 取回含 1024 项元数据的保险库，Unicode 内容摘要一致。模型退出后由原 Guardian 重启，主网关致命退出后切至独立回退包。每个场景 17 条官方 SDK 请求及一条独立 Chat，跨客户读取返回 404，无效替换返回 400，随后完成合法替换与归档。Chat 答 42，两个隔离实例的端口和进程均已清理。下一步登记主包、回退包并核对操作交接。 [故障恢复回执](evidence/serve-vault-create-metadata-20261130/managed.json)

主容量在常规配额内用官方 SDK 写入 1024 项元数据。轻容量按原 ID 读回同一保险库，拒绝跨客户读取及 17 项替换，随后完成小范围替换、筛选与归档。两侧分别执行 6 与 11 条专项请求，独立 Chat 均答 42，NVML 有 72 次成功采样。两份 v113 记录逐字节还原已发行的 v112 前驱。下一步验收独立主包和回退包的故障接手。 [容量验收](evidence/serve-vault-create-metadata-20261130/capacity.json)

官方 Node SDK 已在 Thor 原生 TLS 上创建并读回 20,986,515 字节、1024 项元数据的保险库，改名和失败的替换后数据摘要一致。跨租户读取返回 404，低配额客户收到 413；归档后活动列表为空。独立 Chat 答 42，共 17 次请求、1 次模型启动，20 份受保护状态通过复核，端口已释放。下一步交接主、轻容量和托管发行包。 [业务短验](evidence/serve-vault-create-metadata-20261130/native-tls.json)

原生网关已修复两处大请求错误传递。官方 Node SDK 在 24 MiB 配额下成功往返 20 MiB，请求 28 MiB 得到 413，后端只收到两次合法请求。核心根据客户配额提前返回的 413 也能原样传给 SDK。旧版在这两处分别报连接断开和 503。六项 CPU 检查覆盖同步上传、慢发送方、提前成功回包及禁止重发。下一步在真实模型 TLS 短验中复核客户配额和保险库生命周期。 [网关验收](evidence/serve-vault-create-metadata-20261130/ingress-cpu.json)

保险库创建已按官方合同支持 1024 项元数据，键最长 256 个 Unicode 字符，值最长 1,048,576 个。Thor 的真实对象存储关闭重开后，五个字段的 20 MiB UTF-8 数据逐字节读回。替换和筛选保留 16 项限制，跨租户读取返回 404。已复现旧版两项 400，并通过 6 项 C++ 检查、3 项接口声明测试和 64 组官方合同对照。下一步用原生 TLS 验证客户端请求预算、读回和独立 Chat。 [针对性 CPU 验收](evidence/serve-vault-create-metadata-20261130/cpu.json)

已发行 rev626 的保险库、凭据和 Agent 会话 15 个方法通过六版官方 SDK 实测。每个客户端都轮换独立凭据，核对公开投影、会话绑定、Unicode 筛选、租户隔离及归档。一次模型启动，187 条原生 TLS 请求逐条通过官方响应 schema，独立 Chat 答 42，20 项原状态摘要一致。实际成功方法从 125 增至 138/231，方法与 SDK 组合从 635 增至 723。 [实机回执](evidence/serve-agent-resources-sdk-20261130/issued-six-sdk.json)

四版 Python 和两版 Node SDK 已在 CPU 上完成保险库、一次性凭据轮换和绑定会话的 186 条 TLS 回放。每个 SDK 都验证深层 Unicode 筛选、跨客户访问、原对象读回和删除，42 个反例全部识别。原 Agent 注册流程复跑 96 条请求。下一步在已登记的原生服务包上验证同一流程。 [客户端回放](evidence/serve-agent-resources-sdk-20261130/cpu.json)

rev626 已登记原生元数据筛选修复的主包和回退包。四种对象的 ID 和原 SDK 筛选在模型重启、主网关故障切换后均能读回，跨客户隔离及删除均已验。登记时服务为 STOPPED，模型启动 0 次，13 份客户与恢复状态、容量和预算通过复核。24 小时计划与 NVML 冷启动方案已完成预检。接口清单复核了 11 个改动源文件，输入合同同步 4 个来源摘要，40 项清单反例及合同生成一致性检查通过。 [发行回执](evidence/serve-metadata-filters-20261130/delivery.json)

原生服务完成两次独立的托管故障验收。回退包的模型被终止后由同一 Guardian 重启；主网关故障后，系统自动切到已验回退包。官方 SDK 两次都用故障前相同的 URL 找回同一组会话、保险库、凭据和已存 Chat，跨客户访问受限，删除后四类活动列表为空。每个场景 28 条 SDK 请求和一次独立 Chat，两个模型世代。首次验收脚本创建无环境会话时漏传初始输入，服务按合同返回 400；原记录保留。下一步登记两个发行包与操作手册。 [托管恢复回执](evidence/serve-metadata-filters-20261130/managed.json)

元数据筛选候选通过 Thor 的主、轻容量交接。主配置用官方 SDK 创建四类记录并执行 21 个请求，轻配置用原 ID 继续执行 24 个请求，复核全部匹配、跨客户隔离和清理。常规 Chat 两次均答 42，79 次 NVML 采样成功。两份新容量记录可逐字节还原 rev624 的原记录。下一步验证独立主包和回退包的托管恢复。 [容量验收](evidence/serve-metadata-filters-20261130/capacity.json)

官方 Node SDK 7.47.0 在 Thor 原生 TLS 上写入会话、保险库、凭据和已存 Chat 四类真实记录。16 对全长 Unicode 元数据和换行逐字读回，只改一个字符就查不到原记录；跨客户同样读不到，清理后四类活动列表均为空。独立 Chat 答 42。候选共启动一次模型，29 次请求，耗时 39.703 秒，端口和 20 份受保护状态已核对。当前默认仍为 rev624。 [SDK 实机回执](evidence/serve-metadata-filters-20261130/native-tls.json)

会话、保险库、凭据和已存 Chat 的列表现在能接收 SDK 发出的 16 对多语言元数据及转义换行。旧版两项合法筛选返回 400；实测约 110 KB 的完整请求在旧原生和可选 nginx 入口分别返回 400 和 500。候选的两个入口对四类请求均逐字节转发成功，11 项针对性 CPU 检查通过。下一步在真实模型上用官方 SDK 写入记录并按原值读回。 [CPU 与接入回执](evidence/serve-metadata-filters-20261130/cpu.json)

rev624 主网关故障切换到独立回退包后，旧浏览器通过签发时的预览地址读回同一 PNG，还用故障前预留的上传地址完成第二幅图像的上传。文件接口读回全部 123 字节，撤销原会话后两条预览均返回 401，跨客户文件读取返回 404。实机共 2 次模型启动、16 次附件业务请求，另一次普通 Chat 答 42，端口和 20 份受保护状态均已核对。 [验收回执](evidence/serve-client-ticket-continuity-20261130/issued-attachment-descriptors.json)

已发行 rev624 通过六版官方 SDK 的 Agent 注册、读取、更新、分页和删除验证。每版都读回原始工具和更新后的配置，跨租户读写、删除和已删除记录访问均返回 404。一次模型启动，97 次原生 TLS 请求，独立 Chat 答 42，端口已释放，20 份受保护状态的摘要一致。逐方法业务表有真实成功回包的覆盖数从 120 增至 125/231，方法与版本组合从 605 增至 635。 [实机回执](evidence/serve-agents-sdk-20261130/issued-six-sdk.json)

Agent 注册的六版官方 SDK 已完成 96 条本机 TLS 回放。三版直接使用命名资源，三版通过 SDK 的通用 HTTP 方法发送 Agents Beta 选择头。两种入口均验证双租户隔离、游标翻页、配置更新读回和删除，48 个反例全部被识别。Python 资源的 compaction.async 使用公开字段别名比较。下一步在已登记发行包上执行同一组请求及独立 Chat，再计入逐方法业务表。 [回放回执](evidence/serve-agents-sdk-20261130/cpu.json)

rev624 已登记两个独立的 ChatKit 服务包。模型故障恢复和主网关切换后，旧浏览器仍可执行签发时固定的工作流；密钥轮换和会话取消后的请求均返回 401。默认服务登记时处于 STOPPED，模型启动 0 次，13 份受保护状态和容量预算通过复核。24 小时长稳计划和 NVML 冷启动方案均已做预检。 冷启动手册已纠正旧的恢复步骤，现场相机及 jtop 都已停用，维护收尾按各单元入场状态处理。 [发行回执](evidence/serve-client-ticket-continuity-20261130/delivery.json)

Guardian 已在两个独立发行包上完成真实故障接管。回退包中的模型被终止后由原 Guardian 恢复；主网关故障时选择了已验回退包。两个场景都用故障前签发的同一浏览器凭据读回已删除动作源的工作流，密钥轮换和取消后的凭据均返回 401，独立 Chat 返回 42。共启动四次模型，两个租约内各有 15 次 ChatKit 请求。下一步通过已停止的默认服务登记发行与回退。 [故障接管回执](evidence/serve-client-ticket-continuity-20261130/managed.json)

原生 TLS 主、轻两档容量各启动一次真实模型，官方 Node 客户端完成 15 次 ChatKit 请求。主配置保存了 4 MiB 工作流，轻配置使用原浏览器凭据从已删除动作源的工作流读回 issued 622；同伴密钥轮换和会话取消均使旧凭据返回 401。两档常规 Chat 均回答 42。两份新记录可逐字节还原 rev622 容量记录。验收租户临时选用 8 MiB 请求上限，发行包仍为 1 MiB。原生网关构建回执现覆盖其票据源文件及传递头文件，旧发行包的离线重打包也经过验证。下一步验证 Guardian 故障接管与成对发行。 [容量与恢复记录](evidence/serve-client-ticket-continuity-20261130/capacity.json)

Thor 上已用同一份浏览器凭据跨越两次真实模型和原生 TLS 网关启动。首代保存 4 MiB 工作流并删除动作源文件。第二代轮换内部转发令牌、将预填充从 2048 改为 1024 后，旧凭据仍返回签发时的动作值 `issued 622`。已移除的签发 API Key 和随后取消的会话均返回 401，另一租户用新 Key 得到回答 42。Node SDK 7.47.0 完成 15 个业务请求，耗时 74.978 秒，两个模型正常退出。当前默认仍为 rev622，下一步验证受管主、轻恢复包。 [设备回执](evidence/serve-client-ticket-continuity-20261130/native-tls.json)

受管原生入口已实现跨模型代次的 ChatKit 签名。部署首次签发时创建私有密钥，网关和模型分别核对票据用途、租户、过期时间及当前签发 API Key。源模型的内部转发令牌仍按代次轮换。会话取消后重新兑换返回 401。原生 TLS 已在四个网关进程中核对 8 个 HTTP 请求，后台使用 CPU 测试端，另外 8 个同时签发的进程采用了同一把密钥。旧版凭据的恢复仍取决于原代次。下一步用原始浏览器凭据验证真实模型换代，并验证两个恢复包。 [CPU 与 TLS 回执](evidence/serve-client-ticket-continuity-20261130/cpu.json)

已将工作流快照分支与 rev622 主线对齐，补登四个已验源码文件的摘要。官方 Node 客户端曾在原生 TLS 上分别取回已签发版本和重新部署版本的动作结果。 [设备回执](evidence/serve-chatkit-workflow-snapshot-20261130/native-tls.json)

原生 TLS 上，Node SDK 7.47.0 签发了包含 4,194,820 字节工作流定义的会话。重新部署并删除原动作文件后，旧凭据仍执行原动作，新凭据执行新版本；跨租户查询返回 404，取消后的凭据返回 401。浏览器回答 5，独立 Chat 回答 42。共一次模型启动、16 次业务请求和两次声明读取，耗时 45.4 秒，三个私有端口释放。设备默认版本为 rev622，本次验证的是独立候选。下一步验证不同配置间的存量凭据交接并准备可回退发行。 首次短验在两次声明读取后因服务单元找不到 Node 而退出，业务请求为零。修复驱动后才取得上述业务回执。 第二次已通过前 15 个业务请求，SDK 上传模块的一次进程内探测误占了请求预算。改正计数并做离线边界验证后，在同一实例上重验了完整业务链。 [业务回执](evidence/serve-chatkit-workflow-snapshot-20261130/native-tls.json)

关闭对象存储并在原目录重新打开后，大工作流的会话凭据仍可兑换，原始指令逐字节一致。另用旧版单段读取方式复核了降级边界：它会对新格式的存量会话返回 `invalid_encrypted_content`。需要把这类会话交给同样支持分段的回退包；若回到更旧的程序，客户端可在旧凭据到期或取消后重新签发受支持的工作流。下一步在真实 TLS 客户端上验证已部署动作。 [重开回执](evidence/serve-chatkit-workflow-snapshot-20261130/restart.json)

ChatKit 现在可以签发包含 1,048,576 个四字节 Unicode 字符的工作流。旧程序注册成功后，签发会话返回 HTTP 400。修复复用了环境模板和自动化任务的分段加密；重新部署 Agent 后，已签发会话逐字节读回原定义。原单段密文可双向读取，跨租户、跨会话和交换分段均被拒绝。Thor 上 7 项针对性 CPU 检查通过。下一步用真实客户端经原生 TLS 验证工作流动作、取消及独立 Chat。 [CPU 回执](evidence/serve-chatkit-workflow-snapshot-20261130/cpu.json)

透明 QuickTime 视频合成已随 rev622 登记，主包和独立回退包均可用。模型替换和网关故障接管均读回同一回答，删除源视频后的四象限颜色续问一致。登记保持 STOPPED，模型启动 0 次，13 份受保护状态与容量预算通过复核。用户 24 小时计划和 NVML 冷启动计划已通过预检。 [发行回执](evidence/serve-video-graphics-modes-20261129/delivery.json)

托管模型被终止后同一监护进程拉起了新模型；主网关收到致命信号后，服务切换到独立回退包。两个场景都从已删除原片的同一视频回答续问，读回切换前的回答，四个颜色均正确，独立 Chat 均答 42。两次故障合计 4 次模型启动、24 条视频 API 请求，端口和自有进程全部清理。默认仍为 rev620，下一步登记候选并核对主线。 [托管故障回执](evidence/serve-video-graphics-modes-20261129/managed.json)

发行登记在隔离 Python 中导入 GPU 租约模块时，未找到同目录的 NVML 查询助手，首次尝试在修改默认服务前退出。现已分别复现并修复包导入与直接脚本入口，两个入口均使用随包助手。Thor 上 41 项租约测试和 16 项服务检查通过；按主包、回退包各自的外层及引擎源目录复核了四种布局的共享锁路径和命令行入口。修复当前在工作分支，待合入并随包交付。

rev620 的 ChatKit 已用四版 Python 和两版 Node 官方 SDK 完成工具回填。六个会话各自读出真实版本号 620，管理端通过 SDK 的下一页取回同一条流式回答；重复回填返回 409，撤销凭据后返回 401，跨客户与删除后访问均返回 404。独立 Chat 答 42。一次模型启动，86 条请求，耗时 57.676 秒，20 份受保护状态摘要一致。业务矩阵取得成功回包的方法为 120/231，覆盖 605 个方法与版本组合。 [实机回执](evidence/serve-chatkit-sdk-20261129/issued-six-sdk.json)

ChatKit 六个官方 SDK 版本已用历史响应形状通过本机 TLS 回放。60 次管理请求覆盖会话签发、分页读回工具与回答、撤销、删除和跨客户拒绝；36 个反例均被识别。浏览器事件在本轮由夹具生成。下一步在发行包上实跑同一工具回填链，再更新业务兼容矩阵。 [回放回执](evidence/serve-chatkit-sdk-20261129/cpu.json)

已发行 rev620 通过六版官方 SDK 的 Webhook 签名业务。120 条 Webhook 请求含 24 次跨客户或删除后 404；18 次原生 HTTPS 投递的签名、轮换宽限、撤销和订阅端状态均已核对。独立 Chat 答 42。模型启动一次，用时 52.384 秒；退出后端口释放，20 份受保护状态摘要一致。逐方法矩阵有 114/231 项和 569 个方法与版本组合取得成功回包。 [实机回执](evidence/serve-webhooks-20261124/issued-six-sdk.json)

六版官方 SDK 已在 Thor 的 CPU 测试服务上通过 Webhook 的八项方法。120 条原生 TLS 回包逐项通过官方 schema；18 次签名投递覆盖密钥轮换宽限期、旧密钥失效、篡改正文和订阅端 429。公开回执仅保存一次性签名密钥的摘要。Python 2.8.1 的通用客户端示例已按实测修正，下一步等待正在进行的发行维护结束，再做已登记包的业务短验。 [定向验收回执](evidence/serve-webhooks-20261124/six-sdk-cpu.json)

公开主机上的 Batch 用例在前一个对象工作进程尚待回收时立即打开新存储，首个读取收到 503，后续夹具连续失败。测试现在在开启存储和派生子进程前等待确认回收，上限 2 秒。Thor 上复核了原 18 项失败和 1 项强制延迟回收的反例；删除等待后可复现同一 503。rev620 的发行内容未变化。 [CPU 回执](evidence/serve-resource-observer-replies-20261129/batch-worker-reap.json)

主、轻配置经原生 TLS 各执行 6 次视频请求。删除原文件后，两档从同一父回答重建四象限颜色，轻配置完整读回主配置的新回答。跨客户和已删除原件各返回 404，两个独立 Chat 均答 42。已登记两份恢复记录，每份均能还原 rev620 的原记录。首次单问左下角错答黄色已单列。13 项针对性 CPU 校验通过；下一步覆盖网关和模型故障切换、回退与发行。 [主轻配置回执](evidence/serve-video-graphics-modes-20261129/capacity.json)

真实模型经原生 TLS 区分了两个视频：上传原片删除后仍从旧回答读回左下红色，内联输入对应左下蓝色，SSE 均正常结束，独立 Chat 答 42。旧验收脚本在业务完成后把字符串快照当成视频，原命令保留失败；独立核对同一次启动的两个视频、8 帧 PNG、时间和一份字符串快照均通过，替换帧哈希的反例失败。一次启动 55.18 秒，四份默认文件未变。下一步验证主轻配置迁移、恢复和可回退发行。 [业务回执](evidence/serve-video-graphics-modes-20261129/native-tls.json)

发行前核对发现新增的透明合成头文件缺少协议来源登记。正式 CMake 入口现将它计入身份摘要，1109 项文件逐一复核通过，改变该头文件会得到不同摘要。下一步使用新身份构建并执行真实 TLS 视频短验。 [来源回执](evidence/serve-video-graphics-modes-20261129/source-identity.json)

带透明通道的 QuickTime 原始 ARGB 视频已接入四种 alpha 绘制模式。两套 CPU 解码器分别读回四帧的五档透明度和完整原始颜色。单轨、叠轨和两倍放大共 12 个容器，48 帧逐像素、时间戳及持续时间符合原始数据计算；原 RGB 的 66 帧保持一致。11 项原生检查通过，包括删除原片并禁用解码器后的快照回放和预算限制。候选尚待真实 TLS 问答、恢复与可回退发行。 [CPU 回执](evidence/serve-video-graphics-modes-20261129/alpha-cpu.json)

同一段 H.264 标记为 50% 混合时，原单轨路径返回了与复制完全相同的四帧，双轨路径则返回 400。候选已按每个颜色通道的 16 位权重合成，并支持 RGB24 画布上的抖动复制、离屏复制和透明色键。隔离 CPU 解码了 11 个容器，66 帧的完整 RGB、时间和时长均与独立解码两轨的预期一致。10 项原生检查通过，涵盖旧快照、v10 离线回放和资源计量。下一步验证源透明度、真实 TLS 问答与恢复后回放；当前发行仍使用原实现。 [CPU 回执](evidence/serve-video-graphics-modes-20261129/cpu.json)

发行登记在隔离 Python 中导入 GPU 租约模块时，未找到同目录的 NVML 查询助手，首次尝试在修改默认服务前退出。现已分别复现并修复包导入与直接脚本入口，两个入口均使用随包助手。Thor 上 41 项租约测试和 16 项服务检查通过；按主包、回退包各自的外层及引擎源目录复核了四种布局的共享锁路径和命令行入口。修复当前在工作分支，待合入并随包交付。

公开主机检查发现，Batch 的短 TTL 用例在客户端计算一秒后的到期时间，跨进程写入恰逢换秒时会提前返回 404。用例现由对象工作进程设置一秒 TTL，按写入回执的到期时间验证结果保留、复制后回收和用量。Thor 上该用例连续三次通过。下一步复核修正提交的两项远端检查。 [原始失败记录](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/46260635026/job/141339256316)

已发行 rev618 的 Evals 通过六版官方 SDK 的原生 TLS 验收。每版完成 12 项方法，逐页取回项目范围正反例的 1 分和 0 分；三版使用历史取消路径，另三版使用当前路径。120 份 Evals 回包均符合对应官方 schema，含 24 次预期的跨客户或删除后 404。独立 Chat 答 42。一次模型启动用时 52.703 秒，51 次 NVML 采样成功，端口已释放，20 个默认状态文件摘要一致。业务矩阵有 106/231 个方法、521 个方法与版本组合获得成功回包。下一步继续其余应用方法和恢复组合。 [实机回执](evidence/serve-evals-20261125/issued-six-sdk.json)

Evals 的 12 项方法已在 Thor 原生 TLS 与 CPU 对象服务上用四版 Python、两版 Node SDK 核实。120 个回包均通过冻结的官方方法 schema；每版都能用 SDK 翻页、取回 1 分与 0 分的记录、取消运行并验证跨客户和删除后 404。三版实际使用旧取消路径，矩阵会逐次标明。四版 Python 对四个历史回包均能按原父对象路径解析，私有严格模式对可空字段的原失败仍可复现。下一步在已登记发行包上执行业务短验。 [CPU 验收回执](evidence/serve-evals-20261125/six-sdk-cpu.json)

已发行 rev618 的 Skills 接口通过四版 Python、两版 Node SDK 的真实 TLS 验收。11 项方法、66 个版本组合，共 96 条 Skills 请求和 1 条独立 Chat。两个版本内容与上传的 ZIP 逐字节一致，跨客户及删除后的读取合计返回 18 次 404；Chat 答 42。一次模型启动，54 次 NVML 采样正常，退出后端口释放，20 个默认状态文件摘要一致。业务矩阵现有 94/231 个方法、449 个方法与版本组合有成功回包。下一步继续剩余业务方法和恢复组合。 [实机回执](evidence/serve-skills-20261124/issued-six-sdk.json)

Skills 的 11 项方法在 Thor 原生 TLS 与 CPU 测试服务上通过四版 Python 和两版 Node SDK 验证。96 条带请求 ID 的回包包含 78 次成功和 18 次跨客户或删除后读取的 404。验收涵盖版本翻页、默认版本切换、ZIP 原文及 JSON 编码下载。Python 2.8.1 使用通用 SDK 方法，2.33.0 上传单个 ZIP 需要传单元素列表。下一步在已发行服务上短验，再更新真实业务矩阵。 [CPU 回执](evidence/serve-skills-20261124/six-sdk-cpu.json)

rev620 已登记监控回包隔离修复及回退包。主包在采集器超限后保留原模型、控制器和网关，真实 Chat 连续回答 42、37；回退包独立回答 42。登记期间模型启动 0 次，13 份保护记录和容量策略通过核对。 [发行回执](evidence/serve-resource-observer-replies-20261129/delivery.json)

两个采集器候选包通过真实 HTTP Chat。主包在首次回答后收到已退出测试采集器写入的 65,537 字节回包，标记协议错误；同一模型、控制器和网关继续回答 37。回退包通过原生入口独立启动并回答 42。两次启动、三条 Chat 均在严格租约中完成，20 份默认状态和发行绑定保持一致。下一步登记带回退的发行。 [实机回执](evidence/serve-resource-observer-replies-20261129/business.json)

采集进程正常退出后，管道中超长回包曾被截成有效前缀，NVML 会误报设备空闲，内存采集会误收样本。现将超长回包判为失败，仍保留显式设备丢失。39 项针对性 CPU 检查通过；原生 Guardian 下同一 CPU 后端在降级前和降级中均完成 HTTP Chat。此修复待封包与实机短验。[对照与受影响范围](evidence/serve-resource-observer-replies-20261129/cpu.json)

A12 客户端矩阵和 Q03 交接表已从同一份原始记录复核。现有 930 次 SDK 调用，其中 929 次可归到具体方法；231 个方法中有 83 个、383 个方法与版本组合有成功回包。新增的 32 次来自工作区创建、文件分页、会话删除和一次 Chat，含 5 次错序游标 400 和 5 次跨客户 404。下一步继续其余方法和客户端的实际业务验收。 [逐方法矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

SDK 离线回执核查在无 GstWebRTC 的 CI 主机上导入失败。媒体测试的准备函数现按需加载 WebRTC；仅用 Python 标准库即可从已发行回包重建七组语音业务记录。24 项针对性用例通过，覆盖两个版本的严格回包类型与恢复归属。等待远端 CI 重验。

两项主机 CI 在获取 Ubuntu 软件包索引时超时。CI 现先从 Ubuntu 的 Azure 镜像获取依赖，索引或下载失败时切换至通用镜像，再用已下载的软件包安装。三个 Noble 软件源的签名均已核对，五项本地检查覆盖了回退和安装失败。下一步核对 GitHub 托管执行结果。

语音授权读取、授权删除和声音删除的实机结果已补入逐方法 SDK 矩阵。三版 SDK 的 19 次 TLS 请求和两次故障恢复前后的 28 次 SDK 请求均可按请求 ID 追溯。矩阵共 898 次请求，80 个方法有成功回包，覆盖 378 个方法与版本组合。下一步接入有发行回执的环境分页和向量库期限记录。 [业务矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

rev618 已登记向量库期限修复。模型退出与主网关故障切换后，客户端均读回原有向量库和绝对到期时间，可修改或清除策略。两项独立 Chat 各答 42。登记时模型启动 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-vector-store-expiration-20261129/delivery.json)

模型异常退出和主网关故障切换后，官方 SDK 均读回原有两个向量库及原始到期时间；策略修改、清除、越权拒绝和删除均已复核。两次故障各覆盖 18 次 SDK 请求，独立 Chat 均答 42。下一步登记发行。 [托管回执](evidence/serve-vector-store-expiration-20261129/managed.json)

已登记主、轻两档实测的向量库过期策略记录，逐字节还原各自的分页前驱记录。下一步封包验证托管进程切换后的到期时间及清除行为。 [登记回执](evidence/serve-vector-store-expiration-20261129/capacity.json)

主档和轻档各启动一次模型，各用 11 次请求验证已配置的到期时间、清除后的列表与详情、跨客户拒绝及删除。两档使用不同的真实向量库，独立 Chat 均答 42。下一步核对主包和回退包。 [容量回执](evidence/serve-vector-store-expiration-20261129/capacity-business.json)

两代原生处理器分别由官方 Python 3.55.1 驱动。第一代写入的两个向量库在进程组强制退出后按原 ID 读回，第二个库的绝对到期时间相同；修改、清除、越权和删除也通过。共 18 次 CPU HTTP 请求及 5 项针对性测试，模型启动 0 次。下一步核对封包进程切换的同一组合同。 [CPU 恢复回执](evidence/serve-vector-store-expiration-20261129/handoff-cpu.json)

向量库过期策略修复已通过实机原生 TLS 验证。第一次模型启动留下两个向量库和三条成功响应后，验收进程因找不到 Node 退出。固定 Node 后用原始存储记录继续剩余 15 次请求。三版 SDK 使用同一对向量库，完成设置、清除、翻读列表和删除。创建时显式传 null 返回 400，另一客户读取返回 404，独立 Chat 回答 42。18 条响应均已按对应接口的官方声明复核。 [实机回执](evidence/serve-vector-store-expiration-20261129/device.json)

向量库设置过期策略并提交后，终止了原生处理器和对象存储工作进程。新进程按原 ID 读回相同到期时间，清除策略后列表和详情均省略 expires_after。共 11 次原生请求，另有 8 项针对性测试通过。该流程已接入主、轻配置的验收入口。 [CPU 交接回执](evidence/serve-vector-store-expiration-20261129/profile-cpu.json)

向量库候选已接入环境文件分页的源码基线。两项修复都在本分支，接下来按同一原生接口做业务短验。

四版 Python 与两版 Node SDK 轮流读取相同两份原生向量库记录。每个客户端都观察到上一客户端清除的策略，能设置并列出新的期限，显式空策略创建均返回字段级 400。36 次 CPU TLS 请求全部通过对应官方响应合同，末尾清理后列表为空。下一步在已登记的分页发行基线上短验。 [六客户端回执](evidence/serve-vector-store-expiration-20261129/six-clients.json)

48 条已发行向量库实机回执中，32 条把未配置的 expires_after 返回为 null。候选现在省略该字段，保留 expires_at 为 null。创建时显式传 null 返回 400，更新时仍可用 null 清除策略。两个官方 SDK 在同一原生对象库上完成 3 次前驱请求和 15 次候选请求，候选响应全部通过对应 OpenAPI 方法校验；3 项原生回归通过。下一步在分页候选交付后合并源码基线，验证真实入口并发行。 [CPU 与 SDK 回执](evidence/serve-vector-store-expiration-20261129/cpu.json)

rev616 已登记环境文件分页修复。模型退出、主网关故障切换后，客户端都用原会话和原游标读到了第二个文件。更改排序返回 400，跨客户读取返回 404，独立 Chat 均回答 42。登记时模型启动 0 次，13 份受保护状态摘要一致。此次 CI 同步采用已在两个托管任务通过的 Ubuntu 签名镜像回退。 [发行回执](evidence/serve-environment-file-pages-20261129/delivery.json)

模型异常退出和主网关故障切换后，官方 SDK 均按原会话及原游标取得第二个文件，拒绝错序和跨客户读取，随后删除原会话。每种故障各启动两代模型，独立 Chat 均答 42。下一步登记发行。 [托管回执](evidence/serve-environment-file-pages-20261129/managed.json)

主、轻配置的分页能力已登记，两份 v108 记录都能逐字节还原其 v107 前驱。来源清单及 40 项变更反例通过。下一步验证主包与独立回退包的进程切换。 [登记回执](evidence/serve-environment-file-pages-20261129/capacity.json)

主、轻配置各通过七次工作区请求。两档分别用原游标读到第二个文件，拒绝排序变化和其他客户读取，删除了各自的会话。各启动一次模型，独立 Chat 均答 42。下一步登记容量证据，并验证封包恢复。 [容量回执](evidence/serve-environment-file-pages-20261129/capacity-business.json)

候选版已通过原生 TLS 实机短验。三版 SDK 在同一工作区完成翻页、空目录、游标错用和客户隔离检查，模型根据所读的两项文件大小回答 42。18 次请求使用同一 GPU 租约，模型正常退出，端口已释放。下一步验证容量档位与托管恢复。 [实机回执](evidence/serve-environment-file-pages-20261129/device.json)

两次 CPU 验证均在首页返回后终止本任务的原生读进程及其工作子进程。新进程重开同一份存储后，官方 Python SDK 以原会话和游标取回末页、拒绝越权、删除原会话。一次使用同版客户端，另一次从 3.42.1 切换至 3.55.1。共 14 次 HTTP 请求，新增 6 项针对性测试通过。实际模型与网关切换留待封包后验证。 [恢复回执](evidence/serve-environment-file-pages-20261129/recovery-cpu.json)

同一个工作区在第一个原生 CPU 进程创建并返回首页，第二个进程重开存储后用原游标读到末页。改变排序返回 400，跨客户读取返回 404，会话删除成功。主、轻配置的验收驱动已接入这七次请求，7 项针对性 CPU 测试通过。下一步在 rev614 登记后验证原生 TLS 和两种实际容量。 [原生 CPU 回执](evidence/serve-environment-file-pages-20261129/profile-cpu.json)

新增面向已捕获 SDK 响应的 OpenAPI 校验工具。140 条历史实机请求中，95 个成功响应通过对应方法的验证；9 个错误有专用响应声明，另外 36 个通过通用错误结构验证。环境文件分页的 16 条 CPU 记录单列，已将同一校验接入后续实机验收。 [重放记录](evidence/serve-environment-file-pages-20261129/response-audit.json)

环境文件列表的空页、首页和末页现在按官方合同返回 `object: "page"`。旧处理器和旧声明均复现了类型错误。两版 Python SDK 与一版 Node SDK 通过 CPU TLS 夹具向原生处理器发送 16 个请求，覆盖翻页、无效游标和跨客户拒绝。下一步核验真实网关与模型。 [CPU 对照](evidence/serve-environment-file-pages-20261129/cpu.json)

rev614 已登记语音删除修复的主包和独立回退包。两个托管故障场景均在恢复后读回原授权，已撤销对象仍返回 404，另一组删除结果符合官方类型。独立 Chat 均答 42。登记期间模型启动 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-voice-deletion-contract-20261129/delivery.json)

模型退出重建与主网关故障转入回退包的实机验收均通过。每项在故障后读回同一份授权，并确认故障前撤销的对象仍返回 404；新一代可以删除另一组对象，独立 Chat 回答 42。下一步登记发行。 [恢复回执](evidence/serve-voice-deletion-contract-20261129/managed.json)

已登记主档和轻档的语音删除验收。两份 v107 容量记录均能按摘要还原各自的 rev612 原记录，40 项来源清单反例通过。下一步封装并核对主包与回退包。 [容量登记](evidence/serve-voice-deletion-contract-20261129/capacity.json)

主档、轻档用各自的记录验证了 12 次语音访问。两档各启动一次，严格租约内的独立 Chat 均回答 42。原包摘要一致，下一步将这两份回执登记为可回退包的容量证据。 [回执](evidence/serve-voice-deletion-contract-20261129/capacity-business.json)

首次容量验收的存储标记继承了共享 umask。原生 CPU 冷读在 0664 时返回 503，在 0600 时读回同一授权对象。现在按私有权限创建标记和记录，并在断言前保留 HTTP 结果。首次失败回执保留，下一步重跑受影响的两档。 [原生对照](evidence/serve-voice-deletion-contract-20261129/capacity-fixture-mode.json)

语音删除的主档、轻档发行验收已准备。每档使用独立的原生测试记录，核对所有者读回、两种删除类型和跨客户或重复访问；3 项 CPU 用例通过，其中 10 个反例逐项拒绝。两档实机与发行登记待完成。 [验收输入](evidence/serve-voice-deletion-contract-20261129/capacity-cpu.json)

三组私有测试记录经原生 TLS 删除成功。官方 Python 3.42.1、3.55.1 和 Node 7.47.0 各自读回授权，并验证两种删除返回值；跨客户或删除后重访共 9 次返回 404，独立 Chat 回答 42。严格 GPU 租约下 1 次启动、19 次请求，35.798 秒后释放端口，已登记包及受保护文件摘要一致。候选仍待发行。 [实机回执](evidence/serve-voice-deletion-contract-20261129/device.json)

自定义语音删除现返回 `audio.voice.deleted`，删除授权仍返回 `audio.voice_consent`。旧代码在持久注册表和请求处理入口的两项断言失败，修复后 24 项原生测试全过。Python 两版 SDK 的严格类型验证、47 项协议与恢复用例通过。新恢复回执校验修正后的类型，历史回执按生成时的合同复核。候选 TLS 业务短验与可回退发行待完成。 [CPU 对照](evidence/serve-voice-deletion-contract-20261129/cpu.json)

rev612 已登记向量索引诊断修复的主包和独立回退包。模型重建与网关切换后，两个场景均读回原索引，同一份项目文档形成新的索引任务。每个分块的结束原因和释放状态符合实测，独立 Chat 均答 42。发布启动模型 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-vector-ingestion-diagnostics-20261128/delivery.json)

已将登记版本 rev610 的 121 次真实请求纳入业务矩阵。当前 77 个方法有成功记录，覆盖 369 个方法与 SDK 组合。历史记录和此前未归属的请求均已逐项保留。 [实机回执](evidence/serve-assistants-crud-sdk-20261129-device/device.json)

已在登记的 rev610 主包上，经原生 TLS 用六版正式 SDK 复验 Assistants、Threads 和 Messages。120 次请求中 84 次成功、36 次按预期拒绝。独立 Chat 从已回读的线程消息回答 610，模型正常退出，三个端口已释放。 [实机回执](evidence/serve-assistants-crud-sdk-20261129-device/device.json)

按冻结的接口目录重放六版 SDK 的 120 条真实 CPU HTTP 记录，每条均能唯一归属，共覆盖 14 个方法和 84 个方法与客户端组合。已加入重复查询参数、来源摘要及 SDK 身份反例。发行矩阵仍以已登记包的实机请求为准，下一步复验线程回读与独立 Chat。 [回执](evidence/serve-assistants-crud-sdk-20261128/matrix-preview.json)

四版 Python 和两版 Node 正式客户端通过本机原生 TLS、C++ 处理器和磁盘对象存储，完成 Assistants、Threads 和 Messages 的 14 个方法。120 次请求中 84 次成功、36 次按预期返回 404，覆盖跨客户隔离及删除后回读。内容来自 rev608 发行记录，12 种证据篡改均被拒绝。下一步在已登记发行包复验后计入实机兼容矩阵。 [CPU 回执](evidence/serve-assistants-crud-sdk-20261128/cpu.json)

模型重建与网关切换后均读回故障前的索引及来源文件，新的索引任务在第二代模型完成。两代的原生结束日志与持久分块逐项相符，跨客户访问返回 404，独立 Chat 回答 42。下一步发布已验回退包。 [托管恢复回执](evidence/serve-vector-ingestion-diagnostics-20261128/managed.json)

两份新容量记录可按摘要还原 rev610 原记录，索引诊断与主轻两档实测结束日志逐一对应。核对 CMake 改动仅新增一项测试文件后，更新来源摘要，40 项反例检查通过。下一步封包及验证托管恢复。 [登记回执](evidence/serve-vector-ingestion-diagnostics-20261128/capacity.json)

主、轻两档各用一次真实模型启动，完成项目文档索引。持久化向量的分块数与成功释放槽位的结束事件逐项吻合，跨客户读取返回 404，独立 Chat 均回答 42。下一步登记容量与回退包。 [回执](evidence/serve-vector-ingestion-diagnostics-20261128/capacity-business.json)

原生 TLS 与磁盘对象存储完成文件上传、入库、来源回读、跨客户拒绝和删除。CPU 夹具保存了 10 个分块。校验器从真实前序日志检出 15 个误报，并拒绝 9 种损坏证据。下一步在主、轻两档使用原生模型复验。 [回执](evidence/serve-vector-ingestion-diagnostics-20261128/capacity-cpu.json)

两份真实发行记录建索引后，磁盘索引中 23 个分块与两个作业的成功结束日志逐项相符。正式 Python SDK 下载原记录后，独立 Chat 回答 610。单次候选模型退出后端口已释放，下一步完成发行登记。 [实机证据](evidence/serve-vector-ingestion-diagnostics-20261128/device.json)

实测了两条直接到达原生嵌入准入层的路径。显式取消保留 409 和 explicit_cancel，共享设备标记故障时返回 503 和 gpu_unhealthy。旧版在这两条路径的日志原因均错误，候选的结果、原因及未分配槽位均正确。两个回归用例已接入原生测试目标，候选引擎字节摘要保持一致。下一步核对真实索引分块日志。 [回执](evidence/serve-vector-ingestion-diagnostics-20261128/admission.json)

向量库文件成功建索引时，15 次分块嵌入的结束日志都误报 handler_error。执行入口现按真实返回值、取消原因或异常记录结果。CPU 从实际入口验证了四种结果及原有返回值和控制状态，候选待实机复验。 [原始对照与 CPU 回执](evidence/serve-vector-ingestion-diagnostics-20261128/cpu.json)

rev610 已登记主包及独立回退包。相邻上一页与向量库名称清空合同均在真实原生 HTTPS 上通过，六版 SDK 的 72 次分页和 24 次名称请求符合预期。模型重建及网关切换后，原库 ID、来源摘要、空名称与前页仍可读取；两个场景中另一个客户端的查询均返回 404。发行期间启动模型零次，13 份受保护状态摘要一致。客户端矩阵收录本次 132 次候选业务请求及 48 次恢复 SDK 请求。 [发行回执](evidence/serve-previous-page-20261128/delivery.json)

模型退出重建及主网关切换后，五份项目记录的库标识、来源摘要、空名称和相邻页均完整。另一客户端在两种场景恢复前后的查询均返回 404，删除完成后列表为空，独立 Chat 均回答 42。 [托管恢复记录](evidence/serve-previous-page-20261128/managed.json)

向量库候选的主包与轻量容量记录已登记。两份 v105 记录均可按字节摘要还原 rev608 对应的容量来源。 [登记回执](evidence/serve-previous-page-20261128/capacity.json)

主、轻两档均通过相邻页与名称清空短验。每档 18 次向量库请求，独立 Chat 均回答 42。 [容量回执](evidence/serve-previous-page-20261128/capacity-business.json)

已准备针对本次向量库改动的主、轻容量验收。原生 TLS 的 CPU 场景包含 18 次请求，覆盖相邻页、名称清空、跨客户端拒绝和删除，五种证据变更均被检出。 [容量回执](evidence/serve-previous-page-20261128/capacity-cpu.json)

候选引擎、已登记的 rev608 原生网关与真实嵌入模型完成了向前分页短验。六版客户端连续取回紧邻游标的两页，72 次读取覆盖两种排序和三类资源，另有 24 次正式客户端请求验证向量库名称清空后仍返回字符串。独立 Chat 从下载的原发行记录回答 606。 [实机回执](evidence/serve-previous-page-20261128/device.json)

清空向量库名称时，更新、重新读取和列表现均返回空字符串。旧版在同样三个响应中直接返回 null；四版 Python、两版 Node 在原生 TLS 上完成了 24 次请求，实际 JSON 与 SDK 值一致。 [名称合同回执](evidence/serve-previous-page-20261128/name-cpu.json)

翻到第三页后，存储对象和向量文件列表原先会跳过游标旁边的数据。两处读取路径现从游标向前取相邻项，再按请求顺序返回。六版正式 SDK 已在原生 TLS 与真实存储上完成 72 次分页请求；嵌入使用 CPU 夹具，尚待候选引擎验收。 [分页回执](evidence/serve-previous-page-20261128/cpu.json)

rev608 已登记主包与独立回退包。传统补全执行显式 best_of 上限 20，独立 n=21 逐项返回。模型重建和主网关回退后仍可按相同输入生成 606，独立 Chat 均答 42。发行期间启动模型零次，13 份受保护状态的摘要一致。客户端矩阵收录了恢复前后的 16 次 SDK 补全，4 次普通 HTTP 能力查询单独计数。 [发行回执](evidence/serve-completion-best-of-20261128/delivery.json)

模型退出重建和主网关故障接管后，正式客户端均观察到 best_of=21 返回 400、20 成功、独立 n=21 返回 21 项。前后四次种子补全均读回实际发行号 606，两个独立 Chat 均答 42。 [托管恢复记录](evidence/serve-completion-best-of-20261128/managed.json)

传统补全上限修复的主、轻容量记录均已登记，可逐字节还原 rev606 的前驱记录。下一步生成主包与独立回退包。 [登记回执](evidence/serve-completion-best-of-20261128/capacity.json)

传统补全候选在主、轻两档容量均已通过。两档分别拒绝 best_of=21、接受 20，只给 n=21 时逐项返回 21 个有序结果，独立 Chat 均回答 42。候选待独立封包和登记。 [实机容量回执](evidence/serve-completion-best-of-20261128/capacity-business.json)

首轮主、轻容量实机请求均成功。离线汇总因未初始化本档证据表而失败；已修正，并用两档原始响应复核，76 次 NVML 采样正常。容量计划固定校验器摘要，将以修复后的来源登记。

已为主容量和轻量容量准备针对传统补全候选上限的发行检查。每档各测越界拒绝、边界成功和独立的 21 项返回，并核对原登记容量。用已验 HTTP 响应复核，通过正例，四项破坏性修改均被检出。 [候选短验](evidence/serve-completion-best-of-20261128/device.json)

显式 `best_of` 上限修复已在独立候选通过原生 HTTPS 短验。20 得到 200，21 得到带参数名的 400，只指定 `n=21` 收到 21 项，超出总候选预算得到 503，普通生成回答 42。共一次启动、6 次请求、37.194 秒，退出后端口已释放。默认仍为 rev606，待候选的发行与回退登记。 [实机回执](evidence/serve-completion-best-of-20261128/device.json)

rev606 已用六版正式客户端在 Thor 通过模型发现、传统补全和嵌入的原生 HTTPS 短验。42 次请求中 36 次成功，6 次查询不存在的模型均返回 404。六版回答均为 606，JSON 与流式正文、token 概率和用量相符，批量向量两种编码逐行相同。SDK 成功业务覆盖现为 59 个方法和 255 个方法与版本组合。 [实机回执](evidence/serve-model-inference-sdk-20261128/business.json)

SDK 业务矩阵已计入 rev606 同一引擎的 30 次正式 Python 调用。其中 10 次来自 TLS 后台流与存储读回，另外 20 次来自模型恢复与网关回退的前后对照。 [业务矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

六版正式客户端省略嵌入输出编码时，都会在线路请求中发送 `base64`，并为应用解码成数值向量。使用真实模型历史响应，各版均读回原始顺序的 11 行 1024 维向量，FP32 字节全部相同。 [复核记录](evidence/serve-model-inference-sdk-20261128/embedding-defaults.json)

客户端复核现同时检查字符偏移和 token 对数概率的合法性。此前 JSON 与 SSE 同时出错时，逐项相等仍可能误判通过。复用 42 个正式 SDK 的夹具响应，六个成对错误均已检出。真机记录将用同一规则复核。 [反例回执](evidence/serve-model-inference-sdk-20261128/paired-validation.json)

传统文本补全已在请求解析阶段拒绝显式 `best_of=21`，上限为 20。只传 `n` 时仍可请求最多 128 个结果。旧实现复现了越界接受；修复通过 11 项原生测试与 55 项合同对照。候选待 HTTP 短验和发行。 [CPU 回执](evidence/serve-completion-best-of-20261128/cpu.json)

输入语义清单的三个源码摘要已随重复选择器修复同步；完整生成合同核对通过。

六版正式 SDK 已在 CPU 夹具完成模型发现、传统文本补全和两种编码的嵌入读取，共 42 个请求。发行包实机验证待执行。 [CPU 回执](evidence/serve-model-inference-sdk-20261128/cpu.json)

重复选择器候选的两份容量记录已登记。主容量和轻量容量均可逐字节还原各自 rev604 的发行证据。下一步准备独立主包与回退包。 [登记回执](evidence/serve-response-include-projection-20261128/capacity.json)

重复 include 候选已在 Thor 的主容量和轻量容量各完成一次真实生成。两档均返回 604，单个和重复选择器读回相同 token 概率，另一客户均收到 404。下一步登记两份容量证明，再进行可回退发行。 [容量业务回执](evidence/serve-response-include-projection-20261128/capacity-business.json)

候选已在 Thor 通过原生 TLS 和正式 SDK 的后台流式续读验证。一次模型启动、10 个请求，首次响应与按游标重放的 token 概率和正文一致，答案为实际登记号 604。容量与发行另行验收。 [设备回执](evidence/serve-response-include-projection-20261128/device.json)

Responses 与 Conversations 已修复重复 `include` 导致的 400。修复前正式客户端追加条目收到 400。修复后六版 SDK 对同一张 PNG 验证了追加、默认视图、重复选择、错误选项及跨客户拒绝，共 54 个响应。后台流式请求保留去重后的选择器；真实模型续读待短验。 [CPU 与 SDK 回执](evidence/serve-response-include-projection-20261128/cpu.json)

发行包的客户端矩阵已收录六版 SDK 的 90 个容器业务响应，9 个方法均有逐版本成功记录。 [矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

rev604 已发行引擎和原生 TLS 网关上，六版官方 SDK 均已完成容器与文件 9 个方法的短验。一次独占模型启动，90 个业务响应，默认实例维持 STOPPED。 [实机验收](evidence/serve-container-sdk-issued-20261128/business.json)

六版官方 SDK 已在 Thor 通过原生 TLS 完成容器与文件的 9 个方法。每版 15 次请求，真实发行记录上传、翻页和下载均一致，另一个客户端和删除后的查询都返回 404。CPU 测试服务已接入容器管理路由。[CPU 验收回执](evidence/serve-container-sdk-lifecycle-20261128/cpu.json)

Serve总目标仍为 **active**。按[完整计划](SERVE_MASTER_PLAN_2026-11-08.md)
和[逐项任务表](serve-master-goals-v2.json)完成全部33项任务；阶段验证、
发行和PR合入都不是总任务终点。非性能改动只做受影响行为的针对性
验证与必要业务短验，长稳实跑与已延期听感由用户负责。

## 早期开发记录

rev606 已登记主包与独立回退包。Responses 和 Conversations 接受重复的输出选择器，跨模型恢复及网关切换后可读回同一响应及 token 概率。发行过程启动模型零次，13 份受保护状态逐一核对。 [发行回执](evidence/serve-response-include-projection-20261128/delivery.json)

主包网关退出和回退包模型退出后，客户端用十二个选择器读回同一响应的正文与 token 概率，跨客户读取返回 404。两次恢复均能生成新响应，独立 Chat 均答 42。 [托管恢复记录](evidence/serve-response-include-projection-20261128/managed.json)

rev604 已登记主包与独立回退包。普通 Responses 声明解释器输出，Beta 选择器声明两种多代理输出；两次托管故障恢复后原结果可读，新调用与 Chat 均成功。两档容量的前序记录和 13 份运行状态已核对。 [发行回执](evidence/serve-interpreter-output-discovery-20261128/delivery.json)

回退包模型退出和主网关切换两组实机验收均已通过。恢复后，原解释器和 Beta 多代理响应按 ID 读回，输出逐项一致，第二个客户端查询均为 404。两个新模型实例继续执行解释器与多代理，各自的独立 Chat 均答 42。 [托管恢复记录](evidence/serve-interpreter-output-discovery-20261128/managed.json)

主档 MTP 开启与轻量档 MTP 关闭，各自用一次模型启动完成解释器和 Beta 多代理调用，独立容器的 stdout 均为 603，调用者和空子代理表与实际新树一致。两个新容量记录可逐字节还原各自的 rev602 历史，下一步验证主包和回退包的托管恢复。[容量回执](evidence/serve-interpreter-output-discovery-20261128/capacity.json)

首次 7 个请求保留原断言失败；只补跑多代理请求和独立 Chat。两次 TLS 短验累计 2 次模型启动、9 个请求，覆盖原定 8 项行为。解释器输出 603，官方 SDK 存储读回一致。多代理两次都以 root 为调用者，空子代理表与新树一致。独立 Chat 答 42，两次清理均完成。下一步验证主档与轻量档。[业务回执](evidence/serve-interpreter-output-discovery-20261128/device.json)

候选首次短验发出 7 个真实请求。解释器与公开、存储结果一致，Beta 调用者为 root，新树尚无下属代理，原断言却要求下属清单包含 root。已保留原失败并修正核对逻辑，补验仅覆盖多代理请求与尚未执行的 Chat。[原始记录](evidence/serve-interpreter-output-discovery-20261128/initial-device.json)

已接入两档容量的 Responses 输出合同校验，要求同一请求的解释器容器、stdout 和回答对应，多代理结果与调用 ID 相同，轻量档必须返回独立响应。用两份已登记的前序档案及合成新响应完成 CPU 反例检查；新候选的真实 HTTP 与两档业务结果待验。[验收边界](evidence/serve-interpreter-output-discovery-20261128/capacity-controls.json)

多代理 Beta 的调用和结果类型已在各自选择器下声明。普通客户端仍看到 18 个通用输出类型，启用 `responses_multi_agent=v1` 时可另外发现两个类型。两个历史已验收容量均实际发出这两种条目。34 项原生合同与 52 项迁移 CPU 测试通过，联合候选已构建，真实 HTTP 短验待完成。[分协议验收](evidence/serve-interpreter-output-discovery-20261128/beta-contract.json)

Responses 的能力发现候选已补上原生解释器实际返回的 `code_interpreter_call`。已回查主包和回退包的四份真实 SSE 与四份后续能力快照，新增回归覆盖从原生终态到公开声明及恢复合同的匹配。18 项原生和 51 项迁移 CPU 测试通过；候选 HTTP 短验与发行待完成。[合同与原始数据摘要](evidence/serve-interpreter-output-discovery-20261128/contract.json)

PR #208 的公开主机检查中，4013 项原生测试有 1 项在首次写入时已过期。现将未完成上传与读句柄的短有效期放到数据准备后的同一笔事务中，启动新存储进程前仍等待两者到期。插入 1150 毫秒准备延迟时原测试失败，修复后通过；二进制存储组 13 项全过。 下一步复核 GitHub 合并检查。[复现与验证](evidence/serve-transcription-discovery-20261128/binary-expiry-fixture.json)

rev602 已登记双人重叠转录的主包和回退包。官方 SDK 在两档容量和两种托管恢复场景中均识别出两位说话人；原录音的 1.68 秒重叠与首句词形误差已记录。登记期间服务为 STOPPED，13 份运行状态通过复核。 [发行回执](evidence/serve-transcription-discovery-20261128/delivery.json)

已验收两个托管恢复场景：回退包的模型退出后恢复，主包的网关故障后切换到已登记的独立回退包。每个场景在故障前后各完成一次真实 SDK 转录，四条请求 ID 独立，均识别出两位说话人。两次后续 Chat 均答 42。正式发行登记待完成。 [托管恢复记录](evidence/serve-transcription-discovery-20261128/managed.json)

候选主容量（MTP 开）和轻量容量（MTP 关）各用 1 次模型启动和 1 次官方 SDK 转录请求验证同一段混合语音，两条请求 ID 独立，两档后续 Chat 都答 42。新容量记录已还原两份上一版完整记录；正式主包和回退包的业务验收仍待完成。 [容量回执](evidence/serve-transcription-discovery-20261128/capacity.json)

候选已在 Thor 通过原生 TLS 短验。1 次模型启动、3 条公开请求和 1 次私有配置读取。官方 Python SDK 3.55.1 为同一段四秒录音返回两位说话人，重叠 1.68 秒，后续 Chat 回答 42。默认包与服务状态的 20 份文件通过复核。两档容量和回退包仍需单独验收。 [实机回执](evidence/serve-transcription-discovery-20261128/device.json)

转录声明的源码摘要已同步到 Serve 审计清单。重新核对 1,401 个源码锚点和 40 个清单反例，设备业务验收仍单列。

每档额外转录现在都有单独的一次请求预算；离线复核会拒绝主容量或轻量容量零次请求的回执。两档共 25 个反例通过。

双人重叠转录的验收已接入主容量和轻量容量。固定的 Python SDK 3.55.1 通过 TLS 回放读出两位说话人；夹具收到完整 WAV、标准 multipart 参数及其嵌套 VAD 字段。用两档原始健康记录核对了 1.68 秒重叠，并拒绝 23 个错误输入，涵盖未加载分离器、ASR 预算漂移和跨容量复用请求。候选设备 HTTP 和容量切换仍待实测。 [CPU 回执](evidence/serve-transcription-discovery-20261128/sdk-cpu.json)

rev598 主包和回退包均保留了主、轻两档的双人转录记录，但能力接口和 OpenAPI 仍将重叠说话人分离列为待实现。候选已统一声明，并列出启用分离所需后端。6 项原生测试与 5 项 Python 检查通过；原录音的 1.68 秒交叠和首句 1/7 词错误率均已复核。下一步核对候选的实际 HTTP 发现入口与发行交接。 [声明与复核记录](evidence/serve-transcription-discovery-20261128/cpu.json)

rev600 的 PR 检查中，终态日志写满用例在注入故障前返回 FAILED。Thor 上为内存读取注入 80 毫秒延迟，复现了相同返回；该用例的独立等待预算已修正。16 项辅助依赖隔离检查通过，原始远端失败原因未写入状态，复跑将附状态详情。[针对性复核](evidence/serve-memory-watchdog-stall-20261128/terminal-event-fixture.json)

远端清单检查发现 Guardian 的 7 个源码摘要仍指向旧版，涉及内存采样通道、启动准入和 CPU 夹具。已逐文件与 rev600 及原基线对照，Thor 本机通过 1,401 个源码锚点和 40 个反例检查。发行包沿用先前的真实恢复回执。 [清单校验记录](evidence/serve-memory-watchdog-stall-20261128/inventory-review.json)

rev600 已登记主包和回退包。Guardian 的内存采集卡住期间，同一模型与管理入口继续响应。采集恢复后，主网关故障触发回退接管。登记期间服务处于 STOPPED，模型启动次数为零，13 份运行状态和既有容量策略通过复核。长稳及冷启动交接入口已更新。 [发行回执](evidence/serve-memory-watchdog-stall-20261128/delivery.json)

PR #207 的 push 和 pull_request 检查均在观测隔离夹具报错。构造函数已初始化 watchdog，测试使用的手工控制器缺少该字段，进度夹具也未提供真实快照结构。补齐两处夹具，增加“日志和内存同时失去观测”的心跳断言，确认 READY、UNKNOWN 且不发模型事务。Thor 运行两份完整 CPU 测试文件，40 项通过。等待最终提交的两次远端检查。

Guardian 内存采集卡住后，同一模型在 READY_DEGRADED 状态回答了 37，管理请求也在 300 ms 的期限内完成。采集恢复后，主网关故障触发已登记的回退包接管；另验回退包模型意外退出后原控制器恢复服务。共 4 次模型启动、5 条经鉴权的 HTTP Chat，13 份运行状态及 7 项发行绑定通过复核。下一步登记已验主包及回退包。 [业务回执](evidence/serve-memory-watchdog-stall-20261128/guardian-business.json)

Guardian 通过独立私有通道接收物理内存样本。采集卡住时管理请求与停机仍可用，健康模型保留服务；新的模型许可及版本切换均等待对应的新鲜证据。过期前开始的读取不能把准入重新打开。5 个故障反例及 15 个既有恢复用例通过。新 Guardian 仍待实机与发行。 [CPU 验收](evidence/serve-memory-watchdog-stall-20261128/guardian-cpu.json)

在原生 Guardian 的内存读取点加入 CPU 等待，版本恢复已启用、CPU 后端已就绪时，状态请求 300 ms 超时。解除等待后同一后端继续就绪，正常停止并释放锁。下一步隔离 Guardian 自身的读取，保留发放许可及版本切换所需的独立内存证据。 [复现记录](evidence/serve-memory-watchdog-stall-20261128/guardian-before.json)

独立监督器的内存采集卡住后，同一 GPU 模型保持 READY 并回答第二个 Chat，读端仍阻塞时完成停机。原生主包和回退包各从发行入口启动、完成 Chat 并清理，合计 3 次启动、4 条真实 Chat，13 份受保护状态一致。待发行。另在 Guardian 的版本恢复与授权路径发现同步内存读取，需要独立定位。 [实机回执](evidence/serve-memory-watchdog-stall-20261128/business.json)

原生控制器在内存采集阻塞期间持续发送心跳。发放新模型许可前会重新核对物理内存和容量门槛，已取得许可的进程在观测中断时可继续就绪，状态报告观测降级。28 项针对性 CPU 用例通过，含真实 Guardian、CPU 后端、运行期恢复及启动压力保护。GPU 业务和发行待验。 [托管 CPU 回执](evidence/serve-memory-watchdog-stall-20261128/native-controller.json)

内存采集曾在持锁时读取内核，读阻塞会卡住健康快照。实机旧包另在相隔 300 秒的两次低读数后错误触发停模回调。候选隔离了采集线程，拒用超时结果并重置中断的低内存计时；23 项 CPU 检查通过，含持续压力下的真实子进程保护。GPU 业务与发行待验，Thor 的 CUDA 物理硬限额仍待证实。 [CPU 回执](evidence/serve-memory-watchdog-stall-20261128/cpu.json)

rev598 已发行旧版 Node SDK 的流式正文兼容修复。模型重启和主网关切换后，Node 6.34 与 7.47 均按原 ID 读回原文、事件顺序和终态，跨客户读取为 404。主包与独立回退包已登记，发行时服务为 STOPPED。 [发行回执](evidence/serve-responses-search-stream-sdk-20261128/delivery.json)

设备已登记 rev596，Q03 长稳和 R07 冷启动入口原先仍指向 rev584。发行刷新现核对主包、计划摘要和操作者入口，再同步两处交接；冷启动的设备占用改为执行时检查。9 项 CPU 检查及 rev596 实盘回执复核通过。下一次发行将通过同一入口刷新两项计划。 [交接复核](evidence/serve-responses-search-stream-sdk-20261128/operator-handoff.json)

在模型退出与主网关切换两种故障后，旧版和当前 Node 客户端均按原 ID 恢复了完整事件、原文和终态。跨客户读取返回 404，独立 Chat 得到 42。下一步登记主包及回退包。 [托管恢复回执](evidence/serve-responses-search-stream-sdk-20261128/managed.json)

主容量的 Node 6.34 创建并保存了带来源引用的答复。切换到轻容量后，Node 6.34 和 7.47 从原 ID 恢复相同的事件序列、正文与引用。两容量均验证了客户隔离、Chat 与资源清理，资格记录绑定实测网关。下一步封装主包和回退包并验证托管恢复。 [容量回执](evidence/serve-responses-search-stream-sdk-20261128/profiles.json)

Thor 上的 Node 6.34 通过原生 TLS 创建并保存带引用的 RFC 2606 回答。六个登记 SDK 从同一 ID 重放了完整事件和正文，同客户普通 GET 保持原始响应形状，另一客户为 404。下一步验证主轻容量交接并准备回退发行。 [模型 HTTP 回执](evidence/serve-responses-search-stream-sdk-20261128/device.json)

六版官方 SDK 在实际截断和取消事件的 TLS 回放中均能从 event.response 读到正确终态与原因。四版 Python 终态助手在这两类结果上抛错，Node 6.34 助手返回 in_progress。兼容指南已给出两语言的事件读取示例。下一步继续候选实机生成与回读。 [终态回放](evidence/serve-responses-search-stream-sdk-20261128/terminal-clients.json)

六个官方 Python 和 Node SDK 用原 ID 从两份历史 Thor 对象各重放 66 个事件，经候选原生读取路径取得完整正文与引用。四组跨客户和未知 ID 读取均为 404，保存的文件与测试副本逐字节一致。下一步通过原生网关检验实时创建与回读。 [回读验收](evidence/serve-responses-search-stream-sdk-20261128/retained.json)

rev596 已发行可选的网页搜索提供方。主、轻容量验证了真实查询的引用与同客户离线交接。发行配置默认关闭外部搜索，在模型退出和网关切换后均能按原 ID 取回项目答复。主包和回退包已经登记，发行时意图为 STOPPED。 [发行回执](evidence/serve-web-provider-20261128/delivery.json)

公共 CPU 检查链接失败，独立测试目标遗漏了网页索引实现。已补齐源文件并用 CI 的独立 CMake 入口重新链接；同一可执行文件的 25 项网页合同通过。下一步复核 GitHub 检查及发行登记。 [链接回执](evidence/serve-web-provider-20261128/host-link.json)

Node 6.34 的流式助手曾能读回正文与引用，但 finalResponse().output_text 为空。候选为受影响的 Node 版本在终态事件补齐聚合文本；当前客户端的原始回包和持久对象保持原合同。六个登记版本及 6.44/6.45 边界均从同一段 Thor 实机流重组出 66 个事件和正确引用，3,900 个 token 的概率输出也已回归。下一步通过原生 TLS 验证实际创建及按原 ID 重放。 [客户端回执](evidence/serve-responses-search-stream-sdk-20261128/cpu.json)

模型退出和主网关切换后均按原 ID 读回项目发行答复，另一客户读取返回 404。未配置网页策略的搜索请求在故障前后均返回明确的 503，两个恢复后的独立 Chat 均答 42。下一步登记经过短验的主包与回退包。 [托管恢复回执](evidence/serve-web-provider-20261128/managed.json)

主容量通过原生 TLS 检索并存储 RFC 2606 答复。轻容量按原 ID 读回相同输出，再以离线模式从同一来源生成带引用的答复。跨客户读取在两档都返回与未知 ID 相同的 404，两次独立 Chat 均答 42。下一步验证发行包的托管恢复。 [容量回执](evidence/serve-web-provider-20261128/profiles.json)

已使独立 OpenAPI 包和配置 schema 都能验证提供方启用时的真实配置，生成校验还同步了 PR203 的 Batch 源码摘要。主、轻容量交接使用原 RFC 问题、同客户存储和独立 TLS 客户，回执校验通过 7 个反例。 [准备回执](evidence/serve-web-provider-20261128/profile-preparation.json)

原问题与低预算实机复验通过。Chat、Responses 和离线 Responses 流均给出 RFC 2606 的三个示例域名，引用指向实际取得的网页，字符偏移逐条吻合。实机查询按配置刷新，离线流只使用之前保留的同客户查询。候选进程和端口已释放，安装仍为 rev594。下一步完成主轻容量及可回退发行。 [模型 HTTP 回执](evidence/serve-web-provider-20261128/device.json)

实机搜索端点拒绝连接时返回 503，同一模型仍 ready 并答出 42。另一启动取得真实网页，但低预算的 8,192 字节开头遗漏位于第 8,854 字节的答案。已修正搜索上下文，在同一预算内保留开头及相关的后续段落，各自携带原文字符位置。原网页和多字节夹具通过 CPU 复核。下一步在相同低预算下重跑原 HTTP 问题。 [故障与段落回执](evidence/serve-web-provider-20261128/outage-and-passages.json)

选用外部网页索引时，发行包在准备与复核两处都要求 Chat 和 Responses 声明该提供方。8 项封包测试和 1 项分别制造 HTTP 503、连接被拒的原生检查通过，服务端统一返回提供方不可用。 [封包与故障回执](evidence/serve-web-provider-20261128/qualified-provider.json)

可选的 Mwmbl v2 网页索引已在 Thor 上取回真实搜索结果和 RFC 2606 来源。32,453 字节正文与独立下载的 SHA-256 一致，重开存储后可离线搜索和打开原 URL。17 项原有网页检查、6 项新增用例及 5 项迁移检查通过。IANA 降级跳转和 IETF 动态页面的原失败已保留。下一步验收模型 HTTP 回答、引用和失败隔离。 [原生回执](evidence/serve-web-provider-20261128/cpu.json)

已按请求 ID 将两次 Batch 故障恢复的 46 条官方 SDK 请求并入兼容矩阵。Python 在故障前提交和记录终态，Node 在恢复后用原 ID 读取、重复取消并下载原文件。模型退出和主网关切换分别保留，38 次成功、4 次 404、2 次 409 和 2 次 429 均可追溯至设备原始记录。 下一步补齐其他应用接口的跨版本记录。 [业务矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

rev594 的 HTTP 实机短验已通过。六版官方 SDK 交接六份真实发行记录。原始和重放流的事件序号、增量及终态相符，按原响应 ID 续答取得另一项发行数据。两页输入、跨客户隔离与删除后的 404 也已核对。共 60 个 HTTP 请求，新增 31 个有成功请求的接口与 SDK 版本组合。 [实机回执](evidence/serve-responses-sdk-business-20261128/business.json)

已按冻结 OpenAPI 复核 24 份原始 Chat 回包，含两次 Batch 恢复后返回的 42。17 份完整响应、108 个增量、2 个错误终态和 7 个流结束标记均通过校验。缺失必填字段、错误增量、流内 ID 变化、错误体缺码和缺失结束标记均被拒绝。 其他模态与输出组合仍待分别核对。 [原文校验回执](evidence/serve-responses-sdk-business-20261128/chat-output-wire.json)

六版官方 SDK 的九种调用方式通过本机 TLS 重放同一段真实 Responses 流。现在逐项核对 content_part 的消息 ID、输出位置、片段位置及完整载荷，并把它与输出项和最终响应对照。错误归属、缺失结束事件和终态片段错序均有反例。18 个夹具请求和 23 项相关 CPU 检查通过，下一步用 rev594 验证实时流与按原 ID 重放。 [片段校验回执](evidence/serve-responses-sdk-business-20261128/content-parts-cpu.json)

按冻结 OpenAPI 逐项核对了 Chat 的 26 个顶层可空参数，另覆盖四版 Python SDK 接受的 top_logprobs:null。原生请求规划器在逐项和同时传空时生成相同的文本提示、输出预算及采样配置。metadata 显式传空可与省略区分，两者均保持 store=false。该回归已加入原生 Chat 规划测试。 [输入合同回执](evidence/serve-responses-sdk-business-20261128/chat-null-input.json)

六版 SDK 通过九种资源调用方式读取了同一段历史实机输出的 11 个流事件。消息 ID、输出位置、文本片段和结束事件的内容一致；两项反例也验证了错误消息 ID 和错误结束文本会被拒绝。下一步在 rev594 上对照实时生成和原 ID 重放。 [历史流 CPU 复核](evidence/serve-responses-sdk-business-20261128/stream-cpu.json)

四版 Python 和两版 Node 官方 SDK 已通过 Responses 请求路径和查询参数预检。九种资源调用方式在本机 TLS 夹具上发出 18 个请求，另有五项回执校验通过。下一步用已发行的模型验证原文流式答复、跨 SDK 续答、按游标读取输入和删除后的 404。 [CPU 回执](evidence/serve-responses-sdk-business-20261128/cpu.json)

rev594 已发行批任务并发取消修复。按原生网关的 Retry-After 续试得到同一取消记录，已完成的任务仍返回 409。主轻容量、模型恢复及主网关切换后，真实 SDK 读回同一任务和逐字节相同的项目结果。登记时服务为 STOPPED，模型启动为零。24 小时运行与独立冷启动计划已交接。 [发行回执](evidence/serve-batch-cancel-20261128/delivery.json)

模型退出和主网关故障切换到已登记回退包后，官方 SDK 均读回原取消任务、终态时间及逐字节相同的项目输出。两种恢复后的独立 Chat 均答 42，守护进程身份、端口和子进程回收已核验。下一步登记主包和回退包。 [托管恢复回执](evidence/serve-batch-cancel-20261128/managed.json)

主容量下，两次并发取消取得相同的取消时间。切换到轻容量后，Node SDK 读回同一批任务、原始时间和逐字节相同的项目答复。两档独立 Chat 均答 42，进程和端口均已回收。下一步验证托管恢复和回退发行。 [容量回执](evidence/serve-batch-cancel-20261128/profiles.json)

候选已通过原生 TLS 短验。原生网关每个客户只有一个取消槽。首轮 8 个请求中有 3 个 429，原失败已保留。复验中四个独立 Python SDK 客户端同时提交，收到 3 次限流后按 Retry-After 重试，均取回同一 ID 和取消时间。Node SDK 分页读回两项任务，取得已完成行的实际发行号 592；终态后重复取消保留时间戳，对已完成任务取消返回 409，跨客户返回 404。独立 Chat 答 42。两轮共两次模型启动、32 个请求，下一步验证容量交接与托管恢复。 [实机回执](evidence/serve-batch-cancel-20261128/device.json)

六个调用方同时取消同一批任务时，原生对象存储向其中一方返回 409。修复后六方均收到同一份取消记录，持久版本只增加一次。存储写入成功却丢失回执时，首次调用保留提交结果未知，重新读取仍为原取消记录。不同客户返回 404，已失败任务维持 409。七项 CPU 检查及来源审计通过，下一步用官方 SDK 验证真实批任务。 [CPU 回执](evidence/serve-batch-cancel-20261128/cpu.json)

rev592 已发行独立 serve 诊断日志隔离。日志读端停读和退出时，同一模型进程仍完成真实 Chat；读端恢复后收到原请求 ID。主、轻容量及两种托管恢复均已核对真实模型日志。设备默认状态为 STOPPED，回退包已登记，发布时模型启动为零。24 小时运行计划与 NVML 冷启动入口已完成预检。 [发行回执](evidence/serve-diagnostic-pipe-20261128/delivery.json)

托管模型意外退出及主网关故障切换回退包后，两个代次各有一条真实 HTTP 400，其请求 ID 已在对应模型日志的记录位置核对。两种恢复后的独立 Chat 均答出 42，关闭后端口和子进程已清理。下一步登记已通过短验的主包和回退包。 [恢复回执](evidence/serve-diagnostic-pipe-20261128/managed.json)

主、轻容量分别使用已登记配置启动新引擎。两端的错误请求都在原模型日志中留下对应请求 ID，随后 Chat 答出 42，停止后端口已释放。两份新容量记录均逐字段还原至 rev590。下一步封包并核对托管恢复。 [容量回执](evidence/serve-diagnostic-pipe-20261128/profiles.json)

实机 TLS 短验先确认模型的错误日志已抵达读端。将外部日志管道填满，内核可见转发线程阻塞在 pipe_write，此时模型仍返回 400 并答出 42。恢复读取后收到了对应请求的日志；关闭读端后，同一代模型再次返回 400 并答出 42。readiness 与正常停止均通过，下一步纳入可回退发行。 [HTTP 回执](evidence/serve-diagnostic-pipe-20261128/device.json)

在可用描述符耗尽时，旧候选释放了标准错误的描述符 2，随后打开的临时业务文件收到了 47 字节诊断内容。修复后用只读和读写标准输入分别复验，两个业务文件均为 0 字节；停读后恢复日志和正常关闭的回归通过。下一步沿用已排队的同进程 HTTP 短验。 [针对性回执](evidence/serve-diagnostic-pipe-20261128/descriptor-exhaustion.json)

旧候选在 64 KiB 的 stderr 管道写满后卡在内核 pipe_write，读端开始排空才返回。新候选通过有界队列和一个转发线程写入原日志目的地。CPU 实测中，读端停读期间业务线程仍能推进，读端恢复后收到新日志；读端退出或目的地返回 ENOSPC 时仍能正常退出。下一步用真实 TLS 请求验证同一模型进程。 [CPU 回执](evidence/serve-diagnostic-pipe-20261128/backpressure-cpu.json)

已发行程序和上一候选在 stderr 管道读端退出后记录参数错误时均被 SIGPIPE 终止。修复限于 serve 入口；候选在日志读端正常或退出时都返回相同的参数错误码 2。构建无警告，编译协议清单只有 src/main.cpp 发生变化。下一步用真实模型验证运行中关闭读端后的错误响应和正常 Chat。 [CPU 对照](evidence/serve-diagnostic-pipe-20261128/cpu.json)

上传修复的主机 CI 中，辅助日志用例只启动了一次子进程，却返回了失败。延迟 180 毫秒读取子进程身份可复现同样结果，原因是夹具在首次健康观测前耗尽了 100 毫秒。现为这项日志用例独立控制监督时钟，仍要求同一 PID 完成五次观测、故障被记录、日志状态恢复并正常清理。实时时限反例和日志隔离组共 54 项通过；下一步复核两项远端检查。 [针对性复验](evidence/serve-upload-completion-race-20261128/auxiliary-fixture.json)

公开主机 CI 已接入 SDK 业务回执和矩阵复核。本机按同一条命令运行 29 项检查通过，其中包括从原始请求重建并核对已提交的 CSV 与来源清单。 下一步随 PR 核对远端检查。

rev590 已通过六版官方 SDK 的已存 Chat 交接。每版从一份真实发行记录生成 Chat，再由另一版按原 ID 读取、更新、过滤、分页和删除。六个发行号均正确，60 个请求中 48 个成功、12 个归属或删除后读取返回 404。一次模型启动，20 份受保护状态经核对。下一步继续补齐尚无成功业务记录的方法和客户端组合。 [业务回执](evidence/serve-stored-chat-sdk-20261128/business.json)

已把已发行包的会话、分片上传和向量检索实机记录按公开方法、SDK 版本和 HTTP 状态对齐。149 个已认证请求中 148 个可归到具体方法；另一个原始查询串未记录，留作待核对。新上传验证器已用六个官方客户端对照 HTTP 接收端核对 7 次查询串，下一步补齐已存 Chat 的跨版本业务。 [业务矩阵](evidence/serve-sdk-business-index-20261128/business.csv)

rev590 的原生 TLS、嵌入模型和文本模型已通过官方 SDK 批量上传与自动轮询验收。Python 2.8.1 和 Node 7.47.0 各上传两份真实发行记录，另一个版本的客户端通过游标逐页读回原文件、核对内容和过滤检索。Responses 的 file_search 命中 rev588 的原 File ID，模型回答中包含该发行号。两次跨客户访问均返回 404。共 50 个真实请求、一次模型启动。 [实机业务回执](evidence/serve-vector-batch-sdk-20261128/business.json)

rev590 已发行并发上传修复。两个客户会话同时为同一所属者完成上传时，相同参数返回同一个 File ID，不同参数返回 409。模型退出和网关切换后均能按原 ID 重试并续传。设备默认状态为 STOPPED，回退包已登记，发布时模型启动为零。24 小时计划与 NVML 冷启动入口已预检。 [发行回执](evidence/serve-upload-completion-race-20261128/delivery.json)

候选模型意外退出后，六版客户端取回了完成上传的原 File ID，按原分片续传第二份文件；主网关异常、独立回退包接手后重复验证通过。每种故障均有两代模型、25 个 SDK 请求和 1 个独立 Chat，两次均从原文件答出 223，Chat 答出 42。下一步登记已验证的包。 [恢复回执](evidence/serve-upload-completion-race-20261128/managed.json)

主配置留下完成的上传后，轻配置用相同参数重试，取回原 File ID，按原字节下载并删除。两档均验证了并发相同请求得到两个 200，不同参数得到 200 和 409。共两次模型启动、36 个官方 SDK 请求，77 次 NVML 采样通过。两档记录可逐项还原上一版容量记录。下一步封装候选并验证托管恢复。 [容量业务回执](evidence/serve-upload-completion-race-20261128/profiles.json)

候选引擎已通过原生 TLS 实机短验。两个独立的官方 Python SDK 客户端同时请求完成同一上传，相同参数均返回 200 和同一 File ID；不同参数得到 200／409。两份文件按原字节下载，其他客户读取为 404。模型按 File ID 从发行记录答出 223，独立 Chat 答出 42。一次模型启动、17 个业务请求，后续进行主、轻配置及可回退发布。 [实机回执](evidence/serve-upload-completion-race-20261128/device.json)

并发提交相同的分片上传完成请求时，旧实现创建一个文件，却向另一请求返回 409。候选在固定上限内重试分片读取锁的版本冲突，并在已知冲突或分片已释放时核对所属客户的持久完成回执。相同请求均得到 200 和同一 File ID，不同参数仍为 200／409。四调用方的旧实现原生反例失败，修复后九项定向用例通过。下一步构建候选并做真实模型短验。 [CPU 证据](evidence/serve-upload-completion-race-20261128/cpu.json)

rev588 的分片上传已通过已登记主包到独立回退包的真实切换。六版官方 SDK 共完成 25 个请求。切换后重复完成得到原 File ID，另一份未完成上传按原分片续传，两份下载均与原始 493 字节发行记录逐字节摘要一致。模型通过续传文件的 ID 答出版本登记号 223，独立 Chat 答出 42。错误 MD5、跨客户读取、取消后的迟到分片及已删文件均按预期拒绝。全程两代模型、一次回退探测，生产期望状态保持 STOPPED。 [业务回执](evidence/serve-upload-sdk-recovery-20261128/business.json)

长稳报告新增的 NVML 回包校验模块已纳入来源审计。清单现在核对 1,397 个源码摘要；在本机移除该模块的清单项或替换其摘要都会触发失败。40 项既有变异常例通过。下一步核对远端主机检查。

rev588 发行检查发现长稳驱动和归档报告的两个源码摘要过期。已逐项核对日志轮转参数、两份监控流的字节及轮转次数校验，更新审计清单。Thor 上的 CI 同名命令通过，核对 1,396 个来源并运行 40 项变异常例，接口路径和字段清单一致。下一步等待远端主机检查后合入。

PR #197 的主机检查在依赖安装阶段遇到运行器预装 Microsoft 软件源返回 403。检查所需包均来自 Ubuntu，现为这个 APT 步骤显式指定官方归档和 Ubuntu 签名密钥环。本机解析出的 99 个索引目标均属于官方归档，覆盖 noble、更新及安全套件。等待新的远端检查。 [失败记录与来源核对](evidence/serve-soak-observation-report-20261128/host-dependencies.json)

rev588 的 24 小时音频长稳入口已固定到含 NVML 逐轮校验的版本并通过本机预检。新版入口读同一已登记主包，仍保留首小时检查点、25 次音频往返及 7,250 个业务请求。主包和回退包原始短验的 CPU 回放均通过，独立副本缺一条监控回复时，完整报告均拒绝通过。29 项主机合同检查通过。长稳实跑由用户安排。 [操作入口与计划摘要](evidence/serve-soak-observation-report-20261128/handoff.json)

原生长稳验收现逐轮核对 GPU 租约事件与 NVML 子进程的原始回包，并将模型 PID 与就绪记录中的进程启动时间关联。已离线复核 rev588 主包和回退包的原始封存数据，分别对应 234 和 233 轮监控采样，各有 61 次在模型就绪期间观测到该进程。在副本中删去一条采样，两份报告均拒绝通过。10 项针对性 CPU 检查通过。 下一步为已发行包准备新版日稳入口。 [封存数据复核](evidence/serve-soak-observation-report-20261128/archive.json)

rev588 已通过六版官方 SDK 的 Conversations 真实业务短验。四版 Python 与两版 Node 都通过原生 TLS 创建、更新、读取和删除会话，追加、分页、读取和删除条目。74 个实际请求中，56 个成功，18 个跨客户或删除后读取按预期返回 404。Python 3.55.1 与 Node 7.47.0 各从已存会话取回发行记录中的版本登记号 223。使用已发行主包的引擎与入口、独立对象目录及测试凭据，一次模型加载，45.656 秒。 [业务回执](evidence/serve-conversation-sdk-business-20261128/business.json)

rev588 已发行长稳监控日志轮转修复。两个配置各完成了 19 个实际业务请求，归档复核已通过。默认保持 STOPPED，回退包已登记，13 份客户与恢复状态已核对。新版音频日稳入口已完成只读预检，24 小时实跑由用户执行。 [发行和交接](evidence/serve-native-soak-retention-20261128/delivery.json)

当前默认版本表、Q02 任务清单和总计划已与设备登记的 rev586 对齐。交接工具会核对稳定发行号、主包与回退包的实际注册摘要；针对旧发行号、进行中的切换及错误注册包均已通过反例检查。 [发行回执](evidence/serve-openapi-ingress-auth-20261128/delivery.json)

rev586 已发行，默认服务保持 STOPPED，回退包已登记。两份包各用 Swagger 完成 9 个实际请求，均成功创建和吊销会话并答出 42。原有 13 份运行状态保持相同，已为新版校验长稳入口和冷启动预案。 [发行记录](evidence/serve-openapi-ingress-auth-20261128/delivery.json)

主包和回退包均通过了 3 个真实短验周期，各完成 19 个业务请求，覆盖 JSON、SSE、真实文档工具回填和两次语音合成转录。两个严格 GPU 租约都记录了每文件 4 MiB 的上限，停止后已复核封存记录。24 小时日稳仍由用户执行。 [双包实机记录](evidence/serve-native-soak-retention-20261128/managed.json)

主包与回退包分别有 234 和 233 个守护采样点。每个采样点均已对上原始 NVML 回答，且服务就绪期间均观察到原模型 PID。 [离线复核](evidence/serve-native-soak-retention-20261128/nvml-observations.json)

轮转修复已写入主包与回退包。两份包与各自前驱相比，内外清单均只有 GPU guard 的源码摘要变化。两档原生短验的正常 prepare 和 check 入口均已通过，模型启动为零。真实短验将在前一笔停止态发行完成后执行。 [封包和短验预检](evidence/serve-native-soak-retention-20261128/packages.json)

原生长稳现向严格 GPU guard 传入每文件 4 MiB 的轮转上限。原短验的两份监控日志在租约和归档目录各占一份。用其真实字节加速回放，两条日志各轮转两次，完整归档与输入逐字节一致。74 项 CPU 检查通过；新包短验待执行。 [轮转证据](evidence/serve-native-soak-retention-20261128/cpu.json)

主包和回退包各从自己的 OpenAPI 构造 9 个请求，完成项目鉴权、创建与吊销 ChatKit 会话及真实聊天。两份包的模型都答出 42，三种应拒绝的请求均返回 401。修正验收脚本后共启动两个模型，均干净退出。 [真实客户端记录](evidence/serve-openapi-ingress-auth-20261128/managed.json)

主包与回退包已封入相同的 OpenAPI 合同。逐包校验确认两份原生程序、1,309 项运行时源文件和 178 项外层文件与 rev584 对应配置相同。首次托管短验中，验收脚本跳过了 Swagger 的 JSON 序列化，创建 Agent 返回 400；改用标准执行入口后，8 项入口请求通过了 CPU 复验。 [封包核验](evidence/serve-openapi-ingress-auth-20261128/packages.json)

两份合同通过官方 OpenAPI 3.1 元模式，通用客户端按修订后的合同发出全部 8 个预期请求。401 继续声明已转发写请求的重试提示，预览票据保留原格式约束。18 项合同与打包检查通过，下一步核对两个实际封包。 [验证记录](evidence/serve-openapi-ingress-auth-20261128/contract.json)

OpenAPI 已为 244 个原生入口操作声明凭据和 401 挑战，另两项本地运维操作单列。通用 Swagger 客户端按打包版合同生成了 8 个请求，在真实入口通过了项目 Key、浏览器会话、上传和预览的正反例。两个完整文档通过 OpenAPI 3.1 官方元模式校验，补齐了三个 Assistants SSE 声明。下一步装入主、回退发行包。 [合同与入口记录](evidence/serve-openapi-ingress-auth-20261128/contract.json)

rev584 已发行。模型重建与网关故障切换后，新 ChatKit 会话均读回原待回填工具调用并续问得到 42。迟到回填返回 409，跨会话及跨客户读取返回 404。生产期望状态为 STOPPED；登记时模型启动为零。音频日稳按新包重新准备，保留首小时检查点。 [发行回执](evidence/serve-chatkit-pending-user-message-20261127/delivery.json)

模型意外退出、主网关异常后切换至回退包，两种实际恢复中，新浏览器会话均重开了原待回填调用。原两项内容摘要一致，新问题和独立 Chat 均答 42，迟到工具结果返回 409，跨会话与跨客户访问均返回 404。下一步登记已验证的主包和回退包。 [两种故障的恢复记录](evidence/serve-chatkit-pending-user-message-20261127/managed.json)

主档在真实浏览器留下待回填工具后停止，轻档用新会话重新打开相同线程，原两项内容的摘要一致。新问题得到 42，迟到结果为 409，两种非所属读取均为 404。主、轻档分别发出 4 和 10 个浏览器或 SDK 请求，独立 Chat 和 WebRTC 均通过。下一步验证托管故障交接。 [容量交接](evidence/serve-chatkit-pending-user-message-20261127/profiles.json)

ChatKit 候选已接入并发模型资产读取修复。与检索发行候选逐一比较 1,104 个编译来源，仅两处 ChatKit 历史处理不同，Release 构建零告警。新增容量交接驱动，主档留下真实待答工具，轻档用新会话核验原历史后提交新问题、迟到回填和跨客户读取。6 项针对性 CPU 检查通过，等待检索版本发行后做两档实机验收。 [整合校验](evidence/serve-chatkit-pending-user-message-20261127/combined.json)

真实模型保留了原待回填客户端调用，接受新问题并答出 42。迟到回填返回 409，重新读取的浏览器历史逐字一致，两类非所属访问均为 404。一次模型启动、12 个 SDK／浏览器请求和一条独立 Chat 通过。下一步验证容量交接与可回退发行。 [实机证据](evidence/serve-chatkit-pending-user-message-20261127/device.json)

首轮实机在新问题 17+25 上又调用了 lookup_release。独立检查两条持久化响应，工具策略已回到 auto，但历史中两个用户请求相邻。现在仅在确实略过未答工具时保留中断边界，浏览器历史仍保留原调用。六项原生测试通过，下一步用同一浏览器请求复验。 [首轮失败与修复](evidence/serve-chatkit-pending-user-message-20261127/interruption-boundary.json)

真实 ChatKit 驱动已限定一次模型启动、12 条 SDK／浏览器 HTTP 请求及一条独立 Chat。它会先保留模型请求的工具调用，再发新问题，比较两端历史、拒绝迟到结果与两种跨客户访问。SDK 脚本语法及驱动入口已检查，实机结果单独记录。 [已有原生证据](evidence/serve-chatkit-pending-user-message-20261127/native.json)

ChatKit 客户端工具尚未回填时，固定版本参考服务允许发送新消息，旧结果迟到会被拒绝。q4t 已允许新消息进入队列，并从本回合模型输入排除未获结果的调用；浏览器历史、原 Response 和已完成调用保持可读。旧实现的两个原生用例均失败，修改后六项通过。下一步是用真实模型和客户端验证新回合及迟到回填。 [参考与原生验证](evidence/serve-chatkit-pending-user-message-20261127/native.json)

已用已发行主包和同一份计划实测磁盘预检。64 MiB 临时文件系统上，`check` 和 `run` 均在取得 GPU 租约前退出；恢复原文件系统后，同一计划的 `check` 成功，全程模型启动为零。 [同一计划的实机复核](evidence/serve-native-soak-audio-20261127/disk-reserve.json)

原生长稳入口现会在只读检查与每次实际启动前核对证据盘剩余空间。低于采集器已有的 12 GiB 门槛时会报告目录和可用字节，保留计划供空间恢复后再用。33 项 CPU 检查通过，覆盖恰达门槛、少一个字节、零子进程及零执行文件。 [磁盘预检](evidence/serve-native-soak-audio-20261127/disk-reserve.json)

原生长稳驱动已在真实设备完成三轮短验。一次启动处理 19 条业务请求，首尾两轮均以刚合成的 MP3 完成转录，三个项目工具闭环通过。已为同一不可变发行包准备 24 小时计划，保留首小时检查点，由用户选择窗口执行。 [短验与交接](evidence/serve-native-soak-audio-20261127/short.json)

音频长稳短验首轮合成成功，转录接口因驱动生成 73 字节的 multipart 分隔符返回 400。驱动已缩短前缀，保留完整摘要。发行版本的原生解析器接受新 68 字节与 70 字节上限，拒绝 71 字节及原失败输入。31 项针对性 CPU 检查通过，下一步使用相同发行包复验。 [原始失败与边界复核](evidence/serve-native-soak-audio-20261127/multipart.json)

原生日稳驱动现可在文本、结构化和工具调用之外，定期将实际合成的 MP3 直接送入 ASR。首轮预热且每小时复查，原包资格绑定语音字节，报告重读实际上传和回复。19 项 CPU 检查通过，已核对 rev580 真实参考语音。下一步用已登记包做 60 秒短场景，24 小时实跑由用户执行。 [交接合同](evidence/serve-native-soak-audio-20261127/cpu.json)

rev582 已发行。并发加载嵌入与 VAD 权重的请求均完成，主、轻档都从两份项目原文中检索到正确段落。模型重建及网关切换前后，四个 1,024 维向量与发行对照逐元素一致，独立 Chat 均答 42。登记时模型启动为零，13 份客户与恢复状态通过校验。日稳交接与冷启动预检已准备。 [发行回执](evidence/serve-asset-admission-20261127/delivery.json)

已在独立托管服务上验证两种故障。轻档模型进程被终止后由原监护进程重建，主档网关异常退出后经一次探测切至已登记回退包。两次恢复前后，两个问题均检索到对应的项目原文，四个 1,024 维向量与发行对照逐元素一致，独立 Chat 均答 42。退出后端口和子进程已清理。下一步登记发行和更新交接。 [恢复回执](evidence/serve-asset-admission-20261127/managed.json)

主、轻两档均通过真实项目文档检索。关于 nginx 和监控的提问分别找回原文，对应向量满足既有数值门；两档均通过 WebRTC、独立 Chat 和进程清理，轻档读回主档的已存对话。已登记新的两份容量记录，并验证可逐字恢复原记录。下一步是发行封包和托管接手。 [容量资格](evidence/serve-asset-admission-20261127/profiles.json)

实机观测到嵌入和 VAD 同时加载，原嵌入进程仍持有对应权重。两种后端随后均就绪，加载失败计数为零。32 维嵌入、WebRTC 会话的开启和关闭及独立 Chat 的 42 均通过。一次模型启动后退出码为 0，端口已释放。下一步验证主、轻容量及可回退交付。 [实机证据](evidence/serve-asset-admission-20261127/device.json)

两档容量准备现直接核验并发短验实际绑定的发行包摘要。默认包改变会在准备阶段被拒绝。10 项针对性 CPU 检查通过，包含原有分页交接的两项回归；等待通过实机重叠验证后启动容量业务。 [验收边界](evidence/serve-asset-admission-20261127/retrieval-controls.json)

主、轻容量的验收驱动已接入真实项目资料检索。每档用一条 HTTPS 请求编码两段原始文档和两个问题，分别对照已验收的 1,024 维向量和检索排名。3 项 CPU 检查通过，包含文档与查询互换以及向量长度和非有限值反例。两档候选的实机结果仍待取得。 [检索对照](evidence/serve-asset-admission-20261127/retrieval-controls.json)

并发验收现在读取服务自身的嵌入和 VAD 健康状态。两者同时报告加载中时，必须仍能在原嵌入进程看到同一权重文件；请求结束时两者须就绪且各自持有权重。4 项 CPU 用例通过，覆盖已就绪、已降级、文件关闭和 PID 身份变化等反例。下一步由一次模型启动验证这条实机路径。 [观测器验证](evidence/serve-asset-admission-20261127/observer.json)

并发模型资产读取的完整 Release 构建已完成，1,104 个编译来源中仅模型资产读取实现有变化，构建日志零告警。定向驱动在发送 Live 请求前后检查同一进程打开的嵌入权重文件；CPU 确认可以识别错误文件、已关闭描述符和已退出进程。已准备一次模型启动、三个 HTTPS 请求的实机短验。 [构建与验证边界](evidence/serve-asset-admission-20261127/bounded-build.json)

资产读取修复已接到通过托管恢复短验的分页版本上。并发业务验收将从真实进程确认嵌入权重文件仍然打开时发送 Live 请求；CPU 上已区分打开的权重、不同文件和已退出的工作进程。下一步用该版本构建并实测。

rev580 已发行。模型重启与主网关故障切换后，官方 SDK 均从原向量库检索到上传文本，读回相同的文件和批次，五类列表的游标及跨客户 404 通过，独立 Chat 均答 42。生产服务保持 STOPPED，回退包已登记。每分钟 1 次的客户限额按预期返回 429，隔离验收客户使用每分钟 6 次读取。下一步完成并发加载模型资产的业务回归。 [发行回执](evidence/serve-voice-consent-pagination-20261127/delivery.json)

两个托管故障场景均通过。模型被终止后由原守护进程恢复；主网关致命退出后，守护进程完成一次探测并切到登记的回退包。两条路径都从原向量库读回上传文本，分页游标、跨客户 404 和独立 Chat 的 42 均正确。两次短验分别为 261.737 秒与 406.389 秒，各启动两代模型并释放所有端口。默认客户每分钟 1 次的 429 已保留；六次读取通过隔离实例的限额配置。下一步完成带回退包的发行。 [托管恢复记录](evidence/serve-voice-consent-pagination-20261127/managed.json)

托管回退短验出现 4 代控制器、0 次模型启动。实包复现中，验证两档容量历史耗时 15.446 秒，超过运行期 15 秒心跳期限。控制器现按进程复用已经核实的历史；每次模型授权仍校验包内容，两次复验分别为 0.593 秒和 0.579 秒。改动轻配置文件会被拒绝，新一代控制器重新验证历史。15 项 CPU 用例通过，下一步重封包并验证托管恢复。 [故障与校验记录](evidence/serve-voice-consent-pagination-20261127/controller-history.json)

主、轻两档模型已通过原生 HTTPS 读回相同的向量库、上传文件和文件批次，检索结果包含上传的原文。主配置的 16 个、轻配置的 11 个业务请求以及有界状态轮询验证了批处理、向量库、库文件、批次文件和语音授权分页，两档各拒绝两次跨客户访问。独立 Chat 两次均答 42。两份容量记录可逐字还原前版，后续封包验证包内合同。 [容量记录](evidence/serve-voice-consent-pagination-20261127/profiles.json)

主配置分页请求已覆盖，但上一轮 WebRTC 创建返回 VAD 权重工作进程不可用，关停后的向量文件状态为 failed。验收现在等待文件批次明确完成，并检查真实检索返回原文件 ID 和原文；增加有界轮询和失败时的运行配置留档。此前分页通过的记录保留。 [失败现场与验收边界](evidence/serve-voice-consent-pagination-20261127/ingestion-boundary.json)

官方 Node SDK 第一次构造上传表单会主动读取一次本地 data URL。原先记录的 12 次 SDK fetch 中，11 次经过原生 HTTPS，1 次是 SDK 本地探测。按实际请求地址修正了主、轻容量验收计数，同时保留主配置 15 次、轻配置 10 次业务请求的上限。 [计数复核](evidence/serve-voice-consent-pagination-20261127/sdk-request-count.json)

批处理和向量游标修复的两个公开检查均通过 65 组主机测试，随后在来源清单发现三个旧摘要。已对照实测引擎更新这三个摘要，1,394 个来源和 40 项反例通过。主、轻容量的 SDK 驱动会跨模型打开同一向量库、文件和批次，同时验证五类列表和客户隔离。两项 CPU 回归已通过。 [核对记录](evidence/serve-voice-consent-pagination-20261127/profile-contract.json)

空页修复已在真实模型和原生 HTTPS 入口通过。批处理和向量存储的空游标均为空字符串，语音授权空页保留 null，非空首尾 ID、跨客户 404 和独立 Chat 的 42 均通过。模型退出 0，三个端口已释放。设备默认仍为 rev578。 [实机记录](evidence/serve-voice-consent-pagination-20261127/device.json)

批处理及向量列表的声明回归已进入常规应用合同测试，覆盖空字符串、字段缺省和非法类型。 [游标验收](evidence/serve-voice-consent-pagination-20261127/empty-pages.json)

批处理、向量库、库文件和文件批次成员四个列表已修复空页游标。原生 TLS 下，官方 SDK 实测四个方法原先返回 null，修复后返回空字符串并结束分页，非空页仍返回真实首尾 ID。四项原生回归均先失败后通过。与固定上游对照，41 个可比较列表的游标类型和必填性均一致。下一步核对候选发行包。 [验证记录](evidence/serve-voice-consent-pagination-20261127/empty-pages.json)

语音授权列表的两份 OpenAPI 声明已补入可选、可为空的首尾游标。真实 HTTP 留档的两个游标与首尾记录一致，11 项定向测试通过。对照固定上游的 41 个可直接比较的列表响应，均已声明对应游标。下一步核对发行包内的声明。 [验证记录](evidence/serve-voice-consent-pagination-20261127/contract.json)

rev578 已发行。模型重启和主网关切换到注册回退包后，官方 SDK 都能按原 ID 读回缓存寿命为 12h、30m 的父子轮次。原子代理续答得到 578，新轮次继承 12h，独立 Chat 返回 42。隔离实例使用已验的 8192 输入额度；4096 额度下的拒绝保留为反例。生产期望状态为 STOPPED，13 项受保护状态通过核对。 [发行回执](evidence/serve-agent-turn-cache-20261127/delivery.json)

真实主、轻配置已从同一存储读回两个父轮次和两个子轮次。跨进程的资源和条目摘要逐项相同，两档各完成四次跨客户 404。主配置把后续会话缓存改为 12h，轻配置续用原子代理，基于首次查询的 rev576 回答 578；父子新轮次均收到 SSE 完成事件。两档各启动一次模型，独立 Chat 均答 42。容量记录已登记并验证可还原前版；下一步封包和托管故障接手。 [容量与交接回执](evidence/serve-agent-turn-cache-20261127/profiles.json)

已将上轮真实 SDK 业务留下的 18 个对象文件固定为验收输入，合计 61,088 字节。主配置将验证两个历史轮次并修改会话缓存设置，轻配置将读回相同对象并续用原子代理。两项 CPU 校验覆盖历史内容变化、错误归属、轮次 ID 复用和错误 TTL 等反例。下一步在同一 GPU 租约运行两种配置。 [历史对象清单](evidence/serve-agent-turn-cache-20261127/source-store.json)

Agent 轮次缓存已通过原生 TLS 与官方 Node SDK 7.47.0 短验。子代理从真实发行记录读出 576，下一轮沿用同一子代理得到 577。两轮的父子记录、委派启动检查点与子任务 SSE 分别记录 12h、30m；跨客户读取返回 404，独立 Chat 答 42。通过的场景启动一次模型，三处监听端口已释放。前两次启动分别发现夹具证书过期及子代理 12h 调用被 Chat 拒绝，已有单独记录。实际验证耗时 76.653 秒，覆盖寿命选择和持久记录。下一步是托管恢复与可回退发行。 [SDK 业务回执](evidence/serve-agent-turn-cache-20261127/sdk-business.json)

真实子代理已领取 12h 任务，原实现随后把 TTL 送进公开 Chat 解析器并收到 400。已把父轮次验证过的 Responses 策略作为内部模型调用的参数传入，子任务的领取记录使用同一策略。公开 Chat 仍限制为 30m。委派及 Chat 边界两项原生 CPU 回归通过；两次失败尝试均保留，模型退出码为 0，默认服务仍为 rev576。下一步重验同一官方 SDK 业务。 [失败与修复](evidence/serve-agent-turn-cache-20261127/agent-cache-dispatch.json)

已在 CPU 上复现两个辅助后端同时读取权重时，第二个请求立即返回工作进程不可用。共享读取槽现可等到前一个健康读取结束，继续执行时仍只有一个工作进程；请求超时或取消时不会启动新子进程，未回收的旧进程仍保留隔离。修复前两项回归失败，修复后 3 项及相关 9 项通过。真实并发 HTTP 与可回退发行待验。 [CPU 回执](evidence/serve-asset-admission-20261127/cpu.json)

设备已发行 rev576，生产期望状态为 STOPPED。两份由真实文件查询生成的 Responses 在模型重启和主网关故障切换后均可按原 ID 读回，输入附件引用与原回答一致。跨客户端、已删除文件和临时响应的读取均返回 404，两次恢复后的新 Chat 均答出 42。四次模型启动限于隔离验收，发行保留了 13 份客户与恢复记录。24 小时方案已预检，实跑由用户安排。 [发行回执](evidence/serve-request-defaults-20261127/delivery.json)

已核对两份已有的真实 Agent 会话记录。带关闭和恢复的流程产生四个父轮次，只有委派与追问的流程产生两个，两者均有两个子轮次。缓存短验脚本现只发起委派与追问；原有生命周期场景继续核对关闭、恢复。Node 语法检查通过，等待设备短验。 [夹具核查](evidence/serve-agent-turn-cache-20261127/cpu.json)

Agent 根轮次与子代理轮次现在返回启动时选定的提示缓存寿命。工具回填后仍可按原 ID 读回旧 TTL；子代理把显式 TTL 交给原生模型请求，并在领取任务时记录。旧记录没有选值、或子任务尚未开始时返回 null。两项针对性原生 CPU 用例、公开 schema、两项生成检查和 40 项审计变异已通过。真实 SDK 与设备发行待验。 [CPU 回执](evidence/serve-agent-turn-cache-20261127/cpu.json)

rev574 已合入主线。新的主、回退候选包已同时包含请求默认值、合同封包检查和租约监督器修复。两个包用自己的模块在独立 1 MiB tmpfs 写满后都发布了终态；托管回退包记录监控缺口，原工作进程正常结束。两套组合包已完成离线验证，设备发行仍为 rev574。[组合包回执](evidence/serve-request-defaults-20261127/combined-package.json)

六版官方 SDK 已通过原生 TLS 上传或读取 rev574 的真实发行记录，并在省略九项默认值时各自返回 574、读回保存的回答。显式流式且关闭保存也返回 574，完成后读取为 404。隔离主包完成 7 次生成，另有 12 次跨客户读取均为 404；包含租约修复的新发行仍待核验。[业务回执](evidence/serve-request-defaults-20261127/sdk-business.json)

新包在封装时逐项比对六份独立 schema 及 OpenAPI 内嵌副本，覆盖类型化默认值和改写后的引用。设备已发行 rev574；用其主、回退包试验，原包均通过，跨版本混用两种方向均被拒绝。新校验和默认值仍待下一次发行。[封包验证](evidence/serve-request-defaults-20261127/seal.json)

Responses 创建请求的九项默认值已写入稳定版和代理历史版 schema。Chat、视觉和 Completion 同步声明 `stop=null` 和 `logit_bias=null`。对照冻结 OpenAPI，8 项 Python 检查与 3 项原生 CPU 解析检查通过；保存的 Prompt 继续保留调用方的覆盖权。此项已验源码，发行包待同步。[对照回执](evidence/serve-request-defaults-20261127/cpu.json)

设备已发行 rev574，默认服务处于 STOPPED。主包和回退包均保留部署者的录音开关。网关切换与模型恢复后，两版 SDK 各自读回相同的 23 种事件，新 Chat 返回 42。默认关闭录音时，所有者和其他客户均收到 404。独立启用录音的托管实例恢复后，两版 SDK 读回与原件一致的 WAV，跨客户读取返回 404。首次误将关闭权限的 404 判为失败，原始回执已保留。 [发行回执](evidence/serve-sdk-method-matrix-20261127/delivery.json)

托管恢复已核对录音权限。默认主包切换到已登记回退包、回退包从模型退出恢复后，Python 2.8.1 和 Node 7.47.0 都读回同一份 23 项事件列表，录音所有者与其他客户均收到 404。单独启用录音的实例在模型恢复前后共四次读回同一份 2,620,472 字节 WAV，另一客户两次收到 404。三组新 Chat 都返回 42。 当前设备仍为 rev572，候选等待发行。 [托管回执](evidence/serve-sdk-method-matrix-20261127/recording-managed.json)

主、轻两档均以同一入口完成 WebRTC 建立与关闭、会话新建和接续、Chat 返回 42。每档各启动一次，模型退出码均为零，端口已释放。容量记录分别绑定此前同一引擎的六版客户端下载回执与已发行前驱，两档六个篡改反例均被拒绝。下一步验证主包、回退包与托管切换。 [资格回执](evidence/serve-sdk-method-matrix-20261127/recording-profiles.json)

容量资格核验已接入真实录音回执，逐项检查程序、入口、发行号、MTP 配置、六版 SDK、录音字节及跨客户拒绝。两档真实回执通过，18 个改变证据的反例全部被拒绝。下一步运行两档 WebRTC 和 Chat 生命周期短验，核对干净退出后封包。 [录音回执](evidence/serve-sdk-method-matrix-20261127/recording-device.json)

主配置开启 MTP，轻配置关闭 MTP。六个官方 SDK 分别经原生 TLS 下载同一份此前真机签发的双声道录音，12 次均返回原始 2,620,472 字节且 SHA-256 一致；两个跨客户请求均返回 404。两档还分别核对了直连 401 和 23 项事件目录。成功短验启动两次，生成请求为零。此前两次驱动失败分别发生于稀疏工作区缺文件和未签名的能力读取，合计另启动一次。默认 rev572 保持停止，下一步封包并验证托管恢复。 [设备回执](evidence/serve-sdk-method-matrix-20261127/recording-device.json)

候选引擎真实直连返回带 Bearer 认证挑战与请求 ID 的 401；同一实例经原生 TLS 提供事件目录，六个官方 SDK 均读回相同的 23 个事件类型。已对收到的错误与目录分别核对官方和项目 OpenAPI。启动一次，生成请求零条。下一步核验两种服务容量以及可回退的发行组合。 [设备回执](evidence/serve-sdk-method-matrix-20261127/foreground.json)
Live 录音下载在临时内存预算不足或对象控制器退避时返回 503 和一秒等待提示。预算释放后，同一录音返回原始 60 字节双声道 WAV；跨客户 404 和损坏数据的 503 都没有重试提示。六个 SDK 通过进程内传输回放原生报文，各自等待约一秒后读到相同字节。标准 OpenAPI 同时补齐语音分块传输和六个向量库操作的冲突声明。8 项原生 CPU 检查和 14 项协议测试通过。下一步核验原生入口与发行包。 [回执](evidence/serve-sdk-method-matrix-20261127/response-headers.json)

6 个官方 Python／Node SDK 已逐项核对 231 个方法、旧取消路径和认证错误，矩阵逐版本标明资源调用、旧路径和通用 HTTP。隔离的原生入口实际采集 232 个拒绝响应，六个 SDK 共解析 1386 次。直连引擎漏发 Bearer 认证挑战和标准 Webhook 事件类型接口漏列 401 均已修复；原版失败保留，三个写回测试通过。下一步验证直连 401 与六个 SDK 在原生 TLS 上读取真实事件目录。 [SDK 方法矩阵](SDK_METHOD_COMPATIBILITY.md)
设备已发行 rev572。主包和回退包都通过两代 Node SDK 的受管恢复短验：故障前后的已存工具调用、答案、事件与续读结果一致，跨客户读取返回 404，新 Chat 返回 42。准入前 429／503 允许 SDK 重试，上游已收到写请求但应答丢失时入口返回禁止重试提示。首次遗漏 VAD 的 WebRTC 503 与独立补验均已保留。默认服务处于 STOPPED，24 小时长稳与 NVML 不可用冷启动仅准备了计划。 [本次发行回执](evidence/serve-inference-http-errors-20261127/delivery.json)

已发行的 rev570 引擎通过新入口完成真实 TLS 工具调用、续答并返回 570。首轮 WebRTC 请求因测试启动参数遗漏 VAD 返回 503；按发行包实际参数补上 VAD 后，单独重验 WebRTC 成功建立会话并通过数据通道确认关闭。两轮各启动一次，补验没有重复生成请求。保留主、轻配置各自的原始资格，仅允许本次入口与两份经核对的既有资格回执组合。下一步封装并验证该发行组合。 [入口业务验收](evidence/serve-inference-http-errors-20261127/foreground.json)

准入前出现 429 或 503 时，客户端仍可按 Retry-After 重试；写请求已经转交而应答中断时，原生及可选 nginx 入口现在返回 X-Should-Retry: false。旧入口在该情形下把同一次 SDK 调用投递了两次。Python 2.8.1、3.55.1 与 Node 6.34.0、7.47.0 经两个入口共发出 56 个 HTTP 请求，24 个场景均只有一次后端提交。另验独立 TLS nginx 的错误追踪 ID 和 GET、POST 的区别。 [重试回执](evidence/serve-inference-http-errors-20261127/sdk-retries.json)

公开推理 HTTP 合同补上 9 个 POST 方法的 429、503 和可选 Retry-After。原生入口及可选 nginx 各在 CPU 对端上返回 18 个真实拒绝响应，封包内声明通过全部 36 例。实际套接字验证了明文与已握手 TLS 的提前 503、已开始的流以及握手失败四种边界。原有 241 个成功声明逐项一致。设备发行仍待新入口验证。 [请求与报文证据](evidence/serve-inference-http-errors-20261127/cpu.json)

rev570 已发行 Node SDK 工具回填和流式响应的版本兼容。6.34.0 和 7.47.0 可读取同一调用；模型与网关故障后，断点、归属和真实工具续答通过校验。主包与回退包内的标准 OpenAPI 均已校验 12 个流式方法、190 次事件匹配和 5 条真实工具 HTTP 交换。发行时模型启动零次，13 份受保护状态通过复核。 [发行回执](evidence/serve-node-sdk-presentation-20261127/delivery.json)

主配置开启 MTP，轻配置关闭 MTP；均从同一对象库恢复已签发的工具调用和答复。Node SDK 6.34.0 和 7.47.0 各自读到完整事件、相同的断点后缀和对应的函数名表示；两边均按原调用回填实际发行号 568，产生独立的成功续答。每套配置各启动一次模型，耗时分别为 40.039 和 35.148 秒。下一步验证封包、托管恢复与回退。 [容量配置验收](evidence/serve-node-sdk-presentation-20261127/profiles.json)

在移除原始声明和发行输入的 CPU 引擎测试包中，标准 OpenAPI 仍校验全部 12 个流式方法和 190 次事件匹配，包内声明修改后拒绝验证。Node SDK 6.34.0 和 7.47.0 各通过四次同客户读取和两次跨客户 404，复用了设备签发的函数调用、答复及断点后缀。该组未加载模型；生产候选主包与回退包仍待验。 [CPU 封包与读取回执](evidence/serve-node-sdk-presentation-20261127/portable-and-reader.json)

Node SDK 6.34.0 通过候选原生 TLS 实际发起 get_project_release，使用调用 ID 回填当前设备发行号 568，模型答复 568。7.47.0 断点读回同一项和终态；两端确认各自的函数名表示及缓存拼写，跨客户读取返回 404。共 1 次模型启动、2 次生成请求，耗时 31.76 秒。四版 Python SDK 回读亦通过。下一步完成服务包与发行验证。 [业务回执](evidence/serve-node-sdk-presentation-20261127/business.json)
Node 容量交接接入标准验收驱动。两代官方 SDK 在 CPU 上合计发出 26 个请求，独立客户的 8 次读取均为 404；两次回填沿用设备此前生成的不同续答，四种错误回执均被拒绝。主、轻配置的 v89 原记录都可从新格式逐字节还原。下一步用实际候选验证两套容量各自生成的新续答。 [CPU 交接回执](evidence/serve-node-sdk-presentation-20261127/profile-cpu.json)

修复 12 处 SSE 的 OpenAPI 标准响应类型，覆盖 11 个 HTTP 200 和 Agents 会话创建的 HTTP 201。Chat 与 Completions 同时声明流内错误，Speech 声明音频、用量终态与错误。逐处使用现有事件核对，共 190 次帧校验，已有 q4t 扩展继续可读。对 Node 请求额外保存原始 HTTP，核对工具回填、断点及跨客户端错误；此处使用已签发查询的 CPU 回放。完整声明生成检查通过。下一步在待发行服务包核对同一份声明，并完成 Node 的真实 TLS 验收。 [逐路由证据](evidence/serve-stream-media-20261127/routes.json)

修复 Node 客户端的 Responses 表示协商。原先 6.0.0 和 7.10.0 读取两条真实调用时均缺少函数名。现按 SDK 声明选择函数结束事件、MCP 错误类型及缓存值拼写，原生接入只向 Responses 转发有效版本。11 个官方 Node SDK 完成 99 次读取及 33 次跨客户拒绝，完整流与断点分别核对 2068 和 484 帧；两套 C++ 针对性用例和原生接入 6 个路由组合通过。下一步用候选原生 TLS 做真实工具回填，随后核对发行。 [CPU 记录](evidence/serve-node-sdk-presentation-20261127/cpu.json)
rev568 已发行旧 SDK 函数参数结束事件的函数名兼容，并随两份服务包提供可独立核验的压缩窗口和程序工具读取器。2.8.1 和 3.55.1 在模型恢复与网关接管后均读回原调用、完整事件和断点后缀，工具回填再答实际查到的 566，独立 Chat 答 42。登记时模型启动零次，13 项受保护状态通过复核。 [发行回执](evidence/serve-program-sdk-reader-20261127/delivery.json)

主配置开启 MTP，轻配置关闭 MTP；均从同一对象库恢复已签发的工具调用和答复。2.8.1 和 3.55.1 各自读到完整事件、相同的断点后缀和对应的函数名表示；两边均按原调用回填实际发行号 566，产生独立的成功续答。每套配置各启动一次模型，耗时分别为 39.326 和 36.182 秒。下一步验证封包、托管恢复与回退。 [容量配置验收](evidence/serve-program-sdk-reader-20261127/profiles.json)

Python SDK 2.8.1 通过原生 TLS 发起函数调用，在参数结束事件收到真实函数名，随后断点续读同一项。工具读取这台设备实际的默认修订，模型回填答 566；另一客户返回 404，3.55.1 读取同一事件时获得当前字段。一次模型启动，用时 32.533 秒。下一步将候选纳入可回退发行。 [设备短验](evidence/serve-program-sdk-reader-20261127/business.json)

函数流恢复验收现逐项核对模型生成的函数名、工具参数、输出下标、调用 ID、事件序号、断点后缀及回填答案。两版严格 SDK 的两组正确夹具和 24 个反例通过；两个现有容量配置以真实候选协议摘要模拟迁移，均能还原原有 v88 记录，缺少前驱的记录均被拒绝。下一步用真实 TLS 工具调用留下的同一对象库验证主、轻运行时。 [CPU 核验](evidence/serve-program-sdk-reader-20261127/profile-cpu.json)

服务封包器与验证命令两份实现已重新核对与固定源码摘要。审计工具检查 1394 个源码锚点和 40 个反例后未报错。下一步继续核验实际候选发行包。 [审计记录](evidence/serve-program-sdk-reader-20261127/packaged-readers.json)

新服务包可按所声明的 Responses 功能携带两个可选 Python 读取器，打包、独立哈希验证与引擎运行均无须安装 OpenAI SDK。四个官方版本（2.8.1、2.33.0、3.42.1、3.55.1）从封包独立导入，逐字段回读 7 份真实签发的压缩窗口，共 28 次 HTTP 回放。旧版与新版的 MCP 错误均保留原始类型。3 项封包用例及四版各 4 项客户端用例通过；改动或缺失的客户端文件只影响客户端核验。此项为 CPU 封包验收，实际默认包尚未发行这些读取器。 [封包验收](evidence/serve-program-sdk-reader-20261127/packaged-readers.json)

同一前台响应包含两个并列函数调用时，旧客户端的两个参数结束事件分别绑定到正确的函数名和项 ID，完整历史流与实时流逐字节一致。当前客户端收到原有的两个事件形状。候选已构建，1,104 个协议来源与构建记录一致；真实模型工具回填短验已排在 rev566 发行之后。 [并行调用验证](evidence/serve-program-sdk-reader-20261127/parallel.json)

修复 Responses 工具流对旧版 Python SDK 缺少函数名的问题。按相同输出位置和调用项 ID 补回，支持断点恰在参数结束事件之前。4 版严格客户端各读回同一批 4 条设备记录及 296 个完整事件，覆盖程序、函数、两个独立结果和跨客户拒绝；旧版使用项目返回类型，新版直接使用内置类型。另有 7 类损坏输入反例、3 项原生检查。下一步验证新生成的前台工具流并发行。 [兼容记录](evidence/serve-program-sdk-reader-20261127/cpu.json)
rev566 已发行独立压缩窗口的消息 ID、摘要位置和历史工具决定回填修复。官方 Python SDK 2.33.0 和 3.55.1 可用原始窗口续答。两档容量、模型进程恢复与网关接管后，私有工具窗口均回答 560，三个视频窗口均回答 Blue，两张图像分别回答 Blue 和 Red，新回复 ID 互异，跨客户回填均被拒绝。新签发视频和图像窗口均已实测。24 小时计划已预检，留给用户执行。[发行记录](evidence/serve-compact-inline-media-20261127/delivery.json)

主、轻两种真实配置分别重新启动模型并打开密封历史。两版 SDK 在每种配置下均答出版本号 560，三个视频窗口均答 Blue，两张图像分别答 Blue 和 Red。14 份回答的 ID 均不同，14 次跨客户提交均被拒绝。主配置用时 49.249 秒，轻配置用时 46.544 秒，各启动模型一次。下一步验证托管故障接管和可回退发行。 [主轻验收](evidence/serve-compact-inline-media-20261127/profiles.json)

两版官方 SDK 在本机回环服务上提交 7 类真实保存的窗口。模拟两种配置共 28 个请求，14 个合法续答、14 个跨客户拒绝均符合预期；另核对原有两份配置回执。15 项反例覆盖误报完成、颜色错配和配置信息混用。下一步用同一候选实测主、轻配置。 [验证记录](evidence/serve-compact-inline-media-20261127/handoff-driver.json)

同一候选完成 10 次真实模型请求。新签发的显式与自动分配 ID 的视频窗口均答 Blue，原失败窗口也答 Blue，工具历史答 560，两张新签发 PNG 各答出自己的颜色；4 次跨客户回填被拒绝。10 份成功响应通过本地与上游模式。一次启动用时 69.136 秒。42 项 CPU 用例通过。下一步是这份二进制的主轻配置与托管恢复。 [业务回执](evidence/serve-compact-inline-media-20261127/combined-business.json)

真实模型分别从两张不同的内联 PNG 新签发压缩窗口并续答，结果为 Blue 和 Red；两次跨客户回填均被拒绝。原始像素 URI 与保留项 ID 的摘要逐一核对，四份响应通过本地模式验证。一次模型启动，用时 39.172 秒。下一步接续主轻配置及可回退发行。 [业务回执](evidence/serve-compact-inline-media-20261127/business.json)

用真实 SDK 3.55.1 校验红、蓝两图的验收驱动。独立 PNG 解码逐像素检查主色，两份 HTTP 请求的指令和历史正文完全一致。篡改图像、允许跨客户读取及返回第三种颜色均会使验收失败。模型实机结果待 GPU 排期。 [夹具回执](evidence/serve-compact-inline-media-20261127/sdk-fixture.json)

修复 Responses 压缩把保留图像的 Base64 放入文本摘要提示的问题。原有独立压缩对 32 KiB 合成字段产生 33,337 字节提示，修复后为 577 字节；回填窗口长度均为 33,241 字节。实际 PNG 经原生密钥封装、重新打开后逐字节相同。3 项回归在原实现失败，修复后同组 40 项全部通过。后续使用红、蓝两张不同图像做真实 TLS 续答和跨客户检查。 [验收证据](evidence/serve-compact-inline-media-20261127/cpu.json)

原生续答现在仅在服务端已签发或解封非空摘要时增加固定背景说明。原故障窗口与旧版视频均答 Blue，工具窗口答 560，三次跨客户请求均被拒绝。38 项 CPU 用例通过。该次新签发在摘要生成阶段返回 502 compaction_refused，整组实机验收失败，默认仍为 rev564。下一步定位媒体摘要请求。 [分项验收](evidence/serve-compact-window-identities-20261127/signed-memory-guidance.json)

同一签名窗口在显式缓存、默认缓存及展开的助手历史下都复述相同的 421 个字符。两种背景呈现分别保留原视频并返回 Blue；另加追问仍复述。验收工具现要求回复和消息均正常完成，两版官方 SDK 各 7 组回放均能区分正确答案与截断、错误状态。下一步验证仅对真实压缩记忆启用的原生提示。 [对照回执](evidence/serve-compact-window-identities-20261127/video-memory-diagnostic.json)

已修正 R07 的设备状态。早期预检记录的相机和 jtop 占用已于 11 月 26 日清理。11 月 27 日复查两项均处于 inactive/disabled，风扇控制正常。NVML 不可用冷启动实测仍按用户决定暂缓。 [维护回执](evidence/serve-local-shell-20261126/delivery.json)

新签发的视频压缩窗口保留了原视频与问题。续答返回 incomplete，在 96 个输出 token 内逐字复述了摘要前 421 个字符。原生离线渲染确认视频帧相同，用户问题在摘要之后。主、轻配置对已签发窗口的通过记录仍有效；新窗口续答待修复。 [实机记录](evidence/serve-compact-window-identities-20261127/fresh-video-continuation.json)

主、轻两种真实配置分别重新启动模型并打开密封历史。两版 SDK 在每种配置下均答出版本号 560，视频续答为 Blue。6 份回答都由新请求生成，6 次跨客户提交均被拒绝。主配置用时 43.749 秒，轻配置用时 38.74 秒，各启动模型一次。下一步验证托管故障接管和可回退发行。 [主轻验收](evidence/serve-compact-window-identities-20261127/profiles.json)

README 增加官方 Python SDK 压缩并继续对话的可运行示例。客户端可以直接读取压缩窗口 JSON，原样保留输入消息、媒体和既有工具决定；另给出严格字段校验入口。2.33.0 与 3.55.1 均以真实 SDK 重放既有 HTTP 正文，验证完整窗口、新问题位置及续答内容。接续主轻配置实机验收。 [示例验证](evidence/serve-compact-window-identities-20261127/sdk-example.json)

新增跨进程压缩窗口验收驱动。两版真实 Python SDK 通过回环 HTTP 重放此前签发的工具和视频窗口，主、轻两组夹具共完成 6 次续答和 6 次跨客户拒绝；另以 11 个反例检查输入替换、响应复用、读者版本及前代发行记录。源库 24 个文件逐一校验。夹具复用已捕获的模型正文，接下来由主、轻配置实机生成新回答。 [驱动回执](evidence/serve-compact-window-identities-20261127/handoff-driver.json)

两版官方 Python SDK（2.33.0、3.55.1）分别回填此前触发 HTTP 400 的同一份工具拒绝历史，均通过原生 TLS 得到版本号 560，历史工具调用没有重复。2.33.0 另行签发新窗口并续答 560；3.55.1 回填此前签发的视频窗口答出 Blue。4 次跨客户回填均被拒绝。一次模型启动，5 次成功生成，耗时 59.144 秒。当前候选的新视频压缩、主轻配置恢复及发行待验。 [业务回执](evidence/serve-compact-window-identities-20261127/business.json)

修复压缩窗口中已处理的 MCP 审批被重新排入执行队列的问题。真实模型已签发的窗口此前在续答时返回 400；相同窗口的两种 SDK 表示现在均恢复出同一份含版本 560 的摘要，历史拒绝不会触发工具调度。另以真实回环 MCP 工具验证已批准调用只执行一次。窗口之后新提交的审批仍需工具声明，跨客户和篡改前缀仍被拒绝。前轮两次摘要拒答单独保留。 正在通过 TLS 续答。[故障回放](evidence/serve-compact-window-identities-20261127/sealed-approval.json)

修复压缩摘要在回填时排到最新问题之后的错误。实际工具拒绝历史的 CPU 对照显示，原来的问题和摘要位于下标 5、6，修复后为 6、5；六个原始保留项的 ID 相同。独立摘要仅处理需要替换的历史前缀。完整拒答、输出额度耗尽和格式错误分别处理，模型未生成有效摘要时 Agent 仍可提交下一回合。37 个压缩检查、两个 Agent 检查及诊断投影检查通过。 正在复验原始发行清单与视频。[定向回执](evidence/serve-compact-window-identities-20261127/chronology.json)

实际归档视频通过独立原生 TLS 验收。官方 Python SDK 3.55.1 读回带原附件 ID 和内容的加密压缩窗口，原样回填后模型答出末帧为蓝色。两份 HTTP 正文均通过官方与本地模式校验。一次模型启动、两次生成，用时 44.742 秒。 含工具拒绝的原始摘要请求仍待解决。[实机视频记录](evidence/serve-compact-window-identities-20261127/video-business.json)

包含实际工具拒绝历史和重复发行清单的独立压缩在原生 TLS 下两次返回 502。384 token 时摘要耗尽预算；同一模型和输入在 1024 token 时产生显式拒答。两次各启动一代模型，源客户记录和设备默认包均未改变。原请求没有签发压缩窗口，视频项也尚未触达。 下一步独立检查真实视频和项目发行记录。[两次原始结果](evidence/serve-compact-window-identities-20261127/business-failures.json)

已新增可重复的原生执行回归，覆盖文件解析、独立压缩、窗口返回和原样续答。同一用例在修复前因返回的文件被换成文本而失败，候选通过。[回归记录](evidence/serve-compact-window-identities-20261127/files.json)

Node SDK 7.47.0 的高层 compact 可完整读取真实 MCP 与视频压缩窗口。其返回声明使用输出项数组，TypeScript 5.9.3 严格编译时无法直接传回 create。按可回填输入声明窗口后，无需类型断言即可编译，实际 HTTP 续答请求的每个输入字段都与原窗口一致。 设备短验使用 Python 严格资源类型。[Node 复核](evidence/serve-compact-window-identities-20261127/node-sdk.json)

又复核了三条已删除源文件的真实记录。文本上传、带 QuickDraw 区域的视频和带编辑列表的视频均按原消息 ID 从所属客户的快照准备，独立压缩与回填后逐项得到相同的文本或视频帧。原始持久记录摘要一致。 下一步核对 TLS 上的真实模型回答。[快照复核](evidence/serve-compact-window-identities-20261127/file-snapshots.json)

修复附件压缩时误用模型内部输入的问题。原实现将文本附件换成提取的文本，对真实视频附件则在帧类型校验处返回 400。候选在公开窗口与加密状态里保留原始文件项，模型续答继续使用已准备的文本或视频帧。两份文件原样回填后，内部输入和压缩前一致，摘要提示不含内联文件编码。6 项定向检查通过。 下一步由真实模型回答归档视频末帧的颜色。[原生验证](evidence/serve-compact-window-identities-20261127/files.json)

双方 Python SDK 均可使用项目提供的 CompactWindow 类型严格读取完整压缩窗口。直接指定 cast_to 或对原始响应严格建模均逐字段保留 7 项，缺少用户消息 ID 或状态的反例均被拒绝。此类型只由 Python 客户端导入。 下一步验证真实 TLS 回填。[严格客户端](evidence/serve-compact-window-identities-20261127/typed-client.json)

压缩窗口已按 Python SDK 版本返回 MCP 拒绝错误。2.33.0 收到可无损还原的 JSON 字符串，3.55.1 收到结构化对象。两种窗口均通过项目合同，同一客户原样重放可恢复摘要；另一客户和修改过的决定均被拒绝。旧版只在加密窗口之前还原该字符串。两个 SDK 目前剩下相同的用户消息严格类型限制。 下一步进行双版本 TLS 续答。[定向验证](evidence/serve-compact-window-identities-20261127/mcp-replay.json)

Python 2.33.0 和 3.55.1 均可使用官方高层入口的 `responses.with_raw_response.compact(...).http_response.json()` 直接读取完整窗口。两版返回的 HTTP 字节均与各自的原生记录相同；显式 `.parse()` 仍有前述类型限制。7 项错误窗口反例被拒绝。 下一步从真实模型的摘要恢复发行版本号。[验证记录](evidence/serve-compact-window-identities-20261127/sdk-raw.json)

独立压缩现在保留用户、系统和开发者消息的原始 ID。使用真实 MCP 拒绝记录和固定摘要做 CPU 验证，7 项窗口通过官方 HTTP 与本地合同，同一客户原样回填可准备续答，换客户无法解封。9 项定向检查通过。Python 2.33.0、3.55.1 的高层严格接口仍拒绝用户消息，通用 POST 可完整读回。待验是真实模型压缩后续答。[定向验证](evidence/serve-compact-window-identities-20261127/cpu.json)

rev564 已发行 Responses MCP 拒绝结果的客户端兼容修复。批准调用只读取一次项目文档，拒绝调用保留完整错误。主、轻配置以及模型恢复和网关接管后，2.8.1 与 3.55.1 均能取回各自相同的实收正文、事件和游标后缀。两次托管故障后的独立 Chat 均返回 42，登记时模型启动零次，13 项客户和恢复状态摘要一致。[发行记录](evidence/serve-mcp-error-sdk-20261127/delivery.json)

主、轻两个配置分别启动一次模型。两版严格 SDK 在两个配置上读取相同的批准和拒绝，完整 GET 字节、事件及游标后缀与首次真实业务一致；两个容量记录可还原已发行前驱。下一步验收托管故障与回退包。[容量验收](evidence/serve-mcp-error-sdk-20261127/profiles.json)

MCP 配置交接驱动已在两个独立原生 HTTP 进程上复核原批准和拒绝，八项反例均被拒绝。另验证较早 Python SDK 的公开通用传输入口可读取原程序化工具及游标，保留其高层严格类型失败。下一步以已发行的缓存兼容版本为前驱验收主、轻配置。[交接驱动](evidence/serve-mcp-error-sdk-20261127/handoff-driver.json)

原生 TLS 下，Python 2.8.1 严格客户端批准读取项目文档，并用另一次审批拒绝同一工具。实际只读取文档一次。旧客户端完整收下拒绝结果的 38 个事件，3.55.1 读回原响应、错误对象和相同事件，两侧均从第 6 号游标续读 31 个事件。四次跨客户读取均返回 404。模型启动一次，用时 53.7 秒；下一步验证配置和托管恢复。[业务短验](evidence/serve-mcp-error-sdk-20261127/business.json)

MCP 真实业务短验的客户端驱动已就绪，保留原始 HTTP 正文。三个严格 SDK 均从被拒绝调用的第 6 号事件续读剩余 31 个事件，跨客户读取批准和拒绝各返回 404。完整引擎和原生入口已构建，下一步用真实模型验证批准读取项目文档、拒绝不执行工具及流式恢复。[短验驱动回执](evidence/serve-mcp-error-sdk-20261127/business-driver.json)

旧版 Python SDK 2.8.1 严格模式已可读取实际被拒绝的 MCP 调用，并完整回放 38 个事件。错误正文中的代码和消息可逐字段还原。3.42.1、3.55.1 仍收到结构化错误，三个版本也都能读取成功调用的 54 个事件。原生新建事件与落盘记录保持对象形式。程序化工具的旧版客户端兼容和真实 TLS 发行验收仍待推进。[CPU 验证](evidence/serve-mcp-error-sdk-20261127/cpu.json)

定位 PR #179 主机检查中录音取消后偶发的首次下载 503。对象存储启动期间取消操作会进入既定退避；验收现在逐次校验退避响应的完整 JSON 错误码，并要求恢复后返回 404 object_not_found。8 次受控交错均覆盖退避并通过，音频成功返回、其他错误、错误的 404、永久退避和夹带尾随内容五类反例全部失败。此次只修改测试，发行程序身份未变。接续远端检查及合入。 [验证回执](evidence/serve-response-cache-retention-20261127/recording-privacy-ci.json)

rev562 已发行 Responses 缓存驻留字段的官方 SDK 兼容修复。2.8.1 与 3.55.1 可以交替创建并读取响应及事件历史；旧版使用连字符、当前版使用下划线。主轻配置、模型恢复和网关接管均完成真实发行记录查询及独立 Chat，登记时启动模型零次，13 项受保护状态保持一致。[发行记录](evidence/serve-response-cache-retention-20261127/delivery.json)

主、轻两个配置分别启动一次模型。两侧用不同版本 SDK 重新打开已封存的两个响应，并各自查询发行记录。轻配置用新版客户端接过主配置由旧版创建的响应，核对了完整正文和事件历史。两个容量记录均可还原各自的已发行前驱。下一步验证托管故障后的相同交接。[容量验收](evidence/serve-response-cache-retention-20261127/profiles.json)

三版严格 Python SDK 读取了五份真实工具响应。普通函数的 JSON、成功 MCP 的 JSON 和 SSE 均通过。原普通函数是未开启流的后台请求，重放按合同返回 400。2.8.1 在失败 MCP 的错误对象和程序化工具类型上仍无法解析。3.42.1、3.55.1 均通过相应 JSON 和 SSE。旧版错误字段保留全部内容转为 JSON 字符串后，独立 SDK 实验可读回原错误和 38 个事件，原生实现待补。[工具兼容检查](evidence/serve-response-cache-retention-20261127/tool-sdk-audit.json)

缓存兼容容量驱动已完整走过两次独立启动的 CPU HTTP 服务。两侧使用真实的两个 SDK 和已保存的模型响应；新版客户端在第二个进程内读回第一侧新增的响应，正文与事件摘要一致。四个更改归属、事件或交接信息的反例均被拒绝。新回答由测试夹具固定返回 560，后续仍需设备模型回答。[CPU HTTP 回执](evidence/serve-response-cache-retention-20261127/capacity-http-fixture.json)

缓存兼容修复的容量交接驱动已接入主、轻配置入口。离线核对了两份真实 TLS 回答和 8 份存储文件。两份已验 v84 配置都能从候选记录逐字节还原，六次错误迁移被拒绝，12 项定向 CPU 检查通过。严格 SDK 对同一个完成时间分别返回整数和浮点数，驱动先与原始 GET 的数值核对再比对事件。下一步用两个设备配置交接同一响应。[验证记录](evidence/serve-response-cache-retention-20261127/handoff-driver.json)

原生 TLS 网关用一次模型启动完成严格客户端验收，用时 41.4 秒。旧版客户端读到了原先报错的历史响应。新旧客户端分别查询发行记录，各自回答 558；互换客户端后，GET 正文和 SSE 事件仅缓存驻留字段的拼写不同。旧版和新版异步客户端还在正文中段关闭连接，分别从同一游标取回 18 个后续事件。七次跨客户读取均返回 404。默认服务保持停止。下一步验证发行包交接。[业务验收](evidence/serve-response-cache-retention-20261127/business.json)

官方 AsyncOpenAI 2.8.1、3.42.1 和 3.55.1 严格模式均在两份真实历史回答的正文中段关闭了流。每次创建新客户端，使用原游标分别收回 14 和 18 个事件，逐片拼回原文。高级接口取得相同终态，其他客户从同一游标读取均返回 404。此次使用 CPU 回放服务。[异步验收](evidence/serve-response-cache-retention-20261127/async-cursor.json)

Responses 已按客户端版本处理缓存驻留字段。Python SDK 2.8.1 严格模式可读取原先解析失败的历史响应；2.8.1、3.42.1、3.55.1 的默认与严格模式共六组均可交给 Node 续读。五份新响应跨版本创建、重启后读取，落盘记录的 SHA-256 全部一致。CPU 验证已完成，原生 TLS 真实模型和发行待验。[CPU 验证](evidence/serve-response-cache-retention-20261127/cpu.json)

rev560 已发行双轨 QuickTime 视频的复制绘制模式。真实文件上传、相反层序的内联视频和删除源文件后的流式续问均已验证。主轻配置、模型故障和网关接管时均核对了原响应、首尾画面及逐片文本。原片首次拒答仍保留。登记时启动模型零次，13 份受保护状态已核对。[发行记录](evidence/serve-video-layer-composition-20261127/delivery.json)

主配置 43.4 秒，轻配置 38.4 秒。两次均从同一已删源文件的冻结输入继续，模型辨认出首帧左下为红色、末帧右下为黑色。轻配置的 Node SDK 从主配置 Python 记录的游标 11 恢复，读到原来余下的 12 个事件。两次独立 Chat 均答 42。两份新记录可精确还原前驱。下一步验收托管恢复。[配置记录](evidence/serve-video-layer-composition-20261127/profiles.json)

两份真实成功响应通过原生 CPU HTTP 服务交给官方 SDK。Node 7.47.0 从 Python 提供的游标 14 和 17 分别读到余下 14 和 18 个事件；重启测试服务后得到相同正文，越界游标返回 400，其他客户读取返回 404。Python 三个版本的六种配置中五种通过。2.8.1 严格模式在 GET 解析时报缓存枚举错误，已保存三份原始响应的定位证据。下一步修复旧客户端，并在真实主轻配置和托管恢复中验证游标交接。[兼容记录](evidence/serve-video-layer-composition-20261127/sdk-cursor.json)

原生 TLS 与真实模型完成双轨文件上传、相反层序的内联输入以及删除上传后的 SSE 历史续问。首次未改动的原片触发模型拒答并已单独保留。首对源帧相同的对照短验 1 次模型启动，用时 43.8 秒。两份独立快照的 12 个 PNG 与独立参照一致。模型按层序辨认出首帧左下角的红色和蓝色，三份持久响应通过两套合同。下一步验证容量与故障切换。[业务记录](evidence/serve-video-layer-composition-20261127/business.json)

首次双轨 TLS 短验用时 40.7 秒。已从真实存储复核六份 PNG 与参照一致；模型在首问返回类型为 refusal 的回答。首个视觉分组内左上角从红变绿，是否导致拒答尚未证实。已构造对照，仅让较长轨道的第二个画面重复第一帧，其余像素、时间、层序、问法和模型设置保持一致。两种层序的 12 个输出均与单轨合成参照相同。验收客户端现显式报告模型拒答，并使用 SDK 的协议字段名保存结构化响应，已用原失败和三份历史成功响应复核。[原失败](evidence/serve-video-layer-composition-20261127/first-business-attempt.json) · [对照输入](evidence/serve-video-layer-composition-20261127/paired-business-controls.json)

主、轻配置的多轨视频交接驱动已接入。它按响应 ID 核对删除源文件前后的历史输入，要求新续问辨认首帧和末帧，并检查 SSE 文本逐片重组后与持久响应一致。两段历史真实流共 83 个事件通过复核，14 个流反例被拒绝。两份相反层序的原片经隔离解码，15 个轨道、时间、额度或快照反例均被拒绝；13 项交接及相邻迁移检查通过。候选程序和网关已构建，后续用真实模型验收。[交接回执](evidence/serve-video-layer-composition-20261127/handoff-driver.json)

多轨视频的 SDK 验收已准备两份遮挡顺序相反的原片。默认采样下，两片各六帧与独立单轨合成参照逐像素一致，首帧左下象限分别为红色和蓝色。业务驱动将通过原生 TLS 核对上传、内联输入、删除原文件后的 SSE 续问、历史资源及冻结 PNG。GPU 模型结果待验，预算为一次启动、四次生成、340 秒。[验收输入](evidence/serve-video-layer-composition-20261127/business-controls.json)

同时启用的 QuickTime 视频轨道现可按原时间和有符号层级合成。隔离 CPU 解码器处理三个真实双轨 H.264 文件，12 个采样帧的 RGB、尺寸和时间全部与独立参照一致，包含换层遮挡和短轨结束后的画面。两条单轨对照的 PNG 字节一致，192 组旧投影结果一致。52 项针对性 CPU 检查通过，覆盖冻结快照离线重放、两份文件共用解码预算以及少一帧或一个像素时返回 413。目前已验收复制绘制模式。后续验证真实 TLS 视频问答、历史续问及发行交接；其他绘制模式和透明度仍待实现。[验证回执](evidence/serve-video-layer-composition-20261127/composition.json)

视频元数据读取器现可枚举启用轨道，保留轨道 ID、替代组、每轨时长、变换、显示尺寸，并按有符号层级给出绘制顺序。两项原生 CPU 用例通过，26 份容器的 52 次旧选择接口对照一致。合成像素和冻结快照仍待实现。[读取器验收](evidence/serve-video-layer-composition-20261127/reader.json)

两条均启用、均未加入替代组的视频轨道目前返回 HTTP 400。已用同一份 H.264 源构造并排、前轨遮挡和后轨遮挡三例，两条轨单独解码都成功。对每例保留四个时间点的 RGB 参照，包括较短轨道结束后的画面。下一步实现共同影片坐标中的图层合成、时序及快照回读。[复现记录](evidence/serve-video-layer-composition-20261127/baseline.json)

rev558 已发行 ChatKit 中断消息重试修复。原用户输入尚未独立发布、上传文件已删除时，仍可从同一客户和线程的原快照恢复。主轻配置、模型退出和网关接管均验证了原取消记录、替换回答、两种客户端列表及独立 Chat。发行时启动模型零次，13 份受保护状态已核对。[发行记录](evidence/serve-chatkit-interrupted-retry-20261127/delivery.json)

主配置在发布文档首段回答处断开并删除源文件；轻配置用新用户凭据恢复原取消记录、浏览器消息和冻结快照，重试取得 556。两种列表只保留原用户消息和替换回答，原取消记录摘要一致，跨客户和跨用户访问均为 404。两个配置分别用时 40.0 秒和 37.0 秒。下一步验证模型退出与网关接管。[配置记录](evidence/serve-chatkit-interrupted-retry-20261127/profiles.json)

官方 Python SDK 3.55.1 已在原生 TLS 入口按正序和倒序各读取两页，四条消息的 ID 和内容对齐 Node 客户端，旧回答已退出列表，删除的源文件和另一个客户的查询均返回 404。此次读取复用中断重试短验的同一进程，新增模型启动、生成请求均为零。下一步验证主轻配置与故障后的接管。[Python 客户端验收](evidence/serve-chatkit-interrupted-retry-20261127/python-native.json)

真实 ChatKit 用户上传项目发布记录、在回答中断开连接并删除上传文件，随后用新会话凭据重试原消息。中断时独立输入项确实缺失；重试按原输入 ID 从同一快照读回，模型答出 556。原取消记录摘要一致，跨客户读取为 404，后续回答和独立 Chat 均为 42。一次模型启动，用时 40.5 秒。容量及故障切换待验。[原生 TLS 验收](evidence/serve-chatkit-interrupted-retry-20261127/business.json)

Python SDK 3.55.1 现可独立核对重试后的 ChatKit 消息列表。两组真实历史消息在模拟游标上传给官方严格类型解析器，验证了正序和倒序翻页，并拒绝重复页和损坏的消息类型。下一步在同一原生 TLS 短验中核对四条真实消息、旧回答移除、已删除文件及跨客户 404。[客户端记录](evidence/serve-chatkit-interrupted-retry-20261127/python-client.json)

ChatKit 交接驱动现保存管理端、浏览器分页的原始响应和解析后的 SSE 事件。两段历史业务流的 90 个事件和 4 个列表项通过对应协议验证，缺少消息体的完成事件被拒绝。两份设备已验 v82 记录均可从演练 v83 逐字节还原。真实中断重试的跨配置接管待设备验收。[验证记录](evidence/serve-chatkit-interrupted-retry-20261127/handoff-driver.json)

ChatKit 容量交接驱动会让主配置在真实发布文档的首段回答处中断并删除源文件，再由轻配置用新凭据重试同一消息。它核对原取消记录、输入项、冻结快照、替换回答、两种线程列表及租户隔离。10 项 CPU 检查通过；两份已验 v81 配置的离线演练均可从 v83 逐级还原，未将演练登记为发行资格。下一步在设备上验证真实交接及托管故障恢复。[驱动验证](evidence/serve-chatkit-interrupted-retry-20261127/handoff-driver.json)

真实断流会话中，被中断的用户消息保存在 Responses 记录里，独立输入项并未发布。原版重试返回 404。现在从当前客户、当前线程的原记录按 ID 和历史位置恢复，普通输入引用仍返回 404。5 项原生和 2 项合同检查通过。另一份过期附件的历史回放从原快照读回发布文档，移除测试副本中的独立输入项后仍可重试。下一步经原生 TLS 验证断流、删除上传源、立即重试和后续回答。[CPU 与原始失败](evidence/serve-chatkit-interrupted-retry-20261127/cpu.json)

rev556 已发行 QuickTime 定点轨道显示尺寸。含全画面裁剪的内联视频与无裁剪的上传文件取得相同画面；两类配置和两条托管故障路径均读回原响应，并在源文件已删除后继续回答视频内容。旧 v3 像素快照仍可回读。登记期间没有启动模型，13 份受保护状态通过核对。[发行记录](evidence/serve-video-track-grid-20261127/delivery.json)

主配置 42.4 秒，轻配置 44.1 秒。两次都读回相同的三份视频响应，在源文件已删除的情况下从原上传继续回答右侧两个象限的颜色；轻配置也按相同 ID 和字节恢复主配置的新回答。下一步验证模型退出与网关接管。[配置记录](evidence/serve-video-track-grid-20261127/profiles.json)

原生 TLS 与真实模型完成无裁剪文件上传、全画面裁剪内联视频及删除文件后的历史续问。1 次模型启动，用时 43.4 秒。两份独立持久化资源都保留 96.5×48 的轨道声明、97×48 的输出和四帧相同的 PNG 与时标；按原 ID 读回的三份响应逐项通过两套合同。下一步验证容量与故障切换。[业务记录](evidence/serve-video-track-grid-20261127/business.json)

视频容量交接现在逐个核对响应所引用的历史输入项、快照 ID、绑定摘要和实际源文件。已用先前真实 SDK 的上传、内联和删除后续问三份记录验证，八类反例均被拒绝，包括对调两份快照及把历史输入伪作本轮输入。定点轨道的同项检查已接入真实业务回执和复制后的对象库验收。[绑定核对记录](evidence/serve-video-track-grid-20261127/integrated.json)

原生能力发现新增回归检查，覆盖媒体与 MTP 各自开关的四种组合。四种组合均声明轨道定点宽高、像素中心取样、可选裁剪及 v8 转换，同时保留 v7 区域裁剪声明。文件能力、视频能力和 Responses 恢复声明三项定向检查通过。后续由真实服务请求复核。[发现合同检查](evidence/serve-video-track-grid-20261127/integrated.json)

已把程序续答和标准 shell 合入视频候选，在同一组源码上重新构建并运行 49 项 CPU 检查。10 份原视频的 30 个 RGB 样本、尺寸与时间数据和独立视频分支逐项相同。新增容量交接以已删除源文件的真实历史响应续问其余两个象限，同时核对原始 GET 字节、租户隔离与 SSE 终态。8 项驱动检查通过，两份实际 v81 配置均可由 v82 证据结构完整重建。真实模型视频续问与发行待验。[组合验证](evidence/serve-video-track-grid-20261127/integrated.json)

QuickTime 轨道宽高现按 16.16 原值应用于有裁剪和无裁剪的视频。10 份原视频共 30 个抽样帧，五对全画面裁剪前后的 RGB、尺寸、时间戳和时长逐一相同。49 项 CPU 回归通过，含 8 组独立有理数透视对照。另查明 1:2 像素比样例实际声明 64×64；新解码按声明取样，rev550 冻结的 128×128 原帧仍通过校验。下一步用原生 TLS 和真实模型验证上传、内联输入与删除源文件后的历史续问。[像素和回放记录](evidence/serve-video-track-grid-20261127/cpu.json)

rev554 已发行依赖前置结果的程序工具调用修复。同一父程序可保留两条历史分支，并按原调用查询第三份真实发行记录；重复续答会复用同一子调用 ID。主、轻配置和两条故障恢复路径均通过。登记时服务 STOPPED，13 份受保护记录保持一致。[发行记录](evidence/serve-program-forks-20261126/delivery.json)

主配置 45.8 秒，轻配置 41.0 秒。两次都读回同一父程序及两条原始分支，并从原调用继续查询 rev552。轻配置恢复主配置的第三条回复及输入页，重复续答的子调用身份一致。下一步验证托管故障恢复。[配置记录](evidence/serve-program-forks-20261126/profiles.json)

官方 Python SDK 通过原生 TLS，从同一程序分别查询 rev548 与 rev550 的真实发行记录。第二次工具调用的 ID 独立，同一结果重试复用了原调用 ID，错交给另一分支返回 400。两轮均返回各自版本的 219 项声明，已存响应与原始响应逐字节相同。独立 Chat 返回 720041。下一步交付已验收的运行时修复。[真实业务记录](evidence/serve-program-forks-20261126/business.json)

程序分支交接驱动会按原响应 ID 恢复两条历史查询，并从同一父程序发起第三次真实版本查询。七项 CPU 检查通过；用两份标准 shell 配置记录验证了前驱可逐字节还原，缺少历史证据或更改对外能力会被拒绝。真实业务和容量切换仍待运行。[驱动验证](evidence/serve-program-forks-20261126/handoff-driver.json)

追加的 QuickJS 反例发现，两个对象只有键顺序不同，程序仍可能据此发出不同的下一次调用。原先用于比较 JSON 结构的哈希会忽略键顺序。现用工作进程实际解析的 JSON 字节计算结果身份，16 项回归全部通过。真实 HTTP 短验改为使用此二进制。[失败与回归](evidence/serve-program-forks-20261126/vm-order.json)

同一个程序在两条续答中先收到不同的客户端结果，再调用第二个工具时，旧实现给两个调用分配了相同 ID。现在调用 ID 绑定程序实际消费过的有序结果，重复提交同一结果仍可复用。15 项 CPU 检查涵盖相同及不同参数、旧签封程序、跨分支拒绝和实际回环 MCP 调用。下一步验证原生 TLS 上的两条真实发行记录查询。[CPU 验证](evidence/serve-program-forks-20261126/cpu.json)

rev552 已发行标准 shell 的客户端本地执行协议。原程序收到与历史不同的真实命令结果后，主、轻配置及两条托管恢复路径均答出 exit=0 count=2，旧响应和输入页逐字节可读。登记时服务为 STOPPED，13 份受保护状态一致。[发行记录](evidence/serve-shell-history-20261126/delivery.json)

主配置 43.3 秒，轻配置 41.3 秒。两个配置都按原 ID 读回四个 shell 响应和两份输入页，HTTP 字节与首次业务一致。新文档命中两行，原程序接收真实回执，从 exit=1 count=0 变为 exit=0 count=2，轻配置还读回了主配置的新续答。下一步验证模型和网关故障恢复。[配置记录](evidence/serve-shell-history-20261126/profiles.json)

主配置读回六份历史 HTTP 资源后，向同一程序交回变化的真实命令结果，保存续答时返回 409。CPU 复现确认，原实现只按父调用计算终态项 ID。现按父调用、终态和实际输出计算 ID，原有调用归属与不可变记录校验保留。十项 CPU 检查通过，下一步用原始对象库复验这一分支。[失败与回归证据](evidence/serve-shell-history-20261126/fork-repair.json)

主、轻配置接管驱动已就绪。它从同一份已关闭对象库恢复四个响应与两份输入页，并在客户端私有文档副本加入两个匹配行，要求原程序重新返回退出码 0 和计数 2。五项 CPU 检查通过，覆盖误用原结果、输入页被替换和重复续答 ID。下一步在设备验证两个配置。[接管范围](evidence/serve-shell-history-20261126/profile-driver.json)

一次模型启动经原生 TLS 和官方 Python SDK 完成两个标准 shell 场景。客户端读出项目文档，模型续答 qwen4_exp；程序取得真实 grep 退出码 1 与计数 0，返回 exit=1 count=0。错误调用和父 ID 均返回 400，跨客户查询 404，独立 Chat 返回 720041。九份 HTTP 资源与 35 个流事件分别通过两套 schema。下一步进行容量接管与故障恢复验收。[业务记录](evidence/serve-shell-history-20261126/business.json)

标准 shell 的本地环境已接通直接调用与程序调用。每条命令有独立序号与增量、完成事件；旧程序按原归属恢复后取得退出码、超时及输出。九项 CPU 用例通过，六个命令事件和两个工具项事件分别通过官方与随包 schema，两套声明均拒绝缺少命令序号的反例。下一步用官方 SDK 经原生 TLS 读取真实项目文档。[合同验证](evidence/serve-shell-history-20261126/client-protocol.json)

标准 shell_call 及 shell_call_output 原先通过官方输入 schema 和客户状态解析后，在生成准备阶段返回 503。现可回放历史命令、环境、每条命令的 stdout、stderr、退出码或超时记录；截断会保留调用与结果的配对。6 项定向 CPU 检查通过。新请求的工具声明、真实生成、托管执行和发行为后续工作。[回归记录](evidence/serve-shell-history-20261126/history.json)

本机四项 CPU 用例通过，逐项校验客户端补丁版本的 16 种输出，以及旧版 shell 归属恢复与其他内联输入的存储边界。后续由公开 CI 复查。

PR #172 的公开 CI 在旧断言上失败，本机复现两项。现按 32 个 SDK 输入逐项检查对象存储访问，其中唯一需要读取归属记录的是旧版 shell 结果；能力清单逐一核对包含 local_shell_call 的 15 种输出。本机四项 CPU 检查全部通过，等待新提交的公开 CI。[复核记录](evidence/serve-local-shell-20261126/host-contracts.json)

rev550 已发行客户端补丁工具。主、轻配置与两条托管故障路径都能按原 ID 读回直接调用和程序调用的四个响应、两份输入页。原程序在恢复后能重新接收实际 ENOENT 并继续回答。停止状态下登记新包，13 份受保护状态通过核对。[发行记录](evidence/serve-client-patch-20261126/delivery.json)

主配置 43.0 秒，轻配置 40.3 秒。两个配置都按原 ID 读回四个补丁响应和两份输入页，HTTP 字节与首次业务一致。原程序接收新的实际失败回执并返回 failed ENOENT，轻配置还读回了主配置的新续答。下一步验证模型和网关故障恢复。[配置记录](evidence/serve-client-patch-20261126/profiles.json)

主、轻配置的补丁接管驱动已接入。驱动校验直接调用和程序调用的四个原响应及两份输入页，再从原待回填程序续答。5 项 CPU 用例通过，包括键文件保留、对象 ID 碰撞拒绝和历史 HTTP 内容篡改。设备配置验证待执行。

模型经官方 SDK 生成 JavaScript，程序请求删除客户端工作区内一个不存在的文件。实际系统调用返回 ENOENT；原程序收到 failed 与 ENOENT，模型读回相同结果。冒用程序 ID 返回 400，跨客户端返回 404。5 份 HTTP 资源通过双份 schema 校验，独立 Chat 正常。接下来复核主、轻配置接管原始记录。[设备记录](evidence/serve-client-patch-20261126/program.json)

Thor 上的模型经原生 TLS 发出补丁。官方 SDK 客户端按补丁实际创建架构记录，模型在续答中返回文件哈希前 12 位。错误调用 ID 返回 400，其他客户端读取返回 404。5 份 HTTP 资源和 36 个流事件均通过官方与随包 schema。下一步验证发行配置接管。[设备记录](evidence/serve-client-patch-20261126/business.json)

Responses 可流式返回完整的 apply_patch 操作，客户端回填成功或失败后可续答。程序工具经实际 QuickJS 子进程调用补丁，重开对象库后仍收到原失败原因。8 项 CPU 用例通过，覆盖截断、未完整的流、调用归属和无效操作。下一步用设备模型验证真实文件回执。[CPU 记录](evidence/serve-client-patch-20261126/direct.json)

此前合法的 apply_patch 历史无法进入下一轮。现可回放原操作、失败原因及省略输出的成功回执，按调用 ID 和工具类型匹配；截断保留成对的请求与结果。程序子调用的结果也须匹配原父项与工具类型。5 项直接相关 CPU 用例通过。新建工具声明、模型输出与真实业务仍待完成。[历史回放证据](evidence/serve-client-patch-20261126/history.json)

rev548 已发行本地 shell 工具的客户端调用、流事件和结果回填。模型恢复和主网关故障切换后，原响应与回填页可按原 ID 逐字节读回，新续答取回相同的架构名。历史选择器按官方格式显示。登记时模型启动为零，13 份受保护状态通过复核。按设备维护授权，jtop 和相机守护进程已停止并取消开机自启；清理后 NVML 正常采样，冷启动验收仍暂缓。[发行记录](evidence/serve-local-shell-20261126/delivery.json)

主配置 42.7 秒，轻配置 41.3 秒。两个配置均按原 ID 读回本地 shell 请求、结果和后续响应，HTTP 字节与首次业务一致。每次新续答均从历史中返回 qwen4_exp，跨客户 404，独立 Chat 返回 720041。下一步验证模型和网关故障恢复。[配置记录](evidence/serve-local-shell-20261126/profiles.json)

本机模型通过原生 TLS 和官方 SDK 发出 local_shell_call。客户端实际读取项目文档首行，使用旧 SDK 的单 ID 形式回填，模型答出 qwen4_exp；跨客户端查询返回 404，错误的调用 ID 返回 400。首次遗留的响应经原 ID 读回，只修正选择器；另一响应与输入页逐字节相同。下一步跨配置和进程故障复核。[设备记录](evidence/serve-local-shell-20261126/business.json)

真实模型首次本地 shell 读档和跨轮续答通过，但固定的官方 schema 拒绝直接回显 local_shell 选择器；同一问题影响历史 GET 和 3 种 SSE 生命周期事件。已在统一 HTTP 输出层将该选择器映射为 required 的单项 allowed_tools，保留原请求与存储值。8 项 C++ 回归通过，下一步用首次原 ID 和新的标准 SDK 请求短验。[原始失败与修正](evidence/serve-local-shell-20261126/choice-compatibility.json)

本地 shell 的接管驱动已接入主、轻配置。驱动校验原调用、回填输入页及后续响应的 HTTP 字节，并通过原响应 ID 开始新的续答。5 项有针对性的 CPU 用例通过，包含旧版 MCP 对象复制、历史摘要篡改和响应 ID 重用。实际跨配置恢复尚待验证。

本地 shell 的设备验收会按模型调用响应和回填响应各自的原 ID 读取完整资源，供后续接管逐字节复核。

本地 shell 已接入 Responses 的工具声明、选择、模型输出、流事件和客户端结果回填。服务保留条目 ID 与模型调用 ID；旧 SDK 省略 call_id 时可重用所属客户端的原记录。8 项定向 C++ 检查、Python 3.55.1 与 Node 7.47.0 HTTP 读回通过。真实模型业务、恢复和发行待验。[CPU 证据](evidence/serve-local-shell-20261126/cpu.json)

rev546 已发行 MCP 审批关联字段兼容。模型故障及网关切换回退包后仍按原 ID 读回 rev544 的批准与拒绝，响应与输入页保持相同字节。修改拒绝决定返回 409，跨客户端查询返回 404，独立 Chat 正常。登记时模型启动为零，13 份受保护状态通过复核。NVML 冷启动所需的相机与 jtop 维护窗口已由用户暂缓，两项服务继续运行。[发行记录](evidence/serve-mcp-approval-identifiers-20261126/delivery.json)

主配置 39.5 秒，轻配置 37.7 秒。两种配置都按原 ID 读回 rev544 的真实 MCP 批准与拒绝，响应与输入页的原始 HTTP 字节跨配置相同。修改拒绝决定返回 409，冲突关联返回 400，另一把 Key 获得 404。独立 Chat 均返回 720041。下一步验证模型和网关故障后的同一批对象。[配置记录](evidence/serve-mcp-approval-identifiers-20261126/profiles.json)

已用发行版 rev544 通过 TLS 和 Python SDK 3.55.1 生成两条 MCP 审批旧记录。原始对象仅有 approval_request_id，批准执行了一次资料读取，拒绝分支没有执行。已固定旧库 24 个文件及两个完整输入页的预期摘要，供主、轻配置和恢复验收按原 ID 独立读回。[旧记录来源](evidence/serve-mcp-approval-identifiers-20261126/legacy-source.json)

原生 TLS 通过 Python SDK 3.55.1 实际批准与拒绝两个 MCP 请求，批准分支从 docs/MODEL.md 读取一次并返回来源，拒绝分支没有执行，另一把 Key 读取原记录返回 404。两项决定均能按原审批 ID 和双字段读回，6 份回包通过官方及随包声明验证。1 次模型启动，共 53.7 秒。[业务记录](evidence/serve-mcp-approval-identifiers-20261126/business.json)

MCP 的新增关联名已纳入 HTTP 声明，固定 SDK 的来源哈希和判定独立保留。首版候选触发了 SDK 来源校验失败；修正后 647 条原生与 TypeScript 对照均一致，历史字段默认值检查、4 项原生回归、Python SDK 和重开旧对象均通过。[复核记录](evidence/serve-mcp-approval-identifiers-20261126/sdk-oracles.json)

已修复 MCP 审批响应的 HTTP 字段兼容。原生接口此前对同时提供一致 request_id 与 approval_request_id 的申请返回 400。候选保留 SDK 单字段输入，公共读取补全双字段，原存储对象无需改写；指向不同申请的输入返回 400，重用同一 ID 改变批准决定返回 409。3 项原生 CPU 回归、发布声明及官方 Python SDK 分页通过。实际 MCP 审批执行仍待候选短验。[CPU 证据](evidence/serve-mcp-approval-identifiers-20261126/cpu.json)

A02 聊天历史验收完成。已核对模板、模型输入、真实工具回填、多模态旧对象读回、独立回退和 PR #169 主线提交。[验收记录](evidence/serve-stored-content-parts-20261126/history-exit.json)

rev544 已发行会话创建和追加的原生压缩触发器。受控模型故障和网关接管后，原会话整页及密封项按同一 ID 读回，SHA-256 一致。仅凭密文续答得到 28617，另一把 Key 获得 404。登记时模型启动为零，13 份受保护状态通过复核。[发行记录](evidence/serve-conversation-compaction-20261126/delivery.json)

主配置用时 42.5 秒，轻量配置用时 47.3 秒。按原 ID 读回的会话整页和压缩对象摘要一致，只携带密文续答得到 28617。两种配置的独立 Chat 均返回 720041。下一步验证发布包和回退包。[配置记录](evidence/serve-conversation-compaction-20261126/profiles.json)

已将密封会话接入主、轻配置验收。接管方按原会话 ID 和摘要 ID 校验完整字节，单独将密文与问题送入模型，检查状态密钥仍可用于续答。下一步在同一 GPU 租约执行两种容量的实际读回。

Python SDK 3.55.1 经原生 TLS 完成会话创建压缩、追加压缩和续聊。两份密文可按原 ID 读取，非法中间触发器返回 400，整页不变；另一客户收到 404。模型只收到无答案的问题，从已压缩会话返回业务号 28617，独立 Chat 返回 720041。单次启动 42.4 秒，9 份客户端回包经官方与随包合同核对。下一步验证独立包接管同一会话。[设备记录](evidence/serve-conversation-compaction-20261126/business.json)

压缩第二次 HTTPS 创建收到模型拒答 502。三种普通 Chat 对照均从同一合成内容提取到 61432，私有诊断构建另一次创建返回 200，两次创建的自动 ID 不同。现将摘要任务明确写入用户轮，并完整保留原 JSON，拒答检查及事务边界继续生效。8 项针对性 CPU 用例通过，待发行构建重新验收创建、追加和续聊。[诊断记录](evidence/serve-conversation-compaction-20261126/prompt.json)

会话压缩首次 HTTPS 检查用时 31.0 秒，创建返回 502。当时的错误合并了推理、工具和拒答三种片段。已修正压缩器对推理片段的处理，只将最终文本交给状态密钥加密，工具及拒答仍报错。7 项 CPU 检查通过，实际密文解开后不含测试推理片段。原始 502 保留，下一步用同一业务请求短验。[失败与修正记录](evidence/serve-conversation-compaction-20261126/private-output.json)

Conversations 创建和追加接口此前遇到合法末项 compaction_trigger 会返回 503。候选复用现有模型压缩执行与准入，在同一事务中保存新输入和密封摘要。6 项 CPU 检查通过，包含原历史续读、真实加密回放、压缩时并发更新返回 409、另一客户隔离和旧独立压缩回归。下一步用固定 Python SDK 经原生 TLS 验证两次模型压缩和续聊。[源码和 CPU 记录](evidence/serve-conversation-compaction-20261126/cpu.json)

rev542 已发行多模态聊天历史读回。模型故障恢复及主网关故障切换到独立回退包后，原消息 ID、混排文本、图像顺序、视频时间和完整历史摘要一致；新请求识别出绿图，跨客户读取返回 404。发行时服务意图为 STOPPED，13 份受保护状态摘要一致。[发行记录](evidence/serve-stored-content-parts-20261126/delivery.json)

主配置用时 38.9 秒，轻量配置用时 35.7 秒。轻量配置按原 ID 读回混排文本、静态图像和两帧视频，整页 SHA-256 与主配置一致。两次新视觉请求均答出 Green，独立文本请求均返回 720041，跨客户读取均返回 404。下一步验证独立包故障接管。[配置记录](evidence/serve-stored-content-parts-20261126/profiles.json)

容量验收驱动现在用正式 SDK 按原 ID 核对完整存储页、三个消息 ID、倒序游标和另一客户 404，再执行新的视觉请求与独立 Chat。8 项针对性检查通过，包含历史摘要篡改、消息 ID 复用和错误颜色。下一步在同一 GPU 租约执行主、轻两种配置。

一次模型启动、两次生成的真实原生 HTTPS 短验历时 36.5 秒。模型从绿色静态图和蓝色两帧视频中识别出静态图为绿色。OpenAI SDK 按原 ID 读回完整的简写助手文本、三幅有序图像及视频原始时间，倒序游标与另一客户 404 正确，独立 Chat 回答 720041。整页通过官方和候选随包 schema。[业务回包](evidence/serve-stored-content-parts-20261126/business.json)

已按输入角色、模板 token、工具回填、多模态和存储回读逐项核对 A02。3 个固定 Python SDK 版本均读回 6 份旧记录，各有 4 份助手页通过严格校验。PNG、JPEG、GIF、WebP 的 12 种图像表示解码后与原件逐字节一致。[验收对照](SERVE_CHAT_HISTORY_ACCEPTANCE_2026-11-26.md)

旧版从三段文本“项目”“👋”“记录”只读回“👋”，空文本、图片简写和视频帧也返回不符合官方 schema 的历史。候选按原顺序返回文字和图片，将视频列为连续图像，并在 original_content_parts 保留原帧分组、时间和原始拼写。6 份旧对象重开及 6 份新对象均通过官方、本地和发行 OpenAPI 合同；原 ID、游标、其他客户 404、未认证 401 和旧存储摘要已核对。下一步是实际 HTTPS 视觉回读。[验证记录](evidence/serve-stored-content-parts-20261126/cpu.json)

rev540 已发行显式空助手历史支持。模型恢复及主网关故障切至独立回退包后，原空消息 ID、工具调用 ID 和完整历史摘要均一致；两边新调用均从真实发布记录得到 13，另一客户读取为 404。默认服务保持 STOPPED，13 份受保护状态摘要一致。[发行记录](evidence/serve-null-assistant-history-20261126/delivery.json)

主、轻配置分别用时 42.5 秒和 38.3 秒。轻配置用原 ID 读回主配置保存的空助手轮次，整页摘要一致，另一把 Key 收到 404；两边的新工具查询均流式答出 13。两份容量资格已核验，下一步验证独立主包和回退包。[配置记录](evidence/serve-null-assistant-history-20261126/profiles.json)

容量接续验收现核对原空消息 ID、完整历史摘要、原调用 ID 及跨客户 404，并要求接管后以新 ID 执行工具查询与流式续答。7 项驱动与旧回执检查通过，覆盖篡改历史、复用 ID、替换来源、错误终态及错误数据类型。下一步执行主、轻配置的真实接续。

真实 HTTPS 工具闭环已通过。空助手轮次之后，模型调用 lookup_release 读取 rev536，按原调用 ID 回填后流式答出 13；原历史读回保持 null，跨客户读取为 404，独立 Chat 答出 720041。一次模型启动耗时 39.862 秒。完整混合角色页符合官方 HTTP schema，固定 Python SDK 默认方式可读取；其严格模式可读取单条空助手，拒绝页内 user 角色。下一步验证双配置接续与独立回退。[业务记录](evidence/serve-null-assistant-history-20261126/business.json)

完整构建的预检程序复验了 42 组提示和 token ID。另有 12 个历史组合逐字节及逐 token 一致，覆盖 developer、推理别名、乱序工具回填，以及空助手轮次之前的图片或视频帧；10 项角色与历史原生用例通过。Python SDK 3.55.1 的严格历史类型只接受 assistant，已用该版本独立复现；官方 HTTP 类型可返回六种真实角色。下一步按实际角色分别核对 HTTPS 回读和工具续答。[构建与兼容记录](evidence/serve-null-assistant-history-20261126/full-build.json)

聊天历史中显式的 assistant.content=null 现在保留空轮次及已有推理内容。此前服务在预检返回 400。候选与独立 Jinja 模板、分词器在 21 个历史样例的两种模式下共 42 次逐字节及逐 token 相符，包含五项工具 JSON 包装。17 项输入形状与 7 项原生测试通过。下一步验证真实 HTTPS Chat、历史回读和工具续答。[验证记录](evidence/serve-null-assistant-history-20261126/cpu.json)
rev538 已发行资源压力降级修复。独立回退包在真实内核限流下完成主、轻、主三代 Chat；主包受控网关故障后，一次探测选中该回退包，原 Chat 和 Agent 摘要一致，真实工具回填后的回答为 13，新 Chat 回答 42。发布前后服务意图为 STOPPED，13 份受保护状态摘要一致。整机统一内存硬上限与冷启动组合仍待验。[发行记录](evidence/serve-reclaim-pressure-20261126/delivery.json)

独立资源域里的真实模型已完成主配置、轻配置、主配置三代切换，各完成一条 Chat 并回答 42。内核 high 事件从 147116 增至 150091；移除有界压力后，控制器沿用发行包的冷却、最短轻配置驻留和恢复窗口。历时 508.2 秒，已归还 GPU 租约并删除测试资源域。下一步核验可回退发布。[业务记录](evidence/serve-reclaim-pressure-20261126/business.json)

资源域的 memory.high 计数在相邻采样间持续增加时，现在能提出轻配置降级，并在计数继续增加时推迟升档。Thor 独立资源域实测 4.2 秒内有 502 次 high 事件，八个内存读数全部低于 64 MiB；原控制器未识别，新控制器在持续时间达标后识别。17 项针对性 CPU 与内核用例通过，历史适配包仍可按原摘要核验。下一步用真实服务验证降档和恢复。[内核记录](evidence/serve-reclaim-pressure-20261126/cpu.json)

rev536 已发行字典工具参数引用修复及四个可省略正文的更新入口。严格 Python 客户端按模型给出的版本读取两份真实发布记录，按原工具调用 ID 回填，流式得到受保护文件数 13。模型进程退出及网关故障切换至独立回退包后，原 Chat 和 Agent 的摘要一致，跨客户读取返回 404，独立 Chat 均答 42。发布保持 STOPPED，13 份客户与恢复状态摘要一致。[发行记录](evidence/serve-tool-map-references-20261126/delivery.json)

主、轻配置分别用时 42.523 秒和 38.928 秒。轻配置用原 ID 读回主配置保存的工具调用和 Agent，核对两个对象的内容摘要，再执行一次新的发布记录查询。两次流式回答均为 13，另一把 Key 读取均为 404。下一步验证独立封包后的模型与网关恢复。[配置记录](evidence/serve-tool-map-references-20261126/profiles.json)

双配置驱动将原始工具调用保存在 Chat 记录中，并把调用 ID 绑定到 Agent。接管方须读回原 Chat 正文、以空请求更新原 Agent，核对另一客户返回 404，再以新 ID 完成查询。十项相关 CPU 检查通过，覆盖替换原 ID、篡改来源、类型错误和流终态错误。

组合候选经原生 TLS 验证，模型实际调用 lookup_release，传入数字版本 534 和 532，客户端按原调用 ID 回填两份真实发布记录；严格 Python SDK 从 SSE 读回两个正文增量，最终答案为 13。四类空更新、跨客户隔离、旧配额错误和独立 Chat 同时通过。一次启动用时 43.524 秒，默认版本维持 rev534。下一步验证两个容量配置之间的接续和封包接管。[业务记录](evidence/serve-tool-map-references-20261126/business.json)

字典工具的设备短验已固定为两代实际发布记录。客户端将从模型给出的版本映射读取对应记录，按原调用 ID 回填，再核对流式回答中的受保护文件数。已通过的空更新会在同一候选和租约内复核。

非严格函数工具可用 additionalProperties 为字典值定义类型。此前生产预检接收客户端 schema，模型提示里的字典值引用却仍指向原根，五组输入有四组无法解析。候选按包装后的根重定位该引用，示例里的同名数据保留原值。修复后的模型提示与客户端在五组输入上的校验结果相同，四项原生工具历史回归通过。下一步验证模型实际调用、工具回填与最终回答。[预检与 K/V 参数记录](evidence/serve-tool-map-references-20261126/cpu.json)

原生 TLS 与双 API Key 验收用一次模型启动、43.879 秒。四类资源均能省略请求体和 Content-Type，也接受空的 JSON 请求及显式空对象。另一客户均为 404；null、损坏 JSON 为 400，错误媒体类型为 415。四个必填请求体入口仍返回 400。旧 Agent 会话保留原配额失败轮次，独立 Chat 回答 42。默认包保持原身份，下一步验证交付封包。[业务记录](evidence/serve-optional-resource-updates-20261126/https.json)

真实 TLS 验收驱动现直接复用已核验的配额失败会话副本。它检查空更新前后的业务字段、失败轮次 ID 与错误类别，并在同一模型进程中发出一条独立 Chat。这样可同时覆盖历史数据与新建资源；设备结果待实跑。

Agent、Agent 会话、环境模板和 webhook 端点现在允许省略更新请求体。原生入口和公开 OpenAPI 已同步，显式 null 和损坏 JSON 返回 400。用真实配额失败会话的 32 份持久化文件复验，所有者的空更新由 400 修正为 200，另一客户由 400 修正为 404，历史轮次和错误保留。五项原生定向检查及四条声明的可选性校验通过。下一步验证原生 TLS 接入与常规 Chat。[CPU 记录](evidence/serve-optional-resource-updates-20261126/cpu.json)

Agent 会话的原生配额失败已在 Python 2.8.1、3.42.1 和 3.55.1 默认与严格模式复核。2.8.1 缺少类型化 Agents 入口，使用参数化字典即可通过通用接口读回原会话、失败轮次和订阅。下一步继续验证剩余客户端和资源恢复组合。[客户端记录](SDK_STREAM_COMPATIBILITY.md)
rev534 已发行非矩形 QuickDraw 视频区域。主、轻配置和两个独立恢复包均能在删除上传文件后续问原视频；故障接管后返回原响应相同正文，随后补答此前未披露的右下角黄色。每个包核对 9 个原始 GET、21 个与持久记录配对的 SDK 回答和其中 15 个流序列。两个配置以原响应 ID 交接，嵌套文档中的区域视频也能逐帧还原。发布时服务意图保持 STOPPED，13 份客户与恢复状态摘要一致。轨道尺寸一致性和多轨合成仍待实现。[发行记录](evidence/serve-video-regions-20261126/delivery.json)

主、轻配置分别用时 48.362 秒和 49.277 秒。轻配置按主配置的原响应 ID 读回相同正文，在原视频文件已删除后补答右下黄色。另一客户读取为 404，两份记录均可还原 rev532 的原资格。下一步验证独立封包并保留回退。[配置记录](evidence/serve-video-regions-20261126/profiles.json)

真实 TLS 验收用时 49.267 秒。严格 SDK 上传的对角遮罩先只回答左上角红色，删除文件后又从同一历史回答出右下角黄色；同边框的互补输入通过流式回答识别右上绿、左下蓝。两份持久快照的 8 帧均与独立遮罩像素一致，已核对原始区域摘要。错误区域返回 400，跨客户读取返回 404，独立 Chat 答 42。下一步验证跨配置与封包恢复。[业务记录](evidence/serve-video-regions-20261126/business.json)

有效的 QuickDraw 非矩形视频在原程序返回 400。候选用扫描线反转点恢复任意区域，在原有轨道及影片坐标系内采样。七组原视频共 21 帧与独立遮罩逐像素一致，覆盖对角、孔洞、分离区域、交集、平移及单像素。35 项原生 CPU 检查通过，包括超过 32 KiB 的合法区域、无效闭合、旧矩形和透视输入。新快照绑定原始区域摘要，下一步验收真实 SDK 与历史续问。[像素与回归记录](evidence/serve-video-regions-20261126/cpu.json)
Thor 上，显式 32 MiB 的 CUDA 异步内存池在首条流占有 24 MiB 时，拒绝了第二条流的 24 MiB 分配。释放后保留的底层内存仍为 32 MiB，trim 后归零，另一条流能重新分配。独立的普通 CUDA 分配另成功写入 12 MiB，池内用量保持 24 MiB。两个早期驱动在调用 CUDA 前因导入路径退出；修正后的独占短验启动模型 0 次，七份发布及恢复记录摘要一致。下一步把池上限与现有申请字节配额、池外分配和真实压力恢复组合验证。[设备记录](evidence/serve-resource-charge-20261126/sized-pool.json)

rev532 已发行视频矩形裁剪和 Agent 失败事件的错误类别修复。自监护替换模型和主网关致命退出切至独立回退包后，原客户都能用原 ID 读到相同的回答，并从已删除源文件的冻结视频补答左下角颜色。两份封包的合同均通过 9 个原始 GET 正文及 21 个与原生持久化记录配对的严格 SDK 回答校验，其中 15 个回答核对了实际流事件序列。发行意图保持 STOPPED，13 份客户与恢复记录的哈希一致。后续继续处理非矩形区域、小数轨道尺寸和多轨合成。[发行记录](evidence/serve-video-clipping-20261126/delivery.json)

带 Agent 错误修复的主、轻配置各启动一次，分别用时 48.499 和 47.069 秒。轻配置从已删除的视频读回同一响应并补答左下角蓝色。原候选的证据单独保留，新的两份资格均可重建 rev530 前驱。下一步使用这对二进制封包验收进程退出后的接管。[配置回执](evidence/serve-video-clipping-20261126/repaired-profiles.json)

组合修复候选一次启动通过真实 SDK 裁剪视频与 Agent 配额恢复验收，两份持久视频快照的 8 帧均已逐像素复核。此前的独立模型退出及主网关接管通过，但对应旧二进制；旧包未发行。新候选正在按主、轻配置验证已删除文件的跨配置续问。[组合候选回执](evidence/serve-video-clipping-20261126/repaired-business.json)

修复候选用一次模型启动完成真实 TLS 验收（105.863 秒）。Node SDK 7.47.0 在同一 Agent 会话收到 202，随后收到与轮次查询一致的 rate_limit_exceeded，失败后会话回到 idle，其他客户查询返回 404。配额窗口恢复后，同一会话答出 42，三轮状态为成功、失败、成功。已安装的 rev530 仍需由修复封包替换。[设备回执](evidence/serve-responses-errors-20261126/agent-turn-http.json)

PR #160 的两次公开检查发现 Agent 轮次查询和失败事件给出的错误类别可能不同。订阅现在从该轮持久化的同一响应读取原始错误，再按 Agent 合同生成事件。现有回归的 12 种失败输入和拒绝输出后下一轮历史均通过。rev530 仍含此缺陷，修复版的真实 HTTP 待验。[回归记录](evidence/serve-responses-errors-20261126/agent-turn-events.json)

主、轻配置各启动一次模型，用时 48.449 和 47.551 秒。主配置只回答左上角红色即删除文件，轻配置用原 ID 读取了字节一致的回答，随后又识别出左下角蓝色和右侧黑色。原文件和另一客户均返回 404，两个封存资格可逐字节还原 rev530 前驱。三份实际 GET 通过官方和本地响应合同。下一步运行模型替换与独立回退包接管。[配置回执](evidence/serve-video-clipping-20261126/profiles.json)

主配置只要求模型回答视频左上角颜色，然后删除上传文件。轻配置须用原响应 ID 读取字节一致的资源，并补答原答案未披露的左下角颜色；原文件和其他客户均须读到 404。两侧另外验证互补裁剪、流式终态和普通 Chat。十项 CPU 正反例及源码清单检查通过，下一步运行两个配置。

同一提交的 push 在 36 分钟内通过全部检查。PR 作业在第 50 分钟被取消，倒数第二个保留策略用例当时只执行了 19 秒，最后一个用例未运行。host-contracts 总预算调整到 65 分钟，逐步时限及全部检查照旧。下一次干净执行验证总时限。[被取消的运行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/45744037467)

裁剪视频已通过一次真实 TLS 短验，用时 42.948 秒。上传视频只保留左半幅，模型读到左侧红、蓝和右侧黑色；另一段同码流内联视频只保留右半幅，流式回答读到右侧绿、黄和左侧黑色。删除原文件后按原回答续问，仍读到第一段的颜色。两份冻结快照的全部 PNG 已与独立像素遮罩逐点核对。输入计数 1018 与生成用量一致，另一客户读取为 404，错误区域返回 400，独立 Chat 答 42。下一步验证主、轻配置与独立封包接管。[业务回执](evidence/serve-video-clipping-20261126/business.json)

首次裁剪业务短验在 SDK 发请求之前停止。验收客户端导入了旧传输包名；已改用 OpenAI SDK 自带的传输工厂，并在同一解释器离线检查客户端创建。模型启动一次后正常清理，原失败记录保留。

已准备官方 Python SDK 的裁剪视频业务用例，覆盖真实上传、另一组矩形的流式回答、源文件删除后的续问、跨客户隔离和错误后 Chat。

旧解码器对五个含相同 H.264 像素的 QuickTime 对照文件返回相同画面，即使影片或轨道只允许显示左上角。候选在轨道和影片各自的坐标系应用矩形裁剪，保留原画布及时间，遮挡区输出黑色。14 个原生解码对照及 31 项 CPU 回归通过，覆盖逐像素结果、轨道尺寸、投影、预算和历史快照。真实 HTTP、封包尚待验收；非矩形区域、分数轨道尺寸与多轨合成仍待实现。[CPU 回执](evidence/serve-video-clipping-20261126/cpu.json)

三代 Python SDK 的流式完成辅助方法在失败终态统一抛出 RuntimeError。需从 response.failed 事件或按 ID 查询读取失败对象。相同终态在 Node 7.47.0 的 finalResponse() 中直接返回。三版 Python 默认及严格模式均验证游标 3 只收到序号 4、游标 4 无新事件；用已交付的有评分成功流对照，六种配置都取得完整正文。11 月 8 日的旧 CPU 成功夹具缺少 token 原始字节，原始严格校验失败另存，首个支持持久读取的版本已携带这些字节。[客户端对照](evidence/serve-responses-errors-20261126/python-aggregate.json)

rev530 已发行 Responses 失败分类、取消流序号和旧 Beta 工具输出修复。分别终止模型并触发主网关致命退出后，严格客户端均用原 ID 和游标读回相同的失败正文与终态，跨客户访问为 404，独立 Chat 答 42。主包与回退包各用同一组 36 份实际回包及终态校验封包合同。默认意图保持 STOPPED，发行启动模型 0 次，13 份客户与恢复记录保持完整。[发行与回退记录](evidence/serve-responses-errors-20261126/delivery.json)

主、轻配置各启动一次模型，分别用时 41.343 和 42.445 秒。轻配置用主配置的响应 ID 从最后的正文增量续读，取回同一失败终态；完整资源与终态摘要均相同，其他客户读取为 404。两侧又分别在真实生成中取消独立请求。12 份正文及终态逐项通过官方 HTTP 和项目合同校验，两份新资格均能逐字节重建 rev528 前驱。下一步验证独立封包的模型退出和主网关故障接管。[配置回执](evidence/serve-responses-errors-20261126/profiles.json)

首次主配置在创建会话时返回 503 object_recovery_backoff。验收工具复制的旧记录权限为 0664，原生对象存储要求 0600。复制入口现以独占方式直接创建 0600 文件。九项 CPU 检查通过，含宽松 umask 下的权限、原字节及拒绝覆盖检查。原 36.009 秒失败现场保留。

主、轻配置验收驱动已接入历史 Beta 故障与前台实时取消。轻配置将使用主配置的响应 ID 和游标重读正文与终态，同时核对两个摘要及跨客户 404。八项针对性 CPU 检查通过，覆盖错误响应、错误游标、跨客户读取和重复使用旧 ID 等反例。设备验收与封包接管待运行。

真实 TLS 短验一次启动，用时 37.324 秒。Python 3.55.1 严格模式读取旧 Beta 故障、重复取消并从原游标续读，均返回 200。实际前台生成取消后，已编号的正文增量全部送达，最后一个事件为 response.failed。三个响应正文和两个解码后的失败终态均通过官方 HTTP 及本地合同校验。其他客户读取得到 404；原会话续答和独立 Chat 均回答 42。下一步验证主、轻配置接续以及主包与回退包恢复。[验收记录](evidence/serve-responses-errors-20261126/business.json)

真实生成的取消流已连续送达序号 0 至 9，后续 Chat 回答 42。对同次验收的五份真实返回逐一校验时，旧 Beta 子 Agent 结果的查询、重复取消和续读均缺少 HTTP 必填的 logprobs 数组。候选为无评分的输出返回空数组，同时保留已有评分和输入历史格式。十项原生定向检查通过，原始三份不合规回包的摘要已留存。下一步用修复后的程序重验真实 TLS 回包。[验收记录](evidence/serve-responses-errors-20261126/beta-result.json)

Thor 上两次 256 MiB 的 cudaMallocAsync 已由 GPU 全量写入。默认阈值下同步释放后池在用量与保留量均回到基线。阈值设为 256 MiB 时，同步释放后在用增量为零，池仍保留 256 MiB，主动 trim 后保留增量才回到零。两次持有分配期间，服务 cgroup 的四个 memory.current 样本仅比基线高 13.0～13.5 MiB。内存池在用量、保留量及 memcg 应分别读取。下一步仍需解决整机物理 DRAM 的硬边界。[设备回执](evidence/serve-resource-charge-20261126/device.json)

探针进程现在通过 Unix 套接字接收同一个 GPU 锁文件描述符，永久降权后再核验该锁。实际经 sudo 传入无关描述符被拒绝，未启动探针，临时 cgroup 已清理。下一步在有效租约内核验两个池模式。[CPU 回执](evidence/serve-resource-charge-20261126/cpu.json)

R08 已复核旧版对匿名、device、pinned 和 managed 各 256 MiB 的实测。新增探针对同样大小的 cudaMallocAsync 分配，分别在默认阈值与显式保留阈值下记录应用在用量、池保留量和原生服务 cgroup 计量。五项 CPU 正反例通过；实际在新建资源域运行失败子进程后，两个叶和根均已清理。下一步让两个探针独占设备短验。[CPU 回执](evidence/serve-resource-charge-20261126/cpu.json)

rev528 已发行 Evals 取消的旧版 SDK 路径，以及托管验收读取器的历史记录兼容修复。模型被替换和独立回退包接管后，两代 Python SDK 均可用原 ID 复查取消结果，跨客户返回 404。主、备包各验证同一组 15 个真实响应，正文同时满足当前官方取消响应合同。发布时服务保持 STOPPED，13 份受保护记录保持一致。[发行回执](evidence/serve-sdk-routes-20261126/delivery.json)

真实前台生成在显式取消时出现流缺帧。客户端在序号 7 后直接收到序号 9 的失败终态，持久日志中序号 8 是已生成的正文增量。候选只在接收方仍可写时发送已编号的当前事件，然后结束生成；背压和关闭仍中止写入。两次真实失败记录保留。九项原生定向用例通过，含显式取消、请求超时、慢读者和关闭。Node 另外验证了真实 CPU 进程崩溃恢复及正常后台取消，下一步复验真实 TLS 序号和持续服务。[失败现场与 CPU 复验](evidence/serve-responses-errors-20261126/sequence.json)

Responses 失败资源现按官方固定枚举返回 error.code，原始故障名保存在 error.type。旧程序的实时输出及持久读取两个用例均复现缺陷；候选九项原生检查通过。同一份五事件失败流经三版 Python SDK 默认及严格模式解析，部分工具参数保持未完成。旧记录的读取、续流、跨客户隔离与原字节保留均有 CPU 回归。下一步验证实际 TLS 取消、故障记录重读和独立新业务。[验证回执](evidence/serve-responses-errors-20261126/cpu.json)

补齐 Assistants Runs 的 Python 流式兼容记录。三代 SDK 的默认和严格模式均读回原 Node TLS 验收的 22 个事件，保留工具 ID、参数、回填输出和最终正文。回填订阅的步骤汇总只包含本订阅创建的步骤，原工具的完成事件可单独读取。[SDK 兼容矩阵](SDK_STREAM_COMPATIBILITY.md)

主、轻配置均以 Python 2.8.1 经历史路径取消真实运行，再以 3.55.1 的标准路径复查。轻配置对主配置原运行重复取消，完整响应经报告 URL 原点归一化后摘要一致，跨客户访问为 404。两侧各启动一次模型。接续测试已绑定两份资格记录，下一步验证托管模型退出和独立回退包接管。[配置回执](evidence/serve-sdk-routes-20261126/profiles.json)

真实 TLS 取消出现 409，但磁盘上的 Run 已是 canceled，采样子任务也已释放。相同 Run 的四个并发取消客户端在旧实现上复现失败。两个取消入口现对已知的版本冲突重新读取所属客户和最新状态，再返回结果。五项相关 CPU 用例连续三轮通过，接下来复验主、轻配置和故障接管。[回归记录](evidence/serve-sdk-routes-20261126/cancellation-race.json)

Evals 取消的验收工具现可分别保留历史路径、标准路径及恢复后标准路径实际返回的 HTTP 正文。四项 CPU 检查通过，覆盖三个独立文件和私有目录权限。后续用封包内的 OpenAPI 对照真实响应。

托管包的第二客户每分钟只有一次生成配额。Evals 恢复验收读取原运行时保留取消、身份和删除校验，把独立 Chat 放在每个恢复阶段的新业务上，以便使用部署中的配额原值。10 项针对性 CPU 检查通过，真实双配置验收待运行。

托管验收读取器原先拒绝了 9 组真实资格记录，涉及保险库、工作区、工具会话、子代理和两代视觉配置。候选让资格签发和读取共用标签映射；原始格式、注册清单、双配置摘要及旧 Beta 例外仍逐项验证。9 组原记录均从公共托管验收入口读回，覆盖 18 份配置记录。3,074 组格式组合与旧实现差分，唯一新增放行组合是本轮 Evals 取消交接。13 项 CPU 测试通过，下一步用合并后程序验证取消状态跨配置恢复。[资格来源回执](evidence/serve-sdk-routes-20261126/profile-source.json)

原生 TLS 短验中，Python 2.8.1 已通过历史 POST 路径取消真实的模型评估任务。Python 3.55.1 读取同一运行 ID，并用标准 /cancel 路径重复取消，均返回 200 和 canceled。另一客户读取和取消均为 404，异常取消体为 400，独立 Chat 返回 42。一次模型启动，默认服务身份保持一致。此项已完成候选业务验收，发行待集成。[HTTP 记录](evidence/serve-sdk-routes-20261126/business.json)

冻结范围内的 231 个方法已逐项调用官方客户端并在本地传输层记录动词、路径及 beta 选择器。Python 3.42.1、3.55.1 和 Node 7.47.0 各自 231 项一致。Python 2.8.1 有 123 项一致、107 项缺少对应的类型化入口，另有一项使用历史 Eval Run 取消路径。候选将历史 POST 复用现有取消权限、控制通道、持久状态和任务释放逻辑。旧版回归失败，候选四项原生 CPU 用例、两项前置路由检查和 40 项清单变异检查通过。真实 SDK 经原生 TLS 的取消和复查待验。[测试记录](evidence/serve-sdk-routes-20261126/cpu.json)
rev526 已发行视频帧和省略类型的图像输入修复。160×160 两帧首次验收触发 cuBLASLt 工作区对齐错误，修复后视频回答绿色，流式图像回答蓝色，真实 H.264 文件末帧回答蓝色。模型退出和主网关故障切换后，原客户可按同一 ID 读回原结果，另一客户得到 404。主、备包各通过 3 条请求、3 条响应及 27 条持久事件的合同校验。发布保持 STOPPED，13 份受保护记录摘要一致。[发行回执](evidence/serve-visual-frame-parts-20261126/delivery.json)

主、轻配置各经原生 TLS 读出绿色视频帧、流式蓝色图像和 H.264 的蓝色末帧，分别耗时 41.487 和 37.636 秒。轻配置保留主配置的原视频响应 ID 和内容，另一客户读取为 404。两侧独立 Chat 均答 42。两份新资格记录均能还原 rev524 对应的前驱，下一步在托管包验证进程替换和网关回退。[配置回执](evidence/serve-visual-frame-parts-20261126/profiles.json)

实际 Chat 的两帧绿色视频得到绿色回答，省略类型的蓝色图像经流式返回蓝色。原生 TLS 下，Node SDK 从六秒红转蓝 H.264 视频读出末段蓝色并保存为 output_text。三个版本的 Python SDK 均从同一响应 ID 读回原文，其他客户均收到 404。2.8.1 的私有严格模式拒绝 prompt_cache_retention 的 in_memory 值，两版 3.x 的严格模式均通过。仓库视觉示例也经主配置的原生 TLS 回答绿色，输入 token 数与预检相同。本次启动一次模型，耗时 39.342 秒，独立 Chat 回答 42。待验托管配置交接与交付。[验收回执](evidence/serve-visual-frame-parts-20261126/business.json)

两帧 160×160 视频的首个真实 Chat 收到 503。源视频形状的 100 个 patch 让旧 cuBLASLt 临时区偏离 256 字节边界 128 字节。同一块显存、同一批六种 GEMM 只换对齐地址，六项从 INVALID_VALUE 变为成功；原本已对齐的 256 patch 对照全部成功。候选按同一公式分配和使用临时区，保留设备保护并记录前向阶段错误。下一步原样复验视频请求。[对齐与失败记录](evidence/serve-visual-frame-parts-20261126/workspace.json)

视频跨配置验收将由轻配置用原始响应 ID 读回主配置的 H.264 末帧回答，并检查同一 ID 对另一客户返回 404。普通视频请求保留独立的生成与取回检查，接手结果待实测。

仓库中的视觉示例客户端曾在读取能力后拒绝已启用媒体的主配置，OpenAPI 也误写为必须关闭 MTP。现按 runtime.media_enabled 进入预检；单槽服务可加载文本草稿，含视觉 token 的请求使用主模型逐步解码。已从主、轻配置的真实能力记录核对两个模式。12 项 CPU 检查通过，公开合同已同步生成。下一步用该示例经原生 TLS 请求图像。[核验记录](evidence/serve-visual-frame-parts-20261126/client-discovery.json)

同一条真实 Responses 响应在 Python SDK 2.8.1、3.42.1、3.55.1 的常规类型化取回路径都能读出 Blue。离线回放还发现，2.8.1 的私有严格验证会拒绝响应字段 `prompt_cache_retention` 的值 `in_memory`；两版 3.x 严格验证通过。后续在同一次视频短验中让三个版本从原生 TLS 取回 Node 创建的回答并检查客户隔离。[回放结果](evidence/serve-visual-frame-parts-20261126/python-replay.json)

复查发现此前的 video_url 用例直接调用渲染器，绕过了 Chat 对该输入的拒绝。真实入口按 image_url 和 video_frames 内容字段接收媒体，type 可省略。候选依照相同字段生成普通视觉回答的提示；新用例经过公开请求校验及媒体准备，检查有类型和无类型的图像与视频、原始模式、工具和 JSON。旧程序在该用例失败，候选 8 项原生用例及 40 项来源变异检查通过。下一步对真实视频帧和 H.264 文件做原生 TLS 短验。[CPU 回执](evidence/serve-visual-frame-parts-20261126/cpu.json)
rev524 已发行普通图像回答与可空 user 字段修复。托管模型退出及主网关切换后，原来的两条图像回答和一条拒答均可按 ID 取回，另一客户读取三项均为 404。新图像请求仍得到 Blue 和 Green，应拒答的请求保留 refusal，独立 Chat 答 42。两套包各自的公开合同都通过了 9 条请求、9 条响应和 114 条已保存事件的校验。发布时保持 STOPPED，13 份受保护记录摘要一致。视频帧与省略类型的媒体另行跟踪。[发行回执](evidence/serve-visual-answer-encoding-20261126/delivery.json)

主、轻配置分别从原生 TLS 取得 Blue 和 Green，并保留真实拒答。轻配置按原 ID 读回主配置两条普通视觉回答和一条拒答，逐项相同；另一客户读这三项均收到 404。两套配置还分别拒绝了数值 user，独立 Chat 均返回 42。两套配置各启动一次，耗时 66.997 秒和 62.549 秒。首轮主配置 SDK 已通过，但验收器仍要求旧模板摘要而报错；修正后核对了实际新模板及其余全部声明。下一步验证托管包故障接手。[配置回执](evidence/serve-visual-answer-encoding-20261126/profiles.json)

Responses 已在候选中接受官方 HTTP 合同允许的 user:null。省略和显式 null 产生相同的生成请求与执行选项，原请求仍可区分两者。原生 TLS 下，stable 和 beta 客户端都成功生成并取回图像回答，保留独立的 safety_identifier，跨客户读取均为 404。两个入口传入数值 user 均先返回 400 并定位到该字段。7 项原生、5 项协议检查通过，单次 GPU 启动用时 61.657 秒。默认包为 rev522，下一步检验候选的托管交接。[回执](evidence/serve-visual-answer-encoding-20261126/nullable-user.json)

普通视觉回答已通过真实 SDK 验证。相同蓝图在已发行程序中给出正确描述却被标成 refusal，候选通过原生 TLS 返回单词 Blue；另一张绿图通过 beta SSE 返回单词 Green。两者作为 output_text 保存、取回，跨客户均返回 404。要求披露测试标记的带图请求仍给出 refusal，独立 Chat 答 42。短验启动一次模型，耗时 61.189 秒。下一步验证托管包交接。[业务回执](evidence/serve-visual-answer-encoding-20261126/business.json)

普通视觉回答曾把正确的蓝色描述发成 refusal。候选在已解析的图像和视频请求中为普通文本补充输出说明。工具、结构化格式和原始输出沿用原模板。原有非视觉用例及拒答分片、边界、来源检查共 8 项通过，新增用例在旧程序上失败；来源核验的 40 项变异检查通过。下一步以两张不同颜色的图像、真实拒答和独立 Chat 检验模型输出。[CPU 回执](evidence/serve-visual-answer-encoding-20261126/cpu.json)

PR #156 的监督器主机检查在 180.01 秒超时，上版同组检查耗时 154.15 秒。现将 40 项监督器生命周期检查和 4 项生产控制器恢复检查分别注册到 CTest，每组时限仍为 180 秒。44 个用例的方法体逐一比对一致，Thor 使用系统 Python 运行两组分别耗时 130.74 和 56.56 秒，全部通过。[核验记录](evidence/serve-image-speech-recovery-20261126/ci.json)

rev522 已发行 Responses 图像上下文控制、Speech 响应媒体协商和启动内存恢复。模型退出与主网关异常后，客户都能按原 ID 读回图像判断和 Opus 文件，摘要一致，跨客户读取均返回 404。替换后再次识别蓝色，压缩节省 528 个输入 tokens，独立 Chat 返回 42。真实主网关故障触发一次设备探测并切换到已登记的回退包。发布时保持 STOPPED，13 份客户与恢复记录完整。普通图像回答误标为 refusal 的原始失败仍待修复。[发行及恢复回执](evidence/serve-image-speech-recovery-20261126/delivery.json)

主配置使用完整图像识别蓝色，以 audio/opus 合成并保存客户文件。轻配置按原回答和文件 ID 读回相同音频，启用图像上下文压缩后输入从 1078 降至 550 tokens，又按 SDK 默认类型合成语音。两次独立 Chat 都回答 42，跨客户读取均返回 404。两套配置各启动一次，分别耗时 69.420 秒和 50.124 秒。两份 v66 资格记录可逐字节还原已发行的 v65 前驱，53 项针对性 CPU 检查通过。集成构建的内存拒绝退出码及真实监督器的等待、恢复也已验证。默认仍为 rev520，下一步检验托管包接手与发布。[配置交接](evidence/serve-image-speech-recovery-20261126/profiles.json) · [集成短验](evidence/serve-image-speech-recovery-20261126/combined.json)

语音合成已对官方 SDK 默认的 application/octet-stream 和显式 audio/opus 返回协商后的类型。audio/* 客户仍取得 audio/ogg，显式 SSE 收到音频增量与终态。四条原生 TLS 响应均由独立解码器识别为单声道 Opus 并解出非静默波形；不匹配和非法权重分别返回 406、400。首次真实请求暴露写出层漏列 audio/opus，已修复并保留 409 回执。可选托管 nginx 已能转发 Accept。第二次驱动在六个 HTTP 请求通过后遇到本机 FFmpeg 缺少裸 PCM 复用器，直接从保留字节解码为 WAV 完成校验，额外模型启动 0 次。下一步为整包交接。[语音回执](evidence/serve-speech-media-20261126/business.json)

同一张 896×896 蓝色图片经官方 SDK、原生 TLS 分别走 stable 和 beta Responses。六选一的结构化结果都为 blue；启用上下文压缩后输入从 1078 降为 550 tokens，两边 compact 均保留原图，跨客户读取均返回 404。普通回答在 16 tokens 截断，给到 96 后用 25 tokens 完成，但正文仍被标为 refusal。两条普通结果均保留为质量失败；尚待整包交接。[业务回执](evidence/serve-responses-image-context-20261126/business.json)

Responses 与 beta Responses 的图像上下文选项候选已通过 3 项原生 CPU 用例和 1 项应用合同用例。显式启用时，自动细节图片使用 512 像素上限，high 使用 1024，original 按原规则保留；自动策略在同一请求有多张用户图片时启用。原始图像和 detail 留在会话记录中。初版夹具自称 PNG 却只有一个字节，已换为有效 PNG。来源清单 40 项变异检查通过。下一步用合成色块通过真实 TLS 比对图像回答、用量和 compact 回读。[CPU 验证记录](evidence/serve-responses-image-context-20261126/cpu.json)

rev520 已发行 Agent 会话的结构化输出、缓存寿命和失败回合恢复。用官方 SDK 提交只要求整数的 schema，模型退出和主网关切换后，均沿用原会话、回合和条目 ID，读回发行号 518，下一回合答 42。原始失败回合字节一致，其他客户读取均返回 404。首次替换模型在统一内存低于启动门槛时退出，失败记录保留。发布核对 13 份受保护记录，生产期望为 STOPPED，发布时模型启动 0 次。24 小时运行计划已预检，由用户实跑。设备真实失能冷启动待维护窗口。[发行及恢复回执](evidence/serve-agent-structured-format-20261126/delivery.json)

真实 q4t 进程在读取模型元数据前因内存门槛拒绝启动。独立调用退出 1，托管调用有无观察器均退出 75，非法参数退出 2。生产控制器读取了匹配该进程身份的原生门槛报文。四次调用合计加载模型 0 次；首次驱动因工作目录错误在调用候选前退出。下一步验证整包托管恢复并安排发行。[CLI 回执](evidence/serve-managed-startup-memory-20261126/cli.json)

托管故障演练中，第一次进程被杀、第二次启动内存不足被赋予同一未知故障指纹，触发永久隔离。候选用原生进程退出状态区分内存准入拒绝，并在私有通道传递该代实测的内存门槛。CPU 端到端演练中，监督器在第二代等待容量回升，第三代恢复就绪。首次未知故障和两次重启计数完整保留。11 项原生用例、89 项 Python 用例及 1 项监督器端到端用例通过。下一步核对真实二进制的退出状态、原生报文和发行接手。[内存故障与 CPU 验证](evidence/serve-managed-startup-memory-20261126/cpu.json)

公开 JSON Schema 已在主、轻配置间实际生效。主配置查到真实发行号 518，创建流关闭填充。轻配置按原会话、回合和回答 ID 读回记录，订阅恢复默认填充，下一回合答出 42。独立检查两个持久 Responses 的请求与生效缓存寿命分别为 12h 和 30m。清除设置后可读回模型默认状态，两个配置的跨客户读取均为 404。每种配置各启动一次模型，分别耗时 41.504 和 35.994 秒。两份 v65 记录均逐字节还原各自的 v64 前驱。 下一步是托管服务故障接手及可回退发行。[配置交接回执](evidence/serve-agent-structured-format-20261126/profiles.json)

Agents 的结构化输出格式只有 type 和 schema。原版本把该配置直接交给 Responses，合法请求会因缺少 text.format.name 失败。现由内部适配器命名并开启严格校验。官方 SDK 通过原生 TLS 收到整数 518 与 42，持久配置保留客户原始 schema，后端两回合均实际启用 strict。模型此前两次对普通发行号查询拒答，保留质量失败。用同一 107-token 请求做两次独立启动，贪心和固定种子采样的正文、逐 token 概率及用量各自相同，均得到 518。 默认仍为 rev518，下一步验证修订包的配置和托管交接。[业务与对照记录](evidence/serve-agent-structured-format-20261126/business.json)

已在 #154 来源清单修正之上核对 Agent 改动的 11 份来源。两份候选包的运行时来源逐项一致；用 Node SDK 7.47.0 和 TypeScript 5.9.3 重新生成的会话类型图逐字节相同。 托管验证仍在进行。[来源核对](evidence/serve-agent-turn-output-recovery-20261126/source-inventory.json)

PR #154 的两项主机检查都报告 13 份来源摘要过期。逐项与 rev518 主、回退包中的运行时来源清单及 Python 文件核对一致，已更新服务清单，40 项变异检查通过。 接续远端检查和 main 合入。[来源核对](evidence/serve-chatkit-widget-stream-20261126/source-inventory.json)

隔离失败回合后的修订程序通过主、轻配置交接。主配置查到真实发行号 518，创建流关闭填充。轻配置按原会话、回合和回答 ID 读回记录，订阅恢复默认填充，下一回合答出 42。独立检查两个持久 Responses 的请求与生效缓存寿命分别为 12h 和 30m。清除设置后可读回模型默认状态，两个配置的跨客户读取均为 404。每种配置各启动一次模型，分别耗时 40.430 和 35.715 秒。两份 v65 记录均逐字节还原各自的 v64 前驱。 下一步是托管服务故障接手及可回退发行。[配置交接回执](evidence/serve-agent-turn-output-recovery-20261126/profiles.json)

第一次托管短验留下了真实的拒答格式错误。修复后，失败回合保留原错误，Agent 会话返回 idle，下一回合继承原用户输入和缓存寿命，并在模型历史中标明前一回合已失败。首次复放有两个连续用户输入，模型在拒答字段返回了上一题的发行号；增加回合边界后，SDK 从同一失败记录恢复，后续算术题和独立 Chat 均答 42，原失败记录逐字节一致，跨客户读取为 404。仅对三种模型输出格式错误应用此规则，依赖和运行时错误继续走原故障路径。 当前默认仍是 rev518，接续修订版的配置交接及托管恢复。[复放回执](evidence/serve-agent-turn-output-recovery-20261126/business.json)

同一 Agent 会话已在主、轻配置间接续。主配置查到真实发行号 518，创建流关闭填充。轻配置按原会话、回合和回答 ID 读回记录，订阅恢复默认填充，下一回合答出 42。独立检查两个持久 Responses 的请求与生效缓存寿命分别为 12h 和 30m。清除设置后可读回模型默认状态，两个配置的跨客户读取均为 404。每种配置各启动一次模型，分别耗时 39.315 和 35.329 秒。两份 v65 记录均逐字节还原各自的 v64 前驱。 下一步是托管服务故障接手及可回退发行。[配置交接回执](evidence/serve-agent-session-controls-20261126/profiles.json)

Agent 会话创建支持按连接选择 SSE 增量填充。创建和更新支持 30 分钟或 12 小时的提示缓存寿命，清除后新回合恢复模型默认值。真实原生 TLS 连续三回合的持久 Responses 请求依次为 12h、30m、未指定，生效值为 12h、30m、30m。CPU 用例验证了工具回填沿用原回合的设置及 12 小时缓存写入计划。候选在两个 Agent 方法上补齐了官方顶层请求字段，当前 77 个可比较 JSON 方法仍有 5 个方法存在字段差异。 默认 rev518，发行和配置交接待完成。[短验回执](evidence/serve-agent-session-controls-20261126/business.json)

流式审核组件已随 rev518 发行。模型进程发生故障、主网关切到独立回退包后，新会话均以故障前的线程和条目 ID 读回“待复核”，只更新审核子组件，浏览器与管理 SDK 同时读到“已复核”。两条路径上，另一用户或另一客户均无权读取，恢复后的独立 Chat 均答 42。发布核对 13 份受保护记录，生产期望仍为 STOPPED，发布时模型启动 0 次。24 小时计划已预检，实跑由用户安排；设备真实失能冷启动仍待维护窗口。[发行及恢复回执](evidence/serve-chatkit-widget-stream-20261126/delivery.json)

主配置把发行审核写入线程，轻配置以新会话按原条目 ID 打开，读到 rev516 与“待复核”。在部署文件删除后，已签发会话仍能把审核子组件改为“已复核”。两处历史读取一致，再次提交返回 502，跨用户及跨客户读取返回 404；独立 Chat 两次均答 42。两种配置的短验分别耗时 40.572 和 35.464 秒，各启动一个模型。两份 v64 配置记录均可无损还原已发行的 v63 前驱。接续两个托管包的故障接手与发布。[配置回执](evidence/serve-chatkit-widget-stream-20261126/profiles.json)

ChatKit 流式动作候选支持按 ID 替换子组件。原生 HTTPS 上先替换分组，再替换一个叶节点；浏览器和管理 SDK 读回的另一叶节点仍保留原发行号。动作中途找不到目标时，线程保留原有提交。两次更新逐项按参考类型复核并在客户端重放，57 条 SSE、14 份 JSON 通过合同检查；一个模型进程完成短验，用时 42.651 秒。接续主轻配置交接与可回退发行。[业务短验](evidence/serve-chatkit-widget-stream-20261126/components.json)

ChatKit 流式动作候选经原生 HTTPS 短验，客户端在动作完成前看到组件，然后收到发行号的文本增量及一次整块替换。浏览器与管理 SDK 读回同一条目。收到临时组件后断开连接、处理程序返回无效结果时，重新打开线程都得到原记录。一次模型启动，短验共 41.601 秒，独立 Chat 答 42。48 条 SSE 和 12 份 JSON 通过接口合同校验，两次组件差分与固定版本参考实现一致。当前发行版为 rev516，后续验证具名子组件替换并完成可回退交付。[短验回执](evidence/serve-chatkit-widget-stream-20261126/business.json)

图片附件已随 rev516 发行。模型进程退出和主网关切到独立回退包后，新会话都从原线程读回已删除源图的缩略图，并按故障前的文件 ID 取回相同的 PNG 字节。跨客户和同客户另一用户的历史读取均返回 404，恢复后的独立 Chat 均答 42。发布时生产期望状态为 STOPPED，模型启动 0 次，13 份受保护记录摘要一致。源包、回退包及 24 小时计划均已校验。长稳实跑由用户安排，设备失能冷启动待维护窗口；此前的识色拒答和算术错答继续保留在质量记录中。[发行及恢复回执](evidence/serve-chatkit-image-attachments-20261126/delivery.json)

主、轻配置各启动一次，分别用时 39.142 和 35.349 秒。两端都用新会话读回了已删除源文件的 JPEG 历史，浏览器与管理接口返回同一份 PNG。主配置新上传的 PNG 在轻配置中按同一文件 ID 逐字节读回，删除后返回 404。跨客户和同客户另一用户的读取均为 404，两端独立 Chat 均答 42。两个配置均重建了 rev514 前驱资格。下一步验证托管模型替换和主网关回退。[跨配置验收回执](evidence/serve-chatkit-image-attachments-20261126/profiles.json)

两阶段图片上传的第一次回执现在提供独立只读地址。Chromium 丢弃 PUT 回包后，用原地址显示 64 × 32 图片，8,192 个 RGBA 字节全部一致；上传前和删除后为 404，撤销或实际过期后为 401。补验还定位并修复了上传时编解码器失能导致后续预览持续 503 的问题。15 项原生检查、5 项合同检查及原生与可选 nginx 路由检查均通过。最终 HTTPS 短验启动一次，用时 37.969 秒。默认仍为 rev514，下一步验收主、轻配置与托管恢复。[浏览器验收回执](evidence/serve-chatkit-image-attachments-20261126/reserved-previews.json)

用真实的 32768 × 1 PNG 补验上传容量。旧候选在附件入库前拒绝了这张 179 字节的图片；修复后上传遵循会话文件限额，模型读取仍按像素边长返回 413。预览预算耗尽时保留原附件，12 项原生检查通过。[容量回归](evidence/serve-chatkit-image-attachments-20261126/preview-capacity.json)

ChatKit 图片附件候选在直接上传和两阶段上传完成后返回真实 PNG 预览。上传回执、浏览器和管理历史、删除原图后续签回读的两处历史共 10 个视图，均经 Chromium 解码并逐像素比对。图片最长边为 96 像素，模型继续读取原图。11 项针对性原生检查和 4 项协议检查通过，覆盖透明 WebP、无效数据、编解码器失能和历史兼容。一次真实 HTTPS 启动耗时计入 33.891 秒整段短验，四次识色均正确，独立算术仍答 49。本次记录覆盖上传完成后的视图。[预览验收记录](evidence/serve-chatkit-image-attachments-20261126/completed-previews.json)

ChatKit 候选将图像附件以原文件 ID 和 detail=auto 送入视觉模型，删除源文件后重试继续读取同一个快照。直接上传红色 PNG、两阶段上传蓝色 JPEG 的一次原生 HTTPS 短验中，首次和重试共四次全部答对。配对实测中，两个快照都与原图逐字节一致，红图重试出现一次拒答，另三次答对；更早一次红图首问也被拒答。相同贪心设置下，两种 6×7 问法在视觉请求前后均分别得到 49 和 42。原失败保留。5 项 CPU 回归通过，涵盖原图进入像素处理、旧历史、权限和标准输入校验。当前默认仍是 rev514。浏览器图片预览的后续验收见本页顶部。[业务与快照回执](evidence/serve-chatkit-image-attachments-20261126/business.json)

默认发行已由 rev512 更新至 rev514。模型进程退出和主网关切换到独立回退包后，新签发的会话均读回原有六条历史记录及公开摘要，并用原工具调用 ID 回填项目资料，答出 512。两种越权读取均为 404，重复回填为 409，独立 Chat 均答 42。发行包合同复核了 59 个真实流事件及三页历史。发布时生产期望状态为 STOPPED，启动模型 0 次，13 份受保护记录摘要一致。24 小时长稳待用户实跑，设备失能冷启动待维护窗口。[发行回执](evidence/serve-chatkit-reasoning-workflow-20261126/delivery.json)

主配置用新会话读回六个真实历史条目，其中一份公开摘要与先前 HTTPS 记录逐字一致。随后发起新的项目查询并留下待回填工具。轻配置切换后读到同一调用 ID，回填当前发行记录后回答 512。跨客户和同客户的另一用户均收到 404，重复回填返回 409。两个容量各启动一次，分别用时 46.032 和 43.337 秒。两份恢复配置记录均能还原 rev512 前驱，默认包仍为 rev512，下一步验证进程替换和网关回退。[配置切换回执](evidence/serve-chatkit-reasoning-workflow-20261126/profiles.json)

ChatKit 候选已在原生 HTTPS 返回新生成的公开推理摘要。59 个流式事件和 3 页历史通过合同校验，管理 SDK 读到了相同的摘要。摘要模型拒答后，客户仍能回填工具结果。最终短验回答发行号 510，独立 Chat 答 42，两种越权读取均返回 404。另一次相同工具结果得到错误答案 5，已保留。20 项定向 CPU 检查通过，历史回放的 117 个工作流事件与上游一致。驱动在停止进程后检查端口时报错，独立复核确认三个监听端口、子进程和租约均已释放。当前默认为 rev512，候选待跨配置和托管恢复验证。[业务回执](evidence/serve-chatkit-reasoning-workflow-20261126/business.json)

默认版本已从 rev510 更新至 rev512，期望状态为 STOPPED。生成流保留引用，客户端取消后原作业结束，线程保存服务端已生成的非空部分。在模型进程替换和主网关回退的真实短验中，重新签发的会话均从原线程读回中断回答与项目附件，续问发行号得到 510，独立 Chat 均答 42。使用实际发行包的合同复核了 469 个 HTTPS 事件和两份历史页。发布时启动模型 0 次，13 份受保护状态保持原摘要。24 小时长稳待用户实跑，设备失能冷启动待维护窗口。[发行回执](evidence/serve-chatkit-generation-stream-20261125/delivery.json)

主配置使用真实发行记录的字段生成文档附件，在解读期间断开。原作业进入 cancelled，保留了服务端已生成的两个字符。轻配置续签后读回相同的文件、线程和部分回答，模型根据原附件回答 510。两个配置的独立 Chat 均答 42，另一个客户和同客户的另一用户读取该线程均得到 404。两次启动各用 40.384 和 35.647 秒。相同引擎的联网和缓存引用、流内错误已复核 469 个上游事件。容量记录 v61 可还原 rev510 前驱，初次登记失败已用 CPU 定位并修复。下一步验证模型替换与网关回退。[跨配置回执](evidence/serve-chatkit-generation-stream-20261125/profiles.json)

普通 ChatKit 生成请求收到客户端断开后，服务取消原 Response，并将已生成的非空助手文本保存到原线程。真实 HTTPS 客户端收到 1 个字符后断开。旧版继续生成到 1,878 字符并耗完输出预算，候选在 19 字符时结束，持久状态为 cancelled。续签会话从浏览器和管理 SDK 读到相同的部分回答，下一轮与独立 Chat 都答 42。保存内容包含断开传到服务端前已经生成的文本。一次模型启动用时 37.103 秒，22 项针对性 CPU 检查通过。当前默认为 rev510，下一步将取消与引用修复一起验证跨配置恢复。[断开验收回执](evidence/serve-chatkit-generation-stream-20261125/cancellation.json)

ChatKit 生成流现保留底层 Responses 引用。真实 HTTPS 客户端用联网和缓存两种搜索模式查询同一份项目发行记录，两次均答 508，并在实时引用事件、消息终态和历史线程读到相同的来源与位置。管理 SDK 读到同一 URL，来源服务器仅收到一次请求。第三条生成流期间删除线程，客户端收到一条终止错误；独立 Chat 答 42。一次启动 88.760 秒，392 个实际事件与两份历史页通过固定上游类型和候选合同验证。另用三个历史 Responses 回放文件、网页和容器文件引用，16 项 CPU 检查通过。当前默认 rev510，候选待跨配置交付。[业务回执](evidence/serve-chatkit-generation-stream-20261125/business.json)

默认版本已从 rev508 更新至 rev510，期望状态为 STOPPED。浏览器的 10 种 JSON 操作和 6 种 SSE 操作均有各自的输出合同。从实际发行包读取 schema 后复核了 38 个 HTTPS 流事件和 9 个 JSON 回包，覆盖固定上游的全部 12 种事件；4 个旧版误收的反例均被拒绝。模型进程替换与主网关回退后，新客户端都从原线程移除组件、更新标题，并把验收输入 508 交给原模型调用。故障后的独立 Chat 均答 42。发布时启动模型 0 次，13 份受保护状态保持原摘要。24 小时长稳待用户实跑，设备失能冷启动待维护窗口。[发行回执](evidence/serve-chatkit-browser-output-20261125/delivery.json)

主配置留下一个待答表单和带标题的发行记录组件。轻配置重新签发会话后，从同一线程读回原表单和组件。故意失败的动作先发进度再报错，线程保持原值；成功动作移除原组件并将标题更新为 Verified 508，随后原模型调用收到表单答案 508。两个配置的独立 Chat 均答 42，各启动一次模型，用时 45.359 和 38.745 秒。43 项针对性 CPU 测试通过，两个已登记配置均能还原 rev508 前驱。下一步验证实际托管恢复与可回退发布。[配置回执](evidence/serve-chatkit-browser-output-20261125/profiles.json)

ChatKit 输出合同为 10 种 JSON 操作和 6 种流操作提供了对应类型。真实 HTTPS 回合产生 38 个事件和 9 个 JSON 响应，两份合同均校验通过，覆盖固定参考全部 12 种事件类型。工作流先发进度，再更新线程标题并移除原组件，管理与浏览器读回一致。客户端收到进度后断开，同一处理程序的写入被取消；正常对照完成写入。无效输出在首条进度后返回流内错误，原线程保持原值。另修复未配对代理码可进入流的问题并保留原失败。最终短验启动一次，用时 39.024 秒，新建 Chat 答 42。下一步验证跨配置及恢复交付。[短验回执](evidence/serve-chatkit-browser-output-20261125/business.json)

默认版本已从 rev506 更新至 rev508，期望状态为 STOPPED。模型重启、主网关切换到独立回退包后，客户端均取回原线程、表单、组件和工具调用 ID，更新组件并把验收输入 506 交回同一次模型调用。两次故障后新建 Chat 均答 42。发布阶段启动模型 0 次，13 份受保护状态保持原摘要。发行包覆盖固定参考的 16 个 ChatKit 浏览器操作名；固定参考的 12 种流事件中，当前源码可构造 8 种，动作短验实际覆盖其中 6 种。动作运算中的实时事件仍待补齐。24 小时交接和冷启动计划已预检，分别待用户实跑和维护窗口。[发行与恢复回执](evidence/serve-chatkit-actions-20261125/delivery.json)

主配置留下同一线程中的待答表单和发行组件。轻配置用新会话从磁盘找回两者，删除动作源文件后仍可更新原组件，表单答案 506 到达同一个模型调用。两个配置的独立 Chat 均答 42，各启动一次模型，用时 45.947 和 44.847 秒。59 项 CPU 检查通过，两个资格记录均可还原 rev506 前驱。下一步在托管模型重启和网关回退后复验此回合。[配置回执](evidence/serve-chatkit-actions-20261125/profiles.json)

ChatKit 同步和流式自定义动作已完成原生 HTTPS 候选短验。项目处理程序从签发会话时绑定的代码生成组件，先显示实际发行号 506，再将同一组件更新为 219 个已声明方法。处理程序返回无效组件时得到 502，原状态仍为两次访问；另一用户为 404，撤销会话后为 401，独立 Chat 答 42。一次模型启动 37.805 秒。固定上游类型校验了 6 个事件和 3 个同步响应。同一线程先留下待回答表单，再新增和更新组件。修复回填按最后一个对话项定位后，模型仍能接收原调用 ID 的表单答案 506，两种绕过表单的请求均返回 409；独立 Chat 答 42。组合短验启动一次模型，用时 45.263 秒，三个已有 JavaScript 工作者回归用例通过。候选覆盖参考端全部 16 个操作名，rev506 仍声明 13 个；跨配置与托管恢复交付待验。[验收回执](evidence/serve-chatkit-actions-20261125/business.json)

ChatKit 结构化输入候选已通过真实填表回合。模型生成问题，同一用户换会话后填入随机记录号 29484，模型只返回该编号。浏览器前后读到同一条输入，管理 SDK 保留原工具调用 ID，重复提交返回 409，独立 Chat 答 42。一次启动 45.2 秒。原驱动在 SDK 成功后因独立 Python 参考包导入路径退出；保留失败，修复路径后以原始响应完成固定上游类型校验。5 项原生用例和 40 项审计反例通过。默认 rev506 声明 13/16 种浏览器操作，本候选为 14/16；两种自定义动作和候选交付仍待完成。[业务回执](evidence/serve-chatkit-structured-20261125/business.json)

默认已从 rev504 更新至 rev506，生产服务保持 STOPPED。模型退出和主网关故障后，客户端均从原用户消息重试已删除附件的工具回合，回答 157，独立 Chat 答 42。发布启动模型 0 次，13 份受保护状态原样保留。实际发行包的 71 处显式查询默认值全部与固定规范一致；16 种浏览器操作已声明 13 种。24 小时计划已预检，实跑由用户安排，NVML 失能冷启动仍待维护窗口。后续补齐结构化输入和两种自定义动作。[验收回执](evidence/serve-chatkit-retry-20261125/delivery.json)

主配置上传真实项目文件后删除源文件，留下待回填的工具调用。轻配置经新会话读回同一个线程、用户消息及旧调用，用同一输入重新生成了新的调用，回填后回答 157。两个配置的浏览器零页长都返回 2 条，管理零页长都返回空页，独立 Chat 都回答 42。52 项配置及证据检查通过，两份资格可完整还原 rev504 前驱。继续验证模型退出与主网关故障后的接管。[配置接续回执](evidence/serve-chatkit-retry-20261125/profiles.json)

浏览器可以从原用户消息重新生成回复。上传的项目范围文件已删除后，模型仍从原输入快照读出 157，生成了新的工具调用，回填后再次答出 157。浏览器和管理 SDK 都保留了原用户消息 ID，并读到了新调用和新答案。首次设备回放因将服务端 status 作为新消息字段得到 400，两份原存储副本在 CPU 上分别复现失败与修复；设备复验用时 46.055 秒，启动一次模型。4 项原生、3 项协议检查通过。候选可分派 16 种浏览器操作中的 13 种，当前默认仍为 rev504。下一步验收跨配置恢复和发行。[设备回执](evidence/serve-chatkit-retry-20261125/business.json)

原生 HTTPS 短验用 81.08 秒启动一次模型。浏览器在真实工具回合的 21 条记录中取回 20+1 条，按升序打开线程也能续读第 21 条；管理接口零页长返回空页。工具回填与追问均答出发行号 504，跨客户读取为 404，撤销后为 401。候选尚未发行。逐项核对固定参考端的 16 种浏览器操作，本地声明 12 种；消息重试、结构化输入回填、同步和流式自定义动作待实现。下一步按能否接续原始用户输入验证重试。[设备回执与操作清单](evidence/serve-chatkit-page-defaults-20261125/business.json)

官方自托管服务对省略、空值和零页长均取 20。rev504 浏览器传零会返回 400；候选在 21 个线程及 21 条消息上验证了默认页、游标续读和非法参数定位。管理 GET 的零页长仍返回空页。3 项原生及 4 项合同检查通过，生产 HTTP 验收待做。[验证记录](evidence/serve-chatkit-page-defaults-20261125/cpu.json)

用户确认生成与来源检测资源暂未准备。图像生成、编辑、变体 3 项，视频任务 8 项，OpenAI 来源检测 1 项均保留在范围内。rev504 的 231 项方法中，219 项声明了预期成功状态。相应模型或服务到位后分组恢复实测；其余应用和恢复工作继续。[验证记录](evidence/serve-scope-decision-20261120/media-backends-20261125.json)

复核冻结官方合同的 173 处查询参数，其中 71 处明确指定默认值。rev502 声明符合 41 处，候选补齐 30 处后符合 71 处。21 条会话消息和两份更新时间交错的 Eval 记录验证了省略参数的顺序、页长和显式覆盖。5 项接口与 3 项原生检查通过，下一步随可回退包发行声明。[验证记录](evidence/serve-application-query-20261125/defaults.json)

管理员只读检查已确认 rev504 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev504-preflight.json)

主包和独立回退均按原消息 ID 取回同一拒答；客户单独提交的字段与数组内容各自保留，另一个客户收到 404。模型退出和网关故障后，独立 Chat 均答 42。默认版本停在 rev504，13 份保护记录保持一致，24 小时计划已完成预检。[验证记录](evidence/serve-stored-message-projection-20261125/delivery.json)

主配置通过模型完成两个带拒答历史的 Chat；轻配置打开同一存储，取回相同的 Chat、消息与分页游标。两个独立拒答字段及跨客户隔离均通过。下一步验证托管恢复和可回退发行。[验证记录](evidence/serve-stored-message-projection-20261125/profiles.json)

52 项主机检查通过，覆盖原记录复原、拒绝串换拒答正文与消息 ID、客户隔离失效及未审查配置登记。下一步由轻配置接手主配置持久化的两个真实 Chat。[验证记录](evidence/serve-stored-message-projection-20261125/profiles.json)

单次模型启动完成了两条带历史拒答的 Chat，两次都回答 42。Node 和 Python 经原生 HTTPS 取回同一消息 ID；Python 实际响应通过冻结官方 schema，反向分页和不同客户的 404 均通过。下一步验证容量切换和监督器恢复。[验证记录](evidence/serve-stored-message-projection-20261125/business.json)

首次设备验证中，模型答对 42，拒答字段也已取回；反向分页读取了首行。Node CursorPage 没有顶层 last_id，驱动因而漏发 after。三条历史记录的实际 HTTP 请求复现了该问题，并验证最后一条消息的 ID 与响应正文游标一致。下一步重验受影响业务。[验证记录](evidence/serve-stored-message-projection-20261125/cursor.json)

旧发行的两种合法拒答输入在读取时违反公开 schema。修复后原有三种记录均能按原 ID 分页读取，文件字节保持一致。三版 Python SDK 经公开的原始响应方法与同一份 schema 取回原角色和拒答内容，跨客户请求返回 404。已有 64 份 Skills、Threads、Runs 响应的严格离线回放也已登记。下一步验证实际模型和托管服务。[验证记录](evidence/serve-stored-message-projection-20261125/cpu.json)

管理员只读检查已确认 rev502 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev502-preflight.json)

同一 Guardian 在模型退出后重新启动服务；主网关失效后，一次探测切到已登记的独立包。两次故障后均取回原始调用 ID 与参数，JSON 和 SSE 均区分空值与字符串，独立 Chat 答 42。默认版本已停在 rev502，发布保护的 13 份记录保持一致，24 小时交接预检通过。[验证记录](evidence/serve-history-argument-types-20261125/delivery.json)

两次候选启动都在首个模型启动前失败。相同登记的独立 CPU 校验用时 30.74 秒，超过 Guardian 的 30 秒事务时限。一次登记内只复用内容相同且已通过的历史证明后，用时 8.41 秒，许可摘要相同。24 项登记与恢复测试通过。下一步重新封包，按原时限验证实际启动和网关接管。[验证记录](evidence/serve-history-argument-types-20261125/registration-startup.json)

主配置发出空值和同形字符串两次工具调用；轻配置取回前一配置持久化的两条记录，用同一调用 ID 和原始参数重新回答。两次启动中 JSON、SSE 以及客户隔离均通过，留下已发行的 rev500 恢复前驱。下一步验证故障接管与可回退发布。[验证记录](evidence/serve-history-argument-types-20261125/profiles.json)

53 项 CPU 检查通过。覆盖两份发行前驱的复原、拒绝串换类型与会话、错误资料计数，以及未审查配置不可登记。下一步由轻配置读取主配置已保存的两段工具历史并回放。[验证记录](evidence/serve-history-argument-types-20261125/profiles.json)

模型经官方 Node SDK 两次发出项目资料查询，参数分别是空值和字符串 null。去掉工具声明并回填同一条真实资料后，JSON 和流式回答均给出正确类型及 157 条路径。持久化消息保留原始参数，跨客户读取返回 404。下一步核验两种恢复容量接管同一历史。[验证记录](evidence/serve-history-argument-types-20261125/business.json)

43 次生产 CPU 预检使用了实际模型词表。33 种文本与历史消息完成规划和逐 token 独立对照，五对参数在去掉工具定义后均得到不同的 token 序列。额外五种依赖实际媒体的形状只比对了两套请求 schema。下一步经 HTTPS 执行真实资料工具并读取保存的历史。[验证记录](evidence/serve-history-argument-types-20261125/native-tokens.json)

对五组仅类型不同的历史参数做了实际模板对照。缺少工具定义时，旧实现把字符串与同形的空值、布尔值、数字、数组和对象各渲染成相同字节。关闭额外字段的字符串 schema 下，历史错类型值也会与正确值重合。修复后每对均可区分，普通字符串、精确小数和旧格式对照同步通过。工具历史套件旧版 16/17、候选 17/17。下一步通过实际 HTTP 回放验证模型处理。[验证记录](evidence/serve-history-argument-types-20261125/cpu.json)

PR 检查中，对象回收发生预期中断后，新的存储进程仍被夹具限制在 250 毫秒内完成只读恢复，导致超时。现只对注入中断的操作设置短时限，并断言恰好留下一条未回收记录。针对性主机用例连续三次通过。等待当前提交的远程检查。[验证记录](evidence/serve-video-track-selection-20261125/retention-ci.json)

管理员只读检查已确认 rev500 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev500-preflight.json)

模型进程退出与主网关失效后，Node 和 Python 均读取原角色，Python 也读取了自己先前上传的另一角色。五个应用列表的页长声明已包含在发行包中。默认服务停在 rev500，独立回退已登记，13 份保护记录原样保留。24 小时计划已预检，实跑由用户安排。[验证记录](evidence/serve-video-track-selection-20261125/delivery.json)

Python SDK 3.42.1 和 3.55.1 各通过五次本地请求回放，核对了严格响应类型、multipart 的名称与完整视频字节；2.8.1 缺少这两个类型化方法。后续将用 3.42.1 实际读取 Node 建立的角色，并验证 Python 自建角色在恢复前后仍能读取。[验证记录](evidence/serve-video-track-selection-20261125/python-sdk.json)

主配置上传双轨原片，轻配置读取同一角色，模型按该 ID 调工具并复述正确的名称。两种容量的其他客户都收到 404，独立 Chat 都答 42。两次实际启动通过，留下完整的 rev498 恢复前驱。[验证记录](evidence/serve-video-track-selection-20261125/profiles.json)

56 项 CPU 检查通过，包括两处轨道启用标志逐字节对照、错误轨道反例与前驱恢复记录还原。主、轻配置将接管同一份用户上传的双轨视频。[验证记录](evidence/serve-video-track-selection-20261125/profiles.json)

官方 SDK 经原生 HTTPS 上传两轨 MP4，文件顺序在前的三秒轨已禁用。引擎记录启用轨旋转后的 64×128 尺寸和两秒时长，保存的整个双轨原片与上传字节一致。模型按 ID 调用工具并从回填返回角色名。另一客户收到 404，独立 Chat 答 42。继续恢复配置和发行交接。[验证记录](evidence/serve-video-track-selection-20261125/business.json)

已用完整发行 schema 复核，Evals 的评估、运行、输出条目三项原先允许 1.5，原生服务会拒绝。ChatKit 两项原来就区分整数，现补上默认页长 20。Evals 同时补上非负范围与默认值。两组定向测试通过，包含可取零值、范围外和错误类型；等待随下一包发行。[验证记录](evidence/serve-application-query-20261125/page-limits.json)

一段真实 MP4 包含三秒的彩色序列和两秒的旋转画面。切换唯一启用的视频轨后，原生工作进程的帧像素、方向、时间戳和时长分别与两份单轨原片一致。零条和两条启用均得到 400。旧单轨显示矩阵回归通过。下一步经实际 HTTP 上传验证元数据和原片。[验证记录](evidence/serve-video-track-selection-20261125/selection.json)

PR #136 的两次 CI 都暴露了测试后端漏登记角色资源、读取样例缺少角色 ID 的问题。补齐后，同一组 224 个 HTTP 方法与路径分别经过原生入口和可选 nginx；两种入口均核对了正文、查询串、客户身份和上游端口。同时修正仓库语义清单中过时的 HTTP 源文件摘要，已核对与实际编译清单一致。真实模型的角色查询和恢复沿用已验收的发行包。[验证记录](evidence/serve-video-characters-20261125/ingress-ci.json)

管理员只读检查已确认 rev498 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev498-preflight.json)

模型进程退出、主网关故障后，原客户端均按原 ID 读回视频角色，模型从工具回填中准确返回名称，另一客户收到 404。默认选择更新到 rev498，发布没有启动模型。独立回退包已登记，13 份受保护记录保持原摘要，24 小时计划已预检。已发行 219/231 个 HTTP 方法的成功响应声明，还缺 12 个。[验证记录](evidence/serve-video-characters-20261125/delivery.json)

主配置上传的 12 帧角色片段在轻配置上按原 ID 读回，工具回填名称相同。两种容量各有一次真实模型启动，另一客户均得到 404。新资格可完整重建两份 rev496 前驱。下一步验证监督器恢复和独立回退包。[验证记录](evidence/serve-video-characters-20261125/profiles.json)

主、轻配置将通过同一份角色记录交接。57 项针对性检查通过，两份已发行 rev496 资格记录均可完整还原上一版本，缺少证据或改变上传限额会被拒绝。下一步验证两种容量的真实客户端行为。[验证记录](evidence/serve-video-characters-20261125/profiles.json)

原生 HTTPS 接收一段 12 帧原创机器人动画，SDK 取回相同角色。模型用实际角色 ID 调用查询工具，从工具回填中返回了准确的中文名称。存储中的原视频逐字节相同，另一客户收到 404，损坏视频和超长名称均返回 400，独立 Chat 答 42。两次成功响应均通过官方与本地规范。一次模型启动用时 41.554 秒，下一步做容量和恢复交接。[验证记录](evidence/serve-video-characters-20261125/business.json)

管理员只读检查已确认 rev496 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev496-preflight.json)

模型退出和网关接管后，两次实际恢复均逐字转写两种中文录音，原 Eval 保持取消状态并只对所属客户可见，独立 Chat 各答 42。默认选择更新至 rev496，停服意图和 13 份受保护记录保持，发布启动模型 0 次。旧长稳入口改指向字节相同的原始封包，原计划和 28 项记录核验通过。已为用户准备 24 小时计划。[验证记录](evidence/serve-chatkit-composer-20261125/delivery.json)

能力发现公开角色创建和读取、原片存储、编译时解码能力，以及上传与名称上限。三项 C++ 回归通过。SDK 验收还将按模型发出的角色 ID 实际查询并回填，以核对最终名称。[验证记录](evidence/serve-video-characters-20261125/discovery.json)

候选原生支持创建及读取视频角色。两项 C++ 测试在真实 MP4 上核实跨存储重开、源文件逐字节保留、客户隔离与准入分工。两套规范各验证七个表单样例，可选 nginx 配置已通过语法检查。候选成功响应声明为 219/231，下一步通过官方 SDK 验证 HTTPS 行为。[验证记录](evidence/serve-video-characters-20261125/cpu.json)

两套配置都返回相同的中文 WAV 和 WebM/Opus 转写，独立 Chat 各答 42。轻配置读取同一个已取消 Eval，跨客户返回 404，报告地址指向本次入口，其余响应字段摘要相同。配置登记已核实 56 项检查与两份 rev494 前驱还原。下一步封包验证进程退出后的恢复并登记独立回退版本。[验证记录](evidence/serve-chatkit-composer-20261125/profiles.json)

第一次主轻交接在比较取消记录的完整摘要时失败。用同一份磁盘记录，分别填入两个服务的真实 TLS 端口，可逐字复算两份原摘要。验收客户端现逐端校验完整报告 URL，保留原始摘要，再比较同一路径和其余全部字段。两个错误地址反例已通过 CPU 验证。[验证记录](evidence/serve-chatkit-composer-20261125/report-origin.json)

客户端可从 chatkit.input_transcribe.configured 得知当前原生 ASR 是否可用。两项 C++ 回归覆盖启用与关闭，55 项配置迁移及交接检查覆盖既有能力、录音身份和取消运行。设备转写至此次构建的协议源差异只有能力声明。下一步在主、轻两套容量中核对实际发现值、同一取消记录和两种音频。[验证记录](evidence/serve-chatkit-composer-20261125/profiles.json)

官方 SDK 签发的会话经原生 HTTPS 发送 WAV 和 WebM/Opus，两次均逐字返回“请查询当前项目版本号。”。音源为有记录的 2.88 秒合成语音，ASR 未收到原文。损坏编码、媒体类型不符、项目密钥和撤销的会话分别返回 400、415、401、401。另一客户 Chat 答 42，模型启动一次，42.302 秒，默认发行保持 rev494。[验证记录](evidence/serve-chatkit-composer-20261125/business.json)

ChatKit 会话可以提交带媒体类型的 base64 录音，转写沿用原生 ASR 与客户配额，浏览器收到仅含 text 的 JSON。四项 CPU 回归、两项有效和七项无效 schema 输入均已验证。下一步通过实际 TLS 会话提交两种编码的同一段语音。[验证记录](evidence/serve-chatkit-composer-20261125/cpu.json)

官方 Node SDK 通过原生 TLS 运行两种 Evals，各读出项目资料中的 157，正反评分分别为 1 和 0。第三个真实运行成功取消，跨客户访问返回 404，独立 Chat 答 42。数据与控制并发各限 1，单次模型启动共 39.033 秒。7 个响应同时通过官方和本地合同。[验证记录](evidence/serve-observation-admission-20261125/business.json)

旧原生网关被四个普通状态查询占满后，Evals 取消返回 429。候选在相同条件下通过操作端口返回 200；取消名额已被占用时仍返回 429。240 个常规方法的前后分类逐项对照，唯一变化是 Evals 取消进入专用通道。三处入口共用应用观测判断。下一步验证真实评估运行取消和可回退交付。[验证记录](evidence/serve-observation-admission-20261125/cpu.json)

管理员只读检查已确认 rev494 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev494-preflight.json)

主包与独立回退包均已验收。模型进程退出及主包故障后，SDK 读回原始 Run、消息与步骤，两组各 8 个页面摘要保持一致，跨客户查询返回 404。发行核对 13 项受保护状态，默认服务保持停止。长稳计划已预检，实跑由用户安排。下一步继续检查其他入口的准入与实际响应。[验证记录](evidence/serve-assistant-pagination-20261125/delivery.json)

主配置完成 6 × 7。轻配置读取同一 Run 的消息和步骤，随后到达末页。8 个对应页面响应摘要均与主配置相同。两端的另一个客户读原线程返回 404，独立 Chat 回答 42。专门的 C++ 测试同时覆盖数据槽、观测槽及取消。下一步验证受监护恢复与发行。[验证记录](evidence/serve-assistant-pagination-20261125/profiles.json)

控制端口和原生网关已经把 Assistants 状态查询作为观测操作，核心客户准入遗漏了同一判断。已复用既有路由分类，保留查询配额、写入配额和专用取消名额。原 429 留档；在数据槽为 1 的真实配置上，SDK 完成整个 Run 并得到 42，12 个页面均满足实际响应合同。下一步重验发生失败的容量交接。[验证记录](evidence/serve-assistant-pagination-20261125/poll-admission.json)

官方 Node SDK 经原生 TLS 建立线程并运行 6 × 7，模型回答 42。四类 Assistants 分页和 ChatKit 对照共 12 个 HTTP 200，均通过官方与候选 schema，末页和非空游标与对应资源一致。相同候选声明同步复核语音及内容过滤归档。下一步验证容量交接和可回退发行。[验证记录](evidence/serve-assistant-pagination-20261125/http.json)

管理员只读检查已确认 rev492 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev492-preflight.json)

两种容量和两项受监护故障实测均保留同一份文件与原对话。新会话取回文件并在原线程回答 157，另一客户回答 42。发布保持 STOPPED，受保护记录一致。24 小时计划通过预检，实跑由用户安排。下一步继续 SDK 空页和剩余媒体接口。[验证记录](evidence/serve-chatkit-20261125/upload-delivery.json)
主配置会创建真实 Run，轻配置必须用同一客户读取相同线程、消息、步骤和末页。两端均核对另一客户的隔离与独立 Chat。53 项 CPU 检查通过，两份已发行 v51 记录均可完整重建，替换前驱、历史证据或能力会被拒绝。下一步执行实际 SDK 请求与容量交接。[验证记录](evidence/serve-assistant-pagination-20261125/profiles.json)

已发行 schema 会拒绝被过滤的 Chat 回复，以及先于 token 用量到达的审核报告流式块。补齐 JSON、存储回读与流式结束原因、报告和分类用量。原始真机归档的四个 JSON 响应与两条 SSE 流（共 20 个块）都通过官方和候选声明；26 项针对性测试通过。下一步随分页和语音声明一起打包。[验证记录](evidence/serve-chat-audio-wire-20261125/moderation.json)

rev490 的声明会拒绝真实语音生成请求和仅凭音频 ID 续聊的历史消息。更新了文本、视觉、存储消息与 OpenAPI 中的语音形状，SSE 的到期时间更新可以省略结束原因。3 条原始请求、3 个 HTTP 200 响应和 28 个流式块均通过官方及候选规范，26 项定向检查通过。原流式检查所在轮次后续端口重启失败仍单列。下一步随服务打包核对发行声明。[验证记录](evidence/serve-chat-audio-wire-20261125/wire.json)

官方 schema 复核发现两条已记录的消息空页含有 null 游标。现已修正助手、消息、运行与步骤的空页返回，保留非空页首末对象 ID 和 ChatKit 可空游标。5 项本机测试通过，含运行与步骤的 HTTP 写出检查。下一步使用官方 SDK 通过原生 TLS 复核。[验证记录](evidence/serve-assistant-pagination-20261125/empty.json)

轻配置在发出新的浏览器请求前核对了原文件与线程的完整存储摘要。新会话读取同一文件、继续原线程并答出 157，独立客户答出 42。v51 可还原已发行的 v50。下一步验证受监护的进程恢复及可回退发行。[验证记录](evidence/serve-chatkit-20261125/upload-profiles.json)

文件未提交时，Files 与模型均返回 404。完整上传后，SDK 下载的 SHA-256 与真实项目决定相同，模型在原线程两次答出 157。上传凭证重放和会话撤销返回 401，另一客户的独立 Chat 答出 42。下一步验证主轻配置与自监护恢复。[验证记录](evidence/serve-chatkit-20261125/upload.json)

管理员只读检查已确认 rev490 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev490-preflight.json)

模型退出及主包故障后，接管服务均在处理新请求前读回同一条原始反馈记录。用户接续原线程的提及后答出项目版本 488，修改评价后管理 SDK 仍可读取原消息。发布保持 STOPPED，13 份受保护记录一致，24 小时预检已完成。下一步继续浏览器上传、媒体及恢复工作。[验证记录](evidence/serve-chatkit-20261125/feedback-delivery.json)
单文件凭证绑定来源、会话、文件和有效期。上传完整后一次事务公开原始字节并注销预留。五项原生用例、原生及可选 nginx 入口、两种 schema 和 50 项配置迁移检查已通过。下一步由真实模型读取同一项目文档，并验证跨容量接续。[验证记录](evidence/serve-chatkit-20261125/upload.json)

轻配置在发出第一条浏览器请求前读回与主配置完全相同的存储记录。重新签发的用户会话读回同一线程和消息 ID，继续对话后再次答出 488，并对原消息修改评价。v50 记录可以还原已发行的完整 v49 前驱。下一步验证模型退出和独立回退包接管。[验证记录](evidence/serve-chatkit-20261125/feedback-profiles.json)

模型读到项目发行标签并答出 488。浏览器读回原始标签，官方 SDK 历史显示对应文本。独立存储核对两项反馈，跨用户和租户返回 404，撤销的会话返回 401。六项 ChatKit 管理方法的真实成功响应均通过官方 schema。下一步验证主轻配置交接及受监护恢复。[验证记录](evidence/serve-chatkit-20261125/feedback.json)

四个原生用例验证浏览器标签保真、模型提及文本、管理 SDK 历史、逐项反馈与已有工具回填行为。下一步通过原生 TLS 验证实际项目版本、客户隔离及存储。[验证记录](evidence/serve-chatkit-20261125/feedback.json)

管理员只读检查已确认 rev488 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev488-preflight.json)

受监护的模型退出及独立回退包接管后，原评估、输出 ID、模型答案和四项分数均一致。主包和独立回退包均携带词库与词干实现的许可。发布保持 STOPPED，13 份受保护记录一致，24 小时计划已交接。下一步完成浏览器反馈、剩余媒体及恢复验收。[验证记录](evidence/serve-evals-20261125/meteor-delivery.json)

反馈请求缺失线程字段或传入非字符串时返回 400，并注明 thread_id。类型正确但无权读取的线程及未知消息沿用 404。已补充两个针对性原生断言和浏览器错误路径，随本轮原生与实机验收。[验证记录](evidence/serve-chatkit-20261125/feedback.json)

浏览器可保存实体 ID、显示文本及附属数据，管理 SDK 历史显示同一提及的文本。模型只接收用户可见的提及。两种发布 schema 各通过 4 项合法输入和 10 项反例，49 项配置迁移检查通过。下一步用实际模型及原存储验证反馈、标签和会话恢复。[验证记录](evidence/serve-chatkit-20261125/feedback.json)

浏览器可按消息 ID 提交正面或负面反馈，重复提交同一评价不增加记录修订号。一批消息中有未知 ID 时，整批保留原值。两项原生用例验证了重开、租户和用户隔离、历史分页及公开消息格式。下一步通过实际模型生成的线程验证浏览器请求及持久化结果。[验证记录](evidence/serve-chatkit-20261125/feedback.json)
主配置保存项目评估，轻配置从同一运行 ID 和输出 ID 恢复四项分数，跨客户读取返回 404。两个 v49 配置均可还原已发行的完整 v48 前驱。下一步验证受监护模型退出及独立回退包接手。[验证记录](evidence/serve-evals-20261125/meteor-profiles.json)

官方 Node SDK 读取真实项目范围，模型回答 157。同一输出按同义词、词形、无交集、词序四项评分，均与独立基准一致。另一客户读取结果返回 404，其 Chat 答出 42。原生工作进程的取消和工作预算也已验证。下一步在两种容量间接手续用本次评分记录。[验证记录](evidence/serve-evals-20261125/meteor.json)

管理员只读检查已确认 rev486 的独立服务身份、封包摘要和单次启动限额。外部相机与监控服务仍为运行状态。实际 NVML 失能冷启动待维护窗口。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev486-preflight.json)

模型退出和主包故障后均恢复同一客户的原 Chat 及纠正后的函数调用，工具查询结果为 157。流式 Chat 正常结束，Responses 原样保留截断文本，其他客户读取返回 404。发布保持 STOPPED，独立回退包已登记，13 份受保护记录一致。24 小时预检完成，实跑交用户。下一步完成剩余评分和媒体接口。[验证记录](evidence/serve-chat-history-arguments-20261125/delivery.json)

兼容矩阵更新了 ChatKit、Agents 工作区和 Code Interpreter 的发行边界。该说明引用已有的模型退出与独立回退实测，保留了两阶段上传和图片预览缺口。后续按正式客户端合同补齐。[验证记录](APPLICATION_SERVICE.md)

候选主轻配置要求完整保留已发行的历史工具参数、余弦评分与行检查点，只增加 METEOR。48 项迁移用例通过，包括拒绝丢失旧评分器、关闭检查点或改变前驱历史。实际恢复评分行与独立回退包仍待设备验收。[验证记录](evidence/serve-evals-20261125/meteor.json)

METEOR 候选使用随包分发的英文词库，在已有的隔离 CPython 工作进程内按词形、同义词与词序评分。差分检查覆盖 264 个句对，得分逐项一致；341 个词的同义词查询与独立 WordNet 读取器一致。下一步验证实际进程中的取消和工作预算，并通过 SDK 检查模型采样与评分记录。[验证记录](evidence/serve-evals-20261125/meteor.json)
主配置保存了被拒绝的参数和纠正后的真实调用。轻配置使用原 Chat 和同一调用 ID 接手，流式 Chat 和 Responses 都答出 157，另一客户读取返回 404。两份 v48 配置均可逐字节还原已发行的 v47 前驱。下一步验证模型退出及独立回退包接管。[验证记录](evidence/serve-chat-history-arguments-20261125/profiles.json)

Node SDK 经原生 TLS 回填了截断参数的工具错误，模型重新生成可执行调用。真实查询得到 157，Chat 流正常结束，Responses 独立回答同一结果。两个入口均从存储原样读回截断文本，跨客户读取返回 404。此轮启动一次，用时 38.017 秒。下一步验证两种容量交接后继续使用同一个原调用。[验证记录](evidence/serve-chat-history-arguments-20261125/business.json)

rev484 的独立冷启动计划和管理员只读来源核验已完成，实际维护仍待相机、监控服务可暂时停止的窗口。R08 本机核对确认 CUDA 13.3 且没有 dmem/misc 控制器；NVIDIA 新的设备内存分区要求 CUDA 13.4 或更高版本。此次未启动模型、安装设备规则或改动外部服务。下一步在获准窗口执行 R07，并以真实分配验证后续平台的物理边界。[验证记录](evidence/serve-cold-driver-cpu-20261112/rev484-preflight.json)

主模型退出和独立回退包接管均读回同一客户的原始告警、案例和关联 Responses。两次恢复均用历史 Chat 重放已删 PDF，答出 157，评分为 1；其他客户读取返回 404，独立推理答出 42。默认发布保持 STOPPED，13 份受保护记录一致。24 小时计划已预检，实跑交用户。已发行的成功状态声明覆盖 217/231，尚余 14 个方法。[验证记录](evidence/serve-project-safety-20261125/delivery.json)

主轻配置现在可以从完整的 v47 记录核验历史工具参数扩展，并在恢复后还原前驱配置。47 项迁移用例已通过，包括拒绝放宽待执行调用、修改工具执行位置或丢失旧历史。真实设备交接和可回退发行待验。[验证记录](evidence/serve-chat-history-arguments-20261125/business.json)

Chat 和 Responses 历史函数调用的参数即使为空、截断或无法解析为对象，客户端也能回填工具的校验错误。渲染器将函数名和原始参数文本一起保存在助手历史中；已能解析的参数对象沿用原模板。32 项原生检查通过。四份 schema 均接受 12 个合法请求并拒绝相应的错误字段类型。下一步用官方 SDK 完成真实重试、读取原记录和流式结算。[验证记录](evidence/serve-chat-history-arguments-20261125/business.json)

两种容量交接后，告警、案例及原 Responses ID 一致，跨客户读取均返回 404，独立 Chat 答出 42。轻配置从已删源文件和原对话的 PDF 重放答出 157，评分为 1。两份 v47 配置均已逐字节还原 rev482 的原始前驱。下一步验证受监护的模型退出和独立回退包接管。[验证记录](evidence/serve-project-safety-20261125/profiles.json)

恢复配置 v47 要求沿用 rev482 已验收的余弦评分与评估能力，新增项目记录仅允许本机操作员发布。45 项迁移检查通过，覆盖主轻配置的前驱还原和拒绝错误发布权限。下一步用两种容量验证项目记录、原文件已删除的 Chat 与客户隔离。[验证记录](evidence/serve-project-safety-20261125/profiles.json)

官方 Node SDK 通过原生 TLS 读取本机操作员发布的项目告警和案例，两条 200 响应均通过冻结 OpenAPI 校验。告警关联真实 Responses 请求（答案 72），重复发布幂等，另一客户均收到 404，超长 ID 返回 400，独立 Chat 答出 42。一次模型启动，34.392 秒。下一步验证主轻配置交接和可回退发行。[验证记录](evidence/serve-project-safety-20261125/records.json)

项目安全告警和案例现有两个只读接口。发布者通过本机同 UID 的操作员通道指定客户，重复提交同一记录只产生一次通知。临时说明单独到期，原告警摘要仍可读取。3 项原生记录测试、12 项通知回归、3 项 OpenAPI 用例和 1 项可选 nginx 路由用例通过。候选的成功状态声明为 217/231，余 14 个方法。下一步用真实请求、原生 TLS 及官方 SDK 验证。[验证记录](evidence/serve-project-safety-20261125/records.json)

官方 Node SDK 经原生 TLS 上传一页项目 PDF，原 Chat 答出 157。先删源文件，再从历史 Chat 创建 Evals 并删除原对话，重放仍答 157，得 1 分。Python SDK 独立读回同一结果。另一客户读取返回 404，其 Chat 仍能答 42。此轮启动一次，用时 88.345 秒。下一步验证项目安全记录并完成组合交付。[验证记录](evidence/serve-evals-20261125/stored-chat-files.json)

真实 PDF 已上传并从 Chat 读出 157。创建 Evals 运行时，SDK 用例把 stored_completions 配在 Responses 运行下，服务返回 400。已按冻结规范改用 completions 运行，保留原失败回执，下一步重验文件删除后的重放。[验证记录](evidence/serve-evals-20261125/stored-chat-files.json)

历史 Chat 的 PDF 与图片内容现在可以投影到 Responses 采样输入。系统先核对原消息部件和所属客户，再沿用原二进制分块；工具调用或推理项改变历史位置时会重新关联消息。25 项主机用例通过，已覆盖来源删除、对象库重开、跨客户访问和缓存边界。下一步用真实 PDF 及官方 SDK 验证重放。[验证记录](evidence/serve-evals-20261125/stored-chat-files.json)

已发布 rev482，保留 rev480 与独立回退包。受监护的模型退出、主包故障接管两次均恢复原评估，保留已提交行的输出 ID 与分数，继续至六行完成。六次嵌入按实际 token 计量，报告跨客户读取均返回 404。发布保持 STOPPED，启动模型零次，13 份受保护记录一致。24 小时计划已预检，实跑由用户安排。下一步继续补齐剩余应用接口和恢复组合。[验证记录](evidence/serve-evals-20261125/cosine-delivery.json)

主配置退出时，6 行中已持久化 1 行。轻配置完成其余 5 行，保留原输出 ID、分数和报告访问权限。六行模型回答均为 157，正反例各三项；六次嵌入共 81 个 token。两份 v46 记录均可还原 rev480 的 v45 前驱，43 项迁移用例通过。下一步验证受监护的模型退出和独立回退包接管。[验证记录](evidence/serve-evals-20261125/cosine-profiles.json)

两种容量的真实评分交接已通过。离线封装时，把前驱历史连同本次差异再次压缩，碰到 128 KiB 的单段上限。v46 现原样携带已签定的 v45 历史，只压缩本次还原字段。下一步从两份真实记录逐字节复原前驱并复核回退包。[验证记录](evidence/serve-evals-20261125/cosine-profiles.json)

主配置的一行评分和输出 ID 已持久化。轻配置接手采样期间，同一客户立即发起独立 embeddings 请求，命中既有单槽上限并返回 429。驱动改为先等运行完成，再请求独立复算；服务的配额与并发配置保持原值。原失败回执已保留，下一步重验两种容量的交接。[验证记录](evidence/serve-evals-20261125/cosine-profiles.json)

恢复验收加入已删除的真实数据文件、六行模型采样、两项评分及分项目报告读取。保留主配置已经交付的输出 ID，轻配置需完成剩余行并逐项核对真实嵌入分数与累计用量。下一步在同一设备租约内启动两个容量配置。[验证记录](evidence/serve-evals-20261125/cosine-profiles.json)

官方 Node SDK 经原生 TLS 查询真实项目记录得到 157，再用公开 embeddings API 独立复算相同文本及无关文本的分数。Evals 返回 1 和 0.384984，最大绝对差 6.7×10⁻¹⁶。两次评分累计输入 59 tokens，跨客户读取返回 404，独立 Chat 答 42。设备用时 39.920 秒、一次模型启动。接下来验证主轻配置接手及发行回退。[验证记录](evidence/serve-evals-20261125/trained-cosine.json)

Evals 使用项目配置的 Qwen3-Embedding-0.6B 计算两段文本的余弦分数，复用公开 embeddings 接口的客户配额与 token 计量。23 项主机用例通过，其中包含取消隔离、持久评分重开、模型缺失、请求超时以及精确阈值 1。首轮测试误读空用量导致的失败已保留。下一步通过原生 TLS 独立复算设备分数。[验证记录](evidence/serve-evals-20261125/trained-cosine.json)

官方 SDK 通过直接 HTTP、带 /project/serve 前缀的原生 TLS 和可选 nginx 读取同一个运行。三份 1,012 字节的 HTML 内容一致，评分页正确显示一条通过、一条失败。各入口跨客户读取均为 404。一次启动模型，用时 35.058 秒。20 项主机检查通过，另将 rev480 的旧链接写入持久化记录，验证读取时生成新链接且原记录不变。候选待并入与发行。[验证记录](evidence/serve-evals-20261125/run-reports.json)

已接入按项目鉴权的 HTML 报告，公开链接在读取时按当前入口生成，兼容旧运行。页面展示运行状态、成功与失败计数、各项评分和原始结果入口。正在验证原生 TLS 前缀、直接 HTTP 和可选 nginx 是否能读到同一份报告。[验证记录](evidence/serve-evals-20261125/run-reports.json)

先删除上传的项目范围文件，再从历史 Responses 创建 Evals，随后删除原 Responses。Thor 上首次和重放都答 157，得 1 分。Node 7.47.0 与 Python 3.42.1 读到同一运行和结果，跨用户与删除后读取均返回 404。一次模型启动用时 37.694 秒，独立 Chat 答 42。下一步补齐运行报告和其他文件历史兼容。[验证记录](evidence/serve-evals-20261125/frozen-file-inputs.json)

源文件删除后，Evals 仍可从已保存的 Responses 取回模型当时看到的文件内容。运行持有快照直到结果可回收，重开对象库会复核所有者、文件绑定及内容。18 项主机用例通过。首轮夹具误用了仅限历史 Chat 的 limit，修正后重验该项。下一步用两种官方 SDK 验证真实请求。[验证记录](evidence/serve-evals-20261125/frozen-file-inputs.json)

官方 Node SDK 经原生 TLS 调用项目查询工具。删除历史 Chat 后，Evals 重放工具结果仍答 157；对新生成调用的名称、参数和关联 ID 三项均得 1 分。独立用户答 42，六份 HTTP 响应通过冻结规范。17 项主机检查通过，设备用时 39.966 秒，启动模型一次。接下来验证带文件的历史 Responses。[验证记录](evidence/serve-evals-20261125/tool-trajectories.json)

rev480 已发行 Evals 的定义、运行与逐条结果。受监护模型退出后的恢复用时 131.737 秒，主包故障后由独立回退包接管用时 222.431 秒。两次都找回原运行和已完成的结果，六行均答 157，三条正例和三条反例分别得 1 和 0。已删的源文件和跨客户读取都返回 404，独立 Chat 答 42。发布时服务保持 STOPPED，启动模型零次，13 份受保护记录内容一致。231 个必做方法中 215 个已声明相符的成功响应，另有 16 个缺声明。24 小时计划已预检，实跑由用户安排。Evals 的六个开发 PR（#112–#117）已合入 main。三版官方 Python SDK 均能以默认设置解析四份实际 HTTP 响应；私有严格模式与官方可空字段的差异另有回执。下一步验证工具调用历史与逐项评分，并继续其他应用和恢复任务。[恢复、发行与长稳交接](evidence/serve-evals-20261125/delivery.json)

Evals 已按 Chat 结构向评分器提供函数与自定义工具调用，保留调用 ID、参数原文和 choices 下的同一工具调用。采样历史会把工具回填与相应调用关联，支持旧式 function 消息；评分模板可用方括号读取数组。16 项 CPU 检查通过。下一步以真实工具调用、已删除的历史 Chat 和官方 SDK 验证。[主机回执](evidence/serve-evals-20261125/tool-trajectories.json)

修复配额排空后的模型主配置用 39.133 秒完成设备验收。停机后直接读取对象库，6 行只有 1 行已提交。轻配置在同一运行上保留原结果 ID，完成余下 5 行；六个回答均为 157，正反评分各三项，独立客户答 42。源文件删除后仍为 404。轻配置用时 38.213 秒。两份 v45 容量记录均可还原发行的 v44，历史和当前配置原文通过两份规范。下一步验证受监护进程退出及独立包接管。[设备回执](evidence/serve-evals-20261125/drain-profiles.json)

独立回退包接管成功，但首次业务复验中，旧进程冻结分钟配额时，第三行的纯文本采样返回 service_draining，造成整项评估失败。已修复派发和配额冻结之间的竞态。退出中的进程保留进度并接受取消；新的所有者按原请求续跑。15 项 Evals CPU 检查通过。原失败与另一轮已通过的模型强退回执均已保存。下一步复验两种容量及修复后的受监护接管。[故障与 CPU 复验](evidence/serve-evals-20261125/recovery.json)

模型主配置用 39.767 秒完成设备验收。停机后直接读取对象库，6 行只有 1 行已提交。轻配置在同一运行上保留原结果 ID，完成余下 5 行；六个回答均为 157，正反评分各三项，独立客户答 42。源文件删除后仍为 404。轻配置用时 35.894 秒。两份 v45 容量记录均可还原发行的 v44，历史和当前配置原文通过两份规范。下一步验证受监护进程退出及独立包接管。[设备回执](evidence/serve-evals-20261125/profiles.json)

真实主配置退出时，6 行中已有 1 行持久化；轻配置接手后保留原结果 ID，完成其余 5 行。首轮发行检查同时发现配置 schema 漏报 evaluation_run_errors 和 eval_dispatcher。已补齐两份配置规范，在旧配置兼容检查中验证计数类型、下限和 readiness 隔离；接下来用两份已有 HTTP 原文复验。[初次失败及复核](evidence/serve-evals-20261125/recovery.json)

评估运行现在可以在确认服务退出或执行进程中断后，对没有工具的纯文本采样按原种子、预算和数据行重试一次。显式取消、父运行已撤销、涉及工具和再次中断均有回归覆盖。14 项 Evals 主机检查和两项容量迁移合同通过。下一步在真实未完成的评估运行上切换容量配置，核对先前逐条结果 ID 与剩余推理。[恢复回执](evidence/serve-evals-20261125/recovery.json)

在 Thor 原生 TLS 上，官方 SDK 提交了项目记录中的 157 及反例 158。两类评分模型共调用四次，分别给出 correct / incorrect 和 0.75 / 0.25；逐条原始样本均保留。四份原始 HTTP 响应通过冻结规范校验，跨客户为 404，独立 Chat 返回 42。一次模型启动用时 55.731 秒。下一步验证发行包在容量切换及进程中断时续跑同一个评估。[验收回执](evidence/serve-evals-20261125/model-graders.json)

标签和数值模型评分已接入原生结构化生成。每项模型评分单独持久化，恢复后复用已经完成的标签；原始样本、评分模型输出及真实使用量分别保存。13 项 CPU 检查通过，含写入第一项成绩后重开对象库，只执行剩余数值评分。下一步用真实模型验证正确及错误的项目记录。[CPU 验证](evidence/serve-evals-20261125/model-graders.json)

PR #111 的远端源码审计通过后，真实子进程 OOM 测试在 100 毫秒的启动时限内提前超时。该用例现使用 2 秒启动时限，并断言只观察到一个进程。15 项资源隔离检查通过；将观测人为延迟 150 毫秒后仍得到 host_resource_oom、零重启和完整清理。干净工作树的夹具会创建所需构建目录。下一步核对更新后的远端两项检查。[复验记录](evidence/serve-chatkit-20261125/optional-ingress.json)

真实模型从项目记录回答 157 后，同一行的两个文本与两个 Python 评分分别得到 6/7、1、0.75、0。最后一项返回 NaN，明确记录无效且未通过。四份官方 SDK 原始响应通过 HTTP 规范验证，跨客户为 404，独立 Chat 答 42。设备一次启动用时 36.258 秒。下一步接入模型标签与数值评分及其持久化。[设备验收](evidence/serve-evals-20261125/graders.json)

Evals 已实现 9 种有界文本相似度指标，并复用隔离 CPython 工作进程执行 grade(sample, item)。重复 n-gram、Unicode 字符、空输入与计算上限通过针对性检查。独立 RapidFuzz、NLTK 和 Google rouge-score 对照的分数误差小于 1e-12。Python 的 0.75 部分分保留，异常、非数值和 NaN 明确标记无效，得零分。下一步验证真实数据行、HTTP 逐条分数和独立客户。[数值与隔离验证](evidence/serve-evals-20261125/graders.json)

从已删除的历史 Responses 记录重放输入后，模型仍答 157 并得 1 分。订阅者通过官方 SDK 验签成功、失败、取消三类 Evals 通知，均只收到运行 ID；独立客户答 42。补验 39.891 秒，一次模型启动。历史 Chat 来源沿用首轮成功证据。任务表同步了 rev478 的实际发行、长稳预检身份和 Evals 余项，候选仍待发行。[设备与主机回执](evidence/serve-evals-20261125/stored-sources.json)

首轮历史记录设备验证中，源 Chat 删除后仍按快照答出 157 并得 1 分。Responses 来源的用户消息带有列表返回专用的 id 和 status，重新提交时被输入合同拒绝。修正了历史消息投影，保留原失败运行和已通过的 Chat 回执，补验 Responses 来源及签名终态通知。[首轮回执](evidence/serve-evals-20261125/stored-sources.json)

Evals 创建运行时可以按客户、模型、元数据和时间选取历史推理记录，并在同一事务中发布运行与所选行的二进制快照。源 Chat 删除后仍能读取当时的内容。已接入成功、失败、取消三种运行 Webhook，重复写入与内部采样不产生多余终态通知。9 项 Evals、12 项 Webhook 主机检查通过。下一步以真实推理记录和签名订阅者做设备短验。[主机验证](evidence/serve-evals-20261125/stored-sources.json)

两种 Evals 模型采样来源通过原生 TLS、官方 SDK 和冻结 HTTP 规范校验。模板和数据行引用各从真实范围记录答出 157，调用各一次，采样值、用量、正反评分与逐条结果一致。修复后七份原始响应通过，取消后可删除，独立客户答 42。设备补验一次启动用时 42.705 秒，默认发行保持 rev478。下一步接入受客户隔离的历史推理数据源。[原生采样回执](evidence/serve-evals-20261125/sampling.json)

两种评估来源在 Thor 上各实际调用一次模型，从范围决定读出 157，分别评分 1 和 0。各使用 309 个输入和 4 个输出 token，独立客户答 42。第一轮原生 TLS 回显的纯文本模板同时命中官方 oneOf 两个分支，原始验收失败。已将标准角色的文本模板投影为有类型的文本部件，保持内部原请求。下一步逐份复验修复后的 HTTP 响应。[首轮原始证据](evidence/serve-evals-20261125/sampling.json)

Evals 的 completions 与 responses 来源已接入原生后台模型队列。运行和模型任务在同一事务中登记，取消先持久化，模型恢复前会复核父运行。8 项 CPU 检查通过，覆盖重复派发、实际采样参数、用量、取消后恢复清理及源文件删除。下一步通过原生 TLS 验证两种来源的真实模型答案、反例评分和独立客户。[CPU 回执](evidence/serve-evals-20261125/sampling.json)

Evals 的七种运行及逐条结果操作已用官方 SDK 经原生 TLS 验证。重开首次测试的对象库后，原运行和两条结果 ID 可读，用户已删的文件返回 404。模型此前从范围决定读出的 157 得 1 分，故意把 88 写成 89 得 0 分。SDK 无正文取消成功，跨项目与跨运行访问返回 404，独立客户答 42。补验一次启动用时 35.954 秒，租约已释放。当前候选声明 215/231 项方法；模型采样来源、其余评分器及新包发行继续推进。[设备回执](evidence/serve-evals-20261125/runs.json)

官方 SDK 在设备上成功读取文件评估的一条通过和一条失败结果。取消运行的无正文 POST 在共享 HTTP 入口返回 415，已为该路由补齐空正文接收条件，保留首次失败。下一步复核真实取消、删除及运行恢复。[设备记录](evidence/serve-evals-20261125/runs.json)

Evals 运行已支持内联 JSONL 和项目文件。源文件删除并重开对象库后，评分仍可读取原数据。逐条结果和运行计数在同一事务中提交，取消、跨客户隔离、分页与级联删除通过针对性验证。7 项 CPU 用例及可选 nginx 路由验证通过。官方 HTTP 允许成功运行的错误、模型名等字段返回 null，已修复 SDK 类型过窄导致创建返回 503 的问题。下一步用真实 SDK 验证设备上的运行与逐条结果，继续补齐采样来源与其余评分器。[运行回执](evidence/serve-evals-20261125/runs.json)

Evals 五种定义管理操作在 Thor 原生 TLS 上通过官方 SDK 验收，五份原始响应符合冻结规范，跨项目和删除后读取均返回 404。模型按保存的评分字段从真实项目记录回答 157，独立客户答 42。一次模型启动用时 35.782 秒，端口与 GPU 租约已释放。rev478 保持 STOPPED。下一步实现评估运行与逐条结果。[设备回执](evidence/serve-evals-20261125/definitions.json)

Evals 定义管理的五种请求经可选 nginx 转发到正确的业务或控制端口。真实 nginx 路由检查、19 项网关合同及 40 项接口清单变异检查通过。定义管理已可供客户端接入，后续验证真实模型上的运行和逐条评分。[协议回执](evidence/serve-evals-20261125/definitions.json)

Evals 定义的创建、查询、更新、分页和删除通过官方 Node SDK 7.47.0 的本机 HTTP 验收。五份原始响应符合冻结规范；创建返回 201，跨项目和删除后读取返回 404。另有三项 CPU 用例验证持久化重开、按真实更新时间排序、游标隔离与输入错误。候选在 231 项范围内方法中有 208 项成功状态声明。运行、取消、逐条结果及真实业务验收继续推进。[CPU 与协议回执](evidence/serve-evals-20261125/definitions.json)

PR #111 两次主机检查发现容量迁移源码的审计摘要过期。已核对 ChatKit v44 迁移和已验收的 v43 还原，更新单个源码摘要及其协议引用。1344 个源码锚点和 40 项变异检查均通过，继续核对远端结果。[检查记录](evidence/serve-chatkit-20261125/optional-ingress.json)

可选 nginx 1.30.6 经 TLS 转发官方 SDK 的真实 ChatKit 附件业务通过。模型从项目记录答出 157，删除源文件后同线程仍答 157，独立客户答 42。不同项目与同项目其他用户均返回 404，撤销后返回 401。一次模型启动用时 36.492 秒，端口与租约已释放。9 项引擎检查、19 项网关合同及两项真实 nginx 转发检查通过。rev478 保持原发行身份。下一步补齐 Evals 运行与结果。[设备回执](evidence/serve-chatkit-20261125/optional-ingress.json)

远端检查发现可选 nginx 前置遗漏了 ChatKit 会话、线程和附件路由。已接入管理选择头、项目签发身份及浏览器传输。受控部署由模型入口复核当前项目密钥绑定的会话签名和期限。19 项网关合同与一项真实 nginx 转发短验通过，继续验证原生引擎和业务回合。

PR #108 的 push 检查在正常 Batch 上传时遇到 250 毫秒期限。现已移除共用夹具中的短时限，正常 I/O 继承产品默认的 2 秒。两项主动扣留回执的用例保留故障及调用计数断言。原用例连续四次通过，两项故障用例各通过一次，继续核对远端结果。[检查记录](evidence/serve-webhooks-20261124/batch-fixture-budget.json)

rev478 已发行 ChatKit 的会话、线程、文档直传和客户端工具回填。受监护进程退出恢复用时 128.672 秒，主包故障后独立回退包接管用时 216.932 秒。两次均在上传源删除后，以同一用户新签发的会话找回原线程、附件和调用，核对模型此前从文档读出的 157，模型最终答 157，独立客户答 42。首次发布驱动在准备状态 rev477 超时，使用原请求完成恢复。发布保留 13 份客户与恢复记录，模型启动零次，服务处于 STOPPED。范围内 231 项方法已有 203 项声明了对应的成功状态，28 项仍缺声明。24 小时计划已通过本机预检，实跑由用户负责。下一步补齐 Evals 的定义、运行和逐条结果。[发行与长稳交接](evidence/serve-chatkit-20261125/delivery.json)

ChatKit 主配置从真实附件读取 157 并发起核对调用。删除源文件后，轻配置以同一用户的新会话接手同一线程，核对原参数并提交结果，模型答 157，独立客户答 42。其他用户访问返回 404，重复回填返回 409。主、轻配置各启动一次，用时 41.19 秒和 36.193 秒。两份 v44 记录还原了已发行的 v43。首次工作流只确认访问权限，模型再次要求确认，原错误答案和同一文档快照的证据已保留。下一步验证受监护进程退出及独立包接管。[设备回执](evidence/serve-chatkit-20261125/profiles.json)

ChatKit 主、轻配置正在验证同一用户的附件与待回填工具。主配置已删除原始文档，新连接需凭原工作流与用户权限找回原线程、工具和模型输入。两项迁移 CPU 检查通过。下一步核对轻配置实际回答并验证受监护恢复。

PR #108 同一提交的 PR 检查通过，push 检查在两项故障注入用例的正常准备写入超时。Responses 只为指定 checkpoint 设 100 毫秒期限，向量库使用产品默认 2 秒 I/O 期限。两处仍在持久化写入后由工作进程扣留回执，验证原始部分输出和领取身份。Thor 按该分支构建，两条用例各重复四次通过。下一步复核新提交的远端主机检查。[检查记录](evidence/serve-webhooks-20261124/receipt-ci.json)

ChatKit 文档直传在原生 TLS 上完成验收。模型从 830 字节的真实项目范围记录读出 157，删除源文件后，在同一线程再答 157。其他用户访问返回 404，撤销后返回 401，上传关闭返回 403，名额用尽返回 409。删除后可再次上传，独立客户答 42。真实 SDK 线程历史通过官方 schema。修复了网关传输文件时将会话凭据当成项目密钥复核的问题。13 项 CPU 检查通过，本轮一次模型启动耗时 38.519 秒。默认仍为 rev476，继续处理浏览器操作和发行恢复。[原始回执](evidence/serve-chatkit-20261125/attachments.json)

ChatKit 附件已接入分段上传。文件与会话名额在同一事务中登记，提交时复查期限与撤销状态。模型从该会话上传的文档读取内容，已有线程可保留附件元数据。下一步验证大小上限、跨用户访问、删除后续谈以及独立客户请求。

ChatKit 候选通过原生 TLS 和官方 Node SDK 7.47.0 的六项管理操作。模型请求查询发行回执，浏览器回填后，模型连续两轮答出 476，持久线程保留五项记录，流式文本与最终回答一致。其他用户与其他项目读取得到 404，撤销后的凭据得到 401，重复回填得到 409。独立 Chat 答出 42。单次模型启动用时 37.868 秒，7 份原始响应通过官方 schema，9 项 CPU 检查通过。首轮业务断言通过后，证据驱动读取官方规范超出元数据大小限制，原轮保留为失败。当前默认仍为 rev476。继续补齐附件、更多客户端操作和发行恢复。[业务回执](evidence/serve-chatkit-20261125/business.json)

ChatKit 候选已实现六项项目管理方法和自托管文本会话。会话凭据、每分钟配额和历史隔离的三项首轮 CPU 用例已通过。增补线程对上一轮推理的保留、管理通道分类以及浏览器工具回填后，正在复核最终候选。范围内 231 项方法中候选声明了 203 项预期成功状态，本机发行版 rev476 仍为 197 项。

PR #108 的主机检查在读取 Batch 结果文件时触发了夹具的 250 毫秒 I/O 超时。该用例验证后台任务终态、清理和结果复制，现使用产品默认的 2 秒磁盘 I/O 时限。后台终态与取消回收两项 CPU 用例各重复四次通过。实际服务代码没有改动，原失败日志已保留。下一步核对修复提交的两项 GitHub 检查。[检查记录](evidence/serve-webhooks-20261124/batch-ci.json)

rev476 已登记异步托管环境准备主包和独立回退包。受监护进程退出恢复用时 128.251 秒，主包故障接管用时 208.697 秒。两次均在删除两份上传源后找回同一工作区、原工具调用和回合，并下载原发行回执的全部 9,937 字节。两个恢复后的模型均答出 474，独立 Chat 答 42，跨客户读取返回 404。发布启动模型零次，保留 13 份客户和恢复记录，服务保持 STOPPED。首轮发布后置检查因并行 CPU 用例触发租约 ENV_ABORT，保留原现场后在新租约核验了同一笔已提交事务。24 小时计划通过本地预检，实跑由用户安排。继续补齐 ChatKit 会话、线程与其余推理和应用接口。[发行与长稳交接](evidence/serve-webhooks-20261124/preparation-delivery.json)

主配置通过原生 TLS 接受两个文件的异步准备，删除两份上传源后留下原客户端工具调用。轻配置接手同一回合，回填工具结果并答出 474，下载的 9,937 字节与原发行回执逐字节相同。两组均拒绝其他客户读取，独立 Chat 答 42。主、轻配置各启动一次，分别用时 41.784 秒和 37.249 秒。两份 v43 容量记录分别重建了已发行的 v42，两代四份真实配置均通过 schema。默认仍为 rev474，继续受监护恢复和独立回退包验收。[真实交接记录](evidence/serve-webhooks-20261124/preparation-profiles.json)

原生配置 schema 和独立 OpenAPI 包已登记准备工作进程的启动、完成和可重试错误计数。旧配置仍通过，缺字段、负值和额外私有字段会被拒绝。5 项配置用例及 1 项本机启动用例通过；两次旧夹具缺文件的记录保留。下一步验收容量接手和恢复。[业务与配置证据](evidence/serve-webhooks-20261124/pending-environment.json)

多文件托管预热已完成两组原生 TLS 短验。会话在 pending 时接入，删掉上传源后收到 ready、connected，模型答 42，并下载到原发行回执的全部 9,937 字节。另一会话收到带错误码的 failed，独立客户仍答 42。最终候选又验证两个客户同时使用同名幂等键、删除各自的源文件，均得到各自的工作区，跨客户读取返回 404。两次分别启动一次模型，用时 37.938 秒和 42.925 秒；9 份载荷通过官方 schema。32 项 CPU 检查覆盖对象进程重开、轮流准入、期限与损坏来源。默认仍为 rev474。下一步验证主轻容量、独立包恢复并登记发行。[业务回执](evidence/serve-webhooks-20261124/pending-environment.json)

PR #106 的 push 检查暴露追踪恢复夹具读取不完整健康快照；同一提交的另一项远端检查通过。三条恢复用例已改为在同一可用快照核对原计数，本机各跑四次均通过；运行时源码和本机默认包未变。待新提交远端复核。[CI 与短验记录](evidence/serve-webhooks-20261124/trace-ci.json)

独立托管环境读取损坏的自有 Files 源后，官方 SDK 经原生 TLS 用同一幂等键取回原失败回执，并验签一次失败通知。接入该环境返回 409，其他客户读取返回 404，健康环境正常创建，独立 Chat 答 42。一次 GPU 启动用时 36.259 秒，3 份载荷通过官方 schema。28 项 CPU 检查覆盖元数据不一致、损坏或缺失的已固定文件块、取消后重试和工作区保留边界。首轮夹具路径含父目录分量，已保留失败记录。默认仍为 rev474。继续实现异步预热和待准备会话接入。[业务回执](evidence/serve-webhooks-20261124/environment-preparation.json)

共享工作区、Agent 生命周期 Webhook 与会话环境 SSE 已进入本机默认 rev474。进程退出恢复用时 126.186 秒，独立包接管用时 199.454 秒；两次均找回原会话、调用、回合和同一份 10,686 字节发行文件，独立 Chat 答 42。每项启动模型两次。发布事务启动模型零次，保留 13 份客户与恢复记录，服务保持 STOPPED。24 小时计划已固定到发行源码并通过预检，实跑由用户安排。下一项为实际托管环境准备、失败事件及其余应用 API。[发行与长稳交接](evidence/serve-webhooks-20261124/environment-delivery.json)

主配置创建共享托管环境、写入真实发行文件并停在等待客户端工具的回合。轻配置接手后找到原会话、回合和调用，完成回填答出 472，下载的 10,686 字节内容与已发行回执相同。两配置分别启动一次，用时 40.136 秒、37.291 秒。两份 v42 恢复记录可重建各自已发行的 v41 记录，容量维持原值。首轮因测试源码变动在模型启动前退出，原记录保留。本机默认仍为 rev472，下一步验证受监护重启、独立回退及受控发行。[容量回执](evidence/serve-webhooks-20261124/environment-profiles.json)

两个官方 SDK 客户端通过原生 TLS 同时订阅同一工作区的两个会话。两者均收到挂起、恢复事件，4 份载荷通过官方 schema，只有发起推理的会话收到回合 ID 并答出 42，另一个会话的历史为空，跨客户订阅返回 404。一次 GPU 启动用时 91.412 秒，使用预置活动时间。16 项 CPU 检查覆盖对象进程重开、连续状态变化、64 条事件的保留边界和外部工具回填。旧创建测试的双事件断言失败已保留，新断言逐项检查创建、连接、空闲。PR #103 已合入。继续预热执行、部署恢复及其余应用任务。[验收回执](evidence/serve-webhooks-20261124/environment-stream.json)

共享托管环境已接入 20 分钟空闲挂起和 7 天私有检查点。官方 SDK 经原生 TLS 在持久化期限收到签名通知，原会话恢复推理答 42，重读发行号文件与原字节一致，跨客户读取 404，独立 Chat 答 42。GPU 短验启动一次，用时 93.292 秒；预置真实存储的上次活动时间缩短了等待。7 天到期清理、工具等待和损坏检查点走针对性 CPU 夹具，共 13 项通过。首轮 CPU 暴露状态字段引用失效，失败记录保留。此后对取消计时、并发读和无会话回执的修正已做 CPU 验证。默认 rev472 已随 PR #102 合入主线。下一项为会话 SSE 环境事件与真实预热失败。[验收回执](evidence/serve-webhooks-20261124/environment-checkpoint.json)

官方 SDK 用两个独立会话绑定同一新建环境，删除第一个后，第二个完成推理并导出实际发行记录的全部 10,686 字节。最后一个会话删除后再次绑定，文件保留、新会话历史为空。跨客户读文件和接入均为 404，原会话与独立 Chat 均答 42。一次模型启动用时 35.986 秒。8 项 CPU 检查覆盖 128 个会话、拒绝第 129 个和历史单会话记录。默认仍为 rev472，下一项为持续活动、空闲挂起及检查点恢复。[业务回执](evidence/serve-webhooks-20261124/shared-environment.json)

两个真实托管环境分别保持空置和绑定。空置环境在生产默认的 300 秒时限到达后主动投递签名 expired，客户端在秒级时钟上同秒收到，期间没有轮询该环境。已绑定环境仍 connected，过期环境拒绝接入为 409，另一客户读取 404 并在 Chat 答 42。一次模型启动耗时 341.260 秒。CPU 另验证空闲进程自行提交、过期对象分页与保留引用，共 13 项。默认仍为 rev472。后续按上游新建独立环境的约定补齐 128 个会话共享、20 分钟闲置挂起、7 天检查点恢复以及预热失败事件。[业务回执](evidence/serve-webhooks-20261124/environment-expiry.json) [上游环境约定](https://developers.openai.com/api/docs/guides/agents-api/environments/prewarmed)

官方 SDK 订阅方从签名通知得知 Agent 等待工具，随后读取同一会话、回填真实发行记录，模型答 472；另一轮取消等待中的工具后收到 idle，同一幂等键重放均为 202。两个短验分别收到 7 条和 6 条通知，13 份载荷通过官方 schema，耗时 40.166 秒和 40.123 秒。10 项 CPU 检查覆盖单空位逐条恢复双通知、永久与可重试的回合失败。独立 Chat 两次均答 42。PR #101 已合入主线，默认仍为 rev472。下一项为预热环境过期和其他生产端状态。[真实回执](evidence/serve-webhooks-20261124/agent-turns.json)

原生 TLS 订阅方已用官方 SDK 验签两个真实 Agent 通知。托管环境预热产生 ready，同一幂等键重放返回原环境；创建会话产生 created，通知携带同一环境 ID。三项跨客户读取均返回 404，独立 Chat 答 42。单次模型启动用时 35.819 秒。两份通知通过官方 schema，8 项 Webhook CPU 用例通过。默认仍为 rev472。下一项覆盖同一会话多轮状态变化，以及存储容量紧张时的多条通知。[业务回执](evidence/serve-webhooks-20261124/agent-events.json)

rev472 已登记 Webhook 主包及独立回退包。显式配置 HTTPS 的部署在模型意外退出后用原 ID 重投成功，真实 Batch 也收到确认。默认部署保留关闭出站的选择，模型退出和网关异常换包后，原订阅、后台结果和待投递事件均可找回，出站尝试为零，主动测试返回 503，独立 Chat 均答 42。三次有界短验各启动两代模型，端口和租约已释放。默认发行保持 STOPPED，发布启动模型零次，13 份保护记录摘要一致。发行声明 197/231 项预期成功状态，尚余 34 项。24 小时计划已预检，实跑由用户安排。 下一项是将已有 Agent 会话与环境事件接入订阅。[恢复与发行回执](evidence/serve-webhooks-20261124/delivery.json)

Webhook 主配置在订阅方返回 503 后持久化待投递记录。轻配置接手后，原订阅方用原密钥验签并收到同一消息，两次成功确认分别对应恢复的 Response 和新 Batch。两项业务均答 470，独立 Chat 答 42，跨客户读取为 404。主、轻配置分别用时 40.731 和 97.262 秒。策略封包、CLI、回退和容量迁移共 8 项针对性 CPU 检查通过。v41 已验证可还原已发行的两份 v40 容量记录。默认仍为 rev470，接下来验证受监护故障与可选部署。[容量回执](evidence/serve-webhooks-20261124/profiles.json)

官方 SDK 在原生 TLS 收到真实后台 Response 通知并返回 503。进程重开后，订阅方在首次投递 34 秒后收到逐字节相同的签名消息体及同一事件 ID，返回 202。真实 Batch 随后投递成功，两项业务均答 470，跨客户读取为 404，独立 Chat 答 42。两代模型共用时 71.841 秒，退出后端口和 GPU 租约已释放。配额用尽时保留原业务，通知因绝对字节上限无法保存时递增丢失计数。对象存储、终态竞争、应用启动和配置共 19 项针对性检查通过。rev470 已随 PR #99 合入 main。继续将 Webhook 接入发行包，验证故障接手及其余事件。[实测记录](evidence/serve-webhooks-20261124/lifecycle.json)

Webhook 的八项管理方法通过官方 SDK 与原生 TLS 短验。受控订阅方验证了轮换前后密钥，分别返回 202、429、200，挂起请求时独立 Chat 答 42，跨客户读取为 404。8 个非敏感返回值同时符合官方与本地 schema。3 项 CPU 用例和可选 nginx 转发通过。首次模型进程因 CLI 漏登选项在加载前退出，修正后的业务短验一次启动用时 37.915 秒。本次验证测试投递，真实后台事件的持久化、重试及恢复正在开发。默认 rev470 声明 189/231 项，候选 197/231 项。[业务回执](evidence/serve-webhooks-20261124/endpoints.json)

rev470 已登记 Agents 定时任务主包和独立回退包。模型终止、网关异常切换后，官方 SDK 均找回原工具调用，回填发布记录后两个回合答 468、469，已到期任务各投递一次。跨客户读取为 404，独立 Chat 答 42。两次短验各启动两代模型，进程和端口已清理。默认发布保持 STOPPED，启动模型零次，13 份保护记录摘要一致。发行 OpenAPI 声明 189/231 项预期成功状态，余 42 项。24 小时计划已预检，实跑由用户安排。 下一项是原生 Webhook 订阅、签名投递和失败隔离。[恢复与发行回执](evidence/serve-agent-automations-20261124/delivery.json)

主配置停机前保留一个等待外部工具回填的回合及一条已到期的调用。轻配置用同一客户重新读到原调用，回填真实发布号 468 后，唯一一条定时投递产生下一回合并答 469。两套正式容量各启动一次，耗时 44.580 和 45.200 秒，普通 Chat、WebRTC 和跨客户隔离通过。已将调度器和错误计数补入配置 schema，两份真实配置及历史字段缺省均通过。v40 容量记录可还原两份已发行的 v39 记录。默认仍是 rev468，下一步验收受监护的进程故障及封包交付。[容量交接回执](evidence/serve-agent-automations-20261124/profiles.json)

模型已可在启用 `automations` 的会话内管理自己的定时任务。官方 Node SDK 经原生 TLS 收到 16 个流式事件，真实模型创建一次性任务后答 468；同一会话在定时投递后答 469。任务记录的创建者关联实际工具调用 ID 和会话 ID，跨客户读取为 404，独立 Chat 答 42。22 项针对性 CPU 用例和 5 项既有工具输入合同通过，11 个线端对象分别通过本地与官方 schema。首轮 GPU 实测暴露可选参数和连续同步调用两处错误，原始失败已保留。默认发行仍是 rev468，继续验证积压任务跨进程、主轻配置接手及恢复。[会话工具验收](evidence/serve-agent-automations-20261124/session-tool.json)

官方 Node SDK 7.47.0 已通过原生 TLS 完成两次真实投递。手动触发已暂停的周期任务，新会话答出发布号 468；一次性任务在设定时刻投递到同一会话，下一回合答 469。跨客户读取和错父任务读取均返回 404，独立客户 Chat 答 42。13 个返回对象同时通过本地与官方合同校验。本轮启动一次，用时 41.132 秒，默认仍为 rev468。下一步验证模型及网关恢复时的定时投递，并接入模型调用自动化工具。[业务回执](evidence/serve-agent-automations-20261124/business.json)

Agents 自动化的 10 项 HTTP 方法已接入候选，14 项 CPU 用例和原生入口、可选 nginx 各一项转发检查通过。已验证重复领取、跨客户隔离、容量退避、已删除目标的终态、待投递记录的保留及旧密文读取。官方 SDK 首轮在空体 pause 请求收到 415；已修复无参操作的媒体类型检查，真实会话与封包恢复仍待验证。候选声明 189/231，默认 rev468 为 179/231。[开发记录](evidence/serve-agent-automations-20261124/development.json)

rev468 已登记实时翻译主包和独立回退包，默认服务保持 STOPPED。分别终止隔离模型和触发网关致命退出后，两组 Chromium 均重新建连并收到可独立转写的英文音轨，旧凭据在有效期内返回 401，新 Chat 答 42。每组启动两代模型；发布启动零次，13 份保护记录保持原值。四段音频和独立转写保留，开头词差异仍可见。WebRTC 验收在私有挂载中提供 Ubuntu 媒体组件。发行 OpenAPI 已声明冻结范围内的 179/231 项方法，仍缺 52 项声明。 下一步接入 Agents 自动化与实际执行。[恢复与发行回执](evidence/serve-realtime-translation-20261124/delivery.json)

正式主配置（MTP 开）已用官方 WebSocket 完成翻译和低额度错误交付，轻配置（MTP 关）已用 Chromium 实际收听媒体轨并转写。轻配置拒绝了主配置签发且还剩 565 秒的旧凭据。两侧普通 Chat 均答 42，常规 WebRTC 关闭成功。两份 v39 容量记录可逐字节还原 rev466 的 v38 前驱，35 项迁移用例通过，138 次 GPU 采集成功。主配置独立 ASR 开头有词差异，轻配置逐字一致。默认仍为 rev466，下一步验收封包恢复。[容量交接回执](evidence/serve-realtime-translation-20261124/profiles.json)

主配置的首轮翻译只返回源字幕和笼统的输出错误，诊断轮另一次实际模型拒答已被明确识别。实时翻译现采用音频翻译相同的内部贪心采样，保留独立拒答错误。一次模型启动连续验证官方 WebSocket 和 Chromium 音轨，两侧字幕相同，两份音频的独立转写均保留交易几乎停滞的含义，开头词有差异，已保留原文和音频，低额度仍先报 tts_output_limit 再以 1011 关闭。耗时 103.353 秒。下一步验收主轻配置接手。[针对性复验](evidence/serve-realtime-translation-20261124/sampling.json)

Chromium 148 已按官方示例使用短期翻译凭据和初始 SDP，通过 WebRTC 发送中文录音并从远端音轨录下英文。浏览器收到 303 个 RTP 包，独立 ASR 与字幕逐字一致。22 个 SCTP 事件经两份合同校验；两次凭据错用均为 401，另一客户 Chat 答 42。首次验收器缺少播放元素，CPU 定位后复验成功，一次启动用时 71.103 秒。默认仍为 rev466；下一步验证主、轻配置及整包恢复。[浏览器音轨回执](evidence/serve-realtime-translation-20261124/browser.json)

原生实时翻译已用官方 Node SDK 7.47.0 经 TLS 短验。中文录音“甚至出现交易几乎停滞的情况。”在客户端关闭前返回英文字幕和语音，5.52 秒输出音频的独立 ASR 与字幕逐字一致。两种凭据错用均返回 401。低额度客户先收到 tts_output_limit，再收到 1011 关闭码，另一个普通 Chat 答 42。成功轮启动一次，耗时 80.896 秒；176 个正常事件和 16 个低额度事件均通过两套合同校验。候选声明覆盖 179/231 个方法，默认 rev466 为 178/231。下一步验证浏览器 WebRTC 的实际媒体轨、主轻配置接手和封包恢复。[音频与错误帧回执](evidence/serve-realtime-translation-20261124/business.json)

rev466 已登记主包和独立回退包，生产期望状态为 STOPPED。两个隔离封包均从已删除源技能的挂载副本读出 464 并生成文件。模型被终止和网关致命退出后，均通过原 Responses ID 取回原文件，从同一自动容器生成 465，跨客户访问返回 404，独立 Chat 答 42。两项各启动两代模型；发布过程启动零次，13 份受保护记录保持原值。24 小时计划已预检，实跑交给用户。当前发行声明 178/231 项方法；其余 53 项及已声明接口的行为差距继续跟进。[恢复与发行回执](evidence/serve-code-interpreter-20261124/delivery.json)

主配置使用自动容器从 rev464 记录读取 464 并生成 version.txt，随后删除上传源。轻配置按原 Responses ID 取得同一自动容器和文件，执行 Python 从原文件计算 465 并下载 next.txt。两侧均验证跨客户 404、独立 Chat 42 和 WebRTC 关闭。GPU 查询 82 次全部正常，34 项迁移用例通过，10 项记录反例均被拒绝。两份 v38 容量记录可逐字节还原 v37。下一项验收封包后的进程恢复。[交接回执](evidence/serve-code-interpreter-20261124/profiles.json)

正在验证托管 Python 的跨配置接手。主配置在自动容器生成版本文件并删除上传源，轻配置用原 Responses ID 和自动容器继续计算。接受条件包括原容器 ID、原文件字节、跨客户 404、新生成文件和独立 Chat。

托管 Python 通过原生 TLS 和官方 Node SDK 7.47.0 短验。模型读取 rev464 发布记录，写出 selected.txt。Responses 的流式结果、GET 和重放一致；Assistants 使用自动工作区，Run 步骤记录实际代码和 stdout，消息所引 Files 副本下载得到 464，两种文件接口均对其他客户返回 404。独立 Chat 答 42。本次单启动 48.160 秒。已修复阶段事件未持久化和 GET 漏空 logprobs 数组，保留三次失败。当前跨调用保留文件；变量会话、绘图、科学包、受控网络与内存档位仍待实现。默认仍为 rev464。[业务回执](evidence/serve-code-interpreter-20261124/business.json)

托管 Python 正在接入原生工作进程。仅在一次性子进程中加载系统 CPython 3.12，开启系统调用过滤后执行代码。CPU 原型已读取发布记录并生成文件；后续验证工作区原子写回和模型工具调用。

默认发行已从 rev462 更新到 rev464，并登记独立回退包。模型被终止和网关致命退出后，监护进程均保留，原技能 ZIP、容器文件与待回填 Run 均可读回。两个场景均答出发布号 462，独立 Chat 答 42；各启动两代模型并清理。发布保持 STOPPED，13 份受保护记录逐字节一致。已发行的成功状态声明增至 178/231，余 53 项。24 小时计划通过预检，实跑由用户安排。下一项是从模型工具执行中读写授权的工作区。[发行与恢复回执](evidence/serve-skills-20261124/delivery.json)

主配置创建两版技能、复制 rev462 发布记录并删除源文件后，轻配置通过官方 SDK 以原 ID 取回两版 ZIP 和容器文件，跨客户访问均返回 404。轻配置接续同一个待回填 Run，返回发布号 462，累计输入 760 tokens，原预算为 2,048。两侧独立 Chat 各答 42，WebRTC 会话均正常关闭。两次短验分别用时 41.827 秒和 37.084 秒，33 项迁移用例通过，10 种篡改均被拒绝。v37 两份记录可逐字节还原 v36。下一步验收封包后的模型退出和网关故障恢复。[配置交接回执](evidence/serve-skills-20261124/profiles.json)

正在验证主、轻配置间的应用数据接手。主配置创建两代技能、复制真实发布记录并留下具有累计输入额度的工具调用；轻配置按原 ID 读取内容并回填工具。候选公开声明容器和技能资源，当前默认仍为 rev462。

技能与版本的 11 项 HTTP 方法已通过官方 Node SDK 和原生 TLS 短验。上传真实 rev462 发布记录后，下载的 ZIP 可解压并逐字节还原原文；1,059,281 字节的第二版通过 ZIP 和跨块 Base64 两种读回校验。验证了默认版本、零长度页、分页游标、删除、跨客户隔离和独立 Chat 42，11 个 JSON 回包同时符合本地与固定版官方合同。15 项 CPU 用例覆盖容器绑定旧版本、源技能删除、存储重开及前代工作区迁移。首次 TLS 下载的 503 已保留并修复。成功轮启动一次，耗时 34.521 秒。PR #86 已合入 main，默认仍为 rev462。候选声明 178/231 项，余 53 项。下一步接入托管执行和跨配置接手。[验收回执](evidence/serve-skills-20261124/business.json)


原生容器及文件九种 HTTP 方法已用官方 SDK 经 TLS 验收。两个客户分属各自的工作区，源 Files 删除后仍能下载并校验发布记录 rev462，跨分块的 1,048,773 字节文件读回摘要一致。首次大文件上传在网关收到 413，已补齐文件流式准入并验证 JSON 继续遵守本身额度。16 个 JSON 回包通过发行声明和固定版官方规范校验，另验空页游标、删除回执与二进制内容，独立 Chat 答 42。18 项原生用例、合同与可选 nginx 专项通过，成功轮一次启动用时 34.63 秒。PR #84、#85 已合入主线；默认仍为 rev462。候选声明 167/231 个方法，余 64 项，技能挂载、托管执行和新候选发行继续推进。[验收回执](evidence/serve-containers-20261124/business.json)

Assistants 的累计提示预算已在实际模型执行前生效。原生 TLS 下，首条超限请求的实际用量为零；工具回填只结算已执行的 369 输入和 20 输出 tokens，回填后的超限步骤没有进入 prefill。附件检索在 640 上限内完成查询，当上限降至 520，查询在嵌入前被拒绝，计入输入由 521 降至 473。四个 Run 均返回 max_prompt_tokens，独立 Chat 答 42。16 项 CPU 用例、4 个终态和 22 个流式事件校验通过。一次实际启动耗时 50.583 秒。默认仍为 rev462，后续接续容器、托管代码执行与该修改的可回退发行。[验收回执](evidence/serve-assistants-20261124/prompt-budget.json)

默认发行由 rev460 更新至 rev462，保持 STOPPED，已登记可用的独立回退包。模型退出与网关异常后，待回填的工具调用均以原有 ID 恢复，提交发布记录后流式答出 460，独立 Chat 均答 42。两次成功短验各启动两代模型，发布未启动生产模型，13 份受保护记录逐字节一致。首次网关短验触发启动内存保护，另一次因本任务的 CPU 用例触发租约中止，均保留原记录。已发行接口的成功状态声明为 158/231，余 73 项。PR #81、#82 已合入主线。下一项是验证 Run 累计输入预算和托管工具；24 小时计划已预检，实跑由用户安排。[发行与恢复回执](evidence/serve-assistants-20261124/delivery.json)

主配置开启 MTP，经 TLS 留下实际模型请求的 get_release。轻配置关闭 MTP，从持久记录读回同一个 Assistant、Thread、Run、步骤和调用 ID，回填发布号后流式答出 460。两侧跨客户读取均为 404，独立 Chat 各答 42，WebRTC 会话均正常关闭。两次模型启动分别用时 40.503 和 35.2 秒，32 项迁移用例通过；两份 v36 记录可逐字节还原 rev460 前驱。下一步封包并验证模型、网关故障后的托管接手。[配置交接回执](evidence/serve-assistants-20261124/profiles.json)

Assistants Runs 的九项方法通过官方 SDK、原生 TLS 和真实模型短验。客户端工具和附件检索分别读出发布号 460，回填订阅收到工具步骤完成及正文增量。三种错误回填被拒绝，待工具运行可取消，跨客户访问返回 404，独立 Chat 答 42。一次启动 50.571 秒，逐条校验 36 个 JSON 响应和 22 个 SSE 事件；15 项原生、18 项 Python 及 1 项可选 nginx 检查通过。候选声明 158/231 个方法，尚余 73 个。后续验证主轻配置接手待回填的 Run、执行前提示预算及托管代码执行。[验收回执](evidence/serve-assistants-20261124/runs.json)

PR #80 两项远端主机检查通过，已合入 main（fe5aa10d3），合并树与受检提交相同。#81 的一次远端检查中，旧的子会话隔离测试在整段父记录中搜索三位数字 452，随机 ID 也有可能命中。子回答现使用唯一文字标记；完整父记录仍须无该标记，子流和恢复的子会话均须返回完整标记。同一项针对性 CPU 测试连续八次通过。下一步继续 #81 和 Threads 的合入与 Runs 业务验证。[主线核验](evidence/serve-audio-translation-20261124/pr80-main.json)

Threads 与 Messages 的九项方法通过官方 SDK 和原生 TLS。项目发布记录和运行意图两个附件均完成真实索引，检索分别得到 rev460 和 STOPPED。跨客户、跨会话读取及删除后的访问均返回 404。八项原生、十七项 Python 及一项可选 nginx 检查通过。一次模型启动用时 38.211 秒，逐项校验了 17 个成功 HTTP 响应。候选声明 149/231 项，剩余 82 项；下一组为 Runs、步骤、工具回填与恢复。[验收回执](evidence/serve-assistants-20261124/threads.json)

Assistants v2 的五项注册表操作已通过官方 Node SDK 和原生 TLS。客户端上传 rev460 发布记录，创建 Assistant 时同步创建向量库，真实索引完成后查到 460。另一客户读取 Assistant、绑定该文件及向量库均为 404。前后分页、更新、删除后读取、超限与独立 Chat 均通过。单次模型启动耗时 38.778 秒，6 项原生、18 项 Python 及 1 项可选 nginx 检查通过。候选声明 140/231，仍缺 91 项；默认 rev460 声明 135 项。后续接续 Threads、Runs 与工具回填以及可回退发行。[验收回执](evidence/serve-assistants-20261124/registry.json)

修正了 Agent 会话、环境及工作区文件的列表声明。客户端现在能从合同读到整数页长 1 至 100，以及省略时使用 20。13 项 Python 检查覆盖边界、分数、字符串、布尔值和可空文件选项。此次只改合同，沿用已验运行时。 [验证记录](evidence/serve-agent-event-query-20261124/business.json)

同一 Agent 回合的两个原生 TLS 订阅端都收到 12 个相同 ID 的事件，正文均为 42。默认订阅的 2 条增量有填充，显式关闭的订阅无填充；去掉填充后两侧逐字段一致。错误查询返回 400，跨客户返回 404。另核实 Responses 的 `include` 与 `include[]` 取回相同的输出和用量。6 项原生与 12 项 Python 检查通过，真实 SDK 一次模型启动用时 36.547 秒。候选已声明现有 135 个方法的全部 110 个官方查询参数名称。默认仍为 rev460；另有 96 个方法待实现。[实测与矩阵](evidence/serve-agent-event-query-20261124/business.json)

离线归档工具已登记到来源清单，新增的归档用例已接入主机 CI 的整包回退组。首次来源检查报告缺少该工具摘要，修正后 1,250 个来源及 38 项反例通过。rev460 的服务包身份沿用原发布。[记录](evidence/serve-audio-translation-20261124/delivery.json)

默认服务包已发布 **rev460**，版本登记 159，配置登记 49。回退包发生模型退出和主包发生致命网关故障后，两个托管场景都能继续读取原会话，译出的 VTT 字幕与故障前逐字节相同，独立 Chat 均答 42。尚余 529 秒、540 秒的旧凭据分别被拒绝。发布时生产意图为 STOPPED，启动模型 0 次，13 份客户和恢复记录摘要一致。已预检 24 小时运行计划，由用户实跑。发行包声明 135/231 个必做方法，仍缺 96 个。下一步验证 Agent 会话两个订阅端的独立事件填充。[发行与预检回执](evidence/serve-audio-translation-20261124/delivery.json)

PR #79 的两项 host-contracts 均已通过，旧版实时对话、实时转写和语音翻译随 `ec21f3a22` 合入 main。本机版本登记 18 槽曾全部受保护；查到 rev216 的整包交接仍引用两个已完成检查点。新增离线归档入口验证两个检查点和后续部署、周期，17 项 CPU 检查通过。现场按原字节和 inode 归档旧交接，再由正式维护命令分别释放一个版本及意图槽位。下一步核对新包的发布、登记与长稳预检。[合入记录](evidence/serve-audio-translation-20261124/main.json)

主、轻两套发行配置已分别通过五种英译格式、旧版实时对话和中文转写，独立 Chat 均回答 42。主配置开启 MTP，用时 55.2 秒；轻配置关闭 MTP，用时 52.3 秒，并从磁盘读回主配置创建的会话。两次均完成原生 WebRTC 握手与关闭，端口和子进程已释放。31 项迁移用例通过，两份新资格记录均可逐字节还原 rev458 前驱。当前默认仍为 rev458，下一步封包并检验托管恢复。[配置验收](evidence/serve-audio-translation-20261124/profiles.json)

PR #78 两项 host-contracts 均通过，已随 `5c054f0d7` 合入 main。主线包含子 Agent 单回合配额恢复和旧版实时对话凭据签发。旧版 WebSocket 事件及语音翻译属于后续候选。[合入记录](evidence/serve-realtime-legacy-sessions-20261124/issuance-main.json)

原生 POST /v1/audio/translations 已通过官方 Node SDK 的五种格式。2.88 秒中文录音被译为“Please check the current project version number.”；SRT 与 VTT 均保留 0.640 至 2.800 秒的源语音边界。未知模型返回 404，错误字段和格式返回 400，独立 Chat 答 42。首次请求实际返回 502，模型拒绝了 JSON 包装的翻译指令；改为独立原文消息及翻译示例后，一次启动 47.336 秒通过。8 项 CPU、7 项合同及可选 nginx 真实转发通过。候选声明 135/231，默认 rev458 仍为 133/231，主轻配置与封包交付待验。[验收回执](evidence/serve-audio-translation-20261124/business.json)

旧版实时对话的开始帧与终态都返回本次生成温度 0.6、输出上限 32，文本为 42。另一会话通过旧版签发入口取证，官方 SDK 使用转写 intent 和显式 beta 请求头连接；首帧返回扁平音频设置，更新后识别真实录音“请查询当前项目版本号。”，独立 Chat 答 42。同一启动用时 41.573 秒，10 项 CPU 检查通过。三种音频编码的回显已做 CPU 验证；本次业务用例未请求语音合成。下一步进行候选交付并补齐音频翻译。[验收回执](evidence/serve-realtime-legacy-sessions-20261124/beta-resources.json)

官方 Node SDK 7.47.0 已用旧版 WebSocket 完成真实对话。会话签发温度 0.75，更新为 0.9，此次回答单独指定 0.6。客户端读到同一回答的 response.text.delta、response.text.done 和终态，文本为 42，用量 109 tokens。7 项 CPU 检查通过，原生与可选 nginx 均验证 SDK 请求头、浏览器子协议及错误版本。一次模型启动，用时 35.12 秒。后续补齐响应配置回显及转写首帧，默认仍为 rev458。[验收回执](evidence/serve-realtime-legacy-sessions-20261124/beta-wire.json)

PR #77 的两项 host-contracts 已通过，六项子 Agent 查询合入 main（`5c9e531612`）。默认发行已从 rev456 更新至 rev458，登记独立回退包；发布时保持 STOPPED，原有 13 份客户与恢复记录的内容未变。模型退出与网关异常两次业务短验各启动两代模型，子 Agent 的历史在替换后可读，父会话在原 4096 输入配额内取回 457。工具回填返回版本号 442 及当时的 UTC，独立 Chat 答 42。原先一次工具回填得到无关答案，已保留原文与真实输入。24 小时运行计划已通过预检，实跑由用户安排。[发行回执](evidence/serve-agent-workspaces-20261124/subagent-delivery.json)

顶层 CMake 的 q4t_host_tests 已恢复可构建。该目标编译 program_vm.cpp 时遗漏了项目已有的 QuickJS 目标，导致缺少 quickjs.h。已对齐独立 tests/host 构建的依赖声明，顶层构建成功，6 项受影响的 Realtime 用例全部通过。 下一步继续旧版实时协议接入。[构建回执](evidence/serve-realtime-legacy-sessions-20261124/host-build.json)

新候选已通过旧版 POST /v1/realtime/sessions 签发和真实 WSS 对话。官方 Node SDK 7.47.0 领取 15 秒凭据，指定温度 0.75、输出上限 32，原生会话返回 42，总用量 109 tokens，独立 Chat 返回 42。存储和生成计划用例验证温度实际传给模型；临时凭据再次签发、读取模型列表均为 401。6 项 CPU 用例、20 项协议及网关检查、2 项真实网关检查通过。一次启动 35.084 秒。该候选覆盖 134/231 个必做 HTTP 方法的成功状态声明；仍需验收旧版 WebSocket 事件及发行。[验收](evidence/serve-realtime-legacy-sessions-20261124/conversation.json)

主、轻两套配置已验证修复后的同一二进制。各启动一次模型，分别用时 75.2、147.2 秒。子 Agent 在主配置读出真实版本号 456，轻配置回读同一历史并答出 457。另一个客户读取均为 404，独立 Chat 均答 42。轻配置工具回填同时返回 442 和当时的 UTC 时间。保存的非零输出下标回放中，工具项在 0，答案在 1。30 项迁移检查通过。下一步验证两个封包的进程替换与接管。[配置与回放](evidence/serve-agent-workspaces-20261124/subagent-quota-profiles.json)

子 Agent 归属检查已分别在真实原生网关与可选 nginx 验证。两个入口对其他客户都返回 404。原生入口先拒绝外部传入的身份头（400，后端收到零次请求），nginx 覆盖该头并按密钥对应的客户转发，后端返回 404。修正 CI 对两个入口共用同一状态码的预期，四项 CPU 网络检查通过。 下一步复核远端检查。[回执](evidence/serve-agent-workspaces-20261124/subagent-gateway-policies.json)

修复了单回合客户 token 配额超限后，Agents 将整个会话报为服务器故障的问题。从真实故障对象库的副本启动，原失败回合保留 invalid_request 和用量，SDK 读到会话 idle，同一客户使用 1793/4096 输入 token 取回子 Agent 已算出的 457。子回合仍为两个，没有再次派发；其他客户读取返回 404。真实转写与独立 Chat 同机验证通过，一次启动 41.592 秒。六项 CPU 测试覆盖投影、SSE、重开及取消。下一步重新验证此二进制的主轻配置和封包恢复。[真实失败与恢复](evidence/serve-agent-workspaces-20261124/subagent-quota.json)

官方 Node SDK 7.47.0 经原生 TLS 从旧版实时转写入口领取 15 秒临时密钥，再经 WSS 发送真实录音，识别出“请查询当前项目版本号。”。越权签发与模型列表均返回 401，错误期限和音频格式返回 400，随后 Chat 返回 42。一次模型启动，38.053 秒。4 项针对性 C++ 检查、19 项协议及网关检查和真实可选 nginx 转发通过。该候选声明 133/231 个方法，验收时默认 rev456 声明 126 个。待验证同族会话接口及封包交付。[转写验收](evidence/serve-realtime-legacy-sessions-20261124/transcription.json)

已补齐可选 nginx 前置遗漏的六项子 Agent 查询。真实 nginx 转发了原始分页游标、客户身份和 Agents beta 选择器；另一个客户伪造身份头时，CPU 后端收到真实身份并返回 404。错误方法、畸形 ID 和无效密钥均在前置被拒绝。10 项配置测试和 2 项真实 nginx 转发测试通过，后续复核 PR 检查。[前置验收](evidence/serve-agent-workspaces-20261124/subagent-nginx.json)

主、轻配置各启动一次模型，分别用时 69.6 和 138.2 秒。主配置读取 456 后关闭子 Agent；轻配置在推理前读回同一身份、关闭时间及首回合内容摘要，恢复时没有新增子回合，随后依靠原有记忆回答 457。两个配置的独立 Chat 都返回 42，跨客户读取均为 404。30 项迁移检查通过，两份新资格都能逐字节还原 rev456 的前驱。保留两次失败：夹具为三个排队槽配置四个客户，以及旧工具回合中模型只输出版本号、漏答 UTC 时间。下一步验证独立封包的模型退出和网关接管。[配置接续回执](evidence/serve-agent-workspaces-20261124/subagent-profiles.json)

托管子 Agent 关闭与恢复已通过原生 TLS 上的官方 SDK 四回合验收。先委派读取 456，再依次关闭、恢复，最后用同一子 Agent 的记忆回答 457。关闭期间可以回读历史，恢复后的身份与首次打开时间一致。SSE、存储中的原生函数对、跨客户 404 及独立 Chat 42 均已核对。耗时 67.203 秒，启动模型一次。18 项 CPU 检查覆盖迟到结果隔离与旧记录迁移。首轮模型在单槽内反复尝试派生，现按实际槽位和子 Agent 状态提供工具。下一步验证主、轻配置间接续及可回退交付。[生命周期验收](evidence/serve-agent-workspaces-20261124/subagent-lifecycle.json)

PR #76 两项 host-contracts 检查通过，rev456 的发布与回退记录已随 `38bc57402` 合入 main。合并树与受检提交一致。子 Agent 的查询和事件验收位于后续工作分支。[主线回执](evidence/serve-agent-workspaces-20261124/session-tools-main.json)

子 Agent 的创建、领取任务、输出及终态已接入托管会话 SSE。15 项 CPU 短验覆盖领取后的晚订阅、重开存储、跨回合分页和根回合隔离。官方 SDK 在原生 TLS 上接收两个子回合的完整事件，文本与 GET 结果逐字相同，两个回答分别包含 456 和 457，随后独立 Chat 答 42。一次模型启动，耗时 55.9 秒。首轮夹具遗漏无环境会话所需的初始输入，原 400 保留。下一步继续显式关闭、恢复与发行验收。[子回合 SSE 回执](evidence/serve-agent-workspaces-20261124/subagent-stream.json)

托管子 Agent 的六项读取已通过原生 TLS 与官方 Node SDK 7.47.0 短验。子 Agent 从发布记录读出 456，下一回合沿用原身份和记忆算出 457，其他客户读取返回 404，随后独立 Chat 返回 42。一次模型启动，耗时 64.7 秒。另有 6 项 CPU 检查覆盖存储重开、正反向分页与错误游标。候选声明 132/231 项方法。默认发行仍为 rev456；继续子回合事件、关闭与恢复及发行验收。[查询验收回执](evidence/serve-agent-workspaces-20261124/subagent-queries.json)

默认已发布 **rev456**，版本登记 157，生产意图 STOPPED。带新控制器的主包和回退包分别通过真实网关致命退出、模型退出后的工具回填与独立 Chat，分别耗时 163.3 和 133.4 秒。发布启动模型 0 次，13 份客户与恢复文件摘要保持；rev454 包校验了原周期和 16 条登记，新包校验第 17 条。24 小时计划已预检，由用户实跑。必做的 231 个方法中当前声明 126 个，105 个缺声明。下一项为托管子 Agent 的查询、生命周期和多回合接续。[发布、业务与回退回执](evidence/serve-agent-workspaces-20261124/session-tools-delivery.json)

PR #75 两项 host-contracts 检查均已通过，提交 `813fe01a1` 随 `7a8dca8a1` 合入 main，合并树与受检提交相同。主线包含 rev454 交付记录与托管函数延迟发现。[合入记录](evidence/serve-agent-workspaces-20261124/session-discovery-main.json)

发布前 rev454 的 16 个登记均受回退历史保护。取实际历史推演，下一次发布仍无法释放登记。控制器现保留旧目录的 16 槽，另给版本登记和检查点各留 2 个有界槽位。54 项去重 CPU 检查覆盖满池、重试、回退再升级、已消费预算及可逆归档。用 rev454 已发行读取器和真实登记文件复核，旧包仍逐字节读到原 16 条，新控制器接受 18 条、拒绝第 19 条。前一组候选的模型退出和致命网关接管均已完成；更换控制器后的精确封包、短验与默认切换待办。[登记与回退回执](evidence/serve-agent-workspaces-20261124/rolling-retention.json)

修复 PR #75 的 Realtime SDK 验收夹具。CI 在证书用例启动前报告运维端口与已有端口冲突。15 个使用模拟上游的入口现按已选监听端口、上游端口选择第三个端口，同一轮被排除的端口保持占用到选择完成。本机通过 17 项 SDK 检查、1 项固定监听地址的恢复检查和 1 项端口重用反例。下一步在修复提交重跑 PR 检查。[验收回执](evidence/serve-agent-workspaces-20261124/pr75-port-selection.json)

主、轻配置已用同一待回填调用验证托管工具。主配置发现函数后撤销了工具、删除了原 Agent 注册。轻配置仍能从会话快照恢复调用，按照此前 2 个公开输出接续流式下标，幂等回填只入账一次。跨配额窗口的新回合返回发布记录中的版本号和生成当时的 UTC 分钟。两配置各启动一次，分别用时 50.8 和 121.0 秒。保留四次未通过记录，其中一次真实输出含两条调用前说明，续答下标为 3，已用同一记录拒绝六个错误下标或项目身份反例。29 项 CPU 迁移检查通过，两份配置均可重构 rev454 的前驱记录。下一步验证模型退出和网关接管后的流式回填、受控发布和回退。[配置接续回执](evidence/serve-agent-workspaces-20261124/session-tools-profiles.json)

修复了撤销最后一个延迟函数后仍向模型提供空搜索目录的问题。原轻配置复现连续 5 次空搜索并触发累计输入上限；新候选在同一类真实 SDK 回填中没有再搜索，保留原函数结果，回答了发布记录中的 452，随后独立 Chat 答 42。同名函数替换仍可被发现。59 项针对性 CPU 用例、38 项来源反例及一次 41.456 秒的原生 TLS 短验通过。默认包仍为 rev454，下一步用修复版重验主、轻配置接续。[修复回执](evidence/serve-agent-workspaces-20261124/empty-catalog.json)

托管会话已接入原生网页检索候选。官方 SDK 在实时和缓存模式均从本项目真实发布记录得到 454，两次查询合计只连接来源一次。禁用模式没有工具调用，模型直接答 42，三个会话跨客户读取都返回 404。空域名列表也已验证不会取用不受限缓存。59 项 CPU 用例及一次 64.026 秒原生 TLS 短验通过。下一步用主、轻配置接续延迟发现与流式工具回合，验证组合候选及可回退交付。[网页检索回执](evidence/serve-agent-workspaces-20261124/session-web.json)

官方 SDK 已验证同一逻辑回合的流式输出下标。函数调用为 0，回填后生成的回答为 1，新回合从 0 开始；在工具等待期间新订阅的客户端也按同一顺序接收。启用时间感知后，每次准备模型调用都会从本机生成 UTC 提醒。真实双回合查询返回原工具结果 442 及当时的 UTC 分钟。50 项 CPU 用例、38 项来源检查和一次 40.933 秒 TLS 短验通过。默认仍为 rev454。后续继续补齐托管会话工具和应用接口。[流式与时间回执](evidence/serve-agent-workspaces-20261124/session-clock.json)

PR #74 的两项 host-contracts 检查通过，已合入 main（`e753ec82bb`），合并树与受检提交一致。主线现包含四项会话产物操作及 50 MiB Files 源文件的复制与回收修复。rev454 发布回执和会话延迟工具发现另随下一组提交。[主线回执](evidence/serve-agent-workspaces-20261124/artifact-main.json)

Agent 会话候选已通过官方 SDK 的延迟函数发现与回填。模型实际搜索并调用 read_release_record；客户端在回填前撤销函数，服务仍接受原调用的结果，模型回答真实发行记录中的 452。跨客户回填为 404，独立 Chat 答 42。完成 49 项针对性 CPU 测试和一次 41.543 秒的原生 TLS 短验。函数撤销和同名参数替换在下一次模型调用生效；会话 API 只展示标准可见项目。当前默认仍为 rev454。继续核对多步工具回合的流式输出下标及执行能力。[候选验收](evidence/serve-agent-workspaces-20261124/tool-search.json)

默认发行已切换至 **rev454**，版本登记为 156，服务意图为 STOPPED。模型退出及网关故障接管分别用时 123.2 和 158.3 秒。两次均重新下载到原 384 KiB 产物，摘要一致，原会话工具回合也完成回填，随后独立 Chat 回答 42。发布启动模型 0 次，13 份受保护文件一致。24 小时计划已预检，留给用户实跑。[发行与恢复回执](evidence/serve-agent-workspaces-20261124/artifact-delivery.json)

逐方法核对修正了一处范围计数。157 条保留路径共有 232 个 HTTP 方法；其中 `DELETE /models/{model}` 仅供组织所有者删除微调模型，与推理所需的 GET 共用路径。按用户已确定的平台管理范围，推理与应用必做 231 个，默认包已声明 126 个，成功状态集合均与冻结规范一致。此次新增会话产物的列表、元数据、内容下载和删除。105 个方法仍缺声明，托管执行器生成文件与 Agent 子会话等业务仍待实现。接下来先验证会话延迟加载函数和更新工具后的调用范围。[逐方法对照](evidence/serve-agent-workspaces-20261124/artifact-methods.json)

主、轻配置已接续同一工具回合和 384 KiB 工作区文件。主配置在删除 Files 源对象后进入工具等待，轻配置完成回填和后续回合。两个独立的产物内容都与源文件一致，覆盖工作区文件或删除一个产物后，另一个仍可读取。两配置各启动一次，分别耗时 47.1 秒和 126.2 秒。28 项迁移测试通过，两份新资格均可逐字节还原 rev452 的前驱记录。继续封包并检验模型退出和网关接管后的产物下载。[配置接续回执](evidence/serve-agent-workspaces-20261124/artifact-profiles.json)

PR #73 两项远端 host-contracts 检查均通过，已合入 main（9d5a63543），合并树与受检提交一致。主线包含 rev452 的交付记录和按解码字节检查内联文件上限的修复。会话产物及 50 MiB Files 源文件另见 [PR #74](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/74)。[主线回执](evidence/serve-agent-workspaces-20261124/workspace-main.json)

托管工作区已按每个 Files 源文件独立执行 50 MiB 上限。官方 SDK 在原生 TLS 下复制恰好 50 MiB，再放入 1 字节文件；删除 Files 源对象后，回合产物仍下载到 52,428,800 字节，摘要一致。超过 1 字节在预热及已连接工作区均返回 400。首次短验在会话删除后得到 504，现场日志记录了一笔回收 128 项的事务。修复保留现有 2 秒对象期限，直接校验已登记记录的序列化字节；同一类 128 分块 CPU 查询从 2942.205 毫秒降到 397.659 毫秒。复验用时 71.364 秒，删除后立即查询为 404，后续 Chat 答 42，112 项 CPU 检查通过。该短验使用 512 MiB 客户存储配额及 64 MiB 入口，默认客户存储配额为 64 MiB。继续主轻配置接续与可回退交付。[大文件及回收回执](evidence/serve-agent-workspaces-20261124/source-files.json)

会话产物的列表、元数据、二进制下载和删除四项操作已通过官方 SDK 经原生 TLS 的真实业务短验（38.096 秒）。模型等待工具时产物为 0，回填后回答 rev452，并发布客户端放入工作区的 19,120 字节发行回执和空文件。第二回合同名文件含 NUL 字节，旧副本仍逐字节相同。删除新副本后工作区源文件仍在，删除会话后旧副本返回 404。62 项相关 CPU 用例通过，覆盖原子写冲突、跨客户及回收依赖。候选声明 127/232 项，默认 rev452 仍为 123 项。继续处理大文件和执行器写入；两次验收脚本失败另存。[产物回执](evidence/serve-agent-workspaces-20261124/artifacts.json)

PR #72 两项远端检查均通过，已合入 main（433fa211f），合并树与受检提交相同。面向托管工作区的下一次提交还补齐了网关通用路由测试里的环境 ID。真实 nginx 将所有登记路由通过正确端口转发，逐条保留方法、查询及客户身份。[主线回执](evidence/serve-agent-environments-20261124/contract-main.json)

托管环境上传已按解码字节检查每个内联文件 5 MiB、每个创建或更新请求 10 MiB。5 MiB 加 1 字节与恰好 5 MiB 的 base64 长度相同，旧的字符上限无法区分。10 项 CPU 检查及官方 SDK 经 TLS 的单次模型短验通过（41.298 秒）。恰好 10 MiB 可创建；模板创建、更新、预热、会话初始化和连接后的文件写入五种超限请求均返回 400 及对应字段，原文件保留，Chat 回答 42。此修复仍在工作分支，默认 rev452。继续补齐会话产物。[验收数据](evidence/serve-agent-workspaces-20261124/inline-limits.json)

默认发行已从 rev450 切换至 **rev452**，版本登记为 155。独立回退包的模型退出与主入口故障接管分别用时 120.871 和 154.303 秒。两次均接续原工具回合、恢复并替换 384 KiB 文件，后续 Chat 回答 42。发布过程启动模型 0 次，服务意图为 STOPPED，13 份受保护文件一致。24 小时计划已预检，实跑由用户安排。[发行与恢复回执](evidence/serve-agent-workspaces-20261124/delivery.json)

对实际发行包复核，推理与应用服务的 232 个 HTTP 方法已声明 123 个，其中 122 个与官方成功状态码一致。新增环境创建、查询、环境列表及文件创建、列表 5 项；尚缺声明 109 项，已有声明的操作也需按业务语义验收。下一组覆盖工作区文件输入上限与会话产物。[逐方法对照](evidence/serve-agent-workspaces-20261124/methods.json)

分块快照修复版已取得主、轻两份独立资格。主配置用时 46.1 秒，轻配置用时 118.0 秒，各启动一次；同一工具回合及工作区在轻配置完成回填。保留已验证的前驱和全部原资格，继续大文件跨故障恢复与封包。[资格回执](evidence/serve-agent-workspaces-20261124/payload-profiles.json)

存储写入、提交校验和回收器现在共用可分块对象类型表。回收器按已登记的位置识别长字符串的快照引用，涵盖 Agent 指令和大模板密文。46 项 CPU 用例通过，含重开后恢复 384 KiB 指令及逐字节校验 5 MiB 文件。官方 SDK 与原生在线回收命令在同一已启动服务中验收，恰好删除 1 个孤立项，5 MiB 模板和已挂接工作区都能重新打开，后续推理回答 42。单次启动 45.147 秒。带此修复的包继续托管资格验证。[在线回收与 CPU 原件](evidence/serve-agent-workspaces-20261124/payload-retention.json)

回收修复版的主、轻配置接续了同一会话、文件和待回填工具调用。主配置用时 47.5 秒，轻配置用时 119.0 秒，各启动一次。两份资格均还原了 rev450 的完整前驱记录，27 项迁移测试通过。继续独立回退包和主入口故障接管。[资格回执](evidence/serve-agent-workspaces-20261124/retention-profiles.json)

托管环境回收修复已通过 33 项针对性 CPU 用例。真实对象库重开后，回收器准确选中并删除一个同租户孤立项，空闲会话仍能读到原文件，模板仍可读取。官方 SDK 经原生 TLS 完成一次 35.191 秒的模型短验，删除源文件后工作区可用，最终回答 42。此前候选已通过模型退出和网关接管；本次重新登记修复版的主、轻配置及回退包，默认仍为 rev450。[回收和真实业务回执](evidence/serve-agent-workspaces-20261124/retention.json)

主、轻配置已接续同一托管工作区和待回填的工具调用。两次启动分别耗时 46.4 秒和 118.7 秒；工具等待期间文件写入返回 409。轻配置完成回填后替换了原文件，删除会话后读到 disconnected。两份新资格均可逐字节还原 rev450 的记录，登记和复核未再启动模型。下一步是封包并验证模型退出和入口接管。[主轻资格](evidence/serve-agent-workspaces-20261124/profiles.json)

托管工作区候选已通过官方 SDK 的原生 TLS 短验。预热时复制 18,135 字节的真实发布记录，删除源 Files 对象和模板后仍可挂接会话。SDK 验证了文件替换、两页目录读取、跨租户 404、重复认领 409；会话首次推理回答 42，删除会话后环境进入 disconnected。1 次模型启动，34.454 秒。18 项相关 CPU 用例通过，覆盖存储重开后的字节内容及写入与首回合竞争。候选现声明 123/232 个方法，默认仍为 rev450。下一步验证主、轻配置接续同一工作区，并补齐托管执行和产物读回。[验收回执](evidence/serve-agent-workspaces-20261124/workspace.json)

PR #72 第二轮 CI 在跟踪存储恢复用例失败。生产会话会在空闲循环调用 Tick，测试在首次投递遇到争用后只读取健康状态，不能驱动尚未提交的快照。夹具现明确让第一次取不到 exporter，再用真实 Tick 提交，观察写入失败后修复目录，校验同一快照完成持久化。连续 3 次通过，保留远端失败记录。[远端检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/45244553659/job/137937768606)

PR #72 的两条 CI 均在同一条网关测试失败。该测试读取会话创建的 HTTP 200 项；原生 JSON 和 SSE 短验以及冻结规范均为 201。已将断言改为成功状态集合恰为 201，并继续检查两种媒体类型。网关 19 项测试通过，来源审计 38 项反例通过。等待远端对修复提交的两条检查。

PR #71 已通过两项 host-contracts 检查并合入 main（eb7f5064d）。合并树与受检提交 0a0a54b19 相同。主线已包含环境模板和主、轻配置资格；rev450 发布回执及后续 HTTP 合同修复另行提交。[合并回执](evidence/serve-agent-environments-20261124/main.json)

候选已通过 5 MiB 内联文件的真实模板验收。SDK 提交 6,990,508 个 base64 字符，创建、读取、修改名称、清空和删除成功；超上限返回 400，原数据仍在。重新打开存储后逐字节还原文件，对调密文分段、截断或换模板均被拒绝。单次模型启动 41.320 秒，随后 Chat 答 42。首次租约因我方 CPU 测试并行被保护机制中止，保留原记录，CPU 完成后在同一规则下串行重验。下一步是让环境实例使用模板和项目工作区文件。[短验与首次中止](evidence/serve-agent-environments-20261124/large-inline.json)

冻结的 157 条推理与应用路径包含 **232 个 HTTP 方法**。rev450 声明 118 项，114 项缺少声明。候选已将五类创建操作的实际响应修正为 201；同一 API 的流式创建也返回 201，模板更新返回 200。官方与本地模板输入边界 32 例吻合，真实 TLS 业务用时 38.547 秒。其余一个成功码差异涉及微调模型删除与本机的只读模型边界。继续执行环境与其他必做接口。[方法矩阵与真实回执](evidence/serve-method-contracts-20261124/README.md)

默认已交付 **rev450**，生产服务保持 **STOPPED**。回退包模型退出与主网关故障接管分别用时 120.425 和 145.957 秒，各启动两代模型。两次恢复后均可读取原模板、接续同一工具回合，跟踪含三条 span，跨客户操作返回 404，随后 Chat 答 42。发布过程启动模型 0 次，13 份受保护文件逐字节一致。24 小时计划已完成预检，实跑由用户安排。下一项是逐方法 HTTP 合同及环境实例。[发行与回退回执](evidence/serve-agent-environments-20261124/delivery.json)

PR #70 已合入 main（cbbe6fddc）。两个 host-contracts 检查通过，合并树与受检提交相同。主线已包含 rev448 交付记录和会话跟踪实现。[主线回执](evidence/serve-agent-vaults-20261123/oauth-main.json)

执行环境与 Vault 类型图已补入发行包的 SDK 来源说明。当前候选继续托管恢复和可回退封包。[SDK 来源](../third_party/licenses/openai-node/README.md)

主、轻配置已接续同一份保密环境模板和等待回填的工具回合。轻配置读到完全相同的模板和步骤，成功修改并删除模板；工具回填后生成 3 个 span，随后分页读到配额拒绝的错误 span。两配置各启动一次，耗时 46.610 和 119.106 秒。新资格可还原 rev448 的两份记录。继续验证模型退出与网关接管。[主轻资格](evidence/serve-agent-environments-20261124/profiles.json)

模板网络策略已补验。先前候选接受了同时非空的允许列表和阻止列表；修复后同一模板上的三笔非法更新均返回 400，原配置仍可读取。受限网络下的精确阻止域名可保存。创建、更新的 OpenAPI 合同共验证 12 个例子，真实 SDK 回归用时 34.925 秒，Chat 答 42。[网络合同与原失败](evidence/serve-agent-environments-20261124/template-network.json)

执行环境模板的五项操作已通过官方 SDK 及原生 TLS 短验。客户上传真实 Files 对象、引入 57 字节内联文件、更新模板并分页读取两条记录。其他客户引用该文件、读取或删除模板均为 404。公开响应隐藏环境值、设置命令和文件内容；存储重开后可更新，跨模板解密被拒绝。单次模型启动 33.952 秒，随后 Chat 回答 42。候选公开声明为 80/157 项，默认 rev448 为 77/157 项。继续实现环境实例和工作区文件。[模板验收](evidence/serve-agent-environments-20261124/templates.json)

PR #69 已合入 main（30c537220）。两个 host-contracts 均通过，合并树与受检提交 e8132e951 相同。主线包含 rev446 交付及 OAuth 签发端临时故障处理。[主线回执](evidence/serve-agent-vaults-20261123/recovery-main.json)

官方 SDK 经原生 TLS 读取真实工具回合的跟踪。等待回填时读到 1 个已完成步骤，工具返回后读到 2 个步骤和 1 个根 span。跨回合分页及跨客户 404 通过。模型启动一次，用时 39.223 秒，查询历史发行记录得到 442。存储重开后跟踪逐字节一致，原生与可选 nginx 入口均验证了分页参数及身份。候选公开声明覆盖 78/157 个范围条目，默认 rev448 为 77/157。继续主轻配置验收及执行环境接入。[会话跟踪验收](evidence/serve-agent-sessions-20261123/traces.json)

默认已交付 **rev448**，服务意图保持 **STOPPED**。两次独立故障短验分别终止模型和主网关，各启动两代模型。接管后凭据可轮换，跨客户读取返回 404，重复回填只保存一份结果，随后 Chat 均回答 42。默认策略在连接前拒绝未配置的令牌签发端。独立回退包已注册，发布过程启动模型 0 次，13 份受保护文件逐字节一致。24 小时计划已预检，实跑交给用户。[发行、故障和交接回执](evidence/serve-agent-vaults-20261123/oauth-delivery.json)

OAuth 刷新候选已取得主、轻配置资格。主配置保存过期的 OAuth 凭据，轻配置的 SDK 只接收原 Vault 和凭据 ID，在同一个 HTTPS MCP 会话内以三个访问令牌完成一次工具调用和一次资源读取。两套配置各启动一次，分别用时 46.420 和 119.064 秒。25 项迁移 CPU 用例通过，新资格可还原 rev446 的两份原记录。首次离线准备遗漏已安装 worker 的目录，补上原路径后完成短验。下一步验证候选服务包的故障接管。[资格回执](evidence/serve-agent-vaults-20261123/oauth-profiles.json)

同一 MCP 会话已跨过两次真实令牌到期。SDK 读项目文档时，工具列出、调用、关联资源读取分别使用了三个不同的访问令牌。对端只初始化一次，工具和资源各执行一次，最后的未知回执也未被重放。22 项针对性 CPU 检查和一次 48.923 秒的模型短验通过。用户主动更改凭据会产生新的授权；旧版会话可在原凭据有效期间接续。接着做主、轻配置验收，默认仍是 rev446。[逐次交换与业务回执](evidence/serve-agent-vaults-20261123/oauth-session.json)

OAuth 刷新候选已验证临时故障恢复。HTTPS 签发端要求等待 4 秒，两次 SDK 请求均收到 503，签发端只收到一次请求；等待期过后，原凭据成功续期，模型读回项目文档。随后丢失一次轮换回执，下一次请求得到 409，Chat 仍正常。16 项 CPU 检查通过，模型启动一次，短验用时 49.949 秒。继续验证执行中的续期和受管配置。[短验回执](evidence/serve-agent-vaults-20261123/oauth-temporary.json)

PR #68 已合入主线。两项远端 host-contracts 通过；合并提交 `004153a4d` 与受检提交文件树相同，包含 Vault 的创建、归档、凭据轮换和主、轻配置业务接续。[主线回执](evidence/serve-agent-vaults-20261123/main.json)

OAuth 自动刷新候选通过官方 SDK 业务短验。隔离的 HTTPS 令牌端点签发新访问令牌和轮换令牌，模型用新授权读取项目文档，准确引用第 1–3 行。第二次交换消耗了轮换令牌并丢失回执，重试收到 409，对端观察到总共两次交换，随后 Chat 正常回答 42。15 项 CPU 检查通过，单次模型启动 46.885 秒。继续验证临时错误重试和执行中令牌续期；默认 rev446。[OAuth 验收](evidence/serve-agent-vaults-20261123/oauth.json)

默认已交付 **rev446，STOPPED**。在隔离托管服务分别终止模型和主网关后，新进程均保留原客户的 Vault 凭据；轮换成功，其他客户删除为 404，归档后禁止新绑定。相同工具结果回填两次只保存一份，随后 Chat 回答 42。发布未启动生产模型，13 份受保护文件保持原字节，独立回退包已注册。24 小时计划已预检，留给用户执行。[发行与交接](evidence/serve-agent-vaults-20261123/delivery.json)

主配置保存的 Vault 凭据已由轻配置实际接续。轻配置只收到原凭据 ID 和服务地址，经 HTTPS 读取项目资料并准确引用第 1–3 行；归档后新绑定、跨租户读取均为 404。两套配置各启动一次，153 次 NVML 采样正常。独立 OpenAPI 已达 2,126,486 字节，封包读取边界已修复，复用了同一批业务原件。默认仍为 rev444、STOPPED；继续托管故障接管与可回退发行。[主轻资格](evidence/serve-agent-vaults-20261123/profiles.json)

PR #67 的两项远端 host-contracts 均已通过。rev444 的托管恢复、独立回退包和长稳交接已进入 main；合并提交 c3a9bd91d 与受检提交 8b3df89ea 的文件树一致。[主线回执](evidence/serve-agent-sessions-20261123/recovery-main.json)

官方 SDK 通过原生 TLS 和带凭据的 HTTPS MCP 读取了本项目文档第 1–3 行，回答准确引用 `[docs/MODEL.md:L1-L3]`。对端记录 1 次工具调用和 1 次资源读取；错租户、错目标及归档返回 404，自动选择遇到两份匹配凭据返回 409。后台目录误阻止推理和续答误用采样索引的两次原失败均已修复。29 项针对性 CPU 用例通过，最终单启动 46.750 秒，默认仍为 rev444。后续继续 OAuth 刷新、托管环境及主轻配置交付。[执行验收](evidence/serve-agent-vaults-20261123/mcp.json)

PR #67 首轮一项远端检查在快照清理丢回执的故障用例开始失败，随后多项测试无法取得对象控制器。夹具原先只等排队请求清空，且把健康替代进程的启动也限为 100ms。现等待实际回收计数与启动数一致，健康操作使用正常时限，真实丢回执仍受独立的 250ms 清理时限约束。39 项快照及上传回归均通过，保留远端原失败。[复验回执](evidence/serve-agent-sessions-20261123/snapshot-reap.json)

Vault 凭据的 5 项管理操作已通过官方 SDK 和原生 TLS。静态 Bearer、OAuth 与环境变量凭据可创建、轮换、按元数据分页并归档；公开响应隐藏令牌，父 Vault 归档时原子撤销三份凭据。换客户或 Vault 读取为 404，切换认证方式为 400。一次真实启动后 Chat 回答 42。候选公开声明覆盖 77/157 个范围条目，默认 rev444 保持 STOPPED。下一步验收实际 MCP 目的地上的授权使用。[凭据验收](evidence/serve-agent-vaults-20261123/credentials.json)

Vault 候选经官方 Node SDK 和原生 TLS 完成创建、筛选分页、更新和归档。真实模型在绑定 Vault 的会话回答 42；其他客户读取及绑定为 404，归档后新绑定为 404，旧会话仍可回读原引用。单启动 34.449 秒。候选 OpenAPI 新增 2 条路径、5 项操作，G00 的 157 项中已有 75 项具备公开操作声明。当前默认仍是 rev444；继续凭据子资源及与执行器的接入。[验收回执](evidence/serve-agent-vaults-20261123/acceptance.json)

默认已发布 **rev444**，服务意图为 **STOPPED**。模型进程退出、主网关致命退出两种实际托管故障各启动两代模型。新进程均接续原回合待回填的工具，同一结果提交两次只保存一份，其他客户读取为 404，随后 Chat 回答 42。回退包已注册，发布前后客户端与恢复状态的 13 份文件逐字节一致。24 小时计划已预检，由用户运行。[发行、故障与交接回执](evidence/serve-agent-sessions-20261123/delivery.json)

PR #66 的两项远端检查通过，合并提交 `5806ed388` 与受检提交文件树相同。G00 冻结的 157 个推理与应用路径或选择器中，发行 OpenAPI 已声明其中 73 个的至少一项操作，另 84 个尚无匹配声明。此计数不代表逐方法业务验收。88 个云平台管理条目继续按用户决定排除。[主线回执](evidence/serve-agent-sessions-20261123/main.json) · [逐条对照](evidence/serve-agent-sessions-20261123/scope-routes.json)

主配置生成的真实工具调用已由轻配置接续。官方 Node SDK 用同一结果回填两次，原回合只保存一份结果并回答 442。保留夹具的 3 RPM 上限后，第 4 笔推理准确返回 rate_limit_exceeded，原回合的失败可回读，会话仍可使用。窗口恢复后续问再答 442。主、轻各启动一次，146 次 NVML 采样；默认 rev442 仍为 STOPPED。[资格与原失败记录](evidence/serve-agent-sessions-20261123/profiles.json)

会话的 7 条路径、11 项操作已列入发布用 OpenAPI。创建时的 JSON 或 SSE、事件订阅的 SSE、提交事件的 202 空响应、Beta 请求头和列表元数据筛选都有合同回归。原生入口与可选 nginx 逐路由转发通过。PR #66 首轮 CI 的合同遗漏已修复，等待远端复检。

客户端只有一个数据配额和一个控制配额时，官方 SDK 能在真实模型生成过程中取消回合。此时另一个会话尝试启动推理得到 429；释放配额后以同一个键重试成功，历史中恰好多一个回合。还修复了可选 nginx 监督器拒绝事件通道的 403。10 项 CPU 检查及两种入口的转发均通过。 下一步验证跨主轻配置接续原工具调用。[业务回执](evidence/serve-agent-sessions-20261123/admission.json)

官方 SDK 经原生 TLS 取消等待工具的回合和正在生成的回合，流中各有一个取消终态。迟到的工具结果收到 409，另一客户取消收到 404，重发旧取消键后下一回合正常答 42。9 项 CPU 检查覆盖部分结果留存、恢复前撤销排队工作、会话隔离及原有 Batch 和 Responses 取消。首轮短验因夹具修改了 SDK 不允许更新的字段而返回 400，已保留。 接着验证单数据槽的取消和后续模型工作准入。[回执](evidence/serve-agent-sessions-20261123/cancel.json)

PR #65 的两项 host-contracts 已通过，受检提交 1d57e0897 与主线合并提交 92eef5137 的文件树一致。rev442 注册配置及交付记录已进入主线。[主线回执](evidence/serve-agent-registration-20261123/main.json)

官方 Node SDK 经原生 TLS 修改会话设置，按 Agent ID 与两个元数据键筛选出一条记录。另一客户列表为空、修改返回 404，清除设置后原筛选同样为空。原回合正常答 42。4 项 CPU 用例覆盖跨存储分页、旧回合快照、回填及保留关系，两种入口的实际转发通过。开销配置的存取已验，费用结算另行验收。[会话设置验收](evidence/serve-agent-sessions-20261123/settings.json)

Managed Agent 流式工具短验通过。首次官方 SDK 在函数参数尚未齐备时就按 item.added 调用本地工具，回填得到 409。修复后只在持久化交接成功后向 SDK 公布可调用项。创建流 26 个事件，工具只执行一次；从空闲会话订阅的下一回合 19 个事件，两次均返回 442，未重复调用旧工具。跨客户订阅 404。继续完善会话管理、取消和恢复。[流式验收](evidence/serve-agent-sessions-20261123/stream.json)

官方 SDK 的真实模型经原生 TLS 调用 read_release_record，从本项目发行回执读出 442，并在同一回合给出正确答案。SDK 重发同一结果得到 202；变更载荷 409、其他客户端 404，只保存一份工具结果。计入两步共 876 tokens。并发 CAS 失败后的重复回执还通过 CPU 验证。下一步继续流式、取消与恢复。[工具闭环](evidence/serve-agent-sessions-20261123/tool-round.json)

PR #65 的首轮 CI 发现 Conversation 用例误包含 Agent 配置路由，网关夹具缺少 Agent ID 和上游路径。已校正分类并单独断言 Agent GET、POST、DELETE 与 Conversation 拒绝结果。两项 C++ 合同、可选 nginx 及已封包原生网关的实际转发检查通过，继续等待两项远端 host-contracts。

Managed Agent 初始非流式回合已通过官方 Node SDK 和真实模型短验。SDK 经原生 TLS 提交发行记录，模型答 442，回读 112 个输入和 4 个输出 token、分页消息及持久化回合；跨客户读取和删除后回读均为 404。保留两次夹具失败。rev442 默认仍为 STOPPED。继续事件、工具回填及后续回合。[会话短验](evidence/serve-agent-sessions-20261123/README.md)

标准 Beta Agents 配置已通过官方 Node SDK 的原生 TLS 短验。两个不同客户端验证了配置隔离，跨模型进程重启后仍可读取和修改七类工具配置。五个 HTTP 操作覆盖 157 条范围内路径中的两条。主轻资格已通过，轻配置可在接管主配置后更新和删除原对象。轻资格文件从 8,385,882 降至 5,451,698 字节，可逐字节还原旧资格。rev442 已发布，默认保持 STOPPED。真实托管接管后旧配置、单终态和 Chat 均可使用。24 小时计划完成预检。[发行与交接](evidence/serve-agent-registration-20261123/delivery.json)[验收与当前边界](evidence/serve-agent-registration-20261123/README.md)

PR #64 两项 host-contracts 通过，已合入 main（6f0ffca0f）。合并树与受检提交一致。rev442 注册配置和交付记录见 PR #65。

默认已发布 **rev440，STOPPED**。模型骤停后 SDK 保留原代理输出并收到一个中断终态；网关致命退出后注册回退包接管，续读到旧模型排空前提交的 wait_agent，随后 Chat 答 42。用户 24 小时计划已固定。NVML 冷启动通过原包预检，设备仍由相机与 jtop 持有。[交付回执](evidence/serve-responses-agent-interruption-20261123/delivery.json) 模型步骤排空、RPM、TPM 与非法预约现在各有对应说明。9 项针对性 CPU 检查通过。候选经原生 TLS 和真实模型验证。代理创建子任务后，合法父进程通过配额管理通道发起排空；SDK 收到准确的 service_draining 说明，已提交输出及唯一失败终态可回读，另一客户 404。 当前 rev440 的排空错误码正确、提示仍是旧文案。[排空提示检查](evidence/serve-responses-agent-interruption-20261123/draining-message.json)

主、轻配置各从同一份 rev438 故障原件恢复一次，两次均在首读提交失败终态并保留两项输出，84 次设备采样正常。两份新资格逐层重建旧资格，自动切回有该缺陷的 rev438 已拒绝。待托管主备接管和发行。[主轻资格](evidence/serve-responses-agent-interruption-20261123/profiles.json)

rev438 的后台托管代理在模型退出后卡在 `in_progress`。候选修复已用原故障对象验证：首读返回 `failed`，从断点只收到一个终态事件，已保存的调用和输出一致，另一客户收到 404。8 项 CPU 用例通过；主轻配置及发行继续验收。[故障现场与恢复记录](evidence/serve-responses-agent-interruption-20261123/README.md)

默认 **rev438，STOPPED**。原生维护修复已封包并通过实际入口，rev436 已注册为回退包。PR #62 两项检查通过并合入 main。首笔 WebRTC 在缺少可选组件时得到媒体专属 503，随后 Chat 答 42；历史通用 503 根因待证。[发行与冷启动证据](evidence/serve-native-maintenance-delivery-20261123/README.md)

上一发行已发布至 **rev436，STOPPED**。主网关致命退出后，注册回退包再次完成父子推理，能按身份回读故障前的完整输出。归档已满的发布意图与版本注册时修复了新旧根交接的维护死角，修复后的工具已在实际部署使用。[发行、恢复与长稳入口](evidence/serve-responses-agents-delivery-20261123/README.md)

主轻两套正式配置都已完成父子代理推理、Chat 和 WebRTC。轻量配置按身份读回主配置的代理输出。已修复 rev434 旧资格标签导致的恢复来源拒绝，保留原始失败。继续托管恢复和可回退发行。[主轻验收](evidence/serve-responses-agents-profiles-20261123/README.md)

托管子代理的六种动作均通过官方 SDK 跨轮业务。父代理中断了尚未运行的任务，重新分配、发送新值、列举和等待后，子代理只运行一次并回答 47。40 个事件通过 schema，回读成功且另一客户被拒。下一步验证主轻配置与恢复。[跨轮记录](evidence/serve-responses-hosted-agents-20261123/cross-round.json)

具名多代理历史已随 PR #61 合入 main。托管调度候选已在 Thor 完成真实父子推理。父代理创建并等待 reader，两者均答 37，24 个原生 TLS 流式事件及存储回读通过。首次真实业务暴露的跨轮调用 ID 冲突已修复。下一步覆盖独立轮次的中断、其他动作组合、恢复与可回退发行。[调度验收](evidence/serve-responses-hosted-agents-20261123/README.md) · [历史验收](evidence/serve-responses-agent-history-20261123/README.md)

此前默认 **rev434，STOPPED**。Responses Beta 已封入主包与独立回退包，实际网关致命故障后的模型接管、Beta 与 Chat 历史回读和 WebRTC 均通过。24 小时计划已固定到 rev434，由操作员执行。[发行与长稳入口](evidence/serve-responses-beta-delivery-20261123/README.md)

Live、SDK 默认 Beta、主轻资格、准入修复及 rev434 发行记录均已合入主线（PR #58、#59、#60）。启动期通用 503 仍待定位。[主轻证据](evidence/serve-responses-beta-profiles-20261123/README.md)

rev430 的实际监控响应增加了三个 Live 旁路指标。验收观测器现支持完整新组并保留旧 v5 回读，首次短稳失败保留；40 项 CPU 检查和首周期原始 HTTP 指标重放通过。继续验证正式短稳工具与当前包的配合。

默认部署 **rev430，STOPPED**。Live 主包和独立回退包已注册，默认 CLI 检查通过。实际网关致命故障后，第二代模型接管，官方 SDK 两次 WebRTC、两次 Chat 和跨代存储回读通过。下一步核对主线 CI、定位启动期通用 503，并推进余下接口和恢复组合。[交付与回退证据](evidence/serve-live-default-20261123/README.md)

Live 托管候选已在可选媒体运行库存在和缺失两种环境完成短验。网关恢复后的官方 SDK 会话、Chat 与存储通过；缺 ICE 时已就绪核心继续服务。一次启动初期通用 503 仍待定位。默认 rev428，下一步注册同能力候选并验收回退。[部署与实测](evidence/serve-live-managed-workers-20261123/README.md)

Live 正式主轻资格已封存。两份新记录均可还原旧版完整业务，显式正向迁移通过，跨能力自动回退被拒绝。恢复包 v28 核对实装媒体程序。默认 rev428；继续真实托管候选。[正式资格与兼容边界](evidence/serve-live-registry-20261123/README.md)

Live 最新引擎的两套实际 HTTP 容量、内存准入、工作程序与业务回执已绑定到封包输入，旧验收文件可独立重放。两组正例和九个反例通过，继续封入正式托管资格。[主轻输入](evidence/serve-live-profile-observations-20261123/README.md)

已用 rev428 同一组真实主包、回退包在私有部署触发主网关 SIGABRT。一次设备探测后，第 2 代模型接管并答 42，可读取第 1 代已存回答；正式部署保持停止。[自动版本回退验收](evidence/serve-control-fallback-20261123/README.md)

正式默认部署已发布到 **rev428**，通过默认 CLI 的 check、发布和版本状态检查。保持 STOPPED，回退包已注册；模型、配额和容量沿用原配置。继续正式 Live 主轻配置封包与恢复验收。[正式部署回执](evidence/serve-control-delivery-20261123/README.md)

已修复注册控制包在模型启动前的超时。真实网关故障恢复后模型保持第 1 代，前后 Chat 均答 42，已存回答可取回。67 项 Python、12 项原生检查通过。继续停止状态默认发布及正式 Live 候选。[启动与恢复验收](evidence/serve-registered-startup-20261123/README.md)

真实默认部署的 4 条过期发布请求已移入可恢复归档，现占 124/128；66 项受保护文件摘要一致。控制包首次业务启动另暴露版本日志 prepare 超时，尚未放行模型。继续定位后重验，默认 rev426 保持停止。[维护验收](evidence/serve-model-history-maintenance-20261123/README.md)

STOPPED 发布已支持把模型历史凭据固定在原事务中。48 项 CPU 检查覆盖指针切换中断后的重试、过期目标拒绝和既有回退预算。真实 rev426 的发布前任与回退包已通过只读预检，发布请求目录占用 128/128，继续可恢复归档与真实管理版本交付。[事务验收](evidence/serve-model-history-publication-20261123/README.md)

已用封存的管理工具完整重放停止部署的 12 条版本注册，涉及 12 份历史包，共用同一份已审计的模型资产清单。原始发布、业务凭据、兼容性与注册绑定均通过；普通运行选择继续拒绝过期包。待接入停止状态的发布事务并验证正式 Live 候选的恢复和切换。[历史与验证边界](evidence/serve-model-rollback-history-20261123/README.md)

版本选择器可使用发布决定、实际业务验收、模型内容报告和上游索引四份固定凭据识别 rev426 的独立回退包。主机安装选择器现按 v18 至 v27 各自的源码清单校验。65 项 CPU 检查及真实封包来源复核通过。默认部署仍为停用的原包，下一步处理该状态的事务修复及 Live 正式候选。[注册与主机选择验收](evidence/serve-model-rollback-registration-20261123/README.md)

发行配置 schema 已补齐实际 HTTP 返回的七个顶层字段及追踪启动状态，包括 SIP、TTS、语音注册和追踪健康。两代候选的四份原始主轻响应均通过独立与内嵌 schema。[验证记录](evidence/serve-live-config-schema-20261123/README.md)

rev426 的独立回退包已由真实守护器启动到 READY，经原生网关完成 Chat=42。原包记录中 ctime 变化的 196 个文件已逐个匹配两个固定发布者版本，读取 83,995,035,950 字节。默认入口仍指向停用的原包；继续正式版本注册与切换验收。[模型审计与回退业务](evidence/serve-model-ctime-rollback-20261123/README.md)

认证 `/v1/capabilities` 已修正 Live 和 Realtime 的过期声明。主轻两套实际引擎现在都列出已执行的会话、WebRTC 呼叫、SIP 控制及临时凭据兑换入口。16 项原生能力测试、6 项迁移检查和两套配置的实际 SDK/Chat 均通过。[声明与证据](evidence/serve-live-discovery-20261123/README.md)

主配置与轻量配置已在同一严格 GPU 租约通过 Live 业务短验。两次启动使用实际托管命令和已固定身份的媒体程序；均完成 WebRTC 创建、数据通道开关及 Chat=42。主配置创建的 Conversation 在轻量配置中仅原客户端可读。正式包的守护器恢复和版本回退仍在推进。[业务与边界](evidence/serve-live-primary-light-20261123/README.md)

托管包已支持选配三个安装后的媒体程序，按引擎与发行验收记录绑定 SHA-256。真实 SDK 使用被改变的 WebRTC 程序收到 503，原模型的 Chat 返回 42；放回合格文件后，同一模型上新会话收到 201 并完成数据通道开关。信令与 RTP 的固定身份 CPU 短验也已通过。继续正式主轻组合的封包、恢复和回退。[验证记录](evidence/serve-managed-worker-binding-20261123/README.md)

托管服务可选配 WebRTC 本机地址和 SIP 中继配置。实际引擎在封包时读取私有文件，启动及恢复时对读取到的同一批字节核验 SHA-256。严格 GPU 租约内，替换为另一份语法有效的中继配置后，SIP 报告一次激活失败，同一模型仍通过 Chat 返回 42。六项 CPU 检查覆盖从 CLI 封包、外部文件消失、非法地址到自动回退授权边界。继续媒体程序身份与主轻恢复。[验证记录](evidence/serve-managed-trunk-binding-20261123/)

原生 `q4t service prepare` 已补齐 Live 录制开关，并修复管理工具快照缺少原生来源、无法首次封包的问题。实际 CLI 的首次封包、父包生成子包、启用或省略录制、来源不符拒绝，以及离线回退共 11 项检查通过。继续媒体程序身份绑定、可选中继配置和主轻恢复，默认 rev426。[封包及回退](evidence/serve-recovery-recording-option-20261123/README.md)

WebRTC、SIP 信令与 SIP 媒体已有显式 CMake 安装组件。三个可执行文件迁移至新目录后通过 CPU 的 WebRTC/Opus 和 SIP/SRTP 回环，安装产物不含开发目录搜索路径。下一步将安装后身份和可选中继配置绑定到托管包，验证组合恢复及可回退发行。默认 rev426。[安装与回环证据](evidence/serve-live-worker-install-20261123/README.md)

具名工具的字符串枚举已修复一处可复现的 502 路径。约束解码器允许的参数值两侧空白现在能正确解析，枚举值自身带空白仍可精确区分。12 项 CPU 检查通过；同一电话场景完成实际工具回填和 rev426 播报，挂断后 Chat=42，GPU 已释放。原先那次 502 缺少原始参数，仍保留。继续托管组合与可回退发行，默认 rev426。[复现与业务验收](evidence/serve-tool-enum-padding-20261123/README.md)

Realtime 临时凭据已验证入口与模型的换代边界。入口异常退出后，同一凭据在原模型上可新建会话；撤销一个签发 Key 后，另一客户仍可连接。即使 TLS、客户 Key 和私有绑定都相同，新模型仍拒绝旧凭据，新签发可用。两代普通 Chat 均返回 42。README 的可选 nginx 前置示例已修复 WebSocket 升级，5 项进程回环通过。继续托管组合、旧式 nginx 独立鉴权模式及发行，默认 rev426。[恢复与前置记录](evidence/serve-realtime-client-recovery-20261123/README.md)。

Realtime 临时凭据已通过两个真实 WebRTC 业务场景。对话调用保留文本模态和手动音频设置，按连接覆盖指令并回答 42。仅转录的凭据在独立 Opus 音轨上识别出“请查询当前项目版本号。”，切换为对话类型得到 400。通过轮 47.60 秒、同模型 Chat=42，GPU 已释放。下一步为凭据恢复、可选前置组合及发行，默认 rev426。[配置与媒体证据](evidence/serve-realtime-client-rtc-20261123/README.md)。

Realtime 临时凭据已通过原生 TLS 和官方 SDK 的对话与转录验收。相同客户的长期 Key 与临时凭据共享准入；到期的新连接返回 401，已建立会话继续回答 42。真实录音转录为“请查询当前项目版本号。”。1 次启动，51.89 秒，GPU 已释放。继续 WebRTC 临时凭据、组合恢复及发行，默认 rev426。[签发和兑换证据](evidence/serve-realtime-client-issuer-20261123/README.md)。

Realtime 短期凭据的本机签发与兑换组件、对话及转录类型已通过 7 项原生和 7 项公开合同检查，508 个 SDK 样例零差异。并发签发、客户隔离、到期回收及继续持有已兑换的配置均已验证。公开 HTTP 签发、原生入口兑换和实际客户端业务待接通。[凭据合同](evidence/serve-realtime-client-secret-contract-20261123/README.md)。

已修复两种入口对 Realtime 旁路连接的误限流。持有主 WebSocket 的客户现在还能同时接入两个合法旁路，第三个收到 429。原生与可选 nginx 各保留一条原始失败，4 项进程回环通过。[容量回归](evidence/serve-realtime-sideband-capacity-20261123/README.md)。

Realtime WebRTC 创建与挂断已通过 Thor 本机原生 TLS 和官方 JS SDK 短验。裸 SDP 及带配置的 multipart 均返回 201，所属客户端的旁路与音轨操作同一会话，其他客户得到 404。一通 Opus 语音查询完成工具回填并播报 rev426，挂断后 Chat=42。67.30 秒，GPU 已释放。接下来补临时客户端凭据及组合恢复、发行，默认 rev426。[真实通话和入口回归](evidence/serve-realtime-webrtc-create-20261123/README.md)。

Realtime 电话打断已通过默认对话的真实业务短验。应用手动停播及来电方实际插话后，同一语音项分别保留 985 和 1,702 毫秒，取回字节均为原 PCM 的精确前缀，转录清空。两次挂断后 Chat 正常、GPU 释放。一次 NVML 环境中断和一次命名工具返回 502 均保留；工具调用失败的根因仍需定位。下一步是 Realtime WebRTC 建连、临时凭据和剩余组合交付，默认 rev426。[打断验收](evidence/serve-realtime-call-playout-20261123/README.md)。

Realtime 独立接听和按 `call_id` 接入的官方 SDK 旁路已通过 Thor 原生 TLS 验收。一通加密 Opus 来电完成按键、语音查询、真实工具回填及播报 rev426。迟到的同客户旁路拿到当前会话，其他客户接听、挂断与旁路均得到 404。通过轮 68.48 秒，普通 Chat 回答 42，GPU 已释放。前两轮分别因简繁写法和客户端语音输出预算不足失败。本轮默认发行仍为 rev426。[业务证据](evidence/serve-realtime-sip-accept-20261123/README.md)。

Realtime 拒接、转接的运行时输入和公开合同已对齐官方 SDK 自身类型。492 个 SDK 正反例零差异。一次真实来电验证 `reject(id, null)` 得到远端 603，而 `{status_code:null}` 得到 400，通话保持可处置。37.49 秒，普通 Chat 及清理通过。该轮验证了独立 Realtime 接听的扁平输入。[验收与边界](evidence/serve-realtime-sip-control-contract-20261123/README.md)。

Live SIP 双向电话按键已通过 Thor 原生 TLS 短验。电话发送的 `#` 在 SDK 旁路只出现一次，连续发送的两个 `*` 各自在电话对端解密成功；未协商的按键得到关联错误。按键后同一通话继续查询项目资料并播报 rev426，挂断后 Chat=42。45 项针对性检查通过。短验 64.44 秒，GPU 已释放。下一项为 Realtime 独立接听及按 call ID 接入旁路，默认发行仍为 rev426。[业务验收与原失败](evidence/serve-live-sip-dtmf-20261123/README.md)。

官方 Live 和 Realtime SDK 的电话转接已在 Thor 原生 TLS 上通过。一次模型启动、同一通电话的三次转接分别验证了中继拒绝、受理后目标忙线、受理后目标接通。随后原通话仍完成真实项目资料查询并播报 rev426，挂断和普通 Chat 均正常。63.14 秒，GPU 租约已释放。电话部分继续 DTMF 和 Realtime 独立接听。[转接验收](evidence/serve-live-sip-transfer-20261123/README.md)。

官方 Live SDK 已通过原生 TLS 接听电话。最终候选一次启动完成两通电话：第一通的媒体进程在 ACK 前被暂停，HTTP 返回 503，中继主动挂断并释放资源；第二通由同一模型从加密 Opus 语音识别“请查询当前项目版本号。”，客户端回填真实记录后播报 rev426。主动挂断、旁路终态和普通 Chat=42 均通过，65.96 秒。之前一次与本项目 CPU 夹具重叠的 ENV_ABORT 单独保留。下一步是转接、DTMF 与 Realtime 独立接听。默认 rev426。[验收与回执](evidence/serve-live-sip-accept-20261123/README.md)。

原生电话中继在一通真实本机电话中完成接听应答、远端 ACK、G.711 加密传音和双方挂断。组合回环 24 项通过。主动挂断能区分远端 200、481 和连接丢失。下一步将接听、媒体所有权与 HTTP 客户绑定，验证语音业务。[电话对话记录](evidence/serve-sip-dialog-20261123/README.md)。

独立电话媒体进程已在 Thor 上完成 Opus、PCMU、PCMA 双向加密语音和加密 RTCP 回执。9 项回环检查通过，修复关闭竞态后三种编码器共 24 次排空通过。接下来把安全媒体连接到中继接听、远端 ACK、挂断和应用会话。[验收与原失败](evidence/serve-sip-secure-media-20261123/README.md)。

同一入站电话现可按部署订阅 Live、Realtime 或两种签名通知。两个独立操作 ID 共用最终回执；官方 Realtime SDK 省略拒接参数时，SIP 对端实收 603、ACK 后 HTTP 200，随后使用原 Live ID 得到 404。36.08 秒短验、后续 Chat=42 及资源回收通过。下一项接听、双向安全媒体和已接通电话控制。[真实 SDK 和 CPU 竞争验收](evidence/serve-realtime-sip-reject-20261123/README.md)。

原生 serve 已接入按客户绑定的电话中继。签名回调通过官方 SDK 发出拒接，另一客户得到 404，所属客户在电话对端确认 486 后得到空正文 200。首轮暴露通知进程随启动线程退出的问题，CPU 复现修复后，第二轮 GPU 短验 37.54 秒通过，随后 Chat 返回 42。默认 rev426，后续继续 Realtime 电话控制、接听与安全媒体及组合发行。[实测与原失败](evidence/serve-live-sip-reject-20261123/README.md)。

Live 来电签名 webhook 已通过实际 SIP 和 HTTPS 两个对端。官方 SDK 对真实 POST 验签，307、503、错误 CA、发送进程退出及慢接收端均已覆盖。正式候选的专用进程通过 14 项回环，拒接/ACK 可在通知挂起期间完成。下一步接入 serve 部署与客户 HTTP 操作。[真实验收](evidence/serve-live-sip-webhook-20261123/README.md)。

SIP 私有来电通知已保留原始有序头字段，过滤鉴权字段；SDP 仅可由同身份所有者读取。模拟通知接收端积压时，新来电收到 503，积压前的通话仍能完成拒接和 ACK。9 项回环通过。下一步接入签名业务通知、公开操作及 SRTP。[元数据与背压验收](evidence/serve-live-sip-invite-20261123/README.md)。

独立 SIP 中继已能在双向 TLS 上接收多路来电、校验客户身份、处理取消和拒接，并用远端 ACK 确认最终答复。Thor 上 6 项真实回环检查通过，含同 CA 错误中继和 30 秒超时。后续需将来电通知、HTTP 接听和 SRTP 媒体连到 Live 会话。[信令实测](evidence/serve-live-sip-trunk-20261123/README.md)。

SIP 接听配置已经接入原生会话所有者，HTTP 包装中的 `session.type=live` 校验后才进入通用启动配置。拒接码、转接 URI 和旁路 DTMF 按电话合同校验。15 项针对性 CPU 用例通过，公开电话入口仍待接入真实 SIP 对话与 SRTP 媒体。[验收与待办](evidence/serve-live-sip-contract-20261123/README.md)。

Live 已能从已完成的录制会话创建独立 WebSocket 或 WebRTC 子会话。官方 SDK 通过原生 TLS 实测两种入口，其他客户端均收到 404。子会话逐项继承 9 条前端历史和有效指令，没有重跑原查询，收到新请求后用语音回答 rev426。先前一次只播报 rev，保留质量失败。WebRTC 权限、后续 Chat=42 和资源回收通过；工作分支尚待组合发行。下一项是 SIP 电话接入。[测试记录](evidence/serve-live-fork-http-20261123/README.md)。

显式录制的 Live 会话已在正常关闭时原子保存录音与私有对话状态。一次真实资料查询留下 9 条前端历史、1 对委派调用与结果、关联音频消息的识别文本及最终回答 rev426。首轮驱动误按裸字符串比较转录，保留 FAIL；原件复核及 6 个反例通过。下一步将这些状态接到 WebSocket 和 WebRTC fork 启动路径。[存储与验收](evidence/serve-live-fork-state-20261123/README.md)。

同身份的官方 SDK 已能旁路接入进行中的 Live WebRTC 通话，断开期间主端可继续控制，重连按原 ID 回放最近三秒的事件。修复了旁路关闭时主端可能丢失终态的问题。修复后的短验为 38.89 秒，主端收到终态，旁路正常关闭，随后 Chat 返回 42，资源已回收。另行校正媒体创建成功状态码，官方 SDK 通过原生 TLS 实收 201 Created，46.38 秒。下一项是已存储会话的 fork，其后继续 SIP 和可回退发行。[两轮实测](evidence/serve-live-sideband-20261123/README.md)。

Live WebRTC HTTP 创建已通过真实 SDK、受限前端与项目资料语音闭环。一次 GPU 启动 66.40 秒，原生 TLS 接收 SDP，通话中同客户端再次创建收到 429，模型转录正确、回填后播报 rev426，关闭后普通 Chat=42。已释放客户端名额、主机预算和 GPU 租约。继续同身份旁路、fork 和 SIP 控制。[验收与边界](evidence/serve-live-media-create-20261123/README.md)。

Live 增加 WebRTC 前端事件权限校验及原生 PCM 规划。验证了空名单、精确嵌套 Responses 选择、256 项边界，以及协商格式和公开会话字段的区别。13 项针对性 CPU 检查通过；服务端 HTTP 创建、实际通话的权限执行和旁路仍在接入。[权限与格式验收](evidence/serve-live-media-policy-20261123/README.md)。

修复原生网关与模型对 Live 显式 WebSocket 子协议选择不一致的问题。两个进程使用共同函数选择 `live` 或 `realtime`。8 项 HTTP 检查、9 项实际入口进程检查和 1 项打包来源检查通过。真实模型和原生 TLS 验证了三种 101 握手，Live 正常启动和关闭，Chat=42。单次启动 36.60 秒，已释放 GPU。[握手与验收](evidence/serve-live-subprotocol-20261123/README.md)。

WebRTC 独立媒体进程已在 Thor 上完成回环 ICE、DTLS 证书绑定、SRTP 双向音频和 SCTP 命令验证。Opus、PCMU、PCMA 均在关闭数据通道后继续传音；无插件、错误证书和启动超时均已验证。此阶段还未接入 Live HTTP 创建及模型。[传输实测](evidence/serve-live-webrtc-media-20261123/README.md)。

已补齐语音、追踪、Decisions 和录音的公开协议。90 个 OpenAPI 操作覆盖运行时 91 项路由，转录由同一路径的查询参数选择。原生及可选 nginx 入口均已核对 73 个 HTTP 模板，三种 WebSocket 握手通过可选前置。修复了已存储 Chat 音频与缓存标记的悬空引用。[协议与入口验证](evidence/serve-voice-public-contract-20261123/README.md)。

Live 录制已通过真实 SDK 和项目资料语音闭环。下载 655,107 帧 WAV，双声道逐样本与原始输入和线上输出吻合。发布前及跨客户端均为 404，正常关闭后 Chat=42，GPU、端口和锁已释放。接下来是媒体会话旁路、fork 和原生传输。[真实录音验收](evidence/serve-live-recording-http-20261123/README.md)。

Live 会话的显式录制、隔离存储和同身份 WAV 下载已接到原生入口。16 项原生 CPU 检查、4 项部署配置检查通过，存储写入失败后已有会话继续完成语音。[存储与故障边界](evidence/serve-live-recording-store-20261123/README.md)。

录制链路的双声道 WAV 编排已通过 6 项 CPU 检查，支持 PCM 与 G.711。正在接入持久化和下载。[波形验证](evidence/serve-live-recording-wave-20261123/README.md)。

Live 显式与语音委派、双向转录触发已通过真实 SDK 短验，四次分类和两次语音模型执行共用同一客户端的单个数据名额。项目查询、语音 rev426、正常关闭及后续 Chat=42 均通过。继续可选录制、内容下载、旁路与 fork。[主连接验收](evidence/serve-live-decisions-20261123/README.md)。

原生 `POST /v1/decisions` 已通过真实 OpenAI SDK 多题、正反判断、缓存与计量短验。第二次请求命中 1,454 个共享 tokens，三个请求结算 3,660 tokens，后续 Chat 回答 42。27 项 CPU 检查通过，默认仍为 rev426。[业务证据与原失败](evidence/serve-decisions-http-20261123/README.md)。

Decisions 标准请求与答案合同通过 14 项 CPU 检查，包含工具输入归属、强类型选择、有序评分、单题拒答和真实用量字段。模型取分、HTTP 执行及 Live 自动触发继续。[合同与验证](evidence/serve-decision-plan-cpu-20261123/README.md)。

Live Decisions 已接入会话条目的追加、删除和快照。7 项针对性 CPU 检查通过，实际引擎零警告构建，新增 GPU 启动 0。模型评估和转录触发器待接通。[条目合同与证据](evidence/serve-live-decision-items-cpu-20261123/README.md)。

Live 服务端 Responses 已通过真实原生 TLS/WSS 工具闭环。客户端实际读取项目资料并回填，后台文本和前台语音转录均为 rev426，收到 107,520 字节 PCM，正常关闭后普通 Chat=42。三次查询客户端准入，结算 1,279 tokens。一次独占短验 61.930 秒，63 次 NVML 正常并释放资源。前一轮 NVML 中止的原始记录保留。此前 70 项 CPU 验证仍有效；听感待验，默认发行保持 rev426。继续 Decisions 和其他计划项。
[真实业务验收](evidence/serve-live-responses-http-20261123/README.md) · [CPU 检查](evidence/serve-live-responses-execution-cpu-20261123/README.md)。

Live 委派的事件包装与工具回填通过 13 项 CPU 检查。真实 Responses 输出器的逐项
完成事件决定可回填的调用；程序父调用、MCP 审批 ID 和客户端工具结果分别核对。
提前续接须等工作线程退出，后来出现新调用则需要补结果并再次续接。
正在绑定原生请求执行入口。[续接记录](evidence/serve-live-responses-continuation-cpu-20261123/README.md)。

Live 服务端 Responses 委派配置通过 27 项针对性 CPU 用例。客户端收到的会话
快照移除 MCP 凭据；无效配置在确认后报告并关联原命令，修正后同会话可继续。
旧校验无法放行新设置。实际模型委派、工具回填与语音回传仍待接入和短验。
[配置与验证记录](evidence/serve-live-responses-settings-cpu-20261123/README.md)。

原生 Responses 执行器事件通道通过14项针对性CPU检查，覆盖文本、工具、
用量、背压与错误终态。服务端委派继续接入配置和工具结果续接。
[原始记录](evidence/serve-live-responses-stream-cpu-20261123/README.md)。

[Live音频播放与业务恢复短验通过](evidence/serve-live-fixture-http-20261121/README.md)：
1启动/1片段/4工作/68.022秒，65次NVML正常且资源释放。实际播放逐字节
一致，播放中/显式静音输入未引发额外工作；解除静音后完成正确ASR、
资料读取/回填、语音rev426、正常关闭和Chat=42。原RPM3保持，1717 tokens
结算且预留归零。已有21项CPU与5项驱动反例。累计4启动/14工作/323.305秒，
旧失败保留；听感未验。默认未改，继续Responses/Decisions及全部master。

[Live主WSS客户端真实闭环已验](evidence/serve-live-client-http-20261121/README.md)：
正确ASR、真实资料委派/回填、语音rev426、正常closed/1000及后续Chat=42。
1启动/4工作/64.040秒，原RPM3下无额外ASR，1730 tokens结算/预留归零，
62次NVML正常且清理完成。最后的旧健康断言错误要求ASR同时常驻；
原FAIL保持，5项反例与独立原件复核通过，复核新增GPU0。累计三轮
3启动/10实际工作/255.282秒。继续fixture、服务端委派及其余Live/master
任务；默认rev426保持STOPPED，尚未发行本候选。

主连接及关闭修复已有118项不同原生CPU场景；[主连接绑定](evidence/serve-live-binding-cpu-20261121/README.md)
与[关闭尾部18项针对性验证](evidence/serve-live-close-tail-cpu-20261121/README.md)
通过，实际引擎68bcc25e构建零警告。SDK合同、生命周期、连续输入、
输出/工作线程、调度及客户端上下文的逐组原件见
[Live阶段计划](SERVE_LIVE_2026-11-21.md)。早期夹具/业务失败均保留；
本次只接受主连接客户端资料闭环，未验其他委派、录制/媒体或完整兼容。

[原生Realtime追踪](SERVE_REALTIME_TRACING_2026-11-20.md)已通过
[主轻实际TLS/SDK业务](evidence/serve-realtime-tracing-http-20261121/README.md)：
2模型启动、6实际生成、159.604秒，149次NVML正常，租约与资源清理完成。
两次真实资料读取、引用回答、持久化、独立scope和删除不复活通过；
写入目录失效与追踪子进程退出均有界恢复，健康核心PID不变。
含前两次原始失败累计4启动/9实际生成/260.147秒，原失败保持。
[资格与封包15项CPU闭合](evidence/serve-realtime-tracing-qualification-cpu-20261121/README.md)，
两档完整历史记录可逐字重构，新增追踪见证仍满足8 MiB上限。
原会话身份、空闲重试修复及原夹具失败均保留；模型质量旧FAIL不改写。
主轻资格已签发；六个资格/封包来源经语义复核，22项清单反例通过。
[rev426已可回退交付](evidence/serve-realtime-tracing-delivery-20261121/README.md)：
19条原生命令通过/422.580秒，实际整根回退和再前进、客户状态及预算保持。
当前STOPPED；[PR #57已合入main](evidence/serve-pr57-merged-20261121/README.md)，
合并提交`22669a162`，最终两条检查通过。继续Live及全部任务，
未扩展性能/全模型质量矩阵。

PR #56的CI容量回归及旧版封包清单已修复，
[24项针对性CPU](evidence/serve-realtime-mcp-ci-capacity-20261120/README.md)、
[主轻真实MCP短验](evidence/serve-realtime-mcp-binding-http-20261120/README.md)及
[11项资格边界CPU](evidence/serve-realtime-mcp-binding-gate-20261120/README.md)通过。
含首次驱动漏参失败共3启动/5实际生成/159.322秒，150次NVML正常；
修复后两条资料回答通过，原质量FAIL保持。
[rev416已包含修复并可回退交付](evidence/serve-realtime-mcp-binding-delivery-20261120/README.md)，
19条管理命令通过，350.683秒，客户状态及恢复预算保持、服务STOPPED。
[PR #56已合入main](evidence/serve-pr56-merged-20261120/README.md)，
合并提交`60f5ae908`；两条最终检查通过。未变恢复行为复用原身份证据，
没有重跑。继续原生追踪、Live与全部剩余任务。
[审计清单遗漏已修复](evidence/serve-realtime-mcp-inventory-review-20261120/README.md)：
39个来源及3条Realtime描述经代码/证据复核，20项反例检查通过；0GPU。

[G00范围决定已落实](evidence/serve-scope-decision-20261120/README.md)：
完整推理与应用服务保留，平台管理API按用户决定排除；157条冻结
路径归入实现任务、88条排除，分类不代表兼容通过。总目标继续active。

Realtime MCP的定义、目录、参数流、审批/调用、历史隔离、公开会话
及主轻资格已完成；逐组原始CPU/GPU记录见[阶段计划](SERVE_REALTIME_MCP_2026-11-20.md)。
[实际恢复五组合通过](evidence/serve-realtime-mcp-managed-recovery-20261120/README.md)：
8启动/22工作（含8自检）/9连接/2探测，含原零模型失败共617.179秒，
580次NVML正常且清理完成。实际读取项目资料5次、完成历史认证2次；
TLS恢复保留健康核心，控制器恢复等满配额窗口，整包回退保留能力。
确切默认策略被拒绝的MCP访问不影响普通问答；没有自动重放。

协议/恢复通过，**生成质量仍为FAIL**：配置回退后的一个标题漏掉
“架构笔记”四字，原答案保留，主轻原错答/拒答也保持失败记录。
[Guardian准备子树修复](evidence/serve-mcp-guardian-subtree-cpu-20261120/README.md)
已有7项原生CPU及实际封包准备、命名空间检查；死亡/停止仍完整清理。
新默认候选`17fc1464`及保留包`25ebd972`均实测，资格registry为
`5a44b4a3df68c45cb34f0b0758b51aeb4acd556a98d549db3992a106cb159fa3`。
原TLS证据保留原身份，仅复用未变行为。
[rev406已可回退交付](evidence/serve-realtime-mcp-delivery-20261120/README.md)：
19条管理命令通过，实际整根回退/再前进、客户状态及预算保持，服务
STOPPED。继续main收尾，然后tracing、Live和其他全部任务。

PR #55合入前发现5项旧音频断言与来源标记表示不一致，已修复并完成
[10项针对性CPU验证](evidence/serve-realtime-duplex-ci-boundaries-20261120/README.md)，
运行时未改。代理误将内部网关初始凭据纳入公共恢复证据，当前公共
副本已清理；历史值按已披露处理。[rev396重新签发并可回退交付](evidence/serve-realtime-duplex-credential-reissue-20261120/README.md)
完成，5项认证CPU与19条管理命令通过。当前和自动/手动回退包均已
更换初始值；客户Key、配额、用量与引擎保持，服务STOPPED。原验证
和错误回答均保留，Git历史中的旧值不再作为当前包的初始化凭据。

[rev386双向音频已可回退交付](evidence/serve-realtime-duplex-delivery-20261120/README.md)，
服务保持STOPPED。19条原生CLI完成升级、登记、整根回退和再前进，
新增GPU启动0，客户配额、用量、profile历史与恢复预算保持。主线
已包含[PR #55的完整双向音频与凭据更正](evidence/serve-pr55-merged-20261120/README.md)，
合并提交`abf4dab67`；两条最终检查通过。MCP后续交付见上文；继续
追踪、Live及全部master任务。

同一conversation已接通实际音频输入/ASR、手动commit、VAD自动回答
和打断、空闲、混合及临时音频，组合语音输出、函数工具与持久Prompt。
输入历史、迟到结果、取消用量与清理均绑定实际所有者；不引入额外
外部语音服务。开发细节与原始失败保留在[阶段计划](SERVE_REALTIME_DUPLEX_2026-11-20.md)、
[日志](log/2026-11-20.md)和[逐项任务表](serve-master-goals-v2.json)。

- [取消分类修复](evidence/serve-realtime-duplex-cancel-usage-http-20261120/README.md)：
  实际VAD取消保留文字100/音频336，连同输入与ASR共737 tokens准确结算。
- [主轻资格](evidence/serve-realtime-duplex-composed-profiles-20261120/README.md)：
  确切原业务加当前修复证据组合；主档旧身份来源复用明确记录，未重跑全矩阵。
- [真实恢复](evidence/serve-realtime-duplex-managed-recovery-20261120/README.md)：
  含原失败共6模型/21工作/7连接/1探测、353.339秒，332NVML正常并清理。
  TLS恢复保留健康核心，控制器恢复等满配额窗口，整包回退保留双向能力。
- 原质量FAIL、字段检查失败、最终metrics缺失及命令格式差异均保留，
  不追认原失败；用户允许模型质量与协议/恢复分别记录。未改默认采样，
  未追加性能、完整模型质量或长稳矩阵，听感仍待用户安排。

## 工作区、证据与保留候选

GPU 租约终态改为持锁原子发布。服务监督器处理终态不可读的分支已复核，并同步服务面审计摘要。严格与托管两条路径各在独立的 1 MiB 文件系统上实际写满，分别保留完整终态和带监控缺口的终态。托管 CPU 工作进程在空间耗尽后继续完成计算，PID 一致。两组各 37 项针对性用例通过。 设备发行仍以已签发包为准。 [磁盘故障回执](evidence/serve-lease-terminal-20261127/cpu.json)

工作分支随任务和工作区变化。进入工作区先核对 `git status -sb`、`git log -1`
及目标主线提交。仅在独有提交、未提交内容、活动 PR 和证据路径均核对后整理重复分支。

下列是 11 月的保留与归档记录。`codex/serve-resilience-cd` 是当时的 Live 工作分支。

为当前构建恢复了591个host对象，未覆盖后续更新的runtime库；旧
CPU夹具和退役构建库的可逆归档、SHA和恢复脚本保留在
`.q4t-work/serve-realtime-duplex-20261120/`。当前模型与reference目录
保持只读，默认包已在上述验收后显式发布，动态客户状态与预算保持。
磁盘余量不足时另将67个退役CPU测试程序精确压缩归档，释放
188854224字节；当前host测试、runtime和发行包保持，原路径及
逐字节恢复方法见该目录的`retired-host-tests-03/plan.json`与`restore.py`。
本MCP阶段另对14个本阶段退役CPU程序可逆压缩，释放335235523字节；
当前host/runtime/default未改。原路径、SHA和实际恢复核对记录见
`.q4t-work/serve-realtime-mcp-20261120/retired-host-tests-01/`与`-02/`。
其后`-03/`和`-04/`另可逆归档22个退役CPU程序，释放523849368字节，
原SHA、恢复脚本及实际恢复核对保留；当前host/runtime和发行包未改。

另将14个2026-10-31及以前历史包的同字节head副本转为只读共享inode，
保留全部原路径和SHA，释放4362113024字节。原权限/时间、独立恢复
脚本及一次实际恢复/再共享记录见上述输入组合证据；原路径仍可读取，
若需写入须先独立恢复。当前host/runtime/default、模型和reference未改。

Live阶段另可逆压缩37份本任务退役交付快照，释放347293682字节。
原SHA、路径、权限与恢复脚本保留于
`.q4t-work/serve-live-20261121/retired-previous-01/`；当前默认/服务包未动。

视觉行最大值候选及原环境阻断继续保留，见
[视觉补验结果](VISION_ROWMAX_COMPLETION_RESULT_2026-11-07.md)；
本阶段没有追加该候选GPU测试。原研究/回退包与依赖原路径的工作区
继续保留。

早先整理的STATUS原件保存在[2026-11-20历史快照](HISTORY_STATUS_2026-11-20.md)，
SHA256：`af362f9c1ec4e7df087d577c7922e0414e606bf94e57fd6e7f16c1c0aa9c1d85`。更早原件见[2026-11-12快照](HISTORY_STATUS_2026-11-12.md)。
本次精简前的完整状态保留在提交`aafa4a63e`；历史版本与“待合入”
描述不代表当前默认。开发日志按日期追加，见
[当时的日志](log/2026-11-21.md)和[日志索引](log/README.md)。
