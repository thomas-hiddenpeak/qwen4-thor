# 当前交付队列与验收分级

[设备和限制](#已登记版本与使用限制) · [源码和客户端](#已核验的源码与独立客户端) · [长稳操作](#当前设备的长稳入口) · [验收分级](#执行规则) · [登记前清单](HISTORY_DELIVERY_QUEUE_2026-12-24.md)

## 本轮协作与接续

从[当前状态](STATUS.md)和[交接检查](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)核对提交、在途操作与回执。
按[贡献指南](../CONTRIBUTING.md)复用或新建 Issue，原子提交、独立评审、核对主线和实际渠道后关单。
验收明细写入对应回执，过程追加到[日志](log/README.md)。本次按下列交付边界冻结，保留未验工作。

## Serve 阶段冻结

2026-12-28 冻结客户端范围，2026-12-29 更新标准 NVFP4 设备登记。以单机原生 LLM 服务、只读项目查询和故障后接续为本阶段主业务。
本节区分实际登记、已验证的客户端和待部署代码。总计划仍有效，冻结期间不扩展接口覆盖。

| 可用范围 | 已核实的能力 | 使用条件 |
|---|---|---|
| [rev800 主备](evidence/nvfp4-device-20261229/README.md) | 原生托管、Chat、Responses、工具回填、流式终态、查回及租户隔离 | 设备登记后验证一次已认证 Chat，交接保持 STOPPED。使用核准包的 `bin/q4t service` |
| [外部应用](evidence/nvfp4-managed-20261229/managed.json) | Python 2.8.1、2.33.0 分别在同批主备上完成项目资料查询 | 每包 51 个流事件、查回和异客户 404。使用独立客户端 |
| [接管与媒体](evidence/nvfp4-managed-20261229/README.md) | 观察进程替换、主到备自动切换、再次故障保护、停机双向切换和两包 Node 7.47.0 的 Opus 会话 | 记录中的故障与客户端组合在隔离安装验证。维护冷启动、宿主重启和长稳另验 |
| [新客户端 #1712](evidence/serve-projection-20261228/README.md) | 工具续答及项目标题包在返回普通和 beta 输入页前核对可见调用 ID。六版 SDK 内存传输 | 从[工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/clients.json)取包。未在 rev800 重跑此客户端的实机组合。旧操作保留签发包和原目录 |
| [#1690 后台选项](evidence/serve-background-options-20261228/README.md)、[#1694 跨轮回执](evidence/serve-input-transformations-20261228/README.md) | 仅源码候选通过 L2 | rev800 未验这两个组合。需用时集中 L3，核对两包、排空相关在途操作、复核队列格式和回退 |

[总台账](serve-master-goals-v2.json)逐条保留 13 个有剩余工作的任务域。

* A01、A07、A08、A09、A10、A11、A12 保留条件默认值和显式空值、嵌套消息与输出投影、
  工具和多媒体历史、结构化事件、持久对象、Batch、供应商及 SDK 错误与恢复组合。
  12 个依赖生成或来源检测的接口、真实账户和试听仍待条件具备。
* R07、R08、R09 保留 NVML 不可用冷启动、整服务物理内存上限及压力恢复、宿主入口组合。
  [#1314](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) 等待可归因的再现证据。
* Q01、Q02、Q03 保留新组合业务、综合发行、最终审计及用户安排的 24 小时实跑。已执行 0 小时。

本次交接完成后另行商定下一阶段。[模型适配 #1713](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1713)
和[精确 KV 研究 #1653](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1653)独立排期，不要求先补完应用 API。
下列记录用于复现与排期参考，不自动开始新一轮开发或设备操作。

## 当前有限队列

[#1491 主仓分离](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)已在两仓主线完成 L1 交接。
本页研发脚本使用[配套工作区](DEVELOPMENT_WORKSPACE.md)。保留最初 7,272 项映射及各版签发记录。

[#1710 的 CPU 合同检查](evidence/serve-cpu-contract-20261228/README.md)承接 A01、A07。
共享构建修复执行 L2，验证了两种 CMake 模式和 METEOR 约束。L1 重放了 417 个不同 Chat 请求，
核对了 679 条本地 Responses 向量。依赖工具仓固定版本和原生开发环境，回退须成对还原。
已接续核对工具标识，其他输出投影保留。本批保持 STOPPED，不换包、不启动模型。

[**#1726 的标准 NVFP4 主备**](evidence/nvfp4-device-20261229/README.md)已登记 rev800，当前 STOPPED。
[程序和实机证据](evidence/nvfp4-managed-20261229/README.md)分别覆盖两档容量、Live、应用和托管故障恢复。
保留 [rev798](evidence/native-device-20261228/README.md) 和 [rev796](evidence/serve-tool-registration-20261224/registration/README.md) 的原件与历史。
本机旧 SSD-Stream 权重已移除，不能切到这些旧包运行。

[#1665 的 v29 短验](evidence/native-soak-20261228/README.md)已通过 L2。
[原长稳计划](#当前设备的长稳入口)暂停，实跑 0 小时。v1 候选由用户另定。

[#1706 发行记录查询](APPLICATION_SERVICE.md#responses-任务记录与手动接续)已完成 [Thor L2 恢复复核](evidence/serve-lookup-pending-20261228/README.md)
和[独立查询包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/bb755f7b58b92277df1440cf44b8e7088de54957/clients.json)浅克隆复建。六版 SDK 使用内存传输，真实读取 rev798 记录。
首轮冲突未读取资料，正确接续只读一次，第二轮冲突未交付答案。旧任务保留签发包和整个私有目录，不换设备包。

[#1704 后台 JSON 轮询接续](SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应) 已按 L1 完成[六版 SDK 对照](evidence/serve-poll-recovery-20261228/README.md)和[工具仓四包复建](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/184709354d0907396f05fb2d217c57cc14a2f9b0/clients.json)。
普通和 beta 的新任务可把 `q4t_rp1` 回执用于按键查回、按 ID 读取、显式取消、续流或重放。
仅有 ID 无法还原历史。旧任务保留原签发客户端和日志，无需设备换包。

[恢复时核对输出上限 #1702](evidence/serve-output-limit-20261228/README.md) 已通过 L1 六版 SDK 对照和[四包重建](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/8d90387fc1006d354a50c254b2e0269594d120de/clients.json)。
普通和 beta 的新任务可直接使用。已观察到[实际上限](SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限)后签发 `q4t_rc6`。
原操作保留签发版本与日志。[上一版包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6dcc3c09d0a2298c9730008049db7a0b1cf50a1d/clients.json)无法读取新断点。无需设备换包。

[Node SDK 多轮项目查询 #1700](evidence/serve-project-node-20261228/README.md) 已按 L1 交付到[工具仓源码](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)。
依赖客户端的受信 SDK 和核准资料。两版 SDK 的断线记录可离线核对。原任务保留签发版本、身份与日志。
引擎 CI 和设备验收通过固定版工具仓复原共用适配器。无需换包或等待长稳。

[工具用量 #1698](evidence/serve-tool-usage-20261228/README.md) 已通过 L1 的六版 SDK 对照和[四包重建](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6dcc3c09d0a2298c9730008049db7a0b1cf50a1d/clients.json)。
已在使用该版本的操作保留原包。若报告不一致，保留原件并停止交付工具或轮询。
[原签发包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/2bab9c374916bc2f52f37aeb447ee749ebebd7c2/clients.json)能打开 `q4t_rc5`，需额外核对托管工具用量和后台模型用量。
rev798 没有按供应商计费的托管工具报告，媒体后端和真实账户验收仍保留。

[读取器 #1696](evidence/serve-turn-client-20261228/README.md) 已完成 L1，覆盖[该版四套应用包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/2bab9c374916bc2f52f37aeb447ee749ebebd7c2/clients.json)。
服务生成跨轮省略回执依赖 #1694 的 L3。
[前版签发包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/4d9eabf22ce7c6a3a3cc7acc1ec5cc61a8b55551/clients.json)留给原任务，不能读取 `q4t_rc5`。前台 JSON 创建可从首事件查回，后台 SSE 须在创建时选流式。

[跨轮省略回执 #1694](evidence/serve-input-transformations-20261228/README.md) 完成 L2 源码短验。
依赖该回执的业务等下一批 L3，预计增量 15 分钟，可和 #1690 共用主备切换。
核对两包的普通、beta、旧队列与原键续流。回退前先排空依赖该字段的请求，保留原库和兼容程序。

[原请求校验 #1692](evidence/serve-background-client-20261228/README.md) 完成 L1。
适用于[当时的四种客户端包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/4d9eabf22ce7c6a3a3cc7acc1ec5cc61a8b55551/clients.json)。只有启用新字段才要求升级服务。
[旧版](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b37c6143d770b8d35dcbf13a80922596dcfb15c2/clients.json)留给原任务，先核对原件中的窗口与关联标识再交付工具。

[Responses 后台窗口 #1690](evidence/serve-background-options-20261228/README.md) 完成 L2 源码短验。
需要此字段的部署须等下一次 L3。在同一批主备上核对普通与 beta 创建、查回、队列恢复及双向回退。
其余应用按 rev800 已验组合使用。
回退前停止新提交并处理在途任务，保留兼容的原版和快照。
下次发行尚未排期，新增组合预计约 30 分钟，依赖同批两包和设备窗口。

[作业读取与恢复 #1688](evidence/serve-client-dependencies-20261228/README.md) 完成 L1。
新任务从[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#batch-结果与-evals)校验并导入 Batch 和 Evals，旧任务保留签发包和原请求。
此前已核对引擎 CI 的调用、旧包随附客户端与 rev798 管理入口。现用原生包不加载应用客户端。
旧包的验收脚本和固定证据仍需原检出。

[独立查询 #1686](evidence/serve-client-guide-20261228/README.md) 已按 L1 交付到[工具仓 `a3deb78f2`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/a3deb78f2f8267d0f9c20cf7c2f3610ecd827062/README.zh-CN.md#写入失联后先核对)。
该版提供 20 种首发入口。已发出但未确认的请求保留原包和断点，按原选择器核对。
该次交付没有更换四套客户端包。

[恢复查询 #1682](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1682) 已按 L1 复核。
登记升级后继续按原方法回执读取 SDK 和写入索引。旧检出可[直接查表](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)，
无需切回旧设备包。下列估时从各自前提满足后计。

| 后续可另排的场景 | 依赖、完成条件与回退 | 级别和预估 |
|---|---|---|
| A01、A07 请求和输出 | 输入页调用标识已核对。剩余条件默认值、显式空值及媒体历史投影按业务另排。回退保留原请求、断点和客户端 | L1，每组离线对照预计 30 分钟。影响服务执行时再做 L2 |
| [监督器首次 CI 失败](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) | R01、R09、Q03。[两条路径](evidence/serve-orphan-boundaries-20261222/README.md)已有独立诊断。故障再次出现时保留断言、时间线和任务链接。保留原时限和失败记录 | 出现现场后 L1 约 30 分钟，运行时改动另做 L2 |
| 用户准备长稳 | Q03。选定候选后按实际权重和主备包完成资格核验、核准和登记。核对匹配的[长稳计划](#当前设备的长稳入口)、登记身份、至少 12 GiB 证据盘空间和连续设备窗口 | 候选就绪后 L1 预检约 1 分钟，用户另排连续 24 小时 |

[总台账](serve-master-goals-v2.json)仍有 13 项。只有新的可部署变更需要更新设备时才集中做 L3。以本轮实测和变更影响重估，不将下次发行作为独立研发的前置。

### 外部条件和保留事项

| 尚需推进 | 验收级别与影响范围 | 真实依赖与预计时间 |
|---|---|---|
| 私有供应商项目资料 | L2，本租户只读、拒绝、分页和记录内容。仅影响该供应商接入 | [固定 HTTPS](evidence/serve-private-record-preflight-20261215/README.md)、[双租户](evidence/serve-private-tenant-reads-20261215/README.md)和[私有 MCP 目录与资源](evidence/serve-mcp-private-read-20261215/README.md)已在本机核对。真实接入需获准地址、TLS 信任、账号及稳定记录，MCP 另需经审核的目录。准备后约半个工作日。[公开路径](evidence/serve-public-project-provider-20261213/README.md) |
| R07 · NVML 不可用时冷启动 | L2，仅影响此冷启动保证。按用户决定继续暂缓 | 需先生成并核验本版计划，再安排维护窗口和独立设备独占证据。窗口开放后约半天，单次上限 10 分钟、1 次模型启动、1 次 CUDA 探测、3 条 Chat。[当前交接](SERVE_COLD_START_2026-11-12.md) |
| R08 · 整服务物理内存硬上限 | L2，需同时证明越额拒绝、健康业务连续和压力解除后恢复 | [独立启动的可信控制进程](evidence/serve-mps-lease-admission-20261215/README.md)及[观察后退出与补位](evidence/serve-mps-reclaim-20261215/README.md)已验。仍需可强制覆盖绕开该工具的导入、服务器和驱动分配的机制。每个新候选约半天筛查，总工期待覆盖范围明确。[现有反例](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md) |
| R09 · 实际宿主重启与服务接管 | L2，核对持久意图、启动入口和业务恢复。仅影响此接管组合 | 需部署方选定入口和重启窗口。单一入口预留半天核对持久意图、重启与接管。[可选定时器撤下已验](evidence/serve-host-trigger-removal-20261213/README.md) |
| 12 个媒体生成或内容来源方法及其下游 | L2，按真实后端验证结果、SDK、Batch、事件与恢复。仅影响相关客户端 | 用户暂未提供生成模型、来源服务或授权账号，资源就绪后分组估时。[逐项清单](evidence/serve-tool-registration-20261224/issued.json) |
| 语音听感与相似度 | 人工试听保留录音，新增模型场景走 L2 | 等试听反馈。收到反馈后约半天整理差异，保留识别、音色和语速限制，模型修复另估 |
| 24 小时长稳 | 用户执行，保留第 1 小时检查点。尚未取得长稳结论 | [原预检](#当前设备的长稳入口)仅供追溯，实跑 0 小时。待所选候选通过准备检查后连续运行至少 24 小时 |

**并行与发行。** 后续各项可以单独排期。短验和长稳如共用设备，按 GPU 租约错开。35B-A3B 留给独立阶段。非核心应用接口不阻塞其他研发。

## 已登记版本与使用限制

**登记保留，主备当前均不可用。** 参考设备已移除原 SSD-Stream 权重，无法按旧登记启动或回退。
[源码](MODEL.md)默认选择标准 NVFP4。托管交付须对选定模型和配套主备包重新核验、核准并登记。

[本机 rev800](evidence/nvfp4-device-20261229/issued.json) 已登记，主包 `125b5fa6fcca`、同批回退包 `71481a5b1d0a`。本机配置为回环 HTTP。原生 TLS 和独立密钥可用于受控内网，nginx 和 systemd 可选。服务意图为 `STOPPED`。切换和启动前核对[服务管理入口](SERVE_ACCESS.md)及实际客户配置。

* **写入与查回。** 关闭 SDK 和代理的自动重试及重定向。丢失确认时，从[恢复矩阵](SDK_METHOD_COMPATIBILITY.md#按操作选择恢复方式)选择查回方式。文件、上传会话和分片的创建可按原键查回，上传取消有单独的交接记录。没有确认时保持未决。不能把创建回执当作删除或完成回执。
* **保存的内容。** 新记录可按 `X-Q4T-Chat-History` 和 `q4t_history_id` 约束同一代历史。遇到冲突停止并重新核对。旧记录缺失标识时仍需唯一完成 ID。带媒体、审批和工具的记录须保留原始内容、关联 ID、调用方和执行结果。
* **任务与回退。** 只读项目查询的[六个迁移方向](evidence/native-admission-20261228/README.md)限于原 rev796 迁入 rev798 及 rev798 两包互迁，未授权跨到 rev800，已迁入的任务不得直接降回 rev796。按原任务及明确的目标角色显式迁移。保留的 rev796 中 v231 和 v230 两包可互为回退，保留 rev794 的原包、原数据和配置。使用新增能力或新格式后不能直接降回 rev794，更不能把未决操作重发给旧包。
* **旧环境。** 仍固定 rev794 时不启用文件创建查回、已存 Chat 的条件操作或新版多代理选择。保留完整未压缩历史，避免自定义工具重名。[登记前逐项说明](HISTORY_DELIVERY_QUEUE_2026-12-24.md#已登记版本与使用限制)保留旧客户端搭配及限制。

## 已核验的源码与独立客户端

[#1684 语音请求与中断](evidence/serve-speech-contract-20261228/README.md)核对原请求、音频归属、PCM 和转录。
遇到错误时停止派发，保留原始请求、签发客户端、操作键和可信断点。
新任务按[客户端手册](SDK_METHOD_COMPATIBILITY.md#核对应用目录)取单轮 `1840fc20adff`、
续答 `b739ae8e07c1`、项目标题 `f951bce1f65f` 或两轮查询 `2f47a14b398c`。
[工具仓清单](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/clients.json)列出完整摘要。

[#1680 原请求与续流](evidence/serve-stream-options-20261228/README.md)核对流式 GET 的显式填充开关。
[该版四包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6a73593abeea3ca2616de82ff7e024fa52c90b4d/clients.json)保留给原操作，须另查语音选项和音频事件。

[#1678 图像上下文](evidence/serve-image-policy-20261228/README.md)将已见策略写入 `q4t_rc4`。
[该版四包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/58e36e351e9b0d493b3c5d821fa0094d6fa04821/clients.json)保留给原操作，续流 GET 使用默认填充。

[#1676 历史与返回的工具结果](evidence/serve-history-contract-20261228/README.md)已覆盖普通及 beta 查回。
[该版四包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/797eeb0f0d08376b63e5e6328a61c7e17ded2a3a/clients.json)用于原操作，图像策略由应用另查。

[#1674 的前版](evidence/serve-result-media-20261228/README.md)已检查直接提交的结果。
[原四包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/7b1ddedee2992af6b7d4cc32b6d9808d4c1cc2cb/clients.json)保留给既有任务，应用须另查历史与返回的工具结果。
以下记录说明前次交付。

[#1667 缓存字段](evidence/serve-response-cache-20261228/README.md)及
[#1485 标识与风格](evidence/serve-response-echo-20261228/README.md)已进入单轮 `6577bd903d69`、工具续答 `a3163eb3eec0` 和项目标题 `9cda3453edf6`。
[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/84f4e842c45a0e96ef591f0dd794da47ae2a5b58/README.zh-CN.md#chat-和-responses-客户端)已复现三套相同摘要的归档。新任务按[应用目录](SDK_METHOD_COMPATIBILITY.md#核对应用目录)取用。rev800 与 rev798 均不附带客户端，[rev798 登记时的独立包](evidence/native-device-20261228/clients.json)供对应在途任务使用。
沿用旧包须自行[核实缓存字段](SDK_METHOD_COMPATIBILITY.md#核对-responses-缓存字段)及[原始标识与风格](SDK_METHOD_COMPATIBILITY.md#核对-responses-用户标识与风格)。
A08、Q01 新建两轮发行记录查询另取[十四文件查询包](SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)。
[工具仓主线验证](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/11#issuecomment-8133076796)已核对客户端字节与回放。
[实机业务](evidence/serve-signed-service-20261224/README.md)按原版本记录，未重新启动模型。

A08、A12、Q01 的通用项目查询、工具日志、Files 分页与旧函数转换已按[工具仓源码](SDK_METHOD_COMPATIBILITY.md#工具仓源码客户端)独立交付。
[主线核对](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/13#issuecomment-8133395623)覆盖中断和游标，原四包未变。
旧任务保留匹配的检出和操作目录，不因源码交付迁移日志或重新提交请求。

[#1491 的缓存分组与视觉查询](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/d80bb6ffda73ddfd45906fdeb95eb425a16e02c1/README.zh-CN.md#缓存分组与视觉查询)使用工具仓源码，独立于四个归档。
[主线核对](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/15#issuecomment-8133773197)覆盖两档分词、终态后的异常数据、私有密钥文件、图像与八帧 CPU 采样。
运行原版脚本的任务保留原检出和操作目录。Jetson 硬解码与视觉并发继续暂缓。

保留的 rev796 [逐文件清单](evidence/serve-tool-registration-20261224/registration/client-channels.json)核对两包各 18 个客户端文件。Chat 与 Responses 独立包 `0d81da1c825a` 的 7 份代码与类型文件与随包相同。完整独立包还包括许可文件。工具续答包 `d5beaabde59a` 和项目标题包 `276e1c1e3023` 各有 3 份和 5 份文件需另取，请使用[完整匹配包](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)，不要混装。完整源码中的项目示例按原验证渠道使用。

[SDK 流式与恢复](SDK_STREAM_COMPATIBILITY.md)分别记录真实服务、录制流回放及失败反例。[交付前源码逐项记录](HISTORY_DELIVERY_QUEUE_2026-12-24.md#已核验的源码与独立客户端)保留旧版限制与取件入口。

### 验收依赖与排期

**冻结候选时**　[核对基线到候选之间的验收记录](evidence/serve-release-receipt-discovery-20261217/README.md)。
按[跨仓核对](DEVELOPMENT_WORKSPACE.md#跨仓核对发行输入)取回完整历史。
从实际引擎根目录执行，`base` 为上次发行基线，`candidate` 为本次候选，均须使用真实的完整引擎提交 ID。
可在构建或排队期间独立执行。不得用临时验收提交或只查单仓的旧读取器签发新版本。

~~~sh
python3 -IB .q4t-work/pinned-tools/tools/engine_evidence.py --engine . \
  --since-commit "$base" --source-commit "$candidate" --discover-receipts --impact
~~~

按 `impact.source_inputs` 优先检查缺少同级引用和只有文件级引用的路径。对整份回执未变的项目，仍要核对业务范围。区间外需要复用的旧证据可用 `--supplement` 指定。此检查不会执行历史脚本或修改部署条件。

`impact.ungrouped_l2_receipts` 列出区间内新增或修改、且未归入任何部署条件的 L2 回执。
对照源码变化与交付渠道逐件分流。独立客户端和上一轮发行记录可单列。涉及新包行为时补齐部署条件。

从 `9d895dd79` 到 `61d2b5269` 的[最终核对](evidence/serve-tool-registration-20261224/registration/coverage.json)新增 454 份回执，359 份 L1、95 份 L2。34 份未归组的 L2 分为上次发行 3 份、完整源码示例 22 份、早期候选 6 份和本轮补充 3 份。356 份输入中 195 份有同级且整份未变的回执，153 份仅文件级引用，8 份无同级引用。最后一组包含 7 份 L1 文档与工具输入，以及监督器诊断测试。监督器保留原检查等级与 #1314。

仅作为补充引用的回执仍会列出。删除的路径另见 `source_delta.receipts.removed`。

写入停止态交接资料前，工具会复核主备与容量选择版本、在机服务描述和实际停止状态。[过期回执反例与原机只读检查](evidence/serve-stopped-handoff-20261215/observed.json)已通过。若服务已启动或仍在切换，保留上一份资料和原设备状态，按实际部署时点安排核对。

局部变更执行 L1，运行时及恢复风险走 L2，阶段发行集中执行 L3。源码工作和迁移预演可以与构建、CI 并行。实机续答需要四包实际身份与设备租约。登记依赖签封业务、合并保护、阶段 CI、受保护状态复核和可回退方案。长稳另行排期。

### 容量证据是否适用

[容量证据复用检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/release_capacity.py)可在签封后独立运行。输入摘要须取自已核验的前序发行回执和候选资格记录。检查读取本地的四份包及其容量记录，原始路径需仍可访问。只比较同角色。模型、协议、容量策略、入口、实时工作进程、共享原生输入或推理设置变化时停止复用。服务业务、心跳、客户端和停止恢复各自保留验收要求。

~~~sh
python3 -IB tools/ci/release_capacity.py \
  --previous docs/evidence/serve-reader-provider-release-20261215/issued.json \
  --previous-sha256 d68a43f5ca89b816b35785207d0f5aeb9ffb05e7164baf6e54c66c031d44c0dd \
  --candidate docs/evidence/serve-guardian-readers-20261215/registration/packages.json \
  --candidate-sha256 c70dc316659f8ff4d4ca5b5c0556dfd69e58bbfcb00d6c6decd679b2b2493402
~~~

[本次结果](evidence/serve-capacity-reuse-20261215/compared.json)匹配四份容量记录，未启动模型。以后替换路径和两份独立摘要。

### 随包差异的核对

按[交接命令](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)读取所选提交的 `deployment_counts` 和 `deployment_conditions`。交接版本 2 要求未安装的 L2 事项标明渠道。每次冻结按实际输入检查新增和变更的回执，包括尚未进入台账的路径。

rev796 的[发行前清单](evidence/serve-tool-registration-20261224/registration/queue-before.json)和[逐项核对](evidence/serve-tool-registration-20261224/registration/condition-match.json)保留全部 37 项。涉及旧版的多代理选择、工具、MCP、文件和上传交接安排见[原清单](HISTORY_DELIVERY_QUEUE_2026-12-24.md#随包差异的核对)。

在 `deployment_counts.source_mapping` 中，`conditions` 是已有[来源映射](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/944)的条件数，
`issues` 和 `receipts` 分别统计来源 Issue 和不同回执。#931 和 #933 共用一份回执，验收时仍要分别检查。
`other_conditions` 对应没有 Issue 映射的条件，也须按适用部署逐项核对。

交接、来源清单和默认双包核对共用[同一映射](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。回退旧版工具时人工逐项对照原始回执。对现有部署只查依赖的场景，独立客户端和项目示例按各自渠道验收。

签封后、登记前，用[只读核对工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/release_conditions.py)将当前队列与两包证据对齐。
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

### rev800 当前部署

[设备回执](evidence/nvfp4-device-20261229/README.md)列明标准 NVFP4 程序、独立核准和主备恢复范围。
[已验证的停机切换](evidence/nvfp4-managed-20261229/recovery.json)仅在同批双包及有效周期之间进行。
登记时保护原客户状态，随后用独立网络中的安装入口核对认证、生成和停机。

### rev798 历史部署

[旧回执](evidence/native-device-20261228/README.md)保留原程序与周期身份。
本机已无原权重，不可启动旧主备或依靠原长稳计划恢复。

### rev796 历史部署

[签封及登记核验](evidence/serve-tool-registration-20261224/registration/README.md)含本轮各组证据、[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51365498900)和[在机登记时间记录](evidence/serve-tool-registration-20261224/registration/registration-intervals.json)。本次实际登记未启动模型，13 份客户与恢复状态不变。

### rev794 历史部署

常规与轻量两档共 52 条 TLS 请求、14 次生成。封包后另有 38 条请求、6 次生成，验证两次跨包工具接续和四类已存结果查回。六次中断任务通过 12 条 TLS Chat 续答，每次只读一次项目资料。受管服务两次启动、8 条请求、4 次生成。登记本身未启动模型，13 份受保护记录未变。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/50005401522/job/154141543030) 用时 37.9 分钟，4,499 项合同通过，无失败和跳过。受管业务和任务迁移中有 11.2 分钟与 CI 重叠。登记租约 47.7 分钟，从容量验收到登记共 113.6 分钟。按相邻回执的写入时间估算，归档版本用时 4.4 分钟，发布事务 24.3 分钟。间隔包括校验和等待。 [时间依据](evidence/serve-combined-delivery-20261217/registration/registration-intervals.json)

三组共 93 份来源回执，其中 31 份来自 rev792 后的独立客户端更新，主备已逐项核对。 [分发检查](evidence/serve-combined-delivery-20261217/registration/condition-match.json) · [六版 SDK](evidence/serve-combined-delivery-20261217/registration/project-stream-sdks.json)

[rev792 至 rev762 的历史交付](HISTORY_DELIVERY_QUEUE_2026-12-20.md#rev792-历史部署) · [既有任务与响应时限](HISTORY_DELIVERY_QUEUE_2026-12-20.md#既有任务与缺陷响应时限) · [历次部署条件](HISTORY_DELIVERY_QUEUE_2026-12-20.md#历次部署阻塞与保留工作)

## 当前设备的长稳入口

> **当前暂停执行。** 以下命令与短验记录绑定原 rev798 及 SSD-Stream 权重。
> 旧模型已移除，保留命令便于审计。v1 的 24 小时长稳由用户另排，候选待定。
> 禁止对 rev800 使用这组命令。v1 先确定候选和管理入口，再核验匹配的长稳计划。

**rev798 已做短验。长稳由用户执行，实跑 0 小时。** 对照[核验记录](evidence/native-soak-20261228/README.md)
和[本版计划摘要](evidence/native-soak-20261228/day.json)。在登记设备的主工作区根目录执行。
保留原始固定工作区、主备包、旧版语音参考、核准文件和停机登记。准备连续的独占 GPU 窗口。
从引擎根目录按[说明](DEVELOPMENT_WORKSPACE.md)准备同版工作区，保留原操作目录。
证据盘可用空间全程至少 12 GiB，需另留增长余量。只读预检不会预留空间。

```sh
day=.q4t-work/native-soak-20261228/driver-05/.q4t-work/day-01
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/ci/serve_handoff.py --ref HEAD^ --check --installed "$PWD/build" --soak-space &&
  "$day/operator" check
```

两条都成功后，**仅由用户**在选定时间执行下一条命令。驱动前台运行，测试程序需要
Linux 私有网络和挂载命名空间、fanotify 执行权限事件以及非交互式 `sudo -n`。
正式服务使用核准的 C/C++ 管理器，以上测试工具不进入生产包。

```sh
"$day/operator" run-day
```

查询时另开终端并在同一工作区设置 `day`。控制器启动后才有在线状态。只有决定
中止当次验收时才单独调用 `"$day/operator" stop`，保留现场，再核对 `status`。
命令进入测试网络，服务 UUID 和状态目录与生产分离。不要启动正式服务或清除租约。

```sh
day=.q4t-work/native-soak-20261228/driver-05/.q4t-work/day-01
"$day/operator" status
```

第 1 小时的 `execution/first-hour.json` 应有 60 轮、304 次业务。全天为
1,440 轮、7,200 条 Chat、1,440 次工具回填及 25 对合成转录，另有一次自检。
完整运行结束后执行 `"$day/operator" verify` 核对原始记录和退出。
`progress.json` 只记录进度。出现拒绝、环境中止、换包或核准变化时保留原计划和现场，
先查阻塞。新一轮需要独立目录与重新核对的交接记录，现有结果不得覆盖。

### 旧实验日志还原

[本轮清理](evidence/native-soak-20261228/README.md)对 229 份进程与内存日志、11 份内核追踪日志
分别校验。工作区内的 `.q4t-work/native-soak-20261228/logs/RESTORE.md` 和
`.q4t-work/native-soak-20261228/traces/RESTORE.md` 给出逐件核对与还原方法。
先核对 `verified.sha256`，退出长稳后再按需还原。旧路径已存在时不要覆盖。

### rev796 历史入口

以下原操作仅适用于已核对恢复的 rev796 与该版交接材料，禁止对 rev798 或 rev800 使用。
rev796 的计划和操作脚本已只读核对。长稳由用户安排，实跑 0 小时。证据目录至少需要 12 GiB 可用空间。余量会变化，[登记时的记录](evidence/serve-tool-registration-20261224/issued.json)不能代替启动前[实测](#长稳空间检查)。

### 按需还原旧实验

本机将 3,316 份已结束实验的测试程序副本逐件比对后无损归档。主备包、发行登记、模型、实验记录和活动工作区保留原样。在已登记 Thor 的工作区根目录执行，保留本机索引及其各卷。先查旧绝对路径，复跑前只还原对应文件。

```sh
history_tool=.q4t-work/disk-cleanup-20261221-closed-test-executables/history-20261223.py
printf '%s  %s\n' 7936975407e1584aac44cfdb58715becd7786c26aa9a871c0f6cf4b808d1b955 "$history_tool" | sha256sum -c - &&
  python3 -IB "$history_tool" list
```

将 `file` 设为清单中所需的原始绝对路径。先确认有还原空间，尤其在长稳开始前。检查只读，恢复拒绝覆盖现有文件。需要重新运行时仍按原实验的依赖和租约执行。

```sh
python3 -IB "$history_tool" check "$file" &&
  python3 -IB "$history_tool" restore "$file"
```

[各卷和较早的分组入口](HISTORY_DELIVERY_QUEUE_2026-12-24.md#按需还原旧实验)保留供追溯。

### 长稳空间检查

以下为 rev796 历史步骤，先核对对应的原工作区与登记。

在已登记的 Thor 工作区根目录，用新版源码核对已停止的部署和长稳证据盘。命令不启动模型。

```sh
test "$(git -C .q4t-work/qa rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  python3 -IB .q4t-work/qa/tools/ci/serve_handoff.py --ref HEAD^ --check --installed "$PWD/build" --soak-space
```

返回 0 表示此刻满足空间门槛。返回 1 表示余量不足，按命令列出的字节数补足并复查。
返回 2 时先检查登记、原计划及路径是否可读。加 `--json` 读取 `soak_space` 下的观测时间、可用字节、门槛和缺口。
检查不会预留空间。启动前仍须运行下方原版检查。旧版源码也可直接使用原版检查。

在 Thor 上执行[原版只读检查](evidence/serve-tool-registration-20261224/registration/operator-readback.json)。

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-tool-delivery-20261223/tool-delivery-operator-919c59fe1b3a/source/.q4t-work/day-01/audio-day.sh check
```

用户选定连续 GPU 窗口后执行。计划为 1,440 个周期、7,250 个业务请求，含 25 对音频请求。第一小时检查点为 304 个业务请求。

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-tool-delivery-20261223/tool-delivery-operator-919c59fe1b3a/source/.q4t-work/day-01/audio-day.sh run
```

原入口完成并写出通过的报告后，在新版源码根目录运行一次[业务与时长复核](evidence/serve-soak-business-audit-20261215/README.md)。它按本次登记的计划摘要核对 7,200 条 Chat、其中 1,440 次工具回填、另 50 条语音请求、首小时与最终检查点、服务身份和停止清理。已包含[原 Chat 复核](evidence/serve-soak-workload-20261215/README.md)，无需重复。命令只读，不启动模型。24 小时尚未实跑。

```sh
python3 -IB tools/serve_soak/native_report.py \
  --output /home/rm01/models/dev/qwen4-thor/.q4t-work/serve-tool-delivery-20261223/tool-delivery-operator-919c59fe1b3a/source/.q4t-work/day-01 \
  --audit-business-plan-sha256 826cf068e5f17d5bc4e456af7f9f4574d2082a7e51673f4ea724aeab21ae3a9f
```

## 执行规则

阶段 CI 的公开主机合同改为两个进程并行，Batch 单独一组。仍共享 600 秒上限，按注册表逐项检查，漏跑、跳过、重名和进程失败都会拦截。Thor 已通过 5 项调度检查和 26 项原生合同。rev790 的完整 CI 使用原串行入口，首次超时记录已保留。rev796 的[阶段检查](#rev796-当前部署)已通过。 [覆盖检查与耗时依据](evidence/serve-host-contract-groups-20261216/README.md) 按 L1 只验测试编排与进程组合。与设备交付独立。下一次 L3 沿用阶段作业的 65 分钟上限。

从已有服务库增量链接主程序和接入层时，编译前检查独立对象，申请 GPU 前对照本机产物。PR 仅在相应构建记录变化时复核继承关系。[命令与 L1 对照](evidence/serve-native-relink-20261214/README.md)已与既有 SIP L2 结果核对。

完整历史中按[当前登记提交与源码比较](evidence/serve-release-coverage-20261215/README.md#后续使用)核对新增、改名与删除的输入，再按回执复核其他依赖。共享探针、增量链接和来源复核记录由冻结提交自动提供。较早提交沿用[显式附加记录的命令](evidence/serve-release-impact-20261215/README.md)。核对过适用场景、输入、执行权限及结果后才能复用。组外单文件引用只用于查找证据。

签封后，随包业务、精确提交的阶段 CI 和操作员源码准备可以并行。设备保留空间查询同样要取得发布锁。受管业务释放租约后，再执行保留槽位计划。登记租约的回执目录从本轮发行目录派生。阶段 CI、受管包、回退、槽位计划与操作员入口齐备后执行一次停止态登记。普通客户端字段的 L1 回归可以独立合入。

运行配置观察字段与旧资格的直接依赖已接入常规 PR。改动对应投影、MCP 资格源码或历史输入时，选择器会同时验证新采集结果和旧记录的精确身份。 [选择规则](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/check_change.py) · [原故障](evidence/serve-integrated-recovery-release-20261213/phase-repair/verification.json)

* **L1 局部变更。** 运行受影响单元、合同、正反例。复用证据时核对依赖源码、测试、输入及相关协议版本。客户端回放标明传输方式。改文档只检查新增引用和机器可读文件。
* **L2 关键变更。** 推理、内存和调度、持久状态、进程恢复、安装与安全接入变更，验证相应实机业务及边界组合。纯主机持久化故障可以用真实 Thor 文件系统；GPU 工作走项目独占租约。只在容量或包身份确实改变时增加相应组合。性能优化继续遵循既有性能评估规范。
* **L3 阶段发行。** 登记前固定生产提交、阶段 CI 提交及双包身份。手工运行 Phase host contracts，或推送显式 `q4t-rc-*` 标签。若只修正开发工具或夹具，须保留首轮失败，核对提交之间全部改动与构建、封包、管理器、客户端及操作入口的输入，证明原证据仍适用。修正提交通过完整阶段 CI 后才能登记。同一候选复用已经成功的完整运行。发行保留可回退包和设备身份；仅实际受影响的业务重做实机测试。完整主机 CI 与双包登记集中在这一步。切换时已逐字节比对旧版与阶段版的完整 job，自运行机配置到最后一步均一致。

工作分支以 PR 的 `host-contracts` 为合并检查。合入前核对受检 head；若基线又改动相关依赖，更新候选并重验受影响合同。普通推送不触发第二次全量 CI。
按[贡献指南](../CONTRIBUTING.md#从问题到提交)同时准备拟合入提交和比较基线，使用返回的 `qa_base`。
仅查看计划时在其中的 `check_change.py` 命令末尾追加 `--plan`。
不要直接比较临时工作区的 `HEAD` 与原生 `origin/main`，否则会把复原的工具全部计为新增。

阶段冻结时，可在两个原生源码树各自完成 CMake 配置后，运行 [发行预检](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/release_preflight.py)。传入原设备发行回执、包角色、对应封包、原生源码根和 CMake 生成的 `chat_protocol_sources.json`。若公开声明另行冻结，使用 `--docs` 指定该目录。输出列出每份随包 schema 的变化，以及这次程序和协议能否继续对应原容量记录。协议相同但尚未提供二进制时结果是 `awaiting_binary`；模型资产、配置与入口的复用分别核对。本次在构建前即可识别资格差异，并查到三份变化的 schema。 [实际对照](evidence/serve-chat-uploads-release-20261212/preflight.json)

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
[合并检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/check_change.py)核对采样次数和工作进程回收。默认逐次采样缺少这份回执。
纯主机及专门的冷启动场景使用 `thor-host` 的 `arch`、`model` 身份和独立核对真实业务的脚本。
回执的 `level` 取 1 或 2。所列证据失配、原测试为空或校验器失败均阻止相关合并。
