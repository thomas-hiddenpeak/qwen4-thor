> **历史快照** · 以下为主线 `6babf5fdb` 的原文，保留各段对应的版本、限制和证据。
> 接续请读[当前状态](STATUS.md)和[交付队列](DELIVERY_QUEUE_2026-12-12.md)。

# 当前状态（2026-12-19）

## 当前实际默认

rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包均支持写入结果查回、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。下一次综合发行未排期。

本机已登记 **默认 rev794**。登记时服务意图为 `STOPPED`，模型启动 0 次，13 份客户与恢复状态通过复核。[rev794 发行回执](evidence/serve-combined-delivery-20261217/issued.json)

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `6ae09ff54976425320b7d548e0f9e789d5fa75fd1d7a6a247a00fdb6c4b81c44` |
| 回退服务包清单 | `126c029f02a181abd8d443ad0fffb69697caa62cb2ee9d817d8fbe8cf572577f` |
| 默认引擎 | `55c2a6a996bfcf4d0cab171b529e46a6cc88d0a566023452c189b997a9d9ddba` |

发行包对 231 个方法中的 219 个声明了参考成功码，其中 217 个完全一致。另两项 Evals 在按原键查回时还会返回 200。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。真实 24 小时运行由用户安排。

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

## 接续与本轮选择

[Responses 独立客户端](evidence/serve-sdk-beta-recovery-20261219/README.md) `18cf19d97828` 支持 beta 创建查回、按 ID 查询、单次取消和按游标续流。单次写入助手另取同提交源码。[SDK 兼容索引](evidence/serve-sdk-beta-recovery-20261219/sdk.csv)按方法、完整路径和版本关联[3,704 条恢复记录](evidence/serve-sdk-beta-recovery-20261219/matrix.csv)。保留前 2,774 条，新增 930 条离线观测。20 个方法仅验证了单次发送。六版 SDK 通过 L1，未改动设备 rev794 或主备包。总表保留 13 项开放工作，R07 继续暂缓。

[Evals 独立读取器](evidence/serve-eval-model-usage-20261218/README.md) `20f793f7d67a` 会拒绝模型用量不一致、重复计量、未知运行或评分状态及非法评分类型。六版 SDK 的 2,310 组对照修正 784 次误收，1,380 次合法返回保持原值。L1 已通过。可配合 rev794 使用，设备主备包与 Chat、Responses 独立包均未变。

[Batch 单次查回](evidence/serve-sdk-batch-receipts-20261218/README.md)可配合 rev794 使用。Python 同步、异步及 Node 客户端用原键和原请求核对当前任务。六版 SDK 的 1,150 组新旧对照中，390 次异常回执误收已修正。59 项针对性测试及两版 TypeScript 合同通过。已完成 L1，按仓库单文件更新即可。设备包与 Chat、Responses 独立包未变。

公开应用合同、生成器或任一读取器单独改动时，合并前会[核对两端会话引用表](evidence/serve-conversation-shape-selection-20261218/README.md)。七组变更选择保留了原检查及风险等级。独立包仍为 `01ffa746ff19`。R07 维护按 12 月 18 日决定继续暂缓。

独立包 `01ffa746ff19` 统一检查[会话引用回执的 29 类公开条目](evidence/serve-conversation-public-shapes-20261218/README.md)，包括内建工具、消息标注和推理记录的嵌套字段。六版 SDK 的 6,200 组对照修正 2,110 次误收，494 项针对性测试通过。可配合 rev794 使用，设备包未替换。

独立包 `878d1ee655ef` 的[会话追加查回](evidence/serve-conversation-tool-receipts-20261218/README.md)会拒绝直接调用与结果串配、重复答复及 MCP 审批标识不一致。六版 SDK 的 1,520 组对照修正 480 次误收，488 项针对性测试通过。可配合 rev794 使用，设备包未替换。

[Chat 图片与 PDF 的共享预算](evidence/serve-chat-history-media-budgets-20261218/README.md)已通过 L1。显式声明的内联图片和 PDF 按原始字节计入同一个 50,000,000 字节上限。视频展开的展示帧不会重复计入。99 次判定均与原生来源检查一致，修复 44 次误收，113 项回归通过。更新仓库内配套校验器即可，独立包和 rev794 不变。

[音频来源与首条音轨](evidence/serve-audio-source-routing-20261218/README.md)通过 L2。带 ID3 的 FLAC 和 AAC 现按实际编码解码。无音轨的 MP4、WebM 和 MKV 返回 400。两条音轨中首条为 FLAC 时可保留原语音。一次私有启动的 12 个 TLS 请求通过，5 次转录一致，已存 Chat 保留原音频。独立包 `175179841a66` 的 [Chat 读取器](evidence/serve-audio-source-routing-20261218/README.md)核对标签后的音频格式，拒绝将 AAC 或 FLAC 当作 MP3。六版 SDK 的 200 组对照中，120 次误收已修正。rev794 仍需提供无前置标签的录音，事先确认视频有音轨，并避开 Matroska 和 Ogg 中的 FLAC。

独立包 `c27d2eaf93ed` 的 [Assistants 流式读取器](evidence/serve-assistant-file-integrity-20261218/README.md)会拒绝普通正文冒充文件引用、无效文件 ID 和重复标注。六版 SDK 的 210 组对照修正 130 次误收，590 次历史回放结果一致，484 项测试通过。可配合 rev794 使用，设备包未替换。

[向量入库的分词后复查](evidence/serve-vector-ingestion-recheck-20261218/README.md)通过 L2。余量在准备期间跌破要求时，任务等待且模型计费为零。同一客户仍可使用 Chat，恢复后原任务只执行一次。rev794 仍应避开低余量时段导入。

独立包 `d2d0161eb736` 的 [Responses 文件检索](evidence/serve-file-search-identity-20261218/README.md)会拒绝无效文件 ID，以及同一响应内对同一文件的冲突命名。六版 SDK 的 156 组对照修复 72 次误收，480 项回归通过。可配合 rev794 使用，设备包未替换。

[向量内容与检索](evidence/serve-vector-search-memory-20261218/README.md)通过 L2。低余量下，三次大读取在调用模型前返回 503，过滤无匹配仍成功，另一客户的 Chat 回答 42。恢复后内容和命中结果逐字节一致。rev794 仍需限制语料规模和同时检索数。

独立包 `9dadaf19ed9e` 的 [Chat 历史引用](evidence/serve-chat-citation-history-20261218/README.md)按整包预算校验。生成结果仍限每条消息 4,096 条引用。原生 Chat 和预检各 16 组，客户端新旧包 32 组对照，358 项针对性回归通过。rev794 设备包未替换。

独立包 `ffe175d965f1` 的 [Chat 元数据写入查回](evidence/serve-sdk-chat-receipts-20261218/README.md)复用普通 Chat 读取规则，检查每个选择项、消息、工具调用、结束原因和用量，并保留原回复顺序。六版 SDK 共 570 组离线对照，修复 380 次误收。823 项客户端与合同回归通过。可独立配合 rev794，设备随包客户端未改。

[向量库分页与索引](evidence/serve-vector-page-memory-20261218/README.md)已通过 L2 短验。低余量时三类大页返回 503，小页和 Chat 可用。新索引等待余量恢复后只执行一次，读回的内容与发行回执一致。rev794 仍需控制分页量并避开内存紧张时段导入。

独立包 `ade4bd532cc4` 的 [会话追加查回](evidence/serve-sdk-reference-receipts-20261218/README.md)核对引用条目的必填字段、消息、媒体与工具结果。ID 相同但回包残缺时，Python 和 Node 均报告协议错误。六版 SDK 共 530 组离线对照，修复 310 次误收。每次只发送一条查回请求。474 项局部回归通过。可独立配合 rev794，设备随包客户端未改。

[公开条目与输入分页](evidence/serve-response-media-views-20261218/README.md)允许消息图片地址明确隐藏，拒绝缺失或冲突来源。游标须对应首尾项，页内 ID 唯一。查询最多 100 条，追加回执最多 20 条且没有下一页。200 组离线对照中保留 89 组合法结果，修复 72 组来源误收与 39 组分页误收。配套使用本版 schema 与项目 Validator。设备 rev794 未变。

[Responses 与会话输入](evidence/serve-response-media-sources-20261218/README.md)已修复 8 种图片或文件来源误收。五个请求入口的预检与原生会话写入一致。实机确认错误批次没有写入首项，图片地址默认隐藏，按引用读取的发行号与另一租户的 Chat 均为 794。rev794 仍需客户端在写入前核对来源。

[Chat 视觉输入与预检](evidence/serve-chat-visual-inputs-20261218/README.md)已在请求前核对图片和帧来源。图片与视频带缓存断点时须显式写出分段类型，文本仍可省略。已存消息的原始分段遵守同一约束。66 组原生 CPU 对照中，Chat 与预检各修正 32 次误收，分页修正 2 次，三个入口均保留全部 22 组合法输入。配套使用同版 schema 和扩展校验器即可。实际解码、像素及网络策略仍由服务端检查。设备 rev794 不变。

[SDK 专用方法](evidence/serve-sdk-session-resources-20261218/README.md)在 660 个写操作与版本组合中覆盖索引声明的全部 479 个专用入口。另 133 个仅有通用方法，48 个属于索引外扩展。本次 L1 复用实机回包，新增断线重试 197 组、带键查回 250 组，另有 32 次本机入口转发。127 组回放与原探针的正文或 Beta 不同，单独标记。保留不同来源的验证边界。rev794 继续关闭自动写重试和跳转。后续核对流式和故障组合，本次无需发行。

[ChatKit 浏览器](evidence/serve-chatkit-browser-retry-20261218/README.md)对 12 类写操作和直接上传拦截带计数的重试，三类读取和转写保持原行为。六版 SDK 的 20 次真实丢包未重复写入。旧请求没有覆盖新标题。流式回答与分页读回均为 794。rev794 使用方须关闭写重试与自动跳转。

[会话与资源的 28 个写操作](evidence/serve-session-write-retry-20261218/README.md)已补上 SDK 重试保护。一次模型启动、41 次 TLS 请求中，ChatKit 会话与 Realtime 凭据首次签发后模拟断线，两次重试均以 409 停止。取消、读取和另一租户的 Chat 正常。rev794 尚未包含这组保护，仍需关闭写重试与自动跳转。

[已存 Chat 图片与视频帧](evidence/serve-stored-visual-sources-20261218/README.md)在分页读取和整轮恢复时使用相同的来源规则。四版 Python SDK 的 232 次读取中，48 次合法内容保持不变，184 次原先误收的异常被拒绝。使用同版仓库的分页助手、schema 和扩展校验器即可，无需设备发行。

[单次写入助手](evidence/serve-sdk-single-write-20261218/README.md)可直接配合 rev794。六版 SDK 只关闭重试时，120 组跳转均重复发送，计数仍为 0。使用助手后 720 组均只发送一次。每个写操作使用新副本，代理也须关闭重发。断线后先核对原操作结果。Python 和 Node 文件可单独使用，设备包与独立读取包未改动。

[技能、容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)在暂存数据或改变状态前拦截带正数计数的重试。首次写入成功后模拟断线，六版 SDK 的 100 组重试均在 409 后停止，迟到的更新和删除保留了默认版本 2。rev794 对这 10 个操作须关闭 SDK 和代理自动重试。

[向量库写入](evidence/serve-vector-write-retry-20261218/README.md)在创建、更新和删除库，挂接、修改和解绑文件及新建批次时识别自动重试。重挂同一文件后，迟到的删除收到 409，新属性和检索内容保留。搜索和批次取消维持原行为。rev794 对这 7 个操作须关闭 SDK 和代理自动重试。

[40 个应用写操作](evidence/serve-application-write-guard-20261218/README.md)在身份和 Beta 校验后、业务执行前拒绝带正数计数的重试，覆盖自动化、凭据、Webhook、提示词、Assistants 和工具结果等操作。一次正常 GPU 租约、51 条原生 TLS 请求通过。迟到更新和删除没有影响新线程状态，正常 Chat 回答 794。[写入恢复矩阵](evidence/serve-sdk-session-resources-20261218/matrix.csv)现有 2,744 行，覆盖两套 OpenAPI 声明保护头的 110 个写操作和六版 SDK。保留前 2,297 行，新增[专用方法回放](evidence/serve-sdk-session-resources-20261218/README.md)共 447 组。用 `--access resource`、`--access sdk_post` 或 `--access sdk_delete` 区分调用入口。设备 rev794 对这些操作须关闭 SDK 和代理自动重试。只有同版入口与引擎一起更新后才有新保护。[此前 40 组工作区与会话真实 SDK 断线测试](evidence/serve-agent-workspace-retry-20261218/README.md)保持有效。

[可选网关写入请求头](evidence/serve-gateway-write-headers-20261218/README.md)已补齐文件、上传、Batch、Evals 和三种删除操作的转发。33 组 CPU 实测中，旧模板 15 组漏传，修正后均与主线原生入口一致。原生部署无需 nginx。rev794 和既有配置保持原样，旧引擎的写入限制仍适用。

[Agent 会话写入重试](evidence/serve-agent-session-retry-20261218/README.md)通过源码 L2。原生入口已转发重试计数。创建和更新遇到自动重试返回 409，事件只能凭相同会话、相同键和相同内容的成功回执确认。取消回执只指向原轮次。保留首次网关漏传导致重复创建的失败记录。修复后以相同引擎完成 25 次 TLS 请求，单轮只有一次工具回填，回答为 794。rev794 主备包尚无此保护。Agent 会话写入须关闭 SDK 和代理自动重试，断线后先查会话、轮次和条目。

[文件与已存 Chat 分页](evidence/serve-sdk-page-targets-20261218/README.md)在收到跳转后停止，并在发出请求前拒绝会改变目标的默认配置。普通 Chat 读取保留原重试设置。67 项 L1 回归通过。190 组 SDK 对照保留 34 组正常请求，拦截 50 组跳转、106 组隐式配置。16 组普通重试和 444 组原有回放通过。用同版仓库助手即可，独立包 `5cd82af47d1f` 和设备 rev794 保持原状。

独立包 `5cd82af47d1f` 的 [Responses 查询、后台取消、会话和 Chat 元数据查回](evidence/serve-sdk-replay-redirects-20261218/README.md)遇到 HTTP 重定向时在首次响应后停止。同版仓库的 Evals 写入查回也有这项保护。481 项 L1 回归和 792 组 SDK 对照通过。120 组正常调用保持成功，600 组跳转未重发，72 组 Node 配置在发送前被拒绝。设备 rev794 保持停止，随包客户端未变。删除会话及条目仍须禁用自动重试。

[Responses 条目错误定位](evidence/serve-item-projection-20261218/README.md)通过 Thor 主机核对。非法工具调用 ID 和四种消息角色的空类型、空状态均指向出错字段。679 条类型向量和 51 组原生对照保持原有接受与拒绝结论，修正 9 处字段路径。六版 SDK 的 510 次内存回放通过。设备 rev794 保持停止，主备包仍返回旧错误路径。

独立包 `b428eaac668c` 对 [Responses 查回、读取和后台取消](evidence/serve-response-control-targets-20261218/README.md)检查 SDK 的隐式查询参数。Python 还会核对 HTTP 客户端给会话和 Chat 写入查回附加的参数。464 项 L1 回归和 304 组新旧包对照通过。82 组保留预期目标，222 组在发送前拒绝。设备 rev794 保持停止，随包客户端未变。删除会话及条目仍须禁用自动重试。

[会话删除重试保护](evidence/serve-conversation-delete-retry-20261218/README.md)通过源码 L2。两次迟到的 DELETE 均收到 409，重新加入的工具结果和更新后的会话仍可读取。模型据此回答了实际发行号 794。rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。[写入恢复矩阵](evidence/serve-conversation-delete-retry-20261218/matrix.csv)共 998 行。新增 60 条删除记录来自六版 SDK 的内存传输，保留原 938 行。

独立包 `8965e0303fce` 在[查回会话和 Chat 写入](evidence/serve-client-control-receipts-20261218/README.md)前拦截 SDK 附加的查询参数。Python 客户端还会校验能力、配置、预检和取消确认的正文长度。668 项 L1 回归通过。40 次查回保留原路径，80 次目标变化在发送前被拒绝，另有 8 份替换传输的长度异常被拦截。设备 rev794 保持停止。主备包尚无 Chat 历史条件和文件创建回执。

按 [SDK、路径、操作和错误码](evidence/serve-stored-write-matrix-20261218/README.md) 可查询早期 938 条恢复记录。原有 358 行逐字节保留，复用 530 条既有 SDK 结果，新增 50 次内存回放。十个入口首次读取旧历史时均只发一次 GET，收到 409 后停止。这是 L1 客户端核验。设备 rev794 主备包和独立包 `bbd385eaf801` 均未更换。

独立包 `bbd385eaf801` 可[按原条件查回 Chat 元数据写入](evidence/serve-chat-metadata-readback-20261217/README.md)。Python 和 Node 保留完整查询串，默认 Chat 读取也核对可见的响应长度。802 项 L1 回归和 97 组新旧包对照通过，复用实机回包，未启动模型。设备 rev794 保持停止，主备包不支持历史条件，仍须使用唯一完成 ID。

[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。独立包 `0e46c62c7934` 提供 Python `with_history_id=True` 和 Node `withHistoryId: true`，按需返回回答和历史标识。已登记 rev794 的主备包保持停止，仍须为每轮生成使用唯一完成 ID。

使用[文件和分片创建回执](evidence/serve-file-recovery-20261217/README.md)或需要在删除后复用已存 Chat 完成 ID 的部署，等待下一次综合发行。现有唯一 ID 的 Chat、Responses 和已验 Batch 仍可使用 rev794。R07 冷启动继续暂缓，保留[维护交接](SERVE_COLD_START_2026-11-12.md)。

常规与轻量两档共 52 条 TLS 请求、14 次生成。封包后另有 38 条请求、6 次生成，验证两次跨包工具接续和四类已存结果查回。六次中断任务通过 12 条 TLS Chat 续答，每次只读一次项目资料。受管服务两次启动、8 条请求、4 次生成。登记本身未启动模型，13 份受保护记录未变。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/50005401522/job/154141543030) 用时 37.9 分钟，4,499 项合同通过，无失败和跳过。受管业务和任务迁移中有 11.2 分钟与 CI 重叠。登记租约 47.7 分钟，从容量验收到登记共 113.6 分钟。

231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

### 登记前的分项验证记录

[独立回退源码预检](evidence/serve-rollback-sources-20261217/README.md)已核对 #792 合入点 `9d895dd79`。3 个 Evals 文件中的 6 处原有差异完整保留，新版阈值与回执修复同时进入两棵候选树。22 项工具测试通过。两组 CPU 进程双向查回均只保留一次运行。没有构建或切换正式包。设备仍为停止态 rev792。

[Batch 创建与路径前缀恢复](evidence/serve-batch-write-recovery-20261217/README.md)通过 L2。原生对照中 6 个请求从 5 次执行降为 1 次。首次实机 25 条 TLS 验证删文件后查回和 Evals 评分。修复配置前缀丢键后，另用 19 条 TLS 验证 Batch、Chat、Responses 和 Evals 查回。两轮都只计 1 次 Batch 用量。设备 rev792 未变。启用需同时更新引擎和入口，旧写入不补发回执。

[Evals 写入恢复](evidence/serve-eval-write-recovery-20261217/README.md)通过 Thor L2。创建评测、修改定义和提交运行可用原键查回当前资源。一次启动、28 条 TLS 请求中三次丢弃响应正文，最新名称保留，运行只评分一次。六版 SDK 离线回放 70 次查询通过。独立客户端可先更新。设备 rev792 主备都没有这组回执，正式启用需同步更新引擎与入口。

[Evals 查询内存](evidence/serve-eval-view-memory-20261217/README.md)通过 Thor L2。列表、详情和报告按所选数据累计申请共享预留。30 组原生对照和 15 项回归通过。一次启动、16 条 TLS 请求验证低余量下拒绝大读取、小页可用、另一租户 Chat 正常，恢复后记录一致。设备 rev792 尚未包含修复。R08 整服务物理内存硬上限仍待证明。

[Evals 分页读取](evidence/serve-eval-page-identity-20261217/README.md)通过 L1。Python 同步、异步和 Node 在交出整页前拒绝重复记录、重复源行和其他运行的结果。六版 SDK 修复 178 次误收，既有评分的 228 次判定保持一致。独立包 `b0c15e5121c8` 可与现有服务搭配。设备 rev792 和回退包未变。

[Evals 存量筛选](evidence/serve-eval-stored-filters-20261217/README.md)通过 Thor L2。非法样本上限和时间戳在查询前拒绝，Responses 的温度和 top_p 按原十进制值匹配。18 项主机回归、一次启动和 20 条原生 TLS 请求通过。已创建的快照保持原样，rev792 尚未包含修复。

[Evals 临界评分与恢复](evidence/serve-eval-pass-threshold-20261217/README.md)通过 Thor L2。Python、文本相似度和模型评分按原始十进制阈值比较。未提交的余弦分数恢复时复核，无需再次嵌入。22 项原生用例、一次启动和 20 条 TLS 请求通过。六版 SDK 离线核对详情和分页的 228 次判定均正确。独立 Evals 包已验证，rev792 仍用旧判定，已提交的历史评分保持原样。

从[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)先看七项待办，再查已登记版本和独立客户端。`python3 -IB tools/ci/serve_handoff.py --check` 按同一提交列出验收级别、依赖、影响和预计工期。R07 已再次确认暂缓，冷启动计划与原摘要保留。

1. 用 `git status -sb` 核对工作区，再读 `python3 -IB tools/ci/serve_handoff.py --check`。
   对照最新用户决定、未提交内容和在途操作。需要核对本机停止态时，使用[只读比对](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。
2. 按[当前有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)选择已有条件且能消除阻塞的工作。
   保留[总计划](SERVE_MASTER_PLAN_2026-11-08.md)的全部承诺。R07 和 35B-A3B 适配沿用暂缓决定，
   [长稳实跑](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)由用户安排。
3. 变更按[风险分级](EVALUATION.md#2026-12-12--风险分级)验收。发布前复核下一次发行的单列条件、
   主备与回退证据。客户端可单独交付，按[版本选择](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对。

## 已存 Chat 升级与回退

[已存 Chat 存储交接预演](evidence/serve-chat-store-handoff-20261217/README.md)通过 L1。分别链接 rev794 主包、新源码和回退包的原生库，完成升级、回退、再升级共 38 次操作。回退包的普通元数据更新保留了新记录的标识，重新升级后查回历史回执未覆盖该更新。rev794 仍不支持历史条件，需保持 ID 唯一。设备保持停止，两包未替换。

## Python SDK 整轮恢复

[Python SDK 同步和异步助手](evidence/serve-sdk-stored-turn-20261217/README.md)支持 `restore_stored_turn` 和 `restore_stored_turn_async`。详情、消息页和缩页重试共用时间预算，核对原始输入后才返回回答。61 项 L1 回归及四版 SDK 共 272 组模拟传输通过，含取消、超时和旧标识。这两个入口随仓库源码交付，依赖服务端历史标识。独立包 `467bd399f2b6` 保持不变。已登记 rev794 保持停止，仍须使用唯一完成 ID。

## 已存 Chat 的原始输入核对

独立包 `467bd399f2b6` 在恢复整轮 Chat 时[核对调用方保存的原始输入](evidence/serve-stored-turn-inputs-20261217/README.md)。首次读取前发生同名重建时，能识别不同的提问、工具调用及结果。338 项 L1 回归通过，54 组离线对照保留 21 组合法恢复，拒绝旧包误收的 33 组。输入相同的两次生成仍需用已保存的历史标识区分。组合读取依赖新版服务。已登记 rev794 保持停止，继续使用唯一完成 ID。

## 已存 Chat 的回答与输入一致性

[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。独立包 `a83d51109b99` 的 Python `stored_turn` 和 Node `storedTurn` 可一次读取匹配的回答与输入。已登记 rev794 的主备包保持停止，继续使用唯一完成 ID。

## 已存 Chat 删除重试

[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。已登记 rev794 的主备包保持停止，仍需使用唯一 ID。

## 分页响应长度

独立包 `782f5967924e` 和仓库内的 Chat、Files 分页助手在交付页面或缩页重试前[检查响应长度](evidence/serve-page-framing-20261217/README.md)。636 组模拟传输对照中，保留 212 组合法读取，拒绝 256 组长度不符的成功页，168 组异常拒绝均未续读。本组 L1 没有启动模型。设备 rev794 和同名重建的部署条件保持不变。

## 已存 Chat 的同名重建

[同名重建保护](evidence/serve-chat-incarnation-20261217/README.md)已通过源码 L2。删除后用原 ID 再次生成，旧回执查回和过期写入均返回 409，元数据更新仍可正常续读。独立包 `5197bf4287eb` 和 Python SDK 助手按页核对历史标识。11 个入口全部拒绝旧版误收的拼接历史。已登记 rev794 保持停止，主备包未变。使用这两个包时请为每次生成分配新 ID。

## 文件分页的等待与取消

仓库内的 [Files 分页助手](evidence/serve-files-retry-directives-20261217/README.md)缩页前检查等待指示和完整错误正文。服务要求等待 1 秒以内时按要求等待，指示冲突或等待更长则直接报告原错误。六版 SDK 的 306 项 L1 回放通过，原有 496 项结果一致。设备 rev794 和独立 Chat、Responses 包保持不变。

## 已存 Chat 在内存紧张时续读

独立包 `88881f8f77fe` 和仓库内的 Python SDK 助手可按需启用[已存 Chat 缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)。只有明确的分页内存拒绝才会缩小页长，最多五次，沿用上次成功的游标。361 项定向测试和 347 项回放通过，工具调用与结果跨页时仍可核对完整历史。默认行为不变。设备 rev794 保留原主备包。

## 文件列表回包完整性

仓库内的 [Files 助手](evidence/serve-files-complete-pages-20261217/README.md)在交出一页前核对完整响应、字节上限、UTF‑8 和重复字段。十个 Python 和 Node 入口通过 160 项传输检查，10,000 条长文件名大页均完整读取。原 336 项续读回归结果未变。L1 离线回放通过。已登记 rev794 和独立客户端包未变。

## 文件交接与回退准备

已完成[两个 Files 源码版本间的交接与回退](evidence/serve-file-source-handoff-20261217/README.md)。在同一原生 TLS 入口下按 #801、#807、#801 的顺序重开已关闭的存储副本。41 条请求中 28 次成功、13 次按预期拒绝。保留 6 份创建回执，回退后 4 个文件均可分页读取，另一租户始终查到空页。L1 无模型夹具和 8 个反例通过。实际主备资格仍待下次综合发行，rev794 两包继续禁用文件写入回执重试。

## 已存 Chat 读取额度

仓库内的[已存 Chat 同步读取](evidence/serve-sync-stored-budget-20261217/README.md)现在先验响应头，再按块累计正文。补齐空白字节绕过预算的问题。第二页超额时停止，恰好达到上限的完整历史仍可恢复。四版 Python SDK 共 40 组同步对照、48 个异步场景和 49 项合同通过。本次为 L1 离线验证。设备 rev794 和独立客户端包均保持原样。

## 文件分页续读

仓库内 [Files 续读助手](evidence/serve-file-page-recovery-20261217/README.md)可在明确的列表内存拒绝后缩小页长，保留原游标、排序和用途筛选。四版 Python 和两版 Node 共十个入口通过 336 项离线场景。六个异步入口在第二页请求中取消，均未发出第三次请求。本次为 L1 回放。按页缩小依赖 #807 的引擎错误码。设备 rev794 与独立客户端包未变。

## 内存受限时的文件列表

主线旧实现读取一条文件也预留 32 MiB。[文件列表按返回记录申请内存](evidence/serve-file-list-memory-20261217/README.md)后，30 对新旧检查和 41 项原生测试通过。Thor 一次启动完成 50 条 TLS 请求。余量受限时整页返回 503，小页、筛选和下一页成功，另一租户的 Chat 回答 42。恢复后 40 条记录的整页字节相同。源码 L2 已通过。已登记 rev794 的主备包仍固定预留 32 MiB。整服务物理内存硬上限继续保留在 R08。

## 文件查回的发行准备

已完成[文件回执交接预演](evidence/serve-file-receipt-handoff-20261217/README.md)。同一版无模型服务分三次打开独立存储，33 条本机 TLS 请求中 20 次成功、13 次按预期拒绝。两组文件、上传和分片均按原 ID 查回。第一次完成的上传在再次打开后仍关闭，重复完成未新增文件。9 项离线检查通过。仅验证同版重开和脚本，rev794 两包仍不可启用此能力。

## 综合发行前的证据检查

使用[按基线发现回执](evidence/serve-release-receipt-discovery-20261217/README.md)的只读检查，rev794 到 #804 自动找到 10 份记录，结果与手工指定一致。42 个变更输入中，16 个有整份未变的同级回执，25 个仅有文件级引用，交付目标清单另行核对。文件查回回执的三处输入变化均来自 Chat 分页标记。rev794 主备包仍不支持文件查回，跨包验收留到下次综合发行。

## 异步读取已存 Chat

仓库内 Python 助手支持[异步读取已存 Chat 输入](evidence/serve-async-stored-history-20261217/README.md)。四版 AsyncOpenAI 离线回放 48 个场景、72 次 GET，所有响应流均关闭一次。第二页取消后停止读取，同一客户端可重新恢复六条输入。跨页工具 ID 错配和累计超额均被拒绝。45 项 L1 合同通过，独立包 `e553aeb73ebf` 和设备 rev794 保持原样。

## 已存 Chat 的分页游标

已存 Chat 完成列表与消息页的[共享校验器](evidence/serve-stored-page-cursors-20261217/README.md)核对首尾游标、空页和重复 ID。四版 Python SDK 的消息页对照保留 20 次合法读取，拒绝此前直接校验误收的 40 次异常读取。分页助手的判定及错误文本保持一致。117 项定向合同和生成文件核对通过。L1 源码更新，设备 rev794 和独立客户端 `e553aeb73ebf` 保持原样。

## 文件恢复的客户端选择

新版[创建恢复矩阵](evidence/serve-file-recovery-matrix-20261217/README.md)保留 258 行 Chat 和 Responses 记录，增加 100 行文件、上传会话和分片组合。复用同步 Python 和 Node 的 78 次请求，新验四版异步 Python 的 52 次请求。30 组自动重试、30 组只查均保留原 ID，40 次拒绝均未触发额外重试。L1 无模型 TLS 合同通过。文件写入回执仍需升级入口与引擎，rev794 主备包保持原样。

## 文件上传后查回原结果

文件、上传会话和分片支持[按原键查回](evidence/serve-file-recovery-20261217/README.md)。六版 SDK 在丢失成功回包后重试和显式查询共 54 次，保留 18 个原资源。另外 24 个冲突或缺回执调用均只发出一次请求。Thor 一次启动、41 条 TLS 请求，完成分片校验、Batch 和另一客户的在线 Chat，各只结算一次。源码 L2 已通过。已登记 rev794 的主备包均不提供这三项回执，依赖此能力的部署需同时更新入口和引擎。

## 已存 Chat 工具字段

已存 Chat 的[共享校验器](evidence/serve-stored-tool-fields-20261217/README.md)现按角色检查调用字段、工具结果和旧式函数返回值，并拒绝同批重复 ID。四版 Python SDK 的单页对照保留 32 次合法读取，拒绝此前直接校验误收的 52 次异常读取。分页助手原有判定和错误文本保持一致。114 项定向合同通过。L1 源码更新，设备 rev794 和独立客户端 `e553aeb73ebf` 保持原样。

## Chat 和 Responses 创建恢复矩阵

新版[创建恢复矩阵](evidence/serve-chat-recovery-matrix-20261217/README.md)保留原 176 行，复用 12 组 Chat 带键重试，新增 70 次官方 SDK 显式查询回放。四版 Python 同步、异步和两版 Node 均只发一次请求。30 次正常完成、10 次返回工具、30 次按预期返回 409。本次 L1 未新增设备请求或部署。设备 rev794 和独立客户端 `e553aeb73ebf` 不变。

## 已存 Chat 消息的角色与正文

仓库内 [Chat 分页校验器](evidence/serve-stored-message-roles-20261217/README.md)拒绝角色不符的拒答或音频引用、缺少正文的普通消息、空分段及超长名称。四版 Python SDK 保留 44 次有效读取，拒绝此前误收的 80 次异常读取。112 项定向合同通过。这是 L1 源码更新，独立八文件包和设备 rev794 保持原样。

## Responses 工具派发与续读

独立客户端 `e553aeb73ebf` 在交出工具或推进游标前[核对推理、截断、采样、输出上限及指令](evidence/serve-reasoning-receipt-20261217/README.md)。423 项定向测试通过。六版 SDK 离线回放保留 120 次有效读取，拒绝旧版误收的 408 次异常读取。设备 rev794 仍随包提供 `4a8a30dfd0f3`。

## 文档与治理

[项目任务单测](../tools/project_tasks/test_fixture_lifetime.py)结束时清理本用例创建的普通临时目录。专项验收设置独立目录，保留退出回执与命令记录。未改动业务账本或设备发行。见[验证记录](log/2026-12-17.md#2026-12-17-清理普通项目任务测试的临时目录)。

[工程治理](ENGINEERING_GOVERNANCE.md)和[实施记录](GOVERNANCE_ROLLOUT_2026-12-16.md#主线生效复核)适用于当前工作。
[文档审计](DOCUMENTATION_AUDIT_2026-12-16.md)记录 rev790 的检查，当前入口已对照后续主线修订。
[分众导航](README.md)分开列出现行手册与历史资料。下次发行按[文档维护规则](DOCUMENTATION.md)复核。

[PR 检查与复核记录](DOCUMENTATION.md#首轮复核记录)覆盖新增本地链接与标题、历史日志和受影响的使用示例。
证据目录里的 Markdown 也参与引用核对，原始文件属性和内容保持不变。
后续按[接续与发行规则](DOCUMENTATION.md#里程碑与自主复核)核对实际执行与误报。

## Responses 历史消息的输入校验

[压缩历史中的旧版 MCP 错误](evidence/serve-sealed-mcp-input-20261217/README.md)通过 L1。49 组输入在 8 个入口的 392 次判定与原生一致，修复 126 次误收和 28 次误拒。解析与持久化分别核对容量，密文真实性和执行权限仍由原生服务确认。独立包和设备 rev792 未变。

[会话批量回填与已存调用](evidence/serve-conversation-batch-results-20261217/README.md)通过 L1。已知原始约束和所需历史时，482 次判定与错误位置均与原生一致。仅有请求正文时，已存调用的原始约束、待处理历史和程序权限仍需服务端核实。独立客户端及设备 rev792 未变。

[Responses 函数回填值](evidence/serve-inline-output-values-20261217/README.md)按调用时的 `output_schema` 检查。工具更名或替换不改变旧调用的约束。145 个输入的 580 次判定与原生一致，修复 284 次误收，1,284 次原配对回归未变。独立包 `c34a4616bf54` 更新 Python 共享数值比较。配套发送前校验器需从同版仓库使用。L1 通过。设备 rev792 未变。

[工具类型切换时的结果约束](evidence/serve-invocation-type-20261217/README.md)通过 Thor L2。新调用只绑定当时生效的同类型约束，旧调用保留原约束。144 次对照修复 20 次误拒，一次模型启动和 16 条 TLS 请求验证了双租户、真实项目查询和回填重放。未重写旧绑定。设备 rev792 尚未包含此修复。

[Responses 工具结果配对](evidence/serve-inline-tool-pairing-20261217/README.md)通过 L1。修复 72 个正文的 288 次误收，321 个不同正文在普通与多代理的创建和计数中共 1,284 次判定与原生一致。异步调用可跨轮返回。会话片段仍可存档，已存和跨程序历史由服务端解析。设备 rev792 未变。

[动态工具声明与请求检查](evidence/serve-inline-discovery-20261217/README.md)通过 L1。178 个不同请求在普通与多代理创建、计数及会话创建和追加中，676 次判定与原生一致。客户端按顺序检查内联搜索与工具选择，引用和外部目录仍由服务端解析。设备 rev792 未变。

[会话工具结果提交前校验](evidence/serve-conversation-output-contracts-20261217/README.md)已通过 Thor L2。新提交的错误结果不会写入会话或成功回执。一次模型启动、15 个原生 TLS 请求中，实际读取一次项目文档，更正和重放只增加一条结果，续聊准确返回标题和引用。旧数据可读，已存错误结果需移除并以新条目更正。设备 rev792 尚未包含这项保护。

[工具白名单错误分类](evidence/serve-tool-choice-errors-20261217/README.md)已通过 Thor 主机 L2。30 条创建与计数对照中，18 条改正错误码，12 条原样保留。六版 SDK 的 156 次模拟请求都正确读取状态、错误码和参数路径。实际 MCP 绑定和展开超限仍有专用错误。设备 rev792 尚未包含此修复。

[Responses 创建与输入计数](evidence/serve-responses-generation-graph-20261217/README.md)的发送前校验已修复 294 个误收和 42 个误拒。576 个案例中有 574 个不同输入。严格参数、回答结构与内联工具选择共 2,436 次判定与原生一致。L1 通过，返回资源、独立客户端和设备 rev792 未变。

[Responses 历史引用和 token 元数据](evidence/serve-history-text-metadata-20261217/README.md)已在 Thor 主机通过 L2。24 条异常输入均在写入前被拒绝，26 条旧记录可读取，续聊只接受两条合法内容。52 份旧文件的哈希保持不变。设备仍为 rev792。

## Chat 输入准入复核

[严格工具参数与回答结构](evidence/serve-nested-chat-fields-20261217/README.md)修复发送前校验误收 164 条和误拒 2 条。270 条请求在 810 次对照中均与原生规划器一致。另核对 394 条嵌套消息，含 6 条需要按租户读取音频转写的历史。L1 通过，设备 rev792、独立客户端和推理代码均未改变。

[工具选择、预测分段、偏置编号与候选数](evidence/serve-candidate-inputs-20261217/README.md)的配套校验器已修复 76 组输入误收。207 条原生输入共 621 次判断一致。回执查询另修复 15 组误收，六版 SDK 共核对 84 组模拟错误。本组为 L1。设备 rev792、独立客户端及推理代码未变。

独立包 `0319006aa9c5` 在[恢复 Chat 文件历史](evidence/serve-chat-file-sources-20261217/README.md)时跨页核对文件与图片来源上限，并识别改名为 PDF 的压缩包和视频。配套合同修复 39 种误接收，781 次判定均与原生来源检查一致。服务端仍需核对权限和实际渲染。四种旧任务状态显式升级后保持不变，未重复读取工具。设备 rev792 未变。

[短 JSON 的内存准入](evidence/serve-dense-json-admission-20261217/README.md)已通过 Thor L2。原来 64,037 字节的数字数组至少占用 3,146,368 字节却未预留。现在余量不足时会在解析前拒绝密集请求，另一租户的 64 KiB 普通对话仍可用，恢复后按原键取回答案，无重复生成。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。

独立包 `c1db15fbd996` 在[恢复已存 Chat 历史](evidence/serve-stored-audio-headers-20261217/README.md)前检查 WAV 和 MP3 容器头。旧版误放行的 21 种错误来源均已拦截。Python 和两版 Node SDK 共 348 组本地与 GET 配对结果和原生一致。设备 rev792 保持原状。旧任务显式升级时保留四种状态，无重复工具读取。

[Chat 输入音频和已存页](evidence/serve-chat-audio-contract-20261217/README.md)的 L1 对照覆盖 62 组输入。配套校验器修复 41 组不同输入的误接收，802 次核对结果与原生一致。四版 Python SDK 完成 248 次模拟 GET。未执行音频解码或 ASR。设备仍为 rev792。

[Chat 嵌套消息和工具历史](evidence/serve-nested-presence-review-20261217/README.md)的 826 个不同请求在五处声明校验和两条原生路径结论一致。接受 145 个，拒绝 681 个。L1 仅核对输入准入。未更改设备与独立客户端。

## 后台任务取消与查询余量

[短对象的读取和写回执预留](evidence/serve-dense-object-reply-20261217/README.md)通过 Thor L2。密集小帧按展开量检查两份同时存活的 JSON，避免在无余量时提交事务。18 组读写对照、100 项原生回归通过。一次启动、12 条 TLS 请求验证低余量拒绝、另一租户正常使用和恢复后仅追加一次。设备 rev792 尚未包含此修复。R08 整服务物理内存硬上限仍待证明。

[Chat 密集消息分页](evidence/serve-dense-chat-page-20261217/README.md)已通过 Thor L2。含 175 个分段的消息页只有 5,532 字节，低余量时返回 503。小页和另一租户的对话仍可用，恢复后整页逐字节相同，续聊答出 `43`。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。

[后台取消持久化](evidence/serve-durable-response-cancel-20261217/README.md)已通过 L2。存储进程在低余量时直接提交当前检查点。两组 CPU 进程替换均未重放排队任务。Thor 上恢复额度前已落盘为 `cancelled`，后台所有权槽归零，恢复后首次 GET 成功。源码已验。设备仍为 rev792。整服务物理内存硬上限继续开放。

前一版的[低余量取消大记录](evidence/serve-owned-response-cancel-20261217/README.md)已通过 Thor L2。首段文本已送达，原租户取消使解码停止，另一租户仍答出 `42`。恢复后约 60 秒读到 `cancelled`，6 个流式事件和实际用量核对一致。源码已验，设备仍为 rev792。整服务物理内存硬上限继续开放。

[取消后台 Responses](evidence/serve-response-cancel-memory-20261217/README.md)时，大结果在内存不足时返回 503 并禁止自动重试。恢复后按原 ID 读到真实终态。Thor 上已完成的回答保持原文，运行中的任务确实取消，另一租户仍可生成。L2 源码短验通过。设备仍登记 rev792，R08 的整机物理内存硬上限仍待解决。

## Responses 断线查询客户端与声明

独立包 `4a8a30dfd0f3` 加强[会话追加回执核对](evidence/serve-recovered-item-identity-20261217/README.md)。Python 同步、异步和 Node 检查调用归属、隐式配对、附件、审批决定、工具结果及按查询公开的字段。46 组原生写入和查回一致，106 组变造全部拒绝，修复旧版 103 组误收。六版 SDK 最终包 1,920 次模拟查询通过。L1 通过。服务端需声明写入回执能力。设备 rev792 和回退包未变。

独立包 `343a729e6835` 支持[按原操作键查回四种写入](evidence/serve-stored-write-client-20261217/README.md)。Python 同步、异步和 Node 可以找回会话创建、元数据更新、追加条目及已存 Chat 元数据更新的结果。六版 SDK 共 400 次模拟查询，每次仅发送一个带查询标记的 POST。L1 通过。依赖服务端声明写回执，设备 rev792 保持原状。

独立包 `99f39a44f7f3` 在[分派函数前检查默认参数](evidence/serve-reader-implicit-arguments-20261217/README.md)，包括命名空间、动态替换和搜索结果。六版 SDK 对照 177 个原生案例，3,540 次普通与流式读取均一致，修复旧版 1,280 次误收。L1 通过。设备 rev792 未变。

[项目回答断线核对](evidence/serve-project-answer-prefix-20261217/README.md)通过 Thor L2。同步 Python 查询在收到 `7` 后退出，换进程以原 ID 取回 `792`，工具只读一次。新任务逐条保存已核对的事件，拒绝改写消息 ID 或文本的结果。旧任务仅能核对当时保存的信息。示例使用完整源码和配套创建回执，设备 rev792 仍为停止态。

[项目查询连续中断恢复](evidence/serve-project-turn-recovery-20261217/README.md)通过 Thor L2。Responses 已知 ID 用 GET，未收到 ID 用原键查询。四版 Python SDK 跨进程续接，两项任务各读一次、均答 792。Chat 再次断线后也核对新收到的工具 ID 和参数。完整源码提供示例。设备 rev792 仍为停止态，尚无创建回执。

独立包 `c8692a12ecbe` 在后台流结束后[核对已收片段与查询结果](evidence/serve-cancelled-stream-binding-20261217/README.md)。取消时可保留部分文本和工具参数，调用选择器不分派工具。六版 SDK 各端共 210 组对照，旧包误收的 130 组冲突均被拒绝，另 470 组取消和查询与先前一致。L1 通过。设备仍为 rev792。

独立包 `c918831957b5` 支持[单次取消后台回答](evidence/serve-cancel-recovery-matrix-20261217/README.md)，保留真实终态，出错后应用可按原 ID 查询进度。六版 SDK 离线回放 260 组，每组只发一次取消，另 210 组 GET 与上一版一致。L1 通过，可独立使用。设备仍为 rev792。

独立包 `3d81d9677fa5` 支持[按回答 ID 查询一次](evidence/serve-stored-response-read-20261217/README.md)。后台任务还在运行时，应用可使用已保存的 ID 继续 GET。六版 SDK 离线回放 210 次 GET，返回 50 个完成结果和 30 个未完成状态，拒绝 100 个错配，30 个错误均未重发。L1 通过。按键找回未知 ID 另需创建回执，设备 rev792 暂无此服务端能力。

[项目工具断线恢复](evidence/serve-project-receipt-recovery-20261217/README.md)通过 Thor L2。六版 SDK 直连原生 TLS，两次首发均在应用读取正文前关闭。20 次查询找回两轮原回答，模型生成两次、工具只读一次，最终返回实际发行号 `792`。完整源码提供应用示例，独立包 `dfef7aca686c` 保持不变。查回依赖配套入口和引擎，设备 rev792 尚无该能力。

独立包 `dfef7aca686c` 的 Python 和 Node 客户端在[只查询原回答](evidence/serve-recovery-request-binding-20261217/README.md)时核对后台模式、业务元数据和显式设置。六版 SDK 离线拒绝旧版误收的 170 次错配，40 次合法对照通过，140 次原有判定保持一致。L1 已通过。需配套原生入口和引擎，已登记的 rev792 暂无创建回执。

Python 同步、异步和 Node 可以按原键[只查询已存回答](evidence/serve-responses-receipt-client-20261217/README.md)。公开声明覆盖普通与多代理请求。六版 SDK 离线回放 140 次，各发送一次。上一版独立包 `3c069d23f96c` 已通过 L1。需要创建回执的配套入口和引擎。设备 rev792 暂无此能力。持久任务来源摘要未变。

六版 SDK 的[创建恢复矩阵](evidence/serve-creation-recovery-matrix-20261217/README.md)覆盖 36 组自动重试和 140 组显式查询。6 组沿用 Thor TLS 记录，80 组离线回放，90 组为变体与反例。设备版本和方法覆盖数未变。

## 已存 Responses 的创建回执

[创建回执](evidence/serve-responses-creation-receipt-20261217/README.md)让客户端在首次响应丢失、尚无回答 ID 时按原键找回结果。Thor 上 Python 后台 JSON 与 Node SSE 均找回同一回答，重试和显式查询没有增加生成量。L2 源码短验通过，设备保持 rev792。新入口和引擎需配套使用。

## Responses 创建重试与后台任务

[Responses 创建](evidence/serve-response-creation-replay-20261217/README.md)收到 SDK 的正重试次数时，先核对是否会保存结果、排入后台或涉及上下文与工具。Thor 上后台 JSON 与前台 SSE 重发都返回 409，未重复生成。无状态前台对照、计数与已知 ID 查询正常。L2 源码短验通过，设备保持 rev792。

## 避免断线后重复生成已存 Chat

[恢复项目查询前核对工具调用](evidence/serve-chat-tool-prefix-20261217/README.md)已通过 Thor 主机 L2。原来换掉调用 ID 仍会读取发布记录。现在 8 次 ID 或参数冲突都在认领前被拒绝，正确回包可续接，旧版任务也可恢复。30 个进程、8 次强退，复用实机回包。设备 rev792 尚无创建回执。

独立包 `4acbcb41f513` 支持[核对 Chat 断流前已收片段](evidence/serve-chat-prefix-recovery-20261217/README.md)。Python 和 Node 客户端按选项比较内容和工具调用，已结束的选项要求完整匹配。576 组离线回放中 357 组恢复成功，216 组拒绝，3 组保留未知。已知 ID 可用原有 GET，按键查询需创建回执，设备 rev792 尚无此服务端能力。从 #761 至 #763 共用的任务版本升级后，四种状态保持，无重复工具读取。

[Chat 项目查询恢复](evidence/serve-chat-project-recovery-20261217/README.md)在两轮响应都丢失时仍能找回发行号 792。工具已认领但无结果时保留未知，第二轮已保存时仅查询原键。Thor 主机 L2 复用实机回包，9 种场景共 29 个进程，10 次中断，无重复工具读取。设备 rev792 不支持创建回执。

独立包 `785384c9bdce` 提供 [Chat 按键创建和只查询](evidence/serve-chat-receipt-client-20261217/README.md)。Python 标准库客户端和两版 Node SDK 共回放 102 组，24 组成功，9 组保留未知，69 组拒绝，无自动重发。依赖支持创建回执的服务。设备 rev792 尚无此能力。持久任务从 #740 至 #760 的共同运行版本升级后，四种状态保持原状，无重复工具读取。

[Chat 创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)已通过 Thor L2。首发开启 `store=true` 并携带独立键，未收到 ID 也可用原键和原请求找回已保存的完整回答。只查询时加 `q4t_replay_only=true`。JSON 和重建的 SSE 都未重复生成，项目工具只读一次，找回的回答为 792。设备 rev792 尚无此能力。

原生 TLS 入口现在转交重试标记。开启 [Chat 存储](evidence/serve-chat-creation-replay-20261217/README.md)时，未带键且重试次数为正的创建请求在生成前返回 409。Thor 上 Python 的 JSON 和 Node 的 SSE 各只生成一次，标记重发未增加 token，普通 Chat 正常。L2 源码验证通过。设备保持 rev792，外部代理可能丢弃标记，创建时仍须禁用自动重试。

## 断线后读回 Chat 回答

Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。四种持久任务状态可显式升级，无重复工具读取。此前独立包 `17d570fc8f1a`。设备保持 rev792，旧包和旧账本保留。

## 追溯更早的结论

[12 月 17 日精简前快照](HISTORY_STATUS_2026-12-17.md)保留当时全部状态记录。
其他阶段查[历史专题索引](HISTORY_INDEX_2026-12-17.md)、[开发日志](log/README.md)和[完成归档](DONE.md)。
更新本页时保留登记与任务表在前。详细过程写入对应任务、回执和日志。
