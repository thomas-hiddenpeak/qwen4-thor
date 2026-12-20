# 当前交付队列与验收分级

[设备和限制](#已登记版本与使用限制) · [源码和客户端](#已核验的源码与独立客户端) · [长稳操作](#当前设备的长稳入口) · [验收分级](#执行规则) · [上一轮清单](HISTORY_DELIVERY_QUEUE_2026-12-20.md)

## 本轮协作与接续

从[当前状态](STATUS.md)和[交接检查](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)核对提交、在途操作与回执。
按[贡献指南](../CONTRIBUTING.md)复用或新建 Issue，原子提交、独立评审、核对主线和实际渠道后关单。
验收明细写入对应回执，过程追加到[日志](log/README.md)。完成一组后用实际缺口更新下表。

## 当前有限队列

在单台 Thor 上，受控内网可用 rev794 的原生 TLS、独立密钥、Chat、Responses、JSON、SSE 和工具回填。
依赖新写入保护、媒体历史或特定恢复行为时，先核对下方版本条件。等待发行或外部资源期间继续独立的源码工作。

| 先做的事 | 依赖、完成条件与回退 | 级别和预估 |
|---|---|---|
| 安排长稳前补足证据盘空间 | Q03。用[实时检查](#当前设备的长稳入口)确认长稳输出目录至少有 12 GiB 可用，再执行原版检查。旧实验记录的读取方式待决定。不能用登记时余量代替，保留程序、证据及还原路径 | L1，现场检查约 1 分钟。无损归档须逐件验证，耗时依选定数据量。实跑由用户安排 |
| 下一次需要更新预构建部署时合批 | Q02、Q03。依赖[候选核对](#验收依赖与排期)、适用业务、容量、回退包和阶段 CI。切换前核对迁移与恢复，失败按原身份回退 | L3，未排期。按上轮规模先预留 2 至 3 小时，冻结时按实际变化更新 |

以上是满足条件后的工程估计。来源核对可与工具回放并行准备。现场出现可复现的部署错误时，优先定位受影响的请求、程序与状态。
[总台账](serve-master-goals-v2.json)仍列有 13 项工作。部署条件、证据数与未完成任务数分别统计。

### 外部条件和保留事项

| 尚需推进 | 验收级别与影响范围 | 真实依赖与预计时间 |
|---|---|---|
| 私有供应商项目资料 | L2，本租户只读、拒绝、分页和记录内容。仅影响该供应商接入 | [固定 HTTPS](evidence/serve-private-record-preflight-20261215/README.md)、[双租户](evidence/serve-private-tenant-reads-20261215/README.md)和[私有 MCP 目录与资源](evidence/serve-mcp-private-read-20261215/README.md)已在本机核对。真实接入需获准地址、TLS 信任、账号及稳定记录，MCP 另需经审核的目录。准备后约半个工作日。[公开路径](evidence/serve-public-project-provider-20261213/README.md) |
| R07 · NVML 不可用时冷启动 | L2，仅影响此冷启动保证。按用户决定继续暂缓 | 需维护窗口和独立设备独占证据。窗口开放后约半天，单次上限 10 分钟、1 次模型启动、1 次 CUDA 探测、3 条 Chat。[当前交接](SERVE_COLD_START_2026-11-12.md) |
| R08 · 整服务物理内存硬上限 | L2，需同时证明越额拒绝、健康业务连续和压力解除后恢复 | [独立启动的可信控制进程](evidence/serve-mps-lease-admission-20261215/README.md)及[观察后退出与补位](evidence/serve-mps-reclaim-20261215/README.md)已验。仍需可强制覆盖绕开该工具的导入、服务器和驱动分配的机制。每个新候选约半天筛查，总工期待覆盖范围明确。[现有反例](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md) |
| R09 · 实际宿主重启与服务接管 | L2，核对持久意图、启动入口和业务恢复。仅影响此接管组合 | 需部署方选定入口和重启窗口。单一入口预留半天核对持久意图、重启与接管。[可选定时器撤下已验](evidence/serve-host-trigger-removal-20261213/README.md) |
| 12 个媒体生成或内容来源方法及其下游 | L2，按真实后端验证结果、SDK、Batch、事件与恢复。仅影响相关客户端 | 用户暂未提供生成模型、来源服务或授权账号，资源就绪后分组估时。[逐项清单](evidence/serve-combined-delivery-20261217/issued.json) |
| 语音听感与相似度 | 人工试听保留录音，新增模型场景走 L2 | 等试听反馈。收到反馈后约半天整理差异，保留识别、音色和语速限制，模型修复另估 |
| 24 小时长稳 | 用户执行，保留第 1 小时检查点。尚未取得长稳结论 | 用户选择连续设备窗口，实跑至少 24 小时。已核对[当前入口](#当前设备的长稳入口)，实跑 0 小时 |

**并行与发行。** 各项满足表中条件后即可单独推进。短验和长稳如共用设备，按 GPU 租约错开。35B-A3B 按用户决定暂缓。非核心应用接口不阻塞其他研发。

## 已登记版本与使用限制

**可部署范围**　rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包支持[部分写入结果查回](SDK_METHOD_COMPATIBILITY.md#按操作选择恢复方式)、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

**写操作只发送一次。** rev794 主备包无法识别会话删除等操作的重试。写入时关闭 SDK 和代理的自动重试，
同时关闭 HTTP 自动跳转。仅把重试上限设为零仍可能在 307 或 308 后重复发送。
可用[单次写入助手](SDK_METHOD_COMPATIBILITY.md#单次写入)，每次操作使用新副本，
直接请求最终地址。[六版 SDK 对照](evidence/serve-sdk-single-write-20261218/README.md)
任何版本遇到中断或 `409 stored_write_outcome_unknown` 都要先按原租户核对结果，协调并发写入后再决定下一步。

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。下一次综合发行未排期。

231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

**需要更新服务包的场景**　需要 Chat 历史标识或条件读写，或需要查回文件、上传会话和分片创建结果时，须等到下次综合发行完成相应的存储验收。使用 rev794 时每次生成分配新的完成 ID。以下场景均按上文关闭自动重试和跳转。

* 删除会话或会话条目、[Agent 会话与工件删除、工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)、[Agent 会话写入](evidence/serve-agent-session-retry-20261218/README.md)及[另 40 项应用写入](evidence/serve-application-write-guard-20261218/README.md)。
* [向量库、文件关联和批次创建](evidence/serve-vector-write-retry-20261218/README.md)、[技能和容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)、[会话、通话与资源写入](evidence/serve-session-write-retry-20261218/README.md)、[ChatKit 浏览器与直接上传](evidence/serve-chatkit-browser-retry-20261218/README.md)。

依赖这些新保护的部署需等待下次综合发行。

**使用 rev794 的输入与资源限制**

* 向 Responses 或会话写入前，客户端先[核对文件和图片来源](evidence/serve-response-media-sources-20261218/README.md)。
* 限制[向量库分页量](evidence/serve-vector-page-memory-20261218/README.md)、[语料规模和并发检索数](evidence/serve-vector-search-memory-20261218/README.md)，内存余量低时暂缓导入。
* 使用[无前置标签的录音](evidence/serve-audio-source-routing-20261218/README.md)，转录视频前确认音轨，避开 Matroska 和 Ogg 中的 FLAC。
  [单段拒答和语音引用](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)须避免把引用位置套到另一段转写。

## 已核验的源码与独立客户端

**两轮项目查询**　用[本轮 Chat 示例](evidence/serve-chat-answer-proof-20261220/README.md)配合 rev794 和同版源码客户端。
可选[严格 JSON 回答](evidence/serve-chat-release-schema-20261220/README.md)。新建和恢复时都传 `structured=True`。退回旧源码时只接续原纯数字任务。
回答断线后只查原操作。[新版示例](evidence/serve-chat-lookup-refusal-20261220/README.md)拒绝以含拒答的回答结案。已有 `chat-release-v3` 目录或新历史的任务沿用当前版本。回退前核对原始回答和工具执行记录。

**断线处理**　[SDK 兼容索引](evidence/serve-sdk-beta-recovery-20261219/sdk.csv)按方法、完整路径和版本关联[3,704 条恢复记录](evidence/serve-sdk-beta-recovery-20261219/matrix.csv)。保留前 2,774 条，新增 930 条离线观测。原表中 20 个方法仅验证了单次发送。见[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)和[续读说明](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。

其中四个取消方法另有[取消后单次状态读取](SDK_METHOD_COMPATIBILITY.md#取消后读取一次当前状态)，
按[24 个组合](evidence/serve-cancellation-readback-20261220/checks.csv)复用原生资源、模拟确认丢失，不能由当前状态推断操作归属。
单次写入助手随源码交付，回退到 `7c1f4052f` 时需手动查状态并避开会在 401 后重发的工作负载身份模式。
另有[删除与搜索后查询](SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)的 12 个组合。
使用[本版助手](evidence/serve-batch-wire-20261220/helpers.json)限制 Node 分页发送并[核验 Batch 和状态回包](evidence/serve-batch-wire-20261220/README.md)。
回退到 `0877e501d` 后另查原始响应，回退到 `62c07d0cb` 后不要用旧助手发送向量搜索。
离线指南保留原 540 组发送观测，另列 1,420 组写后查询。旧 Node 搜索的跳转错误不能证明只发一次。

**当前独立客户端**　[新包](evidence/serve-deferred-mcp-20261220/README.md) `df879442015c` 核对延迟加载 MCP 的激活顺序和发现结果。升级和回退时保留每个在途任务的签发版本。
回退到 [`11c16590b875`](evidence/serve-mcp-declaration-20261220/README.md) 时另查目录生效顺序和搜索结果。该版核对 Responses 的 MCP 工具声明、准入与审批策略。
回退到 [`6fc2bc7726b8`](evidence/serve-response-operation-20261220/README.md) 时由应用另查 MCP 声明。该版核对显式任务标签、保存和后台选项。
回退到 [`8758cc57df03`](evidence/serve-response-tools-echo-20261220/README.md) 时由应用另查上述三项。该版在交付工具前核对函数和自定义工具的回显。
回退到 [`547eb39869f8`](evidence/serve-response-action-refusal-20261220/README.md) 时另查函数及自定义工具声明。该版会核对主助手拒答和明确终答。
回退到 [`49cd3d552bcc`](evidence/serve-response-resume-input-20261220/README.md) 时应用另查上述冲突。该版在续读前核对原输入与生成选项。项目查询的回答检查需采用当前完整源码。
回退到 [`5bad7f73ba83`](evidence/serve-chat-stored-presence-20261220/README.md) 时应用自行核对原输入和选项。该版可区分已存 Chat 的必填正文缺失和显式空值。已登记 rev794 仍须使用唯一完成 ID。
回退到 [`2f7e96524458`](evidence/serve-implicit-targets-20261220/README.md) 时应用先核实原始正文。该版查回追加结果时，会在自动匹配前检查此前的调用键与父程序。
回退到 [`cc4162a9b158`](evidence/serve-call-history-20261220/README.md) 时由应用核对追加页内的歧义。该版核对新动作与可见历史的调用 ID。
回退到 [`0665e2462fe0`](evidence/serve-structured-dispatch-20261220/README.md) 时应用自行核对跨轮调用键。该版仍检查结构化终态、待处理动作和其他输出。
回退到 [`7de5ebd670d9`](evidence/serve-compact-replay-20261220/README.md) 时应用自行核对整批输出。以上各版均在 Node 续接前拒绝带内部状态的自定义调用和结果。
回退到 [`2529b55afa00`](evidence/serve-node-compact-history-20261220/README.md) 时另查自定义工具的内部状态。该版可核对网页图片与旧式命令。
再退到 [`4dd3b90b4dec`](evidence/serve-node-compact-tools-20261220/README.md) 时，旧式命令保留原上下文，网页结果另核来源与尺寸。
上述版本及 [`23f93f8babc8`](evidence/serve-sse-wire-20261220/README.md) 均核对 Responses 恢复流的事件原文。异常时保留最后确认的游标，不执行未核验的工具。
旧包 [`5a8b05d4b931`](evidence/serve-response-wire-20261220/README.md) 须另查事件原文。这些版本的恢复入口均检查 HTTP 响应和普通 JSON，交还首次 401，支持 15 类会话原件。
更早的 [`c0d51522cae4`](evidence/serve-recovery-identity-20261220/README.md) 还要手动核对状态、媒体类型、分段标记和 JSON 原文。
更早的 [`c4c7f2924e38`](evidence/serve-appended-discovery-20261220/README.md) 在工作负载身份模式可能重发，使用该版时需改用静态 API Key。
两版均在失败、截断或取消后检查工具发现结果与可见声明，均可按原件核对会话中的命令与补丁。
两版均核对中断前的命令片段、解释器输入和历史结果。
两版均核对命令归属，区分[过程更新与结构化回答](evidence/serve-structured-phase-20261219/README.md)，
可按原记录[核对会话追加回执](evidence/serve-original-result-recovery-20261219/README.md)，
保留[中断前后的 MCP 与托管工具结果核对](evidence/serve-mcp-interrupted-20261219/README.md)、
保留[失败前已见消息](evidence/serve-failed-messages-20261219/README.md)、
[中断工具回执](evidence/serve-interrupted-call-20261219/README.md)、[进度断点续流检查](evidence/serve-responses-progress-20261219/README.md)与 [Chat 工具名称绑定](evidence/serve-chat-tool-name-20261219/README.md)。
[Chat 断流后按原键查回](evidence/serve-chat-stream-prefixes-20261220/README.md)已核对 6 组流的恢复边界。两组有实机原键查询记录，另四组为离线重建。
沿用[上版 Responses](evidence/serve-sdk-beta-recovery-20261219/README.md) 的 beta 查回、按 ID 查询、单次取消和按游标续流。
单次写入助手另取同提交源码。六版 SDK 通过 L1，未改动设备 rev794 或主备包。本地核验包摘要约 1 分钟。

| 使用场景 | 当前可取得的版本和限制 |
|---|---|
| 两轮查询真实项目资料 | 取[同版完整源码](evidence/serve-project-async-20261220/README.md)与对应读取器。Python 同步、异步与 Node 可接续同一目录，保留路径、入口、身份和[回答格式](evidence/serve-project-typed-20261220/README.md)。Node 需本地 Python 3。回退由同步 Python 接手 |
| 压缩后回填工具结果 | Node 用[新包示例](SERVE_ACCESS.md#node-读取压缩窗口)。Python 新请求用[同提交的四个文件](evidence/serve-python-compact-wire-20261220/README.md)。自定义工具还需 [#976 服务及匹配读取器](evidence/serve-compact-retained-20261220/README.md)。rev794 自带旧版，八文件独立包仅含其中的 `stream_client.py` |
| 独立读取器和旧任务 | [取包和验包](SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)。[Evals](evidence/serve-eval-wire-20261220/README.md)、[Batch](evidence/serve-sdk-batch-receipts-20261218/README.md)与 Chat、Responses 各有使用条件。旧任务升级和回退按[原始交接记录](HISTORY_DELIVERY_QUEUE_2026-12-20.md#已核验的源码与独立客户端)核对 |
| 已验源码，设备尚未更新 | [历史媒体与工具组合、工作区归约和 Batch](HISTORY_DELIVERY_QUEUE_2026-12-20.md#本轮协作与接续)以及[存储、资源与写入保护](HISTORY_DELIVERY_QUEUE_2026-12-20.md#本组交付与下一次发行)按对应依赖部署。不要把主线源码的验收当作 rev794 的保证 |

### 验收依赖与排期

**冻结候选时**　[核对基线到候选之间的验收记录](evidence/serve-release-receipt-discovery-20261217/README.md)。把 `base` 和 `candidate` 设成上次发行基线和本次候选的完整提交 ID。可在构建或排队期间独立执行。

~~~sh
python3 -IB tools/ci/release_evidence.py --since-commit "$base" \
  --source-commit "$candidate" --discover-receipts --impact
~~~

按 `impact.source_inputs` 优先检查缺少同级引用和只有文件级引用的路径。对整份回执未变的项目，仍要核对业务范围。区间外需要复用的旧证据可用 `--supplement` 指定。此检查不会执行历史脚本或修改部署条件。

写入停止态交接资料前，工具会复核主备与容量选择版本、在机服务描述和实际停止状态。[过期回执反例与原机只读检查](evidence/serve-stopped-handoff-20261215/observed.json)已通过。若服务已启动或仍在切换，保留上一份资料和原设备状态，按实际部署时点安排核对。

局部变更执行 L1，运行时及恢复风险走 L2，阶段发行集中执行 L3。源码工作和迁移预演可以与构建、CI 并行。实机续答需要四包实际身份与设备租约。登记依赖签封业务、合并保护、阶段 CI、受保护状态复核和可回退方案。长稳另行排期。

### 容量证据是否适用

[容量证据复用检查](../tools/ci/release_capacity.py)可在签封后独立运行。输入摘要须取自已核验的前序发行回执和候选资格记录。检查读取本地的四份包及其容量记录，原始路径需仍可访问。只比较同角色。模型、协议、容量策略、入口、实时工作进程、共享原生输入或推理设置变化时停止复用。服务业务、心跳、客户端和停止恢复各自保留验收要求。

~~~sh
python3 -IB tools/ci/release_capacity.py \
  --previous docs/evidence/serve-reader-provider-release-20261215/issued.json \
  --previous-sha256 d68a43f5ca89b816b35785207d0f5aeb9ffb05e7164baf6e54c66c031d44c0dd \
  --candidate docs/evidence/serve-guardian-readers-20261215/registration/packages.json \
  --candidate-sha256 c70dc316659f8ff4d4ca5b5c0556dfd69e58bbfcb00d6c6decd679b2b2493402
~~~

[本次结果](evidence/serve-capacity-reuse-20261215/compared.json)匹配四份容量记录，未启动模型。以后替换路径和两份独立摘要。

### 随包差异的核对

用[交接命令](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)读取所选提交的部署条件。
以 `c1ad5a6e5` 为例，21 项条件中，20 项的源码已验但登记双包尚未包含，一项是在登记双包观察到的限制。
后者涉及文件、上传会话和分片创建结果，不能据此启用重试。上传取消后查回也在这一组。

其中 8 项采用 [#944](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/944) 的来源映射，
关联 19 个待随包验证的 Issue 和 18 份不同的回执。分别涉及历史消息、工具与视频、程序结果重放、
Batch 输入、策略与配额恢复、贪心解码、语音引用和自定义工具压缩。#931 和 #933 共用一份回执，验收时仍要分别检查。
其余 13 项仍按每项条件和适用部署核对。选择候选时以实际提交为准。

交接、来源清单和默认双包核对共用[同一映射](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。回退旧版工具时人工逐项对照原始回执。对现有部署只查依赖的场景，独立客户端和项目示例按各自渠道验收。

签封后、登记前，用[只读核对工具](../tools/ci/release_conditions.py)将当前队列与两包证据对齐。
给出上一版的发行回执和候选的 registration 目录。未给出新发行回执时，结果的 issued_revision 为空。
各组以完整的来源回执集合匹配，可共享个别依赖。重复覆盖、遗漏、摘要改变、主备角色或协议错配都会报错。
同目录的 distribution-plan.json 提供两包文件的预期摘要。组内客户端和管理文件的路径并集须对应 source-reuse.json 的两类清单。核对工具同时检查每个包的文件摘要和计划内的已变路径。此步可在签封后立即执行，优先发现漏装或沿用旧版的文件。
工具不更改队列。仍需逐项核对实际业务结果、登记和在机身份。

登记后再加上本次发行回执。若队列已更新，使用冻结的原始清单。以下命令复核 rev788 的 2 组、7 份来源回执，无需 GPU。

~~~sh
prior=docs/evidence/serve-reader-provider-release-20261215
stage=docs/evidence/serve-guardian-readers-20261215
python3 -IB tools/ci/release_conditions.py \
  --previous "$prior/issued.json" --registration "$stage/registration" \
  --conditions "$stage/registration/queue-before.json" --issued "$stage/issued.json"
~~~

## 冻结版本与验收结论

### rev794 当前部署

常规与轻量两档共 52 条 TLS 请求、14 次生成。封包后另有 38 条请求、6 次生成，验证两次跨包工具接续和四类已存结果查回。六次中断任务通过 12 条 TLS Chat 续答，每次只读一次项目资料。受管服务两次启动、8 条请求、4 次生成。登记本身未启动模型，13 份受保护记录未变。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/50005401522/job/154141543030) 用时 37.9 分钟，4,499 项合同通过，无失败和跳过。受管业务和任务迁移中有 11.2 分钟与 CI 重叠。登记租约 47.7 分钟，从容量验收到登记共 113.6 分钟。按相邻回执的写入时间估算，归档版本用时 4.4 分钟，发布事务 24.3 分钟。间隔包括校验和等待。 [时间依据](evidence/serve-combined-delivery-20261217/registration/registration-intervals.json)

三组共 93 份来源回执，其中 31 份来自 rev792 后的独立客户端更新，主备已逐项核对。 [分发检查](evidence/serve-combined-delivery-20261217/registration/condition-match.json) · [六版 SDK](evidence/serve-combined-delivery-20261217/registration/project-stream-sdks.json)

[rev792 至 rev762 的历史交付](HISTORY_DELIVERY_QUEUE_2026-12-20.md#rev792-历史部署) · [既有任务与响应时限](HISTORY_DELIVERY_QUEUE_2026-12-20.md#既有任务与缺陷响应时限) · [历次部署条件](HISTORY_DELIVERY_QUEUE_2026-12-20.md#历次部署阻塞与保留工作)

## 当前设备的长稳入口

rev794 的计划和操作脚本已只读核对。长稳由用户安排，实跑 0 小时。证据目录至少需要 12 GiB 可用空间。12 月 20 日 14:24 在原设备读到约 5.67 GiB，还差约 6.33 GiB。12 月 17 日的[登记预检](evidence/serve-combined-delivery-20261217/issued.json)只记录当时的余量。

在已登记的 Thor 工作区根目录，用新版源码核对已停止的部署和长稳证据盘。命令不启动模型。

```sh
python3 -IB tools/ci/serve_handoff.py --check --installed build --soak-space
```

返回 0 表示此刻满足空间门槛。返回 1 表示余量不足，按命令列出的字节数补足并复查。
返回 2 时先检查登记、原计划及路径是否可读。加 `--json` 读取 `soak_space` 下的观测时间、可用字节、门槛和缺口。
检查不会预留空间。启动前仍须运行下方原版检查。旧版源码也可直接使用原版检查。

在 Thor 上执行[原版只读检查](evidence/serve-combined-delivery-20261217/registration/operator-readback.json)。

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-combined-delivery-20261217/combined-delivery-operator-389545e93eca/source/.q4t-work/day-01/audio-day.sh check
```

用户选定连续 GPU 窗口后执行。计划为 1,440 个周期、7,250 个业务请求，含 25 对音频请求。第一小时检查点为 304 个业务请求。

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-combined-delivery-20261217/combined-delivery-operator-389545e93eca/source/.q4t-work/day-01/audio-day.sh run
```

原入口完成并写出通过的报告后，在新版源码根目录运行一次[业务与时长复核](evidence/serve-soak-business-audit-20261215/README.md)。它按本次登记的计划摘要核对 7,200 条 Chat、其中 1,440 次工具回填、另 50 条语音请求、首小时与最终检查点、服务身份和停止清理。已包含[原 Chat 复核](evidence/serve-soak-workload-20261215/README.md)，无需重复。命令只读，不启动模型。24 小时尚未实跑。

```sh
python3 -IB tools/serve_soak/native_report.py \
  --output /home/rm01/models/dev/qwen4-thor/.q4t-work/serve-combined-delivery-20261217/combined-delivery-operator-389545e93eca/source/.q4t-work/day-01 \
  --audit-business-plan-sha256 36791c2671cc96a92b3eaf1513c47f4b25e31d2c6430cccad5c2bc79d5663baf
```

## 执行规则

阶段 CI 的公开主机合同改为两个进程并行，Batch 单独一组。仍共享 600 秒上限，按注册表逐项检查，漏跑、跳过、重名和进程失败都会拦截。Thor 已通过 5 项调度检查和 26 项原生合同。rev790 的完整 CI 使用原串行入口，首次超时记录已保留。rev794 已完成一次阶段 CI，详见[本轮时间记录](#rev794-当前部署)。 [覆盖检查与耗时依据](evidence/serve-host-contract-groups-20261216/README.md) 按 L1 只验测试编排与进程组合。与设备交付独立。下一次 L3 沿用阶段作业的 65 分钟上限。

从已有服务库增量链接主程序和接入层时，编译前检查独立对象，申请 GPU 前对照本机产物。PR 仅在相应构建记录变化时复核继承关系。[命令与 L1 对照](evidence/serve-native-relink-20261214/README.md)已与既有 SIP L2 结果核对。

完整历史中按[当前登记提交与源码比较](evidence/serve-release-coverage-20261215/README.md#后续使用)核对新增、改名与删除的输入，再按回执复核其他依赖。共享探针、增量链接和来源复核记录由冻结提交自动提供。较早提交沿用[显式附加记录的命令](evidence/serve-release-impact-20261215/README.md)。核对过适用场景、输入、执行权限及结果后才能复用。组外单文件引用只用于查找证据。

签封后，随包业务、精确提交的阶段 CI 和操作员源码准备可以并行。设备保留空间查询同样要取得发布锁。受管业务释放租约后，再执行保留槽位计划。登记租约的回执目录从本轮发行目录派生。阶段 CI、受管包、回退、槽位计划与操作员入口齐备后执行一次停止态登记。普通客户端字段的 L1 回归可以独立合入。

运行配置观察字段与旧资格的直接依赖已接入常规 PR。改动对应投影、MCP 资格源码或历史输入时，选择器会同时验证新采集结果和旧记录的精确身份。 [选择规则](../tools/ci/check_change.py) · [原故障](evidence/serve-integrated-recovery-release-20261213/phase-repair/verification.json)

* **L1 局部变更。** 运行受影响单元、合同、正反例。复用证据时核对依赖源码、测试、输入及相关协议版本。客户端回放标明传输方式。改文档只检查新增引用和机器可读文件。
* **L2 关键变更。** 推理、内存和调度、持久状态、进程恢复、安装与安全接入变更，验证相应实机业务及边界组合。纯主机持久化故障可以用真实 Thor 文件系统；GPU 工作走项目独占租约。只在容量或包身份确实改变时增加相应组合。性能优化继续遵循既有性能评估规范。
* **L3 阶段发行。** 登记前固定生产提交、阶段 CI 提交及双包身份。手工运行 Phase host contracts，或推送显式 `q4t-rc-*` 标签。若只修正开发工具或夹具，须保留首轮失败，核对提交之间全部改动与构建、封包、管理器、客户端及操作入口的输入，证明原证据仍适用。修正提交通过完整阶段 CI 后才能登记。同一候选复用已经成功的完整运行。发行保留可回退包和设备身份；仅实际受影响的业务重做实机测试。完整主机 CI 与双包登记集中在这一步。切换时已逐字节比对旧版与阶段版的完整 job，自运行机配置到最后一步均一致。

工作分支以 PR 的 `host-contracts` 为合并检查。合入前核对受检 head；若基线又改动相关依赖，更新候选并重验受影响合同。普通推送不触发第二次全量 CI。以下两条命令分别列出和执行本次检查。

```sh
python3 -IB tools/ci/check_change.py --base origin/main --head HEAD --plan
python3 -IB tools/ci/check_change.py --base origin/main --head HEAD
```

阶段冻结时，可在两个原生源码树各自完成 CMake 配置后，运行 [发行预检](../tools/ci/release_preflight.py)。传入原设备发行回执、包角色、对应封包、原生源码根和 CMake 生成的 `chat_protocol_sources.json`。若公开声明另行冻结，使用 `--docs` 指定该目录。输出列出每份随包 schema 的变化，以及这次程序和协议能否继续对应原容量记录。协议相同但尚未提供二进制时结果是 `awaiting_binary`；模型资产、配置与入口的复用分别核对。本次在构建前即可识别资格差异，并查到三份变化的 schema。 [实际对照](evidence/serve-chat-uploads-release-20261212/preflight.json)

签封后、受管服务启动前，以 `verify-seal` 分别核验两份包的 schema。增量发行可在编译和设备验收前用 `plan-distribution` 从已登记双包及审定提交固定随包客户端、内外层模块。对该组候选，将 `--distribution-plan`、`--plan-sha256` 和 `--role` 一并传给同一签封入口。需要本轮媒体保护的候选，在制订分发计划时加上 [`--live-worker-record`](evidence/serve-live-distribution-20261214/README.md)，再把对应计划和摘要交给签封检查。旧 schema 回执仍按原输入复核。 [当前双包命令及读回](evidence/serve-distribution-preflight-20261213/README.md) · [早期 schema 实测](evidence/serve-chat-uploads-release-20261212/registration/seal-preflight.json)

阶段发行时使用 `python3 -IB tools/ci/check_phase.py <完整候选提交>` 核验
该提交的最新完整运行及实际执行的构建、合同步骤，并将输出绑定到本次封包记录。
Chat 输出解析器会直接编译生产解析代码和已有的 19 个 JSON、SSE、工具与拒绝回包合同。其他局部字段可在同一 PR 登记 L1 及对应合同。服务包中的控制、状态和网关模块按实际随包源码清单识别。

清单覆盖的源码、新增匹配源码、删除现有证据及清单自身变更，均在对应 PR 内提前核对服务源码清单。已映射的单元自动运行。未映射的局部变更可以在 PR 正文写一行
`Q4T-Test: tools/examples/test_chat_client.py=tools/examples/chat_client.py`；
被测源码必须在改动清单中。关键代码即使指定了单元，仍需实机证据。
列入分级工具的特权宿主安装套件，在 Thor 执行受影响用例。回执的 `host_unittest` 将套件源码映射到使用完整模块名执行的 `unittest -v` 成功日志，各日志须随 `artifacts` 固定摘要。普通合并检查重放相应设备证据。
当原生单元或实机组合已经在 Thor 运行，提交一份 `docs/evidence/<阶段>/change-validation.json`，
或者用 `Q4T-Evidence: docs/evidence/<阶段>/change-validation.json` 引用已有回执。
`inputs` 与 `artifacts` 均是仓库相对路径到 SHA-256 的映射，记录直接源码、
相关构建和传递依赖、测试、原始结果及核对脚本。已删除的输入使用字符串 `deleted`。
`verify` 指向可在 CPU 上复核原始结果的脚本。L2 另附 `device.kind` 和
`device.record`。普通 GPU 使用 `gpu-lease` 原始完成记录。启动验收时给
`gpu_exclusive.py` 加 `--compute-backend nvml --nvml-session`，以便
[合并检查](../tools/ci/check_change.py)核对采样次数和工作进程回收。默认逐次采样缺少这份回执。
纯主机及专门的冷启动场景使用 `thor-host` 的 `arch`、`model` 身份和独立核对真实业务的脚本。
回执的 `level` 取 1 或 2。所列证据失配、原测试为空或校验器失败均阻止相关合并。
