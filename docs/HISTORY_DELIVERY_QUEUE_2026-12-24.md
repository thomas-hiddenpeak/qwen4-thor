> **rev796 登记前快照** · 以下为 2026-12-24 主线 `61d2b5269770bb278772a17fe65ff09f6f08c9dd` 的原文。
> 历史中的“当前”指当时状态。后续操作请用[当前状态](STATUS.md)和[交付队列](DELIVERY_QUEUE_2026-12-12.md)。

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
| [#1465 双包交接](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1465) | Q02、Q03。[原生主备与四组容量](evidence/serve-native-continuity-20261223/README.md)已验。[双包签封与六向接续](evidence/serve-registered-continuity-20261223/README.md)已验。[两包 SDK](evidence/serve-paired-readers-20261223/README.md)已分别核对计算选择、结构化终态和 beta 业务。[首轮阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51312399678) 在 8 项夹具检查失败。定向 28 项通过，[合入点复验](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51324083904)通过原主机检查，后续 SDK 覆盖检查因漏计 ChatKit 状态查询失败 1 项。[#1473](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1473)修正计数并在相关 PR 前置核对。[旧上传、容器、视频页和 ChatKit](evidence/serve-paired-stores-20261223/README.md)已双向复核。原双包创建多代理提示都失败。[#1471 入口修复](evidence/serve-prompt-selector-20261223/README.md)通过 L2。[新入口四组容量](evidence/serve-paired-ingress-20261223/README.md)已通过，旧记录仅允许逐份匹配。[重签双包](evidence/serve-paired-prompt-recovery-20261223/README.md)已复核提示、浏览器、工具与双向压缩接续。[阶段检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51336011686)通过，覆盖原候选 e762acb。[#1476、#1479 更新后的四组容量](evidence/serve-tool-delivery-20261223/README.md)已通过。[新阶段检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51354495505)在 a418e88a3 通过。[新签封双包和六向续答](evidence/serve-tool-summary-continuity-20261223/README.md)已验。[双向压缩与会话交接](evidence/serve-signed-summary-20261223/README.md)已验。[阶段检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51365498900)在 f6718ba14 通过，两包各 208 份文件与受检提交匹配。[37 项部署条件、托管回退与业务接续](evidence/serve-signed-service-20261224/README.md)已核对。仍需保留旧版并完成实际登记，身份不符保留旧登记 | 实机场景 L2 已验，转入下列同一次 L3 综合发行。核对停止态与可归档记录期间并行准备交接材料 |
| [#1476 多代理压缩拒答](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1476) | A07、A12、Q01。[源码差分](evidence/serve-compaction-input-ids-20261223/README.md)已定位并隔离随机存储 ID，保留显式输入和真实拒答。新签封主备双路径、前缀、原拒答与切换均通过。原设备用未压缩历史 | L1、L2 已验。随 #1465 合批 L3，核对登记后关单 |
| [#1479 工具历史压缩](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1479) | A07、A12、Q01。[普通函数与自定义工具](evidence/serve-compaction-tool-ids-20261223/README.md)的摘要已隔离随机 ID。新签封包保留文件、调用关系和真实拒答已复核。必要时继续使用原历史 | 源码与双包 L2 已验，随 #1465 合批 L3 |
| [监督器首次 CI 失败](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) | R01、R09、Q03。[两条时限路径](evidence/serve-orphan-boundaries-20261222/README.md)可区分，首次原因未定。实际再现时保留断言、时间线及任务链接，按阶段定位。回退保留原有断言与失败记录 | 下次出现现场时 L1 定位，预留 30 分钟。运行时修复另做 L2 |
| 用户安排长稳前复查 | Q03。[实时检查和原版检查](#当前设备的长稳入口)已通过，启动前仍需实测至少 12 GiB 及连续 GPU 窗口。余量不足保留现场，旧程序按需还原 | 入口 L1，约 1 分钟。用户另排 24 小时实跑 |
| 综合发行和交接 | Q02、Q03。依赖[候选核对](#验收依赖与排期)、签封业务、六向任务续答、托管回退、阶段 CI 和在机停止态。切换前保留 rev794 和旧数据，新格式写入后只在具备读取能力的包间回退 | L3，预留 2 至 3 小时。源码冻结后并行执行阶段 CI 和迁移验收 |

以上是满足条件后的工程估计。协议核对与回放准备可并行。现场出现可复现的部署错误时，优先定位受影响的请求、程序与状态。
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

[MCP 选择预检](evidence/serve-mcp-choice-20261221/README.md)已覆盖指定名称、整台服务器、过滤和混合列表。[声明和目录参数](evidence/serve-mcp-targets-20261221/README.md)已对照普通及 beta 创建与计数。缺少历史或目录时仍由服务确认。

[搜索与解释器的原生回执](evidence/serve-public-search-callers-20261221/README.md)保留驱动的空值处理失败。首次启动收到 14 个结果，补验只发剩余 2 个。最终错误定位修订按 L1 复核。设备切换留待综合发行。

## 已登记版本与使用限制

**可部署范围**　rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包支持[部分写入结果查回](SDK_METHOD_COMPATIBILITY.md#按操作选择恢复方式)、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

**写操作只发送一次。** rev794 主备包无法识别会话删除等操作的重试。写入时关闭 SDK 和代理的自动重试，
同时关闭 HTTP 自动跳转。仅把重试上限设为零仍可能在 307 或 308 后重复发送。
可用[单次写入助手](SDK_METHOD_COMPATIBILITY.md#单次写入)，每次操作使用新副本，
直接请求最终地址。[六版 SDK 对照](evidence/serve-sdk-single-write-20261218/README.md)
任何版本遇到中断或 `409 stored_write_outcome_unknown` 都要先按原租户核对结果，协调并发写入后再决定下一步。

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。综合发行候选在验，设备切换时间未定。

231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

**需要更新服务包的场景**　需要 Chat 历史标识或条件读写，或需要查回文件、上传会话和分片创建结果时，须等到下次综合发行完成相应的存储验收。使用 rev794 时每次生成分配新的完成 ID。以下场景均按上文关闭自动重试和跳转。

* 删除会话或会话条目、[Agent 会话与工件删除、工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)、[Agent 会话写入](evidence/serve-agent-session-retry-20261218/README.md)及[另 40 项应用写入](evidence/serve-application-write-guard-20261218/README.md)。
* [向量库、文件关联和批次创建](evidence/serve-vector-write-retry-20261218/README.md)、[技能和容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)、[会话、通话与资源写入](evidence/serve-session-write-retry-20261218/README.md)、[beta 删除重试](evidence/serve-beta-delete-retry-20261221/README.md)、[ChatKit 浏览器与直接上传](evidence/serve-chatkit-browser-retry-20261218/README.md)。

依赖这些新保护的部署需等待下次综合发行。

**使用 rev794 的输入与资源限制**

* 在提交前按原 JSON 核对[视频帧时间戳](SDK_METHOD_COMPATIBILITY.md#恢复-chat-视频消息)，避免先舍入后放行超限值。

* 向 Responses 或会话写入前，客户端先[核对文件和图片来源](evidence/serve-response-media-sources-20261218/README.md)。
* 限制[向量库分页量](evidence/serve-vector-page-memory-20261218/README.md)、[语料规模和并发检索数](evidence/serve-vector-search-memory-20261218/README.md)，内存余量低时暂缓导入。
* 使用[无前置标签的录音](evidence/serve-audio-source-routing-20261218/README.md)，转录视频前确认音轨，避开 Matroska 和 Ogg 中的 FLAC。
  [单段拒答和语音引用](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)须避免把引用位置套到另一段转写。

## 已核验的源码与独立客户端

**接入或回退前**　按[应用目录核对步骤](SDK_METHOD_COMPATIBILITY.md#核对应用目录)选择单轮、工具续答或项目查询包。用原登记提交分别验包和核对文件，保留签发包与原任务目录。如下所列为各项能力开始可用的版本。

**离线还原 Chat 消息页**　[八文件包 `b4399e9c1b11`](evidence/serve-chat-page-snapshot-20261223/README.md)和同版源码使用同一份页内容计量和还原，覆盖跨页录音、拒答和工具结果。回退 `3f1b92ffda03` 前先把每页保存成稳定的普通数据。

**语音历史与工具**　[八文件包 `3f1b92ffda03`](evidence/serve-chat-audio-transcript-20261223/README.md)和同版源码先验证完整转写，再转成 ID 或准备工具。回退 `31189308e7bf` 时按[续聊说明](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)检查原回包。

**只核对 Chat 本地凭据**　[同版示例](evidence/serve-chat-offline-20261223/README.md)对数字和严格 JSON 任务都保留未完成的历史文件。旧版只查凭据时仍可能写入历史。[两种入口的选择](APPLICATION_SERVICE.md#只核对项目查询凭据)

**只核对 Responses 本地凭据**　[同版示例](evidence/serve-project-offline-20261222/README.md)恢复时省略能力参数或传空值。以前依赖空值按 ID 查询的应用须传入原能力信息。回退后勿用旧版空值路径做离线复核。

**项目回包期间切换身份**　[同版 Python 和 Node 示例](evidence/serve-project-scope-20261222/README.md)在接受回包与交付凭据前复核身份。保留目录，用原配置接手。退回旧源码须独占并固定客户端配置。

**固定 Python 客户端项目**　[八文件包 `31189308e7bf`](evidence/serve-sdk-project-defaults-20261222/README.md)用于 Responses 查回、取消与续读，写入助手可用[工具续答包](evidence/serve-sdk-project-package-20261222/README.md)，Evals 另取源码。回退 `c772d3528d2d` 时隔离原项目的 SDK、HTTP 客户端与进程环境。

**已存 Chat 的同名重建**　仓库的 [Python 单页助手](SDK_METHOD_COMPATIBILITY.md#读取已存-chat-的单页消息)在开始时固定查询。创建、原键查回和条件读写按[已有证据](evidence/serve-chat-page-history-20261223/README.md)核对，不能把旧写入交给新记录。rev794 保留唯一完成 ID。

**从同一项目核对 Chat**　[八文件包 `c772d3528d2d`](evidence/serve-chat-history-project-20261222/README.md)固定一次读取的入口和传输。Python SDK 助手另取完整源码。退回 `02a4152a79d1` 时，应用须自行固定项目和环境。

**核对独立历史**　[引用原件和在先页面](SDK_METHOD_COMPATIBILITY.md#核对独立保留的历史消息)分开保存。旧包可能接受错误的引用或误拒有效图片，回退至 `329a0415a` 时此类读取保留新版。

**核对本次输入**　[实际提交的消息](SDK_METHOD_COMPATIBILITY.md#核对实际提交的消息)在发送前核对状态、媒体和内容，旧版可能把隐藏的图片 URL 当作原件。回退到 `5708ac06a` 的三包时，涉及这类原件的查询保留新版。

**核对注册模板**　[保留两轮原件及变量](SDK_METHOD_COMPATIBILITY.md#核对模板绑定和消息原件)，字符串输入进入新断点。退到 `fedec3ee2` 的三个前包时，登记核对和新断点续读保留新版，勿重做工具。

**核对无工具原件**　[客户端](SDK_METHOD_COMPATIBILITY.md#核对注册提示的大小)对每一轮模板分别核对 256 KiB。回退到 `c614bd220` 的三个前包可能漏查无工具的超限原件，涉及此类记录时保留新版并按原 ID 核对。

**核对文档标题**　[十六文件包 `276e1c1e3023`](evidence/serve-response-local-target-title-20261223/README.md)含工具续答、标题和引用核对。按[应用步骤](SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题)保留原审批与独立文档快照。注册版还需[读取器返回的证明](evidence/serve-verified-project-title-20261223/README.md)。可退回同版完整源码。原八文件、十文件包及设备 rev794 未附带标题示例。

**保留工具结果简写**　[八文件包 `02a4152a79d1`](evidence/serve-chat-result-parts-20261222/README.md)在显式开启时接受省略类型的原生文本段。退回 `4397d63ba34b` 后新回填使用显式类型，已提交的原文保持不变。

**上传与批次文件**　[多步读取](evidence/serve-upload-client-snapshot-20261222/README.md)沿用同一份 SDK 配置。上传助手可用工具续答包，完整批次仍需同版源码。rev794 不提供上传创建回执。旧版核对期间不可更改客户端配置。

**读取容器或文件列表**　[容器可见性与 Files 分页](evidence/serve-page-project-20261222/README.md)沿用原项目。容器只读集合，可用十文件包。Files 取完整源码，遇到中断保留最后处理成功的游标。

**核实同一项目的输入**　[续答读取](evidence/serve-followup-project-20261222/README.md)的首个请求与后续各页保留原项目默认头。共享传输变化或断线时不交付，恢复后沿用原键或已知 ID 从头核对。

**读取前核对本地原件**　[三个独立包](SDK_METHOD_COMPATIBILITY.md#核对应用目录)可在发送查回请求前排除已知前序 ID 或程序原件冲突。首次查回未知 ID 仍需一次请求。[六版 SDK 对照](evidence/serve-response-local-target-20261223/README.md)含断点及取消。

**应用侧核对工具续答**　先保留[仍在等待的程序原件和模板版本](SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件)。[普通工具调用归属](SDK_METHOD_COMPATIBILITY.md#核对工具调用归属)在交付和续读时复核。查回和取消前核对[原请求的工具选择](SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择)。多代理启用时核对[托管操作重名](SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名)。[封存前文与公开输入页](SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页)分开保存。查回含多代理配置的请求时保留[原选择](SDK_METHOD_COMPATIBILITY.md#核对多代理配置和原查回选择)。[十文件包 `d5beaabde59a`](SDK_METHOD_COMPATIBILITY.md#工具续答独立包)可[核对程序和多代理历史](SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史)、[区分历史与本轮 MCP 审批](SDK_METHOD_COMPATIBILITY.md#区分注册提示中的历史与本轮审批)、[核对已结算的客户端动作](SDK_METHOD_COMPATIBILITY.md#读取注册提示中已结算的客户端动作)、[推理与压缩历史](SDK_METHOD_COMPATIBILITY.md#保留注册提示中的推理与压缩历史)、[缓存、压缩与访问设置](SDK_METHOD_COMPATIBILITY.md#核对注册提示的缓存压缩与访问设置)、[审核与预热](SDK_METHOD_COMPATIBILITY.md#核对注册提示的审核与预热)、[生成设置](SDK_METHOD_COMPATIBILITY.md#核对注册提示的生成设置)、[继承格式](SDK_METHOD_COMPATIBILITY.md#核对继承的输出格式)、[已有结果的目标](evidence/serve-result-originals-20261223/README.md)、[模板条目引用](evidence/serve-prompt-references-20261223/README.md)、[已结算调用](evidence/serve-prompt-results-20261223/README.md)、[搜索历史](evidence/serve-prompt-search-20261223/README.md)、[两轮版本](evidence/serve-followup-prompt-20261223/README.md)和[断点后的全部输入](evidence/serve-followup-resume-20261223/README.md)。[八文件包 `0d81da1c825a`](evidence/serve-response-local-target-reader-20261223/README.md)可核对单轮。回退到 `ec3619f0c2be` 的三个独立包时，需核对[注册函数约束](evidence/serve-prompt-function-schema-20261223/README.md)的任务保留新版和原件。无仓库应用先在可信检出验包再取文件。

**续答首次回执丢失**　[按原键核对](evidence/serve-tool-key-inputs-20261222/README.md)可用工具续答包或同版源码。八文件包 `4397d63ba34b` 改进程序子调用的读取，退回 `2bba9d471dc3` 遇到隐式子调用时保留新版。应用须独立核实实际输入后再交付。

**会话续答与实际输入**　使用工具续答包或[同版完整源码](evidence/serve-confirmed-tool-inputs-20261222/README.md)按已知响应 ID 读取此前快照和本轮结果。可[按固定父 ID 核实本轮分支](evidence/serve-fixed-parent-inputs-20261222/README.md)。可变会话可凭整批回执[核对异步补交](evidence/serve-split-tool-inputs-20261222/README.md)，也可[同轮核对批准与拒绝](evidence/serve-confirmed-mcp-inputs-20261222/README.md)。退回原版须由应用逐页核对。设备版本未变。

**同步工具分次写入**　[独立包 `2bba9d471dc3`](evidence/serve-partial-sync-inputs-20261222/README.md)给直接追加提供显式选项，完整续答仍须收齐同步结果。退回 `0d3163fc5e17` 要保留新版助手或逐批人工核对。按响应 ID 核实各批可用工具续答包或同版源码。

**隐式函数目标**　[独立包 `0d3163fc5e17`](evidence/serve-implicit-tool-targets-20261222/README.md)按提交顺序核对唯一目标与已有条目。会话须核对实际收录结果。退回 `af225d09d68e` 要保留[新版助手与原件](SDK_METHOD_COMPATIBILITY.md#省略调用-id-时如何查回)。

**工具拒绝和查回**　[Responses 独立包 `af225d09d68e`](evidence/serve-original-tool-feedback-20261222/README.md)支持明确调用 ID 的原始反馈核对。退回 `b4f04eb5d4a2` 要保留新版助手。[Chat 的拒绝记录](evidence/serve-tool-rejected-batch-20261222/README.md)另用完整 Python 源码。

**Chat 工具选择**　[独立包 `b4f04eb5d4a2`](evidence/serve-chat-tool-controls-20261222/README.md)检查本轮声明、具名引用、允许列表和工具名称。查回前遇到不一致时保留原始记录。退回 `b64ef9ff578e` 时由应用[补做检查](SDK_METHOD_COMPATIBILITY.md#核对-chat-工具选择)。

**Chat 对数概率**　[独立包 `b64ef9ff578e`](evidence/serve-chat-token-probabilities-20261222/README.md)核对正文、拒答及候选项。已收片段中的正数或非零下溢会在恢复请求前被拒绝。[按原始记录核对](SDK_METHOD_COMPATIBILITY.md#核对-chat-对数概率)

**Chat 生成字段**　[独立包 `bd5e79c644ed`](evidence/serve-chat-generation-fields-20261222/README.md)对齐 JSON、SSE 与写入查回，按原始整数核对序号、时间、用量和 token 字节。[工具回填和音频续聊](SDK_METHOD_COMPATIBILITY.md#核对-chat-生成字段)

**Chat 引用位置**　[独立包 `ffd026653b63`](evidence/serve-chat-citation-offsets-20261222/README.md)按精确整数与原文长度核对引用。保留原请求、原始数字和拒答顺序。[续聊与元数据回执](SDK_METHOD_COMPATIBILITY.md#核对-chat-引用位置)

**断线后的任务归属**　[独立包 `a7579b919d5d`](evidence/serve-stream-origin-20261222/README.md)在续读或重放前排除已知的前序任务，首次见到的 ID 须通过检查才会写进游标。[恢复步骤](SDK_METHOD_COMPATIBILITY.md#流式断点的任务归属)

**后台查询和轮询**　[独立包 `1d2d281427a3`](evidence/serve-pending-ledger-20261222/README.md)在交出轮询 ID 前检查本地记录和已发布的工具输出。按创建键查回的 JSON 未通过校验时，勿采用回包中的新 ID。[查回方式](SDK_METHOD_COMPATIBILITY.md#按创建键或-id-查回)

**后台取消的本地检查**　[独立包 `cd718d21ebdf`](evidence/serve-cancel-preflight-20261222/README.md)发送前检查工具历史、审批、格式根引用和审核模式。回复不明时[按原 ID 查回](SDK_METHOD_COMPATIBILITY.md#发送取消前核对本地记录)。

**续答程序归属与回填**　[独立包 `e19ce06aa2af`](evidence/serve-program-dispatch-20261222/README.md)核对原始派发、完整历史和第二次工具结果。复用 [CSV 真实查询](evidence/serve-program-sheets-20261220/README.md)。保留[前一版的父 ID 检查](evidence/serve-parent-history-20261222/README.md)及原始回执。[操作方法](SDK_METHOD_COMPATIBILITY.md#原程序的第二次工具调用)

**项目登记查询**　用[显式格式与事件读取](SDK_METHOD_COMPATIBILITY.md#读取结构化项目查询)，核对原程序回执和登记值。旧 SDK 可能把过程消息当成答案。[六版回放](evidence/serve-sdk-parsed-20261222/README.md)沿用独立包 `d9892c68e1e0`。

**后台取消与工具结果**　[独立包 `d9892c68e1e0`](evidence/serve-cancel-tools-20261222/README.md)核对取消返回的原件。[复核同一份回包](SDK_METHOD_COMPATIBILITY.md#核对取消返回的工具结果)时使用包内选择项。出错按原 ID 查回，不重复取消。

**注册提示的概率继承**　[独立包 `6ff85750d140`](evidence/serve-prompt-scores-20261222/README.md)按原提示版本核对概率设置和 GET 可见性。沿用[原请求与签发方式](SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率)，冲突保留最后确认位置。

**原生生成设置**　用[独立包 `eff6b356b6c1`](evidence/serve-effective-settings-20261222/README.md)核对项目回答及工具调用使用的采样、截断、文本、推理和实际服务档位。使用注册提示时保留原请求中的省略与显式空值。冲突停在最后确认位置。升级前按 `xhigh` 排队的旧任务还需[原始排队快照](SDK_METHOD_COMPATIBILITY.md#核对生成设置)。

**工具交付与原请求**　从[独立包 `9603a2217f10`](evidence/serve-instructions-tools-20261222/README.md)起，仅以指令创建且没有历史的请求只能交付已声明的调用。读取普通输入的原生回包时也核对操作默认值。请传入完整请求，保留省略字段。引用历史时另保留对应的工具记录。

**Python 原始回包**　从[独立包 `7f52e9106229`](evidence/serve-python-raw-lookup-20261222/README.md)起，同 ID 回调可直接返回 `responses.with_raw_response.retrieve` 的结果。传输和鉴权的重试由回调控制。

**前台流查回**　从[独立包 `3132ed5e1a18`](evidence/serve-foreground-recovery-20261222/README.md)起，通用读取器收到完整流式创建体及回调时核对原操作和工具默认值。已解析的结果无法证明原始数字。

**词元和候选概率**　从[独立包 `a62a40f406e2`](evidence/serve-raw-probabilities-20261222/README.md)起，专用读取助手在转换前核对可见分数和原始字节。旧追加记录按键查回只供核账，避开误拒旧引用的 `28d395280d1a`。前台流中断请用专用助手查回，保留原请求和已确认位置。

**引用与事件位置**　从[独立包 `28d395280d1a`](evidence/serve-raw-positions-20261222/README.md)起，Python 和 Node 在 SDK 转换前核对位置，保留精确等值写法。自定义查回回调显式关闭重试和重定向。

**查回回答和依据**　从[独立包 `b6a50ff6daa2`](evidence/serve-search-raw-answer-20261222/README.md)起，Node 读取器可从同一次 GET 核对原 `output_text`、消息和命中分数。断流回调直接返回 SDK 请求。旧包对照同一份原文。

**高精度检索条件**　[八文件包 `0cdbc97ad24b`](evidence/serve-search-history-exact-20261222/README.md)与同版源码分页助手按原数值判断前版受限的 336 组。Node 需要显式启用精确读取。已有任务沿用签发检查点的版本。

**项目资料检索**　[八文件包 `54b768514769`](evidence/serve-search-history-decimals-20261222/README.md)配合同版分页助手，核对历史筛选和原分数。退回 `e4a1adb3accc` 时核对原始报文，尤其注意数字临界点。

**动态函数声明**　[八文件包 `e4a1adb3accc`](evidence/serve-history-declarations-20261222/README.md)与同版源码分页助手核对历史声明里的数值约束。回退到 `3f03cabcbb46` 时，应用须对照原始有效声明复核必填项、参数及回填。

**带小数的会话历史**　[八文件包 `3f03cabcbb46`](evidence/serve-sdk-history-numbers-20261222/README.md)与同版源码分页助手支持按原会话或前序响应核对后续读。回退时保留签发检查点的读取器。不要删去历史或将小数强转成浮点数来绕过冲突。

**重复审批的查回**　[八文件包 `404867838b40`](evidence/serve-mcp-prior-20261222/README.md)核对同一审批在可见历史中的原调用和结果。保留原始执行回执与确认位置。回退到 `c1bc5a646b7c` 时由应用核对，未知结果不得重发。

**SDK 查询条件**　[八文件包 `c1bc5a646b7c` 和 Evals `c4fb4dadf32d`](evidence/serve-sdk-query-20261222/README.md)已核对默认查询变化、Node 认证取值、Files 跨页读取与失联后的 GET。写入、Files 和项目查询另取同版源码。回退到 `c05b89daa358` 和 `5aed83ddcea0` 时，逐操作使用空默认查询的独立客户端和传输。

**上传完成后核验内容**　[六版 SDK](evidence/serve-upload-completion-20261221/README.md)可按原键查回会话、比对已知 File ID 并按原顺序核对内容。回退分步核验，不能仅凭摘要接受新 ID。rev794 没有创建回执。

**Batch 下载**　[六版 SDK 回放](evidence/serve-batch-download-20261221/README.md)核对[一次取回全部文件和行索引](SERVE_ACCESS.md#一次取回-batch-文件和行索引)。从可信入口首次接收的摘要仅供后续核对。回退用任务 ID 与原件分步复核。使用同版完整源码。

**Batch 生成行**　[完整源码助手](evidence/serve-batch-generation-20261221/README.md)按原输入和结果两段字节核对 Chat 与 Responses。退回旧版源码时逐接口手工核验。独立包 `97ffd04adf30` 仅新增 Node 输出检查导出，回退包 `49b10851fe16` 保留原有收发检查，两包均不含 Batch 助手。

**Chat 项目查询**　[认领后接手](evidence/serve-chat-claim-20261222/README.md)已在 Thor 核对原工具流、认领与回填，支持有效前缀和重新分片。交付为同版完整源码。回退至 `90218a563` 前手工比对原件，冲突保留整个操作目录。

**Chat 整轮恢复**　[11 个读取入口和项目查询](evidence/serve-chat-turn-handoff-20261221/README.md)已核对带诊断前缀的工具与拒答历史。末轮断线保留原操作目录，按原键接手。回退时保留原件并手工核对历史与执行记录。

**历史与引用**　[续答前的检查](SDK_METHOD_COMPATIBILITY.md#续答前核对历史分段)覆盖消息和工具结果分段、引用与可见概率。回退至 `b47a2e520` 时自行核对分段。[分页读取](SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查)检查每条顶层字段，整页成功后再提交。回退至 `068037d88` 后自行核对每条记录。[单项读取](SDK_METHOD_COMPATIBILITY.md#按-id-查回会话单项)核对原条目 ID、29 类顶层字段和选择投影。回退至 `f4d2f10df` 后自行核对首次 GET。[应用合同与单文件 OpenAPI](evidence/serve-history-function-contract-20261221/README.md)已区分读取历史和直接追加。引用后若因已存字段不匹配而失败，按 `items[i]` 查原记录。回退到 `182aa57a5` 时，对照原件与[同版分页助手](SDK_METHOD_COMPATIBILITY.md#历史分页中的媒体)判断合法空值。

**计算机动作**　[独立包 `914885299e1b`](evidence/serve-computer-actions-20261221/README.md)检查单动作、批次和待确认项，回退至 `65c3a4d0e121` 时由应用自行核对。[服务源码](evidence/serve-native-computer-20261221/README.md)支持声明、生成、计数、截图续答和断点查回。回退至 `44aee9b86` 前停止发起新动作，保留同版服务供查回。设备 rev794 未更新。[预检源码](evidence/serve-computer-preflight-20261221/README.md)按可见动作核对确认与截图，回退至 `b1b4798ce` 需自行核对。

**搜索工具选择**　[源码预检](evidence/serve-search-tool-choice-20261221/README.md)统一网页搜索版本、文件搜索与有效声明。回退至 `30a3d79c5` 时使用允许列表并由服务复核。

**Shell 和补丁选择**　[源码预检](evidence/serve-public-tool-choice-20261221/README.md)按可见目录核对工具类型与直接调用权限。回退至 `f02e9b366` 后选 `local_shell` 用必选列表，由服务核对目录。

**客户端动作的结果**　[独立包 `65c3a4d0e121`](evidence/serve-client-action-receipts-20261221/README.md)核对补丁、旧式本地命令及计算机结果。回退至 `aa9cc9240fbd` 时自行核对来源、状态和截图字段。核对失败后不认领、不重发。

**MCP 审批回显**　[独立包 `aa9cc9240fbd`](evidence/serve-mcp-decision-echo-20261221/README.md)拒绝和原件或执行回执矛盾的附加决定。回退至 `ec14a54ee34e` 须手工检查条目、提案、决定与理由。rev794 继续分轮提交。

**托管函数**　[独立包 `c05b89daa358`](evidence/serve-managed-interruptions-20261222/README.md) 在普通和 beta 中断查回时核对技能、自动化和代理操作的调用、结果与可见事件。回退至 `09f0272acc19` 时由应用核对。在途任务保留原签发版本。

**中断查回**　[独立包 `09f0272acc19`](evidence/serve-interrupted-receipts-20261222/README.md) 核对整轮停止前已返回的客户端结果和附带审批。回退至 `4410430f2f9e` 时自行对照原调用、决定和业务账本。

**截图续答**　[独立包 `4410430f2f9e`](evidence/serve-terminal-screenshots-20261222/README.md) 检查 Responses 普通及 beta 的终态截图。回退至 `7e8b183700cb` 时由应用核对可见来源、已知历史与中断结果。

**会话追加**　[独立包 `7e8b183700cb`](evidence/serve-screenshot-write-receipts-20261222/README.md) 可核对 17 类工具原件。回退至 `a63a965ba27d` 或用设备随包版时，应用另核对计算机动作、确认项、截图原件及投影。

**重放终态**　[独立包 `a63a965ba27d`](evidence/serve-replay-operation-20261222/README.md) 在 GET 前核对原终态的任务标签、后台和存储标志。
退回 [`cd229240b215`](evidence/serve-replay-accounting-20261222/README.md) 时需手工核对这三项。该版已核对完成时间、用量明细和执行设置。
退回 [`04dee83f3d19`](evidence/serve-replay-diagnostics-20261222/README.md) 时须另核时间、用量和执行设置，退回 `ebe6f191b535` 时还须核对失败、截断和工具扩展字段。不依据冲突记录重试或入账。

**工具结果的归属**　[独立包 `ec14a54ee34e`](evidence/serve-response-result-owners-20261221/README.md)核对函数与自定义工具结果的调用来源、已知正文和可见状态。回退至 `2a390cd367f5` 须按原输入逐项核对。未知历史仍需应用补证。

**函数结果回填**　[独立包 `2a390cd367f5`](evidence/serve-function-media-continuation-20261221/README.md)保留 Responses 函数结果的合法空值。直接追加须传原会话 ID。回退到 `2b6fccb77ff9` 需自行按原请求及目标合同核对这些字段，避免改写原文或重复执行。

**HTTP 200 后的错误**　[独立包 `2b6fccb77ff9`](evidence/serve-response-stream-errors-20261221/README.md)先核对诊断再交给 SDK。终态失败、截断和连接异常不能授权工具。回退至 `3c96a0e1853d` 后自行核对错误原文与可信 ID。

**取消和删除**　[错误索引](evidence/serve-response-sdk-error-index-20261221/README.md)区分 SDK 异常与本地拒绝。新版单次写入助手在发送前校验普通和 beta 的响应 ID。助手单独取源码，八文件读取器包不变。退到 `75cf1e4dd` 时自行核对普通目标。

**恢复响应归属**　[独立包 `3c96a0e1853d`](evidence/serve-response-checkpoint-identity-20261221/README.md)核对已见的模型、创建时间、父响应和会话。回退到 `f1ea1a6752fd` 后，已有 `q4t_rc3` 的任务须沿用签发包。旧任务自行比对首个可信快照。

**保存注册提示设置**　[独立包 `f1ea1a6752fd`](evidence/serve-prompt-checkpoint-20261221/README.md)跨进程核对工具选择、并行、次数和继承的格式类型。回退至 `c1900b55043a` 后，已有 `q4t_rc2` 的任务保持使用签发包。旧检查点要另对照可信首帧。

**断点前的工具顺序**　[独立包 `c1900b55043a`](evidence/serve-stored-tool-order-20261221/README.md)可按原 ID 单独复核完整流。已有终态要传入原结果，原游标保持不变。退到 `278304ac7d74` 时应用先自行核对完整流，保留原执行台账。见[用法](SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序)。

**旧会话的工具声明**　[独立包 `278304ac7d74`](evidence/serve-inherited-tool-projection-20261221/README.md)核对公开的初始目录和搜索结果，按可信历史中生效的声明检查参数和回填。完整可信历史下，未启用的调用在认领前被拒绝。退到 `d9fef1cfb244` 时另核对可调用目录、省略严格标记的声明与发现结果。

**Responses 参数读取**　[独立包 `d9fef1cfb244`](evidence/serve-constrained-function-arguments-20261221/README.md)在 JSON、流末、续读和按键查回时核对本轮启用的非严格参数。退到 `f954a6e6cc64` 时，应用自行核对再派发。

**Chat 工具参数**　[提交与预检](evidence/serve-chat-parameter-selection-20261221/README.md)按当前工具选择和并行策略检查非严格参数。回退到 `ff73f51a5` 后先用原生预检。设备包未变。

**Responses 选择工具**　[创建和计数](evidence/serve-response-parameter-selection-20261221/README.md)按各自空值规则检查，包含发现目录和隐式严格模式。退回 `5a0c98892` 时由应用另查初始及追加声明。

**按操作设置请求头**　[两个独立包与同版源码](evidence/serve-sdk-operation-headers-20261221/README.md)检查默认操作键和重试计数。
回退 Chat 与 Responses 到 `61c6c2c05cb5`、Evals 到 `98b73b2c1d2d` 或源码到 `98d360de2` 时，先手工排除环境、SDK 和 HTTP 的默认操作头。保留未决写入。

**多代理选择**　[普通与 beta 路径](evidence/serve-response-selector-headers-20261221/README.md)在按键查回、读取、续流、后台取消和输入分页等操作前检查默认头。
退回 `8f95429f921c` 和 `99a013541` 的助手时，先在 SDK 和 HTTP 客户端移除默认 `OpenAI-Beta`，按原记录显式指定两项选择。

**Batch 元数据**　[应用合同](evidence/serve-batch-metadata-20261221/README.md)允许空键。旧版预检可能拒绝真实回包，更新时保留原始请求。凭据库仍按各自的规则检查。

**Batch 结果**　[按 ID 查询任务和文件信息](SERVE_ACCESS.md#已知-batch-id-时读取任务和文件信息)，再[按原输入核对结果文件](SERVE_ACCESS.md#按原输入核对-batch-结果文件)，分别处理每行状态。回退时保存两份原件逐行核对。源码交付，独立包不变。

**结构化回答**　[主助手在过程消息中拒答](evidence/serve-structured-refusal-20261221/README.md)后，即使最终 JSON 合法也不交付。原终态保留供恢复核对。旧版请先逐条检查主助手消息。

**Chat 原样文本**　[独立客户端](AGENT_TOOL_CLIENT_2026-11-02.md#让-chat-原样返回文本)支持字符串提示和关闭解析的消息请求。保留原始字段和字节。旧包请用已解析的消息新建，不能将正文标签当作调用。

**已存 Chat**　[整轮恢复](evidence/serve-chat-stored-turn-wire-20261221/README.md)先核对原始字段，再生成续答消息。输入全失时须提供可信历史标识。回退到 `dd86db4fe974` 后先人工核对原件与工具账本。

**Responses 工具回填**　[手动交接](evidence/serve-project-followup-20261222/README.md)在原目录核对认领、发行引用和第二轮完整请求。退至 `ed748199b` 前保留原件，按原记录复核两轮操作。独立包不含此示例。

**Chat 首轮终态**　[完整示例](evidence/serve-chat-first-decision-20261222/README.md)会在原目录保留已确认的拒答、长度截止和内容过滤。旧任务首次接手时可按原键核对一次。退至 `86ecd1fab` 前保留 `result`、`call-end` 和原流，旧版只会报告未决。

**回答 ID 核对**　[恢复第二轮](evidence/serve-project-answer-pin-20261222/README.md)时，已有文件中的空 ID 会在查回前被拒绝。文件尚未写入时仍可凭已校验的创建事件恢复。退至 `23f04599d` 前核对任务的 `answer-id`、原操作和事件。

**首轮 ID 核对**　[项目查询示例](evidence/serve-project-call-pin-20261222/README.md)重开已认领的 Responses 任务时仍比较首轮轮询记录。回退到 `b017878c4` 前核对已有 `call-id`、原请求和工具认领记录。冲突任务保留现场。

**两轮项目查询**　用[本轮 Chat 示例](evidence/serve-chat-answer-proof-20261220/README.md)配合 rev794 和同版源码客户端。
[Chat 首轮的服务错误](evidence/serve-chat-lookup-errors-20261221/README.md)允许显式按原键只查，保留有效片段。退回 `d24fa3133` 可能在本地重复报错，需人工按原键对账。
[Responses 首轮](evidence/serve-project-first-turn-results-20261221/README.md)认领前核对所有输出。退回 `a3f42f95c` 时先排除其他工具结果和代理消息。
Responses [第二轮的流错误](evidence/serve-project-stream-lookup-20261221/README.md)按原目录重开。[终态后断开](evidence/serve-project-terminal-loss-20261221/README.md)仍保留已核对的回答约束。旧版在途操作先对照原始响应。
退回 `5472bae3e` 时另行核对嵌套诊断，保留原键及已确认的回答 ID。
可选[严格 JSON 回答](evidence/serve-chat-release-schema-20261220/README.md)。新建和恢复时都传 `structured=True`。
[Chat v5 目录](evidence/serve-chat-answer-ledger-20261222/README.md)在末轮回答落盘而最终凭据未落盘时，按原键查回并核对用量、服务档位和审核。可变标签允许更新。用完整源码恢复，回退到 `e59a8f0fe` 时新目录仍须保留新版。旧目录不补写当时未核对的字段。

Chat 和 Responses 的 v4 及更新目录均检查[事件文件是否被截短](evidence/serve-project-event-tail-20261220/README.md)。
[Responses v5](evidence/serve-project-restore-ledger-20261222/README.md)重开还核对完成时间、用量与诊断。
[新建 v6 任务](evidence/serve-project-structured-20261222/README.md)另核对归属和推理设置。旧目录按原版本接续。
回退到 `0b4e659c7` 时为 v6 任务和早期 Chat 回答历史保留新版完整源码。独立包不含操作目录实现。
Responses [首轮无可执行调用的终态](evidence/serve-project-call-decision-20261220/README.md)在本地保留。退回 `7059b137a` 时，保留两份记录并用新版示例核对。旧版只能报告未决。
回答断线后只查原操作。[新版示例](evidence/serve-chat-lookup-refusal-20261220/README.md)拒绝以含拒答的回答结案。已有 `chat-release-v3` 目录或新历史的任务沿用当前版本。回退前核对原始回答和工具执行记录。

**断线处理**　[SDK 兼容索引](evidence/serve-loss-read-index-20261222/sdk.csv)关联[9,150 条恢复明细](evidence/serve-loss-read-index-20261222/matrix.csv)，
其中 2,114 条使用 beta。保留含 [beta 删除实机记录](evidence/serve-beta-delete-retry-20261221/README.md)和[终态读取](evidence/serve-beta-recorded-terminals-20261222/README.md)的原 7,730 条。
新增[写入失联后的 1,420 次 GET](evidence/serve-loss-read-index-20261222/README.md)。退回 `f3b7ed9db` 时按原操作查单次发送指南与两张读写核对表。
[错误索引](SDK_METHOD_COMPATIBILITY.md#按-responses-操作查-sdk-错误)分开报告协议、断线、业务错误和终态。
回退到 `3caad80b9` 时单查[两组原始资料](evidence/serve-response-recovery-join-20261221/README.md)。
19 个方法共 114 组仅验证了单次发送。beta 删除另有六组验证拒绝自动重试，仍需单次发送。见[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)和[续读说明](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。

[单次发送指南](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)列出 120 个首次发送时检查回包的组合和源码入口。
[向量搜索](evidence/serve-vector-search-direct-20261221/README.md)的六个组合校验终页，回退到 `cee77eb21` 时手工核对，失联后只能查库的活动时间。
其中 [Upload 和 ChatKit](evidence/serve-unconfirmed-direct-20261221/README.md) 的 18 个组合在 rev794 失联后仍未决。
退回 `970362481` 后用单次发送副本并手工检查原回包，不记录会话原文。
保留全部 120 个组合各自的断线限制。[四类任务取消](evidence/serve-cancel-direct-20261221/README.md)
在完整源码交付。退回 `d074177e5` 后用单次写入副本发送，手工核实任务、父对象和状态。
[首次删除 Response](SDK_METHOD_COMPATIBILITY.md#首次删除已存的-response)还覆盖表外的普通路径。
退回 `fcb431433` 时手动检查原始删除回包，事后查询不能归因。

[语音合成、转录和翻译](evidence/serve-audio-results-20261221/README.md)交给下游前检查回包。回退到 `97bffdf58` 后须自行核对格式与结束事件，失败时不继续上传。
[多提示补全](evidence/serve-completions-result-20261221/README.md)按原始提示与 `n` 核对 JSON 和 SSE。回退到 `9f7e54360` 时须手工核对所有选择、结束帧和所需的用量，不自动重发。
[Decisions 复核登记记录](evidence/serve-decision-results-20261221/README.md)须分别核对问题、答案与项目事实。回退到 `8277a41e1` 后由调用方手工核对。拒答和断线均不能当作否定答案。
[批量向量和审核](evidence/serve-batch-results-wire-20261221/README.md)按原输入核对完整结果。回退到 `d501bff8a` 时须自行校验项数、位置和内容。两项均无原结果回执。
[计数和压缩的两项选择器](evidence/serve-compute-selectors-20261221/README.md)按原记录分别设置。Node 的 `compactWindow` 只发一次并核对原文。
[保留代理调用的窗口](evidence/serve-compact-agent-readers-20261221/README.md)用同版源码读取。Node 已发起请求可用独立包 `4f2bba3fb4e6`。退回 `78007155ae59` 时保留原始上下文和回包。rev794 仍需等待服务端随包更新。
[代理输出](evidence/serve-agent-output-owners-20261222/README.md)用独立包 `ebe6f191b535` 或同版源码检查署名和中断后已有结果。退回 `4f2bba3fb4e6` 时逐项核对原调用、结果及子代理回答，无法对账时保留未决状态。
[输入分页](evidence/serve-agent-page-arguments-20261222/README.md)在提交游标前核对代理调用参数和标识。使用同版源码，退回 `8c7711ac0` 时需要逐页手工检查。
回退到 `0e6c6f950` 时，多代理历史须用单次副本发通用 POST，显式携带多代理头，另核原文。断线后两种计算均无法查回原结果。
[输入项按页重取](SDK_METHOD_COMPATIBILITY.md#responses-输入项分页与重取)用原身份、选择器和最后确认的游标。退回 `e0293dd09` 时人工逐页核对。
[会话分页](SDK_METHOD_COMPATIBILITY.md#会话历史分页与重取)保留全部已处理 ID。退回 `2311af8d0` 时人工核对重现条目和已失效的游标。
[ChatKit 取消后查询](SDK_METHOD_COMPATIBILITY.md#核对-chatkit-会话状态)已完成[源码 L2](evidence/serve-chatkit-session-status-20261220/README.md)。rev794 双包和回退到 `4be9502ba` 后仍须保留未决操作。
[直连会话防缓存](evidence/serve-chatkit-session-cache-20261220/README.md)随查询入口合批发行。退回 `b341dd4e2` 时须在应用和代理中禁用缓存。
原有四个取消方法另有[取消后单次状态读取](SDK_METHOD_COMPATIBILITY.md#取消后读取一次当前状态)，
按[24 个组合](evidence/serve-cancellation-readback-20261220/checks.csv)复用原生资源、模拟确认丢失，不能由当前状态推断操作归属。
单次写入助手随源码交付，回退到 `7c1f4052f` 时需手动查状态并避开会在 401 后重发的工作负载身份模式。
另有[删除与搜索后查询](SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)的 12 个组合。
使用[本版助手](evidence/serve-history-selectors-20261221/helpers.json)限制 Node 分页发送并[核验 Batch 和状态回包](evidence/serve-batch-wire-20261220/README.md)。
[历史分页的八项选择](SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择)按本次请求核对，回退至 `adfc9570f` 后应用还需自行检查消息图片以外的字段。
[检索与解释器成员](evidence/serve-history-tool-members-20261221/README.md)在交付整页前核对。退回 `83258fbdd` 时按原合同逐项核实后再保存进度。
[动作、截图、工具声明及其他结构化成员](evidence/serve-history-structured-20261221/README.md)用同版完整源码读取。独立包 `78007155ae59` 同步共享搜索模式。回退到 `97ffd04adf30` 需另核对域名。回退源码至 `93b4c9053` 还需自行核对嵌套成员和搜索字段末尾的换行。
[截图来源](evidence/serve-history-screenshots-20261222/README.md)另按当次选择核对。回退源码至 `716e38b6c` 后，应用先核对文件 ID、地址和内联数据再提交游标。
[Responses 跨页去重](evidence/serve-response-input-progress-20261221/README.md)仅在传入有序已处理 ID 时生效。回退到 `78df3822e` 后，继续按原 `after` 取一页并在业务侧检查完整集合。
[历史分页中的媒体](SDK_METHOD_COMPATIBILITY.md#历史分页中的媒体)已按消息和工具结果分别核对。回退至 `0833ab30e` 时，保存游标前由应用核对来源及屏蔽。
[Files 分页](evidence/serve-files-page-identity-20261220/README.md)在首次 401 和不精确的创建时间处停止。源码 L1 已验。回退至 `e12e18ffa` 时 Node 使用普通密钥并复核原始时间。
[已知 ID 的文件下载](evidence/serve-file-content-20261221/README.md)完成源码 L1。用同一客户、可信原始长度和摘要核对，按需限制返回字节。退回 `0ac320af3` 时由应用完成相同检查。
[首次创建 Upload 与完成查回](evidence/serve-upload-session-client-20261221/README.md)已完成源码 L1。10 次下载核对按指定顺序组装。回退到 `4dcdc63f0` 时手工核实首次响应和文件创建时间。rev794 仍缺创建回执。
[按原键核对 Upload 和完成文件](evidence/serve-upload-receipt-client-20261220/README.md)已完成源码 L1。仅可在支持创建回执的入口使用。rev794 保持禁用。退回 `e7c30c481` 时需人工核对。
[上传字节数和文件有效期](evidence/serve-upload-integers-20261220/README.md)已完成源码 L2。rev794 或回退到 `254b07503` 时，先由调用方按 JSON 数字原文检查整数。下次综合发行须在主备两包核对同键修正、旧回执和重开。
[容器集合查询](evidence/serve-container-observation-20261220/README.md)已完成源码 L1。按已知 ID 查询不会续期，未找到不能证明删除。回退到 `c00210e99` 后手工翻页。
[容器闲置期限](evidence/serve-container-expiry-20261220/README.md)已完成源码 L2。使用 rev794 或退回 `0a0cde358` 时，创建前先查整分钟与存储上限。下次综合发行复查旧工作区的续期和租户隔离。
回退到 `0877e501d` 后另查原始响应，回退到 `62c07d0cb` 后不要用旧助手发送向量搜索。
[单次发送指南](evidence/serve-compute-selectors-20261221/guide.csv)保留 540 组离线和 20 组上传完成或取消的夹具观测，增加 12 组 beta 删除实机观测，另列 1,420 组写后查询。旧 Node 搜索的跳转错误不能证明只发一次。

**交接客户端**　用 `python3 -IB tools/ci/serve_handoff.py --check` 查看两版摘要和说明。按[取包与核验步骤](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)确认实物。
在途任务保留签发版本。按[旧包摘要](HISTORY_CLIENT_HANDOFF_2026-12-20.md)复核当时的限制。项目查询和单次写入助手另取同一提交的源码。
完整源码和独立包 `49b10851fe16` 可用[保留服务诊断的原始流](evidence/serve-chat-diagnostic-prefix-20261221/README.md)按原键或 ID 查回。退到 `82925fff9`、独立包 `914885299e1b` 或设备包时保留原始字节，旧版本可能需人工核对。
[Chat 断流后按原键查回](evidence/serve-chat-stream-prefixes-20261220/README.md)已核对 6 组流的恢复边界。两组有实机原键查询记录，另四组为离线重建。

| 使用场景 | 当前可取得的版本和限制 |
|---|---|
| 注册提示的工具调用 | [独立包](evidence/serve-prompt-tool-dispatch-20261221/README.md)按继承的选择、并行和次数限制核对输出。退到 `204d0e1eac77` 或随包版时由应用核实实际调用和初始列表 |
| 查回 Responses 时确认工具设置 | [新版独立包](evidence/serve-response-tool-defaults-20261221/README.md)核对默认工具选择、并行及调用上限，冲突时保留已确认位置。退到 `7c60c6bdb3f8` 或随包版时由应用核对后再轮询或调用 |
| 审批与函数结果同时续答 | [源码 L2 与六版回放](evidence/serve-mcp-mixed-resume-20261221/README.md)已核对真实并行调用、两种回填顺序及查回。rev794 上将两类请求分轮发起。退回 `8798a42fa951` 或随包版时应用逐项对账，勿重新执行 |
| 提交 MCP 审批决定 | [逐条核对](evidence/serve-mcp-review-submission-20261221/README.md)保留原始参数、明确拒绝和未选择项。退回 `fe9e334dc031` 或随包版时手工组装并排除已出现执行回执的提案 |
| 读取生成设置和用量 | [原文核对](evidence/serve-response-envelope-values-20261221/README.md)涵盖 JSON 与 SSE 的普通和 beta 恢复。退回 `a2a20fc08f50` 或随包版时先核对原始类型、数值范围和精度 |
| 工具回填丢失回执 | [查回前的本地核对](evidence/serve-tool-followup-recovery-20261221/README.md)按原调用核对父对象、程序归属和结果，保留原写顺序。退回 `cb5610aa5553` 或随包版时由应用人工核对 |
| 恢复带数值约束的工具及回答 | [独立包](evidence/serve-tool-wire-decimal-20261221/README.md)在官方 SDK 解码前检查普通和 beta 回包的数值变化。退回 `1dde966fa986` 或随包版时先核对原始声明与发现参数 |
| 组装 Responses 工具回填 | [结果助手](evidence/serve-tool-result-builder-20261221/README.md)按调用 ID、原声明和程序归属生成条目。同步需配齐，异步可补交。退回 `be5caf651fba` 或设备版时由应用手工核对组装 |
| 确认 Responses 工具或答案流的结束 | [流式读取器](evidence/serve-response-stream-end-20261221/README.md)在普通和 beta 按键查回及按 ID 续读时检查结束标记后的异常。退到 `19e0e43e0e41` 或设备随包版时额外核对原始流和 HTTP 结束。未确认前不派发工具 |
| 恢复带时间戳的 Chat 视频 | [视频帧检查](evidence/serve-chat-media-fields-20261220/README.md)核对原始秒数与帧类型。退回 `26bc9b6d47e6` 后由调用方核对。原生改动等下次综合发行 |
| 按 ID 追加后的原件核对 | [消息引用检查](evidence/serve-reference-message-lookup-20261220/README.md)支持按原选择器核对保留的公开消息。退到 `4215bc84acac` 或随包版时由应用复核 |
| 追加后查回旧版消息 | [历史消息核对](evidence/serve-message-append-history-20261220/README.md)按只查合同核对原消息。退到 `703b81f96ad5` 或使用设备随包版时应用复核消息形态与阶段 |
| 会话追加后查回含图片或文件的消息 | [媒体核对](evidence/serve-explicit-media-receipts-20261220/README.md)按原请求核对媒体来源。退到 `9dde3349d3d3` 或使用设备随包版时由应用额外核对来源和公开字段 |
| 恢复工具参数事件 | [独立包](evidence/serve-tool-lifecycle-20261220/README.md)核对直接调用和程序子调用的起始条件。退到 `fe4816b8915f` 时由应用复核。退到 `3ed47875dcc3` 或使用 rev794 随包版本时还需核对[显式名称](evidence/serve-tool-event-name-20261220/README.md)。 |
| 查回已有文件或网页检索结果 | 向[独立读取器](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)传入初始工具和原输入。按原位置核对声明，再按可见历史核对结果限制。退回到 `180773aa8869` 时由应用核对。[六版 SDK 对照](evidence/serve-search-declarations-20261220/README.md)仅覆盖回包，实际访问范围另查服务记录 |
| 两轮查询真实项目资料 | [Chat](evidence/serve-chat-project-async-20261220/README.md) 与 [Responses](evidence/serve-project-async-20261220/README.md)分别使用同一提交的完整源码和配套读取器。同步、异步 Python 与 Node 可在同一接口内接续，保持路径、入口、身份和回答格式。Node 需本地 Python 3。回退由同步 Python 接手 |
| 处理项目查询失败 | 按[错误分类](APPLICATION_SERVICE.md#发行记录查询的错误处理)先区分未决、拒答、内容不符和服务错误。[六版 SDK 记录](evidence/serve-project-error-codes-20261220/README.md)已核对。退回 `d91764dde` 时保留目录，按原回包对账，旧提示不能区分全部情况 |
| 压缩后回填工具结果 | Node 新请求用[同提交的源码助手](SERVE_ACCESS.md#按原选择器计数和压缩)。已有待处理请求用[窗口读取器](SERVE_ACCESS.md#node-读取压缩窗口)。Python 新请求用[同提交的四个文件](evidence/serve-python-compact-wire-20261220/README.md)。自定义工具还需 [#976 服务及匹配读取器](evidence/serve-compact-retained-20261220/README.md)。rev794 自带旧版，八文件独立包仅含其中的 `stream_client.py` |
| 独立读取器和旧任务 | [取包和验包](SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)。[Evals](evidence/serve-eval-wire-20261220/README.md)、[Batch](evidence/serve-sdk-batch-receipts-20261218/README.md)与 Chat、Responses 各有使用条件。旧任务升级和回退按[原始交接记录](HISTORY_DELIVERY_QUEUE_2026-12-20.md#已核验的源码与独立客户端)核对 |
| 已验源码，设备尚未更新 | [历史媒体与工具组合、工作区归约和 Batch](HISTORY_DELIVERY_QUEUE_2026-12-20.md#本轮协作与接续)以及[存储、资源与写入保护](HISTORY_DELIVERY_QUEUE_2026-12-20.md#本组交付与下一次发行)按对应依赖部署。不要把主线源码的验收当作 rev794 的保证 |

### 验收依赖与排期

**冻结候选时**　[核对基线到候选之间的验收记录](evidence/serve-release-receipt-discovery-20261217/README.md)。把 `base` 和 `candidate` 设成上次发行基线和本次候选的完整提交 ID。可在构建或排队期间独立执行。

~~~sh
python3 -IB tools/ci/release_evidence.py --since-commit "$base" \
  --source-commit "$candidate" --discover-receipts --impact
~~~

按 `impact.source_inputs` 优先检查缺少同级引用和只有文件级引用的路径。对整份回执未变的项目，仍要核对业务范围。区间外需要复用的旧证据可用 `--supplement` 指定。此检查不会执行历史脚本或修改部署条件。

`impact.ungrouped_l2_receipts` 列出区间内新增或修改、且未归入任何部署条件的 L2 回执。
对照源码变化与交付渠道逐件分流。独立客户端和上一轮发行记录可单列。涉及新包行为时补齐部署条件。

从 `9d895dd79` 到 #1460 的 `6b5664037`，新增 439 份回执，其中 82 份 L2。
25 份未归组的 L2 包括上轮三份发行回执与 22 份完整源码示例。缺同级引用的六条路径对应台账、文档和发行条件工具及测试、监督器测试。
监督器现场保留 #1314。新制包还须[冻结新增客户端](#冻结新制包的客户端清单)。正式候选仍要按实际提交重算。

[截至 #1309 的核对](evidence/serve-deployment-impact-20261222/README.md)追溯了 24 份未分组 L2 和四条缺同级引用的 L1 路径。新增两项双包条件，分别检查 beta 断线恢复和过程消息后的结构化最终回答。现用 rev794 时请取匹配的独立读取器，写入助手另取同版源码。不要用独立包或项目查询的结果代替随包验收。冻结新提交后仍须重新比较。
仅作为补充引用的回执仍会列出。删除的路径另见 `source_delta.receipts.removed`。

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

[多代理模板登记](evidence/serve-agent-deployment-20261223/README.md)在候选服务上已验，已补入随包复核。
交接版本 2 检查未安装的 L2 事项是否标明渠道。发行冻结时仍应按实际提交发现新增回执，检查没有进入台账的改动。

从[上次盘点](evidence/serve-deployment-impact-20261222/README.md)的 `503c05170` 到 #1353 的 `8c503a6fb`，
新增 19 份 L1 和 2 份 L2 回执。L2 中[流式包的写入助手](evidence/serve-stream-write-package-20261222/README.md)
已列为随包条件，[拒绝整批工具](evidence/serve-tool-rejected-batch-20261222/README.md)只随完整源码交付。
46 条输入路径中 14 条有同级且整份未变的回执，31 条仅有文件引用。
另有 `tools/serve_service/test_service.py` 的[监督器诊断断言](evidence/serve-orphan-boundaries-20261222/README.md)
只有 L1。保留该文件在发行工具中的 L2 标记，发行时核对其对应的运行时证据和 #1314 现场。
冻结候选变更后须重新比较，不能用这次统计代替双包资格。

新制只开流式、未开压缩的服务包可按[终态清单 v2](SERVE_ACCESS.md#核对随包的-responses-客户端)取得同版写入助手。
[首次和重封对照](evidence/serve-stream-write-package-20261222/README.md)已核对普通及 beta 恢复。旧包按原清单重封。
回退至 `92db0d138` 时保留新版核验工具。下一次签封仍须对照实际启用的能力，分别检查主备文件与恢复链。

用[交接命令](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)读取所选提交的部署条件。
以同一提交的 `deployment_counts` 和 `deployment_conditions` 为准。
[rev794 对账记录](evidence/serve-release-coverage-20261221/README.md)列出当时补回的六项、来源及随包复核范围。
登记双包观察到的限制涉及文件、上传会话和分片创建结果，不能据此启用重试。上传取消后查回也在这一组。
文件交接用[第二版检查](evidence/serve-file-cancel-handoff-20261223/README.md)。主、备、主分别预留 6、21、19 条业务请求。两个方向都须丢弃取消回包正文并在下一端只查，旧版 33 条记录仅供历史复核。

* [压缩与输入计数助手](evidence/serve-compute-package-20261221/README.md)在 rev794 上取[同版完整源码](SERVE_ACCESS.md#按原选择器计数和压缩)。未来主备引擎包须各自运行 `verify-clients` 并从随包目录检查两种语言，旧包重封装保留原文件集合。
* [同名自定义工具](evidence/serve-agent-custom-route-20261223/README.md)已通过候选服务的强制选择、允许列表、启动后续读和结果回填。rev794 上新工具避开重名。主备包复核时同时检查重名函数拒绝和托管分派。
* [多代理历史登记与展开](evidence/serve-prompt-agent-20261223/README.md)需要候选服务和新读取包。rev794 仍使用原件引用。合批时核对两个版本的普通与具名入口、计数、冻结记录及主备查回。回退前改选旧模板，保留新定义和签发包。
* [多代理历史压缩](evidence/serve-compaction-agents-20261221/README.md)依赖新引擎。rev794 保留原始上下文。发行时对主备包分别验证代理调用、用户插话、无选择器拒绝、接续及双向回退。补验[随机与显式 ID 对照](evidence/serve-compaction-input-ids-20261223/README.md)，保留真实拒答。
* 在 rev794 上为 [Files 小页](evidence/serve-file-list-memory-20261217/README.md)保留固定申请余量，遇到 [Responses 条目错误](evidence/serve-item-projection-20261218/README.md)时按原件复核字段。依赖[可选网关模板](evidence/serve-gateway-write-headers-20261218/README.md)的部署须单独核对写入请求头。
* 在 rev794 上，发起新请求前将[需审批的 MCP 与同步客户端工具](SDK_METHOD_COMPATIBILITY.md#审批与函数结果同轮回填)安排在不同轮次。已经提交的混合请求须保留原件、决定和执行记录，按原键或 ID 查回，不能拆开重发。
* [计算机动作](evidence/serve-native-computer-20261221/README.md)需新版服务，截图依赖媒体配置。[搜索与解释器](evidence/serve-public-search-callers-20261221/README.md)按类型选择并额外核对调用权限。

在 `deployment_counts.source_mapping` 中，`conditions` 是已有[来源映射](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/944)的条件数，
`issues` 和 `receipts` 分别统计来源 Issue 和不同回执。#931 和 #933 共用一份回执，验收时仍要分别检查。
`other_conditions` 对应没有 Issue 映射的条件，也须按适用部署逐项核对。

交接、来源清单和默认双包核对共用[同一映射](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。回退旧版工具时人工逐项对照原始回执。对现有部署只查依赖的场景，独立客户端和项目示例按各自渠道验收。

签封后、登记前，用[只读核对工具](../tools/ci/release_conditions.py)将当前队列与两包证据对齐。
给出上一版的发行回执和候选的 registration 目录。未给出新发行回执时，结果的 issued_revision 为空。
各组以完整的来源回执集合匹配，可共享个别依赖。重复覆盖、遗漏、摘要改变、主备角色或协议错配都会报错。
同目录的 distribution-plan.json 提供两包文件的预期摘要。组内客户端和管理文件的路径并集须对应 source-reuse.json 的两类清单。核对工具同时检查每个包的文件摘要和计划内的已变路径。此步可在签封后立即执行，优先发现漏装或沿用旧版的文件。
工具不更改队列。仍需逐项核对实际业务结果、登记和在机身份。

### 冻结新制包的客户端清单

新制包采用前序包的功能选择，按本次打包器的清单版本选取文件。
仅重封旧包时保留原清单。两者的读写依赖不同。
例如 rev794 主备原先各有 13 件，按 `3cd5cf86d` 新制时各需 18 件。
新增三件 `write_client` 和两件 Node `compact_client`，包括类型声明。
此前的[压缩](evidence/serve-compute-package-20261221/README.md)和[仅流式](evidence/serve-stream-write-package-20261222/README.md)分别有独立测试。

以下是只读对照。登记目录、两份旧包和 Git 对象须仍可访问。在仓库根目录执行。
正式冻结时把两个提交和 Live 记录换成已审核的输入，确认工作区的打包器与服务提交相同。

~~~sh
stage=docs/evidence/serve-combined-delivery-20261217
source_commit=$(git rev-parse '3cd5cf86d^{commit}')
client_commit="$source_commit"
python3 -IB tools/ci/release_preflight.py plan-distribution \
  --registration "$stage/issued.json" --packages "$stage/registration/packages.json" \
  --source-commit "$source_commit" --client-commit "$client_commit" --fresh-clients \
  --live-worker-record docs/evidence/serve-live-worker-memory-20261214/workers.json
~~~

* `--fresh-clients` 生成 v4。省略 `--client-commit` 时取服务提交。分别在 `client_selection` 中记录影响文件选择的开关，在 `previous_clients` 中记录角色原清单。签封后即使文件名相同，也须核对开关。新文件在 `changes` 中的旧摘要为 `null`，目标摘要在 `files`。如改变客户端功能选择，须另审该变化，不能直接沿用此计划。
* 冻结计划原文为 `registration/distribution-plan.json`。将审核的 SHA-256 同时用于两次 `verify-seal --plan-sha256` 及 `source-reuse.json` 的 `distribution_plan_sha256`。每份引擎的 `client_distribution_source_commit` 必须匹配客户端提交。来源的 `client_sources` 和分组证明的 `clients` 须覆盖两包新增或变动的并集。主备各自核对所选文件。仅主包启用压缩时，备包无须安装主包独有文件。正式回执继续绑定 `source-reuse.json`。
* 在此示例中两包各 208 条路径，22 条新增或变化，含 16 个客户端文件。计划只核对交付内容。实际签封、随包导入与业务、容量和迁移仍待 L3。回退至 `3cd5cf86d` 的工具只核对 v1 至 v3。保留新版工具验证 v4，勿删项或降级清单。

### 绑定文件交接业务记录

需要[新版 Files 交接](evidence/serve-file-cancel-handoff-20261223/README.md)时，来源核对结果包含 `file_handoff`。签封后可以先执行来源检查。没有独立指定业务摘要时状态为 `pending`，即使同目录已有文件也不采信。其他历史发行沿用原结果。

由当次发行驱动将核实的两份包清单、按主备主顺序保存的三份启动记录及对应能力响应原始字节传入下列函数。用隔离测试身份，保留原始记录。只提取文件交接所需字段，勿附加客户凭据和无关业务数据。

```python
from hashlib import sha256
from tools.ci.release_conditions import FILE_RECORD, encode_file_handoff

payload = encode_file_handoff(packages, executions, capability_wires)
with (registration / FILE_RECORD).open("xb") as out:
    out.write(payload)
qualification["file_handoff_sha256"] = sha256(payload).hexdigest()
```

* 登记前在来源核对命令追加 `--file-handoff-sha256` 和本次资格记录保存的摘要。核对工具读取 `registration/file-handoff.json` 的同一份字节，重放两次取消查回、分片关闭和另一租户的拒绝，核实三次实际能力与角色。通过后状态为 `verified`，请求数依次为 6、21、19。
* 登记后追加 `--issued` 和本次发行回执。显式提供的回执必须是 JSON 对象，`null` 会被拒绝。发行回执的 `qualification.file_handoff_sha256` 必须存在。命令行摘要不能代替回执绑定。记录缺失或不一致时保留现场和上次登记。
* 业务记录上限 8 MiB。此检查只验证所给记录的内容和归属。发行驱动仍须验证真实进程、同一测试存储、租约、完整请求计量及实际设备。回退旧工具时单独运行新版 `review_pair`，独立核对资格摘要及登记关联。

#### 复核旧版发行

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

rev794 的计划和操作脚本已只读核对。长稳由用户安排，实跑 0 小时。证据目录至少需要 12 GiB 可用空间。余量会变化，[登记时的记录](evidence/serve-combined-delivery-20261217/issued.json)不能代替启动前[实测](#长稳空间检查)。

### 按需还原旧实验

在登记工作区根目录执行以下命令。它按本机索引列出登记目录和开发目录下十处归档，
每段方括号内是恢复脚本所在目录，随后是该组的原始文件绝对路径。清单仅留本机。
保留各处原父目录、归档、开发工作区和被归档实验的工作区路径。核对报错时停止操作，保留现场。

```sh
(
  set -eu
  root=.q4t-work/disk-cleanup-20261221-closed-test-executables
  index="$root/restore-roots-20261223-09.txt"
  checks="$root/restore-checks-20261223-09.sha256"
  printf '%s  %s\n' 693ebc4d6e1443aae199b7af19337008050460c2c0b6761baa337ab4e9402726 "$checks" | sha256sum --check --status -
  sha256sum --check --strict --status "$checks"
  test "$(wc -l < "$index")" -eq 10
  python3 -IB - "$index" "$checks" <<'PY'
from pathlib import Path
import sys

roots, checks = (Path(arg).read_text().splitlines() for arg in sys.argv[1:])
known = {Path(row[66:]) for row in checks if row.endswith("/manifest.json")}
found = {p for root in roots for p in Path(root).glob("volume-*/manifest.json")}
if len(known) != 30 or found != known:
    raise SystemExit("归档卷已变化，请核对最新交接清单")
PY
  while IFS= read -r arc; do
    printf '\n[%s]\n' "$arc"
    python3 -IB "$arc/restore.py" list
  done < "$index"
)
```

截至 12 月 23 日逐件试还原的范围如下。各处的 `RESTORE.txt` 保留独立操作入口。
十处共 30 卷、744 件，含 439 个测试程序、287 个目标文件与 18 个静态库。
`restore-volumes-20261223-09.json` 记录各卷，`-08` 保留前 29 卷，`-07` 保留前 28 卷，`-06` 保留前 27 卷。12 月 22 日的原版、`-02`、`-03`、`-04` 和 `-05` 分别保留前 20、21、24、25 和 26 卷。
上面的命令先核对两个索引、十个恢复脚本、30 份归档及对应清单、十九份来源与还原记录，共 91 项。
新增的三份记录可查五个实机候选程序和六个探针的来源、主线合入记录与整卷还原结果。
其中包含保留首败的测试版本。还原后仅用于原实验，不能替换已登记的主备程序。
十处实际卷清单与固定记录完全一致才会列出原路径。若归档有变化，请重新核对最新手册。
列举和还原期间保持归档不变，还原前对目标卷执行下文的 `check`。

| 工作区 | 归档目录末段 | 卷 | 测试程序 | 目标文件 | 静态库 |
|---|---|---:|---:|---:|---:|
| 登记 | `disk-cleanup-20261221-closed-test-executables` | 17 | 330 | 0 | 0 |
| 开发 | `closed-build-1179` | 1 | 2 | 140 | 3 |
| 开发 | `closed-build-1211` | 1 | 9 | 147 | 3 |
| 开发 | `finished-serve-test-programs-20261222` | 5 | 55 | 0 | 0 |
| 开发 | `serve-closed-test-libs-20261222` | 1 | 0 | 0 | 4 |
| 开发 | `serve-closed-host-links-20261222` | 1 | 0 | 0 | 4 |
| 开发 | `serve-closed-host-programs-20261223` | 1 | 19 | 0 | 0 |
| 开发 | `serve-closed-link-libraries-20261223` | 1 | 0 | 0 | 4 |
| 开发 | `serve-closed-worktree-tests-20261223` | 1 | 13 | 0 | 0 |
| 开发 | `serve-closed-registered-tests-20261223` | 1 | 11 | 0 | 0 |

仅在需要重跑某个实验时操作。把以下两个占位值改成上面同一组的脚本目录和文件绝对路径，
沿用原账号、Python 3.12 与系统 zstd。`check` 会逐件临时还原目标所在的整卷，
核对 SHA-256、大小、权限、属主、属组和纳秒修改时间。最大单件约 58 MiB。

```sh
arc="/archive/directory/from/brackets"
file="/full/path/from/list"
python3 -IB "$arc/restore.py" check "$file"
```

核对通过且能留足长稳空间时，在原终端执行下一条命令。它仅写回所选缺失文件，
已存在的路径不会被覆盖。还原后重新执行[长稳空间检查](#长稳空间检查)。

```sh
python3 -IB "$arc/restore.py" restore "$file"
```

### 长稳空间检查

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

签封后、受管服务启动前，以 `verify-seal` 分别核验两份包的 schema。增量发行可在编译和设备验收前用 `plan-distribution` 从已登记双包及审定提交固定随包客户端、内外层模块。新制包须[按当前清单选择客户端](#冻结新制包的客户端清单)。对该组候选，将 `--distribution-plan`、`--plan-sha256` 和 `--role` 一并传给同一签封入口。需要本轮媒体保护的候选，在制订分发计划时加上 [`--live-worker-record`](evidence/serve-live-distribution-20261214/README.md)，再把对应计划和摘要交给签封检查。旧 schema 回执仍按原输入复核。 [当前双包命令及读回](evidence/serve-distribution-preflight-20261213/README.md) · [早期 schema 实测](evidence/serve-chat-uploads-release-20261212/registration/seal-preflight.json)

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
