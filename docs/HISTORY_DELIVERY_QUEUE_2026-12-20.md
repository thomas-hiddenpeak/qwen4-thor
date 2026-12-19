> **历史快照** · 以下为主线 `b20c37d4a759b04429e17a41e216b1f6e921fa15` 的原文。日期、版本和操作条件以当时的记录为准。
> 接续请读[当前状态](STATUS.md)与[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)，长稳请使用[当前设备入口](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)。

# 当前交付队列与验收分级

## 本轮协作与接续

以[总任务表](serve-master-goals-v2.json)保留全部承诺。以下为 2026-12-20 更新的并行工作，
各自完成条件见 Issue。下方受限场景和条件部署项继续保留。每轮结束后按实际阻塞重排。

| 业务结果 | 验收与真实依赖 | 预计投入 |
|---|---|---|
| [#872 Chat 多轮历史](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/872) | A01、A07、A12。[六版 SDK 与两个入口的 L1 记录](evidence/serve-chat-conditional-history-20261219/README.md)覆盖空值、工具格式及回填。源码合同与示例可独立复核 | 复查约 2 分钟 |
| [#874 流式工具名称绑定](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/874) | A07、A12、Q01。[六版 SDK 的 108 组 L1 对照](evidence/serve-chat-tool-name-20261219/README.md)覆盖变名、截断、流内报错与结构化输出。使用新独立客户端 | 离线复查约 1 分钟 |
| [#876 项目查询中断对账](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/876) | A07、A12、Q01。[私有清单](SDK_METHOD_COMPATIBILITY.md#项目工具中断后逐项对账)按调用区分结果已记录、结果未知、没有开始记录。源码 L1，只读已停止的日志 | 离线复查约 1 分钟 |
| [#878 Responses 进度断点续流](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/878) | A07、A08、A12、Q01。[新旧包 500 组 L1 对照](evidence/serve-responses-progress-20261219/README.md)核对普通与 beta 的工具归属、程序回填、结构化回答与游标。依赖独立客户端 | 离线复查约 1 分钟 |
| [#880 Responses 中断工具回执](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/880) | A07、A12、Q01。[620 组 L1 对照](evidence/serve-interrupted-call-20261219/README.md)核对失败、截断、取消查回及游标。依赖独立客户端 | 离线复查约 1 分钟 |
| [#882 Responses 失败前的已见消息](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/882) | A07、A12、Q01。[500 组 L1 对照](evidence/serve-failed-messages-20261219/README.md)覆盖连续读、数字续读和按 ID 查回。依赖独立客户端 | 离线复查约 1 分钟 |
| [#884 MCP 审批和结果](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/884) | A07、A11、A12、Q01。[1,440 组 L1 对照](evidence/serve-mcp-interrupted-20261219/README.md)覆盖同意、拒绝、失败、取消和部分参数。独立客户端可用 | 离线复查约 1 分钟 |
| [#886 托管检索和执行记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/886) | A07、A08、A11、A12、Q01。[1,620 组 L1 对照](evidence/serve-mcp-interrupted-20261219/README.md)核对已见结果和游标，与 #884 共用读取器和取包渠道 | 离线复查约 1 分钟 |
| [#887 两轮项目查询](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/887) | A07、A12、Q01。[同步 Python 示例 L1](evidence/serve-project-lookup-client-20261219/README.md)核对单次请求、断线续读及实际取包路径。需完整源码，独立包可提供读取器，设备内旧版缺少跳转保护 | 离线复查约 1 分钟 |
| [#889 项目查询的回归选择](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/889) | A07、A12、Q01。[L1 选择器](ENGINEERING_GOVERNANCE.md#项目资料查询的回归选择)覆盖读取器、只读对账、项目资料和固定样本。四个真实变更复核选项，三套离线测试按需执行 | 本地复查约 1 分钟 |
| [#891 Responses 历史引用](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/891) | A01、A07、A08、A12、Q01。[L1 五个入口](evidence/serve-history-citations-20261219/README.md)核对六版 SDK 读回再提交、文本引用范围及多代理结果。需完整源码和配套校验器 | 离线复查约 1 分钟 |
| [#893 条目 ID](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/893) 和 [#894 多代理文本](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/894) | A01、A07、A08、A12、Q01。[L1 五个入口与六版 SDK](evidence/serve-history-item-ids-20261219/README.md)核对批内身份、历史引用、分数与返回字段。需同版源码和声明 | 离线复查约 1 分钟 |
| [#896 已存函数结果与续聊](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/896) | A01、A07、A08、A12、Q01。[L1 原记录核对](evidence/serve-projected-results-20261219/README.md)覆盖五个本地入口、原生保存与计数准备、六版 SDK。依赖同版源码和同一所有者的原记录 | 离线复查约 1 分钟 |
| [#898 断线查回已存工具结果](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/898) | A07、A08、A12、Q01。[L1 六版 SDK 对照](evidence/serve-original-result-recovery-20261219/README.md)按原记录核对会话追加回执。依赖独立客户端和同一所有者的原结果 | 离线复查约 1 分钟 |
| [#900 查回审批和自定义结果](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/900) | A07、A08、A11、A12、Q01。[L1 同一独立包](evidence/serve-original-result-recovery-20261219/README.md)核对审批决定、请求和工具条目。依赖调用方保留的会话公开页 | 离线复查约 1 分钟 |
| [#901 中断后的结构化输出](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/901) | A01、A07、A12、Q01。[L1 六版 SDK 与 L2 两轮查询恢复](evidence/serve-structured-phase-20261219/README.md)区分过程更新、最终回答、工具与失败。用当前独立包，示例另取配套源码 | 离线复查约 1 分钟 |
| [#903 复用带阶段的历史消息](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/903) | A01、A07、A08、A12、Q01。[L1 声明与 L2 原生写入、重开及请求准备](evidence/serve-history-phases-20261219/README.md)。需新版服务源码。rev794 的合法历史优先用 ID 引用，设备交付随综合发行 | 离线复查约 1 分钟 |
| [#905 带图历史重用](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/905) | A01、A07、A08、A12、Q01。[L1 六版 SDK 和 L2 四种角色的 PNG 续聊](evidence/serve-history-attachments-20261220/README.md)已验。依赖启用媒体的新版服务，rev794 保持原状。回退到本项前源码 | 离线复查约 1 分钟 |
| [#906 服务销毁时的 CUDA 分配](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/906) | R08、Q02。[L2 归约缓冲复用](evidence/serve-scheduler-argmax-20261220/README.md)已验分配失败、扩容、图重放及单槽业务排空。依赖新版服务源码，随综合发行交付。回退到本项前源码，独立于 #865 | 实机租约约 36 秒，离线复查约 1 分钟 |
| [#909 文件历史续聊](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/909) | A01、A07、A08、A12、Q01。[六版 SDK 与 L2 文件快照](evidence/serve-file-history-20261220/README.md)已验。真实文档和图片依赖同一所有者、可用源文件或已有快照。单页 PDF 验至主机组装。回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#911 视频历史续聊](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/911) | A01、A07、A08、A12、Q01。[L1 六版 SDK 和 L2 视频历史](evidence/serve-video-history-20261220/README.md)验证四种角色、原条目、引用、同会话及原输入位置。依赖启用媒体的新版源码。设备随综合发行，回退本项前源码 | 离线复查约 1 分钟 |
| [#913 类型化结果与视频回填](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/913) | A01、A07、A08、A12、Q01。[L1 六版 SDK 与 L2 视频回填](evidence/serve-tool-video-20261220/README.md)已验缺失结果的原调用位置、版本及颜色、断线续读。依赖原调用和启用媒体的新版源码。回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#914 MCP 与视频续答](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/914) | A07、A08、A11、Q01。[L1 公开输入与 L2 原生续答](evidence/serve-mcp-video-20261220/README.md)已验证目录重开、本地工具发现后的两次预检及复制内部帧的拒绝。依赖新版媒体处理，回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#917 程序化回填定位](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/917) | A01、A07、A08、A11、A12、Q01。[L1 原字段与 L2 重开](evidence/serve-program-input-20261220/README.md)已验类型错误、调用归属与拒绝后续答。依赖原程序及本地存储，回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#918 程序子调用的视频结果](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/918) | A07、A08、A11、Q01。[L1 公开输入和 L2 程序回填](evidence/serve-program-child-video-20261220/README.md)已验两条分支和恢复，依赖已存回答、冻结文件和程序进程。回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#920 无存储视频历史](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/920) | A07、A08、A11、A12、Q01。[L1 归属及 L2 完整重交](evidence/serve-program-inline-replay-20261220/README.md)已核对原始内联视频、计数、执行及错配，依赖 #918 与原始文件。回退本项前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#923 新文件与内联历史](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/923) | A07、A08、A11、Q01。[L2 同租户文件回填](evidence/serve-program-inline-replay-20261220/README.md)已核对共享预算、错误顺序、跨客户和捕获异常。依赖 #920 和本机对象存储。回退同批前源码，设备随综合发行 | 离线复查约 1 分钟 |
| [#924 程序读取表格后续答](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/924) | A07、A08、A11、A12、Q01。[L2 表格摘要与恢复](evidence/serve-program-sheets-20261220/README.md)已验已存回答和前台重交、输入计数、错配及重开。依赖 #922、原文件和摘要模型。回退本项前源码，设备随综合发行 | 租约合计约 174 秒，离线复查约 1 分钟 |
| [#926 未存表格转入后台](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/926) | A07、A08、A11、A12、Q01。依赖 #925、后台队列和额度控制。[L2 受理、重开、取消、满载与计费](evidence/serve-program-background-20261220/README.md)已验。回退前先排空此类任务，保留已存状态 | 两次租约合计约 120 秒，离线复查约 1 分钟 |
| [#928 Batch 重交未存表格](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/928) | A07、A08、A09、A11、A12、Q01。依赖冻结输入、原行身份和 Batch 预算。[L2 执行与恢复](evidence/serve-program-batch-20261220/README.md)已验五行、重开、模板与读取超时。仅在批次与后台任务排空后回退 | 三次租约合计约 238 秒，离线复查约 1 分钟 |
| [#931 Batch 动态限额](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/931) | A07、A08、A09、R08、Q01。依赖原行、策略与额度计量。[L2 两次策略切换](evidence/serve-batch-policy-20261220/README.md)已验。排空后可回退至 #929 | 独占约 33 秒，离线复查约 1 分钟 |
| [#933 托管启动时恢复额度](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/933) | A08、A09、R08、Q01。[L2 旧后台任务接管](evidence/serve-batch-policy-20261220/README.md#托管启动接管旧队列)核对一次准入、90 token 结算。依赖旧状态和私有控制器，排空后保留原账再回退 | 最终独占约 33 秒，离线复核约 1 分钟 |
| [#930 重交 CSV 时回填新上传文件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/930) | A07、A08、A09、A11、A12、Q01。依赖 #929 与原生文件快照。[L1 归属和 L2 删除、重开及前后台续答](evidence/serve-batch-files-20261220/README.md)已验。排空后可回退至 #932 | 最终独占约 92 秒，离线复核约 1 分钟 |
| [#934 新网址和文档快捷方式](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/934) | A07、A08、A09、A11、Q01。依赖 #935 和受控来源。[L1 调用归属、L2 重开后下载与策略拒绝](evidence/serve-batch-network-20261220/README.md)已验。排空后回退至 #935 | 最终短验约 2 分钟，离线复核约 1 分钟 |
| [#936 异步 Python 与 Node 断线](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/936) | A07、A08、A12、Q01。[原键查回、序号零续读和取消计量 L2](evidence/serve-beta-async-20261220/README.md)已验。依赖当前独立包和 rev794，回退只涉及证据和文档 | 实际 GPU 租约约 60 秒 |
| [#938 beta 两轮项目查询](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/938) | A07、A08、A12、Q01。依赖 #887 和 #936。[L1 选择器与 L2 真实项目查询](evidence/serve-project-beta-20261220/README.md)已验。回退前保留可读源码与操作目录 | 实际租约约 48 秒 |
| [#941 语音续聊的拒答引用](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/941) | A01、A08、A12、Q01。依赖同客户未过期的语音 ID。[L1 引用及 L2 原生语音、续聊与查回](evidence/serve-audio-refusal-citations-20261220/README.md)已验。服务源码可用，随综合发行换包。回退到 #940 | 实际租约约 60 秒 |
| [#862 贡献、独立审查与交接](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/862) | [L1 已合入](../CONTRIBUTING.md)，已随 #863 核对独立审查、交接和交付渠道 | 首轮完成 |
| [#863 Responses beta 断线恢复](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/863) | A07、A08、A12、Q01。[Python 同步 L2 已验](evidence/serve-beta-live-20261219/README.md)，须使用对应独立客户端。其他组合按原证据 | 实际 GPU 租约约 43 秒 |
| [#864 单次写入](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/864) | A07、A08、A12、Q01。[L1 已核对 20 个方法与六版 SDK](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)。上传创建回执仍待综合发行 | 首轮完成，复查约 1 分钟 |
| [#870 上传取消后查回](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/870) | [六版 SDK 与原生存储 L2](evidence/serve-upload-cancel-lookup-20261219/README.md)已验。依赖新版入口和引擎，双包在综合发行核验 | 两轮租约合计约 11 秒，未加载模型 |
| [#865 整服务内存上限](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/865) | R08。[前置检查](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)发现本机缺少驱动按组设置限额的接口。平台提供候选后再核实覆盖并做 L2 | 静态复查约 1 分钟，候选甄别约半天，总工期待定 |

不等待 L3 才开始独立任务。R07 维持暂缓，长稳实跑由用户安排。35B-A3B 适配继续暂缓。

适用部署为一台 Thor 上的原生 LLM 服务，覆盖内网客户端使用原生 TLS、
Chat 或 Responses、JSON 或 SSE、工具回填，以及在已验配置下的停止、恢复和回退。
原生服务可以独立运行。客户需要外部入口时可接自己的网关。

## 当前有限队列

**现有部署**　rev794 的原生 TLS、独立密钥、Chat、Responses 和工具回填可用。需要 Chat 历史标识或条件读写，或需要查回文件、上传会话和分片创建结果时，须等到下次综合发行完成相应的存储验收。使用 rev794 时每次生成分配新的完成 ID。删除会话、删除会话条目、[Agent 会话与工件删除、工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)及[写入 Agent 会话](evidence/serve-agent-session-retry-20261218/README.md)须关闭 SDK 与代理的自动重试。[另 40 项应用写入](evidence/serve-application-write-guard-20261218/README.md)也有相同限制。[向量库、文件关联和批次创建](evidence/serve-vector-write-retry-20261218/README.md)也须关闭自动重试。[技能和容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)同样适用。[会话、通话与资源写入](evidence/serve-session-write-retry-20261218/README.md)同样适用。[ChatKit 浏览器与直接上传](evidence/serve-chatkit-browser-retry-20261218/README.md)也须关闭写重试。依赖这些新保护的部署需等待下次综合发行。

**断线处理**　[SDK 兼容索引](evidence/serve-sdk-beta-recovery-20261219/sdk.csv)按方法、完整路径和版本关联[3,704 条恢复记录](evidence/serve-sdk-beta-recovery-20261219/matrix.csv)。保留前 2,774 条，新增 930 条离线观测。20 个方法仅验证了单次发送。见[单次写入](SDK_METHOD_COMPATIBILITY.md#单次写入)和[续读说明](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。

**当前独立客户端**　[新包](evidence/serve-structured-phase-20261219/README.md) `259d2e7fea06` 区分过程更新与结构化回答，
可按原记录[核对会话追加回执](evidence/serve-original-result-recovery-20261219/README.md)，
保留[中断前后的 MCP 与托管工具结果核对](evidence/serve-mcp-interrupted-20261219/README.md)、
保留[失败前已见消息](evidence/serve-failed-messages-20261219/README.md)、
[中断工具回执](evidence/serve-interrupted-call-20261219/README.md)、[进度断点续流检查](evidence/serve-responses-progress-20261219/README.md)与 [Chat 工具名称绑定](evidence/serve-chat-tool-name-20261219/README.md)。
沿用[上版 Responses](evidence/serve-sdk-beta-recovery-20261219/README.md) 的 beta 查回、按 ID 查询、单次取消和按游标续流。
单次写入助手另取同提交源码。六版 SDK 通过 L1，未改动设备 rev794 或主备包。本地核验包摘要约 1 分钟。

**先选交付路径**　已登记的能力见[可部署范围](#已登记版本与使用限制)。
需要独立客户端时，按[交接记录](#已核验的源码与独立客户端)选择版本。
需要更新预构建主备包时，安排[一次综合发行](#验收依赖与排期)。
下表列出各自的外部条件。没有共同的串行前置步骤。

除下表七项外，[总任务表](serve-master-goals-v2.json)的 `remaining_required` 还保留了协议与客户端组合。其中 A01 仍需核对其他嵌套消息和运行时投影，A07、A08、A11、A12 保留内建工具、持久化和客户端故障组合。可独立复现的字段差异按 L1 处理，涉及执行、存储和恢复的组合按 L2。它们不阻塞当前已验部署。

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

### 本组交付与下一次发行

[Evals 独立读取器](evidence/serve-eval-model-usage-20261218/README.md) `20f793f7d67a` 会拒绝模型用量不一致、重复计量、未知运行或评分状态及非法评分类型。六版 SDK 的 2,310 组对照修正 784 次误收，1,380 次合法返回保持原值。可配合 rev794 使用，设备主备包与 Chat、Responses 独立包均未变。按文件清单核验约 1 分钟，无需等待下次综合发行。

[Batch 单次查回](evidence/serve-sdk-batch-receipts-20261218/README.md)可配合 rev794 使用。Python 同步、异步及 Node 客户端用原键和原请求核对当前任务。六版 SDK 的 1,150 组新旧对照中，390 次异常回执误收已修正。已完成 L1，按仓库单文件更新即可。设备包与 Chat、Responses 独立包未变。使用前核验[服务能力与操作键](SERVE_ACCESS.md#batch-提交查询与丢失响应恢复)和文件摘要，约 1 分钟，无需等待综合发行。

[音频来源与首条音轨](evidence/serve-audio-source-routing-20261218/README.md)通过 L2。带 ID3 的 FLAC 和 AAC 现按实际编码解码。无音轨的 MP4、WebM 和 MKV 返回 400。两条音轨中首条为 FLAC 时可保留原语音。rev794 仍需提供无前置标签的录音，事先确认视频有音轨，并避开 Matroska 和 Ogg 中的 FLAC。下次综合发行在现有语音检查内复核两包的转录、拒绝与读回，预计增加 2 至 3 分钟。

[向量入库的分词后复查](evidence/serve-vector-ingestion-recheck-20261218/README.md)通过 L2。余量在准备期间跌破要求时，任务等待且模型计费为零。同一客户仍可使用 Chat，恢复后原任务只执行一次。rev794 仍应避开低余量时段导入。下次综合发行在原入库压力项内增加分词后等待和取消，预留约 2 分钟。整服务物理内存硬上限仍待证明。

[向量内容与检索](evidence/serve-vector-search-memory-20261218/README.md)通过 L2。低余量下，三次大读取在调用模型前返回 503，过滤无匹配仍成功，另一客户的 Chat 回答 42。恢复后内容和命中结果逐字节一致。rev794 仍需限制语料规模和同时检索数。下次综合发行合并复核压力拒绝、Chat 连续性与恢复，预留约 5 分钟。整服务物理内存硬上限仍待证明。

[向量库分页与索引](evidence/serve-vector-page-memory-20261218/README.md)已通过 L2 短验。低余量时三类大页返回 503，小页和 Chat 可用。新索引等待余量恢复后只执行一次，读回的内容与发行回执一致。rev794 仍需控制分页量并避开内存紧张时段导入。下次综合发行复核对象与分页两层拒绝、等待、取消和原任务单次恢复，预留约 5 分钟。本项不覆盖整机物理内存硬上限。

[公开条目与输入分页](evidence/serve-response-media-views-20261218/README.md)允许消息图片地址明确隐藏，拒绝缺失或冲突来源。游标须对应首尾项，页内 ID 唯一。查询最多 100 条，追加回执最多 20 条且没有下一页。L1 复用了前一轮 TLS 回包。配套使用本版 schema 与项目 Validator。设备 rev794 未变。

[Responses 与会话输入](evidence/serve-response-media-sources-20261218/README.md)已修复 8 种图片或文件来源误收。五个请求入口的预检与原生会话写入一致。实机确认错误批次没有写入首项，图片地址默认隐藏，按引用读取的发行号与另一租户的 Chat 均为 794。rev794 仍需客户端在写入前核对来源。下次综合发行并入存储检查，复核批量拒绝、隐藏字段与引用，预计增加 5 分钟。

[Chat 视觉输入与预检](evidence/serve-chat-visual-inputs-20261218/README.md)已在请求前核对图片和帧来源。图片与视频带缓存断点时须显式写出分段类型，文本仍可省略。已存消息的原始分段遵守同一约束。已完成 L1。配套使用同版 schema 和扩展校验器即可。实际解码、像素及网络策略仍由服务端检查。设备 rev794 不变。

[SDK 专用方法](evidence/serve-sdk-session-resources-20261218/README.md)在 660 个写操作与版本组合中覆盖索引声明的全部 479 个专用入口。另 133 个仅有通用方法，48 个属于索引外扩展。本次 L1 复用实机回包，新增断线重试 197 组、带键查回 250 组，另有 32 次本机入口转发。127 组回放与原探针的正文或 Beta 不同，单独标记。保留不同来源的验证边界。rev794 继续关闭自动写重试和跳转。后续核对流式和故障组合，本次无需发行。

[ChatKit 浏览器](evidence/serve-chatkit-browser-retry-20261218/README.md)对 12 类写操作和直接上传拦截带计数的重试，三类读取和转写保持原行为。六版 SDK 的 20 次真实丢包未重复写入。旧请求没有覆盖新标题。流式回答与分页读回均为 794。rev794 使用方须关闭写重试与自动跳转。下次综合发行随同会话签发核对浏览器更新、上传、会话撤销和回退，预计增加 5 分钟。

[会话与资源的 28 个写操作](evidence/serve-session-write-retry-20261218/README.md)已补上 SDK 重试保护。一次模型启动、41 次 TLS 请求中，ChatKit 会话与 Realtime 凭据首次签发后模拟断线，两次重试均以 409 停止。取消、读取和另一租户的 Chat 正常。rev794 尚未包含这组保护，仍需关闭写重试与自动跳转。下次综合发行在同版入口与主备包上核对签发、取消和回退，预计增加 5 至 10 分钟。

[已存 Chat 图片与视频帧](evidence/serve-stored-visual-sources-20261218/README.md)在分页读取和整轮恢复时使用相同的来源规则。四版 Python SDK 的 232 次读取中，48 次合法内容保持不变，184 次原先误收的异常被拒绝。使用同版仓库的分页助手、schema 和扩展校验器即可，无需设备发行。已完成 L1，实际解码及网络策略仍由服务端检查。

[单次写入助手](evidence/serve-sdk-single-write-20261218/README.md)可直接配合 rev794。六版 SDK 只关闭重试时，120 组跳转均重复发送，计数仍为 0。使用助手后 720 组均只发送一次。每个写操作使用新副本，代理也须关闭重发。断线后先核对原操作结果。按[单次写入用法](SDK_METHOD_COMPATIBILITY.md#单次写入)取用单文件即可，L1 已通过，无需等待设备发行。原键查回等服务能力仍按对应版本核对。

[技能、容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)在暂存数据或改变状态前拦截带正数计数的重试。首次写入成功后模拟断线，六版 SDK 的 100 组重试均在 409 后停止，迟到的更新和删除保留了默认版本 2。rev794 对这 10 个操作须关闭 SDK 和代理自动重试。下次综合发行随已有存储检查核对两包与同版入口的版本保留、迟到删除、文件创建回执及回退。预计增加 5 至 10 分钟，无需单独发行。

[向量库写入](evidence/serve-vector-write-retry-20261218/README.md)在创建、更新和删除库，挂接、修改和解绑文件及新建批次时识别自动重试。重挂同一文件后，迟到的删除收到 409，新属性和检索内容保留。搜索和批次取消维持原行为。rev794 对这 7 个操作须关闭 SDK 和代理自动重试。下次综合发行在既有存储窗口核对两包与同版入口的重挂、迟到删除、检索和回退。预计增加 5 至 10 分钟，不单独发行。

[40 个应用写操作](evidence/serve-application-write-guard-20261218/README.md)在身份和 Beta 校验后、业务执行前拒绝带正数计数的重试，覆盖自动化、凭据、Webhook、提示词、Assistants 和工具结果等操作。一次正常 GPU 租约、51 条原生 TLS 请求通过。迟到更新和删除没有影响新线程状态，正常 Chat 回答 794。设备 rev794 对这些操作须关闭 SDK 和代理自动重试。只有同版入口与引擎一起更新后才有新保护。下次综合发行随既有应用检查抽查线程新修订、自动化触发、Webhook 轮换及回退。只依赖同版候选主备和入口，预计增加 5 至 10 分钟。

[Agent 会话删除和工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)通过 Thor 主机 L2。六版 SDK 经原生 TLS 完成 40 组重试。10 次预热取回原 ID，30 次迟到的删除或写入被拒绝，原会话、工件和文件仍可读取。rev794 未登记本组保护。删除 Agent 会话或工件、预热环境和写入工作区时须关闭 SDK 及代理自动重试。在下次综合发行的 Agent 检查中，两包分别核对预热回执、文件写入、两种删除和主动操作。只依赖候选主备包和同版入口，预计增加 5 至 10 分钟，无需独立发行。

[可选网关写入请求头](evidence/serve-gateway-write-headers-20261218/README.md)已补齐文件、上传、Batch、Evals 和三种删除操作的转发。33 组 CPU 实测中，旧模板 15 组漏传，修正后均与主线原生入口一致。使用项目生成的独立或受管理 nginx 配置时，需要用同版模板重新生成。自有网关保留请求的 `Idempotency-Key` 和 `X-Stainless-Retry-Count`、原始查询串及响应的 `X-Should-Retry`。原生部署无需 nginx。rev794 和既有配置保持原样，旧引擎的写入限制仍适用。

[Agent 会话写入重试](evidence/serve-agent-session-retry-20261218/README.md)通过源码 L2。原生入口已转发重试计数。创建和更新遇到自动重试返回 409，事件只能凭相同会话、相同键和相同内容的成功回执确认。取消回执只指向原轮次。保留首次网关漏传导致重复创建的失败记录。修复后以相同引擎完成 25 次 TLS 请求，单轮只有一次工具回填，回答为 794。下次 L3 将引擎和入口成对更新，主备各核对三条写入、一次工具回填和一次迟到取消。依赖封装后的两包，预计共 10 至 15 分钟，随存储检查执行。其他开发可并行。

**会话与会话条目删除**　[会话删除重试保护](evidence/serve-conversation-delete-retry-20261218/README.md)通过源码 L2。两次迟到的 DELETE 均收到 409，重新加入的工具结果和更新后的会话仍可读取。模型据此回答了实际发行号 794。下次 L3 并入既有 15 至 30 分钟存储检查。入口和引擎同步更新后，在两包上核对重试计数、禁止重试响应头、工具回填、新会话修订、主动删除和回退。无需独立发行。

**首次读取**　合入已有 15 至 30 分钟的 L3 存储检查。两包各自核对创建与查回的标识透传、旧标识的首次 GET 拒绝、旧记录和回退。依赖引擎、入口、客户端配套及明确部署需求。未单独安排发行。

**已存 Chat 存储格式**　[已存 Chat 存储交接预演](evidence/serve-chat-store-handoff-20261217/README.md)通过 L1。分别链接 rev794 主包、新源码和回退包的原生库，完成升级、回退、再升级共 38 次操作。回退包的普通元数据更新保留了新记录的标识，重新升级后查回历史回执未覆盖该更新。rev794 仍不支持历史条件，需保持 ID 唯一。设备保持停止，两包未替换。下一次有部署需求时，在下述同一存储窗口验收新主备包和网络入口。

**首个请求与延迟写入**　[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。首次读取前如无可信标识，仍需核实业务归属。下次 L3 在下述 15 至 30 分钟的同一存储窗口核对两包的查询透传、详情与第一页一致性、延迟删除和回退。无需独立发行。

**删除重试与同名重建**　[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。已登记 rev794 的主备包保持停止，仍需使用唯一 ID。下次 L3 在同一存储窗口核对两包的删除计数、拒绝重试和读回，与下述 15 至 30 分钟合并安排。无需单列启动。

**需要复用完成 ID 的部署**　需同时更新引擎、透传 `X-Q4T-Chat-History` 的网关以及[严格读取端](evidence/serve-chat-incarnation-20261217/README.md)。下一次 L3 在已有存储窗口内预留 15 至 30 分钟，核对主备两包的旧记录读取、同名重建和回退。使用唯一 ID 的部署和其他研发可独立推进。

[已存 Chat 的可选缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)已完成 L1，独立包可直接使用。下次随服务分发时复核装包摘要。

| 工作 | 级别与验收边界 | 依赖与预计时间 |
|---|---|---|
| 文件、上传会话及分片的写入恢复 | [L2 源码通过](evidence/serve-file-recovery-20261217/README.md)，已验证真实 TLS 入口、冲突和按客户隔离 | 仅在需要部署此能力时，随下次 L3 合批。[同版预演](evidence/serve-file-receipt-handoff-20261217/README.md)已通过。复用三次启动，增量 33 条请求，预留 15 至 30 分钟复核跨包查回、冲突及回退，计入下述总窗口 |
| Responses 查回与流式恢复时核对推理及截断选项 | [L1 通过](evidence/serve-reasoning-receipt-20261217/README.md)，独立包可直接使用 | 沿用已核验的双包回包，未占用设备。若需随服务分发，留到下次合批 |
| 已存 Chat 消息的角色与内容分段 | [L1 通过](evidence/serve-stored-message-roles-20261217/README.md)，应用文档、OpenAPI 与 Python 分页助手共用校验 | 仓库内的助手与校验器须同版，无设备升级依赖。其他嵌套字段和持久化组合保留在 A01、A08、A12 |
| 文件列表在内存余量受限时的读取 | [L2 源码](evidence/serve-file-list-memory-20261217/README.md)及 [L1 客户端](evidence/serve-file-page-recovery-20261217/README.md)通过 | 小页读取和缩页恢复需要更新引擎。合批时与其他压力场景共用 15 至 30 分钟 |
| 文件交接与回退 | [两版源码 L1](evidence/serve-file-source-handoff-20261217/README.md)通过，验证两次交接和跨页读取 | 仅真实主备包资格仍依赖 L3。沿用已有三次启动，不再另开窗口 |
| 已存 Chat 的传输额度 | [L1 通过](evidence/serve-sync-stored-budget-20261217/README.md)，同步、异步分别限制成功历史的正文和重编码总量 | 同版仓库助手可直接使用，不依赖服务重新发行 |
| 下次综合发行 | L3，合并保护、阶段 CI、双包资格、设备交接 | 尚未排期。实际需要更新预构建部署时合批，按本轮规模预留 2 至 3 小时 |

独立客户端验证可复用已核验的服务回包。只有修改服务执行、状态或资源管理的验收需要对应的实机场景。上表七项各自等待的条件互相独立。

## 已登记版本与使用限制

**可部署范围**　rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包均支持写入结果查回、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

原生 TLS、独立密钥、Chat、Responses、工具回填与同机回退可用。rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。Python 可用 `client.with_options(max_retries=0)`，Node 可用 `client.withOptions({maxRetries: 0})`。任何版本遇到中断或 `409 stored_write_outcome_unknown` 都要先按原租户读取当前状态，协调并发写入后再决定是否发起新删除。

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。下一次综合发行未排期。

231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

## 已核验的源码与独立客户端

**会话引用检查**　独立包 `01ffa746ff19` 统一检查[会话引用回执的 29 类公开条目](evidence/serve-conversation-public-shapes-20261218/README.md)，包括内建工具、消息标注和推理记录的嵌套字段。六版 SDK 的 6,200 组对照修正 2,110 次误收，494 项针对性测试通过。保留可扩展的工具参数、媒体脱敏和调用绑定。可配合 rev794 使用，设备包未替换。核验包摘要约 1 分钟。

**会话工具与审批回执**　独立包 `878d1ee655ef` 的[会话追加查回](evidence/serve-conversation-tool-receipts-20261218/README.md)会拒绝直接调用与结果串配、重复答复及 MCP 审批标识不一致。六版 SDK 的 1,520 组对照修正 480 次误收，488 项针对性测试通过。允许只归档结果或先给出显式结果。查回成功不授予工具执行权限。可配合 rev794 使用，设备包未替换。核验包摘要约 1 分钟。

**Chat 音频来源**　独立包 `175179841a66` 的 [Chat 读取器](evidence/serve-audio-source-routing-20261218/README.md)核对标签后的音频格式，拒绝将 AAC 或 FLAC 当作 MP3。六版 SDK 的 200 组对照中，120 次误收已修正。可以独立更新读取器。实际解码仍依赖服务端。核验包摘要约 1 分钟。

[Chat 图片与 PDF 的共享预算](evidence/serve-chat-history-media-budgets-20261218/README.md)已通过 L1。显式声明的内联图片和 PDF 按原始字节计入同一个 50,000,000 字节上限。视频展开的展示帧不会重复计入。99 次判定均与原生来源检查一致，修复 44 次误收，113 项回归通过。更新仓库内配套校验器即可，独立包和 rev794 不变。远程地址、文件 ID 的实际字节数与部署方收紧的额度仍由服务端检查。可独立取用，复核单份回执约 1 分钟。

**Assistants 文件标注**　独立包 `c27d2eaf93ed` 的 [Assistants 流式读取器](evidence/serve-assistant-file-integrity-20261218/README.md)会拒绝普通正文冒充文件引用、无效文件 ID 和重复标注。六版 SDK 的 210 组对照修正 130 次误收，590 次历史回放结果一致，484 项测试通过。旧式空标注必须紧接对应文件标记。允许同一文件在不同位置出现。可配合 rev794 使用，设备包未替换。核验包摘要约 1 分钟。

**Responses 文件检索**　独立包 `d2d0161eb736` 的 [Responses 文件检索](evidence/serve-file-search-identity-20261218/README.md)会拒绝无效文件 ID，以及同一响应内对同一文件的冲突命名。六版 SDK 的 156 组对照修复 72 次误收，480 项回归通过。隐藏结果时仍核对标记和名称。核查引用是否来自先前命中需要选择 `file_search_call.results`。可配合 rev794 使用，设备包未替换。核验包摘要约 1 分钟。

**Chat 历史引用**　独立包 `9dadaf19ed9e` 的 [Chat 历史引用](evidence/serve-chat-citation-history-20261218/README.md)按整包预算校验。生成结果仍限每条消息 4,096 条引用。原生 Chat 和预检各 16 组，客户端新旧包 32 组对照，358 项针对性回归通过。Node 发送前也计入对象键、预检外层和恢复标记。请求总计最多 65,536 个 JSON 键和值。rev794 设备包未替换。

**Chat 元数据回执**　独立包 `ffe175d965f1` 的 [Chat 元数据写入查回](evidence/serve-sdk-chat-receipts-20261218/README.md)复用普通 Chat 读取规则，检查每个选择项、消息、工具调用、结束原因和用量，并保留原回复顺序。六版 SDK 共 570 组离线对照，修复 380 次误收。823 项客户端与合同回归通过。保留完整解包目录。协议错误时原写入可能已生效，保留原键核对目标，不自动补写。可独立配合 rev794，设备随包客户端未改。

**会话引用查回**　独立包 `ade4bd532cc4` 的 [会话追加查回](evidence/serve-sdk-reference-receipts-20261218/README.md)核对引用条目的必填字段、消息、媒体与工具结果。ID 相同但回包残缺时，Python 和 Node 均报告协议错误。六版 SDK 共 530 组离线对照，修复 310 次误收。每次只发送一条查回请求。474 项局部回归通过。首次写入可能已生效。保留原键并检查会话状态，不自动补写。可独立配合 rev794，设备随包客户端未改。

**查回重定向保护**　独立包 `5cd82af47d1f` 的 [Responses 查询、后台取消、会话和 Chat 元数据查回](evidence/serve-sdk-replay-redirects-20261218/README.md)遇到 HTTP 重定向时在首次响应后停止。同版仓库的 Evals 写入查回也有这项保护。481 项 L1 回归和 792 组 SDK 对照通过。120 组正常调用保持成功，600 组跳转未重发，72 组 Node 配置在发送前被拒绝。可独立交付。

[文件与已存 Chat 分页](evidence/serve-sdk-page-targets-20261218/README.md)在收到跳转后停止，并在发出请求前拒绝会改变目标的默认配置。普通 Chat 读取保留原重试设置。67 项 L1 回归通过。190 组 SDK 对照保留 34 组正常请求，拦截 50 组跳转、106 组隐式配置。16 组普通重试和 444 组原有回放通过。用同版仓库助手即可，独立包 `5cd82af47d1f` 和设备 rev794 保持原状。

**Responses 的隐式参数检查**　独立包 `b428eaac668c` 对 [Responses 查回、读取和后台取消](evidence/serve-response-control-targets-20261218/README.md)检查 SDK 的隐式查询参数。Python 还会核对 HTTP 客户端给会话和 Chat 写入查回附加的参数。464 项 L1 回归和 304 组新旧包对照通过。82 组保留预期目标，222 组在发送前拒绝。可独立交付。

**条目错误**　[Responses 条目错误定位](evidence/serve-item-projection-20261218/README.md)通过 Thor 主机核对。非法工具调用 ID 和四种消息角色的空类型、空状态均指向出错字段。679 条类型向量和 51 组原生对照保持原有接受与拒绝结论，修正 9 处字段路径。六版 SDK 的 510 次内存回放通过。设备 rev794 保持停止，主备包仍返回旧错误路径。现有合并保护按 L2 核对原生处理器。随下次适用综合发行更新，不另排设备验证窗口。

**上一版控制响应检查**　独立包 `8965e0303fce` 在[查回会话和 Chat 写入](evidence/serve-client-control-receipts-20261218/README.md)前拦截 SDK 附加的查询参数。Python 客户端还会校验能力、配置、预检和取消确认的正文长度。668 项 L1 回归通过。40 次查回保留原路径，80 次目标变化在发送前被拒绝，另有 8 份替换传输的长度异常被拦截。可独立交付。

**条件元数据查回**　独立包 `bbd385eaf801` 可[按原条件查回 Chat 元数据写入](evidence/serve-chat-metadata-readback-20261217/README.md)。Python 和 Node 保留完整查询串，默认 Chat 读取也核对可见的响应长度。802 项 L1 回归和 97 组新旧包对照通过，复用实机回包，未启动模型。设备 rev794 保持停止，主备包不支持历史条件，仍须使用唯一完成 ID。客户端可以直接交付，需要条件写入的部署仍按同一 L3 存储窗口验收。

**上一版创建标识**　独立包 `0e46c62c7934` 提供 Python `with_history_id=True` 和 Node `withHistoryId: true`，按需返回回答和历史标识。[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。已登记 rev794 的主备包保持停止，仍须为每轮生成使用唯一完成 ID。独立包 L1 已完成。下表七项保留各自的启动条件。

**仓库内 Python SDK 助手**　[Python SDK 同步和异步助手](evidence/serve-sdk-stored-turn-20261217/README.md)支持 `restore_stored_turn` 和 `restore_stored_turn_async`。详情、消息页和缩页重试共用时间预算，核对原始输入后才返回回答。这两个入口随仓库源码交付，依赖服务端历史标识。独立包 `467bd399f2b6` 保持不变。已登记 rev794 保持停止，仍须使用唯一完成 ID。不增加单独发行或实机启动。

**上一版输入核对**　独立包 `467bd399f2b6` 在恢复整轮 Chat 时[核对调用方保存的原始输入](evidence/serve-stored-turn-inputs-20261217/README.md)。首次读取前发生同名重建时，能识别不同的提问、工具调用及结果。338 项 L1 回归通过，54 组离线对照保留 21 组合法恢复，拒绝旧包误收的 33 组。输入相同的两次生成仍需用已保存的历史标识区分。组合读取依赖新版服务。已登记 rev794 保持停止，继续使用唯一完成 ID。不增加发行批次或实机启动。

**组合读取与服务端条件**　独立包 `a83d51109b99` 的 Python `stored_turn` 和 Node `storedTurn` 可一次读取匹配的回答与输入。[核验记录](evidence/serve-chat-history-guard-20261217/README.md)含独立包 L1 和服务源码 L2。组合读取依赖新版服务的历史标识及条件查询。已登记 rev794 的主备包保持停止，继续使用唯一完成 ID。

**上一版分页校验**　独立包 `782f5967924e` 和仓库内的 Chat、Files 分页助手在交付页面或缩页重试前[检查响应长度](evidence/serve-page-framing-20261217/README.md)。636 组模拟传输对照中，保留 212 组合法读取，拒绝 256 组长度不符的成功页，168 组异常拒绝均未续读。沿用历史标识检查。Files 助手随仓库源码交付，独立包覆盖 Chat 和 Responses。无需等待设备发行。

**已存 Chat 的部署限制**　[同名重建保护](evidence/serve-chat-incarnation-20261217/README.md)已通过源码 L2。删除后用原 ID 再次生成，旧回执查回和过期写入均返回 409，元数据更新仍可正常续读。独立包 `5197bf4287eb` 和 Python SDK 助手按页核对历史标识。11 个入口全部拒绝旧版误收的拼接历史。已登记 rev794 保持停止，主备包未变。使用这两个包时请为每次生成分配新 ID。

**此前独立客户端**　独立包 `88881f8f77fe` 和仓库内的 Python SDK 助手可按需启用[已存 Chat 缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)。只有明确的分页内存拒绝才会缩小页长，最多五次，沿用上次成功的游标。361 项定向测试和 347 项回放通过，工具调用与结果跨页时仍可核对完整历史。默认行为不变。设备 rev794 保留原主备包。可独立交付，沿用前版 Responses 推理选项校验。

**文件写入重试的部署限制**　源码 L2 已通过。已登记 rev794 的主备包均不提供文件、上传会话和分片的创建回执，依赖此能力的部署需同时更新入口和引擎。[接入和回退](SERVE_ACCESS.md#文件和分片丢失响应后的查回)中列出了客户端操作。原有业务、其他源码验证和下表七项可独立推进。

**此前独立客户端**　独立客户端 `e553aeb73ebf` 在交出工具或推进游标前[核对推理、截断、采样、输出上限及指令](evidence/serve-reasoning-receipt-20261217/README.md)。423 项定向测试通过。六版 SDK 离线回放保留 120 次有效读取，拒绝旧版误收的 408 次异常读取。设备 rev794 仍随包提供 `4a8a30dfd0f3`。使用独立包时带上原请求。

**文件缩页前的等待**　仓库内的 [Files 分页助手](evidence/serve-files-retry-directives-20261217/README.md)缩页前检查等待指示和完整错误正文。服务要求等待 1 秒以内时按要求等待，指示冲突或等待更长则直接报告原错误。六版 SDK 的 306 项 L1 回放通过，原有 496 项结果一致。设备 rev794 和独立 Chat、Responses 包保持不变。

**文件页完整性**　仓库内的 [Files 助手](evidence/serve-files-complete-pages-20261217/README.md)在交出一页前核对完整响应、字节上限、UTF‑8 和重复字段。十个 Python 和 Node 入口通过 160 项传输检查，10,000 条长文件名大页均完整读取。原 336 项续读回归结果未变。L1 离线回放通过。已登记 rev794 和独立客户端包未变。

**跨版本交接**　已完成[两个 Files 源码版本间的交接与回退](evidence/serve-file-source-handoff-20261217/README.md)。在同一原生 TLS 入口下按 #801、#807、#801 的顺序重开已关闭的存储副本。41 条请求中 28 次成功、13 次按预期拒绝。保留 6 份创建回执，回退后 4 个文件均可分页读取，另一租户始终查到空页。L1 无模型夹具和 8 个反例通过。实际主备资格仍待下次综合发行，rev794 两包继续禁用文件写入回执重试。

**已存 Chat 的读取额度**　仓库内的[已存 Chat 同步读取](evidence/serve-sync-stored-budget-20261217/README.md)现在先验响应头，再按块累计正文。补齐空白字节绕过预算的问题。第二页超额时停止，恰好达到上限的完整历史仍可恢复。四版 Python SDK 共 40 组同步对照、48 个异步场景和 49 项合同通过。本次为 L1 离线验证。设备 rev794 和独立客户端包均保持原样。

**文件分页续读**　仓库内 [Files 续读助手](evidence/serve-file-page-recovery-20261217/README.md)可在明确的列表内存拒绝后缩小页长，保留原游标、排序和用途筛选。四版 Python 和两版 Node 共十个入口通过 336 项离线场景。六个异步入口在第二页请求中取消，均未发出第三次请求。本次为 L1 回放。按页缩小依赖 #807 的引擎错误码。设备 rev794 与独立客户端包未变。可从[接入示例](APPLICATION_SERVICE.md#文件列表自动缩页)使用源码，下一次合批时随存储压力窗口复核。

**文件小页读取**　主线旧实现读取一条文件也预留 32 MiB。[文件列表按返回记录申请内存](evidence/serve-file-list-memory-20261217/README.md)后，30 对新旧检查和 41 项原生测试通过。Thor 一次启动完成 50 条 TLS 请求。余量受限时整页返回 503，小页、筛选和下一页成功，另一租户的 Chat 回答 42。恢复后 40 条记录的整页字节相同。源码 L2 已通过。已登记 rev794 的主备包仍固定预留 32 MiB。整服务物理内存硬上限继续保留在 R08。需要此行为的部署依赖更新引擎。主备复核并入下次综合发行既有的存储压力窗口，共用 15 至 30 分钟。

**文件交接**　已完成[文件回执交接预演](evidence/serve-file-receipt-handoff-20261217/README.md)。同一版无模型服务分三次打开独立存储，33 条本机 TLS 请求中 20 次成功、13 次按预期拒绝。两组文件、上传和分片均按原 ID 查回。第一次完成的上传在再次打开后仍关闭，重复完成未新增文件。9 项离线检查通过。仅验证同版重开和脚本，rev794 两包仍不可启用此能力。

**异步读取**　仓库内 Python 助手支持[异步读取已存 Chat 输入](evidence/serve-async-stored-history-20261217/README.md)。四版 AsyncOpenAI 离线回放 48 个场景、72 次 GET，所有响应流均关闭一次。第二页取消后停止读取，同一客户端可重新恢复六条输入。跨页工具 ID 错配和累计超额均被拒绝。45 项 L1 合同通过，独立包 `e553aeb73ebf` 和设备 rev794 保持原样。

**已存 Chat 游标**　已存 Chat 完成列表与消息页的[共享校验器](evidence/serve-stored-page-cursors-20261217/README.md)核对首尾游标、空页和重复 ID。四版 Python SDK 的消息页对照保留 20 次合法读取，拒绝此前直接校验误收的 40 次异常读取。分页助手的判定及错误文本保持一致。L1 通过，无需重新部署。

**文件恢复矩阵**　新版[创建恢复矩阵](evidence/serve-file-recovery-matrix-20261217/README.md)保留 258 行 Chat 和 Responses 记录，增加 100 行文件、上传会话和分片组合。复用同步 Python 和 Node 的 78 次请求，新验四版异步 Python 的 52 次请求。30 组自动重试、30 组只查均保留原 ID，40 次拒绝均未触发额外重试。L1 无模型 TLS 合同通过。文件写入回执仍需升级入口与引擎，rev794 主备包保持原样。

**文件写入恢复**　文件、上传会话和分片支持[按原键查回](evidence/serve-file-recovery-20261217/README.md)。六版 SDK 在丢失成功回包后重试和显式查询共 54 次，保留 18 个原资源。另外 24 个冲突或缺回执调用均只发出一次请求。Thor 一次启动、41 条 TLS 请求，完成分片校验、Batch 和另一客户的在线 Chat，各只结算一次。源码 L2 已通过。已登记 rev794 的主备包均不提供这三项回执，依赖此能力的部署需同时更新入口和引擎。

**已存工具字段**　已存 Chat 的[共享校验器](evidence/serve-stored-tool-fields-20261217/README.md)现按角色检查调用字段、工具结果和旧式函数返回值，并拒绝同批重复 ID。四版 Python SDK 的单页对照保留 32 次合法读取，拒绝此前直接校验误收的 52 次异常读取。分页助手原有判定和错误文本保持一致。L1 通过，无需重新部署。

**带键查回**　新版[创建恢复矩阵](evidence/serve-chat-recovery-matrix-20261217/README.md)保留原 176 行，复用 12 组 Chat 带键重试，新增 70 次官方 SDK 显式查询回放。四版 Python 同步、异步和两版 Node 均只发一次请求。30 次正常完成、10 次返回工具、30 次按预期返回 409。L1 已通过，六项覆盖与反例检查均通过。无需升级设备。

下列条目保留各次核验时的设备版本和当时的待办。判断是否仍需单独部署，以[当前登记](#已登记版本与使用限制)和[三组实际装包核对](evidence/serve-combined-delivery-20261217/registration/conditions.json)为准。

**主备源码**　[独立回退源码预检](evidence/serve-rollback-sources-20261217/README.md)已核对 #792 合入点 `9d895dd79`。3 个 Evals 文件中的 6 处原有差异完整保留，新版阈值与回执修复同时进入两棵候选树。22 项工具测试通过。两组 CPU 进程双向查回均只保留一次运行。没有构建或切换正式包。设备仍为停止态 rev792。

**批处理提交**　[Batch 创建与路径前缀恢复](evidence/serve-batch-write-recovery-20261217/README.md)通过 L2。原生对照中 6 个请求从 5 次执行降为 1 次。首次实机 25 条 TLS 验证删文件后查回和 Evals 评分。修复配置前缀丢键后，另用 19 条 TLS 验证 Batch、Chat、Responses 和 Evals 查回。两轮都只计 1 次 Batch 用量。设备 rev792 未变。启用需同时更新引擎和入口，旧写入不补发回执。下一次综合发行共用 15 至 30 分钟的存储验证窗口，包含有前缀及无前缀主备查回、回退与旧包兼容。等待后端的三类 Batch 执行继续留在待办。

**评测写入**　[Evals 写入恢复](evidence/serve-eval-write-recovery-20261217/README.md)通过 Thor L2。创建评测、修改定义和提交运行可用原键查回当前资源。一次启动、28 条 TLS 请求中三次丢弃响应正文，最新名称保留，运行只评分一次。六版 SDK 离线回放 70 次查询通过。独立客户端可先更新。设备 rev792 主备都没有这组回执，正式启用需同步更新引擎与入口。独立包 `1feb7be08def` 保留旧服务分页。回执只保留 24 小时，未命中时仅做核对。主备和回退共用下一次综合发行的 15 至 30 分钟存储窗口。

**评测读取**　[Evals 查询内存](evidence/serve-eval-view-memory-20261217/README.md)通过 Thor L2。列表、详情和报告按所选数据累计申请共享预留。30 组原生对照和 15 项回归通过。一次启动、16 条 TLS 请求验证低余量下拒绝大读取、小页可用、另一租户 Chat 正常，恢复后记录一致。设备 rev792 尚未包含修复。R08 整服务物理内存硬上限仍待证明。预留随 HTTP 响应释放，依赖同版服务端。主备复核并入下一次综合发行的存储压力窗口，共用 15 至 30 分钟。

**评测分页**　[Evals 分页读取](evidence/serve-eval-page-identity-20261217/README.md)通过 L1。Python 同步、异步和 Node 在交出整页前拒绝重复记录、重复源行和其他运行的结果。六版 SDK 修复 178 次误收，既有评分的 228 次判定保持一致。独立包 `b0c15e5121c8` 可与现有服务搭配。设备 rev792 和回退包未变。Node 自定义网络层没有响应地址时请显式传入父资源 ID。独立核对约 10 分钟，随包复核并入下一次综合发行。

**存量记录**　[Evals 存量筛选](evidence/serve-eval-stored-filters-20261217/README.md)通过 Thor L2。非法样本上限和时间戳在查询前拒绝，Responses 的温度和 top_p 按原十进制值匹配。18 项主机回归、一次启动和 20 条原生 TLS 请求通过。已创建的快照保持原样，rev792 尚未包含修复。旧包调用方应预先检查整数边界，精确筛选需要新版服务端。与评分复核共用下一次综合发行的 15 至 30 分钟主备窗口。

**Evals**　[Evals 临界评分与恢复](evidence/serve-eval-pass-threshold-20261217/README.md)通过 Thor L2。Python、文本相似度和模型评分按原始十进制阈值比较。未提交的余弦分数恢复时复核，无需再次嵌入。22 项原生用例、一次启动和 20 条 TLS 请求通过。六版 SDK 离线核对详情和分页的 228 次判定均正确。独立 Evals 包已验证，rev792 仍用旧判定，已提交的历史评分保持原样。独立读取器可先使用。服务端改动并入下次综合发行，预计主备和待结算记录联验 15 至 30 分钟。普通 Chat 与 Responses 不依赖这项更新。

**压缩历史**　[压缩历史中的旧版 MCP 错误](evidence/serve-sealed-mcp-input-20261217/README.md)通过 L1。49 组输入在 8 个入口的 392 次判定与原生一致，修复 126 次误收和 28 次误拒。解析与持久化分别核对容量，密文真实性和执行权限仍由原生服务确认。独立包和设备 rev792 未变。同版仓库可直接使用，随包声明复核并入下次综合发行约 10 分钟的窗口。

**rev794 随包客户端**　独立包 `4a8a30dfd0f3` 加强[会话追加回执核对](evidence/serve-recovered-item-identity-20261217/README.md)。Python 同步、异步和 Node 检查调用归属、隐式配对、附件、审批决定、工具结果及按查询公开的字段。46 组原生写入和查回一致，106 组变造全部拒绝，修复旧版 103 组误收。六版 SDK 最终包 1,920 次模拟查询通过。L1 通过。服务端需声明写入回执能力。设备 rev792 和回退包未变。独立包核对约 10 分钟，随包复核并入下次综合发行。

**会话回填**　[会话批量回填与已存调用](evidence/serve-conversation-batch-results-20261217/README.md)通过 L1。已知原始约束和所需历史时，482 次判定与错误位置均与原生一致。仅有请求正文时，已存调用的原始约束、待处理历史和程序权限仍需服务端核实。独立客户端及设备 rev792 未变。使用同版仓库即可。随包声明共用下次综合发行约 10 分钟的复核窗口。

**函数回填值**　独立包 `c34a4616bf54` 更新 Python 共享数值比较。配套发送前校验器需从同版仓库使用。[Responses 函数回填值](evidence/serve-inline-output-values-20261217/README.md)按调用时的 `output_schema` 检查。工具更名或替换不改变旧调用的约束。145 个输入的 580 次判定与原生一致，修复 284 次误收，1,284 次原配对回归未变。L1 通过。设备 rev792 未变。独立包核对约 10 分钟，随包复核并入下次综合发行。

**四种写入回执**　独立包 `343a729e6835` 支持[按原操作键查回四种写入](evidence/serve-stored-write-client-20261217/README.md)。Python 同步、异步和 Node 可以找回会话创建、元数据更新、追加条目及已存 Chat 元数据更新的结果。六版 SDK 共 400 次模拟查询，每次仅发送一个带查询标记的 POST。L1 通过。依赖服务端声明写回执，设备 rev792 保持原状。独立包核对约 10 分钟，随包复核并入下次综合发行。

**对象读写余量**　[短对象的读取和写回执预留](evidence/serve-dense-object-reply-20261217/README.md)通过 Thor L2。密集小帧按展开量检查两份同时存活的 JSON，避免在无余量时提交事务。18 组读写对照、100 项原生回归通过。一次启动、12 条 TLS 请求验证低余量拒绝、另一租户正常使用和恢复后仅追加一次。设备 rev792 尚未包含此修复。R08 整服务物理内存硬上限仍待证明。依赖同版服务端，主备合并到下次综合发行的存储压力短验，预计共用 15 至 30 分钟。

**函数默认参数**　独立包 `99f39a44f7f3` 在[分派函数前检查默认参数](evidence/serve-reader-implicit-arguments-20261217/README.md)，包括命名空间、动态替换和搜索结果。六版 SDK 对照 177 个原生案例，3,540 次普通与流式读取均一致，修复旧版 1,280 次误收。L1 通过。设备 rev792 未变。使用时传入原请求，独立包核对约 10 分钟。随包检查复用下一次综合发行。

**同名工具切换**　[工具类型切换时的结果约束](evidence/serve-invocation-type-20261217/README.md)通过 Thor L2。新调用只绑定当时生效的同类型约束，旧调用保留原约束。144 次对照修复 20 次误拒，一次模型启动和 16 条 TLS 请求验证了双租户、真实项目查询和回填重放。未重写旧绑定。设备 rev792 尚未包含此修复。依赖同版原生服务，复用下一次综合发行约 15 至 30 分钟的主备回填与回退检查。

**结果配对**　[Responses 工具结果配对](evidence/serve-inline-tool-pairing-20261217/README.md)通过 L1。修复 72 个正文的 288 次误收，321 个不同正文在普通与多代理的创建和计数中共 1,284 次判定与原生一致。异步调用可跨轮返回。会话片段仍可存档，已存和跨程序历史由服务端解析。设备 rev792 未变。配套校验器可独立使用。复用下次综合发行约 10 分钟的声明检查窗口。

**动态工具**　[动态工具声明与请求检查](evidence/serve-inline-discovery-20261217/README.md)通过 L1。178 个不同请求在普通与多代理创建、计数及会话创建和追加中，676 次判定与原生一致。客户端按顺序检查内联搜索与工具选择，引用和外部目录仍由服务端解析。设备 rev792 未变。配套声明与校验器可独立使用。下次综合发行共用约 10 分钟的声明复核窗口。

**会话回填**　[会话工具结果提交前校验](evidence/serve-conversation-output-contracts-20261217/README.md)已通过 Thor L2。新提交的错误结果不会写入会话或成功回执。一次模型启动、15 个原生 TLS 请求中，实际读取一次项目文档，更正和重放只增加一条结果，续聊准确返回标题和引用。旧数据可读，已存错误结果需移除并以新条目更正。设备 rev792 尚未包含这项保护。依赖同版原生服务，与主备工具回填复核共用下一次综合发行的 15 至 30 分钟窗口。

**工具选择错误**　[工具白名单错误分类](evidence/serve-tool-choice-errors-20261217/README.md)已通过 Thor 主机 L2。30 条创建与计数对照中，18 条改正错误码，12 条原样保留。六版 SDK 的 156 次模拟请求都正确读取状态、错误码和参数路径。实际 MCP 绑定和展开超限仍有专用错误。设备 rev792 尚未包含此修复。依赖同版原生服务，随包复核共用下一次综合发行约 10 分钟的请求错误检查窗口。

**Responses 请求**　[Responses 创建与输入计数](evidence/serve-responses-generation-graph-20261217/README.md)的发送前校验已修复 294 个误收和 42 个误拒。576 个案例中有 574 个不同输入。严格参数、回答结构与内联工具选择共 2,436 次判定与原生一致。L1 通过，返回资源、独立客户端和设备 rev792 未变。直接使用同版声明与校验器，随包复核共用下次综合发行约 10 分钟的声明检查窗口。

**结构化请求**　[严格工具参数与回答结构](evidence/serve-nested-chat-fields-20261217/README.md)修复发送前校验误收 164 条和误拒 2 条。270 条请求在 810 次对照中均与原生规划器一致。另核对 394 条嵌套消息，含 6 条需要按租户读取音频转写的历史。L1 通过，设备 rev792、独立客户端和推理代码均未改变。同版声明和配套校验器可直接使用。下次综合发行共用约 10 分钟的声明复核窗口。

**回答中断**　[项目回答断线核对](evidence/serve-project-answer-prefix-20261217/README.md)通过 Thor L2。同步 Python 查询在收到 `7` 后退出，换进程以原 ID 取回 `792`，工具只读一次。新任务逐条保存已核对的事件，拒绝改写消息 ID 或文本的结果。旧任务仅能核对当时保存的信息。示例使用完整源码和配套创建回执，设备 rev792 仍为停止态。与主备创建回执复核共用约 15 至 30 分钟，不新增发行步骤。

**生成请求检查**　[工具选择、预测分段、偏置编号与候选数](evidence/serve-candidate-inputs-20261217/README.md)的配套校验器已修复 76 组输入误收。207 条原生输入共 621 次判断一致。回执查询另修复 15 组误收，六版 SDK 共核对 84 组模拟错误。本组为 L1。设备 rev792、独立客户端及推理代码未变。声明和配套校验器可直接使用。随包复核共用下一次综合发行的声明检查窗口，约 10 分钟。

**Chat 文件来源**　独立包 `0319006aa9c5` 在[恢复 Chat 文件历史](evidence/serve-chat-file-sources-20261217/README.md)时跨页核对文件与图片来源上限，并识别改名为 PDF 的压缩包和视频。配套合同修复 39 种误接收，781 次判定均与原生来源检查一致。服务端仍需核对权限和实际渲染。客户端 L1 和旧任务迁移 L2 已通过。独立核对约 10 分钟，随包检查共用下次综合发行窗口。

**解析内存**　[短 JSON 的内存准入](evidence/serve-dense-json-admission-20261217/README.md)已通过 Thor L2。原来 64,037 字节的数字数组至少占用 3,146,368 字节却未预留。现在余量不足时会在解析前拒绝密集请求，另一租户的 64 KiB 普通对话仍可用，恢复后按原键取回答案，无重复生成。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。主备验证共用下次综合发行的内存短验，预计 15 至 30 分钟。

**录音容器**　独立包 `c1db15fbd996` 在[恢复已存 Chat 历史](evidence/serve-stored-audio-headers-20261217/README.md)前检查 WAV 和 MP3 容器头。旧版误放行的 21 种错误来源均已拦截。Python 和两版 Node SDK 共 348 组本地与 GET 配对结果和原生一致。设备 rev792 保持原状。客户端 L1 和旧任务迁移 L2 已通过。独立包核对约 10 分钟，随包检查共用下次综合发行窗口。

**音频输入**　[Chat 输入音频和已存页](evidence/serve-chat-audio-contract-20261217/README.md)的 L1 对照覆盖 62 组输入。配套校验器修复 41 组不同输入的误接收，802 次核对结果与原生一致。四版 Python SDK 完成 248 次模拟 GET。未执行音频解码或 ASR。设备仍为 rev792。源码中的声明与校验器需配套使用。随包核对合并到下次综合发行的声明检查，约 10 分钟。

**多次中断**　[项目查询连续中断恢复](evidence/serve-project-turn-recovery-20261217/README.md)通过 Thor L2。Responses 已知 ID 用 GET，未收到 ID 用原键查询。四版 Python SDK 跨进程续接，两项任务各读一次、均答 792。Chat 再次断线后也核对新收到的工具 ID 和参数。完整源码提供示例。设备 rev792 仍为停止态，尚无创建回执。需保留私有目录和同一服务身份，复用下次综合发行的创建回执核对窗口，约 15 至 30 分钟。

**工具读取前的片段核对**　[恢复项目查询前核对工具调用](evidence/serve-chat-tool-prefix-20261217/README.md)已通过 Thor 主机 L2。原来换掉调用 ID 仍会读取发布记录。现在 8 次 ID 或参数冲突都在认领前被拒绝，正确回包可续接，旧版任务也可恢复。30 个进程、8 次强退，复用实机回包。设备 rev792 尚无创建回执。完整示例需保护原操作目录。独立包未变，检查共用下次综合发行的创建回执窗口，约 15 至 30 分钟。

**断流核对客户端**　独立包 `4acbcb41f513` 支持[核对 Chat 断流前已收片段](evidence/serve-chat-prefix-recovery-20261217/README.md)。Python 和 Node 客户端按选项比较内容和工具调用，已结束的选项要求完整匹配。576 组离线回放中 357 组恢复成功，216 组拒绝，3 组保留未知。已知 ID 可用原有 GET，按键查询需创建回执，设备 rev792 尚无此服务端能力。客户端 L1 和旧任务迁移 L2 已通过。独立包核对约 10 分钟，随包检查共用下次综合发行窗口。

**密集分段**　[Chat 密集消息分页](evidence/serve-dense-chat-page-20261217/README.md)已通过 Thor L2。含 175 个分段的消息页只有 5,532 字节，低余量时返回 503。小页和另一租户的对话仍可用，恢复后整页逐字节相同，续聊答出 `43`。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。仅需支持已存 Chat 和可选内存预算。下一次综合发行与后台取消共用 15 至 30 分钟压力检查窗口。

**项目记录查询**　[Chat 项目查询恢复](evidence/serve-chat-project-recovery-20261217/README.md)在两轮响应都丢失时仍能找回发行号 792。工具已认领但无结果时保留未知，第二轮已保存时仅查询原键。Thor 主机 L2 复用实机回包，9 种场景共 29 个进程，10 次中断，无重复工具读取。设备 rev792 不支持创建回执。完整源码示例依赖同一私有目录和配套服务，独立客户端文件未变。随包检查共用创建回执的综合发行窗口。

**按键找回 Chat**　独立包 `785384c9bdce` 提供 [Chat 按键创建和只查询](evidence/serve-chat-receipt-client-20261217/README.md)。Python 标准库客户端和两版 Node SDK 共回放 102 组，24 组成功，9 组保留未知，69 组拒绝，无自动重发。依赖支持创建回执的服务。设备 rev792 尚无此能力。客户端 L1 和持久任务迁移 L2 均已验。独立包核对约 10 分钟，与服务端在下次综合发行共用主备窗口。

**首发丢失后找回 Chat**　[Chat 创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)已通过 Thor L2。首发开启 `store=true` 并携带独立键，未收到 ID 也可用原键和原请求找回已保存的完整回答。只查询时加 `q4t_replay_only=true`。JSON 和重建的 SSE 都未重复生成，项目工具只读一次，找回的回答为 792。设备 rev792 尚无此能力。依赖相同存储目录、租户与透传请求头的入口。与 Responses 共用下次综合发行的主备切换和回退窗口，预计 15 至 30 分钟，不阻塞客户端独立开发。

**历史消息检查**　[Responses 历史引用和 token 元数据](evidence/serve-history-text-metadata-20261217/README.md)已在 Thor 主机通过 L2。24 条异常输入均在写入前被拒绝，26 条旧记录可读取，续聊只接受两条合法内容。52 份旧文件的哈希保持不变。设备仍为 rev792。无模型依赖。主备核对复用下次综合发行的历史消息检查，预计 10 分钟。

**取消后流式核对**　独立包 `c8692a12ecbe` 在后台流结束后[核对已收片段与查询结果](evidence/serve-cancelled-stream-binding-20261217/README.md)。取消时可保留部分文本和工具参数，调用选择器不分派工具。六版 SDK 各端共 210 组对照，旧包误收的 130 组冲突均被拒绝，另 470 组取消和查询与先前一致。L1 通过。设备仍为 rev792。需保留原请求和对应流，独立包核对约 10 分钟。随包检查复用下一次适用的综合发行窗口。

**取消结果持久化**　[后台取消持久化](evidence/serve-durable-response-cancel-20261217/README.md)已通过 L2。存储进程在低余量时直接提交当前检查点。两组 CPU 进程替换均未重放排队任务。Thor 上恢复额度前已落盘为 `cancelled`，后台所有权槽归零，恢复后首次 GET 成功。源码已验。设备仍为 rev792。整服务物理内存硬上限继续开放。依赖存储进程和原版本。下次综合发行与取消回包共用 15 分钟压力检查窗口。

**后台取消与恢复**　前一版的[低余量取消大记录](evidence/serve-owned-response-cancel-20261217/README.md)已通过 Thor L2。首段文本已送达，原租户取消使解码停止，另一租户仍答出 `42`。恢复后约 60 秒读到 `cancelled`，6 个流式事件和实际用量核对一致。源码已验，设备仍为 rev792。整服务物理内存硬上限继续开放。依赖同一租户已受理的任务和可恢复存储。主备检查并入下一次综合发行的压力验证，共用预计 15 分钟的窗口。

**单次取消**　独立包 `c918831957b5` 支持[单次取消后台回答](evidence/serve-cancel-recovery-matrix-20261217/README.md)，保留真实终态，出错后应用可按原 ID 查询进度。六版 SDK 离线回放 260 组，每组只发一次取消，另 210 组 GET 与上一版一致。L1 通过，可独立使用。设备仍为 rev792。独立包核对约 10 分钟。随包检查复用下一次适用的综合发行窗口。

**取消回包**　[取消后台 Responses](evidence/serve-response-cancel-memory-20261217/README.md)时，大结果在内存不足时返回 503 并禁止自动重试。恢复后按原 ID 读到真实终态。Thor 上已完成的回答保持原文，运行中的任务确实取消，另一租户仍可生成。L2 源码短验通过。设备仍登记 rev792，R08 的整机物理内存硬上限仍待解决。依赖执行器取得租户范围内的终态。主备核对与下一次综合发行的已有压力验证合并，预计共用 15 分钟。

**按 ID 查询**　独立包 `3d81d9677fa5` 支持[按回答 ID 查询一次](evidence/serve-stored-response-read-20261217/README.md)。后台任务还在运行时，应用可使用已保存的 ID 继续 GET。六版 SDK 离线回放 210 次 GET，返回 50 个完成结果和 30 个未完成状态，拒绝 100 个错配，30 个错误均未重发。L1 通过。按键找回未知 ID 另需创建回执，设备 rev792 暂无此服务端能力。已知 ID 的独立包核对约 10 分钟。随包检查复用下一次适用的综合发行窗口。

**项目工具恢复**　[项目工具断线恢复](evidence/serve-project-receipt-recovery-20261217/README.md)通过 Thor L2。六版 SDK 直连原生 TLS，两次首发均在应用读取正文前关闭。20 次查询找回两轮原回答，模型生成两次、工具只读一次，最终返回实际发行号 `792`。完整源码提供应用示例，独立包 `dfef7aca686c` 保持不变。查回依赖配套入口和引擎，设备 rev792 尚无该能力。在下一次适用的综合发行共用现有主备核对窗口，预计 15 分钟。独立源码开发可继续。

**按键查询的绑定**　独立包 `dfef7aca686c` 的 Python 和 Node 客户端在[只查询原回答](evidence/serve-recovery-request-binding-20261217/README.md)时核对后台模式、业务元数据和显式设置。六版 SDK 离线拒绝旧版误收的 170 次错配，40 次合法对照通过，140 次原有判定保持一致。L1 已通过。需配套原生入口和引擎，已登记的 rev792 暂无创建回执。已有配套服务时核对独立包约 10 分钟，随包同步合入原定综合发行窗口。

**按键查回响应**　Python 同步、异步和 Node 可以按原键[只查询已存回答](evidence/serve-responses-receipt-client-20261217/README.md)。公开声明覆盖普通与多代理请求。六版 SDK 离线回放 140 次，各发送一次。独立包 `3c069d23f96c` 已通过 L1。需要创建回执的配套入口和引擎。设备 rev792 暂无此能力。包核对约 10 分钟。随包声明和入口在同一综合发行验证，不阻塞普通 Chat。

**创建失联后的客户端兼容性**　[创建恢复矩阵](evidence/serve-creation-recovery-matrix-20261217/README.md)已按 L1 补齐六版 SDK 的 36 组自动重试和 140 组显式查询。离线复核不到 1 分钟。无需新增实机启动或单独发行。原生入口和引擎仍需配套，主备沿用下方同一验收窗口。

**已存 Responses 回执**　[创建回执](evidence/serve-responses-creation-receipt-20261217/README.md)让客户端在首次响应丢失、尚无回答 ID 时按原键找回结果。Thor 上 Python 后台 JSON 与 Node SSE 均找回同一回答，重试和显式查询没有增加生成量。L2 源码短验通过，设备保持 rev792。依赖入口转发键与引擎同时支持。主备核对与已有 Chat、会话写入共用 15 分钟窗口，不单独发行。

**Responses 创建**　[Responses 创建](evidence/serve-response-creation-replay-20261217/README.md)收到 SDK 的正重试次数时，先核对是否会保存结果、排入后台或涉及上下文与工具。Thor 上后台 JSON 与前台 SSE 重发都返回 409，未重复生成。无状态前台对照、计数与已知 ID 查询正常。L2 源码短验通过，设备保持 rev792。当前客户端可先禁用创建自动重试，需要入口保护的部署在下次主备写入验证时与 Chat 合批复核，预计共用 15 分钟窗口。

**创建重试**　原生 TLS 入口现在转交重试标记。开启 [Chat 存储](evidence/serve-chat-creation-replay-20261217/README.md)时，未带键且重试次数为正的创建请求在生成前返回 409。Thor 上 Python 的 JSON 和 Node 的 SSE 各只生成一次，标记重发未增加 token，普通 Chat 正常。L2 源码验证通过。设备保持 rev792，外部代理可能丢弃标记，创建时仍须禁用自动重试。随下一次综合发行在原有 15 分钟主备写入检查窗口核对。

**已存 Chat 回答**　Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。读取合同 L1 和账本迁移 L2 已验。新会话可直接使用，旧任务继续用原版本或显式迁移。包核对约 10 分钟，设备同步共用综合发行。

**Chat 错误响应**　修正[创建 Chat 时的保存错误](evidence/serve-chat-save-retry-20261216/README.md)。六版 SDK 的 36 组 503、409、429 对照由两次发送降为一次，另 24 组保持一次。504 现返回正确的 Gateway Timeout 状态行，保留已有业务错误码。响应头前断线仍要关闭创建的自动重试，并按原 ID 查询。404 保留结果未知。Thor 主机验证通过，设备仍登记 rev792。客户端选项现可采用。响应头与主备在同一 15 分钟压力窗口核对，无独立发行。

**首次保存 Chat**　开启[Chat 保存](evidence/serve-chat-save-memory-20261216/README.md)时，密集历史在生成前预留内存，发布前再核对答案和快照。Thor 低余量下 JSON 和 SSE 都返回 503，未生成或落库。另一租户可保存并读回答案，恢复余量后原请求均成功。L2 源码验证通过。设备仍登记 rev792，R08 整机物理内存硬约束未完成。只影响需要该保护的部署。与会话写入共用下次主备压力验证窗口，约 15 分钟，无独立发行。

**已存工具历史**　仓库内的 [Python SDK 助手](evidence/serve-stored-page-turns-20261216/README.md)核对同页工具回填，并可用 `restore_stored_history` 读取完整续聊输入。四版 SDK 保留 96 个合法页面，拒绝前版放行的 160 个异常页面。整段读取保留 60 条历史，拒绝 168 条，其中 32 条只有联查多页才能识别。51 项定向测试通过，236 次原有读取判断不变。L1 源码可直接使用，需同版配套校验器，不依赖设备升级。

**上一版独立客户端**　Python 和 Node [Responses 客户端](evidence/serve-agent-result-readers-20261216/README.md)核对委派目标、可见子任务回答和流式回执。六版 SDK 保留 72 次正常读取，拒绝 270 个反例，其中前版误收 264 个。369 项定向测试通过，另 1,086 次工具回放判断不变。读取合同 L1 和检查点 L2 已交付。显式设置 `multi_agent` 的流须用原版本续读，或单独查询同 ID 的已存结果。不要重新发起生成。新会话可直接使用，归档核对约 10 分钟。随包同步留到综合发行。

**托管工具回包**　Python 和 Node [Responses 客户端](evidence/serve-hosted-output-readers-20261216/README.md)核对网页来源和图片、解释器日志、Shell 输出及退出状态。六版 SDK 离线保留 300 次正常读取，拒绝前版放行的 486 个反例，另 300 次文件检索判断不变。361 项定向测试通过。L1 已交付。需要准确的原请求和本次 GET 选择，核验归档约 10 分钟。独立采用不依赖设备升级，随包同步留到综合发行。

**文件检索**　Python 和 Node [Responses 读取器](evidence/serve-file-search-receipts-20261216/README.md)核对文件检索的查询、命中、引用及断线补查。六版 SDK 离线保留 72 次正常读取，拒绝 228 个异常回包，其中 222 个前版会放行。343 项定向测试通过。L1 已交付。需要保留原请求并注明 GET 的选择，核对摘要预留 10 分钟。无需更换服务，随包同步留到下次综合发行。

**共用传输检查**　Python [独立客户端与持久任务](evidence/serve-http-framing-20261216/README.md)现在共用 HTTP 长度和分块检查。新旧归档对照保留 12 个正常回包，拒绝旧包放行的 40 个故障回包。177 项定向测试通过。#730、#731、#732 可直接规划到本版，Thor 上 12 组显式迁移均未重复读取资料。独立包 L1 可直接采用，核对摘要预留 10 分钟。任务管理器使用完整源码，L2 已通过，沿用下方逐任务升级预算。两者都无需等待发行。

**持久任务升级**　[持久项目查询](evidence/serve-task-reply-integrity-20261216/README.md)现在拒绝有歧义或截断的 HTTP 回包。两版源码、每版四种任务状态通过显式升级验证。已保存的结果没有重复读取，未决任务没有自动重发。Thor 上通过 58 项定向测试，六个真实场景的离线回放保留 24 个完整回包，拒绝 60 个故障回包。L2 已通过。需要接续 #730 或 #731 的任务时，先核验私有备份，逐项复核并应用迁移计划。小账本预留 10 至 20 分钟，未决结果的人工核对另计。无需等待设备发行。

**Chat 回包**　独立包里的 Python 和 Node [Chat 客户端](evidence/serve-chat-reply-integrity-20261216/README.md)现在拒绝带范围标记或冲突媒体类型的成功回包。工具 JSON、SSE、已存历史和取消回执保留 12 个正常对照，拒绝旧版放行的 36 个反例。278 项定向测试通过。L1 已交付。核对摘要后即可采用，预留 10 分钟。随包版本在下次综合发行更新。

**已存页面的 HTTP 核验**　[Python 单页助手](evidence/serve-stored-page-http-20261216/README.md)现在校验完整的 200 JSON 响应及 UTF-8，引用位置在校验前不丢失精度。四版 SDK 均复现并拒绝 10 类异常，152 次原有分页回放的判断不变，45 项定向测试通过。仓库内 L1 可直接使用，无设备前置条件。

**客户端重启后的恢复**　[已存写入回执](evidence/serve-stored-receipt-recovery-20261216/README.md)可在客户端重启后只查询原结果。修复了回执阻止同租户过期对象释放、导致创建返回 429 的问题。Thor 上六版 SDK 找回全部 11 次丢失确认，保留 6 次后续修改，3 次追加只增加 3 条。L2 源码验证通过，设备仍登记 rev792，保持停止意图。依赖新入口与引擎配套。下次 L3 在既有写入恢复时间内核对主备回执互读及过期配额，与原低余量检查并行准备。[R07 交接](SERVE_COLD_START_2026-11-12.md)继续保留，未安排维护。

**会话变更**　[会话写入内存保护](evidence/serve-conversation-write-memory-20261216/README.md)覆盖创建、追加、移除成员和压缩。Thor 低余量下四次大写入均在提交前返回 503。小会话可写，旧回执可读，另一租户答出 43。恢复余量后原历史未变，创建、追加、幂等回放和删除通过。L2 源码验证通过，设备仍登记 rev792。整服务物理内存硬上限仍待解决。需要低余量写保护的部署依赖新引擎，与已有写重试保护共用综合发行窗口，主备低余量核对预留约 15 分钟。

**写入结果恢复**　[四个已存写入接口](evidence/serve-stored-write-keys-20261216/README.md)现在可以通过同一租户的 `Idempotency-Key` 找回首次提交的结果。六版 SDK 在 Thor 上丢失 11 次确认后，均找回原回包，保留了 6 次后续更新，3 次追加只增加 3 条。L2 源码验证通过。设备仍登记 rev792，保持停止意图。仅依赖丢失确认后按原键找回结果的部署需要新版入口和引擎。与下方重试保护共用下次综合发行的 L3 窗口和 15 至 30 分钟主备复核预算，不独立建包。可选 nginx 部署需重新生成配置。

**已存 Chat 单页读取**　[Python 已存消息分页](evidence/serve-stored-page-identity-20261216/README.md)按 Chat ID、游标、方向和页长检查每个条目，拒绝重复 JSON 字段。四版 SDK 离线回放 152 次，保留 64 份合法页面和 8 次原生 404，拒绝 80 份错误页面。已知输入条数时还可检查首尾截断。49 项定向测试通过。仓库内 L1 已交付，可立即采用。接入已有记录的输入条数约需 10 分钟。无须设备发行。

**自动重试**　[四个已存对象写接口](evidence/serve-stored-write-replay-20261216/README.md)会在 SDK 标明自动重试时阻止重复执行。六版 SDK 在 Thor 上模拟首次成功回包丢失，修复后 6 次更新保留后来写入的值，3 次追加各写一项，2 次创建未重复。两次 GET 重试正常。原生入口和受管 nginx 的重试计数与 Agent 幂等键转发结果一致。设备保持 rev792 和停止意图。L2 源码短验已通过。只有需要自动拦截这四项重复写入的部署才依赖新版入口和引擎。当前版本先禁用这些 POST 的自动重试。下次综合发行共用 L3 窗口，预留 15 至 30 分钟复核主备失联重试与主动更新。可选代理独立核对。

**存储更新**　[Chat 和 Conversations 的元数据更新](evidence/serve-stored-metadata-memory-20261216/README.md)会按整条历史预留内存。Thor 一次启动、20 条 TLS 请求、2 次生成。余量不足时两次大更新均在写入前返回 503，小更新和另一租户的问答正常。余量恢复后原值未变，再次更新成功，历史逐字节一致。32 项原生测试和六版 SDK 的 72 次离线操作通过。设备保持 rev792 和停止意图。源码 L2 已验。只在需要随包交付时与读取保护共用同一次 L3，预留 15 分钟核对主备两端的拒绝、重试及历史保留。

**工具发现约束**　Python 和 Node 现在会核对[工具发现的参数、结果约束及语法](evidence/serve-discovery-bindings-20261216/README.md)，并按原请求推导出的严格默认值检查调用。六版 SDK 离线保留 78 次合法读取，拒绝旧版放行的 174 次错误变体。333 项定向测试通过。设备保持 rev792。L1 已交付。单独核验约 10 分钟，需要应用保留原始请求。随包同步并入下次综合发行。

**随包源码准备**　[主备源码预检](evidence/serve-protocol-export-20261216/README.md)可分别核对 CMake 新增和移除的协议输入。L1 已完成。独立客户端可继续使用。综合发行暂未排期。若部署需要 #721 所含源码，复核两份清单和随包变动约 15 分钟。两包构建与阶段 CI 可并行，业务、容量、回退及登记共用一个 L3 窗口，具备空间和设备条件后预计半天到一个工作日。

**Conversations 读取**　[会话单项和分页](evidence/serve-conversation-read-memory-20261216/README.md)会在复制前按所选内容预留内存。Thor 实测 1 次启动、20 条 TLS 请求、2 次生成。低余量下三项大读取返回 503，另一租户仍能完成 Chat。恢复后重读逐字节一致，原会话续答正确读出登记版本 792。28 项原生测试和六版 SDK 的 102 次离线 GET 通过。设备保持 rev792 和停止意图。源码 L2 已验。随包需要这项能力时，在同一次综合发行中与 Chat 和 Responses 的读取余量检查合并验证，预留 15 分钟。

**Chat 历史展示**　[已存消息的展示内容](evidence/serve-stored-projection-20261216/README.md)现逐项核对原始分段、文本、拒答、媒体和缓存标记。四版 Python SDK 离线回放 104 次读取，保留 36 次合法结果，拒绝 68 次不一致结果。普通声明仍须配套校验。设备保持 rev792。L1 已通过。仓库内可独立使用，随包同步复用下次综合发行的声明检查。

**Chat 回答读取**　[存储回答及列表](evidence/serve-stored-completion-memory-20261216/README.md)在低余量时先拒绝大结果，小查询和其他租户的问答仍可用。Thor 实测 1 次启动、13 条原生 TLS 请求、3 次生成，余量恢复后两份回包逐字节一致。25 项 CPU 检查及六版 SDK 的 54 次离线 GET 通过。rev792 设备保持停止，随包升级留到综合发行。源码 L2 已验。要求随包支持的部署需核对两个角色的拒绝、重读和业务连续性。综合发行内预留半小时。

**Chat 视频输入**　[视频时间戳和视觉来源总数](evidence/serve-chat-video-contract-20261216/README.md)已在 Chat、预检及已存消息等五个入口核对。28 组 CPU 对照中，各入口原先漏过的 11 组现均被配套校验器拒绝。四版 Python SDK 离线读取 120 页，44 次通过，76 次拒绝。普通声明仍须配合校验器或原生预检。设备保持 rev792。L1 已交付，同版源码可独立使用。随包核对并入下次综合发行，预留 10 分钟。

**签名检查点**　Python 和 Node 可以通过[签名检查点](evidence/serve-response-checkpoint-20261216/README.md)跨进程续读 Responses。六版 SDK 保留 18 次合法续读，拒绝 72 次工具策略、读取模式、输出格式或模板变更。329 项定向测试和 TypeScript 检查通过。应用须保存可信原请求、最新位置和调用账本。设备保持 rev792。L1 已交付。独立包核验约 10 分钟，接入需应用提供密钥及持久化存储。随包升级留到综合发行。

**工具授权延续**　Python 和 Node 在[断线重连](evidence/serve-tool-policy-resume-20261216/README.md)时核对原工具声明、选择、调用限制和 MCP 审批。原请求和回包同时放宽选择时，六版 SDK 均拒绝直接调用，游标保持在 1。321 项定向测试通过。单独保存数字序号的应用仍须从可信存储加载原请求和审批资料。设备保持 rev792。L1 已交付，可单独更新，核验预留 10 分钟。服务端仍按原定综合发行窗口交付。

**程序调用选择**　Python 和 Node [独立客户端](evidence/serve-program-choice-20261216/README.md)在交出工具结果前检查选择范围。313 项测试通过。六版 SDK 保留 198 次合法读取，拦截旧版放过的 234 次异常调用。L1 已交付。传入完整原请求，验包预留 10 分钟，无需更换服务。

**程序续答时的工具选择**　[程序化工具选择](evidence/serve-program-choice-20261216/README.md)在续答时保留原范围。函数同时允许两类调用时，强制程序执行后仍不能直接调用它。13 项原生测试通过。Thor 实测一次启动、两次生成，读取真实发行记录并返回 792，18 个流式事件和同租户存储一致。L2 源码已通过。设备保持 rev792。必须保留双调用方且依赖服务端限制的部署等下一次综合发行。在已计划的程序接续检查中共用 30 至 60 分钟的 L3 窗口。现有版本可将工具调用方限定为仅程序，并移除无关工具。

**工具等待回填时的版本切换**　[程序迁移检查](evidence/serve-program-state-migration-20261216/README.md)现要求完整声明新旧状态版本、输出上限和访问约束，数组中的布尔值也不能代替整数。源码 L2 已通过，rev792 主备之间的既有许可未变。将此管理修复并入下述原生文件能力的同一次 L3，复用其 30 至 60 分钟窗口核对新主备包。要求能回退到 rev792 的部署暂不签发 v2。普通文本部署与独立客户端不受影响。

**程序媒体结果**　Python 和 Node [独立读取器](evidence/serve-program-media-reader-20261216/README.md)在交付程序化工具结果前核对文档、图片、视频帧和时间戳。六版 SDK 离线回放保留 120 次有效读取，拒绝了上一版放过的 504 次异常结果。原实机业务组的 156 个判定一致。307 项客户端测试通过。未改 rev792 和任务账本。L1 已交付，可独立更新，验包预留 10 分钟。原生 `file` 函数的部署仍需下述 L3 接续验证。

**程序化工具的内联文件**　程序化工具可用 `file(dataURL)` 回填文档和视频。[Thor 短验](evidence/serve-program-inline-files-20261216/README.md)用 1 次启动、2 次生成核对工具回填、7 帧视频、首尾颜色、存储和跨租户隔离。23 项原生测试和六版 SDK 的 156 次离线读取通过。候选可续接 v1，rev792 不能执行新签发的 v2。设备保持 rev792，部署此功能前主备包都需验证两版接续。L2 源码通过。只阻塞启用该能力的设备切换，下次 L3 发行给跨包回填写入和恢复预留 30 至 60 分钟，合并到既有主备窗口。

**格式回显**　Responses [独立客户端](evidence/serve-response-format-identity-20261216/README.md)在提交游标或交出工具调用前，核对显式输出格式及详细程度。六版 SDK 离线回放保留了 48 次有效读取，拒绝了上一版放过的 252 次异常回包。303 项定向测试通过。设备随包版本仍为 rev792。L1 已交付，可单独更新，验包预留 10 分钟。仅有数字游标时需重新提供原请求。

**压缩与工具历史**　Responses [独立客户端](evidence/serve-reader-history-20261216/README.md)在压缩后保留可见的工具约束。遇到引用或省略的密封前缀，应用可提供同租户保存的原件。本地原件不随请求发送，不能批准 MCP 调用。19 条原生观察、297 项客户端测试和六版 SDK 的 80 轮离线恢复通过。Chat 和持久任务运行文件未变，设备保留 rev792。L1 已交付，可独立更新，验包预留 10 分钟。需要核对省略历史时还需应用保留可信原件。

**字符串与工具声明**　Python 和 Node [独立客户端](evidence/serve-reader-formats-20261216/README.md)在交出严格工具参数和结构化回答前检查 9 种字符串格式与锚定字面量。Responses 使用模板时也保留本轮显式工具的约束。原生校验器补齐双向文字域名的数字检查。四条读取路径各通过 2,541 个样本，六版 SDK 离线恢复 200 次。Thor 隔离账本保留四种任务状态。rev792 随包版本保持不变，原生修改待综合发行。客户端合同 L1 已完成，可独立升级，预留约 10 分钟验包。持久任务接续 L2 已在隔离副本通过，实际切换需单独审阅迁移计划。无需等待新发行。

**语法截止时间**　旧版在读取最后一段掩码后被延迟，2,050 毫秒仍交出令牌。[源码修复和 Thor 验收](evidence/serve-grammar-step-deadline-20261216/README.md)保持 2 秒上限，越时不再提交结果。受控暂停语法子进程后请求返回 503，原模型继续完成项目资料查询和 51 个流式事件。新增回包阶段和慢步骤 CPU 采样。最初自然超时原因仍待查，rev792 尚无此修改。要求严格拒绝最后一段迟到回包的部署依赖新版原生程序。L2 源码短验已通过，下一次综合发行再核对两包。

**模板回包检查**　Python 和 Node [独立客户端](evidence/serve-prompt-receipt-20261216/README.md)在交出 Responses 工具调用或推进游标前，核对模板 ID、变量及已选版本。新包拒绝了旧包放过的 30 个异常回包，6 个正常回包均选出正确工具。80 次原生 CPU 引用对照、315 项定向测试、六版 SDK 的 150 次离线恢复通过。持久任务的 18 个运行文件未变。rev792 随包版本未换。本次 L1 交付包摘要为 `76f964eef3dba241ed9baa81ad0d75d96db8fe82ab1bd7bb5d032a731902cb8e`。应用可按[核验步骤](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)独立更新，无需等待综合发行。

**提示模板**　[声明和配套校验器 L1](evidence/serve-realtime-prompt-contract-20261216/README.md)已核对 Realtime 与 Responses 模板。21 次原生注册表操作覆盖跨租户隔离、冲突和重开读回。可独立使用，随包版本留待综合发行。

**控制字段校验**　[独立声明和校验器 L1](evidence/serve-wire-string-boundaries-20261216/README.md)已通过，可在同一提交使用。服务端已执行对应限制。保留 rev792，随包差异在下一次综合发行核对。

**Responses 读取保护**　[源码 L2 与 SDK 回放](evidence/serve-responses-read-memory-20261216/README.md)已通过。仅要求在低余量时拒绝大历史读取的部署需要新版原生程序。rev792 保持原状。随包核对并入下一次综合发行，另行排期。其他开发无需等候。

**离线请求校验**　[助理历史的引用和推理别名](evidence/serve-assistant-history-relations-20261216/README.md)已完成源码 L1。可独立使用同一提交的校验器与声明。线上原生服务已拒绝这两类错误。rev792 随包声明仍为旧版，更新在下次综合发行一并核对。

**参数预算检查**　Python 和 Node 的[独立客户端](evidence/serve-chat-argument-budgets-20261216/README.md)现按原生层数、键与值总数以及 UTF-8 字节数检查函数参数。整批参数合法后才调用校验回调。带 ID 的历史错误文本可原样回填，不直接执行。75 组原生对照、275 项定向合同、六版 SDK 的 102 次模拟重提通过。另在 Thor 完成 L2 源码迁移核对，四种旧任务状态保持不变，12 条原始 TLS 回包重放通过。离线核对 411 和 263 条历史归档记录无需原运行目录。rev792 随包客户端和服务未改。 需要上述检查的应用按[独立包核对说明](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)固定版本。普通受控部署无需等待下次发行。

[Chat 嵌套消息和工具历史](evidence/serve-nested-presence-review-20261217/README.md)的 826 个不同请求在五处声明校验和两条原生路径结论一致。接受 145 个，拒绝 681 个。L1 仅核对输入准入。无需设备发行。现有证据可按单例核对，通常不到 1 分钟。新增运行时组合按实际影响单独选择。

### 独立的长稳验收工具

[停止与清理复核](evidence/serve-soak-stop-audit-20261215/README.md)要求状态采样和停止回执属于本次服务。停止请求返回时可以仍在排空。最终记录须确认停止已持久化，进程树已清理，控制器、网关和模型均已退出。L1 复核了五份历史短验，不改冻结的运行计划。运行完成后只需按下文执行一次业务复核。

[请求和实际用量](evidence/serve-rev784-combined-20261215/README.md)已用 5 份原始短验、50 份异常副本和 6 组中断续答核对。使用后文原定的只读复核命令即可。无需为了这一变化重新构建主备包。

### 独立的维护改动

公开应用合同、生成器或任一读取器单独改动时，合并前会[核对两端会话引用表](evidence/serve-conversation-shape-selection-20261218/README.md)。七组变更选择保留了原检查及风险等级。L1 只读核对，无需重建独立包或安排设备发行。

停止态维护源码在一次版本池读取或一次部署比对内复用已核验的相同历史。四份登记的隔离扫描从 99.725 秒降到 33.884 秒，真实主包比对从 92.814 秒降到 24.568 秒。文件、当前容量和迁移许可仍逐项核对。单次主机观察不能推算完整发行耗时。两份 rev788 服务包均已更新，前序包在本次停止维护期间仍负责旧历史记录。 [现场对照和边界](evidence/serve-archive-scan-20261215/README.md)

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

### rev792 历史部署

**可部署范围**　rev792 已登记，设备保持停止。主包 `cd5cc50f5bbf`，独立回退包 `ca62959a2a09`。两包都已更新工具历史校验、流式读取、文件引用、存储回执恢复和内存准入。服务析构时已结清 MoE 辅助流分配。 [设备回执](evidence/serve-storage-guard-release-20261216/issued.json) · [两组条件](evidence/serve-storage-guard-release-20261216/registration/conditions.json) · [六向续答](evidence/serve-storage-task-continuity-20261216/README.md)

原生 TLS、分客户密钥、Chat、Responses、工具回填与同机回退可继续使用。本轮两组随包需求已交付。对上述受控部署，未发现必须等待下轮发行的阻塞项。

随包客户端固定在 `74e3915e4`，管理程序固定在 `acc5808f9`。之后的[音频、文件与缓存标记](evidence/serve-stored-media-contracts-20261216/README.md)和[图片地址与跨页视觉预算](evidence/serve-stored-vision-contracts-20261216/README.md)仍通过独立客户端提供。需要这些校验的应用继续使用独立版。其他修复可独立开发。候选验收与设备登记见上表。

登记本身未启动模型，13 份受保护记录未变。219/231 是成功响应声明数，不能据此认定完整接口兼容。私有供应商、R07 冷启动、R08 整服务物理内存硬上限、R09 宿主重启、12 个媒体及来源方法、语音听感和用户长稳继续开放。上一轮语法单步超时仍待自然复现，保留 2 秒上限和原始 503。



主备各两档合计 52 条 TLS 请求、14 次生成。另在隔离回环口核实两份受管服务，8 条请求、4 次生成，均已停止。12 条 TLS Chat 验证了 6 个中断任务，每个只读一次项目资料。存储故障注入曾过早触发退避，同进程的 Eval 扫描错误计数也曾增加，缺少逐条关联。重新打开后两包计数均为零。两份失败记录保留在[专项复核](evidence/serve-storage-guard-release-20261216/README.md)。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49687853249/job/153053680987) 用时 41.3 分钟，4,419 项合同通过，失败和跳过均为零。停机登记用时 47.0 分钟。从合格容量租约开始到登记完成共 112.9 分钟。受监护业务和任务迁移合计有 11.3 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.9 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-storage-guard-release-20261216/registration/registration-intervals.json)

两包各核对 203 个分发文件，变更集中在 5 个客户端文件和 1 个资格读取模块。旧任务须按原客户身份显式迁移。 [分发检查](evidence/serve-storage-guard-release-20261216/registration/condition-match.json) · [SDK 回放](evidence/serve-storage-guard-release-20261216/registration/project-stream-sdks.json)

### rev792 登记前的范围与预计时间

**可部署范围**　rev790 的原生 TLS、分客户密钥、Chat 与 Responses、项目工具回填和同机回退已验。使用这些路径可以继续开发和受控部署。服务保持停止，未代用户启动常驻实例。以下七项只影响表中对应保证。要求随包内置新版客户端与声明，或依赖停机时结清 MoE 工作区、托管 shell 文件引用、后台内存、消息页展开和存储确认修复的部署，另有以下两项合批条件。

**合批范围已冻结**　[只读预检与排期](evidence/serve-deployment-review-20261216/README.md)以 `74e3915e4` 为产品提交。两组共 15 份来源回执，另核对 3 份共享检查。L1 预检和独立包核对已完成。两组条件共用一次 L3，当前进度见下表。后续独立源码不依赖本轮发行。

**已核对迁移**　rev790 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-storage-task-continuity-20261216/README.md)

**候选已签封**　[双包资格](evidence/serve-storage-guard-release-20261216/README.md)已补齐两包实际构建、104 × 2 项合同、四档 TLS、丢回执、重开、分页和 Eval。客户端发行来源与管理代码分开核验。主备现有 rev790 身份未变。仅上述两组需求的随包启用依赖下表。

| 余项 | 级别和前提 | 预计时间 |
|---|---|---|
| 精确提交 CI 和合并保护 | L3，依赖资格提交。与隔离服务和客户端检查并行 | 约 30 至 60 分钟，另计排队 |
| 两包受管运行、六向业务续读和客户端回归 | L2 实机与 L3 发行核对，依赖签封包及对应许可。GPU 实测按租约互斥 | 均已通过。六向续答用时 216.14 秒 |
| 设备登记、回退核验和交接 | L3，依赖以上两行、停止状态、空间和回退包。未满足时维持 rev790 | 约 20 至 40 分钟 |

从候选形成起预计 1.5 至 3 小时，具体失败按影响范围重新估算。下方外部与专项任务、独立客户端的更新不参与本轮登记。

**客户端与声明**　[Chat 历史合同](evidence/serve-chat-history-presence-20261216/README.md)已完成 L1，可直接使用源码中的配套校验。普通 schema 仍需原生预检来核对跨消息的结果归属。[已存消息的两页回放](evidence/serve-stored-chat-association-20261216/README.md)也通过 L1。rev790 消息、应用和 OpenAPI 声明均为旧版，在下次综合发行与下列客户端一并核对。独立客户端包保持八个文件，未加入开发校验依赖。

**独立客户端**　可按[客户端核验步骤](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从已审提交生成或只读核对独立包。从[会话追加回执](evidence/serve-recovered-item-identity-20261217/README.md)定位当前独立包。保留[函数回填值版](evidence/serve-inline-output-values-20261217/README.md)。保留[写回执版](evidence/serve-stored-write-client-20261217/README.md)。保留[默认参数核对版](evidence/serve-reader-implicit-arguments-20261217/README.md)。保留[文件来源核对版](evidence/serve-chat-file-sources-20261217/README.md)。保留[录音容器核对版](evidence/serve-stored-audio-headers-20261217/README.md)。保留[断流核对版](evidence/serve-chat-prefix-recovery-20261217/README.md)。保留[前版 Chat 创建回执](evidence/serve-chat-receipt-client-20261217/README.md)。保留[前版取消后查询](evidence/serve-cancelled-stream-binding-20261217/README.md)。保留[前版后台取消](evidence/serve-cancel-recovery-matrix-20261217/README.md)。保留[前版按 ID 查询](evidence/serve-stored-response-read-20261217/README.md)。保留[前版回包核对](evidence/serve-recovery-request-binding-20261217/README.md)。保留[Responses 回执客户端](evidence/serve-responses-receipt-client-20261217/README.md)。保留[已存回答](evidence/serve-chat-answer-lookup-20261216/README.md)。保留[委派回答](evidence/serve-agent-result-readers-20261216/README.md)。保留[托管工具输出](evidence/serve-hosted-output-readers-20261216/README.md)。保留[文件检索核验](evidence/serve-file-search-receipts-20261216/README.md)。保留[共用传输检查](evidence/serve-http-framing-20261216/README.md)。保留[HTTP 响应检查](evidence/serve-chat-reply-integrity-20261216/README.md)。保留[工具发现约束](evidence/serve-discovery-bindings-20261216/README.md)。保留[跨进程检查点](evidence/serve-response-checkpoint-20261216/README.md)。保留[重连工具选择](evidence/serve-tool-policy-resume-20261216/README.md)。保留[程序化工具选择](evidence/serve-program-choice-20261216/README.md)。保留[程序媒体结果核验](evidence/serve-program-media-reader-20261216/README.md)。保留[格式回显核验](evidence/serve-response-format-identity-20261216/README.md)。保留[历史工具核验](evidence/serve-reader-history-20261216/README.md)。保留[字符串与工具声明核验](evidence/serve-reader-formats-20261216/README.md)。保留[模板回包核验](evidence/serve-prompt-receipt-20261216/README.md)。保留[已存视觉项核验](evidence/serve-stored-vision-contracts-20261216/README.md)。此项与[已存媒体核验](evidence/serve-stored-media-contracts-20261216/README.md)均为合批范围冻结后的独立 L1 交付，随包分发留到后续批次。保留[容器引用核验](evidence/serve-container-citation-checks-20261216/README.md)，更新 Python 和 Node 预计 10 分钟。保留[已存 Chat 续聊](evidence/serve-stored-chat-replay-20261216/README.md)。旧任务保持原工具绑定。[失败回执与续读记录](evidence/serve-response-terminal-diagnostics-20261216/README.md)保留矛盾终态拒绝和游标续读检查。保留[引用与历史恢复](evidence/serve-client-citation-history-20261216/README.md)检查。Python 和 Node 读取器在工具派发前检查引用地址。Chat 校验历史分段的字符范围，Responses 对缺少原请求的消息也核对已收到的引用和存储结果。Python 的只读恢复工具同时检查初始历史和每轮回执。继续覆盖[Chat 工具调用标识](evidence/serve-chat-tool-identity-20261216/README.md)。同一包包含 Responses 的[审批回执](evidence/serve-mcp-approval-correlation-20261216/README.md)、[输出项和调用方](evidence/serve-tool-item-metadata-20261216/README.md)、[载荷和异步标记](evidence/serve-tool-history-handoff-20261216/README.md)检查。通过 ID 续接审批且需要检查提案内容时，应用要保留已核实的原提案。L1 已通过。要求内置新版的客户依赖下一次综合发行，一起核对两个角色的 Python、Node 和 TypeScript 文件。

**托管 shell 文件**　[直接及程序内调用的文件下载](evidence/serve-shell-file-citations-20261216/README.md)已完成源码 L2。要求回复直接带文件引用的部署，需在同一次综合发行核对主备包的下载、JSON、SSE、旧回执和租户隔离。rev790 原有命令执行和容器文件列表仍可用。并入下列运行时条件，不另排发行。

**MoE 停机回收**　[生产服务停止与重建](evidence/serve-moe-stream-release-20261216/README.md)已通过源码 L2。rev790 在服务析构回执后仍需进程退出回收这部分工作区。要求显式清账的部署并入内存与存储的同一发行条件，在主备两个角色核对辅助流清理和最终配额。没有增加运行时可用容量。

**内存与存储确认**　[已存 Chat 消息页准入](evidence/serve-chat-page-memory-20261216/README.md)已完成 L2。rev790 尚未按展开后的页预留余量。[Responses 释放输入和保留写入原因](evidence/serve-response-reconcile-memory-20261216/README.md)已完成 L2。rev790 在回执未确认时仍会持有已退出任务的输入，自动保存错误可能记成解析失败。[准入规则、失败记录与实机回执](evidence/serve-eval-sampling-memory-20261216/README.md) 已通过 L2。rev790 主备两包都未计入采样子任务的父记录副本。依赖此保护的部署等下一次综合发行，核对两包的计量、永久超限终态、压力恢复、回执丢失、已提交成功的保留和停机移交，并与客户端更新共用一次 L3。三项源码可独立开发。合批窗口确定且设备可用后，预计半个到一个工作日完成资格、回退与登记，出现新失败另估。当前未安排发行。

**故障跟踪**　离线诊断可以区分语法编译超时与解码单步超时。8 份历史日志中仅首轮回退包轻量档命中单步超时。该包实机注入同类故障后，首个请求返回 503，原模型继续完成新的工具请求和流式回填。三个语法子进程都已回收。原始偶发超时的原因仍待定位。 [诊断与同进程恢复](evidence/serve-structured-timeout-ops-20261216/README.md) 运维读取为 L1，同进程恢复为 L2，均已通过。复发时先保存同一实例的阶段、子进程和请求证据，预计半天初判。无需单独发版。

rev790 已登记，保持原停止意图。主包 `f1aea36cd491`，独立回退包 `2a55f246e7eb`。三组需求共用一次综合发行。两包都包含新版 Chat 与 Responses 读取器，已存流核对工具内容、消息归属和终态，受委派子代理的回答可返回独立 token 概率。 [设备回执](evidence/serve-responses-group-20261215/issued.json) · [三组部署条件](evidence/serve-responses-group-20261215/registration/conditions.json) · [六向续答](evidence/serve-responses-task-continuity-20261216/README.md)

四个容量组合在同一严格租约完成 28 条 TLS 请求、10 次生成。两份签封服务在隔离回环上另做 8 条请求、4 次生成。另有 12 条 TLS Chat 覆盖六次中断和恢复，实际读取六次。首次资格租约中回退包轻量档曾有一次语法单步超时 503，原配置补验通过，根因尚未确定。

登记时 13 份受保护记录保持一致，新增模型启动为 0。两包核对 219/231 个成功响应声明。12 个媒体生成和来源检测方法仍待真实资源，私有供应商、R07、R08、R09、听感和用户长稳继续开放。

### rev790 历史部署

[首轮作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152689976973) 运行 41.7 分钟，主合同在 600 秒处中止，已报告 4,211 项通过。[保留失败记录](evidence/serve-responses-group-20261215/registration/phase-incomplete.json)。原提交与时限均未变。[第二次阶段作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152724307724) 用时 39.6 分钟，4,407 项合同通过。签封业务与 CI 重叠 7.4 分钟。停止态登记用时 46.7 分钟。从合格容量租约开始到登记完成共 141.4 分钟。受监护业务和任务迁移合计有 11.5 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.7 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-responses-group-20261215/registration/registration-intervals.json)

主备共核验 406 个随包文件。每包更新五个客户端文件与一个资格读取模块。仅在核对身份与计划后显式迁移旧任务。 [逐项核对](evidence/serve-responses-group-20261215/registration/condition-match.json) · [首次超时](evidence/serve-responses-group-20261215/first-attempt.json)

### rev790 登记前的冻结范围和预计时间

rev788 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-responses-task-continuity-20261216/README.md)。每方向只读一次，服务回退不会迁移任务。

[三组变更的主备资格](evidence/serve-responses-group-20261215/README.md)已通过。冻结 #664 至 #674，主备各自完成默认和轻量档真实工具回填。两次委派生成均核对了子代理及主回答的独立分数。首轮回退包轻量档曾触发结构化解码单步超时，未放宽 2 秒限制，保留原 503。第二轮同一严格租约内四组通过。下一步并行执行完整阶段 CI、托管业务和六向任务接续，登记前仍使用 rev788。

| 有限任务 | 级别与通过条件 | 依赖与预计耗时 |
|---|---|---|
| 随包身份与容量 | L1 回放六版 SDK，L2 两种引擎各验两档 | 已完成。三组共用一个发行窗口 |
| 托管业务 | L2 两包实际启停，分别验证项目查询、SSE、存储和租户隔离 | 已通过。两次启动、四次生成、八个隔离请求 |
| 存量项目任务 | L2 限定只读工具的六个方向，验证显式迁移、拒绝和实际续答 | 已通过。六个方向在同一严格租约内完成，243.68 秒 |
| 发行与回退 | L3 精确提交阶段 CI 一次，受保护合入、登记、停止态回读与长稳交接 | CI 与以上两项并行，预留 35 至 65 分钟。登记依赖全部通过、可用空间及旧状态未变，另预留 30 至 60 分钟 |

不发生新故障时，剩余组合预计约 1 至 2 小时。项目查询与续答共用同一台设备，仅设备窗口串行。首轮 503 已列为需跟踪的可靠性风险，不能从一次补验推断故障不再发生。下表外部资源和维护窗口仍独立。35B-A3B 按用户要求暂停。

### rev790 登记前的部署条件

**多代理分数**　[委派回答的 token 概率](evidence/serve-agent-probabilities-20261215/README.md)完成 L2。依赖托管子任务分数的部署需要在下一次 L3 复核两包的委派生成、分数投影与存储回读。复用同一对候选和既有启动，预留约 10 分钟。无需升级当前独立读取器。单助手和不索取分数的使用方不受此部署条件影响。

**当前独立客户端和状态保护**　[Responses 终态一致性和截断回放](evidence/serve-message-terminal-20261215/README.md)已完成 L1 客户端与 L2 原生验证。升级独立包约 10 分钟。rev788 尚无这组保护。要求在服务端阻止状态冲突的部署需在下一次 L3 核对写入、重开、查询和续聊。与多代理复核共用下述约 20 分钟窗口，无需单独构建或登记。

**多代理部署**　[子代理结束后的主回答和结构化读取](evidence/serve-structured-agent-answer-20261215/README.md)完成 L1 客户端和 L2 原生验证。应用可独立取包核对，约 10 分钟。rev788 使用子代理耗尽最后一个工具名额后可能混写主回答，依赖此组合的部署须更新原生程序。普通单助手部署不受这个触发条件影响。下一次 L3 和下列回放保护共用主备构建与恢复步骤，候选冻结后在同一窗口预留约 20 分钟核对两包调度、截断、回放及客户端。历史混写记录保留人工核对，不能自动重发。

**原生回放**　[Responses 文本、引用与音频回放](evidence/serve-response-replay-content-20261215/README.md)完成 L2。需要在服务端阻止冲突内容送达的部署，和工具事件保护共用下一次 L3。冻结候选后增加约半小时核验两份包的正常回放、游标跳过、冲突拒绝和中断前缀，不单独发版。对现有 rev788 继续保留应用端核验。

**引用与归属**　[交错引用与消息归属](evidence/serve-client-citation-order-20261215/README.md)已完成 L1。独立包包含下文的托管函数筛选和 Chat 读取器。可在约 10 分钟内提取并核对，支持项目资料查询中交错出现的文件引用与正文。依赖随包读取器的部署在下一次 L3 核对两份客户端及回退。

**上一版客户端**　[托管函数与客户端调用](evidence/serve-managed-stream-pairs-20261215/README.md)完成 L1。应用可直接选用这份独立包，约 10 分钟可完成本地提取和摘要检查。仅需随包提供最新客户端的部署等待综合发行。已完成的 Chat 账本升级证据继续按原身份使用，Responses 读取器更新无需迁移 Chat 账本。合批时核对两份包的读取器和各自回放。

[内建工具与托管操作回放](evidence/serve-response-replay-builtins-20261215/README.md)已通过 L2，与下条为同一组原生改动。下次综合发行一并核对托管函数、MCP、Python、Shell 和检索的回放及续读。该项影响需要服务器拦截异常事件的部署。开发和独立客户端更新可继续，设备维持 rev788。

[Responses 已存流回放核对](evidence/serve-response-replay-integrity-20261215/README.md)已完成源码 L2 和本机六版 SDK 读取。需要服务端在续读前拦截损坏记录的部署需等下一次综合发行。届时与下列两组客户端一起验证，复核原生程序、协议、容量证据适用范围及主备恢复。现有 rev788 及长稳交接不变。

A01、A12 的[媒体历史与文件格式](evidence/serve-chat-media-planning-20261215/README.md)完成 L1 补验。已按实际协议区分可序列化与可进入原生规划的输入。当前版本的 Chat 文件部件传 PDF。内联和上传 ID 均有验证记录，无需等客户端或设备发行。音频转录和后续模型生成不计入此项。

[Chat 的用量明细与工具日志](evidence/serve-chat-detail-20261215/README.md)已通过 L1 客户端回归和 L2 本机私有账本升级。普通应用可直接使用同时含 Chat 与 Responses 的归档。持久任务的迁移依赖完整源码和已核对的旧写入端。仅依赖随包读取器新校验的部署需等待综合发行，届时可与下列客户端核对并行，预留同一约 10 分钟窗口。

**客户端可独立更新。** A07、A12、Q01、Q02 的 [Responses 事件顺序与进度](evidence/serve-responses-lifecycle-20261215/README.md)已完成 L1。应用需在异常流中安全处理工具结果时可直接采用新读取器。rev788 两包仍是旧版。仅要求从服务包导入且依赖新校验的场景需等待随包更新。下一次综合发行核对两包文件和六版 SDK 回放，预计增加约 10 分钟，可与设备准备并行，尚未单独排期。

rev788 已登记，服务按原意图保持停止。主包 61ed0dfe31a5 和独立回退包 5b43be44ca04 都已更新。登记未启动模型，13 份受保护文件和原有恢复预算保持不变。 [发行记录](evidence/serve-guardian-readers-20261215/issued.json) · [前后清单与证据](evidence/serve-guardian-readers-20261215/registration/installed-conditions.json) · [实机验收](evidence/serve-guardian-readers-20261215/README.md) · [交接回读](evidence/serve-guardian-readers-20261215/registration/operator-readback.json)

宿主确认停止后，在途的旧指令不能再把服务改回运行状态。关闭再开启宿主入口也不会恢复旧授权。Guardian 在首次心跳缺失时记录监控降级，健康模型继续运行。部署方如已选择独立受保护的宿主入口，需要按新包重新准备和核验副本。当前未启用宿主启动单元，也未重启宿主。

随包 Python、Node 读取器新增 Responses 推理与引用、MCP 目录、调用回执及审批条件核对，并检查 Assistants 消息正文、拒答和引用。调用方应传入原请求和实际选择的返回字段，保留同一 Run 的完整事件。若部分流后的查询返回 404，保留原响应 ID 和最后已核验的位置，核对租户与权限。不要自动重提可能包含工具的请求。 [两包六版 SDK](evidence/serve-guardian-readers-20261215/registration/readers.json) · [中断和跨租户错误](evidence/serve-response-lookup-errors-20261215/lookup.csv)

登记前的 L2 实机短验中，主备各启动一次，共完成 4 次生成和 8 个隔离回环 HTTP 请求。实际读取项目文档并检查工具回填、流式终态、存储一致、跨租户拒绝和正常停止。同角色的引擎、模型、协议、默认和轻量配置均未改变，复用 4 份容量证据。任务接续的两个同角色方向身份未变，四个跨角色方向核对原许可，仍需显式迁移。

rev788 同时交付宿主保护和客户端读取器。已验证的原生接入、工具回填、流式响应和主备接管可用于本机受控部署。下表列出需要另行验收的能力。上方三组候选已进入本轮综合发行。

### rev788 历史部署

[本次阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49513871528) 4,363 项公共合同通过，用时 40.0 分钟。实机短验 7.4 分钟，与阶段 CI 重叠 7.4 分钟。停止态维护和登记共 51.6 分钟，分三类各归档一条非保护历史，保留原字节和文件身份。版本选择修订号从 322 升到 323。同角色均无需容量迁移，容量修订号保持 194。

按[回执落盘时间](evidence/serve-guardian-readers-20261215/registration/registration-intervals.json)估算，版本归档约 11.3 分钟，发布事务约 21.8 分钟。[5 个独立合并](evidence/serve-guardian-readers-20261215/registration/parallel-source-work.json)分别在阶段 CI 和登记期间完成。

首次复核时误用了新主线的接口清单，旧回执的摘要校验失败。改用原资格提交重放，133 个输入、37 份产物以及宿主策略的 64 个输入和 11 份产物均匹配。新版清单只修改两份长稳复核脚本的摘要。 [冻结输入复核](evidence/serve-guardian-readers-20261215/registration/qualification-replay.json)

在包含合并历史的检出目录，可运行 `python3 -IB docs/evidence/serve-guardian-readers-20261215/registration/verify_qualification.py`。它把资格提交的文件临时解到 build 下，用原验证器复核当时的主备包。运行 `python3 -IB docs/evidence/serve-guardian-readers-20261215/registration/verify_issued.py` 可离线复核在机登记回执。两条命令均不启动模型。

### rev786 登记时和 rev788 登记前的历史限制

以下两项限制保留供旧包用户查阅。使用旧包时按对应历史交付记录核对。

rev786 主包与独立回退包已登记，服务按原意图保持停止。四组变更共用一次阶段发行。两包的默认与轻量配置共处理 20 个 TLS 请求，两个受管服务在隔离回环上另处理 8 个 HTTP 请求，合计 12 次生成。另用 12 条 TLS Chat 验证了 6 个中断任务，项目资料各读取一次。 [登记](evidence/serve-reader-provider-release-20261215/issued.json) · [四组证据](evidence/serve-reader-provider-release-20261215/registration/conditions.json) · [交接](evidence/serve-reader-provider-release-20261215/registration/operator-readback.json)

两包都更新了 Chat 和 Responses 读取器、Google、Dropbox 和 Graph 翻页以及宿主入口撤权。工具参数、结构化值和用量校验要传入原请求。已安装在包外的受保护宿主入口需按新包重新准备和核验，登记不会改写该副本。

这四组随包差异已解决。对本机原生 TLS、主模型工具回填、流式和同能力主备接管，当前没有新增部署阻塞。下表保留七项独立工作。仍缺真实后端的 12 个方法单独计数。

**rev788 登记前的计划**

已将宿主停止保护、Guardian 首次心跳和两端读取器冻结为[同一批主备包](evidence/serve-guardian-readers-20261215/README.md)。各 203 个分发文件中变化 9 个。L2 短验通过。按角色复用已核对的四份容量证据和任务接续记录，未重跑容量或任务矩阵。阶段 CI 和本机资格并行，停止态登记还依赖阶段 CI 通过和可回退的留存空间。两项随包限制在核对实物登记前保留，独立客户端和其余七条工作不依赖此登记。预留约两小时完成留存、登记及交接，实际耗时受历史记录数量影响。

**随包限制一 · Responses 和 Assistants 客户端**

可使用[独立客户端归档](evidence/serve-readers-standalone-20261215/README.md)或同提交源码。使用独立目录即可接入，应用可自行固定版本和回退，设备无需重新登记。仅要求由服务包内置新版读取器的部署仍需等待下次 L3。

依赖 [Assistants 消息、拒答和引用核对](evidence/serve-assistant-content-20261215/README.md)的应用使用源码读取器，保留一次 Run 的完整事件。rev786 两包均放过了 20 个被改写的流。已完成 L1，和 Responses 共用同一对文件。前述预演冻结后这两个文件的摘要有更新，封包前按最终提交重算分发计划，维持原有的两组范围。

依赖[推理正文、摘要、文件与网页引用](evidence/serve-response-terminal-20261215/README.md)核验的应用使用源码读取器，传入原始请求及 GET 字段选择。rev786 两包仍可能接受与终态冲突的推理及引用。此项与下述 MCP 客户端共用一次随包验收。

依赖 MCP 目录、[工具选择与审批条件](evidence/serve-response-mcp-policy-20261215/README.md)和[调用回执](evidence/serve-response-mcp-result-20261215/README.md)一致性校验的客户端可立即使用[源码读取器](evidence/serve-response-mcp-directory-20261215/README.md)，传入原请求。L1 已通过，rev786 两包仍会放过调用与选择不符、目录或工具结果与终态不一致的回包。仅要求随包提供此保证的部署需要等待。下一次综合发行时一并核对主备读取器和六版 SDK，预计增加半小时以内的回放与记录时间，无需单独构建或启动模型。

**随包限制二 · 宿主撤权、停止与监护失联**

[策略关闭又开启时的旧请求](evidence/serve-host-policy-handoff-20261215/README.md)已在同一组修复，L2 通过。rev786 主备和受保护副本在切换策略前仍要等在途命令退出。

[宿主入口](evidence/serve-host-runtime-admission-20261215/README.md)已通过 L2。rev786 两包的启动可能在停止确认后重新写入 RUNNING。使用旧包时先阻止新的启动，等在途命令退出，再执行停止和核对清理。受管 Guardian 仍可能漏报首次心跳缺失，[首次心跳与失联](evidence/serve-host-runtime-admission-20261215/README.md#监护进程首次心跳和断联)已完成 L2。此项影响依赖并发控制或首次心跳告警的部署。下一次综合发行统一更新两包中的宿主程序和 Guardian 并复核，包外受保护副本需另行准备。双包就绪后预留约半小时做隔离交接和回退检查。真实宿主重启另按下表安排。

### rev786 历史交付

四版 Python 和两版 Node SDK 回放两包的真实项目查询。20 次工具调用、20 次完整流与 20 次断流读回符合预期，100 个参数或计数错误、断流缺终态及无效结构化读回均被拒绝。 [SDK 对照](evidence/serve-reader-provider-release-20261215/registration/project-stream-sdks.json) · [随包读取器](evidence/serve-reader-provider-release-20261215/registration/packaged-readers.json)

同能力新主备之间允许服务接管。只读项目任务按主模型名和登记协议显式迁移。rev784 两个角色均可迁往 rev786 任一角色，新主备之间可以双向迁移。服务接管不会改写外部 SQLite。不能假定任务可原路写回 rev784。 [迁移矩阵](evidence/serve-reader-task-continuity-20261215/README.md)

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49465478499) 用时 39.5 分钟，4,363 项合同通过。签封业务与 CI 重叠 7.4 分钟。停止态登记用时 56.3 分钟。从首次容量验证到登记完成共 106.9 分钟。受监护业务和任务迁移合计有 11.0 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 11.2 分钟，发布事务约 26.6 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-reader-provider-release-20261215/registration/registration-intervals.json)

### rev784 发行时的差异和单项证据

[宿主入口撤权](evidence/serve-manual-host-admission-20261215/README.md)在 Thor 临时安装上通过 L2。rev784 主备的调度端和受保护入口尚未包含此修复。使用这些入口时，先等旧的启动或进入请求结束再重新启用。需要允许两者并发的部署应等综合发行同步更新入口，仍可正常执行停止。

[Graph 续页](evidence/serve-graph-continue-20261215/README.md)已通过 Thor 本机 L2。rev784 可能发出重复链接、交付超过声明条数的旧式续页或返回不可用的搜索偏移量。与下面的原生连接器使用同一个发行窗口。

[原生连接器翻页](evidence/serve-provider-pages-20261215/README.md)通过 Thor 回环 L2。rev784 两包还不能保证长 Google 标记的续读，也没有 Google 和 Dropbox 的无效续页检查。依赖这些边界的部署需要下一次综合发行。四条 Google 列表路径和 Dropbox 在本机通过，真实私有账户验证仍在上表。

Chat 源码客户端交出结果前核对显式推理字段、隐藏设置、思考预算和预测用量。Python 与 Node 6.34.0、7.47.0 各通过 9 个原始案例，拒绝 30 份不匹配的副本。工具恢复拒绝 5 份异常日志，4 种旧任务状态经显式迁移后保持不变。rev784 随包读取器仍缺少这项检查。 [报文与恢复对照](evidence/serve-chat-reasoning-controls-20261215/README.md)

Responses 源码读取器在交出工具调用或提交游标前核对词元总数、缓存读写和推理用量。六版 SDK 各保留 20 个正常对照，拒绝 200 个异常副本，35 个历史案例逐项一致。rev784 的原始计数正确，随包读取器仍接受异常副本。 [用量与工具回放](evidence/serve-responses-usage-reader-20261215/README.md)

Responses 源码读取器在提交游标前校验函数参数。六版 SDK 各保留 20 个正常案例、拒绝 100 个异常副本，44 个历史用量案例逐项一致。rev784 的实际调用正确，随包客户端尚缺这项校验。 [项目资料工具与回放](evidence/serve-function-arguments-20261215/README.md)

Responses 源码读取器现校验结构化答案的字段值与嵌套约束。六版 SDK 每版通过 8 个正常对照，拒绝 32 个类型错误的副本，120 个工具参数案例与游标不变。[项目查询的 43 帧与恢复记录](evidence/serve-response-schema-values-20261215/README.md)

Chat 源码客户端在交出工具调用、结构化答案或恢复待执行工具前核对声明的字段值。Python 与两版 Node SDK 分别拒绝 20 个异常副本，保留 7 个对照及 47 个既有结果。22 份异常日志未交出工具，4 种旧任务状态显式迁移后保持不变。[回放与迁移](evidence/serve-chat-schema-values-20261215/README.md)

上列随包差异已在 rev786 核对。旧包仍沿用旧限制。

### rev784 历史交付

旧式函数继续默认串行。显式并行沿用 tool_calls 和 tool 回填。两包都验证了 MKV 上传、红蓝画面顺序、输入用量、流式结果和持久读回。外来 EBML 和仅音频文件返回 400，跨租户读回返回 404。Python 随包读取器通过 149 项，Node 6.34.0 与 7.47.0 各通过 177 项。四版 Python 的同步和异步入口及两版 Node 完成 80 次错误或读回回放。另用两包原始报文验证 100 组流式读取，其中完整流和缺失终态后按同 ID 取回各 20 组，另 60 组无恢复的截断、改写和事件缺失均拒绝。这些 SDK 回放未再次请求模型。 [流式回放](evidence/serve-runtime-safety-release-20261215/registration/mkv-stream-sdks.json) · [客户端合同](evidence/serve-runtime-safety-release-20261215/registration/packaged-readers.json) · [错误回放](evidence/serve-runtime-safety-release-20261215/registration/mkv-error-sdks.json)

服务可在新版主备包之间自动接管。升级从 rev782 显式执行，拒绝自动切回会丢失能力的旧包。SQLite 项目任务用源码工具分别审核和应用，服务切换不会代为改写任务。 [任务操作](../tools/project_tasks/README.md#双包切换前检查)

阶段 CI 用时 47.5 分钟，4,353 项合同通过。签封业务与 CI 重叠 5.8 分钟。停止态登记用时 55.8 分钟。从首次容量验证到登记完成共 114.0 分钟。受监护业务和任务迁移合计有 9.4 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 11.0 分钟，发布事务约 26.5 分钟。这些间隔包括校验和进程等待。登记期间还完成了 SDK 流式回放。 [时间依据](evidence/serve-runtime-safety-release-20261215/registration/registration-intervals.json)

### rev782 登记期间的来源、单项证据与旧包限制

**Responses 词元概率**　[概率回包与游标](evidence/serve-responses-probability-reader-20261215/README.md)完成 L1。六版 SDK 各回放 35 例。依赖该校验时，传入原始请求和 GET 选择器，先使用源码读取器。沿用既有随包 Responses 客户端发行条件。

**同一租约下的 CUDA 导入**　[跨进程额度、超额拒绝、补位与回收 L2](evidence/serve-mps-shared-admission-20261215/README.md)已通过。只影响诊断工具，不要求客户更换发行包。[单笔导入隔离](evidence/serve-mps-client-lifetime-20261214/README.md)和[外部导入拒绝后的计量反例](evidence/serve-mps-import-20261214/README.md)仍保留。

**工具后的最终答案**　[客户端六版 SDK 回放 L1](evidence/serve-responses-hosted-answer-20261215/README.md)通过。需要校验托管工具之后是否缺少结构化正文的客户可使用源码读取器，主备随包版本共用已有客户端发行组。

**对象写入**　[回执预留、落盘后取消和原样重试 L2](evidence/serve-object-write-budget-20261215/README.md)通过。低余量时大事务可在提交前拒绝。需要预构建版本时与读侧保护合并到一次 L3。

**对象回包**　[接收、解析、故障隔离与持续服务 L2](evidence/serve-object-reply-budget-20261215/README.md)通过。仅依赖大回包内存准入的预构建客户需要等资源保护组发行。与大字段恢复共用一次综合验收。

**大字段恢复**　[单条、列表、双客户 TLS 与原记录重读 L2](evidence/serve-payload-read-budget-20261215/README.md)通过。依赖恢复前预留的预构建部署，与既有资源保护组一同验收。普通部署无需等待整服务物理硬上限的后续工作。

**客户端动作核对**　[Python 和 Node 读取器 L1](evidence/serve-responses-action-reader-20261215/README.md)通过。补丁与本地命令在交付给调用方之前核对原始请求、输出项和终态。需要随包版本的客户与现有 Responses 读取器更新合并验收，共用一次综合发行。

**WebSocket 历史解析**　[原生与工具回填 L2](evidence/serve-socket-history-budget-20261215/README.md)通过。依赖大历史展开准入和低余量原通道重试的预构建部署，与现有资源保护组共用综合发行。累计 108 个原生输入变化，回退三项独有输入保持，六个迁移方向待实际包复核。

**Responses 结构化答案**　[客户端读取 L1](evidence/serve-responses-structured-reader-20261215/README.md)通过。使用源码 Python 或 Node 读取器时，需传入包含 `text.format` 的原请求。随包使用该检查的部署与已有 Responses 客户端组同时交付，原生服务与设备登记均未变。

**MKV 与 WebM 的备用视频轨**　[选轨、计时、快照和两次真实回答 L2](evidence/serve-matroska-selection-20261215/README.md)通过。依赖此能力的预构建部署与 MKV 接入共用同一次综合发行。主包累计 106 个原生输入变化，回退仍保留三项独有输入，六个方向需结合实际包复核。rev782 继续保持停止。R07 冷启动按用户决定继续暂缓，保留交接计划。

**Chat 结构化终态**　[客户端 L1 与持久任务升级 L2](evidence/serve-chat-structured-receipt-20261215/README.md)已通过。需要在终态检查 JSON 对象或根键的用户可使用源码客户端。rev782 两套随包读取器仍沿用旧行为。下一次综合发行同时更新两角色的 Python 和 Node 客户端，不依赖 R07 或外部模型。

**后台任务输入**　[队列、恢复和租户隔离 L2](evidence/serve-response-job-memory-20261215/README.md)已完成。依赖后台输入与其他业务共享内存准入的部署，需要下一次综合发行的新版引擎。现有登记服务可继续使用原队列限制。此项与 R07 维护、R09 宿主接管及外部模型无串行依赖。

**受控 CUDA 并发导入**　[两组映射、拒绝与补位 L2](evidence/serve-mps-import-admission-20261215/README.md)已通过。只改变验证工具，不触发发行。任意来源、驱动及私有服务器的实际设备分配仍缺可强制的总预算，R08 保留。常规单机部署无新增阻塞。

**长连接与 Live 的解析内存**　[原生合同和单连接 TLS 短验 L2](evidence/serve-responses-parse-memory-20261215/README.md)通过。继续归入现有资源组，常规部署无新增阻塞。主包累计 99 项原生输入变化，回退包保留 3 项独有差异，6 个迁移方向留待综合发行验证。登记的 rev782 仍保持停止。

**Batch 输入内存**　[文件读回、执行和结算 L2](evidence/serve-batch-memory-20261215/README.md)已通过。依赖该保护的预构建部署与大 JSON、入口转发共用既有资源组。主包累计 95 个原生输入变化，保留回退包 3 处独有差异，六个实包迁移方向尚待综合发行。rev782 继续保留。

**发行来源复核**　[按条件检查 12 组记录的 L1](evidence/serve-release-impact-20261215/README.md)已完成。当前没有新增的常规部署阻塞或发行排期。rev782 的长稳入口于 2026-12-15 01:12 在停止态再次核对了主包与源码，模型操作为零。长稳实跑仍由用户自行安排，开跑时须重新检查 12 GiB 空间余量。R07 独占维护继续暂缓。

**Chat 概率回执**　[客户端 L1 与历史任务升级 L2](evidence/serve-chat-logprobs-binding-20261215/README.md)已完成。依赖概率与候选严格匹配时可使用源码客户端，历史任务需显式迁移。预构建客户在既有综合发行时同步更新主备包，两包各 203 个分发位置仍有 19 处需更新。

**大 JSON 解析**　[并发准入和真实 TLS L2](evidence/serve-json-admission-20261215/README.md)已通过。rev782 只有旧限制，密集 token 数组可能占用远超正文的内存。依赖该保护的部署与正文扩容、网关转发共用资源组的综合发行窗口和六条实际迁移。小请求及独立客户端工作无需等待。

**引擎正文扩容**　[固定长度与分块压力 L2](evidence/serve-body-growth-20261215/README.md)已通过。rev782 尚无新检查，余量紧张时应限制大请求的大小与并发。需要共享预留时，与同组网关改动一起交付。临时测试策略的 8 MiB 客户端上限不改变已登记配置。

**Chat 语音回包**　[JSON、SSE 与工具日志](evidence/serve-chat-audio-binding-20261215/README.md)的源码 L1 和旧任务显式升级 L2 已通过。依赖语音结果和工具执行的应用可先使用新版源码客户端。rev782 包内读取器仍可能接受缺失或与请求不符的语音，随包更新纳入既有综合发行。

**大请求网关缓冲**　[定长、分块与中途断开 L2](evidence/serve-ingress-relay-20261215/README.md)已通过。rev782 仍可能在网关和引擎同时保留完整请求。依赖此内存改进的部署，在下一次综合发行同步换用主备引擎和网关，沿用现有六个迁移方向。独立开发可继续。R07 冷启动仍按用户决定等维护窗口。

**Responses 错误字段**　[三入口凭据检查](evidence/serve-credential-param-20261214/README.md)已在 Thor 验证。原生字段合同改动没有启动模型。依赖精确 `error.param` 的客户端在旧包上需同时检查两个字段。沿用原有协议发行组，[当前迁移预演](evidence/serve-credential-param-20261214/preview.json)保留六条实包待验方向。

**大请求与可选模型并行**　[共享内存预留及断开回收](evidence/serve-body-headroom-20261214/README.md)通过 L2。需要这项保护的部署在原有资源组随两包升级，沿用 12 组条件和一个 L3 窗口。[当前预演](evidence/serve-body-headroom-20261214/preview.json)保留六条实包迁移待验。普通受控文本部署可沿用 rev782。

**Chat 请求时间**　[请求参数、预检和工具恢复](evidence/serve-chat-deadline-20261214/README.md)已通过客户端 L1 和旧任务显式升级 L2。源码客户端可直接使用。不允许使用独立源码且要求 Python 超过 20 分钟的请求或 Node 发送前校验时，随既有客户端组执行一次 L3。和 R07 维护窗口无依赖。

**原生 TLS 网关**　[描述符耗尽后恢复](evidence/serve-ingress-pressure-20261214/README.md)使用独立 CPU 后端通过 L2。和下项共用原资源组的发行条件。最新入口身份取自[网关记录](evidence/serve-ingress-pressure-20261214/ingress.json)。不改变已验模型程序、协议摘要和轻量分发清单。

**连接资源不足**　[接入压力和原进程恢复](evidence/serve-http-pressure-20261214/README.md)通过源码 L2。要求任务数或文件描述符耗尽时保留模型的部署，需在既有资源组 L3 更新两包。沿用原有 12 组条件。[最新协议预演](evidence/serve-http-pressure-20261214/preview.json)保留 6 个双包迁移方向。此项不依赖维护窗口、外部模型资源或长稳运行。

**Chat 凭据**　[请求和取消令牌的成对验证](evidence/serve-chat-request-credentials-20261214/README.md)已完成客户端 L1 与历史任务迁移 L2。需要随包客户端在提交前拦截错误凭据的部署，随原客户端组更新。源码任务升级独立执行，不依赖新设备包。

**内存回收阈值**　[逐级检查 memory.high 与 memory.max](evidence/serve-optional-high-20261214/README.md)已通过源码 L2。要求新可选任务在回收阈值前被拒的部署，需在原有预构建组中更新两包程序及协议身份。[最新迁移预演](evidence/serve-optional-high-20261214/preview.json)保留六个待验方向，不增加独立发行周期。

**任务名额与升档**　[满额但尚无拒绝的恢复判断](evidence/serve-task-headroom-20261214/README.md)通过源码 L2。下一次综合发行沿用资源压力组的窗口，[最新预演](evidence/serve-task-headroom-20261214/plan.json)替换两个控制器相关文件的身份。只在要求此保护的部署上阻塞，不新增发行窗口。

**共享内存准入与继承限制**　[12 类隔离进程的共享准入](evidence/serve-isolated-worker-memory-20261214/README.md)与[更严格的部署限制](evidence/serve-worker-inheritance-20261214/README.md)已通过源码 L2。依赖多类进程并发保护或保留较低软限制的部署，应使用下一次综合发行验收的程序。沿用现有 12 组条件，当前协议预演有 81 处变化，独立回退保留 3 处差异。六个迁移方向均待实际双包验收。

**通话与向量模型共存**　[子进程共享准入](evidence/serve-live-worker-memory-20261214/README.md)已通过源码 L2。需要该保护的部署与以下两项实时服务改动共用同一次 L3，仍为 12 组交付条件。下一次分发预演须使用[新的三程序记录](evidence/serve-live-worker-memory-20261214/workers.json)，取代下文旧预演的输入。仅 SIP 音频程序摘要改变。rev782 未提供这项保护，普通文本部署可沿用。

**可选实时通话**　[媒体退出回收](evidence/serve-media-retirement-20261214/README.md)已通过源码 L2。若部署要求在无新请求时回收延迟退出的媒体进程，rev782 两包需要随已有实时服务组升级。沿用同一 L3 窗口，普通 Chat 部署无新增依赖。

**可选电话接入**　[入站中继独立恢复](evidence/serve-sip-recovery-20261214/README.md)已通过源码 L2。rev782 在读取线程创建失败后可能仍报告就绪，信令进程丢失后不能自动接管。需要电话接入持续可用的部署，应随下述第 12 组升级主备服务，不单独发行。更新后的[迁移预演](evidence/serve-sip-recovery-20261214/preview.json)仍有六个方向待签封实包核验。两包各 11 份 schema 中，配置、消息与打包版 OpenAPI 需[同步更新](evidence/serve-sip-recovery-20261214/declarations.json)。

**十二组交付条件的分发预演**　[冻结输入及命令](evidence/serve-live-distribution-20261214/README.md)已按 L1 核对。每包的 203 个位置仍有 19 处需更新，另行核对可选媒体的三个程序。部署依赖新版媒体保护时，使用该组 v2 计划复核两个角色。复用原生协议及六个迁移方向的预演，实包与受管业务留在同一 L3 窗口。

**冻结后的增量**　[实时连接预留总量](evidence/serve-realtime-headroom-20261214/README.md)已通过 L2。[实时连接与辅助模型的双向准入](evidence/serve-auxiliary-reservations-20261214/README.md)和[加载中途的复核](evidence/serve-asset-transfer-20261214/README.md)也已通过 L2。rev782 对多连接或与按需加载同时发生的内存申请缺少合计复核。[采样期间加载完成的复核](evidence/serve-memory-observation-20261214/README.md)已通过 L2，归入同一项。[CPU 辅助进程默认隐藏 CUDA](evidence/serve-worker-visibility-20261214/README.md)已完成 L2。[三个实时工作进程的地址空间保护](evidence/serve-live-address-space-20261214/README.md)已完成 L2，同组核对两包的可选媒体程序与受管通话。部署依赖这些保护时需先更新随包服务。此项单列在原 11 组之后，纳入下次相关综合发行比对，不追加独立发行。

**一次综合发行的输入基准**　[已核对 11 组条件与 27 份回执](evidence/serve-recovery-distribution-20261214/README.md)。b2fc34aa6 为差异基准，未安排设备发行。独立 L1 小改预计每组 1～2 小时，仅复核受影响合同。涉及内存、调度或恢复的 L2 组合按每组约半个工作日预留。需要随包交付时，先核对后续变化，实际双包、迁移、受管业务与停机登记共用一次 L3 窗口，输入齐备后约 2～4 小时。下表七项按各自资源推进，R07 按用户决定继续暂缓。

**带升档意图重启**　[升档中断实机记录](evidence/serve-pending-promotion-20261214/README.md)通过 L2。依赖此能力的部署与已有资源压力修复合批更新控制器、选档逻辑和资源客户端。rev782 两包即使只用主机内存判断，也可能等待主档余量。

**资源组压力后的自动升档**　[进程或线程创建被拒后的恢复判断](evidence/serve-pid-pressure-20261214/README.md)同样需要新版资源采集客户端。使用独立资源组与主、轻两档自动恢复的部署，若要求组内 OOM 后必须重新满足恢复时长，需要新版控制器与采集客户端一起进入预构建包。rev782 两份包在相同内核记录上均过早提议升档，收到回执后也会忽略新压力。未启用独立资源组时，若要求排空前复核主机内存，同样需要本次控制器更新。[排空前复核](evidence/serve-promotion-handoff-20261214/README.md)。源码 L2 已通过，随下次综合发行核对。此项和下方十个条件共用一个窗口，冻结及输入齐备后预计合计 2～4 小时。七项外部依赖不变。[实际 OOM 与决策回放](evidence/serve-pressure-recovery-20261214/README.md)

**MKV 输入**　源码 L2 已通过。rev782 两份包遇到纯音频 Matroska 和未知 EBML 类型时可能等到 408。必须从已发行包发现 MKV 或可靠地在解码前拒绝这两类文件的部署需升级服务端。无此需求的现网及独立客户端工作继续推进。[对照与回放](evidence/serve-matroska-input-20261214/README.md)

**独立签发与验收入口**　配置恢复标记的检查现覆盖具有原租约的独立签发进程，读取失败也会阻止本次验收启动。外层驱动已能按原用户身份核验主包。L2 完成，随包独立签发归入下方同一项升级。实际冷启动仍依赖维护窗口。[原故障和主机检查](evidence/serve-cold-lease-checks-20261214/README.md)

**配置恢复与启动**　R05、R07、R09 的恢复标记准入已通过 Thor L2。rev782 遇到 `.recovery-required` 时应先由配置恢复方持原租约完成核实。依赖服务自动拦截新启动的部署需在下一次综合发行中一起升级控制器、外层监护、执行和设备管理入口。[启动、等待和停止记录](evidence/serve-lease-recovery-marker-20261214/README.md)。

**Responses 工具调用与发现**　[混合工具额度与流式输入](evidence/serve-hosted-call-budget-20261214/README.md)已完成 L1。rev782 上可先使用源码读取器和原请求，预构建需求并入同组。[Assistants 工具流对照](evidence/serve-assistant-stream-binding-20261214/README.md)已验证同一组客户端的 Assistants 执行步骤和原请求回填。[模型与历史身份](evidence/serve-response-context-20261214/README.md)已覆盖 JSON、流式与存储续读。源码 L1 已通过，现可对接 rev782。在查询和续读时传入含 `input` 的原请求。读取器核对完成状态、调用数量、搜索回填、可见工具的生效顺序和程序执行结果。应用须补查不可见历史并核准执行。只允许使用随包读取器的部署在下次综合发行一起升级。两份包各自的摘要均已核对，未另行构建或登记。[调用次数与终态](evidence/serve-responses-call-limits-20261214/README.md) · [工具发现与断流](evidence/serve-response-tool-discovery-20261214/README.md) · [程序调用与回填](evidence/serve-response-program-binding-20261214/README.md)

**工具选择与记录恢复**　Python 和 Node 源码在返回计划前核对原请求，Python 恢复时按保存的请求复核。L1 回放、L2 状态升级已通过。rev782 若允许使用源码客户端，可直接使用新检查。要求随包交付时与其他条件共用下次综合发行。[工具选择与历史记录复核](evidence/serve-chat-selection-20261214/README.md)

**旧式严格函数**　源码 L2 通过。rev782 的客户端可使用现代严格声明。若必须向预构建服务提交 `functions[].strict` 并读取旧回包，需把这一项并入下次综合发行，与其他条件性限制共用 L3 窗口。两种路径均可保留旧历史。[严格旧函数与实机回填](evidence/serve-legacy-strict-20261214/README.md)

**客户端执行工具、预检与取消**　[请求与回包对照](evidence/serve-chat-stream-projection-20261214/README.md)已覆盖流式选择与桥接用量。rev782 旧客户端请传明确的布尔流标记，普通请求省略流选项。[显式取消](evidence/serve-client-cancel-20261214/README.md)已补齐 Node 入口和 Python 受理校验，[原流终态 L2](evidence/serve-mps-client-lifetime-20261214/README.md)已通过，随包交付计入本项。Node 源码客户端在返回工具计划前核对 HTTP 200、媒体类型和错误字段。Python 源码客户端按发送时的模型名、请求 ID 和候选数核对回包，预检还固定录音段数。rev782 两份随包客户端仍有旧行为。使用旧版 Python 时，预检返回前请保留原请求及嵌套消息不变。独立客户端 L1 和持久任务显式源码升级 L2 已通过。若必须随包部署，沿用同一个 L3 窗口。[工具回放](evidence/serve-chat-http-contract-20261214/README.md) · [预检与任务升级](evidence/serve-preflight-binding-20261214/README.md)

**可选宿主接管**　依赖准备期间撤销授权或辨别策略写锁冲突的部署，应在下一次综合发行时交接新版受保护宿主入口。已登记包和旧副本保持原样。L2 的进程接管、停服及重授权已通过，整机重启仍待窗口。[宿主接管实机对照](evidence/serve-host-policy-probe-20261214/README.md)

**可选独立设备域**　创建或撤销中断后若仅余一个空目录，rev782 两份管理器的撤销都会失败。可直接使用[源码管理入口](evidence/serve-cold-path-20261214/README.md)恢复。L2 已通过，要求使用包内管理器的部署随下一次 L3 更新。普通服务不依赖此入口。

**流式工具调用**　使用 rev782 时，执行工具前应由新版 Node 源码客户端或现有 Python 客户端校验分片。L1 已通过。如果部署必须使用随包 Node 客户端，这一项和下述服务端修复可以共用下一次 L3 窗口。[单工具与并行工具回放](evidence/serve-chat-stream-identity-20261214/README.md)

**条件性部署限制**　如果助手历史同时含有 `reasoning` 和 `reasoning_content`，且其中一个为 `null`，rev782 两份包的审核或 Evals 可能漏掉另一个字段的文本。使用新版源码客户端，或只发送有值的字段。允许不受控调用方直接提交这类历史且依赖审核的部署，需要先升级服务端或在入口验证字段。 [验证记录](evidence/serve-history-alias-projection-20261214/README.md)

客户端 L1、持久任务升级与服务端 L2 已通过。现有持久项目任务可在 rev782 上显式升级客户端。新原生候选具有独立协议摘要，现有六条跨包迁移许可继续只适用于原版本对。必须使用含该修复的预构建包时，冻结后按同类双包发行预留 2～4 小时。该条件不改变下表中的七项外部依赖。

rev782 主包与独立回退包均已登记。七组预构建需求已逐项核对。两份包各验证两种容量配置，加上两次受管业务，共完成 40 个原生 TLS 请求、14 次生成。停止态登记启动模型 0 次，13 份客户与恢复状态保持不变。 [设备回执](evidence/serve-inference-contract-release-20261214/issued.json) · [分组证据](evidence/serve-inference-contract-release-20261214/registration/conditions.json) · [长稳入口](evidence/serve-inference-contract-release-20261214/registration/operator-readback.json)

原生预检可核对媒体输入、协议与模型名称。Chat 和 Batch 可在已转写的录音上设置缓存断点。Chat 支持历史语音引用、空工具字段与可空响应格式。Python 和 Node 客户端可以核对审核、语音、工具与流式文字。使用 Responses 时，只有在同一授权历史中能唯一匹配待回填函数，才可省略调用 ID 或传空值。未提供封装总时长的 WebM 需要可靠的末帧时间区间。普通受控内网部署可用。Qwen4-35B-A3B 适配按用户决定暂缓。

### 合批前的预估与依赖

迁移准备 L1 已完成。可以在候选源码配置完成时和构建、CI 同时核对六个方向，旧包与新包的真实接续仍依赖签封后的实际程序。若六个方向均需补验，可按五次启动、十二次 Chat 合用一个 L2 窗口，预计准备就绪后约 10～20 分钟，包含在综合发行的预计时长中。[历史复核与组合顺序](evidence/serve-transition-preparation-20261214/README.md)

L1 的 8 个文本请求驱动已消除手工预构建依赖。合并检查按影响范围选取套件，公共探针变更共用一次构建。独立业务驱动不依赖前次发行。需要真实分词器的媒体预检仍使用专门入口。[共享请求探针](evidence/serve-shared-contract-probe-20261214/README.md)

旧式函数显式并行的输入及客户端 L1、原生与恢复 L2 已完成。复用已验现代工具路径，旧默认不变。预构建原样接收旧输入与旧式严格函数合批，无独立发行依赖。[并行函数与真实回填](evidence/serve-legacy-parallel-20261214/README.md)

客户端 L1 已覆盖跨目录的 Node SDK 桥接、项目资料查询、审核和日志读取。相关改动才选取这些用例，选中的 Chat 套件共享一次固定版本 SDK 准备。原有关键改动的实机门槛不变。[客户端跨目录回归](evidence/serve-client-receipt-binding-20261214/README.md)

旧函数历史中的空数组兼容按 L1 字段合同和 Thor L2 原生及恢复对照完成。rev782 可使用新版源码客户端。要求随包直接接收该输入时，与既有旧式严格函数修复一起交付，不增加发行轮次。[助手历史输入对照](evidence/serve-chat-nested-history-20261214/README.md)

多候选数量检查 L1 和恢复 L2 已完成。rev782 两份包内的 Python 客户端存在数量类型差异，归入已有客户端交付项。独立日志恢复直接使用新版源码。[多候选恢复记录](evidence/serve-chat-choice-recovery-20261214/README.md)

旧式声明转换的 L1 和持久任务派发保护的 L2 均已完成。两者可直接使用源码，持久任务通过计划和摘要显式升级。无需新增双包发行。[旧函数迁移和任务恢复](evidence/serve-legacy-migration-20261214/README.md)

工具声明、单次和并行回填、旧函数历史的条件空值 L1 已完成。旧式严格声明在后续源码已补齐。rev782 显式并行仍需现代声明，六组保留旧历史的现代声明对照已通过。其他工具、媒体及回包组合继续跟踪。[工具字段与迁移矩阵](evidence/serve-chat-tool-presence-20261214/README.md)

局部客户端和协议按 L1 做受影响用例。状态、恢复、推理、内存和调度按 L2 做针对性实机及组合测试。相同身份及依赖的证据直接复用。只有设备预构建需求合为 L3 后才运行完整 CI、签封、登记及交接，输入齐备后预计 2～4 小时。合入仍需通过受保护检查。双包共用设备租约，登记依赖阶段 CI、双包资格和设备状态核对。独立源码无需等待。

并行视觉工具结果的断流续读已按 L1 完成。两版 Node SDK 在两份包的持久记录上完成 36 次原生 HTTP 读取，覆盖中段、最后一帧、空后缀及租户隔离。 [游标与回包复核](evidence/serve-integrated-recovery-release-20261213/registration/cursor_verify.py)

rev776 的程序化 Python 在容器里读取项目 MP4，写出带标记的 1,888 字节视频。严格 JSON、文件引用、两次下载和持久回放均与原件核对。其他租户请求已有及缺失文件均得到 404。成功短验用了 1 次模型启动、9 个 HTTPS 请求，取得 41 个流事件，设备租约 173.1 秒。 [业务回执](evidence/serve-program-video-artifact-20261213/README.md)

现有后端的聊天默认值与显式空值、工具输入输出、应用历史、错误和恢复组合仍列于 A01、A07、A08、A09、A11、A12。具备原始报文的客户端组合可独立排 L1，每组预计 1～2 小时。涉及运行状态的组合排 L2，按实际调用链预留设备窗口。音频与 shell 工具有 6 个事件已完成六版 SDK 的 L1 读回。普通用户消息的 37 个 Chat 顶层字段也已完成 L1，带工具和媒体的条件组合单列。 [原始事件与字段矩阵](evidence/serve-audio-shell-event-matrix-20261213/README.md) · [Chat 省略与空值](evidence/serve-chat-null-contract-20261213/matrix.csv)

rev778 从首组容量租约到登记结束用了 113.5 分钟。上一版 rev776 用了 2 小时 33 分钟，含首次 CI 失败、修复及再验证。下一次综合发行在已有修复确需预构建部署时排期，输入齐备后同类双包窗口预留 2～4 小时。局部协议或客户端变动通常预留 1～2 小时做 L1，独立源码与定向验证可直接从主线推进。若涉及推理优化，另按已定性能规范验收。 [rev778 发行计时](evidence/serve-tools-stream-release-20261213/issued.json) · [rev776 发行计时](evidence/serve-integrated-recovery-release-20261213/issued.json)

### rev782 历史交接

rev782 主包与独立回退包均已登记。七组预构建需求已逐项核对。两份包各验证两种容量配置，加上两次受管业务，共完成 40 个原生 TLS 请求、14 次生成。停止态登记启动模型 0 次，13 份客户与恢复状态保持不变。 [设备回执](evidence/serve-inference-contract-release-20261214/issued.json) · [分组证据](evidence/serve-inference-contract-release-20261214/registration/conditions.json) · [长稳入口](evidence/serve-inference-contract-release-20261214/registration/operator-readback.json)

主包与回退包分别以 Python 2.8.1 和 2.33.0 完成真实资料查询，在回填时分别省略子调用 ID 和显式传 null。受管服务还各自识别了红转蓝的 VP9 WebM，预检和实际使用均为 983 个输入 token。随包管理器已在空的临时资源域中生成两份 v6 控制器配置，未启动模型，随后移除了临时域。 独立源码任务工具已逐项复核两包的六条主名迁移路径。实际切换仍需显式审核和应用迁移计划。

阶段 CI 用时 43.0 分钟，通过 4,293 项原生合同。与受管业务重叠 6.7 分钟。停止态登记用时 55.3 分钟，从首次容量验证到登记完成共 106.2 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49175295741)

阶段 CI 期间，[#546](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/546) 完成了另外五条主名任务迁移路径的验证与合入。安装后再次逐项比对，六条已登记路径均匹配。切换时仍需[检查具体任务的来源和摘要](../tools/project_tasks/README.md#双包切换前检查)。 [合入时间](evidence/serve-inference-contract-release-20261214/registration/parallel-source-work.json) · [迁移核对](evidence/serve-inference-contract-release-20261214/registration/installed-task-transitions.json)

### rev780 登记期间的源码分项与当时限制

以下为原始验收边界。相关随包需求已在 rev782 合批交付。

| 范围 | 级别及出件条件 | 依赖与预计时间 |
|---|---|---|
| Responses 流式文字与拒答、历史补查和断流恢复 | L1 已通过 | 向源码读取器传入含 `stream: true` 的原请求，随包要求与工具及语音读取器一同发行。[断点与文字核对](evidence/serve-response-text-replay-20261214/README.md) |
| Responses 客户端核对工具选择与声明 | L1 已通过 | 向新版读取器传入原请求。与事件读取共用已有的随包发行条件。[请求对照](evidence/serve-response-tool-policy-20261214/README.md) |
| Responses 函数结果省略 ID、历史与错误下标 | 关联、读回和任务升级 L2，SDK 与下标 L1 已通过 | rev780 传原 ID 即可。必须接收无 ID 回填的预构建服务并入下次 L3。[唯一关联、拒绝与恢复](evidence/serve-response-result-binding-20261214/README.md) |
| Responses 函数和自定义调用的参数与身份 | L1 已通过 | 传入原请求启用。只允许随包客户端时，与语音和审核共用下一次 L3。[九份工具记录与断流恢复](evidence/serve-response-call-identity-20261214/README.md) |
| Responses 语音终态与分片恢复 | L1 源码与声明已通过 | 可直接采用源码读取器。随包限定的部署与审核读取器共用下一次 L3。[录音、异常样本与 24 个中断位置](evidence/serve-response-audio-reader-20261214/README.md) |
| Responses 审核、历史读取与游标 | L1 源码和公开声明已通过 | 传入创建请求即可接入。只允许随包读取器时与 Chat 共用下一次 L3，无需单独发行。[原件、异常样本与断流续读](evidence/serve-response-review-20261214/README.md) |
| Chat 审核与工具日志恢复 | 客户端和声明 L1、持久任务 L2 已通过 | rev780 可直接配合新版源码客户端。审核应用必须使用随包读取器时，随下一次 L3 交付。[原始回包、反例与旧任务](evidence/serve-review-terminal-20261214/README.md) |
| 两种旧协议上的项目只读任务 | L2 已通过，显式升级路径可用 | 只需已登记精确版本对，rev780 主名任务可直接升级至 WebM 源码引擎，跳过中间部署。[两次接管与适用范围](evidence/serve-task-media-upgrade-20261214/README.md) |
| 录制完成但没有总时长的 WebM | 客户端 L1、时间轴和持久化 L2 已通过 | 可与其他开发并行。源码可用，直接接收此类录制文件的预构建部署随下一次 L3 合批。[时间轴、文件和流式读回](evidence/serve-webm-timeline-20261214/README.md) |
| 已保存的助手语音与工具回填 | 客户端 L1、任务源码升级 L2 已通过 | rev780 两包可直接传音频 ID。交由客户端从完整语音回答提取 ID 时，使用新版源码或与其他历史字段一同取包。[六版回放和任务交接](evidence/serve-audio-history-client-20261214/README.md) |
| Chat 名称发现、v4 和持久任务恢复 | L1 和 L2 已通过，源码可用 | rev780 可配合新版 Node 源码客户端使用主名。需随包 Node 发现、别名发现或固定该候选协议恢复的部署，随下一次有需求的 L3 合批，预留 2～4 小时。[真实中断、双包读回和六版 SDK](evidence/serve-model-discovery-20261214/README.md) |
| 空输出格式、非解析模式和工具／媒体历史 | L1 已通过，独立声明可用 | rev780 客户端可省略空格式。需要预构建声明时归入下行同一组。[声明差分与使用边界](evidence/serve-chat-history-shapes-20261214/README.md) |
| 录音与 PDF 的 Chat 预检、协议摘要及别名 | 声明与客户端 L1、原生定向实机及旧任务 L2 已通过 | 源码客户端可读 rev780 的未固定摘要录音回包。要求原生预检确认摘要与别名或只能使用随包新声明时，与其他已验改动合批发行。 [原始回包及客户端验收](evidence/serve-preflight-plans-20261214/README.md) |
| 音频输入缓存断点、工具回填与客户端空调用字段 | 原生 L2、客户端 L1 和旧任务迁移 L2 已通过 | 原生候选基于 rev780，待有相应部署需求时随一次综合发行取包。源码客户端可立即使用。 [机器记录与迁移](evidence/serve-chat-audio-cache-20261214/README.md) · [Batch 恢复后的坐标与预算](evidence/serve-batch-audio-boundary-20261214/README.md) |
| Chat 创建时间、实际服务档位及旧任务读回 | 客户端 L1、持久化 L2 已通过，源码可用 | 6 份实机回包与 3 份历史数据库均已复核。正式升级入口读回原答案，重复应用未新增工具执行。[验收](evidence/serve-chat-envelope-20261214/README.md) |
| Chat 业务标签与近期任务源码升级 | 字段 L1、持久状态 L2 均已通过，源码可用 | 5 份原始报文、4 个源码身份、16 个任务和 4 份快照已核对。需升级正在使用的持久任务时，可直接使用显式迁移入口。[结果及适用版本](evidence/serve-task-source-upgrade-20261214/README.md) |
| 高精度工具日志的写入、重开与中断接管 | L2 已在 Thor 文件系统通过，源码读取器和写入器可用 | 三个持久化边界已验，可与客户端字段开发并行。 [精度和业务结果](evidence/serve-chat-journal-numbers-20261214/README.md) |
| Chat 工具结果分段、旧式函数空结果、错误参数反馈和已有回执读取 | L1 已通过，源码客户端可用 | Python、两版 Node SDK 和原生提示回放完成。需要预构建交付的部署随下一次综合发行取包。 [原件与使用方式](evidence/serve-chat-tool-history-20261214/README.md) |
| 观测线程、资源域启动、旧式 MOV 与异步工具／历史读取器 | L1 客户端、L2 源码和同一次 L3 均已通过 | rev780 的独立两包均已可供部署。 [签封业务](evidence/serve-observer-mov-release-20261213/registration/managed.json) · [已安装管理器](evidence/serve-observer-mov-release-20261213/registration/installed-resource.json) |
| 流式心跳、程序化工具与可选宿主清理 | L1/L2 已按影响范围完成，三项共用一次 L3 | 已登记 rev778，可接入后续开发。[实包与回退](evidence/serve-tools-stream-release-20261213/registration/packages.json) |

### rev780 历史交接

已登记 rev780。主包和独立回退包都能从实际安装的管理器生成 v6 资源域启动配置。两包均通过真实项目工具回填与旧式 MOV 上传、流式识别及持久读回，错误视频返回 400，其他租户读取返回 404。四组容量与两次受管业务共 40 个公开请求、14 次生成。停止态切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-observer-mov-release-20261213/issued.json) · [两份包](evidence/serve-observer-mov-release-20261213/registration/packages.json) · [已安装管理器](evidence/serve-observer-mov-release-20261213/registration/installed-resource.json)

同一提交的阶段 CI 通过 4,280 项，用时 51.8 分钟。受管业务与 CI 重叠 5.5 分钟。停止态登记用时 54.4 分钟，从第一组容量到登记结束为 115.4 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49119333485)

音频与 shell 的事件矩阵在阶段 CI 期间合入，Chat 37 个字段的默认和空值合同在设备登记期间合入。 [两次主线合并及时间](evidence/serve-observer-mov-release-20261213/registration/parallel-source-work.json)

### rev778 历史交接

Thor 已登记 rev778。长工具调用心跳、程序化工具严格读取与可选宿主定时器清理已进入主包和独立回退包。四组容量与两个受管包共处理 46 个公开请求、14 次生成。两包的真实视频调用耗时 138.5～138.8 秒，分别收到 27 和 27 个心跳，回放与下载一致。设备按 STOPPED 意图登记，切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-tools-stream-release-20261213/issued.json) · [原始受管业务](evidence/serve-tools-stream-release-20261213/registration/managed.http.tar.gz) · [长稳入口](evidence/serve-tools-stream-release-20261213/registration/operator-readback.json)

阶段 CI 共 4,277 项合同通过，用时 48.7 分钟，受管业务与其重叠 10.1 分钟。停止态登记的独占租约用时 54.0 分钟。从首个容量租约到登记结束共 113.5 分钟。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49093911247)

### rev776 历史交接

Thor 已登记 rev776。主包和独立回退包均已通过交接写作、同线程续问与并行视觉工具回填。四组容量共 56 个公开请求，两次受管服务共 34 个请求。四版 Python 的同步、异步接口和两版 Node 对这两份包及选配恢复线程完成 60 次原始流读回。设备登记保持 STOPPED，模型启动 0 次，13 份客户和恢复文件均已核对。 [设备登记](evidence/serve-integrated-recovery-release-20261213/issued.json) · [实际包与回退](evidence/serve-integrated-recovery-release-20261213/registration/packages.json) · [可选 MPS](evidence/serve-integrated-recovery-release-20261213/registration/optional-mps.json)

第一轮阶段 CI 通过 4,275 项原生合同，与受管业务重叠 4.4 分钟，随后在 2 项 MCP 历史合同处失败。修复后，阶段 CI 在精确提交上通过 4,275 项原生合同，用时 43.8 分钟。两份实际包均与修复提交中固定的清单一致。停止态登记用时 53.4 分钟。 阶段 CI 期间，普通 PR [#509](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/509) 已合入，将这 8 项历史合同提前到受影响改动。 普通部署使用直接 CUDA。另有显式选择的私有 MPS 文本配置，可复用同一主程序。私有计算服务退出后，守护进程在 63.5 秒恢复业务；恢复前、后的 JSON 和恢复后的 SSE 均成功。跨进程共享物理内存硬上限仍待设备强制接口。

### rev774 历史交接

Thor 已登记 rev774，主包与独立回退包均已交付 Assistants 的采样默认值、空线程、中断消息、失败步骤和随包读取器。四组容量及两次受管服务共启动 6 次模型、处理 82 个公开请求。六次取消均保留了部分拒答，同一进程随后均答出 42。设备登记保持 STOPPED，0 次模型启动，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-assistants-terminal-release-20261213/issued.json) · [双包及模型质量边界](evidence/serve-assistants-terminal-release-20261213/README.md)

精确提交的阶段 CI 用时 49 分 0 秒，4,265 项原生合同通过。与受管业务重叠 4 分 1 秒。停止态登记用时 52 分 47 秒。从首轮容量租约到设备登记释放，总墙钟时间为 110 分 44 秒。 [完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49030243192) · [并行源码修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/497)

### rev772 历史交接

Thor 已登记 rev772。主包与独立回退包均支持 Assistants 检索开始及文件引用增量，启用托管 shell 网络时都能在供应商返回 401 后阻止默认 SDK 重复提交。签封前后的成功短验共 76 个公开请求。设备登记保持 STOPPED，0 次模型启动，13 份受保护状态逐一核对。 [登记](evidence/serve-citations-provider-release-20261213/issued.json) · [受管业务](evidence/serve-citations-provider-release-20261213/registration/managed.json)

阶段 CI 用时 38 分 53 秒，与受管业务重叠 5 分 47 秒。停止态登记用时 52 分 10 秒。登记期间，消息字段的 L1 回归已独立合入主线。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49009858909)

### rev770 历史交接

Thor 已登记 rev770。主包及独立回退包均可通过程序工具调用 Python，读取项目文件并返回严格 JSON。四个容量样本、两次受管服务共完成 6 次生成和 42 个公开请求。两个 Node 版本分别直连受管服务，四个 Python 版本用各包原始 JSON 和 SSE 验证了默认读取及随包严格类型。设备登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态均经核对。 [设备回执](evidence/serve-python-runtime-release-20261212/issued.json) · [客户端与业务](evidence/serve-python-runtime-release-20261212/README.md)

首轮 CI 用时 32 分 56 秒，其中受管业务并行 7 分 45 秒。修正对话合同后的 CI 用时 43 分 19 秒，停止态登记的独占租约用时 51 分 41 秒。 [完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48987785849)

### rev768 历史交接

Thor 已登记 rev768。主、回退两包均已交付工具与持久历史的凭据隔离、受控 HTTPS 工具读取以及 Code Interpreter 和 Evals 的授权修复。登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-container-count-release-20261212/issued.json) · [双包容量与受管业务](evidence/serve-container-count-release-20261212/README.md)

### rev766 历史交接

Thor 已登记 rev766。主包和独立回退包均提供原生 Responses PCM 音频、离线 shell 直接及程序子调用、持久回放和可选解释器。切换时设备保持 STOPPED，模型启动 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-audio-shell-release-20261212/issued.json) · [业务、双包及回退证据](evidence/serve-audio-shell-release-20261212/README.md)

四个容量样本和两次受管服务共生成 6 次，完成 42 个公开请求。首次尝试在比对 SSE 保活注释时停止，原记录保留。容量与受管租约分别用时 4 分 19 秒和 7 分 4 秒。阶段 CI 首次因 SDK 夹具失败，修正后用时 39 分 40 秒，4,220 项原生用例全部通过。停止态登记用时 50 分 23 秒。用户长稳入口已核对，实跑为 0 小时。 [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48936484601) · [分项计时](evidence/serve-audio-shell-release-20261212/issued.json)

### rev764 历史交接

Thor 已登记 rev764。主包、独立回退包均提供分块上传、助手混合正文与拒答、存储读回及工具回填。受管服务的 JSON 和 SSE 均答出验收时的发行号 762。消息声明修正后复核了 14 个原请求及 28 个畸形输入；登记保留停止意图和 13 份客户与恢复状态。 [设备回执](evidence/serve-chat-uploads-release-20261212/issued.json) · [业务实测与封包修正](evidence/serve-chat-uploads-release-20261212/README.md) · [完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48885749439)

设备登记前的业务验收共 6 次正常启动、14 次生成和 64 个公开请求。另有一次因 NVML 查询超时退出，原记录独立保留。随包管理器可处理 rev760 到 rev762 的视频声明迁移。源码主线另有 Node 压缩进度类型声明，下一次有运行时部署需求时再随包交付。

受管服务实测与阶段 CI 实际重叠 5 分 52 秒。设备的 32 个发行副本槽、18 个版本登记槽和 128 个事务槽均已占满，原生命令各归档一份非活动记录，保留内容及 inode。停止态租约共 59 分 18 秒。 [计时与归档回执](evidence/serve-chat-uploads-release-20261212/issued.json)

对一条已归档登记做独立 CPU 调用分析，47.30 秒中有 42.11 秒位于容量资格历史校验。18 条旧登记的 36 份主、回退清单共引用 72 个容量文件，其中有 44 份不同内容。 [只读调用记录](evidence/serve-chat-uploads-release-20261212/registration/retention-profile.json)

### rev762 的历史交接

2026-12-12，Thor 已登记 rev762。主包清单 SHA-256 为 `9ca21825bb578ff5957dd1c140c797824e9f64f3509fbe9ec5bb08a8d9ef6ac3`，独立回退包为 `621840da494f8454266c77c0b8f0aee8af55b057cdf3ff4590ac93a17f94b31a`。登记期间服务意图为 `STOPPED`，模型启动 0 次，13 份受保护状态一致。 [设备回执](evidence/serve-video-software-codecs-20261211/issued.json)

两包的原生源码分别从对应 rev760 源码还原，分别核对 1,131 个源码输入。相对各自父包，三个运行时文件的改动涉及视频声明和解码。候选的四组原生 TLS 和两份正式服务共实测 6 次启动、12 次生成、40 个 HTTP 请求。两包均正常停服、回收进程并释放端口。恢复出的前版容量配置和两条独立回退来源已核对。 [原生 HTTP](evidence/serve-video-software-codecs-20261211/device.json) · [服务生命周期](evidence/serve-video-software-codecs-20261211/managed.json) · [包与回退来源](evidence/serve-video-software-codecs-20261211/packages.json)

普通 Chat 的两份服务各有 JSON 与 SSE 原始回包。本轮针对当前的两份 schema 和两个读取器复核 6 个实际回包、18 帧。工具回填复用各自父包的 2 次真实项目查询、4 轮生成和两份匹配答案。Responses JSON 和 SSE 的逐帧终态取自本次视频候选本身。四个 Python SDK 对同批 36 份原始回包完成 144 次本机 HTTP 交换。客户端补验和本次冻结均新增 0 次模型启动。 [Chat 原始回包校验](evidence/serve-chat-usage-contract-20261211/verify_actual_wire.py) · [工具闭环](evidence/serve-chatkit-feedback-visibility-20261211/managed.json) · [Python SDK](evidence/serve-video-software-codecs-20261211/python-sdk.json)

原管理器在 rev760 显式升级时拒绝了这次已验的视频声明。修复后，同一原生 `q4t service` 管理入口使用源码已合入的独立工具快照完成原事务，SHA-256 为 `6b7c04624b4540c366380200d6b376097a18ef56cbeb792140b207e9d3dd3101`。阶段 CI 与设备登记并行。首次运行通过构建和公开主机合同，随后查出源码清单仍引用旧迁移器。修正清单和 PR 检查后，综合 CI 已完整通过。修订只涉及 6 个审计、合并检查和文档文件，已逐项核对安装的 294 个管理器文件。 [首次失败](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48844996600) · [完成的阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48851955645) · [清单修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/443)

两份已签封包内的旧管理器仍会拒绝从 rev760 发起这次升级。需要重做该升级时使用保留的 `.q4t-work/serve-video-profile-upgrade-20261212/entry/q4t service publish`，按原命令传入状态目录、期望版本、发行及包身份。两份包各自的启动、业务就绪及正常停止已在登记前实测。登记后用默认包自身的入口检查了停止状态、服务配置以及主包和独立回退包的登记。本次登记新增模型启动和接管均为 0 次。rev764 的两份随包管理器均已验证这条显式迁移。已交接的独立管理程序与相邻的 `service-tools/current` 必须一起保留，`--package` 只选择操作目标。 [入口选择](../README.md#核对实际执行的服务管理代码) · [管理器修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/442) · [真实登记及原拒绝](evidence/serve-video-profile-upgrade-20261212/registration/transfer.json)

## rev770 程序化 Python 的交付记录

rev770 交付包括直接及程序化 Code Interpreter、六版客户端、取消与执行进程接手。rev770 已登记，主包和独立回退包均提供这些已验改动。两种取消路径及工作进程退出验证保留各自源码身份，封包复核了真实的项目记录查询。 [直接取消](evidence/serve-direct-python-terminal-20261212/README.md) · [进程接手](evidence/serve-program-python-owner-20261212/README.md) · [设备登记](evidence/serve-python-runtime-release-20261212/issued.json)

| 事项 | 验收级别和结果 | 实际依赖与时间 |
|---|---|---|
| 主线独立开发 | 局部字段和客户端做 L1，持久状态、授权、取消及接手做 L2。 | 源码和 rev770 两份签封包均可接入程序化 Python。 [登记](evidence/serve-python-runtime-release-20261212/issued.json) |
| 三组工具变更及输入计数修复 | L3 已登记 rev768。两条独立谱系共 31 个容量请求和 14 个受管请求。首次阶段 CI 的计数失败保留，修复和两种组件布局的合同通过。 | 管理器校验实际容量回执，故先取得四份回执，再并行跑精确提交的 CI 与受管业务。三者全部通过后才提交停止态事务。 [设备及用时](evidence/serve-container-count-release-20261212/issued.json) · [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48962708466) |
| 程序化工具的六版客户端 | L1 已完成，四版 Python、两版 Node 的默认读取器都读出同一子调用及 36 帧。旧版 Python 的严格类型须用随包程序化类型。 | 只依赖已固定的 SDK 和原始回包。两版先前默认结果复用，四版补验以及严格类型检查均使用 CPU。两版 Node 的程序化类型也已严格编译并回放。 [Node 严格编译](evidence/serve-program-python-sdk-20261212/node-types/node.json) · [六版回执](evidence/serve-program-python-sdk-20261212/README.md) |
| 程序化 Python 查询真实发行记录并生成严格 JSON | L2 源码已验。Python 日志、程序结果、符合 Schema 的最终 JSON 均等于项目原件。按原 ID 重放 43 帧，其他租户收到 404。 | 依赖已有 Python 子调用和已保存的项目回执。设备登记释放租约后单独启动 1 次，5 个请求，用时 1 分 43 秒。 [业务回执](evidence/serve-program-record-schema-20261212/README.md) |
| 客户端根据运行进度取消 Python 并续聊 | L2 已完成。10 项定向合同，Thor 1 次启动、11 个 HTTPS 请求，六版 SDK 用同一回包完成 L1。 | 只依赖成功的程序化子调用和持久状态。取消后文件数为零，显式重试写入一次。GPU 租约 1 分 59 秒。 [原始记录](evidence/serve-program-python-progress-20261212/README.md) |
| Python 执行进程失去所有权后的接手 | L2，Thor 的进程与持久工作区。已验证执行进程与解释器退出、并行工作继续、期限内冲突，以及到期后的单次提交。 | 复用程序化 Python 的原生库和实际 HTTP 调用，耗时 60.033 秒，零模型启动。 [回执](evidence/serve-program-python-owner-20261212/README.md) |
| 程序化 Python 综合发行 | L3 已登记 rev770，四档容量、两份受管包、六版客户端和回退迁移均有回执。 | 两包资格和同一提交的阶段 CI 通过后执行停止态登记。首轮 CI 用时 32 分 56 秒，其中受管业务并行 7 分 45 秒。修正对话合同后的 CI 用时 43 分 19 秒，停止态登记的独占租约用时 51 分 41 秒。 [分项时间](evidence/serve-python-runtime-release-20261212/issued.json) |
| 实际部署选项与长期验证 | 真实供应商和维护场景按 L2 做，语音听感由人复核，24 小时长稳由用户执行。 | 12 个媒体生成／来源方法保留。各项还需相应模型、账号或维护窗口。详见下方保留事项。 |

完整阶段 CI 实际用时 52 分 21 秒，原生合同 4,240 项全部通过。停止态登记独占租约用时 51 分 10 秒。两份受管业务与 CI 实际重叠 5 分 38 秒。 [分项计时](evidence/serve-container-count-release-20261212/issued.json)

本期设备可部署原生 TLS、Chat、Responses、JSON/SSE、直接及程序化工具调用、文件读取和持久回放。其余应用、后端、客户端与恢复组合分别跟踪。 [总任务表](serve-master-goals-v2.json) · [当前包](evidence/serve-python-runtime-release-20261212/issued.json)

## 既有任务与缺陷响应时限

跨包只读项目任务的客户端升级已通过 L2。使用源码任务工具按主名、固定租户和信任配置显式迁移。随包的模型与任务客户端可分开交付。 [五次中断及续答](evidence/serve-task-pair-continuity-20261214/README.md)

| 项目 | 验收级别及边界 | 真正的依赖 | 收敛时间 |
|---|---|---|---|
| Chat 混合历史、Uploads、容量恢复资格和独立回退 | L2 四组容量、两份受管服务；L3 共用一次成功的阶段 CI 和停止态登记 | 固定程序、两条包谱系、已验业务和独占的设备登记 | rev764 已交付，成功的阶段 CI 用时 40 分钟 |
| Node 压缩进度类型 | L1 两个 SDK 严格编译，复用同一份实机 SSE | 所用 Node 版本及类型声明 | 已随 rev766 两包交付，声明摘要与原 L1 回执一致 |
| Responses 客户端默认终态读取 | L1，Python 同步与异步、Node 共三种读取方式，复用原始 111 帧 | 已保留的实机 SSE；与停止态维护及设备登记独立 | Python、Node 读取器已随 rev766 两包交付，复核原 L1 摘要。 [结果](evidence/serve-response-event-type-20261212/after.json) |
| 相同容量证据的 CPU 原型 | L1 完成。两个真实包逐项取得相同结果；四项负例在两种校验方式下均被拒绝 | 18 条旧登记的 72 个容量引用中有 44 份不同内容 | 已完成。第二包纯历史调用 286 → 0，两项容量检查及程序绑定仍执行。 [实测](evidence/serve-registration-history-cpu-20261212/README.md) |
| 单次只读停止态查询复用相同容量历史 | L2，25 项定向用例，两份真实包、一次独立新查询及原生入口前后对照 | 相同停止态登记，已签封的包与对应管理模块 | 已完成源码和 Thor 短验，旧、新入口分别为 571 秒和 165 秒。rev766 两份管理器的对应运行模块已核对。 [对照](evidence/serve-maintenance-status-20261212/README.md) |
| 容量记录的解析与摘要绑定 | L2，三条生产读取路径、固定摘要及反例，真实主包和回退包 | rev386 历史资格、rev764 已签封包；两份停止态检查约束各自管理入口 | 源码及短验完成，rev766 两包的对应运行模块已核对。 [七个读取位置及两包结果](evidence/serve-capacity-snapshot-20261212/README.md) |
| Responses 真实音频输出 | L1 合同、L2 单 Thor 原生 TTS、独立 ASR、六个客户端、原 ID 续读和取消 | 已配置的 TTS 及同一请求的配额、持久化与取消 | 源码和短验已完成，成功租约 75 秒。 已随 rev766 登记。 [验收和原始记录](evidence/serve-responses-audio-20261212/README.md) |
| 托管 shell 声明与输入计数 | L1 定向合同。Thor CPU 用真实工作区元数据和独立 BPE 复核 | SDK 类型、模型提示和分词器；执行器可独立开发 | 源码与短验已完成，17 项定向合同通过。 [计数回执](evidence/serve-hosted-shell-count-20261212/README.md) |
| 托管 shell 直接调用与两种输出事件 | L2，真实文件、模型回填、取消、按原 ID 续读及六版 SDK | 固定解释器、受限进程、原子工作区和就绪模型 | 源码及短验已完成，新增 2 种实测事件。 [实测](evidence/serve-hosted-shell-output-20261212/README.md) |
| 可选 shell 发行资产 | L2，封包输入、摘要、许可与缺件隔离，L3 随阶段发行 | 已验证的解释器、主包与回退包各自的源码身份；可与下列协议工作并行 | L2 已完成，11 项负例、8 项回归和真实故障隔离通过。 已随 rev766 登记。 [封包与实测](evidence/serve-hosted-shell-package-20261212/README.md) |
| 程序化托管 shell 调用 | L1 输入与客户端，L2 租户执行、原子提交、取消和重开 | 已通过的直接调用、工作区事务、密封程序和子调用身份 | 源码和短验完成。两种布局各 17 项，实际 GPU 租约共约 3 分钟，重开后六版 SDK 读回同一响应。 已随 rev766 登记。 [验收](evidence/serve-program-shell-runtime-20261212/README.md) |
| 托管 shell 的一个 HTTPS 项目回执 | L1 输入、客户端及错误合同，L2 租户、状态、取消和进程重开 | 依赖已交付的离线工作区、固定解释器和本机受控 TLS 端点。两个入口共用策略；独立供应商账号仅影响其联调 | 源码短验完成，13 项原生和 4 项受管合同通过。两个成功租约共 3 分 51 秒、28 个公开请求。已随 rev768 在两份包中交付。 [验收](evidence/serve-shell-resource-20261212/README.md) |
| 常规部署出现可复现错误 | 字段或客户端行为走 L1；推理、持久化、调度、恢复走 L2 | 失败的请求、实际受影响的程序或状态。源码核对和用例准备可并行 | L1 预计 1–2 小时；一次有界 L2 修复与短验预计 0.5–1 个工作日 |
| 综合发行候选冻结与交付 | L3，一次完整 CI、主包及独立回退包、适用业务和登记 | 共同冻结 Responses 音频、离线直接及程序化 shell、可选资产、配套读取器。主线合入即可准备两个源码身份与资产，最终登记依赖 CI 和两包资格 | 已收口。rev766 停止态登记完成，三项历史容量按需无损腾位。 [设备回执](evidence/serve-audio-shell-release-20261212/issued.json) |

rev764 的两份包均已交付 Node Chat 回包写入、取消与上限，以及 Responses 的命令事件声明。此次 Chat 合同复核了交错正文、拒答与持久化读回；带参数的分块上传经过真实文件存储、重试及租户隔离。两个包各自的原生源码核对了 1,131 个构建输入。 [Chat 实机回包](evidence/serve-chat-mixed-history-20261212/device.json) · [Uploads 合同](SDK_METHOD_COMPATIBILITY.md#分块上传的媒体类型) · [源码与双包交付](evidence/serve-chat-uploads-release-20261212/README.md)

上一个纯客户端交接在旧工作流中分别占用 49 分 30 秒和 38 分 45 秒的 runner。在新的普通 PR 上，生产 Chat 输出解析及分级规则的检查已在 41 秒内完成。两个读数来自不同提交，用于说明实际执行范围与排队成本。 [旧客户端检查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/440/checks) · [新定向检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48834395820/job/150157087355)

rev764 业务改动的源码冻结点为 `b68b54ad01c626ee84781cd6f04e54091603edc5`。后续 L1 已补齐 Node 的压缩进度类型，源码客户端可独立使用。两版 SDK 复用了同一份 111 帧的实机 SSE。 [冻结提交](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/448) · [L1 结果](evidence/serve-node-compaction-type-20261212/node.json)

## 历次部署阻塞与保留工作

托管 shell 的域凭据已从可复用提示、工具发现历史、公开 Responses 及事件回放中隔离。Thor 的 7 项定向合同通过，独立核对旧提示、工具项及会话三份实际磁盘记录。旧版本按原 ID 读回，下一次成功版本写入清理旧提示内的凭据。旧对象的磁盘清理在对应版本下次成功写入时发生。 [证据](evidence/serve-shell-credential-privacy-20261212/README.md)

一个只读 HTTPS 端点已获得真实模型和 SDK 回执，受控模式随 rev768 交付。新供应商端点需 URL、CA、租户、授权和已知只读记录。 [原生业务](evidence/serve-shell-resource-20261212/README.md) · [设备登记](evidence/serve-container-count-release-20261212/issued.json)

当前单 Thor 核心部署已通过原生 TLS、Chat、Responses、工具回填和独立回退。rev770 已解除预构建包缺少程序化 Python 的条件阻塞。rev772 已补齐两份包的 Assistants 文件引用和供应商 401 重试控制。核心入口失效、丢失状态、意外重启、违背停止意图或无法回退均阻塞相应部署。 [rev770 登记](evidence/serve-python-runtime-release-20261212/issued.json) · [rev772 登记](evidence/serve-citations-provider-release-20261213/issued.json)

rev770 已从 GitHub 公开 API 读到本项目的真实发行提交。授权客户得到正确的源码树和原文件，其他客户读取受限；供应商拒绝凭据后临时文件回滚，同一模型继续服务。两轮共 21 个客户请求，累计租约 4 分 54 秒。六版客户端直接复用回包做了 L1。私有账号联调、设备维护和用户长稳可分别安排。 [实机和 SDK 回执](evidence/serve-public-project-provider-20261213/README.md)

| 保留事项 | 验收级别 | 依赖与排期 |
|---|---|---|
| 私有供应商账号及后续网络兼容 | 公开 GitHub 路径已完成 L2，六版 SDK 已读回成功与 403、404、502。私有账号的授权成功、权限与分页走对应 L2 | 取得运营方指定域名、CA、租户凭据和稳定记录后，首个私有账号只读案例预计半个工作日。只阻塞使用该账号的部署。更多端点、HTTP 方法与凭据位置按具体合同冻结后估时。 [已验范围](evidence/serve-public-project-provider-20261213/README.md) |
| rev772 阶段发行记录 | L3，一次完整 CI，主包与独立回退包均已签封、验证并登记 | 阶段 CI 用时 38 分 53 秒，与受管业务重叠 5 分 47 秒。停止态登记用时 52 分 10 秒。登记期间，消息字段的 L1 回归已独立合入主线。 [登记](evidence/serve-citations-provider-release-20261213/issued.json) |
| 程序化工具生成文件的标准下载 | L1 已完成。四版 Python、两版 Node 用原始回包列出取消后的空容器、显式重试提交的文件，并按 ID 读取原件。 | 依赖此前 Thor 的三份回包和固定 SDK，新增设备请求 0 个。 [六版客户端](evidence/serve-python-runtime-release-20261212/registration/file-sdk.json) |
| 程序化回答中的生成文件引用 | L2 已在 rev770 主包通过。实时与持久 SSE 的 39 帧保留同一引用，按该 ID 下载的 85 字节与登记原件相符，其他租户得到 404。 | 依赖已登记程序和短时设备窗口。1 次启动、8 个 HTTPS 请求、租约 2 分 26 秒。此次验证复用已签封包。 [结果与原始回包](evidence/serve-program-file-citation-20261213/README.md) |
| Assistants 检索工具通知与文档引用 | L1 六版 SDK 与 L2 原生流、持久消息及跨租户隔离已通过 | 两份预构建包均已交付。 [受管业务](evidence/serve-citations-provider-release-20261213/registration/managed.json) |
| 托管 shell 供应商拒绝凭据后的重试 | 六版 SDK 对照完成，两个发行程序各观察到一次 POST 和一次上游 401 | 同一进程随后继续提供 Chat，两个角色均已交付。 [双包回执](evidence/serve-citations-provider-release-20261213/registration/provider.json) |
| 既有后端的其余工具、客户端与恢复组合 | A07、A11、A12、Q01 按一个具体业务的输入、输出和持久状态逐项核对 | 已验的 Python／严格 JSON、工具闭环和 SDK 证据可复用。新增字段或读取器的 L1 约 1～2 小时，影响真实执行或状态的 L2 预计半至一个工作日。 |
| Responses 图像事件 | 客户端声明及读取走 L1，真实事件生产走 L2 | 59 种标准事件已有 55 种取得真实回包，其余 4 种依赖实际图像生成后端。后端就绪后安排对应测试。 [六版 SDK 与剩余事件](evidence/serve-hosted-shell-output-20261212/coverage.json) |
| NVML 失能冷启动、整服务物理硬上限、宿主接管组合 | L2，按各故障域核对 | 冷启动和物理重启需要维护窗口。普通运行时撤销宿主授权已验；超出客户端额度的服务器分配仍需平台级强制接口。 [宿主短验](evidence/serve-host-trigger-admission-20261213/README.md) · [额度证据](evidence/serve-mps-server-custody-20261213/README.md) |
| 12 个图像、视频、内容来源方法；真实云账号、语音听感 | 适用后端、授权或试听就绪后做对应 L2 业务或人工复核 | 219/231 个方法具有预期成功状态声明。缺少真实后端的 12 项逐一保留。资源、真实账号及听感反馈到位后才能估交付日期。 [逐项清单](evidence/serve-container-count-release-20261212/issued.json) |
| 24 小时长稳 | 用户执行，已核对预检与第 1 小时检查点 | 至少 24 小时。交接时实跑 0 小时。 [rev772 操作回执](evidence/serve-citations-provider-release-20261213/issued.json) |

本轮两个角色分别核对 1,148 项原生输入、9 个改动文件和 11 份 schema。四个容量样本与两份受管包已核验。 [范围及原始传输](evidence/serve-citations-provider-release-20261213/README.md)

上述时间为相应条件满足后的工程预算。新模型适配按用户决定暂缓。

## 当前设备的长稳入口

rev794 的计划和操作脚本已只读核对。长稳由用户安排，实跑 0 小时。核对时剩余 12.39 GiB，入口最低要求 12 GiB。运行前重新检查可用空间。 [只读检查](evidence/serve-combined-delivery-20261217/registration/operator-readback.json) · [归档摘要](evidence/serve-combined-delivery-20261217/issued.json)

在 Thor 上执行只读检查。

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
`device.record`，普通 GPU 使用 `gpu-lease` 原始完成记录；纯主机及专门的
冷启动场景使用 `thor-host` 的 `arch`、`model` 身份和独立核对真实业务的脚本。
回执的 `level` 取 1 或 2。所列证据失配、原测试为空或校验器失败均阻止相关合并。
