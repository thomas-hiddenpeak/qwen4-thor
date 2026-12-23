> **rev796 登记前快照** · 以下为 2026-12-24 主线 `61d2b5269770bb278772a17fe65ff09f6f08c9dd` 的原文。
> 历史中的“当前”指当时状态。后续操作请用[当前状态](STATUS.md)和[交付队列](DELIVERY_QUEUE_2026-12-12.md)。

# 当前状态（2026-12-24）

## 当前实际默认

rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包支持[部分写入结果查回](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制)、程序工具调用方约束和新版挂起状态。文件、上传会话和分片创建结果的按键查回仍待发行。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。综合发行候选在验，设备切换时间未定。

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

先核对[当前有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)、[登记和限制](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制)与在途操作。
[交接命令](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)按提交读取。设备现状、未提交修改和客户实际使用的包另查。

* [签封主备服务验收](evidence/serve-signed-service-20261224/README.md)通过托管回退、SDK 断线、跨包业务和 37 项部署条件复核，逐次核对启动和退出的进程身份。保留浏览器默认采样耗尽输出预算等原始失败。[阶段检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51365498900)通过。下一步核对旧版保留和登记槽位，完成实际签发与交接。[历史实验按需恢复](log/2026-12-24.md)。
* [主备原生候选](evidence/serve-native-continuity-20261223/README.md)保留回退包专有的 Evals 实现。两个角色的常规、轻量配置都已通过 TLS 项目工具验收。[签封与六向任务续答](evidence/serve-registered-continuity-20261223/README.md)已验。[两包随附读取器和 beta 恢复](evidence/serve-paired-readers-20261223/README.md)分别通过。[首次阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51312399678) 的 8 项失败已在本机修复并复核。[上传、容器、视频页和 ChatKit 跨包重开](evidence/serve-paired-stores-20261223/README.md)已验。原双包在入口丢失多代理选择头。[修正的原生入口与可选 nginx](evidence/serve-prompt-selector-20261223/README.md)已定向验收。[第二轮 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51324083904)推进到 SDK 覆盖核对，发现手册漏计了 ChatKit 状态查询。已修正并在相关 PR 检查。[新入口的四份容量记录](evidence/serve-paired-ingress-20261223/README.md)已分别核验。[新签封双包](evidence/serve-paired-prompt-recovery-20261223/README.md)已双向核对提示、浏览器撤销、同名工具与文件接续。离线复核覆盖未完成轮次的计划和采样进程。[原候选阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51336011686)通过。设备仍用 rev794。
* [多代理压缩修复](evidence/serve-compaction-input-ids-20261223/README.md)已在源码主引擎轻量配置复现并修复随机存储 ID 改变摘要输入的问题。真实拒答仍返回 502。[普通函数和自定义工具](evidence/serve-compaction-tool-ids-20261223/README.md)也已完成源码修复，六组摘要输入对照与 19 次 HTTPS 通过。[新主备引擎与四组容量](evidence/serve-tool-delivery-20261223/README.md)已通过签封前核验。首轮内存不足拒绝启动，等待回收后按原门槛通过。[新签封包的六向任务续答](evidence/serve-tool-summary-continuity-20261223/README.md)已通过。[双包压缩与会话交接](evidence/serve-signed-summary-20261223/README.md)通过 248 次 HTTPS。两个方向各有五条存储与流式回读，重复替代任一条均被校验器拒绝。
* [已存 Chat 的单页读取](SDK_METHOD_COMPATIBILITY.md#读取已存-chat-的单页消息)已在仓库的 Python 同步和异步助手中固定本次历史和游标。rev794 仍需唯一完成 ID。
* [新制包的客户端清单](DELIVERY_QUEUE_2026-12-12.md#冻结新制包的客户端清单)已在 rev794 主备输入上核对。两边各需新增 5 件，核对时按角色检查能力选择及文件。两个候选各 18 件已签封并核对，应用短验已完成，待设备登记。
* [文件回执交接](evidence/serve-file-cancel-handoff-20261223/README.md)已用同一版原生测试程序完成三轮预演。两个方向均查回丢失确认的上传取消，另一租户只收到标准的未知结果错误。[发行核对](DELIVERY_QUEUE_2026-12-12.md#绑定文件交接业务记录)区分来源已核对和交接记录已验证。显式空回执将阻止核对通过。[签封主备包实测](evidence/serve-signed-service-20261224/README.md)及来源核对已完成，待正式登记。rev794 继续禁用文件创建查回。
* [多代理登记](evidence/serve-prompt-agent-20261223/README.md)已通过候选服务验收并纳入[主备包复核](evidence/serve-agent-deployment-20261223/README.md)，rev794 仍用原件引用。交接版本 2 检查 L2 事项的编号和交付渠道。独立客户端可核对[分段代理历史](evidence/serve-split-agent-20261223/README.md)、[分段搜索](evidence/serve-split-search-20261223/README.md)、[登记工具、操作声明与审批](SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史)及[工具名称与选择](evidence/serve-prompt-catalog-tools-20261223/README.md)。实时选择区分未知前缀与已核实的空目录。已核对布尔搜索、约束检查顺序、子树容量边界及[函数结果与严格参数](evidence/serve-prompt-function-schema-20261223/README.md)。
* 项目工具可按三种独立包的登记[核对应用目录与源码](SDK_METHOD_COMPATIBILITY.md#核对应用目录)。[注册提示](SDK_METHOD_COMPATIBILITY.md#核对模板绑定和消息原件)核对大小、变量和选项。[本次提交](SDK_METHOD_COMPATIBILITY.md#核对实际提交的消息)与[独立历史](SDK_METHOD_COMPATIBILITY.md#核对独立保留的历史消息)分开核对。无模板时也核对等待目标、压缩条目 ID、概率范围及历史容器。[多代理配置与原选择](SDK_METHOD_COMPATIBILITY.md#核对多代理配置和原查回选择)覆盖查回、取消、续读和工具续答。Python 也核对 SDK 额外字段中的回显。续答分开核对[封存前文与公开页](SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页)，允许后续推理使用独立密文。启用多代理时核对[托管操作重名与可见容量](SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名)。[同名自定义工具](evidence/serve-agent-custom-route-20261223/README.md)已在候选服务验证续读与回填，rev794 上新工具仍须避开重名。三个独立包中的 Python 和 Node 读取器在交付前[核对工具调用归属与异步标志](SDK_METHOD_COMPATIBILITY.md#核对工具调用归属)，中断后只收到终态也核对归属。普通请求和续答先核对[工具选择与有效目录](SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择)，允许合法托管回执满足 `required`。
* [程序回填与后续调用](SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件)按首次派发核对，含注册模板的原版本及同轮独立审批提案。[独立包回放](evidence/serve-followup-program-20261223/README.md)已核对。续答助手保留仍在等待的程序原件，单轮读取需由应用传入。 [查回前核对本地原件](evidence/serve-response-local-target-20261223/README.md)拦下 420 个原先会发出请求的组合。 按键查询也会在发送前检查显式 ID 的格式。 三个[独立包](SDK_METHOD_COMPATIBILITY.md#核对应用目录)分别通过相同对照。
* [工具续答断流恢复](SDK_METHOD_COMPATIBILITY.md#从检查点续读工具续答)在流结束后核实全部输入。从十文件包 `9591ab110a2c` 起支持。回退 `6577fea7b4db` 时按已知 ID 从头核对，多代理任务保留新版。
* [Chat 离线还原](SDK_METHOD_COMPATIBILITY.md#离线还原已保存的-chat-消息页)按同一份消息页计量并恢复内容。八文件包 `b4399e9c1b11`，回退 `3f1b92ffda03` 时先固定原页。
* [Chat 语音续聊](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)在保留历史 ID 和准备工具前检查完整转写。从八文件包 `3f1b92ffda03` 起可用，回退 `31189308e7bf` 时应用先核对原转写。
* [Chat 和 Responses 项目查询](APPLICATION_SERVICE.md#只核对项目查询凭据)恢复时省略能力信息或传空值可只查本地凭据。正常接续请传原能力信息。使用同版完整源码。[Responses](evidence/serve-project-scope-20261222/README.md)在接收回包、交付凭据和挂起通知时复核身份。
* [Python SDK 写入与恢复](SDK_METHOD_COMPATIBILITY.md#为一次写入或恢复保留原项目)保留原项目，覆盖 Responses 普通和 beta。从八文件包 `31189308e7bf` 起可用，回退 `c772d3528d2d` 时自行隔离配置。Evals 和完整示例另取同版源码。
* [Chat 整轮和消息页](SDK_METHOD_COMPATIBILITY.md#从同一项目读取-chat-历史)沿用原项目配置。从八文件包 `c772d3528d2d` 起可用，更早版本须自行隔离项目。Python SDK 同步与异步助手另取同版源码。rev794 仍须使用唯一完成 ID。
* [容器可见性与 Files 分页](SDK_METHOD_COMPATIBILITY.md#跨页读取容器与文件列表)沿用原项目和入口。共享 HTTP 默认头变化时 Python 停止，Files 可从最后处理成功的游标续读。
* [工具续答的项目核对](SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)已覆盖 Python、Node 的普通和 beta 请求。按原键或已知 ID 查回以及后续各页使用原项目配置。共享传输默认头变更时 Python 停止读取。
* [上传与 Batch 多步核对](SDK_METHOD_COMPATIBILITY.md#多步核对文件时固定客户端配置)的同版源码已核验。入口、项目和静态凭据在一次读取中固定，后设的环境默认值不会带入下载，Python 检出共享 HTTP 默认头变化时停止。rev794 仍无上传创建回执。
* [推理和压缩历史](SDK_METHOD_COMPATIBILITY.md#保留注册提示中的推理与压缩历史)在混有搜索与代码解释器历史时也会核对工具约束。退回 `17aa71981337` 或 `0e3ad72b8f81` 时，混合历史任务保留新版。
* [Chat 工具文本段](SDK_METHOD_COMPATIBILITY.md#chat-工具结果的原生文本简写)从八文件包 `02a4152a79d1` 起可显式保留省略类型的写法。更早的 `4397d63ba34b` 上新建分段要写明类型。[六版 SDK 对照](evidence/serve-chat-result-parts-20261222/README.md)复用语音与拒答历史，Node 仅读取一次索引，输入合同已绑定，设备未变。
* [工具续答独立包](SDK_METHOD_COMPATIBILITY.md#工具续答独立包)含 Python、Node 与类型声明，使用 `--tool-followup` 构建和校验。与默认八文件包分目录使用。浅克隆复建还需核对执行位。
* [按原键核实工具续答](evidence/serve-tool-key-inputs-20261222/README.md)可用工具续答包或同版源码。排队通知和截断流的诊断均防止误用父 ID。独立包 `4397d63ba34b` 支持查回时读取隐式程序子调用，退回 `2bba9d471dc3` 时保留新版处理这类请求。
* [逐批保存同步结果](evidence/serve-partial-sync-inputs-20261222/README.md)只在直接追加时显式开启，续答前须收齐同步结果。
* 工具续答包或同版源码按 ID 核对[会话各批回执](evidence/serve-split-tool-inputs-20261222/README.md)或[固定父分支](evidence/serve-fixed-parent-inputs-20261222/README.md)和实际输入页。支持[隐式目标](evidence/serve-implicit-tool-targets-20261222/README.md)与[同轮 MCP 审批](evidence/serve-confirmed-mcp-inputs-20261222/README.md)，预热完成不能证明审批已执行。
* [Chat 工具拒绝记录](evidence/serve-tool-rejected-batch-20261222/README.md)随 Python 源码提供。拒绝写稳后可重建整批反馈，已启动的调用仍须对账。
* [Chat 工具选择](evidence/serve-chat-tool-controls-20261222/README.md)用独立包 `b4f04eb5d4a2`。查回前核对本轮声明与选择，回退 `b64ef9ff578e` 时[由应用复核](SDK_METHOD_COMPATIBILITY.md#核对-chat-工具选择)。
* [监督器回收测试](evidence/serve-orphan-outcome-20261222/README.md)已增加[停止与回收时间线](evidence/serve-orphan-boundaries-20261222/README.md)。启动和清理超时都能产生原返回码，身份读取失败时的清理也已核对，首次远端原因仍未确认，继续跟踪 [#1314](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314)。
* [仅流式包的写入助手](evidence/serve-stream-write-package-20261222/README.md)已在主机隔离包核验，纳入[双包恢复条件](evidence/serve-deployment-impact-20261222/README.md)。分发时[只取已核验的文件](SERVE_ACCESS.md#核对随包的-responses-客户端)。rev794 继续使用匹配的独立读取器与同源助手。
* [Chat 项目查询 v5](evidence/serve-chat-answer-ledger-20261222/README.md)查回末轮回答时核对账目、审核与服务档位。回退时为 Chat v5 和 Responses v6 保留[能读取原目录的完整源码](APPLICATION_SERVICE.md#客户端与恢复边界)。[对数概率](SDK_METHOD_COMPATIBILITY.md#核对-chat-对数概率)沿用独立包 `b64ef9ff578e`。
* [SDK 结构化项目查询](SDK_METHOD_COMPATIBILITY.md#读取结构化项目查询)用独立包 `d9892c68e1e0`，按最终正文与原程序回执核账，拒绝额外回执。
* [后台取消与工具结果](evidence/serve-cancel-tools-20261222/README.md)用独立包 `d9892c68e1e0`。取消时核对已保存的来源和日志，查回时按 GET 选择项核对。
* [注册提示与概率](evidence/serve-prompt-scores-20261222/README.md)用独立包 `6ff85750d140`。留存原提示版本与检查点。
* [按实际设置读回回答和工具](evidence/serve-effective-settings-20261222/README.md)用独立包 `eff6b356b6c1`。旧队列须另附可信快照。
* [工具交付与原请求](evidence/serve-instructions-tools-20261222/README.md)从独立包 `9603a2217f10` 起核对纯指令请求、普通输入及历史目录。
* [Python 原始查回对象](evidence/serve-python-raw-lookup-20261222/README.md)从独立包 `7f52e9106229` 起支持在解析前核对原件。
* [前台流查回](evidence/serve-foreground-recovery-20261222/README.md)用独立包 `3132ed5e1a18` 和完整流式创建体。
* [词元概率与原始字节](evidence/serve-raw-probabilities-20261222/README.md)用独立包 `a62a40f406e2` 的专用查回和续读助手。旧追加记录按键核对原件可查，跳过误拒旧引用的 `28d395280d1a`。
* [引用与事件位置](evidence/serve-raw-positions-20261222/README.md)从独立包 `28d395280d1a` 开始按原始位置续读，兼容旧版 Python 的引用字典。
* [同一次查回核对回答和命中](evidence/serve-search-raw-answer-20261222/README.md)用独立包 `b6a50ff6daa2`。Node 回调直接返回 SDK 请求。
* [高精度筛选与续读](evidence/serve-search-history-exact-20261222/README.md)用独立包 `0cdbc97ad24b` 和同版源码分页助手。Python 保留原小数，Node 分页可选 `exactFileSearch`。
* [动态函数调用与回填](evidence/serve-history-declarations-20261222/README.md)从独立包 `e4a1adb3accc` 和同版源码分页助手开始保留含小数约束的必填规则。
* [会话历史和流式续读](evidence/serve-sdk-history-numbers-20261222/README.md)从独立包 `3f03cabcbb46` 开始保留原小数、审批和已确认游标。
* [MCP 审批查回](evidence/serve-mcp-prior-20261222/README.md)从独立包 `404867838b40` 开始核对已有执行记录。冲突时保留游标和原回执。
* [项目查询](evidence/serve-project-structured-20261222/README.md)用完整源码。Responses 新建 v6 目录，断线后查回还核对原回答的归属与设置。Chat 可接续两代历史。回退时保留新版读端。
* [独立包 `c1bc5a646b7c` 与 Evals `c4fb4dadf32d`](evidence/serve-sdk-query-20261222/README.md)已核对请求构造期间的查询条件。单次写入、Files 及项目查询取同版源码。Files 翻页和 Evals 查回已核对。
* 用独立包 `c05b89daa358` 或同版源码核对中断前的[托管函数配对](evidence/serve-managed-interruptions-20261222/README.md)和[工具结果与审批](evidence/serve-interrupted-receipts-20261222/README.md)。[会话追加](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)和 [Responses 截图](evidence/serve-terminal-screenshots-20261222/README.md)也可用此包。[截图历史](evidence/serve-history-screenshots-20261222/README.md)用完整源码读取，默认视图无法排除旧库中的双来源。
* 完整源码的项目查询在接管和离线重开前核对[首轮认领](evidence/serve-project-call-pin-20261222/README.md)和[回答 ID](evidence/serve-project-answer-pin-20261222/README.md)，冲突时保留待提交的回答历史。[手动交接](evidence/serve-project-followup-20261222/README.md)须保留新结果的 `result-proof`。Chat 新认领从首帧核对创建时间，用量终帧核对全部已记附加字段。旧认领无法追溯缺失字段。
* [Responses 完整重放](SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序)用独立包 `a63a965ba27d` 或同版源码，在 GET 前核对保存终态的任务标签、后台与存储标志。继续核对用量、时间、设置、诊断和工具扩展字段。冲突时保留原进度。[代理输出](SDK_METHOD_COMPATIBILITY.md#代理调用和子代理回答)即使中断也核对已有结果与子回答。
* [代理历史压缩](evidence/serve-compaction-agents-20261221/README.md)覆盖独立窗口与自动续答。用户插话和等待结果前的子代理消息可用[同版源码和 Node 独立读取器](SDK_METHOD_COMPATIBILITY.md#代理历史压缩)核对。rev794 保留原始上下文。[输入分页](evidence/serve-agent-page-arguments-20261222/README.md)在保存进度前核对代理参数和标识。
* [随包差异](DELIVERY_QUEUE_2026-12-12.md#随包差异的核对)补入 Files 小页、条目错误、可选网关、混合审批、计算机动作及搜索与解释器六项。发行准备按提交核对映射及未归组 L2。rev794 的 MCP 分轮仅用于新请求。已提交的混合请求按原键或 ID 查回，不能拆开重发。
* [计数和压缩](SERVE_ACCESS.md#按原选择器计数和压缩)支持分开选择 beta 查询和多代理头。Node 新请求用 `compactWindow`。rev794 使用同版完整源码。新打包逻辑已验证[压缩客户端清单](evidence/serve-compute-package-20261221/README.md)，登记双包尚未换版。
* [SDK 错误查询](SDK_METHOD_COMPATIBILITY.md#按-responses-操作查-sdk-错误)已按完整路径区分留存的失败、截断与 HTTP 404。普通与 beta 均可按 ID、续流及重放核对。取消、删除及搜索的确认丢失后，可按[原操作与 GET 路径](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)分别核对。
* 使用 rev794 时，对写操作同时关闭自动重试和 HTTP 跳转。源码已实测[Responses beta 删除](evidence/serve-beta-delete-retry-20261221/README.md)拒绝标记重试。409 不能证明首次删除成功。[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)说明丢失响应后如何处理。
* [Chat](SDK_METHOD_COMPATIBILITY.md#chat-提交前的工具参数检查)和 [Responses](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)可按实际工具目录校验请求。[独立客户端](SDK_METHOD_COMPATIBILITY.md#responses-向业务交付工具参数)按可见事件顺序和注册提示限制核对同批函数参数。已错过托管完成事件时，可[按原 ID 复核完整流](SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序)。[初始目录和旧会话](evidence/serve-inherited-tool-projection-20261221/README.md)分别核对。有完整可信前缀时，未启用的工具在认领前拒绝。[检查点更新](evidence/serve-prompt-checkpoint-20261221/README.md)跨进程核对注册提示的工具约束，拒绝损坏的格式回显。[新读端](SDK_METHOD_COMPATIBILITY.md#恢复前核对响应归属)还核对响应归属，覆盖无序号的精简通知。回退至 `f1ea1a6752fd` 后，已有 `q4t_rc3` 的任务保留签发包。
* [单次写入源码](SDK_METHOD_COMPATIBILITY.md#单次写入)在普通和 beta 取消或删除前核对 ID。旧助手配合 Python 2.8.1 时，先排除 ID 内混入的查询，避免删除其他目标。[独立读取器](SDK_METHOD_COMPATIBILITY.md#responses-流内错误与失败终态)检查嵌套诊断，协议异常和迟到的流错误均不采用未确认的首帧 ID。
* [项目查询示例](APPLICATION_SERVICE.md#发行记录查询的错误处理)在首轮认领前排除夹带的无关工具结果或代理消息，回答流失败后按已确认 ID 或原键只查。旧式嵌套错误统一归为 `lookup_remote`。[Chat 首轮拒答或无可执行调用](evidence/serve-chat-first-decision-20261222/README.md)经确认后可离线重开。使用完整源码。[SDK 错误和恢复索引](SDK_METHOD_COMPATIBILITY.md#按-responses-操作查-sdk-错误)已关联流内错误和重开结果，命令行查当前表，原工具回放表可独立复核。
* [分页源码助手](SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择)核对八项选择和工具媒体。[公开历史合同](evidence/serve-history-function-contract-20261221/README.md)保留函数结果的合法空值。直接追加到会话时，引用也要符合追加条件。[独立包 `2a390cd367f5`](SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)组装追加时须传原会话 ID。[单项查回](SDK_METHOD_COMPATIBILITY.md#按-id-查回会话单项)核对原 ID、Shell 调用和 MCP 审批标识。[整页校验](SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查)按入口核对每条顶层字段。[分段读取](SDK_METHOD_COMPATIBILITY.md#续答前核对历史分段)核对可见概率及其数值范围、Unicode 引用与工具结果。
* [独立包 `ec14a54ee34e`](SDK_METHOD_COMPATIBILITY.md#工具结果的历史归属)在交出工具、结构化回答或组装续答前按可见历史核对结果归属、正文和状态，含精简结果和已知异类调用。回退至 `2a390cd367f5` 需自行核对。
* [独立包 `aa9cc9240fbd`](SDK_METHOD_COMPATIBILITY.md#核对附加的审批决定)核对成功终态中附加的 MCP 决定、理由与执行回执。跨轮复用同一决定时分别核对条目。回退至 `ec14a54ee34e` 时按保留原件核对。
* [独立包 `65c3a4d0e121`](SDK_METHOD_COMPATIBILITY.md#客户端动作的结果)比对补丁、本地 Shell、计算机操作的结果和原调用。回退至 `aa9cc9240fbd` 时由应用核对。
* [计算机工具源码](evidence/serve-native-computer-20261221/README.md)与[独立包 `914885299e1b`](SDK_METHOD_COMPATIBILITY.md#核对计算机动作)已验证动作、截图、断点恢复、原件冲突及压缩重开。[源码预检](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)覆盖计算机、Shell、补丁、搜索及[程序工具和混合列表](evidence/serve-program-tool-choice-20261221/README.md)。[原生选择](evidence/serve-public-search-callers-20261221/README.md)已核对搜索别名、解释器调用方、提前检查的错误下标和内存空值。rev794 未换包。[MCP 预检](evidence/serve-mcp-choice-20261221/README.md)已核对精确数值、选择及目录刷新条件。历史 `mcpl_` 的原策略由服务确认。[地址和参数检查](evidence/serve-mcp-targets-20261221/README.md)已覆盖 URL、说明、审批名单与可确定的目录参数。
* 普通和 beta 的 [Responses 输入计数](SERVE_ACCESS.md#核对-responses-初始输入计数)可用源码助手核对原文。模型准备另计用量。Node 压缩和续答分别使用一次性副本。两种操作丢失回包后都无法查回原结果。
* 恢复 Responses 时，[独立包](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)核对同名工具、历史引用和 MCP 审批。仅允许程序调用时同时计入程序预算。
* 四类任务支持[首次取消](SDK_METHOD_COMPATIBILITY.md#首次取消后台任务)，普通与 beta 路径支持[首次删除 Response](SDK_METHOD_COMPATIBILITY.md#首次删除已存的-response)。
* [Responses 的两项选择](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)分别设置。避免默认 `OpenAI-Beta`。使用[同版客户端和写入助手](evidence/serve-sdk-operation-headers-20261221/README.md)，逐次指定操作键并让 SDK 记录次数。异步请求已隔离共享 Fetch 选项，项目查询会核对副本。[文件和分片源码助手](evidence/serve-multipart-receipt-helpers-20261221/README.md)已在原生 TLS 夹具核对原键查回。Node 发送前拒绝含目录的文件名。rev794 缺这两项回执。[上传会话](evidence/serve-upload-session-client-20261221/README.md)已验证创建和完成两次失联后按序取回内容。[SDK 文件下载](evidence/serve-file-content-20261221/README.md)支持流式核验或在指定预算内取得完整内容。Node 等待流结束的期限由 `signal` 控制。下一步按交付队列核对长稳证据盘及部署前剩余条件。
* 源码可核对[上传完成、取消和 ChatKit 撤销](SDK_METHOD_COMPATIBILITY.md#首次完成或取消上传)。有创建回执的新版服务还可[核验原会话、已知文件 ID 和内容](SDK_METHOD_COMPATIBILITY.md#核验丢失完成响应的上传文件)。rev794 丢失这三类回包后仍须保留未决状态。
* [向量搜索](SDK_METHOD_COMPATIBILITY.md#首次搜索向量库)按原请求检查终页与可见结果预算。单次发送表已覆盖 20 个方法与六版 SDK。
* Batch [元数据合同](SERVE_ACCESS.md#batch-提交查询与丢失响应恢复)已对齐空键。同版完整源码可[一次取回全部文件和行索引](SERVE_ACCESS.md#一次取回-batch-文件和行索引)，显式选择首次信任来源或按已有摘要重读。也可[按 ID 单次查询](SERVE_ACCESS.md#已知-batch-id-时读取任务和文件信息)、[核对两类结果](SERVE_ACCESS.md#按原输入核对-batch-结果文件)并[绑定 Chat 和 Responses 的输入与生成行](SERVE_ACCESS.md#核对-batch-的-chat-和-responses-生成行)。
* [批量向量和审核](SERVE_ACCESS.md#批量向量和审核结果)可用源码助手核对项数、向量索引、用量及审核结论。浮点向量保留负零。无逐条审核 ID 时不能独立证明顺序。
* [Decisions](SERVE_ACCESS.md#用-decisions-复核项目登记记录)的源码助手按问题顺序核对答案。并列取首个最高项，拒答单列，选择仍须与原记录比对。
* [多条提示补全](SERVE_ACCESS.md#核对多条提示的补全结果)可用源码助手核对 JSON 和流式结果、显式请求 ID、文字回显和用量边界。丢失回包后无原结果查回。
* [语音合成、转录和翻译](SERVE_ACCESS.md#核对合成音频与转录结果)可在继续上传前核对回包。普通转录的分段须还原正文，双人时间允许重叠。无原结果查回，试听和模型质量限制保留。
* [ChatKit 状态查询](SDK_METHOD_COMPATIBILITY.md#核对-chatkit-会话状态)和[会话防缓存](evidence/serve-chatkit-session-cache-20261220/README.md)已验源码。可选 nginx 前置需重新生成配置以免重复响应头。rev794 双包没有查询入口，取消回执丢失时保留未决操作。
* [容器有效期](SDK_METHOD_COMPATIBILITY.md#容器与文件生命周期)按闲置整分钟计算。源码会提示当前上限，rev794 先由调用方校验。轮询详情会续期。用[源码助手](evidence/serve-container-observation-20261220/README.md)按列表核对 ID，未找到时保留未决操作。
* [Files 分页](APPLICATION_SERVICE.md#文件列表自动缩页)遇到 401 或错误排序时间时停止。确认身份与最后处理的游标后再读取。源码助手与服务包分开交付。
* [工具历史](SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择)用完整源码核对动作、截图、待确认项、调用方、工具声明和代理身份等成员。坏页保留上次进度。[独立包 `78007155ae59`](evidence/serve-history-structured-20261221/README.md)同步搜索位置和域名规则。分页助手另取源码。
* [Upload 查回助手](SDK_METHOD_COMPATIBILITY.md#按创建键核对上传)仅限支持回执的入口和引擎。[创建时的精确整数校验](evidence/serve-upload-integers-20261220/README.md)已验源码。rev794 提交前由调用方校验，保留原件和未决状态，禁用该查询。
* [Responses 输入项](SDK_METHOD_COMPATIBILITY.md#responses-输入项分页与重取)与[会话分页](SDK_METHOD_COMPATIBILITY.md#会话历史分页与重取)均可用同版源码和有序已处理 ID 拦截跨页重复。输入页若同时给出游标，助手在发送前核对末项。仅传 `after` 仍只核对最后一个游标。应用在整页成功后保存进度，断线时用原条件显式重取。
* [Chat 发行号查询](evidence/serve-chat-project-async-20261220/README.md)和 [Responses 查询](evidence/serve-project-async-20261220/README.md)可由同步、异步 Python 和 Node 接手。[Chat 首轮流错误](evidence/serve-chat-lookup-errors-20261221/README.md)后可按原键只查。已认领时，查回答案和离线重开均核对[工具流与回填](evidence/serve-chat-claim-20261222/README.md)。[Responses 终态后断线](evidence/serve-project-terminal-loss-20261221/README.md)保留已核对的状态和输出。缺失输出或条目损坏时不写入历史。按[错误分类](APPLICATION_SERVICE.md#发行记录查询的错误处理)处置，保留原目录、版本、密钥和输出格式。使用同一提交的完整源码。
* Chat 和 Responses 从 v4 起均检查[事件末帧](evidence/serve-project-event-tail-20261220/README.md)。[新建 Responses 发行号查询](evidence/serve-project-restore-ledger-20261222/README.md)重开时还核对首份终态的完成时间、用量和诊断。[Responses 首轮已拒答或无调用终止](evidence/serve-project-call-decision-20261220/README.md)后不再派发。回包残缺时核实原操作并查回。
* [独立客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)的当前和回退版本由交接命令列出。主备包仍含登记时的读取器。在途任务按[历史摘要](HISTORY_CLIENT_HANDOFF_2026-12-20.md)核对版本和限制。
* [Chat 原样文本](AGENT_TOOL_CLIENT_2026-11-02.md#让-chat-原样返回文本)可用独立客户端创建和查回。正文标签不可执行。旧版仅用已解析的消息请求新建任务。
* [已存 Chat 流内错误](evidence/serve-chat-diagnostic-prefix-20261221/README.md)后，完整源码、[独立包 `97ffd04adf30`](evidence/serve-batch-generation-20261221/README.md)和回退包 `49b10851fe16` 可携带原始字节按原键或 ID 核对已有选择和用量。设备包仍用原解析规则。
* [已存 Chat 整轮恢复](AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)先核对原始工具、推理和媒体字段。原输入丢失时须提供创建时已保存的历史标识。rev794 缺少标识，继续使用唯一完成 ID。[整轮与末轮交接回放](evidence/serve-chat-turn-handoff-20261221/README.md)覆盖历史冲突、拒答与执行记录损坏。
* [单次发送指南](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)按版本区分首次发送助手和断线核对办法。已经发送时不要再调用发送助手。
* 服务源码已通过[函数调用和 MCP 审批并行返回的实机短验](evidence/serve-mcp-mixed-resume-20261221/README.md)。独立客户端可[组装决定](SDK_METHOD_COMPATIBILITY.md#提交-mcp-审批决定)并[核对实际回填](SDK_METHOD_COMPATIBILITY.md#审批与函数结果同轮回填)。指定父响应时须带齐直接同步结果，保留原写入顺序和最后确认的游标。rev794 上请将同步工具和需审批的 MCP 分轮发起。
* 独立客户端可[组装工具结果](SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)和[核对实际回填](SDK_METHOD_COMPATIBILITY.md#工具回填丢失回执)。恢复时检查[原始声明与发现参数](evidence/serve-tool-wire-decimal-20261221/README.md)以及[用量和生成设置](SDK_METHOD_COMPATIBILITY.md#恢复时核对用量和设置)，包括精简的进度帧和单列的审核计数。rev794 随包版仍由应用核对原文和组装。
* [Responses 结构化提取](SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息)会保留主助手的过程拒答，不拿后续 JSON 确认项目版本。子助手拒答单独处理。
* [流式读取器](evidence/serve-response-stream-end-20261221/README.md)在 Responses 普通和 beta 恢复流读完后确认终态。Node 遇到取消不会提交游标终态。原操作有异常时按原 ID 核对，不重新执行工具。
* [视频帧检查](evidence/serve-chat-media-fields-20261220/README.md)核对 Chat 视频时间戳和帧来源。rev794 在提交前由应用核对原始数值。下次综合发行验证旧消息可读和越界拒绝。
* [消息引用检查](evidence/serve-reference-message-lookup-20261220/README.md)可按原件核对会话中的消息引用，退回 `4215bc84acac` 时由应用复核。[旧回执](evidence/serve-message-append-history-20261220/README.md)按原键查回，保留原阶段、引用位置与 token 概率。
* [媒体核对](evidence/serve-explicit-media-receipts-20261220/README.md)覆盖查回会话追加时的原始媒体来源。回退到 `9dde3349d3d3` 时由应用复核。[工具流读取器](evidence/serve-tool-lifecycle-20261220/README.md)分别检查直接调用和程序子调用的参数与状态。流内截断仍要核对工具结束事件。rev794 随包版本还需检查[显式工具名称](evidence/serve-tool-event-name-20261220/README.md)。
* Responses [文件与网页检索](evidence/serve-search-declarations-20261220/README.md)在交接结果前核对声明和历史更新。回退时由应用核对。实际资料来源仍需服务端确认。
* [随包核对](DELIVERY_QUEUE_2026-12-12.md#随包差异的核对)按条件逐项判断。交接命令分别统计部署条件、关联 Issue 与来源回执。语音历史引用和自定义工具压缩等源码修复仍待发包。
* [查询回归](ENGINEERING_GOVERNANCE.md#项目资料查询的回归选择)已接入普通 PR。固定 SDK 的阶段命令已本机试跑，完整工作流留到综合发行。
* [#865 整服务物理内存硬上限](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/865)等待能覆盖导入、服务器和驱动的强制机制及实机证据。R07 与 35B-A3B 暂缓。[长稳入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)已核对，实跑 0 小时。用户启动前复核 12 GiB 余量。[旧实验还原](DELIVERY_QUEUE_2026-12-12.md#按需还原旧实验)可从登记目录核对十处归档，校验 91 项，共 30 卷、744 件。
* [外部资源和维护窗口](DELIVERY_QUEUE_2026-12-12.md#外部条件和保留事项)按场景单独处理。其余工作继续按总台账和风险级别推进。

## 查找交付差异与历史

[项目资料查询与回归选择](HISTORY_STATUS_2026-12-20_PROJECT.md) · [上一轮接续记录](HISTORY_STATUS_2026-12-20.md) · [交付和验收快照](HISTORY_DELIVERY_QUEUE_2026-12-20.md) · [更早状态](HISTORY_STATUS_2026-12-19.md) · [日志](log/README.md)
