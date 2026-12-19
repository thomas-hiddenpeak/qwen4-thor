> **历史快照** · 以下为主线 `b20c37d4a759b04429e17a41e216b1f6e921fa15` 的原文。日期、版本和操作条件以当时的记录为准。
> 接续请读[当前状态](STATUS.md)与[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)，长稳请使用[当前设备入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。

# 当前状态（2026-12-20）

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

先[核对交接](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)，再按[本轮任务](DELIVERY_QUEUE_2026-12-12.md#本轮协作与接续)和
[贡献指南](../CONTRIBUTING.md)执行。工作区、执行器状态和正在运行的进程另查现场。
[SDK 的 beta 恢复](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)已完成 Python 同步 L2，
[20 个方法的断线处理](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)可离线核对。重搜向量库可能延长保留期。
[整服务内存上限](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)缺少可强制执行的资源组接口，平台变化后复核。回执损坏时结果未知。
[上传取消后按创建键查询](evidence/serve-upload-cancel-lookup-20261219/README.md)已验六版客户端与新版原生存储，rev794 不适用。
[Chat 多轮空值](SDK_METHOD_COMPATIBILITY.md#chat-多轮历史的空值与工具结果)和[流式工具名称](SDK_METHOD_COMPATIBILITY.md#chat-流式工具的名称绑定)已核对六版 SDK。
独立包 `259d2e7fea06` 区分[结构化回答与过程消息](SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息)，
支持[会话追加查回时核对原调用、结果和审批](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)，
沿用[整轮中断后的 MCP 审批和托管工具记录核对](SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)，
保留失败诊断与已见消息、中断工具回执、Chat 工具名称和进度断点校验。
[项目工具中断对账](SDK_METHOD_COMPATIBILITY.md#项目工具中断后逐项对账)从源码使用，正常退出仍须核对报告状态。
[两轮项目查询](evidence/serve-structured-phase-20261219/README.md)用同版源码，保留整个操作目录。新版会核对阶段及历史截断，旧凭据不能补证。
[差异检查](ENGINEERING_GOVERNANCE.md#项目资料查询的回归选择)覆盖读取器、业务样本和共享测试夹具。
[Responses 历史](APPLICATION_SERVICE.md#responses-的历史消息与引用)支持发送前按片段核对引用、按批次核对条目 ID。多代理文本另需指定请求头。
[并行函数结果续聊](APPLICATION_SERVICE.md#已存函数结果的续聊)可用原记录核对省略的调用目标和原调用字段。
[历史消息阶段](evidence/serve-history-phases-20261219/README.md)在原生源码校验，旧会话创建或追加可按原键查回。rev794 的合法文本仍优先按原 ID 续聊。
[带图历史](APPLICATION_SERVICE.md#在新一轮继续使用图片)已在新版源码核对四种角色、六版 SDK、删图冲突和真实续聊。图片头及尺寸错误另经主机复核。rev794 未含此变更。
[普通解码复用模型工作区](evidence/serve-scheduler-argmax-20261220/README.md)已在源码短验，退出时 CUDA 账本归零。rev794 未换包。
[文件续聊](APPLICATION_SERVICE.md#删除上传源后继续使用文件)已实测 TXT 和 PNG 快照。无快照的旧条目和 PDF 解析经主机核对。
[视频历史](APPLICATION_SERVICE.md#使用视频历史)已验证四种角色、工具续答的原片段位置和坏图解码后的正常续答。计数成功仅说明通过预检。上述服务端改动待综合发行。
[类型化结果与视频回填](evidence/serve-tool-video-20261220/README.md)已验证缺项定位、两种顺序、断线续读与跨客户隔离。模板前缀、条目错误字段与上一轮计数另经主机复核。
[MCP 目录和视频续答](evidence/serve-mcp-video-20261220/README.md)已在 Thor 原生工具发现后复核。首次提交内部帧仍被拒绝。
[程序子调用回填](evidence/serve-program-input-20261220/README.md)的类型和归属错误已按本次条目定位。原历史重开、正确续答和程序图文结果的公开字段已验。
[程序读取视频结果](evidence/serve-program-child-video-20261220/README.md)已验证跨消息附件、冻结恢复、超限拒绝和结束后的普通续聊。
[无存储完整重交](evidence/serve-program-inline-replay-20261220/README.md)已核对内联历史、新上传结果、共同预算、程序异常和参数字节上限。
[程序读取 CSV 后续答](evidence/serve-program-sheets-20261220/README.md)已验证已存回答和前台重交。
[后台接收未存历史](evidence/serve-program-background-20261220/README.md)已核对摘要、重开计费、满载、取消与截止。
[Batch 重交表格](evidence/serve-program-batch-20261220/README.md)已验证错表隔离、独立计费、模板位置和原行读取超时。
[排队限额与托管恢复](evidence/serve-batch-policy-20261220/README.md)已核对旧任务和客户账。只有控制器明确接管用量时持久任务才等待交接。
[批次重交表格并回填新文件](evidence/serve-batch-files-20261220/README.md)已验删除后的前后台续答和重启下调文件数后的逐行处理。
[批次核验后的下载](evidence/serve-batch-network-20261220/README.md)已验终态、过期和合法回填。
[异步 Python 和 Node 的 beta 恢复](evidence/serve-beta-async-20261220/README.md)已核对续读、取消与跨客户错误。
[两轮项目查询](evidence/serve-project-beta-20261220/README.md)用四版同步 Python SDK 跨进程查回在途工具、只读一次发行记录并从保存的回答前缀恢复。需完整源码示例。rev794 未换包，R07 继续暂缓。

[语音续聊的拒答引用](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)已验证原文位置、查回与六版 SDK 重交。服务端修复在源码中，设备待综合发行。

## 查找交付差异与历史

* [当前可用渠道和部署限制](DELIVERY_QUEUE_2026-12-12.md#当前有限队列) · [独立客户端核验命令](SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)
* [验收与回退记录快照](HISTORY_STATUS_2026-12-19.md) · [之前的历史](HISTORY_STATUS_2026-12-17.md) · [日志](log/README.md)
