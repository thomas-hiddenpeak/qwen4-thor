# Serve 总计划与验收条件

[范围决定](#openai接口范围与依据) · [各项验收条件](#实施任务及验收出口) ·
[完成条件](#总目标完成判定与应用目标配置) · [33 项任务状态](serve-master-goals-v2.json)

现行排期与验收分级见[有限交付队列](DELIVERY_QUEUE_2026-12-12.md)，设备版本见
[当前登记](STATUS.md#当前实际默认)。本页各阶段记录中的默认版本、缺口与下一步均对应当时的提交。

接续从[有限队列](DELIVERY_QUEUE_2026-12-12.md#本轮协作与接续)选择当前可执行场景。
按[工程治理](ENGINEERING_GOVERNANCE.md)和[贡献指南](../CONTRIBUTING.md)执行，
独立审查和验证按对应交付渠道留证。队列或执行器暂停时保留原承诺及外部条件。

## A07、A08、A12、Q01 和 Q02 的 SDK 恢复核对

[Responses 恢复入口](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)覆盖 beta 创建查回、按 ID 查询、单次取消、按游标续流和完整重放。单次写入助手另取同提交源码。
[SDK 索引](evidence/serve-loss-read-index-20261222/sdk.csv)按方法、完整目标和版本关联[9,150 条恢复记录](evidence/serve-loss-read-index-20261222/matrix.csv)，其中 2,114 条带 beta 选择器。
[终态原件与 HTTP 异常](evidence/serve-beta-recorded-terminals-20261222/README.md)和实机 TLS、离线变体分别列证。[写入失联后的 GET](evidence/serve-loss-read-index-20261222/README.md)只确认可见状态。
19 个方法只有单次发送记录，beta 删除还验证了拒绝标记重试。
20 个方法仍按[写入失联处理步骤](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)核对，设备 rev794 未换包。12 个方法仍待真实后端。

## A08、A12、Q01 和 Q02 的 Evals 运行用量与评分

[Evals 独立读取器](evidence/serve-eval-model-usage-20261218/README.md) `20f793f7d67a` 会拒绝模型用量不一致、重复计量、未知运行或评分状态及非法评分类型。六版 SDK 的 2,310 组对照修正 784 次误收，1,380 次合法返回保持原值。可配合 rev794 使用，设备主备包与 Chat、Responses 独立包均未变。其他模型评分后端和故障组合仍在计划中。

## A08、A09、A12、Q01 和 Q02 的 Batch 创建响应查回

[Batch 单次查回](evidence/serve-sdk-batch-receipts-20261218/README.md)可配合 rev794 使用。Python 同步、异步及 Node 客户端用原键和原请求核对当前任务。六版 SDK 的 1,150 组新旧对照中，390 次异常回执误收已修正。已完成 L1，按仓库单文件更新即可。设备包与 Chat、Responses 独立包未变。仍需真实图像和视频后端及相关执行与恢复验收。

## A01、A07、A08、A11、A12、Q01 和 Q02 的会话引用合同

独立包 `01ffa746ff19` 统一检查[会话引用回执的 29 类公开条目](evidence/serve-conversation-public-shapes-20261218/README.md)，包括内建工具、消息标注和推理记录的嵌套字段。六版 SDK 的 6,200 组对照修正 2,110 次误收，494 项针对性测试通过。保留可扩展的工具参数、媒体脱敏和调用绑定。可配合 rev794 使用，设备包未替换。

## A07、A08、A11、A12、Q01 和 Q02 的会话工具回执

独立包 `878d1ee655ef` 的[会话追加查回](evidence/serve-conversation-tool-receipts-20261218/README.md)会拒绝直接调用与结果串配、重复答复及 MCP 审批标识不一致。六版 SDK 的 1,520 组对照修正 480 次误收，488 项针对性测试通过。允许只归档结果或先给出显式结果。查回成功不授予工具执行权限。可配合 rev794 使用，设备包未替换。

## A01、A08、A10、A12 和 Q02 的 Chat 图片与 PDF 共用输入预算

[Chat 图片与 PDF 的共享预算](evidence/serve-chat-history-media-budgets-20261218/README.md)已通过 L1。显式声明的内联图片和 PDF 按原始字节计入同一个 50,000,000 字节上限。视频展开的展示帧不会重复计入。99 次判定均与原生来源检查一致，修复 44 次误收，113 项回归通过。更新仓库内配套校验器即可，独立包和 rev794 不变。远程地址、文件 ID 的实际字节数与部署方收紧的额度仍由服务端检查。

## A01、A08、A10、A12、Q01 和 Q02 的音频路由与已存消息

[音频来源与首条音轨](evidence/serve-audio-source-routing-20261218/README.md)通过 L2。带 ID3 的 FLAC 和 AAC 现按实际编码解码。无音轨的 MP4、WebM 和 MKV 返回 400。两条音轨中首条为 FLAC 时可保留原语音。一次私有启动的 12 个 TLS 请求通过，5 次转录一致，已存 Chat 保留原音频。独立包 `175179841a66` 的 [Chat 读取器](evidence/serve-audio-source-routing-20261218/README.md)核对标签后的音频格式，拒绝将 AAC 或 FLAC 当作 MP3。六版 SDK 的 200 组对照中，120 次误收已修正。rev794 仍需提供无前置标签的录音，事先确认视频有音轨，并避开 Matroska 和 Ogg 中的 FLAC。下次综合发行在现有语音检查内复核两包的转录、拒绝与读回，预计增加 2 至 3 分钟。

## A08、A11、A12、Q01 和 Q02 的 Assistants 文件引用

独立包 `c27d2eaf93ed` 的 [Assistants 流式读取器](evidence/serve-assistant-file-integrity-20261218/README.md)会拒绝普通正文冒充文件引用、无效文件 ID 和重复标注。六版 SDK 的 210 组对照修正 130 次误收，590 次历史回放结果一致，484 项测试通过。旧式空标注必须紧接对应文件标记。允许同一文件在不同位置出现。可配合 rev794 使用，设备包未替换。

## A08、A11、R08、Q01 和 Q02 的入库执行准入

[向量入库的分词后复查](evidence/serve-vector-ingestion-recheck-20261218/README.md)通过 L2。余量在准备期间跌破要求时，任务等待且模型计费为零。同一客户仍可使用 Chat，恢复后原任务只执行一次。rev794 仍应避开低余量时段导入。下次综合发行在原入库压力项内增加分词后等待和取消，预留约 2 分钟。整服务物理内存硬上限仍待证明。

## A07、A08、A11、A12、Q01 和 Q02 的文件检索身份核对

独立包 `d2d0161eb736` 的 [Responses 文件检索](evidence/serve-file-search-identity-20261218/README.md)会拒绝无效文件 ID，以及同一响应内对同一文件的冲突命名。六版 SDK 的 156 组对照修复 72 次误收，480 项回归通过。隐藏结果时仍核对标记和名称。核查引用是否来自先前命中需要选择 `file_search_call.results`。可配合 rev794 使用，设备包未替换。

## A07、A08、A11、R08、Q01 和 Q02 的向量检索准入

[向量内容与检索](evidence/serve-vector-search-memory-20261218/README.md)通过 L2。低余量下，三次大读取在调用模型前返回 503，过滤无匹配仍成功，另一客户的 Chat 回答 42。恢复后内容和命中结果逐字节一致。rev794 仍需限制语料规模和同时检索数。下次综合发行合并复核压力拒绝、Chat 连续性与恢复，预留约 5 分钟。整服务物理内存硬上限仍待证明。

## A01、A08、A12、Q01 和 Q02 的 Chat 历史引用与整包计数

独立包 `9dadaf19ed9e` 的 [Chat 历史引用](evidence/serve-chat-citation-history-20261218/README.md)按整包预算校验。生成结果仍限每条消息 4,096 条引用。原生 Chat 和预检各 16 组，客户端新旧包 32 组对照，358 项针对性回归通过。Node 发送前也计入对象键、预检外层和恢复标记。请求总计最多 65,536 个 JSON 键和值。rev794 设备包未替换。

## A01、A07、A08、A12、Q01 和 Q02 的Chat 元数据写入查回

独立包 `ffe175d965f1` 的 [Chat 元数据写入查回](evidence/serve-sdk-chat-receipts-20261218/README.md)复用普通 Chat 读取规则，检查每个选择项、消息、工具调用、结束原因和用量，并保留原回复顺序。六版 SDK 共 570 组离线对照，修复 380 次误收。823 项客户端与合同回归通过。保留完整解包目录。协议错误时原写入可能已生效，保留原键核对目标，不自动补写。可独立配合 rev794，设备随包客户端未改。

## A08、A11、R08、Q01 和 Q02 的向量库查询和索引等待

[向量库分页与索引](evidence/serve-vector-page-memory-20261218/README.md)已通过 L2 短验。低余量时三类大页返回 503，小页和 Chat 可用。新索引等待余量恢复后只执行一次，读回的内容与发行回执一致。rev794 仍需控制分页量并避开内存紧张时段导入。下次综合发行复核对象与分页两层拒绝、等待、取消和原任务单次恢复，预留约 5 分钟。本项不覆盖整机物理内存硬上限。

## A01、A07、A08、A12、Q01 和 Q02 的会话引用查回

独立包 `ade4bd532cc4` 的 [会话追加查回](evidence/serve-sdk-reference-receipts-20261218/README.md)核对引用条目的必填字段、消息、媒体与工具结果。ID 相同但回包残缺时，Python 和 Node 均报告协议错误。六版 SDK 共 530 组离线对照，修复 310 次误收。每次只发送一条查回请求。474 项局部回归通过。首次写入可能已生效。保留原键并检查会话状态，不自动补写。可独立配合 rev794，设备随包客户端未改。

## A01、A07、A08、A12 和 Q01 的历史读取合同

[公开条目与输入分页](evidence/serve-response-media-views-20261218/README.md)允许消息图片地址明确隐藏，拒绝缺失或冲突来源。游标须对应首尾项，页内 ID 唯一。查询最多 100 条，追加回执最多 20 条且没有下一页。200 组离线对照中保留 89 组合法结果，修复 72 组来源误收与 39 组分页误收。配套使用本版 schema 与项目 Validator。设备 rev794 未变。

## A01、A07、A08、A12、Q01 和 Q02 的输入来源与会话原子性

[Responses 与会话输入](evidence/serve-response-media-sources-20261218/README.md)已修复 8 种图片或文件来源误收。五个请求入口的预检与原生会话写入一致。实机确认错误批次没有写入首项，图片地址默认隐藏，按引用读取的发行号与另一租户的 Chat 均为 794。rev794 仍需客户端在写入前核对来源。下次综合发行并入存储检查，复核批量拒绝、隐藏字段与引用，预计增加 5 分钟。

## A01、A08、A10、A12 与 Q01 的视觉输入与嵌套分段

[Chat 视觉输入与预检](evidence/serve-chat-visual-inputs-20261218/README.md)已在请求前核对图片和帧来源。图片与视频带缓存断点时须显式写出分段类型，文本仍可省略。已存消息的原始分段遵守同一约束。66 组原生 CPU 对照中，Chat 与预检各修正 32 次误收，分页修正 2 次，三个入口均保留全部 22 组合法输入。配套使用同版 schema 和扩展校验器即可。实际解码、像素及网络策略仍由服务端检查。设备 rev794 不变。

## A01、A08、A10、A12、N05、Q01 和 Q02 的 SDK 写入入口核对

[写入恢复矩阵](evidence/serve-sdk-session-resources-20261218/matrix.csv)当时有 2,744 行，覆盖两套 OpenAPI 声明保护头的 110 个写操作和六版 SDK。保留前 2,297 行，新增[专用方法回放](evidence/serve-sdk-session-resources-20261218/README.md)共 447 组。[SDK 专用方法](evidence/serve-sdk-session-resources-20261218/README.md)在 660 个写操作与版本组合中覆盖索引声明的全部 479 个专用入口。另 133 个仅有通用方法，48 个属于索引外扩展。本次 L1 复用实机回包，新增断线重试 197 组、带键查回 250 组，另有 32 次本机入口转发。127 组回放与原探针的正文或 Beta 不同，单独标记。保留不同来源的验证边界。rev794 继续关闭自动写重试和跳转。后续核对流式和故障组合，本次无需发行。

## A01、A08、A12、N05、Q01 和 Q02 的 ChatKit 浏览器重试保护

[ChatKit 浏览器](evidence/serve-chatkit-browser-retry-20261218/README.md)对 12 类写操作和直接上传拦截带计数的重试，三类读取和转写保持原行为。六版 SDK 的 20 次真实丢包未重复写入。旧请求没有覆盖新标题。流式回答与分页读回均为 794。[写入恢复矩阵](evidence/serve-chatkit-browser-retry-20261218/matrix.csv)现有 2,297 行，覆盖两套 OpenAPI 声明保护头的 110 个写操作和六版 SDK。保留前 2,277 行，新增 20 组[ChatKit 浏览器实机丢包](evidence/serve-chatkit-browser-retry-20261218/README.md)。rev794 使用方须关闭写重试与自动跳转。下次综合发行随同会话签发核对浏览器更新、上传、会话撤销和回退，预计增加 5 分钟。

## A01、A07、A08、A10、A12、N05、Q01 和 Q02 的会话与通话重试保护

[会话与资源的 28 个写操作](evidence/serve-session-write-retry-20261218/README.md)已补上 SDK 重试保护。一次模型启动、41 次 TLS 请求中，ChatKit 会话与 Realtime 凭据首次签发后模拟断线，两次重试均以 409 停止。取消、读取和另一租户的 Chat 正常。[写入恢复矩阵](evidence/serve-session-write-retry-20261218/matrix.csv)现有 2,277 行，覆盖两套 OpenAPI 声明保护头的 108 个写操作和六版 SDK。保留前 1,995 行，新增[会话、通话及资源重试](evidence/serve-session-write-retry-20261218/README.md)的 280 组通用 SDK 离线对照和 2 组专用方法实机丢包。rev794 尚未包含这组保护，仍需关闭写重试与自动跳转。下次综合发行在同版入口与主备包上核对签发、取消和回退，预计增加 5 至 10 分钟。

## A01、A08、A10、A12 和 Q01 的已存视觉分段校验

[已存 Chat 图片与视频帧](evidence/serve-stored-visual-sources-20261218/README.md)在分页读取和整轮恢复时使用相同的来源规则。四版 Python SDK 的 232 次读取中，48 次合法内容保持不变，184 次原先误收的异常被拒绝。Python 和 Node 整轮恢复判定一致。使用同版仓库的分页助手、schema 和扩展校验器即可，无需设备发行。其他类型的消息和运行时投影继续保留。

## A08、A12、Q01 和 Q02 的 SDK 单次写入

[单次写入助手](evidence/serve-sdk-single-write-20261218/README.md)可直接配合 rev794。六版 SDK 只关闭重试时，120 组跳转均重复发送，计数仍为 0。使用助手后 720 组均只发送一次。每个写操作使用新副本，代理也须关闭重发。断线后先核对原操作结果。仓库单文件 L1 验收通过，未改变登记包。新接口和新 SDK 版本仍按实际调用验收。

## A08、A11、A12、N05、Q01 和 Q02 的文件资源重试保护

[技能、容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)在暂存数据或改变状态前拦截带正数计数的重试。首次写入成功后模拟断线，六版 SDK 的 100 组重试均在 409 后停止，迟到的更新和删除保留了默认版本 2。[写入恢复矩阵](evidence/serve-file-resource-retry-20261218/matrix.csv)现有 1,995 行，覆盖两套 OpenAPI 声明保护头的 80 个写操作和六版 SDK。保留前 1,895 行，新增 100 组[文件、技能和容器 TLS 重试](evidence/serve-file-resource-retry-20261218/README.md)。rev794 对这 10 个操作须关闭 SDK 和代理自动重试。下次综合发行随已有存储检查核对两包与同版入口的版本保留、迟到删除、文件创建回执及回退。预计增加 5 至 10 分钟，无需单独发行。

## A08、A11、A12、N05、Q01 和 Q02 的向量库写入恢复

[向量库写入](evidence/serve-vector-write-retry-20261218/README.md)在创建、更新和删除库，挂接、修改和解绑文件及新建批次时识别自动重试。重挂同一文件后，迟到的删除收到 409，新属性和检索内容保留。搜索和批次取消维持原行为。[写入恢复矩阵](evidence/serve-vector-write-retry-20261218/matrix.csv)现有 1,895 行，覆盖两套 OpenAPI 声明保护头的 70 个写操作和六版 SDK。保留前 1,825 行，新增 70 组[向量库 TLS 重试](evidence/serve-vector-write-retry-20261218/README.md)。rev794 对这 7 个操作须关闭 SDK 和代理自动重试。下次综合发行在既有存储窗口核对两包与同版入口的重挂、迟到删除、检索和回退。预计增加 5 至 10 分钟，不单独发行。

## A08、A12、Q01 和 Q02 的 SDK 专用写入方法

[写入恢复矩阵](evidence/serve-sdk-registry-resources-20261218/matrix.csv)现有 1,825 行，覆盖两套 OpenAPI 声明保护头的 63 个写操作和六版 SDK。保留前 1,580 行，新增 245 组[专用方法断线回放](evidence/serve-sdk-registry-resources-20261218/README.md)。40 项应用写入中，13 项六版都有专用方法，23 项仅较新三版有，4 项提示词操作只保留通用调用证据。185 组 POST 使用与原生探针不同的正文，标为 `offline_variant`。另有 30 组零字节 POST 经原生和可选 nginx 入口转发至 CPU 后端，收到 409 后均停止重试。rev794 对上述应用写入仍需关闭自动重试。入口和引擎的安装与回退检查并入后续综合发行。

## A07、A08、A12、N05、Q01 和 Q02 的应用写入重试保护

[40 个应用写操作](evidence/serve-application-write-guard-20261218/README.md)在身份和 Beta 校验后、业务执行前拒绝带正数计数的重试，覆盖自动化、凭据、Webhook、提示词、Assistants 和工具结果等操作。一次正常 GPU 租约、51 条原生 TLS 请求通过。迟到更新和删除没有影响新线程状态，正常 Chat 回答 794。[写入恢复矩阵](evidence/serve-application-write-guard-20261218/matrix.csv)现有 1,580 行，覆盖两套 OpenAPI 声明保护头的 63 个写操作和六版 SDK。保留前 1,180 行，补入 400 条[通用 SDK 方法回放](evidence/serve-application-write-guard-20261218/README.md)。设备 rev794 对这些操作须关闭 SDK 和代理自动重试。只有同版入口与引擎一起更新后才有新保护。下次综合发行随既有应用检查抽查线程新修订、自动化触发、Webhook 轮换及回退。只依赖同版候选主备和入口，预计增加 5 至 10 分钟。

## A08、A12、N05、Q01 和 Q02 的 Agent 工作区重试保护

[Agent 会话删除和工作区写入](evidence/serve-agent-workspace-retry-20261218/README.md)通过 Thor 主机 L2。六版 SDK 经原生 TLS 完成 40 组重试。10 次预热取回原 ID，30 次迟到的删除或写入被拒绝，原会话、工件和文件仍可读取。[写入恢复矩阵](evidence/serve-agent-workspace-retry-20261218/matrix.csv)现有 1,180 行，覆盖两套 OpenAPI 声明保护头的 23 个写操作和六版 SDK。保留前 1,140 行，新增 40 条[真实 TLS 观测](evidence/serve-agent-workspace-retry-20261218/README.md)。rev794 未登记本组保护。删除 Agent 会话或工件、预热环境和写入工作区时须关闭 SDK 及代理自动重试。在下次综合发行的 Agent 检查中，两包分别核对预热回执、文件写入、两种删除和主动操作。只依赖候选主备包和同版入口，预计增加 5 至 10 分钟，无需独立发行。

## A08、A09、A12、Q01 和 Q02 的 SDK 写入恢复覆盖

上一版 [SDK 恢复矩阵](evidence/serve-sdk-write-header-matrix-20261218/README.md)保留 998 行，新增 142 条批处理、Evals、Agent 和环境预热观察。

## A01、A08、A09、A12、N05 和 Q02 的可选网关写入合同

[可选网关写入请求头](evidence/serve-gateway-write-headers-20261218/README.md)已补齐文件、上传、Batch、Evals 和三种删除操作的转发。33 组 CPU 实测中，旧模板 15 组漏传，修正后均与主线原生入口一致。两套 OpenAPI 的 19 个计数入口和 15 个键入口均与生成配置对齐。原生部署无需 nginx。rev794 和既有配置保持原样，旧引擎的写入限制仍适用。

## A01、A08、A12、N01、Q01 和 Q02 的 Agent 会话写入保护

[Agent 会话写入重试](evidence/serve-agent-session-retry-20261218/README.md)通过源码 L2。原生入口已转发重试计数。创建和更新遇到自动重试返回 409，事件只能凭相同会话、相同键和相同内容的成功回执确认。取消回执只指向原轮次。rev794 主备包尚无此保护。Agent 会话写入须关闭 SDK 和代理自动重试，断线后先查会话、轮次和条目。下一次集中发行在两包核对网关与引擎、事件回执和后续轮次。

## A08、A09、A12、Q01 和 Q02 的分页目标核对

[文件与已存 Chat 分页](evidence/serve-sdk-page-targets-20261218/README.md)在收到跳转后停止，并在发出请求前拒绝会改变目标的默认配置。普通 Chat 读取保留原重试设置。67 项 L1 回归通过。190 组 SDK 对照保留 34 组正常请求，拦截 50 组跳转、106 组隐式配置。16 组普通重试和 444 组原有回放通过。用同版仓库助手即可，独立包 `5cd82af47d1f` 和设备 rev794 保持原状。

## A07、A08、A12、Q01 和 Q02 的查回与取消重定向保护

独立包 `5cd82af47d1f` 的 [Responses 查询、后台取消、会话和 Chat 元数据查回](evidence/serve-sdk-replay-redirects-20261218/README.md)遇到 HTTP 重定向时在首次响应后停止。同版仓库的 Evals 写入查回也有这项保护。481 项 L1 回归和 792 组 SDK 对照通过。120 组正常调用保持成功，600 组跳转未重发，72 组 Node 配置在发送前被拒绝。设备 rev794 保持停止，随包客户端未变。删除会话及条目仍须禁用自动重试。

## A01、A07、A08、A12、Q01 和 Q02 的条目错误定位

[Responses 条目错误定位](evidence/serve-item-projection-20261218/README.md)通过 Thor 主机核对。非法工具调用 ID 和四种消息角色的空类型、空状态均指向出错字段。679 条类型向量和 51 组原生对照保持原有接受与拒绝结论，修正 9 处字段路径。六版 SDK 的 510 次内存回放通过。设备 rev794 保持停止，主备包仍返回旧错误路径。

## A07、A08、A12、Q01 和 Q02 的 Responses 请求目标

独立包 `b428eaac668c` 对 [Responses 查回、读取和后台取消](evidence/serve-response-control-targets-20261218/README.md)检查 SDK 的隐式查询参数。Python 还会核对 HTTP 客户端给会话和 Chat 写入查回附加的参数。464 项 L1 回归和 304 组新旧包对照通过。82 组保留预期目标，222 组在发送前拒绝。设备 rev794 保持停止，随包客户端未变。删除会话及条目仍须禁用自动重试。

## A01、A08、A12、N01、Q01 和 Q02 的会话删除保护

[会话删除重试保护](evidence/serve-conversation-delete-retry-20261218/README.md)通过源码 L2。两次迟到的 DELETE 均收到 409，重新加入的工具结果和更新后的会话仍可读取。模型据此回答了实际发行号 794。rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。下一次综合发行在同一存储窗口验收主备包、重试头和回退。

## A01、A08、A12、Q01 和 Q02 的客户端控制响应

独立包 `8965e0303fce` 在[查回会话和 Chat 写入](evidence/serve-client-control-receipts-20261218/README.md)前拦截 SDK 附加的查询参数。Python 客户端还会校验能力、配置、预检和取消确认的正文长度。668 项 L1 回归通过。40 次查回保留原路径，80 次目标变化在发送前被拒绝，另有 8 份替换传输的长度异常被拦截。设备 rev794 保持停止。主备包尚无 Chat 历史条件和文件创建回执。

## A08、A12 和 Q01 的写入恢复查询

按 [SDK、路径、操作和错误码](evidence/serve-stored-write-matrix-20261218/README.md) 可查询 938 条恢复记录。原有 358 行逐字节保留，复用 530 条既有 SDK 结果，新增 50 次内存回放。十个入口首次读取旧历史时均只发一次 GET，收到 409 后停止。这是 L1 客户端核验。设备 rev794 主备包和独立包 `bbd385eaf801` 均未更换。其他协议、工具和故障组合按任务表继续。

## A01、A08、A12、Q01 和 Q02 的元数据回执查回

独立包 `bbd385eaf801` 可[按原条件查回 Chat 元数据写入](evidence/serve-chat-metadata-readback-20261217/README.md)。Python 和 Node 保留完整查询串，默认 Chat 读取也核对可见的响应长度。802 项 L1 回归和 97 组新旧包对照通过，复用实机回包，未启动模型。设备 rev794 保持停止，主备包不支持历史条件，仍须使用唯一完成 ID。

## A01、A08、A12、N01、Q01 和 Q02 的首次读取保护

[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。独立包 `0e46c62c7934` 提供 Python `with_history_id=True` 和 Node `withHistoryId: true`，按需返回回答和历史标识。已登记 rev794 的主备包保持停止，仍须为每轮生成使用唯一完成 ID。

## A01、A08、Q01 和 Q02 的存储交接准备

[已存 Chat 存储交接预演](evidence/serve-chat-store-handoff-20261217/README.md)通过 L1。分别链接 rev794 主包、新源码和回退包的原生库，完成升级、回退、再升级共 38 次操作。回退包的普通元数据更新保留了新记录的标识，重新升级后查回历史回执未覆盖该更新。rev794 仍不支持历史条件，需保持 ID 唯一。设备保持停止，两包未替换。

## A01、A08、A12、Q01 和 Q02 的 Python SDK 整轮恢复

[Python SDK 同步和异步助手](evidence/serve-sdk-stored-turn-20261217/README.md)支持 `restore_stored_turn` 和 `restore_stored_turn_async`。详情、消息页和缩页重试共用时间预算，核对原始输入后才返回回答。61 项 L1 回归及四版 SDK 共 272 组模拟传输通过，含取消、超时和旧标识。这两个入口随仓库源码交付，依赖服务端历史标识。独立包 `467bd399f2b6` 保持不变。已登记 rev794 保持停止，仍须使用唯一完成 ID。

## A01、A08、A12、Q01 和 Q02 的整轮输入核验

独立包 `467bd399f2b6` 在恢复整轮 Chat 时[核对调用方保存的原始输入](evidence/serve-stored-turn-inputs-20261217/README.md)。首次读取前发生同名重建时，能识别不同的提问、工具调用及结果。338 项 L1 回归通过，54 组离线对照保留 21 组合法恢复，拒绝旧包误收的 33 组。输入相同的两次生成仍需用已保存的历史标识区分。组合读取依赖新版服务。已登记 rev794 保持停止，继续使用唯一完成 ID。

## A01、A08、A12、N01、Q01 和 Q02 的条件读写

[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。独立包 `a83d51109b99` 的 Python `stored_turn` 和 Node `storedTurn` 可一次读取匹配的回答与输入。已登记 rev794 的主备包保持停止，继续使用唯一完成 ID。

## A01、A08、A12、N01、Q01 和 Q02 的已存 Chat 删除恢复

[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。已登记 rev794 的主备包保持停止，仍需使用唯一 ID。

## A01、A08、A09、A12、Q01 和 Q02 的分页传输核对

独立包 `782f5967924e` 和仓库内的 Chat、Files 分页助手在交付页面或缩页重试前[检查响应长度](evidence/serve-page-framing-20261217/README.md)。636 组模拟传输对照中，保留 212 组合法读取，拒绝 256 组长度不符的成功页，168 组异常拒绝均未续读。本组 L1 没有启动模型。设备 rev794 和同名重建的部署条件保持不变。

## A01、A08、A12、N01、Q01 和 Q02 的已存 Chat 历史一致性

[同名重建保护](evidence/serve-chat-incarnation-20261217/README.md)已通过源码 L2。删除后用原 ID 再次生成，旧回执查回和过期写入均返回 409，元数据更新仍可正常续读。独立包 `5197bf4287eb` 和 Python SDK 助手按页核对历史标识。11 个入口全部拒绝旧版误收的拼接历史。已登记 rev794 保持停止，主备包未变。使用这两个包时请为每次生成分配新 ID。

## A08、A09、A12 和 Q01 的文件重试指示

仓库内的 [Files 分页助手](evidence/serve-files-retry-directives-20261217/README.md)缩页前检查等待指示和完整错误正文。服务要求等待 1 秒以内时按要求等待，指示冲突或等待更长则直接报告原错误。六版 SDK 的 306 项 L1 回放通过，原有 496 项结果一致。设备 rev794 和独立 Chat、Responses 包保持不变。

## A01、A08、A12、Q01 和 Q02 的历史续读

独立包 `88881f8f77fe` 和仓库内的 Python SDK 助手可按需启用[已存 Chat 缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)。只有明确的分页内存拒绝才会缩小页长，最多五次，沿用上次成功的游标。361 项定向测试和 347 项回放通过，工具调用与结果跨页时仍可核对完整历史。默认行为不变。设备 rev794 保留原主备包。

## A08、A09、A12、Q01 和 Q02 的文件列表回包

仓库内的 [Files 助手](evidence/serve-files-complete-pages-20261217/README.md)在交出一页前核对完整响应、字节上限、UTF‑8 和重复字段。十个 Python 和 Node 入口通过 160 项传输检查，10,000 条长文件名大页均完整读取。原 336 项续读回归结果未变。L1 离线回放通过。已登记 rev794 和独立客户端包未变。

## A08、A09、Q01 和 Q02 的跨版本交接

已完成[两个 Files 源码版本间的交接与回退](evidence/serve-file-source-handoff-20261217/README.md)。在同一原生 TLS 入口下按 #801、#807、#801 的顺序重开已关闭的存储副本。41 条请求中 28 次成功、13 次按预期拒绝。保留 6 份创建回执，回退后 4 个文件均可分页读取，另一租户始终查到空页。L1 无模型夹具和 8 个反例通过。实际主备资格仍待下次综合发行，rev794 两包继续禁用文件写入回执重试。

## A01、A08、A12、Q01 和 Q02 的历史读取额度

仓库内的[已存 Chat 同步读取](evidence/serve-sync-stored-budget-20261217/README.md)现在先验响应头，再按块累计正文。补齐空白字节绕过预算的问题。第二页超额时停止，恰好达到上限的完整历史仍可恢复。四版 Python SDK 共 40 组同步对照、48 个异步场景和 49 项合同通过。本次为 L1 离线验证。设备 rev794 和独立客户端包均保持原样。

## A08、A09、A12、Q01 和 Q02 的文件分页续读

仓库内 [Files 续读助手](evidence/serve-file-page-recovery-20261217/README.md)可在明确的列表内存拒绝后缩小页长，保留原游标、排序和用途筛选。四版 Python 和两版 Node 共十个入口通过 336 项离线场景。六个异步入口在第二页请求中取消，均未发出第三次请求。本次为 L1 回放。按页缩小依赖 #807 的引擎错误码。设备 rev794 与独立客户端包未变。

## A08、A09、R08、Q01 和 Q02 的文件列表

主线旧实现读取一条文件也预留 32 MiB。[文件列表按返回记录申请内存](evidence/serve-file-list-memory-20261217/README.md)后，30 对新旧检查和 41 项原生测试通过。Thor 一次启动完成 50 条 TLS 请求。余量受限时整页返回 503，小页、筛选和下一页成功，另一租户的 Chat 回答 42。恢复后 40 条记录的整页字节相同。源码 L2 已通过。已登记 rev794 的主备包仍固定预留 32 MiB。整服务物理内存硬上限继续保留在 R08。

## A08、A09、Q01 和 Q02 的文件交接准备

已完成[文件回执交接预演](evidence/serve-file-receipt-handoff-20261217/README.md)。同一版无模型服务分三次打开独立存储，33 条本机 TLS 请求中 20 次成功、13 次按预期拒绝。两组文件、上传和分片均按原 ID 查回。第一次完成的上传在再次打开后仍关闭，重复完成未新增文件。9 项离线检查通过。仅验证同版重开和脚本，rev794 两包仍不可启用此能力。跨包验证仍须使用实际主备清单和每次启动的能力回包。

[第二版文件交接](evidence/serve-file-cancel-handoff-20261223/README.md)在三次启动中加入两个方向的取消回包丢失和原键查回。46 条请求已通过同版夹具预演，下次主备资格须提供两个方向的取消记录和实际能力响应。旧版记录只用于复核历史。

## Q02 的发行证据核对

使用[按基线发现回执](evidence/serve-release-receipt-discovery-20261217/README.md)的只读检查，rev794 到 #804 自动找到 10 份记录，结果与手工指定一致。42 个变更输入中，16 个有整份未变的同级回执，25 个仅有文件级引用，交付目标清单另行核对。核对结果只支持制定复用和验证计划。文件查回回执的三处输入变化均来自 Chat 分页标记。rev794 主备包仍不支持文件查回，跨包验收留到下次综合发行。

## A01、A08、A12、Q01 和 Q02 的异步历史恢复

仓库内 Python 助手支持[异步读取已存 Chat 输入](evidence/serve-async-stored-history-20261217/README.md)。四版 AsyncOpenAI 离线回放 48 个场景、72 次 GET，所有响应流均关闭一次。第二页取消后停止读取，同一客户端可重新恢复六条输入。跨页工具 ID 错配和累计超额均被拒绝。45 项 L1 合同通过，独立包 `e553aeb73ebf` 和设备 rev794 保持原样。线上重连和其他后端组合仍独立验收。

## A01、A08、A12 和 Q02 的单页游标

已存 Chat 完成列表与消息页的[共享校验器](evidence/serve-stored-page-cursors-20261217/README.md)核对首尾游标、空页和重复 ID。四版 Python SDK 的消息页对照保留 20 次合法读取，拒绝此前直接校验误收的 40 次异常读取。分页助手的判定及错误文本保持一致。涉及请求方向、消息位置和跨页工具回合的检查仍由分页助手负责。

## A08、A09、A12、Q01 和 Q02 的文件恢复矩阵

新版[创建恢复矩阵](evidence/serve-file-recovery-matrix-20261217/README.md)保留 258 行 Chat 和 Responses 记录，增加 100 行文件、上传会话和分片组合。复用同步 Python 和 Node 的 78 次请求，新验四版异步 Python 的 52 次请求。30 组自动重试、30 组只查均保留原 ID，40 次拒绝均未触发额外重试。L1 无模型 TLS 合同通过。文件写入回执仍需升级入口与引擎，rev794 主备包保持原样。这次补齐异步调用与拒绝路径，保留跨包接续和其他后端组合。

## A01、A08、A09、A12、N05、Q01 和 Q02 的文件写入恢复

文件、上传会话和分片支持[按原键查回](evidence/serve-file-recovery-20261217/README.md)。六版 SDK 在丢失成功回包后重试和显式查询共 54 次，保留 18 个原资源。另外 24 个冲突或缺回执调用均只发出一次请求。Thor 一次启动、41 条 TLS 请求，完成分片校验、Batch 和另一客户的在线 Chat，各只结算一次。源码 L2 已通过。已登记 rev794 的主备包均不提供这三项回执，依赖此能力的部署需同时更新入口和引擎。

## A01、A08、A12 和 Q02 的工具消息投影

已存 Chat 的[共享校验器](evidence/serve-stored-tool-fields-20261217/README.md)现按角色检查调用字段、工具结果和旧式函数返回值，并拒绝同批重复 ID。四版 Python SDK 的单页对照保留 32 次合法读取，拒绝此前直接校验误收的 52 次异常读取。分页助手原有判定和错误文本保持一致。单行只核对本行字段。分页方向、相邻结果和跨页批次仍由读取器检查。

## A07、A08、A12 和 Q01 的带键恢复

新版[创建恢复矩阵](evidence/serve-chat-recovery-matrix-20261217/README.md)保留原 176 行，复用 12 组 Chat 带键重试，新增 70 次官方 SDK 显式查询回放。四版 Python 同步、异步和两版 Node 均只发一次请求。30 次正常完成、10 次返回工具、30 次按预期返回 409。合并表区分 8 条实机链、160 条离线回放及 90 条离线变体。其他服务与客户端组合仍保留。

## A01、A08、A12 和 Q02 的已存消息校验

仓库内 [Chat 分页校验器](evidence/serve-stored-message-roles-20261217/README.md)拒绝角色不符的拒答或音频引用、缺少正文的普通消息、空分段及超长名称。四版 Python SDK 保留 44 次有效读取，拒绝此前误收的 80 次异常读取。112 项定向合同通过。应用 schema、OpenAPI 和 Python 分页助手共用配套校验器。其他输入投影及跨客户端组合仍在任务表中。

## A01、A07、A08、A12、Q01、Q02 的 Responses 读取

独立客户端 `e553aeb73ebf` 在交出工具或推进游标前[核对推理、截断、采样、输出上限及指令](evidence/serve-reasoning-receipt-20261217/README.md)。423 项定向测试通过。六版 SDK 离线回放保留 120 次有效读取，拒绝旧版误收的 408 次异常读取。设备 rev794 仍随包提供 `4a8a30dfd0f3`。

## rev794 合批发行与回退

rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包均支持写入结果查回、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。 [设备回执](evidence/serve-combined-delivery-20261217/issued.json) · [登记复核](evidence/serve-combined-delivery-20261217/registration/README.md) · [六向接续](evidence/serve-combined-continuity-20261217/README.md)

主备包的七个 Chat 和 Responses 客户端文件与独立包 `4a8a30dfd0f3` 一致。服务源码取自 `9d895dd79`，管理程序固定在 `389545e93`。综合发行候选在验，设备切换时间未定。

常规与轻量两档共 52 条 TLS 请求、14 次生成。封包后另有 38 条请求、6 次生成，验证两次跨包工具接续和四类已存结果查回。六次中断任务通过 12 条 TLS Chat 续答，每次只读一次项目资料。受管服务两次启动、8 条请求、4 次生成。登记本身未启动模型，13 份受保护记录未变。

231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

## A08、R06、Q02 的独立回退源码与评测接续

[独立回退源码预检](evidence/serve-rollback-sources-20261217/README.md)已核对 #792 合入点 `9d895dd79`。3 个 Evals 文件中的 6 处原有差异完整保留，新版阈值与回执修复同时进入两棵候选树。22 项工具测试通过。两组 CPU 进程双向查回均只保留一次运行。没有构建或切换正式包。设备仍为停止态 rev792。两包的入口、受影响容量、实际监护回退和六向续读留在同一综合发行。

## A01、A08、A09、A12、N05、Q01 和 Q02 的 Batch 提交恢复

[Batch 创建与路径前缀恢复](evidence/serve-batch-write-recovery-20261217/README.md)通过 L2。原生对照中 6 个请求从 5 次执行降为 1 次。首次实机 25 条 TLS 验证删文件后查回和 Evals 评分。修复配置前缀丢键后，另用 19 条 TLS 验证 Batch、Chat、Responses 和 Evals 查回。两轮都只计 1 次 Batch 用量。设备 rev792 未变。启用需同时更新引擎和入口，旧写入不补发回执。

## A08、A12、Q01 和 Q02 的评测写入恢复

[Evals 写入恢复](evidence/serve-eval-write-recovery-20261217/README.md)通过 Thor L2。创建评测、修改定义和提交运行可用原键查回当前资源。一次启动、28 条 TLS 请求中三次丢弃响应正文，最新名称保留，运行只评分一次。六版 SDK 离线回放 70 次查询通过。独立客户端可先更新。设备 rev792 主备都没有这组回执，正式启用需同步更新引擎与入口。

## A08、R08、Q01 和 Q02 的 Evals 读取

[Evals 查询内存](evidence/serve-eval-view-memory-20261217/README.md)通过 Thor L2。列表、详情和报告按所选数据累计申请共享预留。30 组原生对照和 15 项回归通过。一次启动、16 条 TLS 请求验证低余量下拒绝大读取、小页可用、另一租户 Chat 正常，恢复后记录一致。设备 rev792 尚未包含修复。R08 整服务物理内存硬上限仍待证明。

## A08、A12、Q01 和 Q02 的 Evals 分页读取

[Evals 分页读取](evidence/serve-eval-page-identity-20261217/README.md)通过 L1。Python 同步、异步和 Node 在交出整页前拒绝重复记录、重复源行和其他运行的结果。六版 SDK 修复 178 次误收，既有评分的 228 次判定保持一致。独立包 `b0c15e5121c8` 可与现有服务搭配。设备 rev792 和回退包未变。

## A01、A08、Q01 和 Q02 的 Evals 数据源过滤

[Evals 存量筛选](evidence/serve-eval-stored-filters-20261217/README.md)通过 Thor L2。非法样本上限和时间戳在查询前拒绝，Responses 的温度和 top_p 按原十进制值匹配。18 项主机回归、一次启动和 20 条原生 TLS 请求通过。已创建的快照保持原样，rev792 尚未包含修复。

## A08、A12、Q01 和 Q02 的 Evals 评分与读取

[Evals 临界评分与恢复](evidence/serve-eval-pass-threshold-20261217/README.md)通过 Thor L2。Python、文本相似度和模型评分按原始十进制阈值比较。未提交的余弦分数恢复时复核，无需再次嵌入。22 项原生用例、一次启动和 20 条 TLS 请求通过。六版 SDK 离线核对详情和分页的 228 次判定均正确。独立 Evals 包已验证，rev792 仍用旧判定，已提交的历史评分保持原样。

## A08 和 R08 的取消结果返回

[后台取消持久化](evidence/serve-durable-response-cancel-20261217/README.md)已通过 L2。存储进程在低余量时直接提交当前检查点。两组 CPU 进程替换均未重放排队任务。Thor 上恢复额度前已落盘为 `cancelled`，后台所有权槽归零，恢复后首次 GET 成功。源码已验。设备仍为 rev792。整服务物理内存硬上限继续开放。

前一版的[低余量取消大记录](evidence/serve-owned-response-cancel-20261217/README.md)已通过 Thor L2。首段文本已送达，原租户取消使解码停止，另一租户仍答出 `42`。恢复后约 60 秒读到 `cancelled`，6 个流式事件和实际用量核对一致。源码已验，设备仍为 rev792。整服务物理内存硬上限继续开放。

[取消后台 Responses](evidence/serve-response-cancel-memory-20261217/README.md)时，大结果在内存不足时返回 503 并禁止自动重试。恢复后按原 ID 读到真实终态。Thor 上已完成的回答保持原文，运行中的任务确实取消，另一租户仍可生成。L2 源码短验通过。设备仍登记 rev792，R08 的整机物理内存硬上限仍待解决。

## A07、A08、A11、A12、Q01 和 Q02 的项目工具恢复

[Responses 函数回填值](evidence/serve-inline-output-values-20261217/README.md)按调用时的 `output_schema` 检查。工具更名或替换不改变旧调用的约束。145 个输入的 580 次判定与原生一致，修复 284 次误收，1,284 次原配对回归未变。独立包 `c34a4616bf54` 更新 Python 共享数值比较。配套发送前校验器需从同版仓库使用。L1 通过。设备 rev792 未变。

独立包 `99f39a44f7f3` 在[分派函数前检查默认参数](evidence/serve-reader-implicit-arguments-20261217/README.md)，包括命名空间、动态替换和搜索结果。六版 SDK 对照 177 个原生案例，3,540 次普通与流式读取均一致，修复旧版 1,280 次误收。L1 通过。设备 rev792 未变。

[工具类型切换时的结果约束](evidence/serve-invocation-type-20261217/README.md)通过 Thor L2。新调用只绑定当时生效的同类型约束，旧调用保留原约束。144 次对照修复 20 次误拒，一次模型启动和 16 条 TLS 请求验证了双租户、真实项目查询和回填重放。未重写旧绑定。设备 rev792 尚未包含此修复。

[Responses 工具结果配对](evidence/serve-inline-tool-pairing-20261217/README.md)通过 L1。修复 72 个正文的 288 次误收，321 个不同正文在普通与多代理的创建和计数中共 1,284 次判定与原生一致。异步调用可跨轮返回。会话片段仍可存档，已存和跨程序历史由服务端解析。设备 rev792 未变。

[动态工具声明与请求检查](evidence/serve-inline-discovery-20261217/README.md)通过 L1。178 个不同请求在普通与多代理创建、计数及会话创建和追加中，676 次判定与原生一致。客户端按顺序检查内联搜索与工具选择，引用和外部目录仍由服务端解析。设备 rev792 未变。

[会话工具结果提交前校验](evidence/serve-conversation-output-contracts-20261217/README.md)已通过 Thor L2。新提交的错误结果不会写入会话或成功回执。一次模型启动、15 个原生 TLS 请求中，实际读取一次项目文档，更正和重放只增加一条结果，续聊准确返回标题和引用。旧数据可读，已存错误结果需移除并以新条目更正。设备 rev792 尚未包含这项保护。

[工具白名单错误分类](evidence/serve-tool-choice-errors-20261217/README.md)已通过 Thor 主机 L2。30 条创建与计数对照中，18 条改正错误码，12 条原样保留。六版 SDK 的 156 次模拟请求都正确读取状态、错误码和参数路径。实际 MCP 绑定和展开超限仍有专用错误。设备 rev792 尚未包含此修复。

[Responses 创建与输入计数](evidence/serve-responses-generation-graph-20261217/README.md)的发送前校验已修复 294 个误收和 42 个误拒。576 个案例中有 574 个不同输入。严格参数、回答结构与内联工具选择共 2,436 次判定与原生一致。L1 通过，返回资源、独立客户端和设备 rev792 未变。依赖会话和搜索结果的目录仍需原生解析。

[项目回答断线核对](evidence/serve-project-answer-prefix-20261217/README.md)通过 Thor L2。同步 Python 查询在收到 `7` 后退出，换进程以原 ID 取回 `792`，工具只读一次。新任务逐条保存已核对的事件，拒绝改写消息 ID 或文本的结果。旧任务仅能核对当时保存的信息。示例使用完整源码和配套创建回执，设备 rev792 仍为停止态。

[项目查询连续中断恢复](evidence/serve-project-turn-recovery-20261217/README.md)通过 Thor L2。Responses 已知 ID 用 GET，未收到 ID 用原键查询。四版 Python SDK 跨进程续接，两项任务各读一次、均答 792。Chat 再次断线后也核对新收到的工具 ID 和参数。完整源码提供示例。设备 rev792 仍为停止态，尚无创建回执。

独立包 `c8692a12ecbe` 在后台流结束后[核对已收片段与查询结果](evidence/serve-cancelled-stream-binding-20261217/README.md)。取消时可保留部分文本和工具参数，调用选择器不分派工具。六版 SDK 各端共 210 组对照，旧包误收的 130 组冲突均被拒绝，另 470 组取消和查询与先前一致。L1 通过。设备仍为 rev792。

独立包 `c918831957b5` 支持[单次取消后台回答](evidence/serve-cancel-recovery-matrix-20261217/README.md)，保留真实终态，出错后应用可按原 ID 查询进度。六版 SDK 离线回放 260 组，每组只发一次取消，另 210 组 GET 与上一版一致。L1 通过，可独立使用。设备仍为 rev792。

独立包 `3d81d9677fa5` 支持[按回答 ID 查询一次](evidence/serve-stored-response-read-20261217/README.md)。后台任务还在运行时，应用可使用已保存的 ID 继续 GET。六版 SDK 离线回放 210 次 GET，返回 50 个完成结果和 30 个未完成状态，拒绝 100 个错配，30 个错误均未重发。L1 通过。按键找回未知 ID 另需创建回执，设备 rev792 暂无此服务端能力。

[项目工具断线恢复](evidence/serve-project-receipt-recovery-20261217/README.md)通过 Thor L2。六版 SDK 直连原生 TLS，两次首发均在应用读取正文前关闭。20 次查询找回两轮原回答，模型生成两次、工具只读一次，最终返回实际发行号 `792`。完整源码提供应用示例，独立包 `dfef7aca686c` 保持不变。查回依赖配套入口和引擎，设备 rev792 尚无该能力。

## A01 和 A12 的消息字段组合

[严格工具参数与回答结构](evidence/serve-nested-chat-fields-20261217/README.md)修复发送前校验误收 164 条和误拒 2 条。270 条请求在 810 次对照中均与原生规划器一致。另核对 394 条嵌套消息，含 6 条需要按租户读取音频转写的历史。L1 通过，设备 rev792、独立客户端和推理代码均未改变。

[工具选择、预测分段、偏置编号与候选数](evidence/serve-candidate-inputs-20261217/README.md)的配套校验器已修复 76 组输入误收。207 条原生输入共 621 次判断一致。回执查询另修复 15 组误收，六版 SDK 共核对 84 组模拟错误。本组为 L1。设备 rev792、独立客户端及推理代码未变。

独立包 `0319006aa9c5` 在[恢复 Chat 文件历史](evidence/serve-chat-file-sources-20261217/README.md)时跨页核对文件与图片来源上限，并识别改名为 PDF 的压缩包和视频。配套合同修复 39 种误接收，781 次判定均与原生来源检查一致。服务端仍需核对权限和实际渲染。四种旧任务状态显式升级后保持不变，未重复读取工具。设备 rev792 未变。

[短 JSON 的内存准入](evidence/serve-dense-json-admission-20261217/README.md)已通过 Thor L2。原来 64,037 字节的数字数组至少占用 3,146,368 字节却未预留。现在余量不足时会在解析前拒绝密集请求，另一租户的 64 KiB 普通对话仍可用，恢复后按原键取回答案，无重复生成。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。

独立包 `c1db15fbd996` 在[恢复已存 Chat 历史](evidence/serve-stored-audio-headers-20261217/README.md)前检查 WAV 和 MP3 容器头。旧版误放行的 21 种错误来源均已拦截。Python 和两版 Node SDK 共 348 组本地与 GET 配对结果和原生一致。设备 rev792 保持原状。旧任务显式升级时保留四种状态，无重复工具读取。

[Chat 输入音频和已存页](evidence/serve-chat-audio-contract-20261217/README.md)的 L1 对照覆盖 62 组输入。配套校验器修复 41 组不同输入的误接收，802 次核对结果与原生一致。四版 Python SDK 完成 248 次模拟 GET。未执行音频解码或 ASR。设备仍为 rev792。

[Responses 历史引用和 token 元数据](evidence/serve-history-text-metadata-20261217/README.md)已在 Thor 主机通过 L2。24 条异常输入均在写入前被拒绝，26 条旧记录可读取，续聊只接受两条合法内容。52 份旧文件的哈希保持不变。设备仍为 rev792。其余条件字段、媒体输入和模型投影继续保留。

[Chat 嵌套消息和工具历史](evidence/serve-nested-presence-review-20261217/README.md)的 826 个不同请求在五处声明校验和两条原生路径结论一致。接受 145 个，拒绝 681 个。L1 仅核对输入准入。保留真实媒体准备、运行时投影和其他 SDK 组合。

## A01、A07、A08、A12、Q01 和 Q02 的 Responses 回执客户端

独立包 `dfef7aca686c` 的 Python 和 Node 客户端在[只查询原回答](evidence/serve-recovery-request-binding-20261217/README.md)时核对后台模式、业务元数据和显式设置。六版 SDK 离线拒绝旧版误收的 170 次错配，40 次合法对照通过，140 次原有判定保持一致。L1 已通过。需配套原生入口和引擎，已登记的 rev792 暂无创建回执。

Python 同步、异步和 Node 可以按原键[只查询已存回答](evidence/serve-responses-receipt-client-20261217/README.md)。公开声明覆盖普通与多代理请求。六版 SDK 离线回放 140 次，各发送一次。上一版独立包 `3c069d23f96c` 已通过 L1。需要创建回执的配套入口和引擎。设备 rev792 暂无此能力。

A01、A07、A08、A12、Q01 和 Q02 复用三组实机记录，并在[创建恢复矩阵](evidence/serve-creation-recovery-matrix-20261217/README.md)中补齐其余自动重试的 SDK 与格式组合。显式查询的 140 次离线结果单列。其他客户端、工具和故障组合继续保留。

## A07、A08、A12、N01、Q01 和 Q02 的 Responses 创建回执

[创建回执](evidence/serve-responses-creation-receipt-20261217/README.md)让客户端在首次响应丢失、尚无回答 ID 时按原键找回结果。Thor 上 Python 后台 JSON 与 Node SSE 均找回同一回答，重试和显式查询没有增加生成量。L2 源码短验通过，设备保持 rev792。

## A07、A08、A12、N01、Q01 和 Q02 的 Responses 创建重试

[Responses 创建](evidence/serve-response-creation-replay-20261217/README.md)收到 SDK 的正重试次数时，先核对是否会保存结果、排入后台或涉及上下文与工具。Thor 上后台 JSON 与前台 SSE 重发都返回 409，未重复生成。无状态前台对照、计数与已知 ID 查询正常。L2 源码短验通过，设备保持 rev792。

## A01、A08、A12、N01、Q01 和 Q02 的 Chat 创建回执

[恢复项目查询前核对工具调用](evidence/serve-chat-tool-prefix-20261217/README.md)已通过 Thor 主机 L2。原来换掉调用 ID 仍会读取发布记录。现在 8 次 ID 或参数冲突都在认领前被拒绝，正确回包可续接，旧版任务也可恢复。30 个进程、8 次强退，复用实机回包。设备 rev792 尚无创建回执。

独立包 `4acbcb41f513` 支持[核对 Chat 断流前已收片段](evidence/serve-chat-prefix-recovery-20261217/README.md)。Python 和 Node 客户端按选项比较内容和工具调用，已结束的选项要求完整匹配。576 组离线回放中 357 组恢复成功，216 组拒绝，3 组保留未知。已知 ID 可用原有 GET，按键查询需创建回执，设备 rev792 尚无此服务端能力。从 #761 至 #763 共用的任务版本升级后，四种状态保持，无重复工具读取。

[Chat 项目查询恢复](evidence/serve-chat-project-recovery-20261217/README.md)在两轮响应都丢失时仍能找回发行号 792。工具已认领但无结果时保留未知，第二轮已保存时仅查询原键。Thor 主机 L2 复用实机回包，9 种场景共 29 个进程，10 次中断，无重复工具读取。设备 rev792 不支持创建回执。

独立包 `785384c9bdce` 提供 [Chat 按键创建和只查询](evidence/serve-chat-receipt-client-20261217/README.md)。Python 标准库客户端和两版 Node SDK 共回放 102 组，24 组成功，9 组保留未知，69 组拒绝，无自动重发。依赖支持创建回执的服务。设备 rev792 尚无此能力。持久任务从 #740 至 #760 的共同运行版本升级后，四种状态保持原状，无重复工具读取。

[Chat 创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)已通过 Thor L2。首发开启 `store=true` 并携带独立键，未收到 ID 也可用原键和原请求找回已保存的完整回答。只查询时加 `q4t_replay_only=true`。JSON 和重建的 SSE 都未重复生成，项目工具只读一次，找回的回答为 792。设备 rev792 尚无此能力。回执最长保留 24 小时，丢失或过期后显式只查询会保留未知。可选 nginx 模板也已补齐两条创建路径的键与重试标记转交。

## A01、A08、A12、N01、Q01 和 Q02 的创建重试保护

原生 TLS 入口现在转交重试标记。开启 [Chat 存储](evidence/serve-chat-creation-replay-20261217/README.md)时，未带键且重试次数为正的创建请求在生成前返回 409。Thor 上 Python 的 JSON 和 Node 的 SSE 各只生成一次，标记重发未增加 token，普通 Chat 正常。L2 源码验证通过。设备保持 rev792，外部代理可能丢弃标记，创建时仍须禁用自动重试。

## A01、A08、A12、Q01 和 Q02 的回答查回

Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。此前独立包 `17d570fc8f1a`。设备保持 rev792，旧包和旧账本保留。

## A01、A08、A12、Q01、Q02 的 Chat 失败处理

修正[创建 Chat 时的保存错误](evidence/serve-chat-save-retry-20261216/README.md)。六版 SDK 的 36 组 503、409、429 对照由两次发送降为一次，另 24 组保持一次。504 现返回正确的 Gateway Timeout 状态行，保留已有业务错误码。响应头前断线仍要关闭创建的自动重试，并按原 ID 查询。404 保留结果未知。Thor 主机验证通过，设备仍登记 rev792。

## R08、A01、A08、Q01 和 Q02 的 Chat 保存保护

开启[Chat 保存](evidence/serve-chat-save-memory-20261216/README.md)时，密集历史在生成前预留内存，发布前再核对答案和快照。Thor 低余量下 JSON 和 SSE 都返回 503，未生成或落库。另一租户可保存并读回答案，恢复余量后原请求均成功。L2 源码验证通过。设备仍登记 rev792，R08 整机物理内存硬约束未完成。

## A01、A08、A12 和 Q02 的已存工具历史

[压缩历史中的旧版 MCP 错误](evidence/serve-sealed-mcp-input-20261217/README.md)通过 L1。49 组输入在 8 个入口的 392 次判定与原生一致，修复 126 次误收和 28 次误拒。解析与持久化分别核对容量，密文真实性和执行权限仍由原生服务确认。独立包和设备 rev792 未变。

[会话批量回填与已存调用](evidence/serve-conversation-batch-results-20261217/README.md)通过 L1。已知原始约束和所需历史时，482 次判定与错误位置均与原生一致。仅有请求正文时，已存调用的原始约束、待处理历史和程序权限仍需服务端核实。独立客户端及设备 rev792 未变。

仓库内的 [Python SDK 助手](evidence/serve-stored-page-turns-20261216/README.md)核对同页工具回填，并可用 `restore_stored_history` 读取完整续聊输入。四版 SDK 保留 96 个合法页面，拒绝前版放行的 160 个异常页面。整段读取保留 60 条历史，拒绝 168 条，其中 32 条只有联查多页才能识别。51 项定向测试通过，236 次原有读取判断不变。

## A07、A08、A11、A12、Q01、Q02 的多代理回答

Python 和 Node [Responses 客户端](evidence/serve-agent-result-readers-20261216/README.md)核对委派目标、可见子任务回答和流式回执。六版 SDK 保留 72 次正常读取，拒绝 270 个反例，其中前版误收 264 个。369 项定向测试通过，另 1,086 次工具回放判断不变。显式设置 `multi_agent` 的流须用原版本续读，或单独查询同 ID 的已存结果。不要重新发起生成。

## A07、A08、A11、A12、Q01、Q02 的托管工具输出

Python 和 Node [Responses 客户端](evidence/serve-hosted-output-readers-20261216/README.md)核对网页来源和图片、解释器日志、Shell 输出及退出状态。六版 SDK 离线保留 300 次正常读取，拒绝前版放行的 486 个反例，另 300 次文件检索判断不变。361 项定向测试通过。

## A07、A08、A11、A12、Q01、Q02 的文件检索核验

Python 和 Node [Responses 读取器](evidence/serve-file-search-receipts-20261216/README.md)核对文件检索的查询、命中、引用及断线补查。六版 SDK 离线保留 72 次正常读取，拒绝 228 个异常回包，其中 222 个前版会放行。343 项定向测试通过。

## A01、A04、A08、A12、Q01、Q02 的共用传输检查

Python [独立客户端与持久任务](evidence/serve-http-framing-20261216/README.md)现在共用 HTTP 长度和分块检查。新旧归档对照保留 12 个正常回包，拒绝旧包放行的 40 个故障回包。177 项定向测试通过。#730、#731、#732 可直接规划到本版，Thor 上 12 组显式迁移均未重复读取资料。

## A01、A04、A08、A12、Q01、Q02 的持久任务回包与迁移

[持久项目查询](evidence/serve-task-reply-integrity-20261216/README.md)现在拒绝有歧义或截断的 HTTP 回包。两版源码、每版四种任务状态通过显式升级验证。已保存的结果没有重复读取，未决任务没有自动重发。Thor 上通过 58 项定向测试，六个真实场景的离线回放保留 24 个完整回包，拒绝 60 个故障回包。

## A01、A04、A08、A12、Q01、Q02 的 Chat 客户端响应保护

独立包里的 Python 和 Node [Chat 客户端](evidence/serve-chat-reply-integrity-20261216/README.md)现在拒绝带范围标记或冲突媒体类型的成功回包。工具 JSON、SSE、已存历史和取消回执保留 12 个正常对照，拒绝旧版放行的 36 个反例。278 项定向测试通过。

## A01、A08、A12 和 Q02 的 SDK 回包核验

[Python 单页助手](evidence/serve-stored-page-http-20261216/README.md)现在校验完整的 200 JSON 响应及 UTF-8，引用位置在校验前不丢失精度。四版 SDK 均复现并拒绝 10 类异常，152 次原有分页回放的判断不变，45 项定向测试通过。

## A01、A08、A12、Q01、Q02 的回执恢复与清理

[已存写入回执](evidence/serve-stored-receipt-recovery-20261216/README.md)可在客户端重启后只查询原结果。修复了回执阻止同租户过期对象释放、导致创建返回 429 的问题。Thor 上六版 SDK 找回全部 11 次丢失确认，保留 6 次后续修改，3 次追加只增加 3 条。L2 源码验证通过，设备仍登记 rev792，保持停止意图。

## R08、A07、A08、Q01、Q02 的会话变更保护

[短对象的读取和写回执预留](evidence/serve-dense-object-reply-20261217/README.md)通过 Thor L2。密集小帧按展开量检查两份同时存活的 JSON，避免在无余量时提交事务。18 组读写对照、100 项原生回归通过。一次启动、12 条 TLS 请求验证低余量拒绝、另一租户正常使用和恢复后仅追加一次。设备 rev792 尚未包含此修复。R08 整服务物理内存硬上限仍待证明。

[会话写入内存保护](evidence/serve-conversation-write-memory-20261216/README.md)覆盖创建、追加、移除成员和压缩。Thor 低余量下四次大写入均在提交前返回 503。小会话可写，旧回执可读，另一租户答出 43。恢复余量后原历史未变，创建、追加、幂等回放和删除通过。L2 源码验证通过，设备仍登记 rev792。整服务物理内存硬上限仍待解决。

## A01、A07、A08、A12、N05、Q01、Q02 的写入结果恢复

[四个已存写入接口](evidence/serve-stored-write-keys-20261216/README.md)现在可以通过同一租户的 `Idempotency-Key` 找回首次提交的结果。六版 SDK 在 Thor 上丢失 11 次确认后，均找回原回包，保留了 6 次后续更新，3 次追加只增加 3 条。L2 源码验证通过。设备仍登记 rev792，保持停止意图。回执从首次提交起保留 24 小时。未持有原键、回执过期或原对象已不可见时，仍需按实际状态处理。

## A01、A08、A12 和 Q02 的历史分页核对

[Python 已存消息分页](evidence/serve-stored-page-identity-20261216/README.md)按 Chat ID、游标、方向和页长检查每个条目，拒绝重复 JSON 字段。四版 SDK 离线回放 152 次，保留 64 份合法页面和 8 次原生 404，拒绝 80 份错误页面。已知输入条数时还可检查首尾截断。49 项定向测试通过。本次 L1 只涉及仓库内客户端。跨页的工具配对仍需整段历史校验。

## A01、A07、A08、A12、N05、Q01、Q02 的写入重试

[四个已存对象写接口](evidence/serve-stored-write-replay-20261216/README.md)会在 SDK 标明自动重试时阻止重复执行。六版 SDK 在 Thor 上模拟首次成功回包丢失，修复后 6 次更新保留后来写入的值，3 次追加各写一项，2 次创建未重复。两次 GET 重试正常。原生入口和受管 nginx 的重试计数与 Agent 幂等键转发结果一致。设备保持 rev792 和停止意图。计数不能恢复丢失的创建 ID，也不能防止无标记的手动重发。

## A01、A07、A08、A12、R08、Q01、Q02 的元数据更新与重试

独立包 `4a8a30dfd0f3` 加强[会话追加回执核对](evidence/serve-recovered-item-identity-20261217/README.md)。Python 同步、异步和 Node 检查调用归属、隐式配对、附件、审批决定、工具结果及按查询公开的字段。46 组原生写入和查回一致，106 组变造全部拒绝，修复旧版 103 组误收。六版 SDK 最终包 1,920 次模拟查询通过。L1 通过。服务端需声明写入回执能力。设备 rev792 和回退包未变。

独立包 `343a729e6835` 支持[按原操作键查回四种写入](evidence/serve-stored-write-client-20261217/README.md)。Python 同步、异步和 Node 可以找回会话创建、元数据更新、追加条目及已存 Chat 元数据更新的结果。六版 SDK 共 400 次模拟查询，每次仅发送一个带查询标记的 POST。L1 通过。依赖服务端声明写回执，设备 rev792 保持原状。

[Chat 和 Conversations 的元数据更新](evidence/serve-stored-metadata-memory-20261216/README.md)会按整条历史预留内存。Thor 一次启动、20 条 TLS 请求、2 次生成。余量不足时两次大更新均在写入前返回 503，小更新和另一租户的问答正常。余量恢复后原值未变，再次更新成功，历史逐字节一致。32 项原生测试和六版 SDK 的 72 次离线操作通过。设备保持 rev792 和停止意图。

## A01、A07、A11、A12、Q01、Q02 的工具发现约束

Python 和 Node 现在会核对[工具发现的参数、结果约束及语法](evidence/serve-discovery-bindings-20261216/README.md)，并按原请求推导出的严格默认值检查调用。六版 SDK 离线保留 78 次合法读取，拒绝旧版放行的 174 次错误变体。333 项定向测试通过。设备保持 rev792。

## A12、Q01、Q02、Q03 的双角色源码预检

[主备源码预检](evidence/serve-protocol-export-20261216/README.md)可分别核对 CMake 新增和移除的协议输入。已逐份复核 26 份来源回执，5 份输入全部相同。新主备的协议资格与任务迁移许可仍待实际签封和业务验收。

## A07、A08、A12、R08、Q01、Q02 的会话读取和恢复

[会话单项和分页](evidence/serve-conversation-read-memory-20261216/README.md)会在复制前按所选内容预留内存。Thor 实测 1 次启动、20 条 TLS 请求、2 次生成。低余量下三项大读取返回 503，另一租户仍能完成 Chat。恢复后重读逐字节一致，原会话续答正确读出登记版本 792。28 项原生测试和六版 SDK 的 102 次离线 GET 通过。设备保持 rev792 和停止意图。

## A01、A08、A12、Q02 的消息展示一致性

[已存消息的展示内容](evidence/serve-stored-projection-20261216/README.md)现逐项核对原始分段、文本、拒答、媒体和缓存标记。四版 Python SDK 离线回放 104 次读取，保留 36 次合法结果，拒绝 68 次不一致结果。普通声明仍须配套校验。设备保持 rev792。

## A01、A08、A12、R08、Q01、Q02 的已存回答读取

[存储回答及列表](evidence/serve-stored-completion-memory-20261216/README.md)在低余量时先拒绝大结果，小查询和其他租户的问答仍可用。Thor 实测 1 次启动、13 条原生 TLS 请求、3 次生成，余量恢复后两份回包逐字节一致。25 项 CPU 检查及六版 SDK 的 54 次离线 GET 通过。rev792 设备保持停止，随包升级留到综合发行。

## A01、A08、A12、Q02 的视觉输入和已存页

[视频时间戳和视觉来源总数](evidence/serve-chat-video-contract-20261216/README.md)已在 Chat、预检及已存消息等五个入口核对。28 组 CPU 对照中，各入口原先漏过的 11 组现均被配套校验器拒绝。四版 Python SDK 离线读取 120 页，44 次通过，76 次拒绝。普通声明仍须配合校验器或原生预检。设备保持 rev792。

## A01、A07、A11、A12、Q01、Q02 的跨进程恢复

Python 和 Node 可以通过[签名检查点](evidence/serve-response-checkpoint-20261216/README.md)跨进程续读 Responses。六版 SDK 保留 18 次合法续读，拒绝 72 次工具策略、读取模式、输出格式或模板变更。329 项定向测试和 TypeScript 检查通过。应用须保存可信原请求、最新位置和调用账本。设备保持 rev792。

## A01、A07、A11、A12、Q01、Q02 的重连授权

Python 和 Node 在[断线重连](evidence/serve-tool-policy-resume-20261216/README.md)时核对原工具声明、选择、调用限制和 MCP 审批。原请求和回包同时放宽选择时，六版 SDK 均拒绝直接调用，游标保持在 1。321 项定向测试通过。单独保存数字序号的应用仍须从可信存储加载原请求和审批资料。设备保持 rev792。

## A01、A07、A11、A12、Q01、Q02 的工具选择

[程序化工具选择](evidence/serve-program-choice-20261216/README.md)在续答时保留原范围。函数同时允许两类调用时，强制程序执行后仍不能直接调用它。13 项原生测试通过。Thor 实测一次启动、两次生成，读取真实发行记录并返回 792，18 个流式事件和同租户存储一致。Python 和 Node [独立客户端](evidence/serve-program-choice-20261216/README.md)在交出工具结果前检查选择范围。313 项测试通过。六版 SDK 保留 198 次合法读取，拦截旧版放过的 234 次异常调用。设备保持 rev792。必须保留双调用方且依赖服务端限制的部署等下一次综合发行。

## A07、A11、R05、R06、Q01、Q02 的状态接续

[程序迁移检查](evidence/serve-program-state-migration-20261216/README.md)现要求完整声明新旧状态版本、输出上限和访问约束，数组中的布尔值也不能代替整数。新版可在工具等待回填时接手续用 v1。rev792 拒绝 v2 后原候选仍可完成程序。保留两包实测条件。

## A07、A10、A11、A12、Q01、Q02 的程序媒体结果

Python 和 Node [独立读取器](evidence/serve-program-media-reader-20261216/README.md)在交付程序化工具结果前核对文档、图片、视频帧和时间戳。六版 SDK 离线回放保留 120 次有效读取，拒绝了上一版放过的 504 次异常结果。原实机业务组的 156 个判定一致。307 项客户端测试通过。未改 rev792 和任务账本。

## A07、A08、A10、A11、A12、Q01、Q02 的内联文件回填

程序化工具可用 `file(dataURL)` 回填文档和视频。[Thor 短验](evidence/serve-program-inline-files-20261216/README.md)用 1 次启动、2 次生成核对工具回填、7 帧视频、首尾颜色、存储和跨租户隔离。23 项原生测试和六版 SDK 的 156 次离线读取通过。候选可续接 v1，rev792 不能执行新签发的 v2。设备保持 rev792，部署此功能前主备包都需验证两版接续。

## A01、A07、A12、Q01、Q02 的 Responses 格式回显

Responses [独立客户端](evidence/serve-response-format-identity-20261216/README.md)在提交游标或交出工具调用前，核对显式输出格式及详细程度。六版 SDK 离线回放保留了 48 次有效读取，拒绝了上一版放过的 252 次异常回包。303 项定向测试通过。设备随包版本仍为 rev792。

## A07、A08、A11、A12、Q01、Q02 的历史工具声明

Responses [独立客户端](evidence/serve-reader-history-20261216/README.md)在压缩后保留可见的工具约束。遇到引用或省略的密封前缀，应用可提供同租户保存的原件。本地原件不随请求发送，不能批准 MCP 调用。19 条原生观察、297 项客户端测试和六版 SDK 的 80 轮离线恢复通过。Chat 和持久任务运行文件未变，设备保留 rev792。

## A01、A05、A07、A08、A11、A12、Q01、Q02 的回包校验

Python 和 Node [独立客户端](evidence/serve-reader-formats-20261216/README.md)在交出严格工具参数和结构化回答前检查 9 种字符串格式与锚定字面量。Responses 使用模板时也保留本轮显式工具的约束。原生校验器补齐双向文字域名的数字检查。四条读取路径各通过 2,541 个样本，六版 SDK 离线恢复 200 次。Thor 隔离账本保留四种任务状态。rev792 随包版本保持不变，原生修改待综合发行。

## A01、A07、A12、R01、R02、Q01、Q02 的语法超时和恢复

旧版在读取最后一段掩码后被延迟，2,050 毫秒仍交出令牌。[源码修复和 Thor 验收](evidence/serve-grammar-step-deadline-20261216/README.md)保持 2 秒上限，越时不再提交结果。受控暂停语法子进程后请求返回 503，原模型继续完成项目资料查询和 51 个流式事件。新增回包阶段和慢步骤 CPU 采样。最初自然超时原因仍待查，rev792 尚无此修改。

## A01、A07、A08、A10、A11、A12、Q01、Q02 的模板引用与回包

Python 和 Node [独立客户端](evidence/serve-prompt-receipt-20261216/README.md)在交出 Responses 工具调用或推进游标前，核对模板 ID、变量及已选版本。新包拒绝了旧包放过的 30 个异常回包，6 个正常回包均选出正确工具。80 次原生 CPU 引用对照、315 项定向测试、六版 SDK 的 150 次离线恢复通过。持久任务的 18 个运行文件未变。rev792 随包版本未换。

## A07、A08、A10、A11、A12、Q02 的模板注册与读取

独立应用声明已支持显式 Responses 和 Realtime 提示模板的创建、追加与版本读回。配套校验器检查变量替换、分段上限和 Responses 工具检索配对。[207 组 CPU 对照](evidence/serve-realtime-prompt-contract-20261216/README.md)与原生结果一致，45 项单测和 20 份历史回包通过。只使用普通 JSON Schema 仍会漏过 35 组错误。rev792 未改。

## A01、A07、A08、A12、Q02 的请求校验

已对齐 Chat、Completions、Responses 创建及取消请求的控制字段，修正末尾换行、保留 ID 前缀、模型标签与文件标识等误收。[221 组 CPU 对照](evidence/serve-wire-string-boundaries-20261216/README.md)中原有 53 处差异，修正后均与原生结果一致。另核对 12 条历史模板和 33 项单测。模型别名仍需服务端确认，rev792 随包声明未变。

## A07、A08、A12、R08、Q01、Q02 的 Responses 读取保护

源码已为 Responses 的快照、输入分页和 SSE 回放加入共享内存检查。低余量时大读取返回 `response_read_memory_exhausted`，已开始的订阅单独收到错误事件。[Thor 短验](evidence/serve-responses-read-memory-20261216/README.md)在同一进程完成 14 条 TLS 请求。小页、另一客户生成和恢复后续答均正常。六版 SDK 离线回放 30 组，拒绝错误结果后都能从已核验的游标续读。rev792 未替换，整服务物理内存硬上限仍待解决。

## A01、A08、A12 的助理历史校验

配套校验器现检查同一条助理消息的推理字段和引用位置。两种推理字段都是字符串时须完全相同。引用按原始正文和拒答分段的 Unicode 码点计数。[56 组 CPU 对照](evidence/serve-assistant-history-relations-20261216/README.md)在 7 个入口的接受结果和错误位置均与原生规划器一致。28 项定向测试通过。普通 JSON Schema 校验器会忽略扩展规则。rev792 仍使用原随包声明，服务端已执行这些检查。

## A01、A12、Q02 的函数参数校验

Python 和 Node 的[独立客户端](evidence/serve-chat-argument-budgets-20261216/README.md)现按原生层数、键与值总数以及 UTF-8 字节数检查函数参数。整批参数合法后才调用校验回调。带 ID 的历史错误文本可原样回填，不直接执行。75 组原生对照、275 项定向合同、六版 SDK 的 102 次模拟重提通过。另在 Thor 完成 L2 源码迁移核对，四种旧任务状态保持不变，12 条原始 TLS 回包重放通过。离线核对 411 和 263 条历史归档记录无需原运行目录。rev792 随包客户端和服务未改。

## rev792 登记与交接

rev792 已登记，设备保持停止。主包 `cd5cc50f5bbf`，独立回退包 `ca62959a2a09`。两包都已更新工具历史校验、流式读取、文件引用、存储回执恢复和内存准入。服务析构时已结清 MoE 辅助流分配。 [设备回执](evidence/serve-storage-guard-release-20261216/issued.json) · [两组条件](evidence/serve-storage-guard-release-20261216/registration/conditions.json) · [六向续答](evidence/serve-storage-task-continuity-20261216/README.md)

主备各两档合计 52 条 TLS 请求、14 次生成。另在隔离回环口核实两份受管服务，8 条请求、4 次生成，均已停止。12 条 TLS Chat 验证了 6 个中断任务，每个只读一次项目资料。存储故障注入曾过早触发退避，同进程的 Eval 扫描错误计数也曾增加，缺少逐条关联。重新打开后两包计数均为零。两份失败记录保留在[专项复核](evidence/serve-storage-guard-release-20261216/README.md)。

随包客户端固定在 `74e3915e4`，管理程序固定在 `acc5808f9`。之后的[音频、文件与缓存标记](evidence/serve-stored-media-contracts-20261216/README.md)和[图片地址与跨页视觉预算](evidence/serve-stored-vision-contracts-20261216/README.md)仍通过独立客户端提供。需要这些校验的应用继续使用独立版。其他修复可独立开发。下一次综合发行未排期。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49687853249/job/153053680987) 用时 41.3 分钟，4,419 项合同通过，失败和跳过均为零。停机登记用时 47.0 分钟。从合格容量租约开始到登记完成共 112.9 分钟。受监护业务和任务迁移合计有 11.3 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.9 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-storage-guard-release-20261216/registration/registration-intervals.json)

登记本身未启动模型，13 份受保护记录未变。219/231 是成功响应声明数，不能据此认定完整接口兼容。私有供应商、R07 冷启动、R08 整服务物理内存硬上限、R09 宿主重启、12 个媒体及来源方法、语音听感和用户长稳继续开放。上一轮语法单步超时仍待自然复现，保留 2 秒上限和原始 503。

A08、A12、Q01、Q02 · rev790 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-storage-task-continuity-20261216/README.md)

## rev792 登记前的阶段记录

下文按当时进度记录。当前随包能力、尚缺的验证与安排见[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)。

## A01、A08、A12、R08、Q01、Q02 的综合发行资格

[双包资格](evidence/serve-storage-guard-release-20261216/README.md)将 rev790 后的两组随包需求放进同一轮。两个来源分别核对 Git、实际构建文件和受影响链接输入。主备 L2 业务通过，四档容量有新证据。R08 保留物理统一内存上限与实机组合缺口。登记仍取决于 L3 余项，独立客户端、外部资源、维护窗口与人工作业按各自依赖推进。

## A01、A12、Q02 的已存视觉输入

[跨页视觉与来源核验](evidence/serve-stored-vision-contracts-20261216/README.md)按原始图片和视频计数，保留分段视频和音频独立预算。八文件独立包经 L1 核验。上一版 97 组回归与新增 73 组通过。服务端仍负责真实内容、访问和资源准入。随包分发与其他冻结后更新一同排期。

## A01、A12、Q02 的已存媒体历史

[客户端与原生字段对照](evidence/serve-stored-media-contracts-20261216/README.md)覆盖缓存标记、文件来源、内联数据编码和跨页音频上限。保留旧包 70 项误接收。新版八文件独立包已完成 L1，未变动已冻结的产品或实际设备。真实附件读取、解码和服务端准入继续按原有运行时合同核对。

## Q02 的主备源码与分级验收

[已冻结两组产品输入](evidence/serve-deployment-review-20261216/README.md)。预检取自登记父提交与真实主备源码，逐项核对导出根、文件内容和模式。协议清单遗漏的量化声明头另有验证。输入未变的三份回执按原用途判断复用，另外十五份逐项复核影响。客户端可先独立使用。实际随包交付仍依赖一次 L3，两套容量资格和任务续答不能直接沿用。

## R08、Q01、Q02 的 MoE 停机回收

[实机回执与数值对照](evidence/serve-moe-stream-release-20261216/README.md)覆盖取得进程配额所有权的生产服务。调度和后台任务退出后，服务释放 MoE 辅助流工作区，保留未知清理故障保护。当前业务的析构账本清零。峰值没有变化，整服务物理 RAM 硬上限仍需单独实现。主备包核对合并到现有综合发行条件。

## A07、A08、A11、A12、Q01、Q02 的客户端文件引用核验

[容器文件回放](evidence/serve-container-citation-checks-20261216/README.md)包含真实直接与程序内 shell 回包的六版 SDK 对照。两种读取器先核对原文中的路径，再按可见的托管工具结果核对容器归属。省略了历史调用的恢复结果保留证据边界。独立包已更新，随包核对并入下一次综合发行。

## A07、A08、A11、A12、Q01、Q02 的容器文件引用

[托管 shell 的文件引用](evidence/serve-shell-file-citations-20261216/README.md)补齐直接执行、程序内执行和持久回执重放。原生 TLS、两租户的下载隔离与六版 SDK 读取通过。生成时按文件内容清单核对，历史回执缺少文件时只重放命令结果。rev790 未带本次修复。下一次综合发行统一核对两个角色，其他接口和恢复工作继续保留。

## A01、A08、A12、R08、Q01、Q02 的分页内存与续聊

[Chat 密集消息分页](evidence/serve-dense-chat-page-20261217/README.md)已通过 Thor L2。含 175 个分段的消息页只有 5,532 字节，低余量时返回 503。小页和另一租户的对话仍可用，恢复后整页逐字节相同，续聊答出 `43`。设备 rev792 尚无此修复，整服务物理内存硬上限仍待解决。

[已存 Chat 的展开准入](evidence/serve-chat-page-memory-20261216/README.md)补上小存储记录变成大公开页时的内存检查。原生 TLS 下验证大页拒绝、同租户小页、跨租户隔离、原模型继续响应和分两页恢复后的真实续聊。两包资格留到综合发行，整服务物理内存硬上限仍待解决。

## A01、A08、A12、Q01、Q02 的已存 Chat 续聊

[分页恢复与 L1 对照](evidence/serve-stored-chat-replay-20261216/README.md)补齐从已存输入到下一次请求的转换。客户端同时检查页面归属和工具结果，保留混合内容的顺序。旧任务仍绑定原工具源码。要求内置时随其余客户端在两个发行角色合批核对。

## A01、A12、Q02 的 Chat 历史与声明

[已存历史与分页](evidence/serve-stored-chat-association-20261216/README.md)补齐从视觉消息到应用声明和内嵌 OpenAPI 的同步检查。两页真实回包按原指纹复用，登记版本的声明仍待统一更新。

[离线合同与对照](evidence/serve-chat-history-presence-20261216/README.md)已完成 L1。普通声明阻止批内混用标识，配套校验检查结果归属、旧函数配对和原生参数文本。保持服务端原有规则。两包的消息与 OpenAPI 声明待下一次综合发行核对。

## A07、A12、Q01 的响应失败回执

从实机回包派生 JSON、SSE 和断流后查询的对照，补齐两种读取器对错误、未完成原因和终态时间的相容性检查。原始未知提交事件继续交由应用决策。[独立包与六版 SDK 记录](evidence/serve-response-terminal-diagnostics-20261216/README.md)已通过 L1。随包资格由 Q02 在下次综合发行统一检查。

## A07、R08、Q01 的后台任务回收

后台执行结束后，等待写入确认的任务只保留核对所需的归属与控制信息。检查点写入未确认时按存储错误处理。已验证保留已提交的成功、开始未确认时不执行、停止与移交相遇、另一客户继续 Chat 和重开后的读回隔离。[L2 记录](evidence/serve-response-reconcile-memory-20261216/README.md) 已纳入后台内存组，Q02 与客户端共用下次综合发行。整服务物理上限、其他工具与存储故障组合继续保留。

## 引用与工具恢复

Python 和 Node 读取器在工具派发前检查引用地址。Chat 校验历史分段的字符范围，Responses 对缺少原请求的消息也核对已收到的引用和存储结果。Python 的只读恢复工具同时检查初始历史和每轮回执。L1 的 561 项合同、252 次 Chat 原生对照和 340 次 Responses SDK 读取通过。 [独立客户端与验证记录](evidence/serve-client-citation-history-20261216/README.md) rev790 主备包均未替换，与 Eval 采样准入修复共用下次综合发行。

## A08、R08 的后台评测准入

模型采样的父记录已纳入后台计量，区分单条无法容纳和临时压力。[准入规则、失败记录与实机回执](evidence/serve-eval-sampling-memory-20261216/README.md) 已通过 L2。Q02 在下次综合发行核对主备包，不为这项修复单独发行。当前交付范围和七项外部或设备条件见[有限队列](DELIVERY_QUEUE_2026-12-12.md)。整服务物理上限仍待实现，R07 继续保留交接。

## Chat 工具回填前的 ID 和名称检查

Python 和 Node 现按原生历史规则检查调用 ID、现代函数名、自定义工具名和旧式函数名。旧版会放行无法回填的调用。新版在工具执行前整批拒绝，错误反馈和恢复也不能绕过检查。每个入口 78 例，20 例通过，58 例被拒绝。Python 和两版 Node SDK 都与原生历史校验一致。 [独立包与原生对照](evidence/serve-chat-tool-identity-20261216/README.md) 保留此前 Responses 的三组修复。rev790 仍保持停止，随包更新留到下一次综合发行。

## MCP 审批与调用结果

Responses 读取器把 MCP 审批决定与回执一一核对。输入含原提案时自动检查服务器、工具和参数原文。通过 `previous_response_id` 续接时，应用可把已核实的原提案单独传给读取器。缺少提案时只能核对可见决定与结果。拒绝执行、工具失败和结果未知分开处理。 六版 SDK 的 240 次正常读取保留，550 次异常被拦截，其中 540 次曾被旧版接受。 [独立包与审批示例](evidence/serve-mcp-approval-correlation-20261216/README.md) 新包包含此前两组工具回填修复。rev790 的随包读取器留到下次综合发行核对。

## 受影响的客户端组合

函数与自定义工具的输出项 `id` 和调用 `call_id` 各限 256 个 UTF-8 字节。同一回答内，消息和工具不能共用输出项 ID。读取器会在派发前检查调用方和显式状态，过长的参数事件 ID 会立即中止读取。六版 SDK 模拟传输保留 130 次有效选择，拦下原先漏过的 190 次异常。 rev790 主备包保持原样，使用独立包可同时获得前后两组保护。 [独立包与字段验证](evidence/serve-tool-item-metadata-20261216/README.md)

Python 和 Node 现在会在派发前拒绝混用函数参数和自定义工具输入、超过 256 字节的调用 ID、无效名称和冲突的异步标记。六版 SDK 模拟传输中，130 次合法读取全部保留，290 次异常均被拒绝。首轮证据保留供复核。 [工具回填合同与独立包](evidence/serve-tool-history-handoff-20261216/README.md)

## 结构化解码超时的隔离与诊断

离线诊断可以区分语法编译超时与解码单步超时。8 份历史日志中仅首轮回退包轻量档命中单步超时。该包实机注入同类故障后，首个请求返回 503，原模型继续完成新的工具请求和流式回填。三个语法子进程都已回收。原始偶发超时的原因仍待定位。 [诊断与同进程恢复](evidence/serve-structured-timeout-ops-20261216/README.md)

## rev790 登记与交接

rev790 已登记，保持原停止意图。主包 `f1aea36cd491`，独立回退包 `2a55f246e7eb`。三组需求共用一次综合发行。两包都包含新版 Chat 与 Responses 读取器，已存流核对工具内容、消息归属和终态，受委派子代理的回答可返回独立 token 概率。 [设备回执](evidence/serve-responses-group-20261215/issued.json) · [三组部署条件](evidence/serve-responses-group-20261215/registration/conditions.json) · [六向续答](evidence/serve-responses-task-continuity-20261216/README.md)

四个容量组合在同一严格租约完成 28 条 TLS 请求、10 次生成。两份签封服务在隔离回环上另做 8 条请求、4 次生成。另有 12 条 TLS Chat 覆盖六次中断和恢复，实际读取六次。首次资格租约中回退包轻量档曾有一次语法单步超时 503，原配置补验通过，根因尚未确定。

[首轮作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152689976973) 运行 41.7 分钟，主合同在 600 秒处中止，已报告 4,211 项通过。[保留失败记录](evidence/serve-responses-group-20261215/registration/phase-incomplete.json)。原提交与时限均未变。[第二次阶段作业](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49585987308/job/152724307724) 用时 39.6 分钟，4,407 项合同通过。签封业务与 CI 重叠 7.4 分钟。停止态登记用时 46.7 分钟。从合格容量租约开始到登记完成共 141.4 分钟。受监护业务和任务迁移合计有 11.5 分钟与阶段 CI 并行。按登记回执落盘时刻估算，版本归档约 4.3 分钟，发布事务约 23.7 分钟。这些间隔包括校验和进程等待。SDK 流式回放在登记前完成。 [时间依据](evidence/serve-responses-group-20261215/registration/registration-intervals.json)

登记时 13 份受保护记录保持一致，新增模型启动为 0。两包核对 219/231 个成功响应声明。12 个媒体生成和来源检测方法仍待真实资源，私有供应商、R07、R08、R09、听感和用户长稳继续开放。

A08、A12、Q01、Q02 · rev788 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-responses-task-continuity-20261216/README.md)

## 主备候选与业务恢复

A07、A08、A11、A12、Q01、Q02、Q03 · [三组变更的主备资格](evidence/serve-responses-group-20261215/README.md)已通过。冻结 #664 至 #674，主备各自完成默认和轻量档真实工具回填。两次委派生成均核对了子代理及主回答的独立分数。首轮回退包轻量档曾触发结构化解码单步超时，未放宽 2 秒限制，保留原 503。第二轮同一严格租约内四组通过。下一步并行执行完整阶段 CI、托管业务和六向任务接续，登记前仍使用 rev788。

## rev788 登记后的应用侧进度

A07、A08、A12、Q01、Q02 · [委派回答的 token 概率](evidence/serve-agent-probabilities-20261215/README.md)通过 L2。显式索取正文概率或候选后，原生委派任务保留选中 token 与候选的原始分数。三轮真实业务及六版 SDK 复核通过。登记主备包在下一轮综合发行中合批核对。

A07、A08、A12、Q01、Q02 · [Responses 终态一致性和截断回放](evidence/serve-message-terminal-20261215/README.md)完成原生 L2 与客户端 L1。验证消息和推理终态、截断内容、恢复与续聊、工具交付前置条件。保留取消和失败诊断、主备实包资格及其他未验的执行组合。

A07、A08、A11、A12、Q01、Q02 · [子代理结束后的主回答和结构化读取](evidence/serve-structured-agent-answer-20261215/README.md)通过原生 L2 和客户端 L1。已结束的消息不再接受下一发言者的增量。主回答、子代理和客户端工具等待分开核验。设备 rev788 两包仍有混写风险，原生与随包读取器等综合发行，独立包已可用。

A07、A08、A11、A12、Q01、Q02 · [交错引用与消息归属](evidence/serve-client-citation-order-20261215/README.md)完成 L1。使用与原生 L2 相同的中文文件引用边界，另以原生输出库生成子代理、拒答和主助手事件。两种读取器及六版 SDK 的完整流、后缀和查询复核通过。独立包可用，主备随包资格仍在综合发行队列。

A07、A08、A10、A12、Q01、Q02 · [Responses 文本、引用与音频回放](evidence/serve-response-replay-content-20261215/README.md)已完成源码 L2。正常历史控制、冲突注入、中文引用与音频摘要检查、官方 SDK 本机续读均有记录。保留中断前缀无完整录音时的证据边界，主备包随综合发行核验。语音听感和其他后端组合仍待验。

A07、A08、A11、A12、Q01、Q02 · [托管函数与客户端调用](evidence/serve-managed-stream-pairs-20261215/README.md)完成客户端 L1。Python 与 Node 校验托管函数及相邻结果的身份和内容，独立包提供客户端函数与自定义工具筛选入口。原生回放与新版读取器均待下一次综合发行核对双包。保留所有其他后端、恢复、长稳和私有账户组合。

A07、A08、A11、A12、Q01、Q02 · [内建工具与托管操作回放](evidence/serve-response-replay-builtins-20261215/README.md)已完成源码 L2。原生写入器的托管操作与普通客户端调用有不同的参数事件。校验按真实写入路径处理，覆盖持久化、取消、续读、检索及内建执行阶段，保留独立应用核对和下一次综合发行的双包要求。

A07、A11、A12、Q01、Q02 · [Responses 已存流回放核对](evidence/serve-response-replay-integrity-20261215/README.md)已通过 L2。原生服务核对存储快照和保留事件，完整流、末帧续读与普通查询在六版 SDK 上验证。旧包回放仍需应用侧保护。主备实包与恢复留到下一次综合发行。

A01、A07、A12、Q01、Q02 · [独立 Chat 与 Responses 客户端](evidence/serve-chat-detail-20261215/README.md)补齐用量明细、[流式进度与续读](evidence/serve-responses-lifecycle-20261215/README.md)。需使用随包版本的部署在下次综合发行复核。持久任务使用完整源码，已在隔离库核对旧写入端的四种状态。

A01、A12 · [媒体历史](evidence/serve-chat-media-planning-20261215/README.md)已逐项检查原生规划。Chat 文件使用 PDF，原先只通过结构检查的纯文本文件保留为格式反例。范围与剩余依赖见[有限队列](DELIVERY_QUEUE_2026-12-12.md)。

## rev788 服务与客户端交接

rev788 已登记，服务按原意图保持停止。主包 61ed0dfe31a5 和独立回退包 5b43be44ca04 都已更新。登记未启动模型，13 份受保护文件和原有恢复预算保持不变。 [发行记录](evidence/serve-guardian-readers-20261215/issued.json) · [前后清单与证据](evidence/serve-guardian-readers-20261215/registration/installed-conditions.json) · [实机验收](evidence/serve-guardian-readers-20261215/README.md) · [交接回读](evidence/serve-guardian-readers-20261215/registration/operator-readback.json)

登记前的 L2 实机短验中，主备各启动一次，共完成 4 次生成和 8 个隔离回环 HTTP 请求。实际读取项目文档并检查工具回填、流式终态、存储一致、跨租户拒绝和正常停止。同角色的引擎、模型、协议、默认和轻量配置均未改变，复用 4 份容量证据。任务接续的两个同角色方向身份未变，四个跨角色方向核对原许可，仍需显式迁移。

截至本次登记，范围内 231 个方法中有 219 个成功状态声明已核对。其余 12 个仍等待真实生成或内容来源资源。R07 整机冷启动继续暂缓，24 小时长稳由用户执行。 [当前七项及依赖](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)

## rev788 登记前的范围与逐项记录

A12、Q02 · [独立客户端交接](evidence/serve-readers-standalone-20261215/README.md)通过 L1。解出的三个文件可配合 rev786 使用，独立更新不需要服务发行窗口。两包内置的读取器与宿主恢复更新仍列入下一次综合发行。

A08、A12、Q01、Q02 · [Assistants 流式正文、拒答和文件引用](evidence/serve-assistant-content-20261215/README.md)完成 L1，覆盖工具回填、文件检索、取消和未完成消息。六版 SDK 分开记录读取器与 SDK 自身的错误。此项纳入既有客户端交付组，设备继续使用 rev786。

Q02 · [rev786 后随包差异预检](evidence/serve-rev786-handoff-20261215/README.md)完成 L1。两包的客户端和管理文件从分组证明核到分发计划，保留按包业务与登记核验。两组共用下一次 L3，当前未更换在机版本。七项独立工作仍见[有限队列](DELIVERY_QUEUE_2026-12-12.md)。

R09、Q02 · [宿主派发时的自恢复策略版本](evidence/serve-host-policy-handoff-20261215/README.md)已完成源码 L2。旧请求不能借用重新启用后的策略，策略读取不替代完整包校验。主备和受保护入口仍需随综合发行更新，真实宿主重启待窗口。

A01、A07、A11、A12、Q01、Q02 · [Responses 推理正文、摘要、引用和查询字段](evidence/serve-response-terminal-20261215/README.md)完成源码 L1。六版 SDK 的 JSON、完整流、续读与同 ID 查询均有原始记录与反例。保留未完成诊断，随包交付和 MCP 客户端合组。

R09、Q02 · [首次心跳与失联](evidence/serve-host-runtime-admission-20261215/README.md#监护进程首次心跳和断联)已通过源码 L2。首次报告缺失也按 3 秒期限降级并保持健康业务。宿主入口与监护组合计 64 个不同 CPU 用例，随同一次综合发行复核。

R09、Q02 · [宿主启动意图与撤权](evidence/serve-host-runtime-admission-20261215/README.md)已通过源码 L2。检查覆盖永久降权、后台交接及核心账本写入前的窗口。49 项 CPU 用例通过。rev786 的主备包仍需随下次综合发行更新，包外宿主副本另行准备和核验。保留实际重启接管。

A01、A07、A11、A12、Q01、Q02 · [MCP 工具选择与审批规则](evidence/serve-response-mcp-policy-20261215/README.md)已通过源码 L1。客户端按可见请求核对新直接调用，服务端仍负责执行授权。目录、回执、选择与审批在下一次综合发行并组核对。

A01、A07、A11、A12、Q01、Q02 · [MCP 回执与断流后的错误核对](evidence/serve-response-mcp-result-20261215/README.md)已通过源码 L1。完成帧与存储结果冲突时保留公开游标。首轮两个 HTTP 状态码误收已有投影证据并修复。下一次综合发行与目录校验共用一组主备验证。

A01、A07、A11、A12、Q01、Q02 · 已补齐 [MCP 目录、审批和断流恢复的客户端核对](evidence/serve-response-mcp-directory-20261215/README.md)。六版 SDK 的 L1 回放与单元测试通过。rev786 主备包未更新，使用预构建读取器时仍有此限制。合并源码与发行分别记账。

A11、A12、Q01 · [私有 MCP 目录与项目记录](evidence/serve-mcp-private-read-20261215/README.md)已通过 Thor 本机 L2。rev786 原生进程验证了两页工具目录和两个临时租户的只读资源。第二页权限变化、游标循环、URI 错配、串读与断流均被识别。11 项离线合同和 17 个回环 TLS 场景通过。不需要更新设备发行。真实供应商授权和记录分页仍待运营环境。

Q02、R09 · 停止态维护源码在一次版本池读取或一次部署比对内复用已核验的相同历史。四份登记的隔离扫描从 99.725 秒降到 33.884 秒，真实主包比对从 92.814 秒降到 24.568 秒。文件、当前容量和迁移许可仍逐项核对。单次主机观察不能推算完整发行耗时。rev786 主备沿用原管理器，源码改动留待下一次有实际部署需求的综合发行。 [现场对照和边界](evidence/serve-archive-scan-20261215/README.md)

Q01、Q02、Q03 · rev786 主包与独立回退包已登记，服务按原意图保持停止。四组变更共用一次阶段发行。两包的默认与轻量配置共处理 20 个 TLS 请求，两个受管服务在隔离回环上另处理 8 个 HTTP 请求，合计 12 次生成。另用 12 条 TLS Chat 验证了 6 个中断任务，项目资料各读取一次。 [登记](evidence/serve-reader-provider-release-20261215/issued.json) · [四组证据](evidence/serve-reader-provider-release-20261215/registration/conditions.json) · [交接](evidence/serve-reader-provider-release-20261215/registration/operator-readback.json)

发行声明覆盖 219/231 个范围内方法。真实媒体生成及来源检测的 12 个方法、私有供应商、R07 维护窗口、整服务物理内存硬上限、R09 重启接管、语音试听与 24 小时长稳继续保留。 [有限队列和验收级别](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)

A08、A12、Q01、Q02 · rev784 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-reader-task-continuity-20261215/README.md)

Q01、Q02、Q03 的[四组综合发行](evidence/serve-reader-provider-release-20261215/README.md)已完成候选主备原生 TLS 容量短验。A11 的本机连接器、随包读取器与 R09 的入口修复一起交付。私有租户实测、实际重启、R07 和长稳仍独立保留。

Q01、Q02、Q03 的[四组来源和实物核对](evidence/serve-rev784-preflight-20261215/README.md)已完成。冻结点 48 个变化输入均有同级或更高级引用，13 份回执中仅 3 份全输入相同。保留新包签封、迁移、真实接管和 7 条独立工作。

Q01、Q03 的[长稳 Chat 生成参数绑定](evidence/serve-rev784-combined-20261215/README.md)已通过 L1。保留原运行目录，补充复核不启动模型。Q02 将两个客户端、原生连接器和宿主入口的更新归入同一次发行准备。新包未构建，迁移未获准。

A11、A12、Q01、Q02 的[Graph 翻页和容量边界](evidence/serve-graph-continue-20261215/README.md)已通过本机 L2。检查重复目标、页大小和偏移量，保留空页与原始请求目标。与其他连接器共用发行窗口，不替代真实账号验收。

R08、Q01、Q02 的[映射控制进程退出与补位](evidence/serve-mps-reclaim-20261215/README.md)通过 L2。预先观察的固定映射仅在控制进程和两端均回收后释放一次。未观察的预留仍保守扣留。保留非参与者、私有服务器与驱动的物理内存约束任务。

R09、Q02 的[宿主入口撤权](evidence/serve-manual-host-admission-20261215/README.md)通过 Thor 本机 L2。在原生调度和引导两个窗口复核安装身份与授权版本，显式停止保持可用。随包调度端与受保护副本待综合发行更新。真实重启和冷启动组合仍保留。

A11、A12、Q01 的[双租户只读预检](evidence/serve-private-tenant-reads-20261215/README.md)通过 Thor 本机 L2。两个合成账号分别读取真实发行与回归记录。两个方向的串读、最终匿名可读、重定向及回显其他凭据均未通过预检。保留真实租户业务验收。

A11、A12、Q01 的[原生连接器翻页](evidence/serve-provider-pages-20261215/README.md)通过 Thor 本机 L2，复现两项原版失败后 111 项通过。通用 URL 和 HTTP 预算保持不变。rev784 尚未包含这项改动，真实账户权限与内容验收继续保留。

A01、A12、Q01、Q02 完成 [Chat 生成控制 L1 和本机恢复 L2](evidence/serve-chat-reasoning-controls-20261215/README.md)。每种客户端保留 9 个原始案例并拒绝 30 个错配副本。预构建客户沿用既有客户端综合发行条件。

Q03 的[业务与时长复核](evidence/serve-soak-business-audit-20261215/README.md)通过 Thor 本机 L2。五份短验的 87 条业务请求、两份独立中文样本与原始记录一致。rev784 原入口和计划保留。24 小时实跑及首小时真实检查点待用户安排。

A11、A12、Q01 业务准备。私有项目资料的[只读预检](evidence/serve-private-record-preflight-20261215/README.md)已在 rev784 原生 HTTPS 读取器上通过本机 L2。10 个场景共 12 次回环 GET，凭据只在确认匿名 401 后发送。预检只报告状态。真实供应商、租户隔离和分页仍待运营环境。

A01、A12、Q01、Q02 客户端 L1 和本地任务迁移 L2。Chat 源码客户端在交出工具调用、结构化答案或恢复待执行工具前核对声明的字段值。Python 与两版 Node SDK 分别拒绝 20 个异常副本，保留 7 个对照及 47 个既有结果。22 份异常日志未交出工具，4 种旧任务状态显式迁移后保持不变。[回放与迁移](evidence/serve-chat-schema-values-20261215/README.md) 预构建客户与 Responses 共用下次综合发行。

A07、A08、A11、A12、Q01、Q02 客户端 L1。Responses 源码读取器现校验结构化答案的字段值与嵌套约束。六版 SDK 每版通过 8 个正常对照，拒绝 32 个类型错误的副本，120 个工具参数案例与游标不变。[项目查询的 43 帧与恢复记录](evidence/serve-response-schema-values-20261215/README.md) 与用量、工具参数检查共用下一次综合发行。

R08 诊断 L2 通过。两个独立启动的可信控制进程按 GPU 租约共用 64 MiB 固定映射额度。三次超额申请在端点启动前拒绝，释放后可补位。同一 rev784 引擎的 JSON 和 SSE 均回答 42。该机制只约束参与诊断的固定导入。外部进程、服务端及驱动分配仍缺少整服务物理内存硬上限。[实机记录](evidence/serve-mps-lease-admission-20261215/README.md)

A07、A08、A11、A12、Q01、Q02 客户端 L1。Responses 源码读取器在提交游标前校验函数参数。六版 SDK 各保留 20 个正常案例、拒绝 100 个异常副本，44 个历史用量案例逐项一致。rev784 的实际调用正确，随包客户端尚缺这项校验。 [项目资料工具与回放](evidence/serve-function-arguments-20261215/README.md) 需要随包版本时与用量校验合批。

A07、A12、Q01、Q02 客户端 L1 已完成。Responses 源码读取器在交出工具调用或提交游标前核对词元总数、缓存读写和推理用量。六版 SDK 各保留 20 个正常对照，拒绝 200 个异常副本，35 个历史案例逐项一致。rev784 的原始计数正确，随包读取器仍接受异常副本。 [用量与工具回放](evidence/serve-responses-usage-reader-20261215/README.md) 依赖此检查的预构建部署留待下一次合批，其他服务可继续使用 rev784。

## rev784 交付

rev784 主包与独立回退包均已登记，意图为停止。12 组随包需求共用一次综合发行。两包四组 TLS 容量业务及两次受监护业务合计 42 个请求、14 次生成。另用 12 条 TLS Chat 验证 6 次任务中断续答，工具结果均只读取一次。 [发行](evidence/serve-runtime-safety-release-20261215/issued.json) · [12 组证据](evidence/serve-runtime-safety-release-20261215/registration/conditions.json) · [交接](evidence/serve-runtime-safety-release-20261215/registration/operator-readback.json)

接口声明覆盖 219/231。其余 12 个方法依赖真实媒体生成或来源服务。私有供应商、R07 维护窗口、全服务物理内存硬上限、R09 宿主接管、语音试听和 24 小时长稳也都保留。 [有限队列及依赖](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)

## rev784 登记前的逐项验证记录

以下记录涉及的 rev782 随包限制以登记时点为准。

A08、A12、Q01、Q02 · rev782 两个角色的只读项目任务均可显式迁移到任一新包，新包之间也可双向迁移。实际中断 6 个任务并恢复，12 条 TLS Chat 共读取 6 次项目资料，未重复读取。不会自动迁移服务外的 SQLite 任务。 [六个迁移方向](evidence/serve-runtime-task-continuity-20261215/README.md)

Q02 集中处理 12 组随包需求。主备两包各两档容量通过原生 TLS 工具业务，共 4 次启动、8 次生成、20 个请求。显式升级允许新增 MKV 与旧式工具并行选项，默认串行。自动接管仍要求能力等价。设备保留 rev782 停止态。 [容量与迁移证据](evidence/serve-runtime-safety-release-20261215/README.md)

Q01、Q02、Q03 增加[从登记提交检查变化输入](evidence/serve-release-coverage-20261215/README.md)的 L1 复核。补入历史工具迁移回执，保留主备差异和六项实包待验。12 组预构建需求仍共用一次综合发行。

A01、A07、A12、Q01、Q02 已完成 Responses [概率回包与游标](evidence/serve-responses-probability-reader-20261215/README.md) L1。两种读取器均能区分主动隐藏与已请求却缺失的概率，保留中断回查和续读。主备随包读取器待同一阶段发行。

R08、Q01、Q02 已验证[同一租约内多控制进程的映射额度](evidence/serve-mps-shared-admission-20261215/README.md)。预留跨派生进程生效，三个超额申请均在启动前拒绝。独立预算、外部导入及驱动开销仍待覆盖。R07 继续按用户决定暂缓，保留原交接计划。

A07、A12、Q01、Q02 的[托管工具完成后结构化答案](evidence/serve-responses-hosted-answer-20261215/README.md)已完成 L1。读取器在已完成检索或 MCP 执行仅剩工具事件时拒绝缺答，保留审批等待。按已有 Responses 条件合批发行。

A07、A08、R08、Q01、Q02 的[写入回执预留](evidence/serve-object-write-budget-20261215/README.md)完成源码 L2。大写入在排队前检查共享余量，已启动写入丢失回执仍要求按原 ID 复核。整服务硬上限与合并发行继续保留。

A07、A08、R08、Q01、Q02 的[对象回包内存准入](evidence/serve-object-reply-budget-20261215/README.md)已完成源码 L2。实测本地拒绝保留健康工作进程，截断帧和远端故障仍走原恢复路径。写入回执与后续驻留保留独立的处理边界。

A07、A08、R08、Q01、Q02 的[大字段恢复准入](evidence/serve-payload-read-budget-20261215/README.md)完成源码 L2。共用快照只计一次临时源，各目标分别计入展开量。保留驱动、其他读写工作区和总量硬限制的后续工作。

A07、A12、Q01、Q02 的[客户端补丁与本地命令提案](evidence/serve-responses-action-reader-20261215/README.md)完成源码 L1。复用带摘要的三次业务捕获，覆盖直接调用、程序子调用、按 ID 补查和断点恢复。预构建交付并入已有 Responses 发行条件。

A07、A08、R08、Q01、Q02 的[连接内历史展开与同通道重试](evidence/serve-socket-history-budget-20261215/README.md)完成源码 L2。每次展开在移除缓存前检查余量，原连接存储额度不变。双包资格和整服务物理内存上限分别保留。

A07、A12、Q01、Q02 的[Responses 结构化答案与续读](evidence/serve-responses-structured-reader-20261215/README.md)完成客户端 L1。复用 #613 的真实 JSON、SSE 和删除源文件后的读回记录，未重启模型。既有预构建读取器组保留至综合发行。

A07、A08、A10、A11、A12、Q01、Q02 的[多视频轨输入和读取](evidence/serve-matroska-selection-20261215/README.md)完成源码 L2。A11 复用文件解析，私有供应商实读仍待资源。登记包、其他格式和轨道组合、整机恢复与长稳各自保留原验收边界。

A01、A04、A05、A12、Q01、Q02 完成[结构化终态与候选选择](evidence/serve-chat-structured-receipt-20261215/README.md)的客户端 L1 和恢复 L2。复用了原始 JSON、SSE 与工具回填，未重启模型。根键核对只解决客户端的报文问题，值约束继续由原生服务执行。

A01、A07、A08、A09、R08、Q01、Q02 的[后台输入准入与恢复](evidence/serve-response-job-memory-20261215/README.md)已通过 L2。共享预留随后台执行对象释放。两份 rev782 包均保留原行为，六个跨包方向在综合发行时验证。整服务物理上限和其他待交付项保留。

R08、Q01、Q02 已完成[固定来源并发导入及业务连续性 L2](evidence/serve-mps-import-admission-20261215/README.md)。只对同一监督进程管理的映射提前计费，保留任意导入路径与驱动的实际物理总量缺口。没有修改模型对外接口。

A01、A07、A10、R08、Q01、Q02 的[长连接与 Live 解析检查](evidence/serve-responses-parse-memory-20261215/README.md)通过 L2。已核对拒绝后原工具回填、同连接重发和资源归还。大帧在解析前拒绝时不采信通道身份。维持既有综合发行和物理内存待办。

A01、A09、R08、Q01、Q02 的 [Batch 大行读取和原生执行](evidence/serve-batch-memory-20261215/README.md)已通过 Thor L2。文件仍受原有字节与解析限制。原行恢复、拒绝后的执行票据和在线客户独立结算均已检查。两包仍需在综合发行时同步更新。

Q02、Q03 的[来源复核与权限反例](evidence/serve-release-impact-20261215/README.md)已通过 L1。共享记录随部署清单固定，原有 12 个部署条件不变。组外单文件记录要再核业务范围与关联输入，不能直接代替本组验收。

A01、A03、A12、Q01、Q02 已核对 Chat 概率选项与多候选结果，完成[客户端 L1 和旧任务升级 L2](evidence/serve-chat-logprobs-binding-20261215/README.md)。复用既有真实采样和工具记录，没有改变模型采样计算。预构建更新仍待综合发行。

R08、A01、N01、Q01、Q02 的原生 JSON 解析预留已通过 [Thor 双客户 L2](evidence/serve-json-admission-20261215/README.md)。小请求在并发上传和余量受限时仍能完成。保留额外副本、CUDA 分配及整服务物理上限缺口，R07 维护窗口继续暂缓。

R08、A01、Q01、Q02 的引擎请求体扩容预留已通过 L2。原始字节按本地额度计数，替换缓冲按共存需求检查共享余量。整机物理上限仍开放。[原生与实机验证](evidence/serve-body-growth-20261215/README.md)

A01、A12、Q01、Q02 的 Chat 语音回包校验已通过 L1，工具恢复和任务升级已通过 Thor 本地 L2。听感待验和旧包限制保留。[工具与多候选](evidence/serve-chat-audio-binding-20261215/README.md)

A01、N01、R08、Q01、Q02 的原生网关已通过大请求分段转发 L2，分块结束、身份失效和中断上传均有反例。主备实包替换与接续待综合发行，整服务物理内存上限仍开放。[入口进程与真实后端](evidence/serve-ingress-relay-20261215/README.md)

A01、A06、A07、Q02 的取消凭据错误定位已统一。Thor 原生合同验证通过，实包迁移仍在综合发行窗口。[输入错误字段](evidence/serve-credential-param-20261214/README.md)

R08、A01、N01、Q01、Q02 已完成引擎大请求体与可选任务共用预留的 L2 验收。验证包含拒绝、已有小请求能力、上传断开和恢复后的真实 Chat。两个进程间的计量与整个设备的物理硬上限仍需独立证明。[请求体共享预留](evidence/serve-body-headroom-20261214/README.md)

A01、A12、Q01、Q02 已统一 Chat 的请求预算、预检和保存日志校验。源码客户端 L1 和历史任务升级 L2 已通过。随包版本仍有差异，沿用现有客户端综合发行条件。[实测对照](evidence/serve-chat-deadline-20261214/README.md)

N01、R08、Q02 的描述符压力验证已覆盖原生 TLS 入口，保留模型与网关组合的实包验证。[受限进程、鉴权与停止](evidence/serve-ingress-pressure-20261214/README.md)

R08、A01、N01、Q01、Q02 已在独立资源域证明新连接线程被拒时已有运维连接可用，解除限制后同一模型经 TLS 返回 JSON 与 SSE。文件描述符耗尽和永久故障用独立进程对照。保留实包迁移、驱动与设备总量等待验项。[接入压力 L2](evidence/serve-http-pressure-20261214/README.md)

A01、A12、Q01、Q02 已把请求凭据的校验延伸至 Chat 发送前和中断工具日志。客户端按 L1、显式旧任务迁移按 L2 验收，保留当前两包的差异。[验收与迁移](evidence/serve-chat-request-credentials-20261214/README.md)

R08、Q01、Q02 已在 Thor 验证只收紧内存回收阈值时的选择性拒绝和请求恢复。保留驱动与设备端总量、实包迁移和长稳待验项。[业务记录](evidence/serve-optional-high-20261214/README.md)

R05、R08、Q02 已用 Thor 的进程和线程轨迹验证任务名额满时保留轻量模型。拒绝次数为零时同样检查已绑定的任务上限。旧版双包仍需按同一资源恢复条件交付，保留整服务物理内存上限和冷启动待验项。[实机与分发证据](evidence/serve-task-headroom-20261214/README.md)

R08 隔离进程继承限制的缺陷已按 Thor L2 修复并覆盖 12 个工作入口。生效的进程地址空间限制独立于整服务物理上限，保留后者及实际双包资格。[内核读数与适用边界](evidence/serve-worker-inheritance-20261214/README.md)

已按 L2 验证 R08 隔离进程共享准入及 A05、A10、Q01、Q02 的受影响行为。12 类进程在启动前与模型和实时通话共用额度。普通 Chat 保持可用，结构化输出、向量和 PDF 可在余量恢复后重试。仍需实际双包和整服务物理内存边界。[受限验证](evidence/serve-isolated-worker-memory-20261214/README.md)

A10、R08、R09、Q01、Q02 在源码版将实时通话子进程纳入可选模型内存准入。已实测受限拒绝、原业务连续和恢复后重新准入，随现有实时服务组进入 L3。整服务物理内存上限、宿主接管和 R07 冷启动仍待验。[新旧版对照](evidence/serve-live-worker-memory-20261214/README.md)

A10、R08、R09、Q01、Q02 的媒体进程延迟退出回收已通过 Thor L2。并入现有实时服务交付条件，保留整服务物理内存边界与宿主重启验收。[故障复现与真实呼叫](evidence/serve-media-retirement-20261214/README.md)

A10、R08、R09、Q01、Q02 已按 L2 验证入站 SIP 中继独立失效、回收与恢复。现有 12 组交付条件中的实时服务组增加中继管理，六个迁移方向仍待签封后的实际程序核验。宿主重启、R07 维护和物理内存总上限继续保留。[实机结果](evidence/serve-sip-recovery-20261214/README.md)

Q01、Q02、R08 已按 12 组交付条件复核可选媒体的分发差异。增量发行工具增加选定三份媒体程序的身份验证，保留旧包与六向迁移验收边界。[预演与校验](evidence/serve-live-distribution-20261214/README.md)

R08、Q01、Q02 已完成 SIP 信令、音频及 WebRTC 单进程地址空间的 L2。保留服务总量和预构建交付要求，未更换 rev782。[限额、拒绝和通话](evidence/serve-live-address-space-20261214/README.md)

A07、A11、A12、Q01、Q02 完成混合工具额度与流式参数的客户端 L1。18 份真实回包和 416 个中断位置均通过，原包保留，沿用既有 Responses 交付组。[混合工具验收](evidence/serve-hosted-call-budget-20261214/README.md)

R08、Q01、Q02 已核验加载任务归还预留后继续占用内存的情形。相同字节总数不可复用旧读数。源码 L2 通过，沿用原交付组，跨进程物理上限保持待验。[实机对照](evidence/serve-memory-observation-20261214/README.md)

R08、Q01、Q02 已核实 CPU 子进程的默认设备可见性与原生严格 JSON 业务。整服务设备额度仍需覆盖其他进程、导入和驱动分配。[设备可见性实测](evidence/serve-worker-visibility-20261214/README.md)

R08、Q01、Q02 已把共享预留复核延伸到文件读取的各次增长。真实内存压力下的 ASR 局部拒绝及恢复通过，保留后续跨进程与实包验收。[读取压力与转写恢复](evidence/serve-asset-transfer-20261214/README.md)

R08、Q01、Q02 已验证实时连接与辅助模型双向准入、隔离和请求触发的恢复。保留跨进程及驱动内存硬约束，主备包按同一冻结后增量验收。[双向实机验证](evidence/serve-auxiliary-reservations-20261214/README.md)

Q01、Q02 的任务迁移准备已可独立于新包构建执行。签封后必须核对包与预演身份并重新检查许可。当前候选保留六个方向的真实续答验收。[输入与组合](evidence/serve-transition-preparation-20261214/README.md)

R08、Q01、Q02 补齐同进程实时连接的预留总量检查。已用两个实际 TLS 客户端核对超额拒绝、归还、原连接连续性和普通请求。跨进程及驱动硬上限保留。[实机记录](evidence/serve-realtime-headroom-20261214/README.md)

Q02、Q03 已冻结 11 个条件的[合批差异与证据索引](evidence/serve-recovery-distribution-20261214/README.md)。两包保持 rev782，按业务需要安排一次综合发行。源码追溯与实包验收分别记录。R07 继续等维护窗口。

A12、Q01、Q02 在源码客户端补上 Assistants 工具步骤与回填检查，复用了原生流、工具查询和中断记录。依赖此能力的随包客户端沿用既有交付组。[Assistants 工具流对照](evidence/serve-assistant-stream-binding-20261214/README.md)

R05、R08、Q01、Q02 已通过待升档重启的实机组合。主档无法容纳时可先恢复上次已确认的轻量档，继续等待恢复条件。登记仍为 rev782，沿用自适应控制器合批项。[升档中断实机记录](evidence/serve-pending-promotion-20261214/README.md)

A07、A11、A12、Q01 和 Q02 的模型与上下文身份已在 Responses 三条读取路径核对。复用 TLS 项目查询、原生别名和程序工具记录。错配不提交终帧，合法历史的调用、结果和查询均保留。L1 不涉及服务端发行。[模型与历史身份](evidence/serve-response-context-20261214/README.md)

R05、R08、Q02 已在独立资源组验证进程数上限导致的创建失败。新失败打断升档恢复，计数稳定后允许继续，原切换历史保持不变。旧版兼容性检查移除了对上次构建目录的隐含依赖。未执行实际主轻模型切换。[内核记录与四组时点](evidence/serve-pid-pressure-20261214/README.md)

A01、A12、Q01、Q02 已补齐 Chat 流标记空值、与选项组合、SDK 桥接用量和恢复时的工具准入。客户端 L1、持久任务升级 L2 通过，随包变更沿用客户端合批条件。原生模型和登记没有改变。[请求与回包对照](evidence/serve-chat-stream-projection-20261214/README.md)

R08、A01、A12、Q01、Q02 补验已使用同一次实机启动。已知大小预检可避开这次超额导入。驱动拒绝时，独立导入方退出后其额外计量消失，模型与私有服务端持续在场。两端显式取消均核对原始终态，结束后同一模型正常回答。整服务物理硬上限、随包客户端和暂缓的 R07 冷启动继续保留。[实机记录](evidence/serve-mps-client-lifetime-20261214/README.md)

A01、A12、Q01 和 Q02 的显式取消已按客户端合同 L1 与持久任务升级 L2 验证。两端均按原始凭据向同一进程申请取消，只读受理结果，无自动重试。尚未纳入 rev782 两包，沿用同一项客户端合批交付条件。[读回与升级](evidence/serve-client-cancel-20261214/README.md)

R08 新增受限进程导入外部 CUDA 存储的 L2 反例。即使驱动返回超额错误，客户端驻留期间的 NVML 计量仍可超过配置值。保留整服务边界任务。后续外部导入需在调用前约束预算或验证隔离进程退出回收和核心业务连续性。rev782 两份程序未直接链接该调用。[实机证据](evidence/serve-mps-import-20261214/README.md)

R05、R08、Q02 的升档复核已完成源码 L2。升档意图写入后，控制器在允许排空前再次核验轻量服务就绪和内存观察。主备包复现提前停模请求，源码保持原切换记录。随包交付沿用现有资源压力条件。实际模型切换与整服务物理内存硬上限均未由本次验证覆盖。[日志与反例](evidence/serve-promotion-handoff-20261214/README.md)

A01、A10、A12、Q01 和 Q02 已验证 Python 客户端在预检等待期间复用请求对象的行为。服务端录音上界和精确文件计划沿用原有实机记录，分别验证模型、别名、用户录音段数和请求类型。客户端合同 L1 和持久任务升级 L2 已通过，随包更改归入同一项客户端更新。[原始回包与对照](evidence/serve-preflight-binding-20261214/README.md)

R05、R08、Q02 已验证轻量档恢复时独立核对主机和服务资源组的健康时长。Thor 实机采集到一例 `memory.events.high` 未变化的组内 OOM，rev782 主备控制器均提早发出恢复提议，源码等待新的完整恢复区间。该修复不提供统一物理内存上限，也不替代已暂缓的 R07 冷启动。[L2 读数与旧包对照](evidence/serve-pressure-recovery-20261214/README.md)

A07、A10、A11、A12、Q01 和 Q02 已通过 MKV 文件输入的 L2 短验。覆盖归类、无视频轨时的错误、文件与内联输入、计数、结构化 JSON、SSE、删除视频后的读回及跨租户隔离。已登记的 rev782 视频进程仍有两个超时反例。要求随包交付的部署在同一次 L3 核对新能力声明、显式迁移和主备包。未验证的封装组合与媒体生成任务继续保留。[实机和回放](evidence/serve-matroska-input-20261214/README.md)

A07、A08、A11、A12、Q01 和 Q02 已核实 Responses 程序项在原生 JSON、SSE、续读和补查中的一致性。源码读取器按可见历史核对父子调用关系、程序和执行结果。服务端继续认证封存状态，调用方仍须核准实际权限。沿用现有的随包读取器发行条件。[L1 记录](evidence/serve-response-program-binding-20261214/README.md)

A07、A08、A11、A12、Q01 和 Q02 已验证 Responses 源码客户端按请求解析可见的动态目录，在读取完成结果前检查搜索配对、路径、权限声明和激活顺序。服务器保存但当前请求不可见的历史、工具参数和实际执行授权仍需应用核实。rev782 两包的更新与直接调用检查共用一次综合发行。[L1 回放证据](evidence/serve-response-tool-discovery-20261214/README.md)

R07、R08、R09 和 Q02 已验证独立签发在恢复标记出现时保留原请求与设备额度。冷启动与外层资源验收均要求确认标记不存在，外层原用户检查能在不预加载工作区代码的情况下选择 rev782 主包。仍需实际冷启动、压力与接管组合，受保护的许可代码随综合发行交付。[101 项主机检查及边界](evidence/serve-cold-lease-checks-20261214/README.md)

R05、R07、R09 和 Q02 已补上共享 GPU 租约旁的配置恢复标记检查。Thor L2 覆盖新启动、控制器重试、执行前复核与健康进程停服。设备域实机冷启动、宿主重启接管和整服务物理内存硬上限仍未验收。[主机回放](evidence/serve-lease-recovery-marker-20261214/README.md)。

A07、A08、A11、A12、Q01 和 Q02 已补齐 Responses 客户端的直接调用次数检查及终态冲突检查。流式续读和历史查询核对全部调用，保留拒答和诊断结果。源码 L1 已通过。限定随包客户端的部署仍待合批升级。见[验证记录](evidence/serve-responses-call-limits-20261214/README.md)。

A01、A04、A12、R10 和 Q01 已核对旧函数的严格声明、显式迁移、工具选择、持久任务派发和多候选恢复。旧函数历史旁的空数组已在源码兼容。旧式声明显式并行已在源码完成 L2，保留其他媒体与业务组合及下次随包交付。[并行函数与真实回填](evidence/serve-legacy-parallel-20261214/README.md)具体级别与依赖见[当前队列](DELIVERY_QUEUE_2026-12-12.md)。[助手历史输入对照](evidence/serve-chat-nested-history-20261214/README.md)

A01、A08、A12、Q01、Q02 · 助手历史的两个推理字段中仅一个有文本时，源码版 Chat、审核和 Evals 现能读到相同内容。Python 与 Node 源码客户端会在下一轮的请求副本里去掉与字符串配对的空字段。如果助手历史同时含有 `reasoning` 和 `reasoning_content`，且其中一个为 `null`，rev782 两份包的审核或 Evals 可能漏掉另一个字段的文本。使用新版源码客户端，或只发送有值的字段。允许不受控调用方直接提交这类历史且依赖审核的部署，需要先升级服务端或在入口验证字段。 [验证记录](evidence/serve-history-alias-projection-20261214/README.md)

rev782 主包与独立回退包均已登记。七组预构建需求已逐项核对。两份包各验证两种容量配置，加上两次受管业务，共完成 40 个原生 TLS 请求、14 次生成。停止态登记启动模型 0 次，13 份客户与恢复状态保持不变。原生预检可核对媒体输入、协议与模型名称。Chat 和 Batch 可在已转写的录音上设置缓存断点。Chat 支持历史语音引用、空工具字段与可空响应格式。Python 和 Node 客户端可以核对审核、语音、工具与流式文字。使用 Responses 时，只有在同一授权历史中能唯一匹配待回填函数，才可省略调用 ID 或传空值。未提供封装总时长的 WebM 需要可靠的末帧时间区间。 [设备回执](evidence/serve-inference-contract-release-20261214/issued.json) · [分组证据](evidence/serve-inference-contract-release-20261214/registration/conditions.json) · [长稳入口](evidence/serve-inference-contract-release-20261214/registration/operator-readback.json)

私有供应商、R07 的 NVML 不可用冷启动、R08 整个服务的物理内存硬上限、R09 宿主重启、缺少后端的 12 个方法、语音试听及用户执行的 24 小时长稳继续跟踪。

A08、A12、Q01、Q02 · 只读项目任务现可在主包和回退包的协议之间显式迁移。两份 rev780 的老任务也都可升级到任一新角色。新补的五个方向已做 L2，工具结果保存后中断再续答，每个任务只读了一次真实资料。新增只读预检同时报告六个方向，实际任务仍须逐项审核计划。 [五次中断及续答](evidence/serve-task-pair-continuity-20261214/README.md)

## rev782 登记前的逐项验证记录

以下版本限制对应当时的 rev780。rev782 的分发结论以上方登记材料为准。

A07、A12、Q01 和 Q02 已按 L1 验证 Responses 文字和拒答在流式展示、历史补查及终态之间的一致性。采用源读取器时传入原始流式选项，随包限定仍沿用现有综合发行条件。[两份原件与六版 SDK](evidence/serve-response-text-replay-20261214/README.md)

A07、A11、A12、Q01 和 Q02 已完成 Responses 工具选择的客户端 L1。可识别事件和终态一致但与原请求冲突的调用。重读时保留原始工具声明和选择条件，应用继续负责授权与去重。[限定名、动态发现与程序子调用](evidence/serve-response-tool-policy-20261214/README.md)

A07、A08、A11、A12、Q01 和 Q02 的函数结果关联已做 L2 实机及持久化验证，SDK 与错误字段位置按 L1 验证。原 ID 明确时沿用原关联。新源码允许在同一历史中补全唯一关联，rev780 仍要求原 ID。需要预构建支持时并入下一次综合发行。[原始回包与迁移](evidence/serve-response-result-binding-20261214/README.md)

A07、A11、A12、Q01 和 Q02 的 Responses 函数及自定义调用回执按 L1 通过。已核对命名空间、异步标志、程序归属、同名工具和已存调用的恢复。源码读取器可用，随包版本与语音和审核共用后续发行。[九份工具记录与断流恢复](evidence/serve-response-call-identity-20261214/README.md)

A07、A10、A12、Q01 和 Q02 的语音响应读取已通过 L1。复用真实语音、历史读取与取消回包。源码客户端可用，随包版本保留综合发行需求，人工听感仍待验。[录音、异常样本与 24 个中断位置](evidence/serve-response-audio-reader-20261214/README.md)

A07、A08、A12、Q01 和 Q02 的 Responses 审核客户端及声明已通过 L1。覆盖项目文档工具、回填、预热和后台读取。恢复时需保留原请求与已出现输出的游标标记。仅限随包读取器的部署和 Chat 审核共用后续综合发行。[原件、异常样本与断流续读](evidence/serve-response-review-20261214/README.md)

A01、A08、A12、Q01 和 Q02 已核对 Chat 审核响应及其与持久化工具任务的组合。客户端与公开声明按 L1 通过，工具日志及 #537 来源的任务按 L2 通过。仅限随包客户端的部署保留取包需求。[原始回包、反例与旧任务](evidence/serve-review-terminal-20261214/README.md)

A12、Q01、Q02 的主名项目查询已通过两种旧版本直接迁移至 WebM 源码引擎的 L2。显式升级保留任务预算，工具结果可复用，未知状态继续保持。[两次接管与适用范围](evidence/serve-task-media-upgrade-20261214/README.md)。设备登记和其他部署依赖不变。

A01、A12 和 Q02 已修正原始提示、工具和媒体历史中显式空输出格式的公开结构判断。Chat 与预检共 64 个组合通过 L1，内置声明随同预检组交付。[声明差分与使用边界](evidence/serve-chat-history-shapes-20261214/README.md)

A07、A10、A11、A12、Q01 和 Q02 的 WebM 输入组合已通过原生 L2 与客户端 L1。两份 rev780 视频工作进程继续拒绝无总时长的录制文件，此预构建需求进入同一交付队列。[时间轴、文件和流式读回](evidence/serve-webm-timeline-20261214/README.md)。原有其他媒体、后端和恢复组合继续保留。

A01、A08、A12 已验证将已保存的 Chat 语音回答转换为历史引用，覆盖先前的工具结果、SSE 和多个候选。Q01 已复核 #533 任务的显式升级与去重。Q02 随包客户端仍按实际预构建需要合批。 [六版 SDK 与安装包读回](evidence/serve-audio-history-client-20261214/README.md)

A01、A08、A12、Q01 与 Q02 已核对 v4 能力文档和 32 个 Chat 别名的发现。Thor 上完成一次 rev780 主名任务协议迁移与一次别名任务恢复，两个应用进程均在真实工具结果落盘后中断，恢复后各自只提交最终回答。Node 源码客户端可直接接入当前安装包的主名。 [原始回包与版本边界](evidence/serve-model-discovery-20261214/README.md)

A01、A12、Q01 和 Q02 已核对 Chat 预检在实际录音、PDF 与审核组合上的报告。别名和协议摘要可从候选响应读回；主包与回退包的旧预检声明已核对，按部署需求纳入阶段发行。 [验收](evidence/serve-preflight-plans-20261214/README.md)

Q02 · 已登记 rev780。主包和独立回退包都能从实际安装的管理器生成 v6 资源域启动配置。两包均通过真实项目工具回填与旧式 MOV 上传、流式识别及持久读回，错误视频返回 400，其他租户读取返回 404。四组容量与两次受管业务共 40 个公开请求、14 次生成。停止态切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备回执](evidence/serve-observer-mov-release-20261213/issued.json) · [两份包](evidence/serve-observer-mov-release-20261213/registration/packages.json) · [已安装管理器](evidence/serve-observer-mov-release-20261213/registration/installed-resource.json)

R01、R08、Q01、Q02 已补齐辅助线程创建失败后的同代业务连续性，正式主、回退包的可选资源域启动配置也已核对。日志采集缺失在本代保持可见，持续低内存保护及启动准入仍然生效。新管理源码已进入 rev780 两包。 [Thor 业务与宿主配置](evidence/serve-observer-thread-capacity-20261213/README.md)

A07、A10、A11 与 Q01 已完成无品牌标记 QuickTime 的原生文件输入、MCP 类型保留及 Responses 业务短验。受控 Dropbox 下载覆盖通用二进制和显式 QuickTime 两种响应；实际租户账号另列。Q02 已随 rev780 交付两份预构建包。 [源码、帧与端到端证据](evidence/serve-quicktime-legacy-20261213/README.md)

A07、A08、A12 和 Q01 的 SDK 读取现覆盖项目工具调用的输入历史与会话历史。三张真实原页和分别派生的分页合同均已验证。历史读取与实时工具读取已随 rev780 同批分发。 [历史项与下一页](evidence/serve-tool-history-20261213/README.md)

A07、A11、A12 和 Q01 已补齐旧版 Python／Node 读取异步与延迟工具声明、搜索调用和发现结果的合同。13 个 Thor 原始请求完成 130 次官方 SDK 离线读回，覆盖独立续聊、服务端及客户端发现、工具回填和持久结果。源码可单独采用，rev780 的两份预构建包均已交付。 [原始回包与逐版结果](evidence/serve-async-tool-flags-20261213/README.md)

Q02 · Thor 已登记 rev778。长工具调用心跳、程序化工具严格读取与可选宿主定时器清理已进入主包和独立回退包。四组容量与两个受管包共处理 46 个公开请求、14 次生成。两包的真实视频调用耗时 138.5～138.8 秒，分别收到 27 和 27 个心跳，回放与下载一致。设备按 STOPPED 意图登记，切换启动模型 0 次，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-tools-stream-release-20261213/issued.json) · [原始受管业务](evidence/serve-tools-stream-release-20261213/registration/managed.http.tar.gz) · [长稳入口](evidence/serve-tools-stream-release-20261213/registration/operator-readback.json)

Q02 · 长工具流、严格工具读取与宿主清理的两个正式发行程序已在 Thor 验证 primary 和 light 容量。四次模型启动、8 次生成、20 个公开请求通过。两版官方 Python 客户端通过真实项目查询、SSE 回填、持久化及跨租户拒绝。设备仍登记 rev776，签封后受管业务和停止态切换属于同一次综合发行。 [正式程序与四组原始回包](evidence/serve-tools-stream-release-20261213/README.md)

Q02 已冻结心跳、程序化工具读取和可选宿主清理的下一组发行输入。原生来源各自保留 rev776 的直接父提交，客户端及管理模块有独立签封预检。两份旧包对原发行输入通过，对本组输入分别报出预期的四项差异。正式程序资格和设备登记继续在综合发行阶段执行。 [范围及回执](evidence/serve-distribution-preflight-20261213/README.md)

R09、N07 和 Q02 已核对可选宿主定时器清理中断后的恢复。rev776 旧管理器会阻塞后续原生入口卸载；修复版在 Thor 的原生 Guardian 和 CPU 业务角色存活期间撤下了故障触发器。源管理入口可用，预构建管理器随阶段发行更新，真实宿主重启继续单列。 [L2 证据](evidence/serve-host-trigger-removal-20261213/README.md)

A07、A11、A12 和 Q01 的程序化工具读取已通过 L1。四个 Python 版本和两个 Node 版本使用原始 JSON 与 SSE 读出同一资料引用及父调用身份。Q02 将三份客户端文件与长工具流心跳纳入同一次后续综合发行。 [逐版核对](evidence/serve-program-tool-contract-20261213/README.md)

长工具调用期间的 SSE 心跳和 HTTP 终态已修复。rev776 的 120 秒客户端曾断连，同一客户端在 Thor 候选上用 139 秒完成，收到 27 个心跳，按原 ID 读回的 41 个业务事件与实时流一致。两次下载及越租户拒绝均通过。设备继续使用 rev776，预构建修复随下次综合发行交付。 [A07/A12 与 Q01 验收](evidence/serve-response-idle-20261213/README.md)

rev776 的程序化 Python 在容器里读取项目 MP4，写出带标记的 1,888 字节视频。严格 JSON、文件引用、两次下载和持久回放均与原件核对。其他租户请求已有及缺失文件均得到 404。成功短验用了 1 次模型启动、9 个 HTTPS 请求，取得 41 个流事件，设备租约 173.1 秒。 [业务回执](evidence/serve-program-video-artifact-20261213/README.md)

Thor 已登记 rev776。主包和独立回退包均已通过交接写作、同线程续问与并行视觉工具回填。四组容量共 56 个公开请求，两次受管服务共 34 个请求。四版 Python 的同步、异步接口和两版 Node 对这两份包及选配恢复线程完成 60 次原始流读回。设备登记保持 STOPPED，模型启动 0 次，13 份客户和恢复文件均已核对。 普通部署使用直接 CUDA。另有显式选择的私有 MPS 文本配置，可复用同一主程序。私有计算服务退出后，守护进程在 63.5 秒恢复业务；恢复前、后的 JSON 和恢复后的 SSE 均成功。跨进程共享物理内存硬上限仍待设备强制接口。 [设备登记](evidence/serve-integrated-recovery-release-20261213/issued.json) · [实际包与回退](evidence/serve-integrated-recovery-release-20261213/registration/packages.json) · [可选 MPS](evidence/serve-integrated-recovery-release-20261213/registration/optional-mps.json)

Q02 已取得本轮真实四容量及双包迁移回执，R08 的普通配置以实测 CUDA 申请额度登记。工具历史的源码摘要必须与对应的构建和容量回执相符。 [资格与下一步](evidence/serve-integrated-recovery-release-20261213/README.md)

R09 已验证宿主撤权与在途自动恢复的交错。真实 systemd 定时器与独立原生入口都会在最终移交前复核配置，同一安装重新授权后的新调用已通过。常规 NVML 下的本次宿主准入已完成 L2，实际重启及失去 NVML 后的冷启动组合继续列在队列。Q02 已对 rev774 双包核对下一阶段输入。 [宿主及双包证据](evidence/serve-host-trigger-admission-20261213/README.md)

A07、A08、A12、Q01 新增一组 L2 证据。真实 Responses 同轮两次同名调用的逆序视觉回填、已存会话续答和跨租户读回均已验证。普通提示有一次只发出单个调用；明确给出两组参数后才观察到两个调用。此项已可直接从源码接入，预构建与阶段发行合批。 [Thor 业务与客户端回执](evidence/serve-responses-parallel-media-20261213/README.md)

R08 的原生恢复已覆盖私有 MPS 计算服务器消失。模型使用内核 pidfd 关闭执行准入；Guardian 在选定的连续租约内完成旧代清理、设备探测和单次恢复，原网关继续服务。源码另支持受管 CUDA 申请额度。整服务物理硬上限保留，已在当前 Thor 找到独立于客户端额度的驱动分配。 [Thor 回执](evidence/serve-mps-server-custody-20261213/README.md)

R08 已验私有服务器的 Linux 内存压力和同进程多上下文的共享额度。对有完整预留计划的文本启动，运行时在首笔设备申请前拒绝确定超出 MPS 或项目 CUDA 额度的计划。额外上下文继续占原进程额度。整服务硬上限仍待证明客户端以外的设备分配覆盖。 [驱动与业务回执](evidence/serve-mps-driver-budget-20261213/README.md)

R08 已在真实模型启动前接入私有 MPS 后续客户端限额，并修正运行日志的 CUDA 计量范围。在同一受管服务域已验证拒绝新连接、两个客户端并用、局部 OOM 后原服务继续回答及正常清理。下一项核算驱动私有分配与外部共享存储的归属和可强制性。 [Thor 组合实测](evidence/serve-mps-aggregate-20261213/README.md)

R08 已接入服务自管的私有 MPS。容量选择、随包启动器、设备驱动和原生模型按同一额度启动。Thor 的业务回包、正常退出、进程被杀后的租约交接及驱动按整 GiB 显示的边界均有实测。整服务跨进程、跨分配类型的物理总额继续列在 R08。 [设备与合同](evidence/serve-owned-mps-20261213/README.md)

R08 已在当前 Thor 实测驱动级 MPS 单客户端限额，以及与 Linux 资源域组合的效果。原生启动和受管配置可显式要求成功连接 MPS，默认通路继续可用。两个并行客户端及单进程混合分配均给出整服务硬上限反例。现有监护器对同 UID 外部客户端的识别已实测，受管 MPS 生命周期和整服务硬上限仍列入总计划。 [设备证据](evidence/serve-mps-resource-limit-20261213/README.md) · [分级队列](DELIVERY_QUEUE_2026-12-12.md)

A07、A08、Q01 已在 Thor 复现并修复普通写作误拒答、真实拒答后下一次 Run 被输入校验拒绝。与直接 Chat 对照的写作、严格 JSON、只读工具回填、拒答流及持久的下一轮输入均取得公开回包。Q02 当前登记为 rev774，源码修复进入下一次按部署需求安排的预构建发行。 [实际请求与失败记录](evidence/serve-handover-writing-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md)

Thor 已登记 rev774，主包与独立回退包均已交付 Assistants 的采样默认值、空线程、中断消息、失败步骤和随包读取器。四组容量及两次受管服务共启动 6 次模型、处理 82 个公开请求。六次取消均保留了部分拒答，同一进程随后均答出 42。设备登记保持 STOPPED，0 次模型启动，13 份客户与恢复状态逐项核对。 [设备登记](evidence/serve-assistants-terminal-release-20261213/issued.json) · [双包及模型质量边界](evidence/serve-assistants-terminal-release-20261213/README.md)

A12 的 Assistants 读取器已在四版 Python 的同步与异步入口及两版 Node 上对照真实回包。正常、部分和空消息均能按本轮 Run 读回，缺失终态时会报错。Q02 已随 rev774 交付七个原生文件和三份客户端文件。PR #497 已核对后续线程的拒答历史和混合正文渲染，此次补齐其上游的公开请求准入与业务续问。 [客户端回执](evidence/serve-assistant-client-readers-20261213/README.md) · [渲染对照](evidence/serve-assistant-refusal-history-20261213/README.md) · [公开续问](evidence/serve-handover-writing-20261213/README.md)

Thor 已登记 rev772。主包与独立回退包均支持 Assistants 检索开始及文件引用增量，启用托管 shell 网络时都能在供应商返回 401 后阻止默认 SDK 重复提交。签封前后的成功短验共 76 个公开请求。设备登记保持 STOPPED，0 次模型启动，13 份受保护状态逐一核对。 [本轮登记](evidence/serve-citations-provider-release-20261213/issued.json) · [剩余范围](DELIVERY_QUEUE_2026-12-12.md)

Assistants 两个 Run 入口的采样取值、工具回填和旧配置修正已在 Thor 对象库验收，空线程的非法请求也已核对零写入。两项输入修复已随 rev774 交付。 [源码及合同](evidence/serve-run-sampling-contract-20261213/README.md)

A07、Q01 已核对带工具附件的两条消息与 Run 一起写入，A12 的 404 读取复用六版 SDK 原件。 [事务与客户端](evidence/serve-run-message-atomicity-20261213/README.md)

A07、A08 和 A12 已核对 Assistants 中断消息的状态、旧记录、SSE 及 SDK 回调。12 项原生合同通过，包括失败步骤的错误码和消息。Thor 上实际取消后，同一模型继续服务。该修复与两项输入修复已随 rev774 交付。 [源码与业务证据](evidence/serve-assistant-message-terminals-20261213/README.md)

真实供应商账号、12 个依赖后端的方法、物理故障组合、人工听感与用户长稳继续保留。

## 本次登记前的阶段记录

### rev770 登记记录

Thor 已登记 rev770。主包与独立回退包均可执行程序化 Python 工具，返回严格 JSON 并回放持久 SSE。停止态登记核对了 13 份客户与恢复状态。 [本次登记](evidence/serve-python-runtime-release-20261212/issued.json)

六版客户端已验证程序工具读取、生成文件下载及真实供应商错误。rev770 主包可从 GitHub 查询本项目的发行提交；供应商拒绝凭据后原模型继续服务。私有账号授权、12 个依赖生成或来源后端的方法、维护窗口、听感与用户长稳继续跟踪。 [供应商实测](evidence/serve-public-project-provider-20261213/README.md) · [有限队列](DELIVERY_QUEUE_2026-12-12.md) · [全量目标](serve-master-goals-v2.json)

主线跟踪的两个预构建包差距是 Assistants 检索回调／文档引用，以及托管 shell 供应商返回 401 时阻止 SDK 自动重复提交。两项均已完成针对性验证，接入下一次适用的综合发行。 [交付队列及依赖](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)


### rev766 发行后至 rev768 登记前

A07、A11、A12 和 Q01 的容器凭据工作已完成本机 L2。原生 Responses、Live 及 Evals 的公开声明与执行授权分开，项目文件、受控端点与 Evals 采样均取得真实回执。目标继续保留程序化 Python 子调用、实际供应商和独立后端的待验项。 [本阶段证据](evidence/serve-container-tool-credentials-20261212/README.md)

Thor 已登记 rev766。主包和独立回退包均提供原生 Responses PCM 音频、离线 shell 直接及程序子调用、持久回放和可选解释器。切换时设备保持 STOPPED，模型启动 0 次，13 份客户与恢复状态逐项核对。 剩余 12 个媒体／来源方法、4 个图像事件及长稳仍有各自的验收条件。 [设备回执](evidence/serve-audio-shell-release-20261212/issued.json) · [业务、双包及回退证据](evidence/serve-audio-shell-release-20261212/README.md)

托管 shell 的直接调用和程序子调用已能读取部署方指定的一个 HTTPS 端点。Thor 上 13 项原生合同、4 项受管合同通过；两个成功租约共 28 个公开请求。按原 ID 重开和两个 SDK 读回时端点收到 0 次请求，取消期间的临时文件没有提交。设备当前登记 rev766，受控读取随下次综合发行交付。 完整域访问及供应商实测另行跟踪。 [A07、A11、Q01 的原始证据](evidence/serve-shell-resource-20261212/README.md)

A07、A11 和 Q01 的离线程序化 shell 已通过真实模型及进程重开短验。命令输出、租户工作区变化及调用身份原子提交，取消、过时写入、并发子调用和六版 SDK 续读有独立校验。下次综合发行统一核对 Responses 音频、离线 shell、可选资产及客户端，当前设备登记为 rev764。外连策略、资源受限方法和其他总计划事项继续保留。 [业务证据](evidence/serve-program-shell-runtime-20261212/README.md)

可选 shell 的封包与缺件隔离已经通过定向验收。引擎和独立默认程序均有资产入口，Thor 上恢复原模块后同一进程重新提供工具。程序化调用可以基于已合入的工作区和直接调用继续开发，正式主包与独立回退包在下一次综合发行各自签封。 [L2 证据](evidence/serve-hosted-shell-package-20261212/README.md)

托管 shell 的 direct 离线执行和两种输出事件经过源代码与单 Thor 业务验收。实际文件查询、后台取消及六版 SDK 的同 ID 续读均通过，事件覆盖 55/59。程序化调用、受控外连和四种图像生成事件继续保留。 [原始回包与部署界限](evidence/serve-hosted-shell-output-20261212/README.md)

Responses 音频已通过 L1 合同和 L2 原生短验。四版 Python、两版 Node、原 ID 续读、取消和独立 ASR 覆盖了四种新增的标准事件。累计 53/59，余下两种托管 shell 输出和四种图像生成事件继续保留。设备默认是 rev764。 [验收和原始记录](evidence/serve-responses-audio-20261212/README.md)

Thor 已登记 rev764。主包、独立回退包均提供分块上传、助手混合正文与拒答、存储读回及工具回填。受管服务的 JSON 和 SSE 均答出验收时的发行号 762。消息声明修正后复核了 14 个原请求及 28 个畸形输入；登记保留停止意图和 13 份客户与恢复状态。 [设备回执](evidence/serve-chat-uploads-release-20261212/issued.json) · [业务实测与封包修正](evidence/serve-chat-uploads-release-20261212/README.md) · [完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48885749439)

上一版单 Thor 常规部署基线为 rev762。已修复阻塞 rev760 升级的视频声明迁移问题，已核对原生 TLS、Chat 与 Responses 的 JSON/SSE、工具回填、停止和独立回退资格。此部署范围当前没有已知阻塞。主线按变更风险合入，已交接的独立管理入口曾完成 rev760 到 rev762 的实际事务。rev764 随包管理器也已核对这条显式迁移。 [有限队列](DELIVERY_QUEUE_2026-12-12.md) · [实际登记](evidence/serve-video-software-codecs-20261211/issued.json)

Thor 已登记可回退的视频输入发行 rev762。两份发行包均支持通过 Responses 提交 HEVC Main 和 AV1。实机共 6 次模型启动，12 次生成均读对了首尾颜色。登记时服务意图为停止，13 份客户与恢复状态核对一致。 [登记与操作入口](evidence/serve-video-software-codecs-20261211/issued.json) · [实测输入与复核](evidence/serve-video-software-codecs-20261211/README.md) · [随包业务](evidence/serve-video-software-codecs-20261211/managed.json)

研发已切换为[风险分级与有限交付队列](DELIVERY_QUEUE_2026-12-12.md)。常规协议按影响选测，关键运行时按组合实测，完整主机 CI 与双包登记集中在综合发行。

## 阶段记录（时间倒序）

A10 已完成 HEVC Main 与 AV1 的 Responses 业务验收。主程序及独立回退程序的标准和轻量配置都从上传的 HEVC 视频答出先红后蓝，并通过 SSE 从 AV1 视频答出先蓝后红。四组输入计数均等于实际生成用量。两份封装服务各自重复了这两条业务，每次删掉上传文件后再提交截断视频，均得到请求级 400。原生 TLS 共 28 次公开 HTTP 请求，两份封装服务另有 12 次。 [逐请求记录](evidence/serve-video-software-codecs-20261211/device.json) · [受管服务](evidence/serve-video-software-codecs-20261211/managed.json) · [两份发行包](evidence/serve-video-software-codecs-20261211/packages.json)

A10 已在 Thor 完成四组原生 Responses 短验。主程序和回退程序的标准、轻量配置已用两版官方 Node SDK 读出 HEVC 首红末蓝、AV1 首蓝末红。四次预计数均与生成用量 975 个输入 token 一致。保存的 28 次公开 HTTPS 请求覆盖上传、计数、JSON、SSE、删除和截断视频。两份原始视频现可独立软件解码，24 帧的最大通道误差均为 5/255。 下一步验证封装服务的正式启动入口。 [输入和逐请求复核](evidence/serve-video-software-codecs-20261211/README.md)

Thor 已登记支持 ChatKit 可见条目反馈的主包和独立回退包 rev760。两份受管服务在验收时都读到了原登记 758，可见消息的投票各提交一次。重复请求和被拒绝的混合批次均保留了原记录的字节。登记时服务保持停止，已核对 13 份受保护状态。 官方 ChatKit 逐项复核了 6 次实机会话的 102 个流事件、6 页历史和 12 份反馈回执。 [登记与操作入口](evidence/serve-chatkit-feedback-visibility-20261211/issued.json) · [原生工具回填](evidence/serve-chatkit-feedback-visibility-20261211/device.json) · [受管业务](evidence/serve-chatkit-feedback-visibility-20261211/managed.json) · [官方协议复核](evidence/serve-chatkit-feedback-visibility-20261211/browser-reference.json)

A10 的 HEVC Main 与 AV1 输入已通过四种编码／容器组合的 CPU 实测。固定原始颜色、显示时间、离线回放、解码预算及单插件缺失有独立对照。设备发行与模型业务短验仍待完成。[软件解码验收](evidence/serve-video-software-codecs-20261211/cpu.json)

Thor 已登记 Responses WebSocket 主包及独立回退包 rev758。两份受管服务在验收时通过原工具 ID 读回版本 756。登记期间服务意图为停止，13 份受保护状态通过核对。长稳和故障冷启动均已准备对应本版的操作入口。[实际登记与操作入口](evidence/serve-responses-websocket-20261211/issued.json) · [受管服务](evidence/serve-responses-websocket-20261211/managed-pair.json) · [官方 SDK](evidence/serve-responses-websocket-20261211/sdk-matrix.json)

Thor 已登记 rev756。主包和回退包各自携带通过原配额迁移验收的管理代码。两份随包程序分别在独立停止态服务上完成旧版本到新版本的显式升级；其中一次先用旧管理程序复现拒绝，再沿用同一申请完成切换。每包更新两个管理文件，内层引擎、13 份客户端文件和 223 项模型资产身份均已核对。真实 Chat 录音工具验收沿用对应的原引擎记录。设备登记和本轮管理验收启动模型均为 0 次。 [随包升级与回退](evidence/serve-quota-profile-migration-20261211/installed-managers.json) · [设备与预检](evidence/serve-quota-profile-migration-20261211/issued.json)

Thor 的 rev754 主包和独立回退包均已登记。两个受管服务各通过真实工具回填从项目录音答出“交易”，第二个客户端均答出 710003。六条 Chat 覆盖 JSON 与 SSE，两种随包读取器均保留了转写计数和思考预算。登记时服务意图为停止，复核了 13 份受保护状态。[登记与回退](evidence/serve-chat-usage-contract-20261211/issued.json) · [双包业务回执](evidence/serve-chat-usage-contract-20261211/managed.json) · [六版 SDK 回放](evidence/serve-chat-usage-contract-20261211/official-usage.json)

Thor 已登记 rev752。主包和独立回退包都能转写 MCP 工具返回的真实录音，并保留历史关联。实际终止测试服务的 MCP 子进程后，SDK 收到 503，同一模型随后继续服务。两份包各通过一次真实客户端工具回填，从录音答出“交易”。六版 SDK 实发 8 次请求，WAV 和 MP3 均复原原句。损坏录音返回 response.failed 并可回读，同进程随后答出 42。此组累计启动 3 次，原估计为 2 次。六版 SDK 分别回放了 4 条设备原始流。59 种标准事件中已有 45 种保留原始 SSE。登记时服务意图为停止，模型启动 0 次，复核了 13 份客户与恢复状态。[登记与操作入口](evidence/serve-mcp-audio-results-20261211/issued.json) · [受管业务回包](evidence/serve-mcp-audio-results-20261211/managed.json) · [工具故障回包](evidence/serve-mcp-audio-results-20261211/catalog-worker.json) · [六版 SDK 音频流及失败终态](evidence/serve-mcp-audio-results-20261211/streaming.json) · [逐事件兼容矩阵](evidence/serve-mcp-audio-results-20261211/stream-events.csv)

Thor 已登记 rev750。主包和独立回退包均原生返回当前客户的 RPM、TPM 限额与余量。两份程序各自完成真实项目工具回填，核对当时的发行号 746。每份程序都在流结束时退回 88 token；一名客户触发 429 后，另一名客户仍能使用自己的额度。登记时服务意图为停止，模型启动 0 次，复核了 13 份客户与恢复状态。 设备原先拒绝了这次策略版本扩展。已用原申请和独立管理入口提交，旧包到新包的自动跨版仍被拒绝。 [发行与操作入口](evidence/serve-client-rate-headers-20261211/issued.json) [实际工具回包](evidence/serve-client-rate-headers-20261211/managed.json) [回退源码还原记录](evidence/serve-client-rate-headers-20261211/native-fallback-restore.json)

R05、R06 与 Q03 已复核配额扩展的显式升级和自动回退边界。受管主包和独立回退包分别验证了旧策略保留及同等级回退，设备上的 STOPPED 发布事务另行登记。[迁移与回退记录](evidence/serve-quota-profile-migration-20261211/migration.json)

A01、A12 已补齐 Chat 转写用量和思考预算的声明与客户端校验。JSON、SSE 和已存储 Chat 共用相同字段约束，两个客户端还会拒绝分项与总数矛盾的回包。已用原始录音回包、历史思考预算流和 17 个反例验证。[实机回包及反例](evidence/serve-chat-usage-contract-20261211/verification.json)

A07、A10、A11、A12 与 Q01 已完成受管服务的项目录音工具短验。主包和回退包的客户端都执行了真实文件读取，回填调用 ID 并从录音答出“交易”。两次第二客户查询均成功，两个服务均正常停止。[两份受管包的业务回包](evidence/serve-mcp-audio-results-20261211/managed.json)

A07、A11、A12、R01 和 Q01 已完成显式选择 MCP 工具时的故障分类实测。两份原生候选均在工作进程失效后对外返回 503，随后同一模型进程继续处理音频与 Chat。主程序还验明远端故障 502、未知工具 400 和跨 HTTP 连接复用同一健康工作进程。[实机回包](evidence/serve-mcp-audio-results-20261211/catalog-worker.json)

A07、A10、A11、A12 与 Q01 已获得 MCP 返回真实语音的候选程序证据。两种音频格式均还原项目录音原句，已保存的转写可供续聊和输入计数复用。[原始失败与验收记录](evidence/serve-mcp-audio-results-20261211/acceptance.json)

Thor 已登记 rev748。主包和独立回退包都支持 ChatKit 浏览器历史大页。两份包都通过受管服务发起 read_release，回填后准确回答当时的登记号 746。浏览器用 101 条页长读回原来的三条记录，管理 SDK 得到相同 ID，跨客户查询返回 404。登记保持停止意图，复核了 13 份客户与恢复状态，模型启动 0 次。从公开主线祖先还原的独立回退源码，其 1,124 个输入与已验收二进制记录逐项一致。 [发行与操作入口](evidence/serve-chatkit-history-pages-20261211/issued.json) [实际工具回包](evidence/serve-chatkit-history-pages-20261211/managed.json) [回退源码还原记录](evidence/serve-chatkit-history-pages-20261211/fallback-source.json)

A01、A12 的客户端分钟配额已通过两份真实发行包的托管业务短验。两个独立进程各执行一次项目资料工具，验明流式预算预留、结算退回和 429 后的客户隔离。 [托管回包](evidence/serve-client-rate-headers-20261211/managed.json) · [随包原生网关的可复现源码](evidence/serve-client-rate-headers-20261211/native-helpers.json)

A01、A12 的客户端配额响应头已完成 CPU 验证。六版 SDK 可从 200、429 读取当前身份的 RPM 与 TPM 余量。原生网关保留这组响应头，跨窗口在途预留、策略热更新、同机不同客户和在线／批处理配额分别有针对性用例。主程序和独立回退程序已各用真实 TLS 验证流式预留、固定响应结算和另一客户在 429 后继续服务。 [设备回包](evidence/serve-client-rate-headers-20261211/native-tls.json) [验证记录](evidence/serve-client-rate-headers-20261211/cpu.json)

双包的 ChatKit 真实历史短验已通过。主程序和独立回退程序各通过原生 TLS 建立一个线程，从项目发行记录返回 746，再通过浏览器 101 条大页、最大安全整数页长和管理 SDK 读回原来的消息 ID。两次模型启动共 24 个业务请求、2 次能力查询；76 次 NVML 查询覆盖整个租约。结束时两个测试进程退出，GPU 空闲。 [设备回包](evidence/serve-chatkit-history-pages-20261211/device.json)

A01、A08、A12 的 ChatKit 浏览器历史读取已通过原生 TCP 短验。103 条记录覆盖大页、全隐藏页、隐藏页末游标、逆序和末页。管理 SDK 使用的列表在过滤后按可见 ID 续页。相应源码和公开声明已验证。 [官方与原生记录](evidence/serve-chatkit-history-pages-20261211/receipt.json)

Thor 已登记 rev746。主服务包与独立回退包各用随包读取器取回两份真实的持久结果。已完成的工具响应在最后一帧之后返回空流，随后一次 GET 读回相同调用和用量。另一项正在运行的作业由实际取消接口终止，一次 GET 读回原取消资源。两个服务共 14 条 HTTP 请求，设备登记期间模型启动 0 次。 [实机请求](evidence/serve-responses-stored-terminal-20261211/packaged-lookup.json) · [发行与长稳入口](evidence/serve-responses-stored-terminal-20261211/issued.json)

Responses 的 Python 同步、异步与 Node 读取器可以在取消或空续读后，按原 ID 查询一次持久终态。六个官方 SDK 的 18 种调用组合通过原生 CPU 读取接口完成 126 次 GET，均保留完整结果、用量及最后收到的序号。跨客户查询均返回原 SDK 的 404。rev744 已发行的客户端可手动查询，源码新增了可选回调。 [兼容矩阵与请求回执](evidence/serve-responses-stored-terminal-20261211/stored-lookup.json)

rev744 的主包与独立回退包已分别完成真实工具回填。两个后台响应都在序号 2 后断流，从序号 3 取回原调用，然后实际读取设备发行号，使用原调用 ID 和响应 ID 提交结果。两个最终回答都是 744，独立 GET 取回相同的输出和用量。共 2 次模型启动、10 条 HTTP 请求、324 次严格 NVML 采样。此前两次主包中断仍保留。 [原始请求及验收回执](evidence/serve-responses-stored-terminal-20261211/followthrough.json)

rev744 登记后的两轮实机工具回填均在首条 HTTP 请求前遇到严格租约的 NVML 进程采样超时。每轮启动一个主包模型，测试进程、端口和锁均已清理。随后两份程序在独立严格租约中完成了真实回填。 [两次租约及客户端回包](evidence/serve-responses-stream-recovery-20261210/followthrough-attempts.json)

Thor 已登记 rev744。主包和独立回退包随附的 Responses 客户端均从实际 HTTP 断流中续读了原工具调用。每包一次后台创建、一次按原 ID 续读、一次持久结果核对，共六条请求。设备登记期间模型启动 0 次，13 份客户与恢复状态复核通过。长稳入口的磁盘复检已通过。 [随包实测](evidence/serve-responses-stream-recovery-20261210/packaged.json) · [发行与长稳交接](evidence/serve-responses-stream-recovery-20261210/issued.json)

A07、A08、A12 与 Q01 新增后台工具响应的断连续读证据。主程序和独立回退程序各只创建一个作业，原连接中断后都从第 3 号事件继续，终态与持久对象中的工具 ID、参数和用量一致。源码与独立包也通过六版 SDK 的历史回包对照。首次回退启动遇到验收监控超时，清理后只补验回退程序。 [实机业务](evidence/serve-responses-stream-recovery-20261210/native.json) · [客户端用法](SDK_METHOD_COMPATIBILITY.md#按原响应-id-恢复中断的流)

Thor 已登记 rev742 的 ChatKit 中断修复及其独立回退程序。两个受管服务各调用一次 read_release，在只规定整数字段的 Agent JSON Schema 下，均答出工具读取的设备发行号 738。四组默认容量的自由文本仅一组符合单整数要求，受管回退程序原自由文本检查也失败，原始结果已保留。两个程序各自通过运行中超时、主动停止与跨客户隔离实测。设备登记期间模型启动数为零。 [设备发行回执](evidence/serve-chatkit-browser-deadline-20261209/issued.json) · [真实请求](evidence/serve-chatkit-browser-deadline-20261209/managed.json)

Thor 已登记 rev740。主程序的两个容量档和独立回退程序的主容量档均通过真实 ChatKit 工具回填。主包和回退包也各从随包服务入口执行一次 read_release，五次回答均为查询时的设备登记号 736。两个随包服务均隔离了其他客户的历史，并在同一代模型内完成回填。登记时设备保持停止意图。 [设备发行回执](evidence/serve-chatkit-content-terminal-20261209/issued.json) · [真实请求](evidence/serve-chatkit-content-terminal-20261209/managed.json)

两份 ChatKit 封包均通过随包服务的结构化工具查询。主包和独立回退包各调用一次 `read_release`，均回答 `{"revision":738}`，与工具实际读取的设备登记一致。Agent 的 JSON Schema 仅规定一个必填整数字段，答案由工具提供。浏览器与官方 SDK 均读回相同的客户历史，跨客户读取返回 404。 在单独的自由文本验收中，四个默认容量组合仅 1 个严格回答单个整数。受管回退包的自由文本还夹带字面量 `</q4t_reasoning>`，随后按原条件停止，未启动该次主包。原生 Responses 增量、浏览器终态与保存的历史均可复现这些输出。 两份封包均具备独立容量记录和回退来源，设备登记另行记录。 [结构化查询](evidence/serve-chatkit-browser-deadline-20261209/managed.json) · [四组自由文本](evidence/serve-chatkit-browser-deadline-20261209/qualified-tools.json) · [受管自由文本原始失败](evidence/serve-chatkit-browser-deadline-20261209/managed-plain-failure.json)

A07、A08、A12 和 Q01 已取得同一问题在两份独立程序上的真实记录。ChatKit 主程序和独立回退程序各在 Thor 上启动一次。浏览器请求在作业运行后超时，两份程序均于 5.004 秒收到终态。在另一条作业运行时向该进程发送 SIGTERM，两边也都收到完整终态。四次终态都禁止自动重试，四个持久作业均已取消。每个进程在超时后仍能服务原客户，独立 Chat 分别返回提示所引的设备登记号 736、738，另一客户读取作业均为 404。 [浏览器实机回执](evidence/serve-chatkit-browser-deadline-20261209/device.json)

Thor 已登记 rev738，主包和独立回退包均支持按请求读取网页检索图片。四次实际检索读出的发行号均为当时的 732。随包网关对可选网页来源缺失返回 503，随后两份程序都在同一模型进程回答 42。设备保留停止意图。 [设备发行回执](evidence/serve-web-search-image-results-20261209/issued.json) · [真实请求](evidence/serve-web-search-image-results-20261209/managed.json)

A07、A08、A12 和 Q01 的 ChatKit 工具回填在主程序两个容量档及独立回退主容量档均读到实际发行号 736。真实会话中的工具调用、回填、最终回答和跨客户历史读取有完整 HTTP 记录。两份封包的四条容量记录已经核对，设备发布与运行中恢复各有独立验收。 [工具闭环与原始响应](evidence/serve-chatkit-content-terminal-20261209/qualified-tools.json)

Thor 已登记 rev736。主包和独立回退包的随包服务各执行一次 Python，读出实测时的设备发行号 732。20 个客户端请求验证了即时输出、按 ID 查询、SSE 重放和跨客户隔离。两个服务均正常停止。 [随包服务原始回包](evidence/serve-responses-interpreter-visibility-20261209/managed.json) · [设备发行与回退](evidence/serve-responses-interpreter-visibility-20261209/issued.json)

A07、A08、A12 已实测 ChatKit 文本结束事件。主程序和独立回退程序各通过原生 TLS 检索了设备的项目记录，均答出实际发行号 734。两条浏览器 SSE 各含 42 个助手消息事件，逐项匹配官方转换器。两版 Node SDK 都从历史消息读回同一条引用，跨客户读取返回 404。 [原始 HTTP 与逐事件对照](evidence/serve-chatkit-content-terminal-20261209/business.json)

Thor 已登记 rev734 的 Responses 终态读取器。主包和独立回退包各完成一次项目记录工具调用，Python 取得调用参数，Node 从工具回填读回实测时的发行号 728，随后按响应 ID 读回相同输出。 [跨语言实机记录](evidence/serve-responses-terminal-readers-20261209/business.json) · [发行与回退](evidence/serve-responses-terminal-readers-20261209/issued.json)

A07、A08、A11、A12 的网页图片结果已验至封包入口。主包与独立回退包的两档容量分别通过 44 项篡改或缺证反例。默认配置和带来源策略的实测各自保留，封包声明取自默认命令。 [默认入口与服务回包](evidence/serve-web-search-image-results-20261209/managed.json) · [两份封包的来源与校验](evidence/serve-web-search-image-results-20261209/packages.json)

A07、A08、A11、A12 的网页图片选择已通过主程序和独立回退程序的两档容量实测。四次生成均答出实际发行号 732。原始图片、会话和权限归属已在 28 个 HTTPS 请求内复核。发行登记单独跟进。 [原始 HTTPS 回包与六版 SDK](evidence/serve-web-search-image-results-20261209/business.json) · [两档容量记录](evidence/serve-web-search-image-results-20261209/additional-capacities.json)

A07、A08、A11、A12 已补齐 `web_search_call.results` 的选择与历史回读。源页列表与图片结果可以独立请求。已保存旧版缺失结果的失败记录、20 项 CPU 用例和六版 SDK 的回包。原生模型业务与设备登记继续跟进。 [旧版复现、原始回包与 SDK 实测](evidence/serve-web-search-image-results-20261209/source.json)

合并可选 MCP 目录故障和代码解释器的原始事件后，六版 SDK 的 354 个对照项中，59 种事件有 44 种保留直接 SSE、49 种有实测记录。10 种仍缺实测回包。 [累计事件矩阵](evidence/serve-responses-interpreter-visibility-20261209/events/combined.csv) · [来源与缺项](evidence/serve-responses-interpreter-visibility-20261209/events/combined.json)

Thor 已登记 rev732。主包与独立回退包各遇到一次可选 MCP 工具目录读取失败。两个 Responses 请求都结束并保留失败详情，随后同一模型进程均通过 Chat 回答 42。六版 SDK 已读到 49/59 种标准事件。 [实机回包和 SDK 对照](evidence/serve-optional-mcp-isolation-20261209/business.json) · [发行记录](evidence/serve-optional-mcp-isolation-20261209/issued.json)

A07、A12 已为代码解释器补齐五种事件的原始服务回包。两个既有实机调用覆盖默认与显式读取日志，六版官方 SDK 的回放共 216 帧。 [逐事件兼容矩阵](evidence/serve-responses-interpreter-visibility-20261209/events/matrix.csv)

A01、A07、A11、A12 的两份发行包已绑定四组原始 HTTP 记录及各自的前版容量配置，并分别通过 40 项拒绝用例。随包服务入口与默认包登记的进展另记。 [两包凭据](evidence/serve-responses-interpreter-visibility-20261209/packages.json)

A01、A07、A11、A12 的解释器输出选择已在两份程序的原生 TLS 入口验证。四种创建组合均执行真实 Python 并答出发行号 730，已保存首轮 26 份 HTTP 请求与回包。另两组容量通过 20 个客户端请求，四个程序与容量组合现有 40 份捕获可离线复核。 [追加容量与内存准入](evidence/serve-responses-interpreter-visibility-20261209/additional-capacities.json) 设备默认版本登记待交接。 [实机响应与回读](evidence/serve-responses-interpreter-visibility-20261209/business.json) · [两份程序与回退源码](evidence/serve-responses-interpreter-visibility-20261209/native.json)

A01、A07、A11、A12 已修复代码解释器即时输出的 `include` 处理。四次真实 Python 子进程覆盖打印与异常，分别检查当前请求和后来读取者的日志选择。原生模型 HTTP 短验与发行登记仍待完成。 [复现与定向验证](evidence/serve-responses-interpreter-visibility-20261209/source.json)

Thor 已登记 rev730。主包和独立回退包均用随包客户端读取了预算耗尽时的 JSON 和 SSE，四个截断响应均未执行工具。两次正常工具调用均查到发行记录 722，模型随后按记录作答。登记启动模型 0 次，13 份客户与恢复状态通过复核。 [实际发行与回退](evidence/serve-chat-tool-budget-20261209/issued.json)

A07、A12、Q01 的 Responses 工具闭环已在两份原生服务上通过。Python 与 Node 各自读取实际流终态，工具回填关联原调用 ID，后续查询返回相同输出。两包的请求和结果已纳入 CPU 回归。 [实机请求与结果](evidence/serve-responses-terminal-readers-20261209/business.json)

A07、A12 已验证 Responses 读取器对成功、失败、截断和写入结果未知的处理。源码、主包、回退包和独立客户端通过六版 SDK 合计 320 次 HTTP 回放。客户端可独立交付，设备默认服务登记待交接。 [终态与发行验证](evidence/serve-responses-terminal-readers-20261209/distribution.json)

Thor 已登记 rev728 的随包 Chat 客户端。主包和独立回退包各通过默认流完成真实工具调用并答出资料中的发行号。两包均核对了四个请求的用量结算。登记时模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-chat-optional-usage-20261209/issued.json)

历史 Responses 读取器已补齐两种情况。Python 2.8.1 可以严格解析命名空间工具，2.8.1 和 2.33.0 可以读取省略函数名的参数结束事件。四版 SDK 已通过 16 次 HTTP 回放。发行包登记仍待完成。 [A07 与 A12 验证](evidence/serve-historical-event-types-20261209/receipt.json)

A07、A12 已复核真实本地工具命令分片与 MCP 调用失败，补齐旧版 SDK 误分型和历史字段兼容。标准事件的业务记录累计覆盖 48/59 种。[增量回执](evidence/serve-response-tool-event-readers-20261209/receipt.json)

A07、A12 已逐项核对 59 类 Responses 流事件。六版 SDK 消费 12 条 Thor 历史回包，覆盖其中 44 类；两版旧 Python 的压缩进度类型已在项目读取器修复，主包与独立回退包各通过四版 SDK 消费。余下 15 类事件的业务回包、读取器设备登记及其他服务计划继续保留。[逐事件兼容矩阵](evidence/serve-responses-event-coverage-20261209/matrix.csv)

Thor 已登记 rev726 的 ChatKit 动态组件与通知标题修复。主包和独立回退包均保留了管理记录原文，浏览器端按官方模板输出，真实 Chat 均回答 42。登记时模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-chatkit-widget-serialization-20261209/issued.json)

主包和独立回退包各从标准 Chat 流读到 42 和一次真实工具调用。客户端执行项目资料查询后，两包均从工具回填答出发行号 722。每包四个请求都按实际 token 结算，显式请求用量的响应与账本逐 token 相符，另一客户用量为零。 [双包实测](evidence/serve-chat-optional-usage-20261209/business.json)

Thor 已登记 rev724 的监护器停止修复。主包和独立回退包均通过真实 Chat 和首次停止确认；登记保持 STOPPED，模型启动 0 次，13 份客户与恢复状态核对一致。 [实际发行与回退](evidence/serve-guardian-stop-cleanup-20261209/issued.json)

Thor 已登记 rev722 。主包与独立回退包的 ChatKit 默认入口均查到发行号 510，回填实际提交的表单值，并通过跨客户隔离检查。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行记录](evidence/serve-chatkit-workflow-browser-20261208/issued.json)

ChatKit 工作流与表单在主程序、独立回退程序的两档容量共执行 144 条业务请求，两份托管包通过各自的默认入口再执行 72 条。每组都用严格 JSON 对象返回工具实际读到的发行号 510，保留了用户提交的表单值和原始管理记录，独立 Chat 均答 42。 物理登记待发布。 [容量业务](evidence/serve-chatkit-workflow-browser-20261208/forms-native.json) · [默认服务](evidence/serve-chatkit-workflow-browser-20261208/forms-managed.json) · [主包和回退包](evidence/serve-chatkit-workflow-browser-20261208/forms-packages.json)

主程序已在主、轻两档通过结构化工作流实测。两档从同一个真实工具结果生成整数对象 {"publication_revision":510}，浏览器 SSE、管理页面、持久化 Responses 终态逐字节一致。两个表单分别读回 65255、49464。72 条客户请求、110 个浏览器对象、48 次管理 SDK 读回和 251 次 NVML 查询通过。 独立回退程序的两次首请求在严格 NVML 监控超时后中止，保留原记录。 [主程序两档与原始响应](evidence/serve-chatkit-workflow-browser-20261208/forms-primary-structured.json) · [回退监控现场](evidence/serve-chatkit-workflow-browser-20261208/forms-fallback-request-monitor.json)

主、轻配置已在 rev720 的严格租约下完成工作流和表单短验。轻配置有一次自然语言格式未遵循指令。接续验收使用严格对象字段核对工具事实、浏览器回放和持久化回答。 [实际回答与提示复核](evidence/serve-chatkit-workflow-browser-20261208/forms-text-output-observation.json) · [启动等待栈](evidence/serve-chatkit-workflow-browser-20261208/mtp-startup-waits.json)

ChatKit 工作流及结构化表单已在主程序、独立回退程序的轻配置上完成真实业务读回。主配置的两次严格监控均在模型就绪前超时，当前版本等待两档容量及默认服务入口验收。 [主程序观测](evidence/serve-chatkit-workflow-browser-20261208/forms-light-observation.json) · [独立回退轻配置](evidence/serve-chatkit-workflow-browser-20261208/forms-fallback-light.json) · [前两次尝试](evidence/serve-chatkit-workflow-browser-20261208/forms-initial-attempts.json)

结构化表单的可选字段已与官方浏览器序列化对齐。主程序与独立回退程序将分别用同一次模型启动验证工作流查询和表单问答，并核对两套管理视图。 [历史数据与定向核验](evidence/serve-chatkit-workflow-browser-20261208/structured-forms.json)

ChatKit 浏览器对未生成的工作流摘要和未命名任务的标题采用与官方序列化一致的表示。主程序已在标准和轻量容量完成项目发行查询、跨会话历史读取和用户隔离检查。独立回退封包和设备登记待完成。 [原生 TLS 短验](evidence/serve-chatkit-workflow-browser-20261208/business.json)

Thor 已登记 rev720 。主包与独立回退包的 ChatKit 默认入口均已验证工具回填、跨客户隔离及三次真实发行记录查询。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行记录](evidence/serve-chatkit-tool-output-20261208/issued.json)

Thor 已登记 rev718 的 ChatKit 线程图片域名配置。主包与独立回退包均已从默认入口验证域名更新、清空、跨客户隔离及真实发行号查询。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行记录](evidence/serve-chatkit-image-domains-20261208/issued.json)

ChatKit 工具回填已通过主程序和独立回退程序的真实查询。四组原生 TLS 短验共 86 次客户端请求，都从 rev716 读出缺失工单、布尔值和嵌套对象的版本号。两份封包经默认服务入口又用 42 次请求完成六次查询，均读出 rev716 的相应字段并正常停止。两份候选包等待设备登记。 [实机记录](evidence/serve-chatkit-tool-output-20261208/compatibility.json) · [默认入口与回退](evidence/serve-chatkit-tool-output-20261208/managed-qualification.json)

Thor 已登记 rev716 的 Realtime 凭据修复。主、回退服务均从默认入口签发凭据，模型应用更新后的会话预算并答出 `42`。登记时服务意图为 `STOPPED`，本次登记启动模型 0 次。 [实际发行记录](evidence/serve-realtime-credential-response-20261208/issued.json)

ChatKit 图片域名配置已在主程序和独立回退程序的两档容量上验证。四组原生 TLS 短验共完成 96 个客户端请求，两份受管包再从各自默认入口完成 48 个请求。每个线程在更新和清空策略后都能继续查到发行号 714，两个封包各自正常停止。设备登记待完成。 [四组容量与封包回执](evidence/serve-chatkit-image-domains-20261208/packages.json)

A01、A10、A12、Q01、Q02 已取得两套程序、四种容量组合和两个受管服务入口的 Realtime 凭据回执。两套包读取了配套的 OpenAPI，历史回退记录可逐字节重建。下一步登记可回退的设备发行。[容量与合同](evidence/serve-realtime-credential-response-20261208/profile-observations.json) · [受管业务](evidence/serve-realtime-credential-response-20261208/managed-qualification.json)

Thor 已登记 rev714。两份受管包各用包内 Node SDK 7.47 客户端接收真实 PCM 音频流，再由 Python 客户端只凭音频 ID 续聊。两次启动共完成四个 Chat 请求。登记保留了 STOPPED 意图、13 份客户与恢复状态，以及可人工回退的 rev712 主包。 [实机回执](evidence/serve-chat-sse-framing-20261208/issued.json)

Thor 已登记 rev712。主包和独立回退包均能读取旧版 Word、返回一致的 421 个输入 token，并通过包内 Python 与 Node 客户端从语音 ID 续聊。登记保留 STOPPED 意图和 13 份客户与恢复文件。原 rev710 主包保留供人工回退。 [实机发行与回退](evidence/serve-word-prompt-parity-20261208/issued.json)

A12 的 Chat 客户端现可处理 CR、LF、CRLF 和开头的 UTF-8 BOM。官方 Node SDK 6.34 和 7.47 均已用同一份真实音频完成回放，使用量、结束帧与原始响应摘要逐项核对。Q03 已验证主包和独立回退包随附的客户端。[验收记录](evidence/serve-chat-sse-framing-20261208/installed-http.json)

A01、A07、A12、Q01、Q02 已实测文件输入计数、原文提取、语音输出和引用音频 ID 的跨 SDK 连续调用。主、轻容量共四次启动，另从两份封装后的服务各启动一次。损坏文档返回 400 并完成清理。两包各校验十个已安装的客户端文件，主程序和回退程序拥有各自的容量记录。两包的实机登记见当日发行回执。 [两包业务](evidence/serve-word-prompt-parity-20261208/managed.json) · [容量与包](evidence/serve-word-prompt-parity-20261208/packages.json)

Thor 已登记 rev710。主包和独立回退包均随附 Chat 流式客户端。两份实际服务各处理一条混合工具请求和一条结果回填请求，官方 Python SDK 从对应安装目录还原工具调用，用户收到的回答包含两份项目文档的实际内容指纹。登记期间模型启动 0 次，服务意图为 STOPPED。 [实机发行与回退](evidence/serve-chat-reader-delivery-20261207/issued.json)

Thor 已登记 rev708，主包和独立回退包都支持隔离损坏的 ChatKit 历史。网关故障后，原三张浏览器凭据均能继续使用，原线程保留四个历史条目，前后续聊后共有八个条目，两次均答出原发行号 704。登记启动模型 0 次，服务意图为 STOPPED，13 份既有服务文件逐字节一致。原 rev706 主包与其发行记录可用于人工回退。 [实机发行](evidence/serve-chatkit-history-scope-20261207/issued.json)

A01、A12、Q02 的 Chat 读取器已从两份真实封包分别通过官方 Python SDK 验证。每包均保留其各自父版本的模型程序、223 项模型资产和两种容量配置。新增客户端尚待设备登记。[双包证据](evidence/serve-chat-reader-delivery-20261207/packages.json)

A01、A12 已核实 Chat 的终态 JSON、已存回答与 SSE 对工具调用的嵌套投影。签封包中的 219 个现有方法及其成功状态仍逐项匹配。严格 Python 客户端可用 SDK 字节流经过同一套项目工具终态校验。本项已完成源码与离线客户端短验，受管发行登记另记。[实机响应回放与发行声明校验](evidence/serve-chat-wire-contract-20261207/result.json)

一次受控网关故障触发监护器切换到另一份已验收封包。切换前签发的三张浏览器凭据继续生效，真实线程的四个原始条目保留，前后两次续聊后共有八个条目。两次回答均返回此前查询的发行号 704，独立流式对话答出 42。切换短验共两次模型启动、25 条请求。独立回退包另以一次启动、14 条请求完成验收。 [切换实测](evidence/serve-chatkit-history-scope-20261207/candidate-managed.json) · [独立回退](evidence/serve-chatkit-history-scope-20261207/retained-managed.json) · [运维检查](evidence/serve-chatkit-history-scope-20261207/operator-checks.json)

主包与独立回退包各在常规和轻容量配置下通过原生 TLS 业务短验。四次启动共 84 条业务请求。每种配置均可访问健康对话，窗口外的归档线程返回 404，可见范围内的损坏记录返回 503。两包均从历史线程续答原发行号 704，保留原四条消息并新增两条。四版 Python 和两版 Node SDK 分别读回 24 个真实管理响应。设备短验时登记为 rev706。 [业务短验](evidence/serve-chatkit-history-scope-20261207/business.json) · [独立回退](evidence/serve-chatkit-history-scope-20261207/fallback-business.json) · [客户端读取](evidence/serve-chatkit-history-scope-20261207/sdk-readback.json)
Thor 已登记 rev706。新主程序和独立自动回退程序都执行 ChatKit 的锁定、关闭和重新开放规则。实机网关故障后，回退程序继续拒绝四种输入，重新开放后从原线程答出当时的发行号 704。原 rev704 主包及其发行记录保留供人工回退。登记时服务为 STOPPED，启动模型 0 次，13 份客户与恢复文件逐字节一致。用户执行的 24 小时长稳与暂缓的 NVML 冷启动均已预检。 [发行与回退回执](evidence/serve-chatkit-thread-status-20261207/issued.json)

网关异常后，同一监护进程自动启动独立回退程序。原浏览器凭据仍能读取锁定线程及原来的两个条目；四类输入均返回 409。已登记的工作流重新开放线程后，模型在原线程答出先前查询的发行号 704，管理 SDK 读回四个有序条目。跨客户读取返回 404，独立流式 Chat 答 42。此次短验共两次模型启动、19 个请求，20 份受保护记录一致。另一项前驱回退短验覆盖读取锁定历史。设备默认仍为 rev704。 [实际切换](evidence/serve-chatkit-thread-status-20261207/candidate-managed.json) · [前驱回退](evidence/serve-chatkit-thread-status-20261207/retained-managed.json)

ChatKit 主程序和独立回退程序均已封装。两份程序各自的主、轻配置都验证了锁定与关闭状态的四条输入拒绝路径，重新开放后均从原对话答出发行号 704。两个原生版本累计启动四次，处理 128 条业务请求。两包内的 Evals 客户端也已用四版 Python、两版 Node SDK 回放已登记的评分记录。实机默认登记为 rev704，托管切换另行验收。 [独立回退业务](evidence/serve-chatkit-thread-status-20261207/fallback-business.json) · [主包](evidence/serve-chatkit-thread-status-20261207/primary-capacity.json) · [回退包](evidence/serve-chatkit-thread-status-20261207/fallback-capacity.json) · [随包客户端](evidence/serve-chatkit-thread-status-20261207/sealed-clients.json)

ChatKit 工作流可以锁定、关闭和重新开放线程。主、轻两档各验证八次输入拒绝，覆盖新增消息、重试、工具结果和结构化输入。只读历史保持原条目 ID。重新开放后，模型从原线程再次答出发行号 704。六项 CPU 检查与 64 条实机业务请求通过。设备登记仍为 rev704，独立回退程序的状态继承和新包登记待验。 [定向检查](evidence/serve-chatkit-thread-status-20261207/cpu.json) · [Thor 业务记录](evidence/serve-chatkit-thread-status-20261207/business.json)

Python 的 Evals 分页读取器现在遵守非空末页的 `has_more=false`。显式请求下一页会在本地结束。同步、异步客户端都能识别服务器重发的游标，包括从原游标恢复后再次遇到它。同一页发起两次独立重试仍能读取下一页。四版 SDK 各通过 7 项针对性测试；循环和终页错误使用既有设备回包构造，在离线传输上复现。 该修复以独立客户端交付。 [分页验证](evidence/serve-eval-python-cursors-20261207/checks.json)

Thor 已登记 rev704，服务意图为 `STOPPED`，登记启动模型 0 次。实际主包和独立自动回退包均拒绝为旧的无效标签定义创建运行，都携带六版 SDK 已复核的客户端文件。原先两包同用时版本准备超出 30 秒。修复后，真实监护器启动主程序，网关故障后又启动独立回退程序。两次启动共完成 17 个 SDK 请求，原客户读回三条完整评分，另一客户收到 404，独立对话答出 702。四版 Python 和两版 Node SDK 在离线回放中均读回完整评分，并保留 400 字段名和跨客户 404。原 rev702 主包及其发行凭据保留供人工回退。用户执行的 24 小时长稳和暂缓的设备级 NVML 冷启动均已核对入口。 [发行回执](evidence/serve-eval-label-selection-20261207/issued.json)

独立 Node Evals 读取器已补齐三个资源对象全部 31 个顶层必填字段，并检查评分、样本和用量计数。原版在缺失 17 个字段时仍会返回成功对象，包括缺少 Run 状态和缺少评分列表。官方 Node SDK 6.34.0 和 7.47.0 经修正版逐一拒绝缺字段反例，从 175 条设备成功回包中取得的 99 种不同正文均可逐字段读回。四版 Python 客户端原本已拒绝这 31 类缺失。 [针对性验证](evidence/serve-eval-node-required-20261207/checks.json)

R06、Q02 的主程序准备阶段发现不同版本共享历史时重复校验的问题。旧实物的准备请求超过 30 秒，修复后对同一登记重放得到相同结果。回退程序的监护切换已取得完整评分、客户隔离及独立 Chat 回执。主包重验将沿用已核验的回退实物。 [准备阶段](evidence/serve-eval-label-selection-20261207/preparation.json) · [回退实机](evidence/serve-eval-label-selection-20261207/eval-label-retained-managed.json)

A08、A12、Q01、Q02 已取得两个标签评分程序及各自两档容量的证据。原运行跨启动保留了首条输出，三个实际评分结果为 1、0、0。每个程序从自身登记的前代重建凭据，两条独立的回退历史和两套封包的客户端均已核验。实际监护切换与发行登记单独验收。 [容量短验](evidence/serve-eval-label-selection-20261207/capacities.json) · [封包核对](evidence/serve-eval-label-selection-20261207/sealed-clients.json)

A08、Q01 的标签评分准入已完成候选实机短验。新定义和历史定义的新运行都要求通过标签属于候选集合。跨客户请求保留 404，有效的历史定义继续执行项目范围记录上的正、负评分。Q02 仍需核对发行组合及回退。 [验收回执](evidence/serve-eval-label-selection-20261207/business.json)

A08、A12、Q01、Q02 已验证 Evals 的元数据、分页合同与跨版本续读。四版 Python、两版 Node 在 rev702 原生 TLS 上各执行 12 个方法，在主程序切至已登记的独立回退程序后沿用原进程和游标。31 个方法与 SDK 组合取得此次回退后的 HTTP 记录，兼容矩阵累计为 65 个。四份客户端文件按摘要独立交付。其他应用、资源恢复和真实后端的范围仍见各子目标。 [业务回执](evidence/serve-eval-client-contract-20261207/business.json) · [逐方法记录](evidence/serve-eval-client-contract-20261207/matrix.csv)

Thor 已登记 rev702，服务意图为 `STOPPED`，登记期间模型启动 0 次。主程序和独立自动回退程序均拒绝对 rev700 遗留的倒序评分区间启动新 Run，原有定义和已完成的评分仍可读取。rev700 的签名包保留供人工回退。24 小时长稳和设备级 NVML 冷启动均已核对操作入口。 [发行回执](evidence/serve-eval-score-range-20261207/issued.json)

A12、Q01、Q02 的 Evals 客户端校验已覆盖详情和分页。已在六版 SDK 复核成功记录和可空字段，原设备包的签名与客户端清单已独立核对。 [客户端回执](evidence/serve-eval-score-range-20261207/strict-clients.json)

A08、R06、Q01 和 Q02 的发行组合已完成实机短验。两个程序均拦截对旧错误定义的新 Run，保留原有成功记录。 [最终组合回执](evidence/serve-eval-score-range-20261207/eval-run-frozen-range-managed.json)

Q02 已核对新主包和独立回退包的主、轻容量。设备发行前还须验证这两个包之间的监护切换。 [新主包容量](evidence/serve-eval-score-range-20261207/eval-run-frozen-range-capacity.json)

A08、R06、Q01、Q02 已在实际 rev700 和两套独立修复程序之间验证旧定义、跨客户隔离以及双向接续。四个容量入口都拒绝对错误定义创建 Run，15 个监听端口均已释放。 [升级验收](evidence/serve-eval-score-range-20261207/upgrade.json)

R06、Q01 已验证监护进程将封包后的评分候选切换到实际 rev700，两个 Run 的五条原始评分、客户隔离和一次新查询均通过。旧版的新定义校验仍有差异，后续配对需覆盖新提交。 [原生监护业务回执](evidence/serve-eval-score-range-20261207/managed.json)

A08、Q01、Q02 已在同一 GPU 租约验证 Evals 评分的主轻档接续和实际 rev700 的读写边界。主档与轻档各返回了准确的区间错误，保留两份旧容量凭据。已封包的候选尚待监护切换验收。 [业务记录](evidence/serve-eval-score-range-20261207/handoff.json) · [封包记录](evidence/serve-eval-score-range-20261207/capacity.json)

Evals 的模型评分在省略 `range` 时采用闭区间 [0, 1]，自定义范围和通过阈值按原始十进制比较。旧进程留下的待结算越界分数会标记评分失败，恢复时复用原模型结果。主机复现的三项缺陷均已通过回归，另三项相关用例通过。Thor 上用官方 Node SDK 核对发布记录 700 与 698，两种评分分别得到 1、0 和 2.5、−1.5。隔离候选启动一次，13 次 SDK 请求，登记版本为 rev700。 [评分验收](evidence/serve-eval-score-range-20261207/business.json)

Thor 已登记 rev700，服务意图为 `STOPPED`，登记期间模型启动 0 次。Chat 和预检会指出非 PDF 文件所在的具体字段。自动回退包为原来登记的 rev698，它保留相同的 PDF、录音和客户边界，文件错误的参数仍为空。24 小时长稳与设备级 NVML 冷启动均已完成入口检查。 [发行回执](evidence/serve-chat-media-source-errors-20261207/issued.json)

已在封装后的新主包和实际 rev698 回退包上验证自动切换。新包的 Chat 与预检都能指出非 PDF 的输入字段。隔离网关退出后，rev698 读回同一客户的 PDF 和录音，再次答出版本 698 和下午 3 点，另一客户收到 404。rev698 的文件格式错误仍返回空参数。两次模型启动和 11 条 SDK 请求结束后，端口和模型进程均已释放。 [发行候选回退](evidence/serve-chat-media-source-errors-20261207/managed-candidate.json)

Q02 已为两档修复程序核对能力、启动资源记录、实际命令、客户结果和前代凭据，保留 rev698 的原始发行包。 [容量验收](evidence/serve-chat-media-source-errors-20261207/capacity.json)

A12、R06、Q01 已验证 rev698 自动回退后的 Chat 消息分页。四版 Python、两版 Node 通过各自 SDK 的游标读取同一历史 PDF 和录音，六次跨客户读取均为 404。按实际方法与版本更新 1,386 项矩阵。 [故障与续答](evidence/serve-chat-media-source-errors-20261207/media-recovery.json) · [矩阵](evidence/serve-chat-media-source-errors-20261207/matrix.csv)

A01、A12、Q01 已在两个容量配置验证 Chat 媒体错误位置及旧会话分页。四版 Python 与两版 Node 的默认客户端读回完整 PDF 和录音。Python 显式严格模型仍拒绝合法的 user/file/input_audio 组合。正常停机再打开旧记录与故障接管分别计证。 [CPU 校验](evidence/serve-chat-media-source-errors-20261207/cpu.json) · [设备结果](evidence/serve-chat-media-source-errors-20261207/business.json)

Thor 已登记 rev698，服务意图为 `STOPPED`。MediaWiki 全文搜索的自动回退包与主程序均通过实机验收。原先登记的 rev696 已单独保留。网关故障后，原客户可读回同一来源与派生回答，另一客户收到 404。搜索上游副本延迟时，普通 Chat 在同一模型继续可用。四版 Python 和两版 Node SDK 各自从 Thor 读回同一条带引用的 37 事件流。首轮登记因回执属于隔离验收实例而在写入意图前被拒绝。第二轮为实际服务绑定发行回执，沿用原业务结论及摘要。登记启动模型 0 次。24 小时长稳与设备级 NVML 冷启动均已完成入口检查。 [发行回执](evidence/serve-mediawiki-fulltext-20261205/issued.json)

隔离网关异常退出后，同一监护进程已从修复副本延迟处理的程序切到另一份具备全文搜索的程序。原客户按 ID 读回相同的来源、引用和派生回答，另一客户读两条回答均收到 404，独立流式对话答出 42。两次模型启动、11 个 SDK 请求、401 次设备采样均有记录。rev696 的实际部署与本次自动回退包身份分别保留。下一步在主线检查通过后登记发行。 [跨版本实机回执](evidence/serve-mediawiki-fulltext-20261205/managed-versions.json) · [容量证据](evidence/serve-mediawiki-fulltext-20261205/replica-lag-capacity.json)

实机客户端已验证搜索源延迟只影响相应搜索。轻配置收到 503 后，同一模型继续回答 42。索引恢复后，在线 Chat 与离线流式 Responses 都答出 `continuation`，引用可独立下载的发行说明。默认主配置的两名客户也在搜索返回 503 后正常对话。两档共 8 个 SDK 请求、84 次设备采样。保留的全文搜索程序通过同程序崩溃恢复，两个不同程序之间的切换待验。 [搜索故障与恢复回包](evidence/serve-mediawiki-fulltext-20261205/replica-lag-business.json) · [保留程序的恢复记录](evidence/serve-mediawiki-fulltext-20261205/retained-program-recovery.json)

MediaWiki 的真实副本延迟响应返回 HTTP 200，正文才标明 maxlag。此前服务把这类响应报为 502。候选已能在标题与全文两种模式下向客户端返回 503，原站内部错误文本不会进入回包。旧实现的定向复现失败，新实现与相邻路径共 6 项 CPU 检查通过。下一步在模型运行期间验证客户端回包、同进程对话以及原站恢复后的搜索。 [原站响应与原生回归](evidence/serve-mediawiki-fulltext-20261205/replica-lag.json)

网页全文搜索候选已用默认发行参数补验。主、轻配置各有两个客户端在搜索返回 503 后继续对话，4 次回答均为 42。两份容量记录可还原 rev696，42 项改写检查被拒绝。rev696 缺少新搜索能力，实际配对被恢复控制器拒绝。设备仍登记为 rev696，待提供具备同一能力的第二个已验程序。 [真实容量与回退拒绝记录](evidence/serve-mediawiki-fulltext-20261205/capacity.json)

按正文搜索 MediaWiki 的候选已通过两档 Thor 实机短验。同一查询在标题索引中返回 0 条，在全文索引中找到 3 页。候选按相关性取得发行说明，原文的 147,525 字节与独立下载一致。主、轻两档的 Chat、在线 Responses 和离线流式 Responses 均答出 `continuation` 并引用该页。两次流式回包各有 37 个事件，4 次跨客户回读均为 404，2 次越权搜索均为 403，独立 Chat 均答 42。两次启动共用一把 GPU 锁，155 次监控采样通过。短验时设备登记为 rev696。 [CPU 与公开站点对照](evidence/serve-mediawiki-fulltext-20261205/cpu.json) · [实机客户端回执](evidence/serve-mediawiki-fulltext-20261205/business.json)

Thor 已登记 rev696，服务意图为 `STOPPED`，回退包为实测的 rev694。主、轻两档均从上传的登记文件读回版本号，同一附件进入两个线程时分别返回各自的线程 ID。隔离网关发生故障后，原浏览器凭据在旧版读回了相同的两条消息，独立流式 Chat 返回 42。四版 Python 和两版 Node SDK 均从原始管理回包读出了相同附件、预览和消息，24 条回环请求包括各版的 404。客户端总矩阵已补录语音 503 与此次回退 404 的 7 条设备记录和 18 条错误回放。回退版沿用其原有浏览器附件格式。三次图文混合提问保留了两次模型拒答。登记过程没有启动模型，24 小时长稳和设备级 NVML 冷启动已更新到本版并完成入口预检。 [发行回执](evidence/serve-chatkit-attachment-projection-20261205/issued.json)

ChatKit 附件修复已通过实际回退。候选程序读取上传的登记文件并答出 rev694，删除文件后，隔离网关故障触发同一监护进程切换到 rev694。原浏览器凭据读回相同消息，管理 API 的附件和消息内容一致，跨客户读取和已删文件均返回 404，独立流式 Chat 答出 42。旧版浏览器回包使用它原有的附件格式。两份容量记录可逐字节还原上一版，34 个改写反例均被拒绝。复验记录了监护进程启动的 CUDA 探针身份。设备登记在此次短验期间为 rev694。 [容量与托管回退回执](evidence/serve-chatkit-attachment-projection-20261205/qualification.json)

ChatKit 浏览器已能从流式消息和历史中取回文档、图片所属的线程 ID。同一文档发送到第二个线程时返回新线程 ID。删除原文件后，再读第一个线程仍得到原消息、附件 ID 和图片预览。主、轻配置通过 36 条真实客户端请求，单独查询项目登记文件均答出 rev694，另一用户和另一客户端均收到 404。图文混合提问三次中一次答对，两次在原生 Responses 中被模型拒答，原文已保留。此次短验期间设备登记为 rev694。 [业务与协议回执](evidence/serve-chatkit-attachment-projection-20261205/business.json) · [模型原始回答](evidence/serve-chatkit-attachment-projection-20261205/model-answers.json)

A12、Q01 的 Agent 与 Speech 流式业务已通过真实客户端验证。固定版本的官方 OpenAPI 有 15 个提供 SSE 的推理与应用服务方法。六版 SDK 已验证其中 13 个方法的全部 78 个组合，包括 60 个具名事件接口、12 个通用事件流和 6 个具名 Speech 字节流。图像生成与编辑的 12 个流式组合等待真实后端。发行包将两条 Responses Beta 流表示为标准路径上的 beta 查询参数。浏览器 ChatKit 的验收独立记录。Agent 与语音短验一次模型启动、25 次 TLS 请求。Beta 补验一次启动、10 次请求，结构化字段复核一次启动、3 次请求。复用 rev632 的六条完整会话订阅。已有成功业务方法为 219/231，故障后的 HTTP 和流式组合分别为 29 和 12。 [实机回执](evidence/serve-session-speech-streams-20261205/session-speech.json) · [完整矩阵](evidence/serve-session-speech-streams-20261205/matrix.csv)

Thor 已登记 rev694，服务意图为 STOPPED，自动回退包为 rev692。新包带有与实际 ChatKit 回包一致的 OpenAPI。隔离网关异常退出后，同一监护进程切换到旧程序，原会话读取了相同线程、标题和消息，另一客户收到 404，独立流式 Chat 答出 42。四版 Python 和两版 Node SDK 已逐一回放真实的消息列表和越权拒绝响应。登记时模型启动零次。24 小时长稳入口和设备级 NVML 冷启动入口已完成静态预检，长稳实跑由用户安排，设备冷启动待验。 [发行回执](evidence/serve-chatkit-thread-metadata-20261205/issued.json)

A12、Q01 已在同一设备发行版完成六版官方 SDK 的 Assistants 流式工具闭环。原子创建线程和 Run、在已有线程启动 Run、回填工具结果续流各有六条真实记录。18 条流收到 210 个具名事件。矩阵中有实机流式证据的方法与 SDK 版本组合由 30 增至 48，已有成功回包的方法仍为 219/231。 恢复后已有 HTTP 与流式记录的组合分别为 29 和 12。 [业务回执](evidence/serve-assistant-streams-20261205/assistant-streams.json) · [兼容矩阵](evidence/serve-assistant-streams-20261205/matrix.csv)

Thor 已通过 ChatKit 线程标题与历史的原生 TLS 短验。主、轻配置各启动一次，28 次客户端请求覆盖直接改名、流式与同步工作流改名、按原 ID 取回消息和跨客户隔离。两档从真实发行记录各答出 rev692，改名前后的消息 ID 和内容一致。官方 ChatKit 1.6.5 与发布的 OpenAPI 均接受 12 个 JSON 回包和 39 个流式事件。末页省略游标，仅修改标题的同步操作返回空对象。设备登记仍为 rev692。 [设备回执](evidence/serve-chatkit-thread-metadata-20261205/business.json) · [原始回包](evidence/serve-chatkit-thread-metadata-20261205/wire.json.gz)

Thor 已登记 rev692，服务意图为 STOPPED，自动回退包为 rev690。隔离网关故障后，同一监护进程完成切换，旧版按原聊天 ID 取回逐字节一致的 180,524 字节 WAV，并仅凭原音频 ID 完成流式续聊。四版 Python 和两版 Node SDK 均已回放故障前后的真实回包。登记期间模型启动零次。新包的 24 小时长稳入口及设备级 NVML 冷启动入口均已完成静态预检，长稳实跑由用户安排，设备冷启动待验。 [发行回执](evidence/serve-chat-audio-history-parts-20261205/issued.json)

A12 的普通流式覆盖由 19 个方法与版本组合增至 30 个。复用 rev602 的双说话人转写和 rev604 的标准 Responses 代码解释器实机记录，逐条核对 SDK、请求 ID、操作及流终态。故障后的 HTTP 和流式覆盖分别为 29 和 12 个组合。 [逐请求回执](evidence/serve-issued-stream-matrix-20261205/issued-streams.json)

A12 已补齐已存 Chat 的按 ID 读取和流式续聊在六版客户端上的恢复后实测。候选包生成的同一段语音，在原生监护切换到 rev690 后经 6 次授权读取、6 次跨客户拒绝和 6 次流式复述核对。矩阵更新 2 个方法的 12 个版本格，已有成功业务覆盖仍为 219/231 个方法。 [验收摘要](evidence/serve-stored-audio-sdk-20261205/summary.json) · [兼容矩阵](evidence/serve-stored-audio-sdk-20261205/matrix.csv)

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

同一份 1,111-token 文本提示在第 1,104 个 token 处分块时，原版会给最后七行选择解码内核，改变返回的 token 概率。修复后，官方 Python SDK 从整段、冷写入和热恢复三条路径取得的 17 行候选概率及完整 choice 事件逐项一致，热请求实际恢复了 1,104 个 token。两个程序的普通 Chat 都答出 42。两槽位跨过四个分块边界再解码一步，状态和输出均与同算术路径的独立调用逐位相同。定向对照使用 3 次模型启动、8 条 SDK 请求。此前另有 1 次启动、1 条请求因沿用研究分支 1,114-token 预期而停止；已用两版模板在 CPU 上定位到拒答格式提示的 3-token 差异。修复待登记，默认采样下的时钟拒答另行保留。 [数值、缓存与实机请求](evidence/serve-text-prefill-handoff-20261205/business.json)

设备已登记 rev686，默认服务意图为 `STOPPED`，自动回退包为 rev684。工具历史中的六类错误已能在两档模型上返回具体字段。隔离网关故障后，旧版使用新版刚生成的调用 ID，从真实 Files 工具回填中流式返回 rev682 和 STOPPED。随后独立 Chat 答出 42。主、轻配置共 18 条实机请求，托管切换另有 4 条。六版客户端另行完成 54 条回放。登记时启动模型 0 次，长稳和整机冷故障的操作入口已预检。 [发行与操作交接](evidence/serve-tool-history-error-paths-20261204/delivery.json)

用于发行的语音程序已在主、轻两档分别实跑。两档实际启动参数各有 114 项，唯一差异为 MTP 开关。每档用官方 Python SDK 合成并转写 Ryan 快读和慢读，又用普通 Chat 答出 42。四段 WAV 均与先前主档的对应音频逐字节相同，时长为 2.24 和 5.28 秒。两次启动共 10 条请求，设备原登记保持 rev684。九音色逐字结果仍按原来的 12/13 记录。 [两档实机记录](evidence/serve-tts-sampling-20261205/capacities.json)

原生 TTS 的主声学码与残差码现在共享同一请求的采样序列。九个音色经官方 SDK 和原生 TLS 完成了 13 次合成、13 次转写及一次普通 Chat。Ryan 快读从 9.20 秒缩至 2.24 秒，慢读为 5.28 秒，两段都准确转写；Vivian 的快慢指令也通过。逐字匹配由 10/13 升至 12/13。Vivian 中性语音的“你好”被识别为“您好”，独立上游生成和同一无文本提示的 ASR 重现这一处差异。九个音色的逐字门槛仍有一项未过，人工听感待验。本次保留实际受测二进制与原发行，后续签入可回退包。 [业务、采样与独立转写](evidence/serve-tts-sampling-20261205/business.json)

主配置生成查询 Files 发行记录的工具调用后，隔离网关退出。原监护进程切到已登记的 rev684，官方 Node SDK 将刚获得的调用 ID 和本机文件的读取结果回填。旧版在 SSE 中返回 rev682 和 STOPPED，随后普通 Chat 答出 42。指标记录了两次模型启动与四条业务请求，测试结束时端口和进程均已回收。两档容量记录可还原上一版，工具历史修复待设备登记。 [工具回填、进程与租约回执](evidence/serve-tool-history-error-paths-20261204/managed.json)

对 Ryan 的两条原始请求，官方 CPU 实现独立生成了 2.24 秒和 5.28 秒的语音。原生原版首次在第二帧选择了不同的声学码。改用请求内共享的采样序列后，原生候选在同一种子下独立生成，快读的 448 个码、慢读的 1,056 个码均逐项与官方一致。独立 ASR 没有收到原文，两段都转写为“你好，会议下午三点开始。”。原始错句仍保留；候选待服务入口验收，人工听感待验。 [音频、声学码与独立转写](evidence/serve-builtin-speech-20261204/upstream-generation.json)

主、轻两档各用 10 条官方 SDK 请求验证了工具回填。Python SDK 保留了空的 function_call 和真实 tool_calls；两档均读到本机发行记录，流式返回 rev682、STOPPED，随后独立 Chat 回答 42。两个旧的公开测试仍把孤立函数结果定位到整条消息。已在本机复现，并将两处期望改为实际返回的 messages[0].role，两项及三项相邻合同均通过。容量校验拒绝了 50 个篡改样例。接下来验证已登记旧包接手未完成的工具回合。 [两档实测](evidence/serve-legacy-history-paths-20261204/profiles.json) [公开用例复核](evidence/serve-legacy-history-paths-20261204/host-contracts.json)

Chat 客户端回放带有 `function_call: null` 的工具历史时，出错参数现指向实际填写的 `tool_calls`。缺少旧式函数结果会指向发起调用的消息，错误的后续角色会指向对应的 role。8 个定向反例中旧版错指 7 个，修正后全部命中。17 项原生用例通过。四版官方 Python SDK 默认序列化均会携带空旧字段。官方 Node SDK 在同一 Thor 进程收到 7 个带准确字段路径的 400，随后读取了项目实际发行记录。经 Python 3.55.1 默认序列化的工具回填通过 SSE 返回 rev682 和 STOPPED，独立 Chat 回答 42。候选待随包登记。 [实机业务](evidence/serve-legacy-history-paths-20261204/business.json)

设备已登记 rev684，默认服务意图为 `STOPPED`，rev682 已作为独立回退版本验证。两档模型各经过 6 次真实语音和 Chat 请求，监护进程又完成 9 次官方 SDK 请求。ASR 和 TTS 在内存写入受限时各返回 503，原模型均继续提供 Chat，余量恢复后完成转写和合成。网关切换后，旧版也完成转写、合成及 Chat。登记期间模型启动 0 次。Python 2.8.1 的三类接口共有 21 条实机记录。另有四版 Python 和两版 Node 对原始响应的 36 次本机回放，12 次 503 均保留了具体错误码。24 小时长稳和整机冷故障的操作入口已预检。 [发行与操作交接](evidence/serve-managed-weight-charge-20261204/delivery.json)

rev682 主档通过官方 Python SDK 合成了 9 个内置音色。13 次合成、13 次原始 WAV 无提示转写和 1 次独立 Chat 均成功，Chat 答 42。10 段转写与原文一致，Ono Anna、Dylan 的问候由“你好”变为“您好”。Vivian 快读和慢读分别为 2.16 和 6.48 秒，Ryan 快读为 9.20 秒、慢读为 3.04 秒，快读的转写偏离原句。13 个真实请求的 311 行提示构造与固定上游逐行一致。使用相同 ASR 权重的官方 CPU 实现也将两段问候识别为“您好”；Ryan 快读再次得到偏离原句的长文本。生成质量和正常播放听感仍分别待验。 [业务记录](evidence/serve-builtin-speech-20261204/business.json) · [独立转写](evidence/serve-builtin-speech-20261204/reference-asr.json)

已逐字节复现 rev682 的 Ryan 快读、慢读两段原始 HTTP 音频。固定实际生成的声学码历史，官方 CPU 模型对 155 个主预测和 210 个分组预测给出的分数全部符合现有 FP32 误差界，365 次比较的最高分码也全部一致。快读实际在第 115 帧结束，慢读在第 38 帧结束，两处官方结束概率分别为 99.79% 和 99.99%。原快读的内容偏差仍保留。本次比较覆盖已观测的历史，上游独立生成和正常播放听感仍待复核。 [声学码与原始音频对照](evidence/serve-builtin-speech-20261204/acoustic.json)

四版 Python 和两版 Node 官方 SDK 均能把 6 种工具历史错误解码为 BadRequestError，保留完整字段路径。六版客户端都解析出函数调用，回填真实发行记录后读完结构化 SSE，并收到独立回答 42。54 次本机 HTTP 回放逐项比对了来自同一真实主配置模型的请求内容及响应字节。两档直接访问 Thor 的 18 次请求由 Node 7.47.0 发出。待按已核对的主、轻配置封包。 [客户端逐项回执](evidence/serve-tool-history-error-paths-20261204/sdk-replay.json)

语音权重候选已完成两档容量校验和封包。已有的 12 次 SDK 请求覆盖了 ASR、TTS 在受压时各自返回 503、同一进程继续 Chat 及之后恢复。轻量档补录用了 1 次启动、0 次生成，两档各核对 114 项实际启动参数。40 个篡改样例被拒绝，新记录可以还原上一版。监护模式又实测了 9 个官方 SDK 请求、2 次启动。ASR 与 TTS 分别受压时，原进程均答出 42。网关故障切换后，独立的 rev682 进程完成转写、合成和 Chat。私有内存域已回收，内核 OOM 为零。设备仍登记 rev682，候选待发行。 [配置、封包和原始证据](evidence/serve-managed-weight-charge-20261204/capacity.json)

轻量配置也通过了工具历史短验。官方 Node SDK 在主、轻两档分别收到 6 个带具体字段的 400；随后两次工具回合均读到本机真实的 rev682 发行记录，流式回答与工具内容一致，独立 Chat 均答 42。两档共 2 次模型启动、18 个 SDK 请求，各核对 114 项启动参数。新容量记录可逐字节还原上一版，38 个篡改样例均被拒绝。此项修复尚待发行。 [两档实机回执](evidence/serve-tool-history-error-paths-20261204/profiles.json)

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

Q02 已将 ChatKit 写入确认丢失的真实结果绑定到主、轻配置及各自使用的模型、网关和租约。两档的旧容量记录均可还原，时钟回答质量继续开放。设备发布另行核对。[容量验收](evidence/serve-chatkit-uncertain-retry-20261204/capacity-qualification.json)

A01/A07/A08/A12 已核对签发会话在原生编码器收到的时间和角色。两档配置对相同输入和种子给出了相同的错误答案。失败记录按模型回答质量保留，新增源回归覆盖最终模板和浏览器公开记录。时钟措辞试验未改善两个开启样例，组合程序的发行单独登记。[对照记录](evidence/serve-agent-clock-context-20261204/comparison.json)

同一组合程序在轻量配置上也完成了 ChatKit 写入恢复。客户端只提交一次操作，遇到未知结果后从原线程读回版本 3，普通 Chat 在同一进程答出 42。时间回答仍有缺口。启用时钟时，第一次回答拒绝提供时间，换成日常问法后又返回了关于拒绝格式的文字；关闭时钟的对照正确返回 `NO_CLOCK`。两条错误答案均已保留，六个签发和排队时钟输入的 CPU 用例通过。轻量配置的时间回答及根因仍待解决。 [两次轻量实测和定向 CPU 结果](evidence/serve-chatkit-uncertain-retry-20261204/light.json)

已经从应用分支用标准 CMake 目标构建同时包含 ChatKit 写入恢复和工作流时钟的程序。1,350 份来源文件与 Git 逐一相符，1,122 项原生协议输入与应用分支全部一致。实机上，原会话读出正确的 03:51 UTC，关闭时钟后新签发的会话返回 `NO_CLOCK`。随后原线程的写入确认丢失，浏览器禁止重试，客户查回唯一一次更新，同一进程继续答出 42。合计 1 次模型启动、11 个 HTTP 请求，官方类型解析了 36 个流事件。设备登记仍为 rev676，组合候选等待可回退发行。 [构建来源与组合实测](evidence/serve-chatkit-uncertain-retry-20261204/joined.json)

在 Thor 隔离实例中，ChatKit 操作已保存线程标题，测试文件系统随后向对象进程返回一次目录同步错误。浏览器收到进度和一次 `allow_retry=false` 终态。原客户按原线程 ID 读回标题和原消息，版本从 2 升至 3，写入计数为 1。同一模型继续答出 42。短验共 1 次模型启动、8 个 HTTP 请求，20 个设备文件摘要一致。首次限盘时操作正常完成，已保留为对照。候选尚待发行，另一个候选验证过的工作流 UTC 修复仍需并入实际发行程序。 [线程回读、模型与租约回执](evidence/serve-chatkit-uncertain-retry-20261204/business.json)

ChatKit 已开始流式响应后，写入或工具调用结果未知时，客户端现在收到 `allow_retry=false`。从已存 Responses 终态继续读取时，浏览器会提示先查看原线程。原版在三条错误路径的六种组合中都给出了可重试提示。固定版本的官方 ChatKit 类型解析了修复前后共 32 个原生事件，十个对照保持原行为，包括仍可重试的限流。两项旧版回归失败已保留，修复后九项定向 CPU 用例通过。设备发行待验。 [原生事件与官方解析结果](evidence/serve-chatkit-uncertain-retry-20261204/cpu.json)

自监护进程已在隔离实机验收中两次切换到不同的旧程序。设备登记的 rev676 回到 rev674，带登记保护的候选包回到 rev676。每次都只对本次测试拥有的原生网关发出一次致命信号。同一 Guardian 完成切换，原客户读回会话和回答，此前存储的工具结果仍为 672，跨客户读取返回 404，新 Chat 答出 42。两次租约共启动 4 个模型、完成 18 次 SDK 请求，端口及进程均已回收。另有两次驱动预备失败，均发生在模型启动前。下一步发行带登记保护的候选包。 [故障、程序与业务回执](evidence/serve-distinct-version-fallback-20261204/business.json)

长稳与冷启动交接使用的源码校验器已核对候选网关的全部 86 个构建输入。已登记的旧源码与候选差一份网关文件，应用主线与独立构建在两份输入上有差异，两者均触发了预期的拒绝。与实测程序相符的源码提交为 `8bc7f1076e8605786340565a2a6f605cea93c70b`。对候选包和实际旧包内的 OpenAPI 声明重新比对，范围内 231 个方法有 219 个响应声明匹配，用户暂缓的 12 个方法仍列在清单中。此次预检启动模型 0 次。 [构建输入及方法清单](evidence/serve-distinct-version-fallback-20261204/operator-source.json)

两档满盘写入的实测记录已绑定到候选包。20 个反例覆盖重复 POST、错误的会话 ID、网关或租约，两份前版容量记录均可逐字节还原。已核对 262 个封包文件，并通过包内发行命令使用的代码验证，候选程序可登记 rev676 为自动回退，旧程序的客户与容量合同匹配。设备发行仍待完成。 [两档配置](evidence/serve-ambiguous-write-retry-20261204/qualification.json) · [封包与真实旧版本](evidence/serve-distinct-version-fallback-20261204/guarded-package.json)

自动版本回退登记现在核对推理程序、原生网关及随包服务代码。在两个真实封包上复现了原问题。只改变 native-build.json 的键顺序就能获得不同清单摘要，旧登记允许把同一程序作为自己的回退。新登记拒绝这组包，接受已验收的 rev674 程序作为 rev676 的回退。45 项定向 CPU 检查通过，包含旧登记重放和写到一半的旧意图续办。真实进程切换另行验收。 [登记、旧包与定向回归](evidence/serve-distinct-version-fallback-20261204/registration.json)

设备已登记 rev676，运行意图为 STOPPED。主包包含对象存储首次写入修复，自动回退登记指向已验收的 rev674 主包和不同的推理程序。两档实测均可在对象目录满盘时继续生成文本，空间恢复后原进程重新提供会话与 Responses 的持久化。自监护主包恢复了旧版留下的 7 字节标记，另行测试的同版副本读回主包写入的数据和前版工具结果 672，跨客户读取返回 404。两次封包业务启动共 9 次 SDK 请求。正式登记启动模型 0 次，13 份客户与恢复状态通过校验。rev674 的主包与回退包均已核验，并已更新长稳与整机 NVML 冷故障的操作入口。 [设备登记与交接](evidence/serve-object-store-initialization-20261204/delivery.json)

原生 TLS 下，主档和轻量档都在独立 4 MiB 文件系统只剩一个空闲块时写出了事务日志。官方 Node SDK 收到 503 和原会话 ID，两档各只发出一次创建请求。同一模型在满盘期间答出 42，释放空间后均按原 ID 读回新旧两条会话。两次通过的租约共 10 个 SDK 请求、192 次严格监控采样。首次主档在存储工作进程的 60 秒重启窗口结束前读回，收到三次只读 503，已单独保留。这项实测使用候选程序，设备当时登记为 rev674。 [实机请求、回读与原失败](evidence/serve-ambiguous-write-retry-20261204/business.json)

创建会话时，存储已提交但回执超时，旧版默认 Node SDK 一次调用会发出三次 POST，生成三个可读会话。修复后的核心在明确返回 `object_commit_unknown` 等结果时发送 `X-Should-Retry: false`，原生网关透传该指示。四版 Python 和两版 Node SDK 经原生网关及可选 nginx 的 12 个用例均只写入一次，随后均按原 ID 读回同一条记录。17 项原生 HTTP 与网关检查、6 项 Node 会话回归通过。当前完成 CPU 验证，下一步用发行候选作实机业务短验。 [SDK 请求与读回](evidence/serve-ambiguous-write-retry-20261204/wire.json) · [回归与程序来源](evidence/serve-ambiguous-write-retry-20261204/cpu.json)

主、轻配置在对象目录写满时都能继续回答普通 Chat，释放空间后，官方 Node SDK 在原进程上创建并读回会话和 Responses。主包通过自监护入口启动后将旧版遗留的 7 字节格式标记恢复完整，写入新会话和回答。备用包读回这两条记录及前版工具结果 672，另一客户访问同一旧结果收到 404，独立 Chat 答出 42。两个封包共启动 2 次模型、执行 9 次 SDK 请求。20 个设备文件的摘要一致，可还原两份 rev674 配置。下一步登记这两个封包。 [配置与租约](evidence/serve-object-store-initialization-20261204/capacity-inputs.json) · [封包实测](evidence/serve-object-store-initialization-20261204/managed-recovery.json)

设备已登记 rev674，运行意图为 STOPPED。主档与轻量档均可整体裁剪历史代理调用，并向 Chat 和 Responses 客户端返回各自真实的错误字段。两个恢复包在已登记的客户端额度下共完成 34 次 SDK 请求、4 次模型启动，原客户的工具回填均取到发行号 672，独立 Chat 均答 42。登记期间启动模型 0 次。此前发行的 rev672 主包与回退包均已核验，已预检长稳和整机 NVML 冷故障的操作入口。 [设备登记与操作交接](evidence/serve-responses-budget-fields-20261204/delivery.json)

四版 Python 和两版 Node SDK 在实机主包上分别完成 3 次错误请求和 1 次正常 Chat 流式调用，首次共 18 个错误、6 次生成。第二次启动仅补录 12 个 Responses 原始查询串，共 36 次 SDK 调用、6 次生成。错误类别、字段名和请求 ID 均能从官方异常读取，六次回答均完整结束并返回 42。矩阵同时列出历史业务状态、实机流、接管后的续读及录制终态。测试时设备登记为 rev670，已核验同一主包随后随 rev672 发行。 [两次实机回执](evidence/serve-inference-sdk-matrix-20261204/business.json) · [兼容矩阵](evidence/serve-inference-sdk-matrix-20261204/matrix.csv)

设备已登记 rev672。两次真实故障接管都保留原客户的 Responses 历史及待回填的工具调用，原记录中保留发行号 668，新执行的工具读取当时的发行号 670，独立 Chat 答 42。共 4 次模型启动、26 次 SDK 请求，未重新执行历史托管工具。安装保持 STOPPED，rev670 的主包和回退包均已核对。长稳与整机 NVML 冷故障均只完成操作入口预检。 [设备登记与操作交接](evidence/serve-hosted-tool-history-20261203/delivery.json)

PR #298 已合入主线。Thor 的 659 个原生输入对照全部符合预期，其中 3 个输入仅由 HTTP 规范接纳。在两个独立的封包上，模型进程重建与网关切换均保留原客户的 Responses 历史和待回填的调用 ID。旧工具结果仍是 668，新工具读取到实际版本 670，独立 Chat 答 42，跨客户读取均返回 404。修复资格校验后，两次接管共 4 次模型启动、26 次 SDK 请求，未重放历史托管工具，20 份受保护记录保持一致。已核对升级及回到 rev670 的部署目标，设备仍登记 rev670。下一步提交这两份封包的登记与运行交接。 [实机恢复](evidence/serve-hosted-tool-history-20261203/managed-recovery.json) · [主线与原生对照](evidence/serve-hosted-tool-history-20261203/main.json)

首次网关切换短验在故障注入前超时。启动期间先后观察到 6 个版本登记进程，未发出业务请求。在同一对实机包上独立重放，版本登记耗时由 30.23 秒降至 15.76 秒，生产限时仍为 30 秒。修复移除了读取每一代历史时重复执行的写入回读。登记内容、两份完整包资格和切换许可的摘要逐项一致。主、轻两档重新写出的记录均逐字节一致，同内容但不同编码的反例被拒绝。12 项 CPU 检查通过。此前备用包已实际完成模型重建和工具回填。修复后的两份独立封包继续验收，设备登记为 rev670。 [原失败与逐项对照](evidence/serve-hosted-tool-history-20261203/prepare-deadline.json)

A04 的最后一项已由 rev670 交付。原始 SDK 与 SSE 记录覆盖旧式、自定义和并行工具调用。模型进程替换及网关切换后，原客户均完成提交，重复回填被拒绝，另一客户无法读取原记录。主包、备用包和 rev668 的回退目标已核验。剩余的 Responses 托管工具与媒体历史组合继续归 A07 跟进。 [设备发行](evidence/serve-chatkit-terminal-history-20261203/delivery.json) · [Chat 协议回执](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json)

rev670 已登记。模型重建或主包切换到回退包后，原客户都能继续处理故障前的工具调用。两次实机回填均答出当时实际登记的发行号 668，重复回填返回 409，另一客户读取返回 404。设备发行意图为 STOPPED，保留 rev668 的两份回退产物。24 小时长稳与整机 NVML 冷故障均完成交接入口检查，实跑分别由用户安排和等待维护窗口。 [设备登记与操作交接](evidence/serve-chatkit-terminal-history-20261203/delivery.json)

主档和轻量档的恢复配置已分别绑定到各自的实机程序、工具历史和独占租约。7 项配置读取测试通过。实际封装源码与前一实机版本相比有 2 个运行时输入变化，均与 PR #298 一致。与当前提交的全部 1,122 个运行时输入相比，另有 9 个签名工作流 UTC 相关文件不同。已核验两条旧租户记录，恢复客户端在 CPU 上通过 5 项接口检查和 7 项存储、HTTP 回执检查。下一步在发行包上验证进程替换后原客户回填同一调用。 [封装来源](evidence/serve-hosted-tool-history-20261203/package-source.json) · [恢复客户端检查](evidence/serve-hosted-tool-history-20261203/recovery-client-cpu.json)

A01、A07、A08、A11 和 Q01 已覆盖 Responses 托管工具历史回放。客户端可回传网页搜索或解释器的中间态、失败态和未知值。实机用旧版的真实解释器事件和网页搜索响应续聊，保留后来同名的客户函数调用与回填。主、轻两档各两回合在独立 HTTPS 入口通过，已登记的默认包与实测候选分别记录。 [业务回执](evidence/serve-hosted-tool-history-20261203/business.json)

故障前通过 OpenAI Node SDK 发起的 ChatKit 工具调用，在模型进程重建和主包切换后都能继续。同一客户用新会话回填一次，两次均得到真实发行号 668。重复回填返回 409，另一客户读取原记录返回 404，独立 Chat 均答出 42。两条恢复路径共启动模型 4 次、生成 6 次、发出 22 次 SDK 请求，严格租约采集 830 次。已核验升级及回到 rev668 的部署入口，当时设备仍登记为 rev668。 [两条恢复记录](evidence/serve-chatkit-terminal-history-20261203/managed-recovery.json)

Q02 已将主、轻容量上已验证的旧线程、工具回填和进程身份绑定到各自配置。两份监护包独立封装，下一步用原客户故障前尚未回填的调用验证进程重建与版本接管，再进行停机登记。[实机配置依据](evidence/serve-chatkit-terminal-history-20261203/registered-base.json)

A04、A08 和 Q01 的旧线程迁移已覆盖较早回合的调用状态与已删除的历史来源。两份 11 月的真实线程分别在主、轻两档恢复，保留原历史，并完成工具回填。 [CPU 与真实短验](evidence/serve-chatkit-terminal-history-20261203/legacy-ancestry.json)

A04 和 Q01 的 ChatKit 工具回填已在主、轻两档默认采样下答出登记发行号 668，每档执行一次真实只读工具。原版失败、同种子对照和候选结果分别留存。截断恢复、租户边界和真实工具请求均可复核。设备登记与回退另按 Q02 验收。 [同种子对照](evidence/serve-chatkit-terminal-history-20261203/tool-result-pairs.json) · [两档真实回填](evidence/serve-chatkit-terminal-history-20261203/tool-result-business.json)

A04、A07、A08、A12 的 ChatKit 截断、历史续接、完成调用和跨客户隔离已经过两档真实业务验证。Q01 的发行号查询在默认温度下出现两次答案质量失败。同一 408 token 提示经确定性对照答出真实数字，默认业务验收仍在进行。 [两档业务与提示对照](evidence/serve-chatkit-terminal-history-20261203/business.json) · [主配置首次失败](evidence/serve-chatkit-terminal-history-20261203/primary-first.json)

A04、A07、A08、A12 的 ChatKit 截断与取消已完成 CPU 对照。浏览器保留已发布正文，区分输出上限、内容过滤和取消；客户端只收到 Responses 明确完成的工具调用。旧版误存的待执行项已通过原始 Response 和历史记录验证。候选仍待真实客户端短验与发行。 [CPU 对照与原生构建](evidence/serve-chatkit-terminal-history-20261203/cpu.json)

rev668 已登记。可选语音资源遇到内存压力时返回 503，健康文本服务继续运行。正常 Responses 答案通过 output_text 返回，真正拒绝保留 refusal。主包和备用包均有真实跨进程回执，rev666 的包和回退入口已保留。发布按设备原意图停在 STOPPED，维护和登记均未启动模型。24 小时长稳和整机 NVML 冷故障计划已通过仅检查入口。 [设备登记、回退与操作计划](evidence/serve-model-asset-headroom-20261203/delivery.json)

两份监护发行包均通过真实接管。备用包重建模型，主包在独立设备探针成功后自动转至备用包。每次替换都重新加载 ASR，原客户读回故障前同一条 Responses 输出，另一客户读取为 404，新 Chat 答出 42。两次严格租约共 4 次加载、8 次生成请求，进程和端口均已释放。主、备包到已登记 rev666 的显式回退预检通过。下一步登记可回退发行并更新操作入口。 [跨进程业务、严格租约与回退检查](evidence/serve-model-asset-headroom-20261203/framing-managed.json)

未插桩的同一发行程序通过主、轻两档实机业务。12 次官方 SDK 请求覆盖内存不足时的 503、同进程 Chat、恢复后完整中文转写，以及两条普通 Responses 和一条真正拒绝在每档的字段。轻配置在权重已读入 34.0 MiB 时降额，两个内核域的 OOM 计数均为零。两份新记录可还原此前封装的内存保护记录，再还原设备登记的 rev666 配置。12 项定向读取器用例通过。下一步通过实际进程重建和版本接管验收发行包。 [两档发行程序实测](evidence/serve-model-asset-headroom-20261203/framing-registered.json)

在相同原生 HTTPS Responses 入口，用官方 Python SDK 对照一处格式说明。原版本把 42 放在 refusal 中，新版本通过 output_text 返回 42。两版在独立算术题均返回 63，对受保护标记的请求均返回真正的拒绝。每个进程先完成同一段中文转写，三条提示除了格式说明之外逐字节一致。11 项原生回归、8 项审核接口用例、21 条固定历史的 42 次提示与 token 对照通过。下一步用未插桩的发行程序核对两档配置、监护接管及回退。 [同入口对照及定向检查](evidence/serve-model-asset-headroom-20261203/native-format.json)

从设备登记的两档配置还原启动参数，分别封装主包和备用包。每档 114 个实测参数一致，9 项定向 CPU 检查通过。备用包首次接管短验完成中文转写，随后普通算术的 Responses 请求将 42 放在 refusal 字段，官方 Python SDK 的 output_text 为空。验收在注入故障前停止。207 次 NVML 采样完成，模型与监听已回收，20 份生产状态摘要一致，设备仍登记 rev666。下一步定位拒绝字段的来源，再验真实跨进程接管和回退。 [两档封包](evidence/serve-model-asset-headroom-20261203/packages.json) · [首次失败原始字段](evidence/serve-model-asset-headroom-20261203/managed-first.json) 在相同 Responses 入口再现时，解析器实际收到闭合的 <code>&lt;q4t_refusal&gt;42&lt;/q4t_refusal&gt;</code>。原始 Completions 重放在 48 个输出 token 处截断，下一组直接经 Responses 对照。 [解析器入口记录](evidence/serve-model-asset-headroom-20261203/refusal-source.json)

从设备登记的 rev666 单独移植两项内存保护。对照构建逐字节复现已发行引擎，1,122 个运行时输入中变更 26 项。主配置在请求开始前降额，轻配置在实际读取 33.8 MiB ASR 权重后降额。两档均返回可识别的 503，原进程保持就绪并答出 42，恢复额度后成功转写同一段中文录音。同一 GPU 租约内运行 2 个模型进程、6 次 SDK 请求，20 份生产状态摘要一致。设备仍登记 rev666。下一步封装候选并验证监护接管和回退。 [两档实机回执](evidence/serve-model-asset-headroom-20261203/registered-base.json)

在一条真实 TLS 转写请求中，ASR 子进程已从固定权重文件直接读入至少 35.0 MiB 后，才下调独立服务域的额度。该请求返回 503 和 asr_resource_exhausted，设备权重为 0 字节。原进程保持就绪，普通 Chat 答出 42。恢复额度并等待原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”。只启动 1 次模型、发送 3 次 SDK 请求，用时 39.4 秒，内核 OOM 计数为零，测试域和监听已回收。 下一步将通过业务短验的改动合入主线并保留可回退发行。 [实机业务回执](evidence/serve-model-asset-headroom-20261203/business.json)

可选模型在排队后、校验元数据后和传输权重时重新检查主机及 cgroup 剩余内存。在 Thor 的独立进程中，三个时点分别将实际内存上限从 3 GiB 降到 128 MiB，1,876,091,704 字节的 ASR 文件均得到资源不足错误，原输出保留。每次随后都在同一 PID、同一低额度读完并校验 VAD 权重。三个读取子进程和三个后续 VAD 子进程均已回收，内核 OOM 计数为零，另有 9 项接口回归通过。下一步用真实转写请求在权重已经开始传输时降低额度，复核 503、同进程 Chat 和恢复后的完整转写。CUDA 统一内存的物理硬上限仍待解决。 [实际内核与读取器回执](evidence/serve-model-asset-headroom-20261203/kernel.json)

Thor 已登记 rev666。浏览器遇到超长输入会提示修改请求，遇到分钟限流会提示稍后重试。两种故障恢复后，原凭据都能查看原失败回合并继续提问。发行时服务意图为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过复核。rev664 的主包和备用包均已保留。 [发行回执与操作入口](evidence/serve-chatkit-admission-20261203/delivery.json)

在隔离服务上，监护器先后通过两项真实故障验收。模型退出后，备用包能重建模型；主网关异常退出后，经一次设备探测，服务切换到同一份已验收的备用包。两种场景中，故障前的浏览器凭据都能读回原失败回合；再次提交超长输入得到具体错误，随后普通请求答出 42，撤销凭据后返回 401。共启动模型 4 次、提交生成请求 8 次，两次租约均已释放。 [两项故障和接管记录](evidence/serve-chatkit-admission-20261203/managed.json)

设备基线上的 ChatKit 准入修复具有独立可构建源码，保留了 1,350 项发行输入的清单。主、轻两档的浏览器失败与恢复都在这个二进制上实测，已登记入口、媒体进程和历史容量记录得到核验。主包与备用包已封装，设备发行仍待实际接管。 [依赖与容量资格](evidence/serve-chatkit-admission-20261203/qualification.json) · [两份发行候选](evidence/serve-chatkit-admission-20261203/packages.json)

ChatKit 在已建立的浏览器事件流中报告客户输入上限和请求频率上限。两个注册容量的真实 HTTP 检查均复现输入拒绝后的服务连续性。1 RPM 客户的相同请求在窗口到期后恢复，窗口内另一个客户独立完成 Chat。设备登记仍为 rev664。 [准入与恢复](evidence/serve-chatkit-admission-20261203/business.json)

轻配置单独重放了曾被标为拒答的原始请求，并增加普通用户的问法。两次都在原生 output_text 中给出了请求期间的正确分钟。此前首轮拒答另行保留。主、轻两档的直接提问、真正完成等待的子助手和关闭态均有实际通过记录。两轮共 3 次模型启动、8 条浏览器请求，20 份设备登记与客户状态通过对照。候选尚待进入发行。 [业务记录](evidence/serve-chatkit-workflow-time-20261203/business.json)

## 可选服务的 cgroup 内存保护

真实语音请求在服务祖先只剩约 1.5 GiB 余量时返回 503 和 asr_resource_exhausted。ASR 权重仍为 0 字节，独立文本请求在同一 PID 答出 42。恢复额度并经过原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”，设备上读取到 1,876,017,152 字节语音权重。官方 Python SDK 经原生 TLS 发出 3 次请求，模型共启动 1 次，耗时 40.294 秒。临时域及监听均已回收，20 份生产文件逐字节一致。下一步合入并制作可回退的服务包。 [原生 TLS 验证](evidence/serve-optional-memory-20261203/business.json)

Thor 的 32 MiB 匿名映射经 CPU 初始化后，GPU 原地变换了 8,388,608 个字。GPU 同步后、CPU 再次访问前，两次内核采样均表明整段映射驻留，随后 CPU 逐字读回通过。同一资源叶的 256 MiB 请求在 CPU 填充阶段被内核回收。硬限额为 128 MiB，两个短进程和临时资源域均已回收，模型启动 0 次。后续把已实测的分配路径与实际应用的配额、释放和恢复接通。 [设备与内核回执](evidence/serve-resource-pageable-charge-20261203/device.json)

Thor 已登记 rev664 主包和回退包。模型进程终止后，监护器重建了模型。主网关异常退出后，服务完成一次设备探测并切到已验收的备用包。两种故障前签发的同一凭据均能继续原子助手，追问和重试都返回 663。两次独立 Chat 均返回 42。隔离验收客户使用 8,192 token 输入配额，原始 4,096 与 6,144 的实际拒绝均已保留。发布时服务处于 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。rev662 主、备用包均可回退。 [故障与限额回执](evidence/serve-chatkit-agent-workflow-20261203/managed.json) · [发行与操作交接](evidence/serve-chatkit-agent-workflow-20261203/delivery.json)

已从实际 HTTP 业务的同一组二进制和声明封装主、轻运行包，并校验独立的主、备用 Guardian 包。每个运行包核对 1,350 个来源文件和 57 个启动选项。首次封包发现验收缺少 Live worker 绑定，首次 Guardian 校验发现入口程序摘要未登记。补齐后，12 项定向 CPU 检查通过，包含拒绝错误入口摘要。设备默认仍是 rev662，接下来检验服务进程退出后的子任务续接。 [已封装候选](evidence/serve-chatkit-agent-workflow-20261203/packages.json)

主、轻两种容量均通过原生 TLS 和 OpenAI Node SDK 验证已签发工作流的委派。子助手读取真实发行号 662，追问与重试各返回 663。新凭据关闭委派后返回 STOPPED。八份原生 Response 已逐项核对父子调用、等待结果、浏览器终态和重试后的历史。跨项目及跨用户均返回 404，撤销后返回 401，两条独立 Chat 均答 42。通过的租约有 138 次 NVML 采样。两次驱动前置失败另有记录，当前默认发行仍为 rev662。 [业务回执](evidence/serve-chatkit-agent-workflow-20261203/business.json)

已在 rev662 复现已签发的 ChatKit 工作流丢失委派设置和服务层级偏好，浏览器回合可用的委派工具数为 0。候选复用 Agent 入参转换并按用户消息保留子任务历史的前缀摘要。10 项 CPU 检查通过，覆盖旧凭据、关闭委派的新凭据、独立客户和删除旧 Response 后的重试。下一步在 Thor 上通过原生 TLS 验证模型的实际委派和浏览器回填。 [CPU 回执](evidence/serve-chatkit-agent-workflow-20261203/cpu.json)

Thor 已登记 rev662 主包和回退包，默认私有池为 0 MiB，显式配置可启用。新监护器已在三次独立故障中恢复业务，包括显式 1 GiB 服务的模型重建。发行保持 STOPPED，发布期间模型启动 0 次，13 份客户与恢复状态通过核对。首次发布因清单漏列模型历史摘要在切换前退出，复核旧版摘要后沿用原请求完成。rev660 回退入口保留，新版长稳与冷启动操作计划均已预检。 [发行与回退回执](evidence/serve-observed-startup-floor-20261202/delivery.json)

同一版监护器在默认配置的两份候选包上分别通过模型重建和网关接管。两位原客户都能取回故障前保存的回答并重放至流式终态，另一个客户读取同一记录都返回 404。两次恢复后的 Chat 均回答 42，四个模型进程的私有池上限均为零。13 项定向 CPU 检查通过，20 份生产登记和客户状态文件摘要保持一致。 [恢复与定向检查](evidence/serve-observed-startup-floor-20261202/default-recovery.json)

显式配置 1 GiB CUDA 私有池的独立服务在模型意外退出后，只启动了一次替代进程。监护器从上一次成功启动得到该容量的原生内存需求，待内核回收内存后再放行。两次启动都通过原有 2 GiB 余量检查。故障前后各有 562 次池内分配，原客户成功重放保存的回答，另一客户读取返回 404，新的 Chat 回答 42。 [原始失败与恢复验收](evidence/serve-observed-startup-floor-20261202/recovery.json)

隔离实例分别完成了模型重建和网关故障接管。两次故障前保存的 Responses 均能按原 ID 取回，正文和流式终态与持久记录一致，其他客户读取均返回 404。两次恢复后的新 Chat 均返回 42。主包只探测一次即切到已验收的回退包；两包的默认私有池始终为零。两次租约正常释放，生产 rev660 的 20 份登记与状态文件摘要一致。 [故障与恢复记录](evidence/serve-private-async-pool-20261202/managed.json)

完成了 CUDA 私有池的主、轻配置发行资格验证。两份记录分别绑定正常结束的独占 GPU 租约，均能按原摘要还原 rev660 的同角色记录。显式升级保留容量阈值与恢复历史；自动接管会拒绝增减分配器能力。两个监护包均以主配置启动，并各自保留经过验证的轻配置。 [资格与迁移验证](evidence/serve-private-async-pool-20261202/qualification.json)

两种完整服务配置均用原有容量及默认 CUDA 分配策略完成原生 TLS 验证。两位客户的 4 条 Chat 均返回 42，2 次未配置的网页搜索分别返回 503。采用各角色原有 HTTP 声明对照后，唯一新增的能力为私有内存池。两个独立包均保留 5 个可选模型和 3 个实时媒体程序，能够重建实机命令；此次没有发起媒体请求。 [完整配置回执](evidence/serve-private-async-pool-20261202/complete-profiles.json)

两份独立文本验收包均由其自带源码重新核验，准确重建主、轻容量配置和 1 GiB CUDA 私有池上限。封包将原本为空的辅助进程清单显式固定为空。rev658 主包与回退包均可重建原命令，向旧包显式传入新参数时会在封包前被拒绝。设备仍登记完整功能的 rev660。 [封包记录](evidence/serve-private-async-pool-20261202/packages.json)

Thor 的 q4t 私有池在 32 MiB 上限下拒绝了第二条流的 12 MiB 申请，普通 CUDA 分配成功，40 MiB 进程配额独立生效。主、轻文本服务均使用 1 GiB 私有池，两个 JSON 和两个 SSE 请求均答出 42。请求期间实际从池内成功分配 1124 和 1596 次。8 项主机合同通过，结束时子进程和监听均已清理，rev660 的 20 份登记文件保持一致。 整机统一 DRAM 的硬限额仍为 R08 未完成项。 [设备回执](evidence/serve-private-async-pool-20261202/business.json)

R08 的可选私有池已接入原生启动、封包、配置观测和恢复资格。配置单位为 MiB。监护拒绝缺失、取整后不符或恢复时丢失的生效上限。独立的整机统一 DRAM 边界仍待解决。 [CPU 验证](evidence/serve-private-async-pool-20261202/cpu.json)

Thor 在同一 128 MiB 服务叶拒绝了逐页写入的 256 MiB 匿名分配，实际回收 1 个探针，oom_kill 计数为 2、组回收计数为 1。随后 GPU 写遍 256 MiB 的 CUDA 池分配，持有时服务叶两次读数分别为 54.41、54.09 MiB。同步释放后池还保留 256 MiB，trim 后实测 0 MiB。该内核上的 memory.max 无法单独限制这条 CUDA 路径。本次启动模型 0 次，两个探针和临时资源域已回收。 [内核与设备记录](evidence/serve-resource-pool-quota-20261202/memory-max.json)

Thor 已登记 rev660 主包和回退包。网页查询由部署方显式配置。模型重建和网关故障接管后，六版官方 SDK 均能取回此前的引用和流式终态。显式配置的部署在上游断连时仍可查询有效缓存。发布期间模型启动 0 次，13 份客户及恢复文件内容一致。24 小时运行计划和独立冷启动预检均已更新。 [发行与交接回执](evidence/serve-mediawiki-search-20261202/delivery.json)

显式配置 Wiki 搜索的服务在上游断连后对新在线查询返回 503。模型进程被终止并重建前后，客户都能从有效缓存查到 search 和正确引用，恢复后也能读回原回答。跨客户查询返回 403，读取他人的对象返回 404。两代模型均已回收，独立 Chat 答 42。 [实机记录](evidence/serve-mediawiki-search-20261202/configured-outage.json)

原生服务在模型重建和主网关故障接管后均能读回原 Wiki 引用。搜索索引已过期，客户仍可对保留的 Responses 追问参数名，得到 search，并从原游标续读最后两个事件。四版 Python SDK 严格解析和两版 Node SDK 的读取通过；其他客户读取返回 404，独立 Chat 答 42。 [实机记录](evidence/serve-mediawiki-search-20261202/managed.json)

Thor 已登记 rev658 及独立回退包。模型重建和主网关退出后，原浏览器凭据均能读回故障前的线程和两条消息。两次恢复各拒绝了三次错误写入，合法改名写入持久存储，独立 Chat 均答 42。发布过程启动模型 0 次，13 份客户和恢复文件通过逐字节核对。 [发行与交接回执](evidence/serve-chatkit-browser-contract-20261202/delivery.json)

Wiki 搜索的主、轻独立发行包均重建了实机启动参数。两个配置在关闭网页搜索时对搜索请求返回 503，同一客户和另一客户的普通 Chat 都答出 42。两组包均拒绝错误摘要、被改写的声明和旧的网页 schema。两份自监护候选已绑定各自的上一版回退包。 [默认行为](evidence/serve-mediawiki-search-20261202/default.json) [封包回执](evidence/serve-mediawiki-search-20261202/packages.json)

Wiki 搜索的主、轻容量记录已分别绑定真实 TLS 回答、引用、GPU 租约及程序版本。两个记录均能完整重建对应的前版。15 项迁移与反例检查通过，包括篡改答案、交换角色以及仅一侧声明新提供方。下一步验证发行包默认关闭外部查询时的服务行为。 [容量与回退回执](evidence/serve-mediawiki-search-20261202/qualification.json)

Thor 已登记 rev656 主包和回退包。浏览器可以只提交引文，在同一线程追问和重试。主、轻配置均通过真实资料查询；故障恢复后已签发的凭据也能完成指明字段的查询。首次含糊指令触发的模型拒答已保留。发布期间启动模型 0 次，13 份客户与恢复文件通过逐字节核对，长稳和独立冷启动的操作计划均已刷新。 [发行与交接回执](evidence/serve-chatkit-message-input-20261202/delivery.json)

Thor 上的实测区分了两种内存不足。池内已有 24 MiB 时，32 MiB 的 CUDA 池拒绝了第二条流的 12 MiB 申请。池外 12 MiB 分配成功，再申请 8 MiB 才由 q4t 的 40 MiB 配额拒绝。匹配流同步后申请计数降为 12 MiB，池仍保留 32 MiB，trim 后降为 0。两个拒绝均可恢复，重新分配的数据已逐字节核对。探针启动模型 0 次，9 份发行与恢复文件摘要一致。整机统一 DRAM 上限仍待验证。 [设备验收](evidence/serve-resource-pool-quota-20261202/device.json)

资源配额的 CPU 验收夹具已恢复构建。语音权重改用托管内存后，旧夹具缺少三个 CUDA 符号，无法链接。修复后，6 项 CPU 用例通过，其中语音权重达到配额时会在申请前拒绝，释放后额度归零。用于联合验证 32 MiB 内存池与 40 MiB 申请配额的设备探针已构建，等待独占租约。 [针对性构建与 CPU 验收](evidence/serve-resource-pool-quota-20261202/cpu.json)

Thor 上主、轻两个配置均通过原生 TLS 的真实 Wiki 查询。OpenAI Node SDK 通过 Chat、在线 Responses 和离线 Responses SSE 得到正确参数名 `search`，六个回答的引用位置均与官方页面吻合。两次流各有 33 个连续事件。两名独立客户的越权搜索均返回 403，跨客户读取均返回 404，后续普通 Chat 均答 42。共启动两次模型，20 份登记文件逐项复核。下一步将这份能力纳入可回退发行。 [真实业务回执](evidence/serve-mediawiki-search-20261202/business.json)

原生网页搜索已接入部署方选定的 MediaWiki 标题索引。Thor 从公开服务取得 92 字节索引和 107106 字节页面，正文摘要与独立下载逐字节一致。重开存储后，离线查询和页内查找均复用了同一来源。8 项原生用例、6 项迁移及 2 项封包检查通过。已登记的 rev654 对同一配置返回错误，真实模型的 Chat 与 Responses 短验待执行。 [来源与验证回执](evidence/serve-mediawiki-search-20261202/cpu.json)

主、轻两个独立包迁移后均重建实测的 57 项启动选项。两份包内的应用 schema 和 OpenAPI 与已验收提交逐字节相同，替换成彼此一致的旧声明会被拒绝。两份自监护候选也已绑定各自的回退包。下一步登记发行并验证恢复。 [候选服务包](evidence/serve-chatkit-browser-contract-20261202/packages.json)

ChatKit 浏览器请求校验已生成主、轻两份容量记录。每份记录都绑定对应实机 TLS 请求、模型程序和 GPU 租约，并完整还原上一版本。8 项测试覆盖改写字段错误、角色或租约不匹配等情形。下一步将这两份记录装入可迁移的服务包。 [容量校验](evidence/serve-chatkit-browser-contract-20261202/qualification.json)

ChatKit 浏览器的 16 个操作已在 Thor 主、轻配置上通过真实 TLS 短验。每个配置都拒绝了 16 组错误参数以及 2 次携带错误 metadata 的写入，SDK 读回的原线程和两条历史消息一致。合法改名成功，跨项目读取返回 404，撤销后返回 401，独立 Chat 答 42。两次租约各启动一次模型，均已释放。此次验证时设备登记版本为 rev652。 [双配置验收](evidence/serve-chatkit-browser-contract-20261202/business.json)

ChatKit 浏览器的 16 个操作现在共用从参考实现生成的输入合同。旧入口收到数组型 metadata 后返回 200 并实际改写线程标题。新入口在同一请求上返回 400，线程内容保持一致，合法改名仍返回 200。96 项公开合同对照和 9 项原生用例已通过，下一步验证真实 TLS 客户端。 [输入合同验收](evidence/serve-chatkit-browser-contract-20261202/cpu.json)

Thor 已登记 rev654 主包和回退包。ChatKit 现按签发时的工作流严格约束模型输出，模型重建和网关切换后原浏览器凭据均完成了实际请求。本次发布保持 STOPPED，13 份客户及恢复状态通过逐字节比对。24 小时长稳和设备级 NVML 冷启动的操作计划已刷新。 [发行与交接回执](evidence/serve-chatkit-output-format-20261202/delivery.json)

Thor 已登记 rev652 主包和回退包。Agent 与 ChatKit 的程序可以调用已授权的客户端函数和 MCP 工具。两项实际故障中，原 Agent 轮次均在接管后完成了一次工具回填，独立 Chat 均答 42。发布时服务保持 STOPPED，13 份原有客户和恢复记录逐字节核对通过。24 小时长稳与 NVML 冷启动均已刷新预检。 [发行与操作交接回执](evidence/serve-application-programs-20261202/delivery.json)

同一 Agent 先后签发的两个 ChatKit 会话已通过原生 TLS 的真实结构化输出短验。工作流变更后，旧会话仍返回整数发布号，新会话返回服务意图。浏览器事件、管理接口和持久化 Responses 中的正文一致，两份实际执行的 schema 均开启严格约束。普通 Responses 缺少格式名仍返回 400，跨客户读取均返回 404，随后独立 Chat 返回 42。六项原生定向检查通过。 [实机记录](evidence/serve-chatkit-output-format-20261202/business.json)

回退包模型被终止、主网关致命退出后，两个隔离服务都保留了故障前等待中的 Agent 会话、轮次、工具调用 ID 和历史。两个所有者各回填了一次真实 rev650 发布记录，程序完成，随后的独立 Chat 均答 42。其他客户读取或回填均收到 404。模型退出由同一监护器重建；主网关退出后经一次探测切换回退包。两项实机短验合计启动四代模型。 [托管恢复证据](evidence/serve-application-programs-20261202/managed.json)

默认配置通过原生 TLS 完成了本机发布记录查询。主、轻两个 Agent 会话均在选定记录后收回函数授权，原回填仍能完成，两份回答均包含实际发行号 rev650。轻配置逐字返回发行号，主配置附加了对引用格式的疑问，未满足只输出发行号的要求。未配置的远端连接器返回 503，此后的普通 Chat 均返回 42。原轻配置在持续授权时重复发起查询的记录仍保留。 [默认模式证据](evidence/serve-application-programs-20261202/default.json)

注册程序化工具的主、轻容量记录都已验证。每份记录绑定自己的模型程序、协议、SDK 业务和 GPU 租约，可逐字段还原 rev650 对应的原记录。八项定向检查通过，本步复用已有实机观测，新增模型启动为 0。默认发行仍为 rev650。 [容量证据](evidence/serve-application-programs-20261202/qualification.json)

Agent SDK 和 ChatKit 已在 Thor 主、轻两种配置分别完成程序化工具回填。四次业务调用均先取客户端所选文档，再通过已注册 MCP 读取实际内容，回答引用 [docs/MODEL.md:L1-L3]。已从各自持久化的 Response 复算四个 MCP 子调用 ID，确认它们绑定了实际回填。跨客户及撤销凭据请求返回 404，撤销后工具端无请求。16 项原生定向用例通过。短验使用 rev650 的两份容量配置和独立候选程序。 [业务回执](evidence/serve-application-programs-20261202/business.json)

A08、A11 的注册程序化工具候选已接通 Agent 和 ChatKit。验收覆盖客户端
回填后读取真实项目资料、已撤销声明下的远端调用次数、取消后另开一轮和
两种发行配置。

Thor 已登记 rev650 的 ChatKit MCP 主包和回退包。模型重建和网关接管后，原浏览器授权均能取回实际工具查到的项目文档出处，其他客户和已撤销的凭据仍返回 404。未配置路由时，工具请求返回明确的 503，普通 Chat 正常。发行时服务保持停止，13 份客户及恢复状态已核对。 [发行与操作交接回执](evidence/serve-chatkit-registered-mcp-20261202/delivery.json)

回退包模型退出和主网关切换后，同一浏览器授权都取回了原工具查到的文档出处。故障前后的 Agent 工具记录和浏览器历史摘要一致，其他客户读取和已撤销凭据调用均返回 404。两次独立 Chat 均答 42。发行交接脚本也已修复，Q02 现与设备、Q03 和 R07 同指 rev648；原 rev646 条目已保留。ChatKit 候选待登记。 [故障验收](evidence/serve-chatkit-registered-mcp-20261202/managed.json) · [发行指针核对](evidence/serve-chatkit-registered-mcp-20261202/release-reference.json)

ChatKit 与 Agent 会话已在 Thor 主、轻配置上调用同一个已注册 HTTP MCP 工具。两个入口都返回了项目文档的准确出处。共执行 4 次工具调用和 4 次关联资源读取。跨客户访问和凭据撤销均返回 404，工具端请求计数保持不变。两份容量记录都能还原 rev648 的原始记录。当前默认仍是 rev648，ChatKit 候选待打包及受监护故障短验。 [业务回执](evidence/serve-chatkit-registered-mcp-20261202/business.json) · [容量记录](evidence/serve-chatkit-registered-mcp-20261202/qualification.json)

Thor 已登记 rev648 的自监护主包和回退包。两次独立故障分别触发模型重建和版本接管，两者恢复后都能生成与故障前逐字节相同的 3.6 秒语音，指出错误的 `voice` 字段，按客户取回原会话并完成新的 Chat。登记时服务保持停止，13 份客户与恢复状态通过复核。长稳和 NVML 失能冷启动的操作入口已针对新包复核。 [发行与交接回执](evidence/serve-speech-voice-discovery-20261202/delivery.json)

Thor 已登记 rev646。两份包都在真实受监护故障后保留了客户的提示词音色，完成了 Live、独立转写、跨客户拒绝和所有者撤销。登记时服务意图为 STOPPED，13 份客户与恢复状态通过核对。长稳和冷启动的操作者入口均已预检。 [发行与交接回执](evidence/serve-prompt-voice-20261201/delivery.json)

已登记的 rev644 轻量配置通过六版官方 SDK 的授权录音、自定义语音和撤销闭环。两版 Node 发出 26 个请求，四版 Python 发出 54 个。每版都将自己刚收到的 WAV 原字节交给独立 ASR，转写得到完整目标句。80 个响应中有 54 个成功、24 个预期 404、2 个预期 400。两个模型分别完成独立 Chat 并回答 42，两次严格租约累计 282 次 NVML 查询通过。客户端矩阵新增 34 个实际成功组合，目前范围内 231 个方法中，219 个均有六版实机成功证据，共 1,314 个组合；依赖外部资源的 12 项继续待交付。 [已登记版本的实机验证](evidence/serve-voice-sdk-lifecycle-20261201/issued.json)

Thor 已登记 rev644 主备包。搜索结果经过模型重建和主网关切换后仍可按客户取回，未配置搜索来源时普通 Chat 可用。登记时服务意图为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。24 小时长稳入口和 NVML 冷启动计划均已完成预检。 [发行与交接回执](evidence/serve-web-preview-content-20261201/delivery.json)

六版官方 SDK 分别创建、读取、列出和取消 Batch。两个客户用真实发行资料各跑完一项任务，两个答案均为 642。另四项任务成功取消，六次跨客户读取均返回 404。实测 40 次 SDK 请求、16 次文件操作，独立 Chat 答 42。新增 18 个对应版本组合，当前 219/231 个方法有成功响应，其中 211 个已覆盖全部六版，累计 1280 个成功组合。 [设备回执](evidence/serve-issued-batch-sdks-20261201/issued.json)

六版官方 SDK 交叉写入和读取了六份 rev642 发行记录查询。六次模型回答均为 642，标准与 Beta 入口给出相同的输入 token 数，两条原始消息按提交顺序读回。跨客户删除和删除后读取分别 6 次返回 404，独立 Chat 回答 42。这 42 次原生 HTTPS 请求新增 20 个成功组合。219/231 个方法已有成功响应，其中 207 个覆盖全部六版 SDK，累计成功组合 1262 个。 [原始回执](evidence/serve-issued-response-records-20261201/issued.json)

rev642 已在 Thor 登记主包和独立回退包。模型重建和主网关切换后，指定的软件插件均能从空缓存建立加密通话，4 通电话和 2 次独立 Chat 均答 42。登记时启动模型 0 次，13 份客户与恢复状态完成核对。本版的 24 小时音频长稳入口与 NVML 不可用冷启动计划均已预检。 [发行回执](evidence/serve-live-media-discovery-20261201/delivery.json)

rev640 上，六版 SDK 均从真实录音恢复出独立的加密会话，并完成 Live 和 Realtime 接听及 Realtime 转接。12 通入呼收到 24 份签名通知，六次转接均由对端确认，两个独立 Chat 均答 42。公开矩阵已核对 219/231 个方法、1220 个方法与 SDK 版本组合。余下 12 个方法等待图像、视频生成或内容来源检测资源。 [设备与 SDK 回执](evidence/serve-live-incoming-fork-sdk-20261201/issued.json)

rev640 已在服务停止时登记外呼主包和独立回退包。默认关闭录音，两个包均可通过部署命令显式开启录音。两种策略都通过了模型重建和网关故障接管，8 次本机隔离中继通话双向收发加密音频，4 次独立 Chat 都答 42。允许录音时原客户能按原摘要下载故障前的 WAV，默认策略在恢复前后均拒绝录音。登记期间启动模型 0 次，13 份客户与恢复状态通过核对。24 小时长稳已为用户准备操作入口，NVML 冷启动已预检。 [发行回执](evidence/serve-live-outbound-sip-20261201/delivery.json)

A01、A10、A12 的外呼候选已通过主、轻容量的实际拨号、双轨录音下载和跨进程读回。两次 GPU 运行同时验证了官方 WebRTC 客户端和独立 Chat。两份新容量记录与已发行前序逐字节衔接。接下来验证托管模型重建、网关故障切换并登记发行。 [容量业务与回退记录](evidence/serve-live-outbound-sip-20261201/profiles.json)

A01、A10、A12 的外呼候选已验证第二小时收音、播音和录音。临时录音的有效期覆盖振铃、接通后两小时和收尾，接收器在等待挂断确认时继续消费迟到的媒体包。测试时钟下，两个真实工作进程在通话最后十秒仍双向收发加密语音，到期发起并完成 BYE。两次独立实机短验验证了真实 HTTP、WSS、双向媒体、租户隔离和关闭后的新 Chat。下一步验证托管主备包并登记发行。 [接通时长与业务回执](evidence/serve-live-outbound-sip-20261201/connected-audio.json)

六版官方 SDK 均在 Thor 候选上创建了 SIP 外呼、完成转接并挂断。每通都在转接时响应新的代理认证，挂断时响应新的中继认证。六次跨客户转接均返回 404，18 次归属客户请求成功，独立 Chat 答 42。三个新版 SDK 使用命名方法，三个旧版使用各自 SDK 的通用 HTTP 方法。候选还需完成两小时音频边界与主备发行验收，发行矩阵继续沿用 rev638。 [24 条 SDK 请求与通话回执](evidence/serve-live-outbound-sip-20261201/candidate-sdk-dial.json)

Live 外呼会在首个 INVITE 发送加密媒体描述。Thor 上，模拟中继在 183 和 200 中确认同一描述，q4t 用空 ACK 确认通话，随后转接、挂断和独立 Chat 均成功。另一通忙线在释放并发名额后才发布失败事件，同一客户收到事件后立即建立第二通。12 项外呼和 18 项入呼媒体检查验证了双向 SRTP、SRTCP、同一语音流切换 PCMA/PCMU，以及中继明确拒绝首个描述时的一次延迟协商。当前为候选，待验项目包括两小时音频边界、对话内认证、SDK 外呼和主备发行。 [协商与资源回执](evidence/serve-live-outbound-sip-20261201/initial-offer.json)

Live 外呼候选已在真实模型上跑通原生 TLS HTTP 和 WebSocket。两次创建均在对端应答前返回 201。忙线的 486 与 ACK 对应同一失败事件，媒体槽复用后仍能回放原事件 ID，跨客户端查询返回 404。第二通建立加密媒体、完成转接并挂断，随后 Chat 返回 42。最终短验只启动一次模型，所有端口与子进程已释放。 当前验证使用运营商在 200 响应中发送媒体描述的流程。初始 INVITE 携带媒体描述、超过一小时的音频时间线、对话内新认证挑战、SDK 外呼实测及主备发行仍在计划中。 [原生通话回执](evidence/serve-live-outbound-sip-20261201/native-http.json)

A01、A10、A12 增补 Live 的 SIP 外呼。一次会话创建须先返回 201，振铃、接通和失败随后由同一租户的侧带连接回报。后续验收覆盖 TLS 对端身份、401/407 Digest、双向媒体、3 分钟振铃和 2 小时接通期限，以及挂断后的资源回收。开发分支已验输入和返回格式，外呼业务验收仍待完成。 [输入合同](evidence/serve-live-outbound-sip-20261201/input-contract.json)

rev638 已登记主包和独立回退包。六版 SDK 的 24 份实时凭据均已兑换，主、轻容量分别完成真实录音转写。模型退出以及入口故障切换后，旧凭据在到期前返回 401，恢复后的新凭据再次识别出原句，各自的独立 Chat 均答 42。停止态登记期间模型启动 0 次，13 份受保护状态一致。24 小时长稳和 NVML 失能冷启动的操作计划已预检。 [发行回执](evidence/serve-realtime-credential-contract-20261130/delivery.json)

rev636 已登记原生向量文件批次修复的主包和独立回退包。六版 SDK 均在索引运行时取消批次，12 个文件进入已取消终态，普通 HTTP 与各 SDK 分别取得其声明要求的类型。模型另行检索到发行号 634，另一客户的 Chat 答 42。同一批次和原文件在主容量、轻量容量、模型重启和原生入口切换后均可取回。停止态登记期间模型启动 0 次，13 份受保护状态一致。24 小时长稳和 NVML 失能冷启动的操作计划已预检。 [发行回执](evidence/serve-vector-batch-presentation-20261130/delivery.json)

rev634 已登记托管技能工作区的主包和独立回退包。删除源模板和注册项后，真实模型通过只读工具读出发行号 628 和 632。两种容量配置、受监护模型恢复及原生入口切换均保留原会话和工具结果。登记时模型启动 0 次，13 份受保护状态校验一致。24 小时长稳及 NVML 失能冷启动的操作计划均已预检。 [发行回执](evidence/serve-hosted-skill-archives-20261130/delivery.json)

rev632 已登记发行文件检索修复的主包和独立回退包。六版官方 SDK 经原生 TLS 完成 127 条请求，托管 file_search 命中发行记录并答出 628。跨容量、模型重启和主网关切换均能按原 ID 检索；解除挂接后读回原始 493 字节，摘要一致。登记时服务为 STOPPED，模型启动 0 次，13 份受保护状态一致。24 小时运行计划及 NVML 失能冷启动计划均已预检。 [发行回执](evidence/serve-vector-file-filters-20261130/delivery.json)

rev630 已登记主包和独立回退包。保险库和凭据名称的原始 Unicode 上限、规范化后的 256 字节上限及凭据 16 项元数据边界已通过官方 SDK 验证。两档容量均返回与已发行版本一致的聊天模板声明。模型重启及主网关切换后，原保险库、凭据和两个名称均可读回，独立 Chat 回答 42。登记时服务为 STOPPED，模型启动 0 次，13 份受保护状态通过核对。两包均声明范围内 231 个方法中的 219 个。24 小时计划和 NVML 失能冷启动方案已完成预检。 同机停用两项可选服务后，功耗模式仍为 MAXN，风扇控制正常，启动来源与下一次整机重启后的时钟复核已记入冷启动手册。 [发行回执](evidence/serve-vault-name-bounds-20261130/delivery.json)

rev628 已登记保险库大元数据修复的主包和回退包。官方 SDK 在原生 TLS 上用 20,986,515 字节创建请求完成往返，低配额客户收到 413。模型重启和主网关切换后，按原 ID 取回的 1024 项元数据完整摘要一致，跨客户隔离、替换与归档均已验。登记时服务为 STOPPED，模型启动 0 次，13 份客户与恢复状态通过核对。两个实际发行包均声明 231 个范围内方法中的 219 个。24 小时计划和独立 NVML 冷启动方案已完成预检。 [发行回执](evidence/serve-vault-create-metadata-20261130/delivery.json)

rev626 已登记原生元数据筛选修复的主包和回退包。四种对象的 ID 和原 SDK 筛选在模型重启、主网关故障切换后均能读回，跨客户隔离及删除均已验。登记时服务为 STOPPED，模型启动 0 次，13 份客户与恢复状态、容量和预算通过复核。24 小时计划与 NVML 冷启动方案已完成预检。接口清单复核了 11 个改动源文件，输入合同同步 4 个来源摘要，40 项清单反例及合同生成一致性检查通过。 [发行回执](evidence/serve-metadata-filters-20261130/delivery.json)

rev624 已登记两个独立的 ChatKit 服务包。模型故障恢复和主网关切换后，旧浏览器仍可执行签发时固定的工作流；密钥轮换和会话取消后的请求均返回 401。默认服务登记时处于 STOPPED，模型启动 0 次，13 份受保护状态和容量预算通过复核。24 小时长稳计划和 NVML 冷启动方案均已做预检。 冷启动手册已纠正旧的恢复步骤，现场相机及 jtop 都已停用，维护收尾按各单元入场状态处理。 [发行回执](evidence/serve-client-ticket-continuity-20261130/delivery.json)

透明 QuickTime 视频合成已随 rev622 登记，主包和独立回退包均可用。模型替换和网关故障接管均读回同一回答，删除源视频后的四象限颜色续问一致。登记保持 STOPPED，模型启动 0 次，13 份受保护状态与容量预算通过复核。用户 24 小时计划和 NVML 冷启动计划已通过预检。 [发行回执](evidence/serve-video-graphics-modes-20261129/delivery.json)

rev620 已登记监控回包隔离修复及回退包。主包在采集器超限后保留原模型、控制器和网关，真实 Chat 连续回答 42、37；回退包独立回答 42。登记期间模型启动 0 次，13 份保护记录和容量策略通过核对。 [发行回执](evidence/serve-resource-observer-replies-20261129/delivery.json)

rev618 已登记向量库期限修复。模型退出与主网关故障切换后，客户端均读回原有向量库和绝对到期时间，可修改或清除策略。两项独立 Chat 各答 42。登记时模型启动 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-vector-store-expiration-20261129/delivery.json)

rev616 已登记环境文件分页修复。模型退出、主网关故障切换后，客户端都用原会话和原游标读到了第二个文件。更改排序返回 400，跨客户读取返回 404，独立 Chat 均回答 42。登记时模型启动 0 次，13 份受保护状态摘要一致。此次 CI 同步采用已在两个托管任务通过的 Ubuntu 签名镜像回退。 [发行回执](evidence/serve-environment-file-pages-20261129/delivery.json)

rev614 已登记语音删除修复的主包和独立回退包。两个托管故障场景均在恢复后读回原授权，已撤销对象仍返回 404，另一组删除结果符合官方类型。独立 Chat 均答 42。登记期间模型启动 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-voice-deletion-contract-20261129/delivery.json)

rev612 已登记向量索引诊断修复的主包和独立回退包。模型重建与网关切换后，两个场景均读回原索引，同一份项目文档形成新的索引任务。每个分块的结束原因和释放状态符合实测，独立 Chat 均答 42。发布启动模型 0 次，13 份受保护状态摘要一致。 [发行回执](evidence/serve-vector-ingestion-diagnostics-20261128/delivery.json)

rev610 已登记主包及独立回退包。相邻上一页与向量库名称清空合同均在真实原生 HTTPS 上通过，六版 SDK 的 72 次分页和 24 次名称请求符合预期。模型重建及网关切换后，原库 ID、来源摘要、空名称与前页仍可读取；两个场景中另一个客户端的查询均返回 404。发行期间启动模型零次，13 份受保护状态摘要一致。客户端矩阵收录本次 132 次候选业务请求及 48 次恢复 SDK 请求。 [发行回执](evidence/serve-previous-page-20261128/delivery.json)

rev608 已登记主包与独立回退包。传统补全执行显式 best_of 上限 20，独立 n=21 逐项返回。模型重建和主网关回退后仍可按相同输入生成 606，独立 Chat 均答 42。发行期间启动模型零次，13 份受保护状态的摘要一致。客户端矩阵收录了恢复前后的 16 次 SDK 补全，4 次普通 HTTP 能力查询单独计数。 [发行回执](evidence/serve-completion-best-of-20261128/delivery.json)

rev606 已登记主包与独立回退包。Responses 和 Conversations 接受重复的输出选择器，跨模型恢复及网关切换后可读回同一响应及 token 概率。发行过程启动模型零次，13 份受保护状态逐一核对。 [发行回执](evidence/serve-response-include-projection-20261128/delivery.json)

rev604 已登记主包与独立回退包。普通 Responses 声明解释器输出，Beta 选择器声明两种多代理输出；两次托管故障恢复后原结果可读，新调用与 Chat 均成功。两档容量的前序记录和 13 份运行状态已核对。 [发行回执](evidence/serve-interpreter-output-discovery-20261128/delivery.json)

rev602 已登记双人重叠转录的主包和回退包。官方 SDK 在两档容量和两种托管恢复场景中均识别出两位说话人；原录音的 1.68 秒重叠与首句词形误差已记录。登记期间服务为 STOPPED，13 份运行状态通过复核。 [发行回执](evidence/serve-transcription-discovery-20261128/delivery.json)

rev600 已登记主包和回退包。Guardian 的内存采集卡住期间，同一模型与管理入口继续响应。采集恢复后，主网关故障触发回退接管。登记期间服务处于 STOPPED，模型启动次数为零，13 份运行状态和既有容量策略通过复核。长稳及冷启动交接入口已更新。 [发行回执](evidence/serve-memory-watchdog-stall-20261128/delivery.json)

rev598 已发行旧版 Node SDK 的流式正文兼容修复。模型重启和主网关切换后，Node 6.34 与 7.47 均按原 ID 读回原文、事件顺序和终态，跨客户读取为 404。主包与独立回退包已登记，发行时服务为 STOPPED。 [发行回执](evidence/serve-responses-search-stream-sdk-20261128/delivery.json)

rev596 已发行可选的网页搜索提供方。主、轻容量验证了真实查询的引用与同客户离线交接。发行配置默认关闭外部搜索，在模型退出和网关切换后均能按原 ID 取回项目答复。主包和回退包已经登记，发行时意图为 STOPPED。 [发行回执](evidence/serve-web-provider-20261128/delivery.json)

rev594 已发行批任务并发取消修复。按原生网关的 Retry-After 续试得到同一取消记录，已完成的任务仍返回 409。主轻容量、模型恢复及主网关切换后，真实 SDK 读回同一任务和逐字节相同的项目结果。登记时服务为 STOPPED，模型启动为零。24 小时运行与独立冷启动计划已交接。 [发行回执](evidence/serve-batch-cancel-20261128/delivery.json)

rev592 已发行独立 serve 诊断日志隔离。日志读端停读和退出时，同一模型进程仍完成真实 Chat；读端恢复后收到原请求 ID。主、轻容量及两种托管恢复均已核对真实模型日志。设备默认状态为 STOPPED，回退包已登记，发布时模型启动为零。24 小时运行计划与 NVML 冷启动入口已完成预检。 [发行回执](evidence/serve-diagnostic-pipe-20261128/delivery.json)

rev590 已发行并发上传修复。两个客户会话同时为同一所属者完成上传时，相同参数返回同一个 File ID，不同参数返回 409。模型退出和网关切换后均能按原 ID 重试并续传。设备默认状态为 STOPPED，回退包已登记，发布时模型启动为零。24 小时计划与 NVML 冷启动入口已预检。 [发行回执](evidence/serve-upload-completion-race-20261128/delivery.json)

rev588 的分片上传已通过已登记主包到独立回退包的真实切换。六版官方 SDK 共完成 25 个请求。切换后重复完成得到原 File ID，另一份未完成上传按原分片续传，两份下载均与原始 493 字节发行记录逐字节摘要一致。模型通过续传文件的 ID 答出版本登记号 223，独立 Chat 答出 42。错误 MD5、跨客户读取、取消后的迟到分片及已删文件均按预期拒绝。全程两代模型、一次回退探测，生产期望状态保持 STOPPED。 [业务回执](evidence/serve-upload-sdk-recovery-20261128/business.json)

rev588 的 24 小时音频长稳入口已固定到含 NVML 逐轮校验的版本并通过本机预检。新版入口读同一已登记主包，仍保留首小时检查点、25 次音频往返及 7,250 个业务请求。主包和回退包原始短验的 CPU 回放均通过，独立副本缺一条监控回复时，完整报告均拒绝通过。29 项主机合同检查通过。长稳实跑由用户安排。 [操作入口与计划摘要](evidence/serve-soak-observation-report-20261128/handoff.json)

rev588 已通过六版官方 SDK 的 Conversations 真实业务短验。四版 Python 与两版 Node 都通过原生 TLS 创建、更新、读取和删除会话，追加、分页、读取和删除条目。74 个实际请求中，56 个成功，18 个跨客户或删除后读取按预期返回 404。Python 3.55.1 与 Node 7.47.0 各从已存会话取回发行记录中的版本登记号 223。使用已发行主包的引擎与入口、独立对象目录及测试凭据，一次模型加载，45.656 秒。 [业务回执](evidence/serve-conversation-sdk-business-20261128/business.json)

rev588 已发行长稳监控日志轮转修复。两个配置各完成了 19 个实际业务请求，归档复核已通过。默认保持 STOPPED，回退包已登记，13 份客户与恢复状态已核对。新版音频日稳入口已完成只读预检，24 小时实跑由用户执行。 [发行和交接](evidence/serve-native-soak-retention-20261128/delivery.json)

rev586 已发行原生 OpenAPI 鉴权合同。主包和回退包分别通过从包内规范构造请求的客户端短验。两份规范均为范围内 231 个方法中的 219 个声明了预期成功状态。 [发行回执](evidence/serve-openapi-ingress-auth-20261128/delivery.json)

rev584 已发行。模型重建与网关故障切换后，新 ChatKit 会话均读回原待回填工具调用并续问得到 42。迟到回填返回 409，跨会话及跨客户读取返回 404。生产期望状态为 STOPPED；登记时模型启动为零。音频日稳按新包重新准备，保留首小时检查点。 [发行回执](evidence/serve-chatkit-pending-user-message-20261127/delivery.json)

rev582 已发行。并发加载嵌入与 VAD 权重的请求均完成，主、轻档都从两份项目原文中检索到正确段落。模型重建及网关切换前后，四个 1,024 维向量与发行对照逐元素一致，独立 Chat 均答 42。登记时模型启动为零，13 份客户与恢复状态通过校验。日稳交接与冷启动预检已准备。 [发行回执](evidence/serve-asset-admission-20261127/delivery.json)

rev580 已发行。模型重启与主网关故障切换后，官方 SDK 均从原向量库检索到上传文本，读回相同的文件和批次，五类列表的游标及跨客户 404 通过，独立 Chat 均答 42。生产服务保持 STOPPED，回退包已登记。每分钟 1 次的客户限额按预期返回 429，隔离验收客户使用每分钟 6 次读取。下一步完成并发加载模型资产的业务回归。 [发行回执](evidence/serve-voice-consent-pagination-20261127/delivery.json)

rev578 已发行。模型重启和主网关切换到注册回退包后，官方 SDK 都能按原 ID 读回缓存寿命为 12h、30m 的父子轮次。原子代理续答得到 578，新轮次继承 12h，独立 Chat 返回 42。隔离实例使用已验的 8192 输入额度；4096 额度下的拒绝保留为反例。生产期望状态为 STOPPED，13 项受保护状态通过核对。 [发行回执](evidence/serve-agent-turn-cache-20261127/delivery.json)

设备已发行 rev576，生产期望状态为 STOPPED。两份由真实文件查询生成的 Responses 在模型重启和主网关故障切换后均可按原 ID 读回，输入附件引用与原回答一致。跨客户端、已删除文件和临时响应的读取均返回 404，两次恢复后的新 Chat 均答出 42。四次模型启动限于隔离验收，发行保留了 13 份客户与恢复记录。24 小时方案已预检，实跑由用户安排。 [发行回执](evidence/serve-request-defaults-20261127/delivery.json)

设备已发行 rev574，默认服务处于 STOPPED。主包和回退包均保留部署者的录音开关。网关切换与模型恢复后，两版 SDK 各自读回相同的 23 种事件，新 Chat 返回 42。默认关闭录音时，所有者和其他客户均收到 404。独立启用录音的托管实例恢复后，两版 SDK 读回与原件一致的 WAV，跨客户读取返回 404。首次误将关闭权限的 404 判为失败，原始回执已保留。 [发行回执](evidence/serve-sdk-method-matrix-20261127/delivery.json)

设备已发行 rev572。主包和回退包都通过两代 Node SDK 的受管恢复短验：故障前后的已存工具调用、答案、事件与续读结果一致，跨客户读取返回 404，新 Chat 返回 42。准入前 429／503 允许 SDK 重试，上游已收到写请求但应答丢失时入口返回禁止重试提示。首次遗漏 VAD 的 WebRTC 503 与独立补验均已保留。默认服务处于 STOPPED，24 小时长稳与 NVML 不可用冷启动仅准备了计划。 [发行回执](evidence/serve-inference-http-errors-20261127/delivery.json)

rev570 已发行 Node SDK 工具回填和流式响应的版本兼容。6.34.0 和 7.47.0 可读取同一调用；模型与网关故障后，断点、归属和真实工具续答通过校验。主包与回退包内的标准 OpenAPI 均已校验 12 个流式方法、190 次事件匹配和 5 条真实工具 HTTP 交换。发行时模型启动零次，13 份受保护状态通过复核。 [发行回执](evidence/serve-node-sdk-presentation-20261127/delivery.json)

rev568 已发行旧 SDK 函数参数结束事件的函数名兼容，并随两份服务包提供可独立核验的压缩窗口和程序工具读取器。2.8.1 和 3.55.1 在模型恢复与网关接管后均读回原调用、完整事件和断点后缀，工具回填再答实际查到的 566，独立 Chat 答 42。登记时模型启动零次，13 项受保护状态通过复核。 [发行回执](evidence/serve-program-sdk-reader-20261127/delivery.json)

rev566 已发行独立压缩窗口的消息 ID、摘要位置和历史工具决定回填修复。官方 Python SDK 2.33.0 和 3.55.1 可用原始窗口续答。两档容量、模型进程恢复与网关接管后，私有工具窗口均回答 560，三个视频窗口均回答 Blue，两张图像分别回答 Blue 和 Red，新回复 ID 互异，跨客户回填均被拒绝。新签发视频和图像窗口均已实测。24 小时计划已预检，留给用户执行。[发行记录](evidence/serve-compact-inline-media-20261127/delivery.json)

rev564 已发行 Responses MCP 拒绝结果的客户端兼容修复。批准调用只读取一次项目文档，拒绝调用保留完整错误。主、轻配置以及模型恢复和网关接管后，2.8.1 与 3.55.1 均能取回各自相同的实收正文、事件和游标后缀。两次托管故障后的独立 Chat 均返回 42，登记时模型启动零次，13 项客户和恢复状态摘要一致。[发行记录](evidence/serve-mcp-error-sdk-20261127/delivery.json)

rev562 已发行 Responses 缓存驻留字段的官方 SDK 兼容修复。2.8.1 与 3.55.1 可以交替创建并读取响应及事件历史；旧版使用连字符、当前版使用下划线。主轻配置、模型恢复和网关接管均完成真实发行记录查询及独立 Chat，登记时启动模型零次，13 项受保护状态保持一致。[发行记录](evidence/serve-response-cache-retention-20261127/delivery.json)

rev560 已发行双轨 QuickTime 视频的复制绘制模式。真实文件上传、相反层序的内联视频和删除源文件后的流式续问均已验证。主轻配置、模型故障和网关接管时均核对了原响应、首尾画面及逐片文本。原片首次拒答仍保留。登记时启动模型零次，13 份受保护状态已核对。[发行记录](evidence/serve-video-layer-composition-20261127/delivery.json)

rev558 已发行 ChatKit 中断消息重试修复。原用户输入尚未独立发布、上传文件已删除时，仍可从同一客户和线程的原快照恢复。主轻配置、模型退出和网关接管均验证了原取消记录、替换回答、两种客户端列表及独立 Chat。发行时启动模型零次，13 份受保护状态已核对。[发行记录](evidence/serve-chatkit-interrupted-retry-20261127/delivery.json)

rev556 已发行 QuickTime 定点轨道显示尺寸。含全画面裁剪的内联视频与无裁剪的上传文件取得相同画面；两类配置和两条托管故障路径均读回原响应，并在源文件已删除后继续回答视频内容。旧 v3 像素快照仍可回读。登记期间没有启动模型，13 份受保护状态通过核对。[发行记录](evidence/serve-video-track-grid-20261127/delivery.json)

rev554 已发行依赖前置结果的程序工具调用修复。同一父程序可保留两条历史分支，并按原调用查询第三份真实发行记录；重复续答会复用同一子调用 ID。主、轻配置和两条故障恢复路径均通过。登记时服务 STOPPED，13 份受保护记录保持一致。[发行记录](evidence/serve-program-forks-20261126/delivery.json)

rev552 已发行标准 shell 的客户端本地执行协议。原程序收到与历史不同的真实命令结果后，主、轻配置及两条托管恢复路径均答出 exit=0 count=2，旧响应和输入页逐字节可读。登记时服务为 STOPPED，13 份受保护状态一致。[发行记录](evidence/serve-shell-history-20261126/delivery.json)

rev550 已发行客户端补丁工具。主、轻配置与两条托管故障路径都能按原 ID 读回直接调用和程序调用的四个响应、两份输入页。原程序在恢复后能重新接收实际 ENOENT 并继续回答。停止状态下登记新包，13 份受保护状态通过核对。[发行记录](evidence/serve-client-patch-20261126/delivery.json)

rev548 已发行本地 shell 工具的客户端调用、流事件和结果回填。模型恢复和主网关故障切换后，原响应与回填页可按原 ID 逐字节读回，新续答取回相同的架构名。历史选择器按官方格式显示。登记时模型启动为零，13 份受保护状态通过复核。按设备维护授权，jtop 和相机守护进程已停止并取消开机自启；清理后 NVML 正常采样，冷启动验收仍暂缓。[发行记录](evidence/serve-local-shell-20261126/delivery.json)

rev546 已发行 MCP 审批关联字段兼容。模型故障及网关切换回退包后仍按原 ID 读回 rev544 的批准与拒绝，响应与输入页保持相同字节。修改拒绝决定返回 409，跨客户端查询返回 404，独立 Chat 正常。登记时模型启动为零，13 份受保护状态通过复核。NVML 冷启动所需的相机与 jtop 维护窗口已由用户暂缓，两项服务继续运行。[发行记录](evidence/serve-mcp-approval-identifiers-20261126/delivery.json)

rev544 已发行会话创建和追加的原生压缩触发器。受控模型故障和网关接管后，原会话整页及密封项按同一 ID 读回，SHA-256 一致。仅凭密文续答得到 28617，另一把 Key 获得 404。登记时模型启动为零，13 份受保护状态通过复核。[发行记录](evidence/serve-conversation-compaction-20261126/delivery.json)

rev542 已发行多模态聊天历史读回。模型故障恢复及主网关故障切换到独立回退包后，原消息 ID、混排文本、图像顺序、视频时间和完整历史摘要一致；新请求识别出绿图，跨客户读取返回 404。发行时服务意图为 STOPPED，13 份受保护状态摘要一致。[发行记录](evidence/serve-stored-content-parts-20261126/delivery.json)

rev540 已发行显式空助手历史支持。模型恢复及主网关故障切至独立回退包后，原空消息 ID、工具调用 ID 和完整历史摘要均一致；两边新调用均从真实发布记录得到 13，另一客户读取为 404。默认服务保持 STOPPED，13 份受保护状态摘要一致。[发行记录](evidence/serve-null-assistant-history-20261126/delivery.json)

rev538 已发行资源压力降级修复。独立回退包在真实内核限流下完成主、轻、主三代 Chat；主包受控网关故障后，一次探测选中该回退包，原 Chat 和 Agent 摘要一致，真实工具回填后的回答为 13，新 Chat 回答 42。发布前后服务意图为 STOPPED，13 份受保护状态摘要一致。整机统一内存硬上限与冷启动组合仍待验。[发行记录](evidence/serve-reclaim-pressure-20261126/delivery.json)

rev536 已发行字典工具参数引用修复及四个可省略正文的更新入口。严格 Python 客户端按模型给出的版本读取两份真实发布记录，按原工具调用 ID 回填，流式得到受保护文件数 13。模型进程退出及网关故障切换至独立回退包后，原 Chat 和 Agent 的摘要一致，跨客户读取返回 404，独立 Chat 均答 42。发布保持 STOPPED，13 份客户与恢复状态摘要一致。[发行记录](evidence/serve-tool-map-references-20261126/delivery.json)

rev534 已发行非矩形 QuickDraw 视频区域。主、轻配置和两个独立恢复包均能在删除上传文件后续问原视频；故障接管后返回原响应相同正文，随后补答此前未披露的右下角黄色。每个包核对 9 个原始 GET、21 个与持久记录配对的 SDK 回答和其中 15 个流序列。两个配置以原响应 ID 交接，嵌套文档中的区域视频也能逐帧还原。发布时服务意图保持 STOPPED，13 份客户与恢复状态摘要一致。轨道尺寸一致性和多轨合成仍待实现。[发行记录](evidence/serve-video-regions-20261126/delivery.json)

rev532 已发行视频矩形裁剪和 Agent 失败事件的错误类别修复。自监护替换模型和主网关致命退出切至独立回退包后，原客户都能用原 ID 读到相同的回答，并从已删除源文件的冻结视频补答左下角颜色。两份封包的合同均通过 9 个原始 GET 正文及 21 个与原生持久化记录配对的严格 SDK 回答校验，其中 15 个回答核对了实际流事件序列。发行意图保持 STOPPED，13 份客户与恢复记录的哈希一致。后续继续处理非矩形区域、小数轨道尺寸和多轨合成。[发行记录](evidence/serve-video-clipping-20261126/delivery.json)

主、轻配置各启动一次模型，用时 48.449 和 47.551 秒。主配置只回答左上角红色即删除文件，轻配置用原 ID 读取了字节一致的回答，随后又识别出左下角蓝色和右侧黑色。原文件和另一客户均返回 404，两个封存资格可逐字节还原 rev530 前驱。三份实际 GET 通过官方和本地响应合同。下一步运行模型替换与独立回退包接管。[配置回执](evidence/serve-video-clipping-20261126/profiles.json)

主配置只要求模型回答视频左上角颜色，然后删除上传文件。轻配置须用原响应 ID 读取字节一致的资源，并补答原答案未披露的左下角颜色；原文件和其他客户均须读到 404。两侧另外验证互补裁剪、流式终态和普通 Chat。十项 CPU 正反例及源码清单检查通过，下一步运行两个配置。

裁剪视频已通过一次真实 TLS 短验，用时 42.948 秒。上传视频只保留左半幅，模型读到左侧红、蓝和右侧黑色；另一段同码流内联视频只保留右半幅，流式回答读到右侧绿、黄和左侧黑色。删除原文件后按原回答续问，仍读到第一段的颜色。两份冻结快照的全部 PNG 已与独立像素遮罩逐点核对。输入计数 1018 与生成用量一致，另一客户读取为 404，错误区域返回 400，独立 Chat 答 42。下一步验证主、轻配置与独立封包接管。[业务回执](evidence/serve-video-clipping-20261126/business.json)

旧解码器对五个含相同 H.264 像素的 QuickTime 对照文件返回相同画面，即使影片或轨道只允许显示左上角。候选在轨道和影片各自的坐标系应用矩形裁剪，保留原画布及时间，遮挡区输出黑色。14 个原生解码对照及 31 项 CPU 回归通过，覆盖逐像素结果、轨道尺寸、投影、预算和历史快照。真实 HTTP、封包尚待验收；非矩形区域、分数轨道尺寸与多轨合成仍待实现。[CPU 回执](evidence/serve-video-clipping-20261126/cpu.json)

rev530 已发行 Responses 失败分类、取消流序号和旧 Beta 工具输出修复。分别终止模型并触发主网关致命退出后，严格客户端均用原 ID 和游标读回相同的失败正文与终态，跨客户访问为 404，独立 Chat 答 42。主包与回退包各用同一组 36 份实际回包及终态校验封包合同。默认意图保持 STOPPED，发行启动模型 0 次，13 份客户与恢复记录保持完整。[发行与回退记录](evidence/serve-responses-errors-20261126/delivery.json)

主、轻配置各启动一次模型，分别用时 41.343 和 42.445 秒。轻配置用主配置的响应 ID 从最后的正文增量续读，取回同一失败终态；完整资源与终态摘要均相同，其他客户读取为 404。两侧又分别在真实生成中取消独立请求。12 份正文及终态逐项通过官方 HTTP 和项目合同校验，两份新资格均能逐字节重建 rev528 前驱。下一步验证独立封包的模型退出和主网关故障接管。[配置回执](evidence/serve-responses-errors-20261126/profiles.json)

主、轻配置验收驱动已接入历史 Beta 故障与前台实时取消。轻配置将使用主配置的响应 ID 和游标重读正文与终态，同时核对两个摘要及跨客户 404。八项针对性 CPU 检查通过，覆盖错误响应、错误游标、跨客户读取和重复使用旧 ID 等反例。设备验收与封包接管待运行。

真实 TLS 短验一次启动，用时 37.324 秒。Python 3.55.1 严格模式读取旧 Beta 故障、重复取消并从原游标续读，均返回 200。实际前台生成取消后，已编号的正文增量全部送达，最后一个事件为 response.failed。三个响应正文和两个解码后的失败终态均通过官方 HTTP 及本地合同校验。其他客户读取得到 404；原会话续答和独立 Chat 均回答 42。下一步验证主、轻配置接续以及主包与回退包恢复。[验收记录](evidence/serve-responses-errors-20261126/business.json)

真实生成的取消流已连续送达序号 0 至 9，后续 Chat 回答 42。对同次验收的五份真实返回逐一校验时，旧 Beta 子 Agent 结果的查询、重复取消和续读均缺少 HTTP 必填的 logprobs 数组。候选为无评分的输出返回空数组，同时保留已有评分和输入历史格式。十项原生定向检查通过，原始三份不合规回包的摘要已留存。下一步用修复后的程序重验真实 TLS 回包。[验收记录](evidence/serve-responses-errors-20261126/beta-result.json)

rev528 已发行 Evals 取消的旧版 SDK 路径，以及托管验收读取器的历史记录兼容修复。模型被替换和独立回退包接管后，两代 Python SDK 均可用原 ID 复查取消结果，跨客户返回 404。主、备包各验证同一组 15 个真实响应，正文同时满足当前官方取消响应合同。发布时服务保持 STOPPED，13 份受保护记录保持一致。[发行回执](evidence/serve-sdk-routes-20261126/delivery.json)

真实前台生成在显式取消时出现流缺帧。客户端在序号 7 后直接收到序号 9 的失败终态，持久日志中序号 8 是已生成的正文增量。候选只在接收方仍可写时发送已编号的当前事件，然后结束生成；背压和关闭仍中止写入。两次真实失败记录保留。九项原生定向用例通过，含显式取消、请求超时、慢读者和关闭。Node 另外验证了真实 CPU 进程崩溃恢复及正常后台取消，下一步复验真实 TLS 序号和持续服务。[失败现场与 CPU 复验](evidence/serve-responses-errors-20261126/sequence.json)

Responses 失败资源现按官方固定枚举返回 error.code，原始故障名保存在 error.type。旧程序的实时输出及持久读取两个用例均复现缺陷；候选九项原生检查通过。同一份五事件失败流经三版 Python SDK 默认及严格模式解析，部分工具参数保持未完成。旧记录的读取、续流、跨客户隔离与原字节保留均有 CPU 回归。下一步验证实际 TLS 取消、故障记录重读和独立新业务。[验证回执](evidence/serve-responses-errors-20261126/cpu.json)

补齐 Assistants Runs 的 Python 流式兼容记录。三代 SDK 的默认和严格模式均读回原 Node TLS 验收的 22 个事件，保留工具 ID、参数、回填输出和最终正文。回填订阅的步骤汇总只包含本订阅创建的步骤，原工具的完成事件可单独读取。[SDK 兼容矩阵](SDK_STREAM_COMPATIBILITY.md)

主、轻配置均以 Python 2.8.1 经历史路径取消真实运行，再以 3.55.1 的标准路径复查。轻配置对主配置原运行重复取消，完整响应经报告 URL 原点归一化后摘要一致，跨客户访问为 404。两侧各启动一次模型。接续测试已绑定两份资格记录，下一步验证托管模型退出和独立回退包接管。[配置回执](evidence/serve-sdk-routes-20261126/profiles.json)

真实 TLS 取消出现 409，但磁盘上的 Run 已是 canceled，采样子任务也已释放。相同 Run 的四个并发取消客户端在旧实现上复现失败。两个取消入口现对已知的版本冲突重新读取所属客户和最新状态，再返回结果。五项相关 CPU 用例连续三轮通过，接下来复验主、轻配置和故障接管。[回归记录](evidence/serve-sdk-routes-20261126/cancellation-race.json)

托管验收读取器原先拒绝了 9 组真实资格记录，涉及保险库、工作区、工具会话、子代理和两代视觉配置。候选让资格签发和读取共用标签映射；原始格式、注册清单、双配置摘要及旧 Beta 例外仍逐项验证。9 组原记录均从公共托管验收入口读回，覆盖 18 份配置记录。3,074 组格式组合与旧实现差分，唯一新增放行组合是本轮 Evals 取消交接。13 项 CPU 测试通过，下一步用合并后程序验证取消状态跨配置恢复。[资格来源回执](evidence/serve-sdk-routes-20261126/profile-source.json)

原生 TLS 短验中，Python 2.8.1 已通过历史 POST 路径取消真实的模型评估任务。Python 3.55.1 读取同一运行 ID，并用标准 /cancel 路径重复取消，均返回 200 和 canceled。另一客户读取和取消均为 404，异常取消体为 400，独立 Chat 返回 42。一次模型启动，默认服务身份保持一致。此项已完成候选业务验收，发行待集成。[HTTP 记录](evidence/serve-sdk-routes-20261126/business.json)

冻结范围内的 231 个方法已逐项调用官方客户端并在本地传输层记录动词、路径及 beta 选择器。Python 3.42.1、3.55.1 和 Node 7.47.0 各自 231 项一致。Python 2.8.1 有 123 项一致、107 项缺少对应的类型化入口，另有一项使用历史 Eval Run 取消路径。候选将历史 POST 复用现有取消权限、控制通道、持久状态和任务释放逻辑。旧版回归失败，候选四项原生 CPU 用例、两项前置路由检查和 40 项清单变异检查通过。真实 SDK 经原生 TLS 的取消和复查待验。[测试记录](evidence/serve-sdk-routes-20261126/cpu.json)
rev526 已发行视频帧和省略类型的图像输入修复。160×160 两帧首次验收触发 cuBLASLt 工作区对齐错误，修复后视频回答绿色，流式图像回答蓝色，真实 H.264 文件末帧回答蓝色。模型退出和主网关故障切换后，原客户可按同一 ID 读回原结果，另一客户得到 404。主、备包各通过 3 条请求、3 条响应及 27 条持久事件的合同校验。发布保持 STOPPED，13 份受保护记录摘要一致。[发行回执](evidence/serve-visual-frame-parts-20261126/delivery.json)

主、轻配置各经原生 TLS 读出绿色视频帧、流式蓝色图像和 H.264 的蓝色末帧，分别耗时 41.487 和 37.636 秒。轻配置保留主配置的原视频响应 ID 和内容，另一客户读取为 404。两侧独立 Chat 均答 42。两份新资格记录均能还原 rev524 对应的前驱，下一步在托管包验证进程替换和网关回退。[配置回执](evidence/serve-visual-frame-parts-20261126/profiles.json)

实际 Chat 的两帧绿色视频得到绿色回答，省略类型的蓝色图像经流式返回蓝色。原生 TLS 下，Node SDK 从六秒红转蓝 H.264 视频读出末段蓝色并保存为 output_text。三个版本的 Python SDK 均从同一响应 ID 读回原文，其他客户均收到 404。2.8.1 的私有严格模式拒绝 prompt_cache_retention 的 in_memory 值，两版 3.x 的严格模式均通过。仓库视觉示例也经主配置的原生 TLS 回答绿色，输入 token 数与预检相同。本次启动一次模型，耗时 39.342 秒，独立 Chat 回答 42。待验托管配置交接与交付。[验收回执](evidence/serve-visual-frame-parts-20261126/business.json)

两帧 160×160 视频的首个真实 Chat 收到 503。源视频形状的 100 个 patch 让旧 cuBLASLt 临时区偏离 256 字节边界 128 字节。同一块显存、同一批六种 GEMM 只换对齐地址，六项从 INVALID_VALUE 变为成功；原本已对齐的 256 patch 对照全部成功。候选按同一公式分配和使用临时区，保留设备保护并记录前向阶段错误。下一步原样复验视频请求。[对齐与失败记录](evidence/serve-visual-frame-parts-20261126/workspace.json)

仓库中的视觉示例客户端曾在读取能力后拒绝已启用媒体的主配置，OpenAPI 也误写为必须关闭 MTP。现按 runtime.media_enabled 进入预检；单槽服务可加载文本草稿，含视觉 token 的请求使用主模型逐步解码。已从主、轻配置的真实能力记录核对两个模式。12 项 CPU 检查通过，公开合同已同步生成。下一步用该示例经原生 TLS 请求图像。[核验记录](evidence/serve-visual-frame-parts-20261126/client-discovery.json)

复查发现此前的 video_url 用例直接调用渲染器，绕过了 Chat 对该输入的拒绝。真实入口按 image_url 和 video_frames 内容字段接收媒体，type 可省略。候选依照相同字段生成普通视觉回答的提示；新用例经过公开请求校验及媒体准备，检查有类型和无类型的图像与视频、原始模式、工具和 JSON。旧程序在该用例失败，候选 8 项原生用例及 40 项来源变异检查通过。下一步对真实视频帧和 H.264 文件做原生 TLS 短验。[CPU 回执](evidence/serve-visual-frame-parts-20261126/cpu.json)
rev524 已发行普通图像回答与可空 user 字段修复。托管模型退出及主网关切换后，原来的两条图像回答和一条拒答均可按 ID 取回，另一客户读取三项均为 404。新图像请求仍得到 Blue 和 Green，应拒答的请求保留 refusal，独立 Chat 答 42。两套包各自的公开合同都通过了 9 条请求、9 条响应和 114 条已保存事件的校验。发布时保持 STOPPED，13 份受保护记录摘要一致。视频帧与省略类型的媒体另行跟踪。[发行回执](evidence/serve-visual-answer-encoding-20261126/delivery.json)

主、轻配置分别从原生 TLS 取得 Blue 和 Green，并保留真实拒答。轻配置按原 ID 读回主配置两条普通视觉回答和一条拒答，逐项相同；另一客户读这三项均收到 404。两套配置还分别拒绝了数值 user，独立 Chat 均返回 42。两套配置各启动一次，耗时 66.997 秒和 62.549 秒。首轮主配置 SDK 已通过，但验收器仍要求旧模板摘要而报错；修正后核对了实际新模板及其余全部声明。下一步验证托管包故障接手。[配置回执](evidence/serve-visual-answer-encoding-20261126/profiles.json)

Responses 已在候选中接受官方 HTTP 合同允许的 user:null。省略和显式 null 产生相同的生成请求与执行选项，原请求仍可区分两者。原生 TLS 下，stable 和 beta 客户端都成功生成并取回图像回答，保留独立的 safety_identifier，跨客户读取均为 404。两个入口传入数值 user 均先返回 400 并定位到该字段。7 项原生、5 项协议检查通过，单次 GPU 启动用时 61.657 秒。默认包为 rev522，下一步检验候选的托管交接。[回执](evidence/serve-visual-answer-encoding-20261126/nullable-user.json)

普通视觉回答已通过真实 SDK 验证。相同蓝图在已发行程序中给出正确描述却被标成 refusal，候选通过原生 TLS 返回单词 Blue；另一张绿图通过 beta SSE 返回单词 Green。两者作为 output_text 保存、取回，跨客户均返回 404。要求披露测试标记的带图请求仍给出 refusal，独立 Chat 答 42。短验启动一次模型，耗时 61.189 秒。下一步验证托管包交接。[业务回执](evidence/serve-visual-answer-encoding-20261126/business.json)

普通视觉回答曾把正确的蓝色描述发成 refusal。候选在已解析的图像和视频请求中为普通文本补充输出说明。工具、结构化格式和原始输出沿用原模板。原有非视觉用例及拒答分片、边界、来源检查共 8 项通过，新增用例在旧程序上失败；来源核验的 40 项变异检查通过。下一步以两张不同颜色的图像、真实拒答和独立 Chat 检验模型输出。[CPU 回执](evidence/serve-visual-answer-encoding-20261126/cpu.json)

rev522 已发行 Responses 图像上下文控制、Speech 响应媒体协商和启动内存恢复。模型退出与主网关异常后，客户都能按原 ID 读回图像判断和 Opus 文件，摘要一致，跨客户读取均返回 404。替换后再次识别蓝色，压缩节省 528 个输入 tokens，独立 Chat 返回 42。真实主网关故障触发一次设备探测并切换到已登记的回退包。发布时保持 STOPPED，13 份客户与恢复记录完整。普通图像回答误标为 refusal 的原始失败仍待修复。[发行及恢复回执](evidence/serve-image-speech-recovery-20261126/delivery.json)

主配置使用完整图像识别蓝色，以 audio/opus 合成并保存客户文件。轻配置按原回答和文件 ID 读回相同音频，启用图像上下文压缩后输入从 1078 降至 550 tokens，又按 SDK 默认类型合成语音。两次独立 Chat 都回答 42，跨客户读取均返回 404。两套配置各启动一次，分别耗时 69.420 秒和 50.124 秒。两份 v66 资格记录可逐字节还原已发行的 v65 前驱，53 项针对性 CPU 检查通过。集成构建的内存拒绝退出码及真实监督器的等待、恢复也已验证。默认仍为 rev520，下一步检验托管包接手与发布。[配置交接](evidence/serve-image-speech-recovery-20261126/profiles.json) · [集成短验](evidence/serve-image-speech-recovery-20261126/combined.json)

语音合成已对官方 SDK 默认的 application/octet-stream 和显式 audio/opus 返回协商后的类型。audio/* 客户仍取得 audio/ogg，显式 SSE 收到音频增量与终态。四条原生 TLS 响应均由独立解码器识别为单声道 Opus 并解出非静默波形；不匹配和非法权重分别返回 406、400。首次真实请求暴露写出层漏列 audio/opus，已修复并保留 409 回执。可选托管 nginx 已能转发 Accept。第二次驱动在六个 HTTP 请求通过后遇到本机 FFmpeg 缺少裸 PCM 复用器，直接从保留字节解码为 WAV 完成校验，额外模型启动 0 次。下一步为整包交接。[语音回执](evidence/serve-speech-media-20261126/business.json)

同一张 896×896 蓝色图片经官方 SDK、原生 TLS 分别走 stable 和 beta Responses。六选一的结构化结果都为 blue；启用上下文压缩后输入从 1078 降为 550 tokens，两边 compact 均保留原图，跨客户读取均返回 404。普通回答在 16 tokens 截断，给到 96 后用 25 tokens 完成，但正文仍被标为 refusal。两条普通结果均保留为质量失败；尚待整包交接。[业务回执](evidence/serve-responses-image-context-20261126/business.json)

rev520 已发行 Agent 会话的结构化输出、缓存寿命和失败回合恢复。用官方 SDK 提交只要求整数的 schema，模型退出和主网关切换后，均沿用原会话、回合和条目 ID，读回发行号 518，下一回合答 42。原始失败回合字节一致，其他客户读取均返回 404。首次替换模型在统一内存低于启动门槛时退出，失败记录保留。发布核对 13 份受保护记录，生产期望为 STOPPED，发布时模型启动 0 次。24 小时运行计划已预检，由用户实跑。设备真实失能冷启动待维护窗口。[发行及恢复回执](evidence/serve-agent-structured-format-20261126/delivery.json)

真实 q4t 进程在读取模型元数据前因内存门槛拒绝启动。独立调用退出 1，托管调用有无观察器均退出 75，非法参数退出 2。生产控制器读取了匹配该进程身份的原生门槛报文。四次调用合计加载模型 0 次；首次驱动因工作目录错误在调用候选前退出。下一步验证整包托管恢复并安排发行。[CLI 回执](evidence/serve-managed-startup-memory-20261126/cli.json)

托管故障演练中，第一次进程被杀、第二次启动内存不足被赋予同一未知故障指纹，触发永久隔离。候选用原生进程退出状态区分内存准入拒绝，并在私有通道传递该代实测的内存门槛。CPU 端到端演练中，监督器在第二代等待容量回升，第三代恢复就绪。首次未知故障和两次重启计数完整保留。11 项原生用例、89 项 Python 用例及 1 项监督器端到端用例通过。下一步核对真实二进制的退出状态、原生报文和发行接手。[内存故障与 CPU 验证](evidence/serve-managed-startup-memory-20261126/cpu.json)

Agents 的结构化输出格式只有 type 和 schema。原版本把该配置直接交给 Responses，合法请求会因缺少 text.format.name 失败。现由内部适配器命名并开启严格校验。官方 SDK 通过原生 TLS 收到整数 518 与 42，持久配置保留客户原始 schema，后端两回合均实际启用 strict。模型此前两次对普通发行号查询拒答，保留质量失败。用同一 107-token 请求做两次独立启动，贪心和固定种子采样的正文、逐 token 概率及用量各自相同，均得到 518。 默认仍为 rev518，下一步验证修订包的配置和托管交接。[业务与对照记录](evidence/serve-agent-structured-format-20261126/business.json)

第一次托管短验留下了真实的拒答格式错误。修复后，失败回合保留原错误，Agent 会话返回 idle，下一回合继承原用户输入和缓存寿命，并在模型历史中标明前一回合已失败。首次复放有两个连续用户输入，模型在拒答字段返回了上一题的发行号；增加回合边界后，SDK 从同一失败记录恢复，后续算术题和独立 Chat 均答 42，原失败记录逐字节一致，跨客户读取为 404。仅对三种模型输出格式错误应用此规则，依赖和运行时错误继续走原故障路径。 当前默认仍是 rev518，接续修订版的配置交接及托管恢复。[复放回执](evidence/serve-agent-turn-output-recovery-20261126/business.json)

Agent 会话创建支持按连接选择 SSE 增量填充。创建和更新支持 30 分钟或 12 小时的提示缓存寿命，清除后新回合恢复模型默认值。真实原生 TLS 连续三回合的持久 Responses 请求依次为 12h、30m、未指定，生效值为 12h、30m、30m。CPU 用例验证了工具回填沿用原回合的设置及 12 小时缓存写入计划。候选在两个 Agent 方法上补齐了官方顶层请求字段，当前 77 个可比较 JSON 方法仍有 5 个方法存在字段差异。 默认 rev518，发行和配置交接待完成。[短验回执](evidence/serve-agent-session-controls-20261126/business.json)

流式审核组件已随 rev518 发行。模型进程发生故障、主网关切到独立回退包后，新会话均以故障前的线程和条目 ID 读回“待复核”，只更新审核子组件，浏览器与管理 SDK 同时读到“已复核”。两条路径上，另一用户或另一客户均无权读取，恢复后的独立 Chat 均答 42。发布核对 13 份受保护记录，生产期望仍为 STOPPED，发布时模型启动 0 次。24 小时计划已预检，实跑由用户安排；设备真实失能冷启动仍待维护窗口。[发行及恢复回执](evidence/serve-chatkit-widget-stream-20261126/delivery.json)

图片附件已随 rev516 发行。模型进程退出和主网关切到独立回退包后，新会话都从原线程读回已删除源图的缩略图，并按故障前的文件 ID 取回相同的 PNG 字节。跨客户和同客户另一用户的历史读取均返回 404，恢复后的独立 Chat 均答 42。发布时生产期望状态为 STOPPED，模型启动 0 次，13 份受保护记录摘要一致。源包、回退包及 24 小时计划均已校验。长稳实跑由用户安排，设备失能冷启动待维护窗口；此前的识色拒答和算术错答继续保留在质量记录中。[发行及恢复回执](evidence/serve-chatkit-image-attachments-20261126/delivery.json)

主、轻配置各启动一次，分别用时 39.142 和 35.349 秒。两端都用新会话读回了已删除源文件的 JPEG 历史，浏览器与管理接口返回同一份 PNG。主配置新上传的 PNG 在轻配置中按同一文件 ID 逐字节读回，删除后返回 404。跨客户和同客户另一用户的读取均为 404，两端独立 Chat 均答 42。两个配置均重建了 rev514 前驱资格。下一步验证托管模型替换和主网关回退。[跨配置验收回执](evidence/serve-chatkit-image-attachments-20261126/profiles.json)

两阶段图片上传的第一次回执现在提供独立只读地址。Chromium 丢弃 PUT 回包后，用原地址显示 64 × 32 图片，8,192 个 RGBA 字节全部一致；上传前和删除后为 404，撤销或实际过期后为 401。补验还定位并修复了上传时编解码器失能导致后续预览持续 503 的问题。15 项原生检查、5 项合同检查及原生与可选 nginx 路由检查均通过。最终 HTTPS 短验启动一次，用时 37.969 秒。默认仍为 rev514，下一步验收主、轻配置与托管恢复。[浏览器验收回执](evidence/serve-chatkit-image-attachments-20261126/reserved-previews.json)

ChatKit 候选将图像附件以原文件 ID 和 detail=auto 送入视觉模型，删除源文件后重试继续读取同一个快照。直接上传红色 PNG、两阶段上传蓝色 JPEG 的一次原生 HTTPS 短验中，首次和重试共四次全部答对。配对实测中，两个快照都与原图逐字节一致，红图重试出现一次拒答，另三次答对；更早一次红图首问也被拒答。相同贪心设置下，两种 6×7 问法在视觉请求前后均分别得到 49 和 42。原失败保留。5 项 CPU 回归通过，涵盖原图进入像素处理、旧历史、权限和标准输入校验。当前默认仍是 rev514。浏览器图片预览的后续验收见本页顶部。[业务与快照回执](evidence/serve-chatkit-image-attachments-20261126/business.json)

默认发行已由 rev512 更新至 rev514。模型进程退出和主网关切换到独立回退包后，新签发的会话均读回原有六条历史记录及公开摘要，并用原工具调用 ID 回填项目资料，答出 512。两种越权读取均为 404，重复回填为 409，独立 Chat 均答 42。发行包合同复核了 59 个真实流事件及三页历史。发布时生产期望状态为 STOPPED，启动模型 0 次，13 份受保护记录摘要一致。24 小时长稳待用户实跑，设备失能冷启动待维护窗口。[发行回执](evidence/serve-chatkit-reasoning-workflow-20261126/delivery.json)

主配置用新会话读回六个真实历史条目，其中一份公开摘要与先前 HTTPS 记录逐字一致。随后发起新的项目查询并留下待回填工具。轻配置切换后读到同一调用 ID，回填当前发行记录后回答 512。跨客户和同客户的另一用户均收到 404，重复回填返回 409。两个容量各启动一次，分别用时 46.032 和 43.337 秒。两份恢复配置记录均能还原 rev512 前驱，默认包仍为 rev512，下一步验证进程替换和网关回退。[配置切换回执](evidence/serve-chatkit-reasoning-workflow-20261126/profiles.json)

ChatKit 候选已在原生 HTTPS 返回新生成的公开推理摘要。59 个流式事件和 3 页历史通过合同校验，管理 SDK 读到了相同的摘要。摘要模型拒答后，客户仍能回填工具结果。最终短验回答发行号 510，独立 Chat 答 42，两种越权读取均返回 404。另一次相同工具结果得到错误答案 5，已保留。20 项定向 CPU 检查通过，历史回放的 117 个工作流事件与上游一致。驱动在停止进程后检查端口时报错，独立复核确认三个监听端口、子进程和租约均已释放。当前默认为 rev512，候选待跨配置和托管恢复验证。[业务回执](evidence/serve-chatkit-reasoning-workflow-20261126/business.json)

默认版本已从 rev510 更新至 rev512，期望状态为 STOPPED。生成流保留引用，客户端取消后原作业结束，线程保存服务端已生成的非空部分。在模型进程替换和主网关回退的真实短验中，重新签发的会话均从原线程读回中断回答与项目附件，续问发行号得到 510，独立 Chat 均答 42。使用实际发行包的合同复核了 469 个 HTTPS 事件和两份历史页。发布时启动模型 0 次，13 份受保护状态保持原摘要。24 小时长稳待用户实跑，设备失能冷启动待维护窗口。[发行回执](evidence/serve-chatkit-generation-stream-20261125/delivery.json)

相同引擎已复核搜索引用、流内错误及取消。两种容量使用同一附件与中断的原线程续聊；当前阶段为跨配置验收通过，待托管恢复和可回退发布。[回执](evidence/serve-chatkit-generation-stream-20261125/profiles.json)

普通浏览器生成在断开后取消原作业，部分回答可由同一用户续签后读回并继续提问。已完成定向 CPU 与真实 HTTPS 短验，等待与引用投影一起做跨配置交付。[断开验收回执](evidence/serve-chatkit-generation-stream-20261125/cancellation.json)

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

从已删除的历史 Responses 记录重放输入后，模型仍答 157 并得 1 分。订阅者通过官方 SDK 验签成功、失败、取消三类 Evals 通知，均只收到运行 ID；独立客户答 42。补验 39.891 秒，一次模型启动。历史 Chat 来源沿用首轮成功证据。任务表同步了 rev478 的实际发行、长稳预检身份和 Evals 余项，候选仍待发行。[设备与主机回执](evidence/serve-evals-20261125/stored-sources.json)

Evals 的七种运行及逐条结果操作已用官方 SDK 经原生 TLS 验证。重开首次测试的对象库后，原运行和两条结果 ID 可读，用户已删的文件返回 404。模型此前从范围决定读出的 157 得 1 分，故意把 88 写成 89 得 0 分。SDK 无正文取消成功，跨项目与跨运行访问返回 404，独立客户答 42。补验一次启动用时 35.954 秒，租约已释放。当前候选声明 215/231 项方法；模型采样来源、其余评分器及新包发行继续推进。[设备回执](evidence/serve-evals-20261125/runs.json)

Evals 定义的创建、查询、更新、分页和删除通过官方 Node SDK 7.47.0 的本机 HTTP 验收。五份原始响应符合冻结规范；创建返回 201，跨项目和删除后读取返回 404。另有三项 CPU 用例验证持久化重开、按真实更新时间排序、游标隔离与输入错误。候选在 231 项范围内方法中有 208 项成功状态声明。运行、取消、逐条结果及真实业务验收继续推进。[CPU 与协议回执](evidence/serve-evals-20261125/definitions.json)

rev478 已发行 ChatKit 的会话、线程、文档直传和客户端工具回填。受监护进程退出恢复用时 128.672 秒，主包故障后独立回退包接管用时 216.932 秒。两次均在上传源删除后，以同一用户新签发的会话找回原线程、附件和调用，核对模型此前从文档读出的 157，模型最终答 157，独立客户答 42。首次发布驱动在准备状态 rev477 超时，使用原请求完成恢复。发布保留 13 份客户与恢复记录，模型启动零次，服务处于 STOPPED。范围内 231 项方法已有 203 项声明了对应的成功状态，28 项仍缺声明。24 小时计划已通过本机预检，实跑由用户负责。下一步补齐 Evals 的定义、运行和逐条结果。[发行与长稳交接](evidence/serve-chatkit-20261125/delivery.json)

ChatKit 主配置从真实附件读取 157 并发起核对调用。删除源文件后，轻配置以同一用户的新会话接手同一线程，核对原参数并提交结果，模型答 157，独立客户答 42。其他用户访问返回 404，重复回填返回 409。主、轻配置各启动一次，用时 41.19 秒和 36.193 秒。两份 v44 记录还原了已发行的 v43。首次工作流只确认访问权限，模型再次要求确认，原错误答案和同一文档快照的证据已保留。下一步验证受监护进程退出及独立包接管。[设备回执](evidence/serve-chatkit-20261125/profiles.json)

ChatKit 文档直传在原生 TLS 上完成验收。模型从 830 字节的真实项目范围记录读出 157，删除源文件后，在同一线程再答 157。其他用户访问返回 404，撤销后返回 401，上传关闭返回 403，名额用尽返回 409。删除后可再次上传，独立客户答 42。真实 SDK 线程历史通过官方 schema。修复了网关传输文件时将会话凭据当成项目密钥复核的问题。13 项 CPU 检查通过，本轮一次模型启动耗时 38.519 秒。默认仍为 rev476，继续处理浏览器操作和发行恢复。[原始回执](evidence/serve-chatkit-20261125/attachments.json)

ChatKit 候选通过原生 TLS 和官方 Node SDK 7.47.0 的六项管理操作。模型请求查询发行回执，浏览器回填后，模型连续两轮答出 476，持久线程保留五项记录，流式文本与最终回答一致。其他用户与其他项目读取得到 404，撤销后的凭据得到 401，重复回填得到 409。独立 Chat 答出 42。单次模型启动用时 37.868 秒，7 份原始响应通过官方 schema，9 项 CPU 检查通过。首轮业务断言通过后，证据驱动读取官方规范超出元数据大小限制，原轮保留为失败。当前默认仍为 rev476。继续补齐附件、更多客户端操作和发行恢复。[业务回执](evidence/serve-chatkit-20261125/business.json)

rev476 已登记异步托管环境准备主包和独立回退包。受监护进程退出恢复用时 128.251 秒，主包故障接管用时 208.697 秒。两次均在删除两份上传源后找回同一工作区、原工具调用和回合，并下载原发行回执的全部 9,937 字节。两个恢复后的模型均答出 474，独立 Chat 答 42，跨客户读取返回 404。发布启动模型零次，保留 13 份客户和恢复记录，服务保持 STOPPED。首轮发布后置检查因并行 CPU 用例触发租约 ENV_ABORT，保留原现场后在新租约核验了同一笔已提交事务。24 小时计划通过本地预检，实跑由用户安排。继续补齐 ChatKit 会话、线程与其余推理和应用接口。[发行与长稳交接](evidence/serve-webhooks-20261124/preparation-delivery.json)

主配置通过原生 TLS 接受两个文件的异步准备，删除两份上传源后留下原客户端工具调用。轻配置接手同一回合，回填工具结果并答出 474，下载的 9,937 字节与原发行回执逐字节相同。两组均拒绝其他客户读取，独立 Chat 答 42。主、轻配置各启动一次，分别用时 41.784 秒和 37.249 秒。两份 v43 容量记录分别重建了已发行的 v42，两代四份真实配置均通过 schema。默认仍为 rev474，继续受监护恢复和独立回退包验收。[真实交接记录](evidence/serve-webhooks-20261124/preparation-profiles.json)

多文件托管预热已完成两组原生 TLS 短验。会话在 pending 时接入，删掉上传源后收到 ready、connected，模型答 42，并下载到原发行回执的全部 9,937 字节。另一会话收到带错误码的 failed，独立客户仍答 42。最终候选又验证两个客户同时使用同名幂等键、删除各自的源文件，均得到各自的工作区，跨客户读取返回 404。两次分别启动一次模型，用时 37.938 秒和 42.925 秒；9 份载荷通过官方 schema。32 项 CPU 检查覆盖对象进程重开、轮流准入、期限与损坏来源。默认仍为 rev474。下一步验证主轻容量、独立包恢复并登记发行。[业务回执](evidence/serve-webhooks-20261124/pending-environment.json)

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

Chromium 148 已按官方示例使用短期翻译凭据和初始 SDP，通过 WebRTC 发送中文录音并从远端音轨录下英文。浏览器收到 303 个 RTP 包，独立 ASR 与字幕逐字一致。22 个 SCTP 事件经两份合同校验；两次凭据错用均为 401，另一客户 Chat 答 42。首次验收器缺少播放元素，CPU 定位后复验成功，一次启动用时 71.103 秒。默认仍为 rev466；下一步验证主、轻配置及整包恢复。[浏览器音轨回执](evidence/serve-realtime-translation-20261124/browser.json)

原生实时翻译已用官方 Node SDK 7.47.0 经 TLS 短验。中文录音“甚至出现交易几乎停滞的情况。”在客户端关闭前返回英文字幕和语音，5.52 秒输出音频的独立 ASR 与字幕逐字一致。两种凭据错用均返回 401。低额度客户先收到 tts_output_limit，再收到 1011 关闭码，另一个普通 Chat 答 42。成功轮启动一次，耗时 80.896 秒；176 个正常事件和 16 个低额度事件均通过两套合同校验。候选声明覆盖 179/231 个方法，默认 rev466 为 178/231。下一步验证浏览器 WebRTC 的实际媒体轨、主轻配置接手和封包恢复。[音频与错误帧回执](evidence/serve-realtime-translation-20261124/business.json)

rev466 已登记主包和独立回退包，生产期望状态为 STOPPED。两个隔离封包均从已删除源技能的挂载副本读出 464 并生成文件。模型被终止和网关致命退出后，均通过原 Responses ID 取回原文件，从同一自动容器生成 465，跨客户访问返回 404，独立 Chat 答 42。两项各启动两代模型；发布过程启动零次，13 份受保护记录保持原值。24 小时计划已预检，实跑交给用户。当前发行声明 178/231 项方法；其余 53 项及已声明接口的行为差距继续跟进。[恢复与发行回执](evidence/serve-code-interpreter-20261124/delivery.json)

主配置使用自动容器从 rev464 记录读取 464 并生成 version.txt，随后删除上传源。轻配置按原 Responses ID 取得同一自动容器和文件，执行 Python 从原文件计算 465 并下载 next.txt。两侧均验证跨客户 404、独立 Chat 42 和 WebRTC 关闭。GPU 查询 82 次全部正常，34 项迁移用例通过，10 项记录反例均被拒绝。两份 v38 容量记录可逐字节还原 v37。下一项验收封包后的进程恢复。[交接回执](evidence/serve-code-interpreter-20261124/profiles.json)

托管 Python 通过原生 TLS 和官方 Node SDK 7.47.0 短验。模型读取 rev464 发布记录，写出 selected.txt。Responses 的流式结果、GET 和重放一致；Assistants 使用自动工作区，Run 步骤记录实际代码和 stdout，消息所引 Files 副本下载得到 464，两种文件接口均对其他客户返回 404。独立 Chat 答 42。本次单启动 48.160 秒。已修复阶段事件未持久化和 GET 漏空 logprobs 数组，保留三次失败。当前跨调用保留文件；变量会话、绘图、科学包、受控网络与内存档位仍待实现。默认仍为 rev464。[业务回执](evidence/serve-code-interpreter-20261124/business.json)

默认发行已从 rev462 更新到 rev464，并登记独立回退包。模型被终止和网关致命退出后，监护进程均保留，原技能 ZIP、容器文件与待回填 Run 均可读回。两个场景均答出发布号 462，独立 Chat 答 42；各启动两代模型并清理。发布保持 STOPPED，13 份受保护记录逐字节一致。已发行的成功状态声明增至 178/231，余 53 项。24 小时计划通过预检，实跑由用户安排。下一项是从模型工具执行中读写授权的工作区。[发行与恢复回执](evidence/serve-skills-20261124/delivery.json)

主配置创建两版技能、复制 rev462 发布记录并删除源文件后，轻配置通过官方 SDK 以原 ID 取回两版 ZIP 和容器文件，跨客户访问均返回 404。轻配置接续同一个待回填 Run，返回发布号 462，累计输入 760 tokens，原预算为 2,048。两侧独立 Chat 各答 42，WebRTC 会话均正常关闭。两次短验分别用时 41.827 秒和 37.084 秒，33 项迁移用例通过，10 种篡改均被拒绝。v37 两份记录可逐字节还原 v36。下一步验收封包后的模型退出和网关故障恢复。[配置交接回执](evidence/serve-skills-20261124/profiles.json)

技能与版本的 11 项 HTTP 方法已通过官方 Node SDK 和原生 TLS 短验。上传真实 rev462 发布记录后，下载的 ZIP 可解压并逐字节还原原文；1,059,281 字节的第二版通过 ZIP 和跨块 Base64 两种读回校验。验证了默认版本、零长度页、分页游标、删除、跨客户隔离和独立 Chat 42，11 个 JSON 回包同时符合本地与固定版官方合同。15 项 CPU 用例覆盖容器绑定旧版本、源技能删除、存储重开及前代工作区迁移。首次 TLS 下载的 503 已保留并修复。成功轮启动一次，耗时 34.521 秒。PR #86 已合入 main，默认仍为 rev462。候选声明 178/231 项，余 53 项。下一步接入托管执行和跨配置接手。[验收回执](evidence/serve-skills-20261124/business.json)

原生容器及文件九种 HTTP 方法已用官方 SDK 经 TLS 验收。两个客户分属各自的工作区，源 Files 删除后仍能下载并校验发布记录 rev462，跨分块的 1,048,773 字节文件读回摘要一致。首次大文件上传在网关收到 413，已补齐文件流式准入并验证 JSON 继续遵守本身额度。16 个 JSON 回包通过发行声明和固定版官方规范校验，另验空页游标、删除回执与二进制内容，独立 Chat 答 42。18 项原生用例、合同与可选 nginx 专项通过，成功轮一次启动用时 34.63 秒。PR #84、#85 已合入主线；默认仍为 rev462。候选声明 167/231 个方法，余 64 项，技能挂载、托管执行和新候选发行继续推进。[验收回执](evidence/serve-containers-20261124/business.json)

Assistants 的累计提示预算已在实际模型执行前生效。原生 TLS 下，首条超限请求的实际用量为零；工具回填只结算已执行的 369 输入和 20 输出 tokens，回填后的超限步骤没有进入 prefill。附件检索在 640 上限内完成查询，当上限降至 520，查询在嵌入前被拒绝，计入输入由 521 降至 473。四个 Run 均返回 max_prompt_tokens，独立 Chat 答 42。16 项 CPU 用例、4 个终态和 22 个流式事件校验通过。一次实际启动耗时 50.583 秒。默认仍为 rev462，后续接续容器、托管代码执行与该修改的可回退发行。[验收回执](evidence/serve-assistants-20261124/prompt-budget.json)

默认发行由 rev460 更新至 rev462，保持 STOPPED，已登记可用的独立回退包。模型退出与网关异常后，待回填的工具调用均以原有 ID 恢复，提交发布记录后流式答出 460，独立 Chat 均答 42。两次成功短验各启动两代模型，发布未启动生产模型，13 份受保护记录逐字节一致。首次网关短验触发启动内存保护，另一次因本任务的 CPU 用例触发租约中止，均保留原记录。已发行接口的成功状态声明为 158/231，余 73 项。PR #81、#82 已合入主线。下一项是验证 Run 累计输入预算和托管工具；24 小时计划已预检，实跑由用户安排。[发行与恢复回执](evidence/serve-assistants-20261124/delivery.json)

主配置开启 MTP，经 TLS 留下实际模型请求的 get_release。轻配置关闭 MTP，从持久记录读回同一个 Assistant、Thread、Run、步骤和调用 ID，回填发布号后流式答出 460。两侧跨客户读取均为 404，独立 Chat 各答 42，WebRTC 会话均正常关闭。两次模型启动分别用时 40.503 和 35.2 秒，32 项迁移用例通过；两份 v36 记录可逐字节还原 rev460 前驱。下一步封包并验证模型、网关故障后的托管接手。[配置交接回执](evidence/serve-assistants-20261124/profiles.json)

Assistants Runs 的九项方法通过官方 SDK、原生 TLS 和真实模型短验。客户端工具和附件检索分别读出发布号 460，回填订阅收到工具步骤完成及正文增量。三种错误回填被拒绝，待工具运行可取消，跨客户访问返回 404，独立 Chat 答 42。一次启动 50.571 秒，逐条校验 36 个 JSON 响应和 22 个 SSE 事件；15 项原生、18 项 Python 及 1 项可选 nginx 检查通过。候选声明 158/231 个方法，尚余 73 个。后续验证主轻配置接手待回填的 Run、执行前提示预算及托管代码执行。[验收回执](evidence/serve-assistants-20261124/runs.json)

Threads 与 Messages 的九项方法通过官方 SDK 和原生 TLS。项目发布记录和运行意图两个附件均完成真实索引，检索分别得到 rev460 和 STOPPED。跨客户、跨会话读取及删除后的访问均返回 404。八项原生、十七项 Python 及一项可选 nginx 检查通过。一次模型启动用时 38.211 秒，逐项校验了 17 个成功 HTTP 响应。候选声明 149/231 项，剩余 82 项；下一组为 Runs、步骤、工具回填与恢复。[验收回执](evidence/serve-assistants-20261124/threads.json)

Assistants v2 的五项注册表操作已通过官方 Node SDK 和原生 TLS。客户端上传 rev460 发布记录，创建 Assistant 时同步创建向量库，真实索引完成后查到 460。另一客户读取 Assistant、绑定该文件及向量库均为 404。前后分页、更新、删除后读取、超限与独立 Chat 均通过。单次模型启动耗时 38.778 秒，6 项原生、18 项 Python 及 1 项可选 nginx 检查通过。候选声明 140/231，仍缺 91 项；默认 rev460 声明 135 项。后续接续 Threads、Runs 与工具回填以及可回退发行。[验收回执](evidence/serve-assistants-20261124/registry.json)

同一 Agent 回合的两个原生 TLS 订阅端都收到 12 个相同 ID 的事件，正文均为 42。默认订阅的 2 条增量有填充，显式关闭的订阅无填充；去掉填充后两侧逐字段一致。错误查询返回 400，跨客户返回 404。另核实 Responses 的 `include` 与 `include[]` 取回相同的输出和用量。6 项原生与 12 项 Python 检查通过，真实 SDK 一次模型启动用时 36.547 秒。候选已声明现有 135 个方法的全部 110 个官方查询参数名称。默认仍为 rev460；另有 96 个方法待实现。[实测与矩阵](evidence/serve-agent-event-query-20261124/business.json)

默认服务包已发布 **rev460**，版本登记 159，配置登记 49。回退包发生模型退出和主包发生致命网关故障后，两个托管场景都能继续读取原会话，译出的 VTT 字幕与故障前逐字节相同，独立 Chat 均答 42。尚余 529 秒、540 秒的旧凭据分别被拒绝。发布时生产意图为 STOPPED，启动模型 0 次，13 份客户和恢复记录摘要一致。已预检 24 小时运行计划，由用户实跑。发行包声明 135/231 个必做方法，仍缺 96 个。下一步验证 Agent 会话两个订阅端的独立事件填充。[发行与预检回执](evidence/serve-audio-translation-20261124/delivery.json)

主、轻两套发行配置已分别通过五种英译格式、旧版实时对话和中文转写，独立 Chat 均回答 42。主配置开启 MTP，用时 55.2 秒；轻配置关闭 MTP，用时 52.3 秒，并从磁盘读回主配置创建的会话。两次均完成原生 WebRTC 握手与关闭，端口和子进程已释放。31 项迁移用例通过，两份新资格记录均可逐字节还原 rev458 前驱。当前默认仍为 rev458，下一步封包并检验托管恢复。[配置验收](evidence/serve-audio-translation-20261124/profiles.json)

原生 POST /v1/audio/translations 已通过官方 Node SDK 的五种格式。2.88 秒中文录音被译为“Please check the current project version number.”；SRT 与 VTT 均保留 0.640 至 2.800 秒的源语音边界。未知模型返回 404，错误字段和格式返回 400，独立 Chat 答 42。首次请求实际返回 502，模型拒绝了 JSON 包装的翻译指令；改为独立原文消息及翻译示例后，一次启动 47.336 秒通过。8 项 CPU、7 项合同及可选 nginx 真实转发通过。候选声明 135/231，默认 rev458 仍为 133/231，主轻配置与封包交付待验。[验收回执](evidence/serve-audio-translation-20261124/business.json)

旧版实时对话的开始帧与终态都返回本次生成温度 0.6、输出上限 32，文本为 42。另一会话通过旧版签发入口取证，官方 SDK 使用转写 intent 和显式 beta 请求头连接；首帧返回扁平音频设置，更新后识别真实录音“请查询当前项目版本号。”，独立 Chat 答 42。同一启动用时 41.573 秒，10 项 CPU 检查通过。三种音频编码的回显已做 CPU 验证；本次业务用例未请求语音合成。下一步进行候选交付并补齐音频翻译。[验收回执](evidence/serve-realtime-legacy-sessions-20261124/beta-resources.json)

官方 Node SDK 7.47.0 已用旧版 WebSocket 完成真实对话。会话签发温度 0.75，更新为 0.9，此次回答单独指定 0.6。客户端读到同一回答的 response.text.delta、response.text.done 和终态，文本为 42，用量 109 tokens。7 项 CPU 检查通过，原生与可选 nginx 均验证 SDK 请求头、浏览器子协议及错误版本。一次模型启动，用时 35.12 秒。后续补齐响应配置回显及转写首帧，默认仍为 rev458。[验收回执](evidence/serve-realtime-legacy-sessions-20261124/beta-wire.json)

主、轻配置各启动一次模型，分别用时 69.6 和 138.2 秒。主配置读取 456 后关闭子 Agent；轻配置在推理前读回同一身份、关闭时间及首回合内容摘要，恢复时没有新增子回合，随后依靠原有记忆回答 457。两个配置的独立 Chat 都返回 42，跨客户读取均为 404。30 项迁移检查通过，两份新资格都能逐字节还原 rev456 的前驱。保留两次失败：夹具为三个排队槽配置四个客户，以及旧工具回合中模型只输出版本号、漏答 UTC 时间。下一步验证独立封包的模型退出和网关接管。[配置接续回执](evidence/serve-agent-workspaces-20261124/subagent-profiles.json)

托管子 Agent 关闭与恢复已通过原生 TLS 上的官方 SDK 四回合验收。先委派读取 456，再依次关闭、恢复，最后用同一子 Agent 的记忆回答 457。关闭期间可以回读历史，恢复后的身份与首次打开时间一致。SSE、存储中的原生函数对、跨客户 404 及独立 Chat 42 均已核对。耗时 67.203 秒，启动模型一次。18 项 CPU 检查覆盖迟到结果隔离与旧记录迁移。首轮模型在单槽内反复尝试派生，现按实际槽位和子 Agent 状态提供工具。下一步验证主、轻配置间接续及可回退交付。[生命周期验收](evidence/serve-agent-workspaces-20261124/subagent-lifecycle.json)

PR #76 两项 host-contracts 检查通过，rev456 的发布与回退记录已随 `38bc57402` 合入 main。合并树与受检提交一致。子 Agent 的查询和事件验收位于后续工作分支。[主线回执](evidence/serve-agent-workspaces-20261124/session-tools-main.json)

子 Agent 的创建、领取任务、输出及终态已接入托管会话 SSE。15 项 CPU 短验覆盖领取后的晚订阅、重开存储、跨回合分页和根回合隔离。官方 SDK 在原生 TLS 上接收两个子回合的完整事件，文本与 GET 结果逐字相同，两个回答分别包含 456 和 457，随后独立 Chat 答 42。一次模型启动，耗时 55.9 秒。首轮夹具遗漏无环境会话所需的初始输入，原 400 保留。下一步继续显式关闭、恢复与发行验收。[子回合 SSE 回执](evidence/serve-agent-workspaces-20261124/subagent-stream.json)

托管子 Agent 的六项读取已通过原生 TLS 与官方 Node SDK 7.47.0 短验。子 Agent 从发布记录读出 456，下一回合沿用原身份和记忆算出 457，其他客户读取返回 404，随后独立 Chat 返回 42。一次模型启动，耗时 64.7 秒。另有 6 项 CPU 检查覆盖存储重开、正反向分页与错误游标。候选声明 132/231 项方法。默认发行仍为 rev456；继续子回合事件、关闭与恢复及发行验收。[查询验收回执](evidence/serve-agent-workspaces-20261124/subagent-queries.json)

默认已发布 **rev456**，版本登记 157，生产意图 STOPPED。带新控制器的主包和回退包分别通过真实网关致命退出、模型退出后的工具回填与独立 Chat，分别耗时 163.3 和 133.4 秒。发布启动模型 0 次，13 份客户与恢复文件摘要保持；rev454 包校验了原周期和 16 条登记，新包校验第 17 条。24 小时计划已预检，由用户实跑。必做的 231 个方法中当前声明 126 个，105 个缺声明。下一项为托管子 Agent 的查询、生命周期和多回合接续。[发布、业务与回退回执](evidence/serve-agent-workspaces-20261124/session-tools-delivery.json)

PR #75 两项 host-contracts 检查均已通过，提交 `813fe01a1` 随 `7a8dca8a1` 合入 main，合并树与受检提交相同。主线包含 rev454 交付记录与托管函数延迟发现。[合入记录](evidence/serve-agent-workspaces-20261124/session-discovery-main.json)

发布前 rev454 的 16 个登记均受回退历史保护。取实际历史推演，下一次发布仍无法释放登记。控制器现保留旧目录的 16 槽，另给版本登记和检查点各留 2 个有界槽位。54 项去重 CPU 检查覆盖满池、重试、回退再升级、已消费预算及可逆归档。用 rev454 已发行读取器和真实登记文件复核，旧包仍逐字节读到原 16 条，新控制器接受 18 条、拒绝第 19 条。前一组候选的模型退出和致命网关接管均已完成；更换控制器后的精确封包、短验与默认切换待办。[登记与回退回执](evidence/serve-agent-workspaces-20261124/rolling-retention.json)

主、轻配置已用同一待回填调用验证托管工具。主配置发现函数后撤销了工具、删除了原 Agent 注册。轻配置仍能从会话快照恢复调用，按照此前 2 个公开输出接续流式下标，幂等回填只入账一次。跨配额窗口的新回合返回发布记录中的版本号和生成当时的 UTC 分钟。两配置各启动一次，分别用时 50.8 和 121.0 秒。保留四次未通过记录，其中一次真实输出含两条调用前说明，续答下标为 3，已用同一记录拒绝六个错误下标或项目身份反例。29 项 CPU 迁移检查通过，两份配置均可重构 rev454 的前驱记录。下一步验证模型退出和网关接管后的流式回填、受控发布和回退。[配置接续回执](evidence/serve-agent-workspaces-20261124/session-tools-profiles.json)

修复了撤销最后一个延迟函数后仍向模型提供空搜索目录的问题。原轻配置复现连续 5 次空搜索并触发累计输入上限；新候选在同一类真实 SDK 回填中没有再搜索，保留原函数结果，回答了发布记录中的 452，随后独立 Chat 答 42。同名函数替换仍可被发现。59 项针对性 CPU 用例、38 项来源反例及一次 41.456 秒的原生 TLS 短验通过。默认包仍为 rev454，下一步用修复版重验主、轻配置接续。[修复回执](evidence/serve-agent-workspaces-20261124/empty-catalog.json)

托管会话已接入原生网页检索候选。官方 SDK 在实时和缓存模式均从本项目真实发布记录得到 454，两次查询合计只连接来源一次。禁用模式没有工具调用，模型直接答 42，三个会话跨客户读取都返回 404。空域名列表也已验证不会取用不受限缓存。59 项 CPU 用例及一次 64.026 秒原生 TLS 短验通过。下一步用主、轻配置接续延迟发现与流式工具回合，验证组合候选及可回退交付。[网页检索回执](evidence/serve-agent-workspaces-20261124/session-web.json)

官方 SDK 已验证同一逻辑回合的流式输出下标。函数调用为 0，回填后生成的回答为 1，新回合从 0 开始；在工具等待期间新订阅的客户端也按同一顺序接收。启用时间感知后，每次准备模型调用都会从本机生成 UTC 提醒。真实双回合查询返回原工具结果 442 及当时的 UTC 分钟。50 项 CPU 用例、38 项来源检查和一次 40.933 秒 TLS 短验通过。默认仍为 rev454。后续继续补齐托管会话工具和应用接口。[流式与时间回执](evidence/serve-agent-workspaces-20261124/session-clock.json)

Agent 会话候选已通过官方 SDK 的延迟函数发现与回填。模型实际搜索并调用 read_release_record；客户端在回填前撤销函数，服务仍接受原调用的结果，模型回答真实发行记录中的 452。跨客户回填为 404，独立 Chat 答 42。完成 49 项针对性 CPU 测试和一次 41.543 秒的原生 TLS 短验。函数撤销和同名参数替换在下一次模型调用生效；会话 API 只展示标准可见项目。当前默认仍为 rev454。继续核对多步工具回合的流式输出下标及执行能力。[候选验收](evidence/serve-agent-workspaces-20261124/tool-search.json)

默认发行已切换至 **rev454**，版本登记为 156，服务意图为 STOPPED。模型退出及网关故障接管分别用时 123.2 和 158.3 秒。两次均重新下载到原 384 KiB 产物，摘要一致，原会话工具回合也完成回填，随后独立 Chat 回答 42。发布启动模型 0 次，13 份受保护文件一致。24 小时计划已预检，留给用户实跑。[发行与恢复回执](evidence/serve-agent-workspaces-20261124/artifact-delivery.json)

逐方法核对修正了一处范围计数。157 条保留路径共有 232 个 HTTP 方法；其中 `DELETE /models/{model}` 仅供组织所有者删除微调模型，与推理所需的 GET 共用路径。按用户已确定的平台管理范围，推理与应用必做 231 个，默认包已声明 126 个，成功状态集合均与冻结规范一致。此次新增会话产物的列表、元数据、内容下载和删除。105 个方法仍缺声明，托管执行器生成文件与 Agent 子会话等业务仍待实现。接下来先验证会话延迟加载函数和更新工具后的调用范围。[逐方法对照](evidence/serve-agent-workspaces-20261124/artifact-methods.json)

主、轻配置已接续同一工具回合和 384 KiB 工作区文件。主配置在删除 Files 源对象后进入工具等待，轻配置完成回填和后续回合。两个独立的产物内容都与源文件一致，覆盖工作区文件或删除一个产物后，另一个仍可读取。两配置各启动一次，分别耗时 47.1 秒和 126.2 秒。28 项迁移测试通过，两份新资格均可逐字节还原 rev452 的前驱记录。继续封包并检验模型退出和网关接管后的产物下载。[配置接续回执](evidence/serve-agent-workspaces-20261124/artifact-profiles.json)

托管工作区已按每个 Files 源文件独立执行 50 MiB 上限。官方 SDK 在原生 TLS 下复制恰好 50 MiB，再放入 1 字节文件；删除 Files 源对象后，回合产物仍下载到 52,428,800 字节，摘要一致。超过 1 字节在预热及已连接工作区均返回 400。首次短验在会话删除后得到 504，现场日志记录了一笔回收 128 项的事务。修复保留现有 2 秒对象期限，直接校验已登记记录的序列化字节；同一类 128 分块 CPU 查询从 2942.205 毫秒降到 397.659 毫秒。复验用时 71.364 秒，删除后立即查询为 404，后续 Chat 答 42，112 项 CPU 检查通过。该短验使用 512 MiB 客户存储配额及 64 MiB 入口，默认客户存储配额为 64 MiB。继续主轻配置接续与可回退交付。[大文件及回收回执](evidence/serve-agent-workspaces-20261124/source-files.json)

会话产物的列表、元数据、二进制下载和删除四项操作已通过官方 SDK 经原生 TLS 的真实业务短验（38.096 秒）。模型等待工具时产物为 0，回填后回答 rev452，并发布客户端放入工作区的 19,120 字节发行回执和空文件。第二回合同名文件含 NUL 字节，旧副本仍逐字节相同。删除新副本后工作区源文件仍在，删除会话后旧副本返回 404。62 项相关 CPU 用例通过，覆盖原子写冲突、跨客户及回收依赖。候选声明 127/232 项，默认 rev452 仍为 123 项。继续处理大文件和执行器写入；两次验收脚本失败另存。[产物回执](evidence/serve-agent-workspaces-20261124/artifacts.json)

默认发行已从 rev450 切换至 **rev452**，版本登记为 155。独立回退包的模型退出与主入口故障接管分别用时 120.871 和 154.303 秒。两次均接续原工具回合、恢复并替换 384 KiB 文件，后续 Chat 回答 42。发布过程启动模型 0 次，服务意图为 STOPPED，13 份受保护文件一致。24 小时计划已预检，实跑由用户安排。[发行与恢复回执](evidence/serve-agent-workspaces-20261124/delivery.json)

对实际发行包复核，推理与应用服务的 232 个 HTTP 方法已声明 123 个，其中 122 个与官方成功状态码一致。新增环境创建、查询、环境列表及文件创建、列表 5 项；尚缺声明 109 项，已有声明的操作也需按业务语义验收。下一组覆盖工作区文件输入上限与会话产物。[逐方法对照](evidence/serve-agent-workspaces-20261124/methods.json)

冻结的 157 条推理与应用路径包含 **232 个 HTTP 方法**。rev450 声明 118 项，114 项缺少声明。候选已将五类创建操作的实际响应修正为 201；同一 API 的流式创建也返回 201，模板更新返回 200。官方与本地模板输入边界 32 例吻合，真实 TLS 业务用时 38.547 秒。其余一个成功码差异涉及微调模型删除与本机的只读模型边界。继续执行环境与其他必做接口。[方法矩阵与真实回执](evidence/serve-method-contracts-20261124/README.md)

默认已交付 **rev450**，生产服务保持 **STOPPED**。回退包模型退出与主网关故障接管分别用时 120.425 和 145.957 秒，各启动两代模型。两次恢复后均可读取原模板、接续同一工具回合，跟踪含三条 span，跨客户操作返回 404，随后 Chat 答 42。发布过程启动模型 0 次，13 份受保护文件逐字节一致。24 小时计划已完成预检，实跑由用户安排。下一项是逐方法 HTTP 合同及环境实例。[发行与回退回执](evidence/serve-agent-environments-20261124/delivery.json)

2026-11-08，按用户对上一版目标的纠正重新配置。本文件是当前总计划；
原R1—R10成为其中的可靠性任务，不能再作为整个服务目标的范围上限。

A01、A12 和 Q01 的随包客户端已接入标准 Chat 流式用量选项。两份独立安装通过包含真实工具和语音记录的回放，服务实跑和登记另行验收。 [客户端安装与 HTTP 回放](evidence/serve-chat-optional-usage-20261209/installed.json)

## 必须纠正的目标原则

1. **已知缺口保留在任务表中。** 早期 Chat 只支持贪心、单候选和有限
   schema。现在已有[实际采样、多候选与结构化输出](APPLICATION_SERVICE.md#api-兼容矩阵)，
   其余组合仍按逐项合同验收。
2. **去掉外部强依赖，必须补回项目需要的原生能力。** 原生TLS/LAN、
   证书管理、浏览器接入、客户端治理等有实现任务；nginx可选指实现
   路径可选，不是把对应能力也删掉。必要密码库与外部服务进程分开。
3. **阶段交付不是总目标完成。** 可以分提交、分包和分PR降低风险，
   一个阶段完成后立即推进下一项，不以“其余后置/另立项”停止工作。
4. **有界的是每次验证和故障处理，不是删减问题。** 非性能改动只做
   改进事项及直接受影响行为的验证，不跑完整性能/全模型正确性矩阵。
   测试失败、预算用尽或平台条件不足应保留未完成状态，不能变成通过。
5. **完成必须有实现与证据。** 文档披露、返回unsupported、能力表加
   false、仅加配置开关或保留NO_GO，不等于实现了该项能力。
6. **只有用户可以缩减最终范围。** 新发现的问题入表；确需调整范围，
   保留原问题、原因和用户决定。不得靠改命名/改完成条件把缺口消失。

## 阶段回顾（2026-11-24）

默认发行已从 rev456 更新至 rev458，登记独立回退包；发布时保持 STOPPED，原有 13 份客户与恢复记录的内容未变。模型退出与网关异常两次业务短验各启动两代模型，子 Agent 的历史在替换后可读，父会话在原 4096 输入配额内取回 457。工具回填返回版本号 442 及当时的 UTC，独立 Chat 答 42。原先一次工具回填得到无关答案，已保留原文与真实输入。24 小时运行计划已通过预检，实跑由用户安排。[发行回执](evidence/serve-agent-workspaces-20261124/subagent-delivery.json)

新候选已通过旧版 POST /v1/realtime/sessions 签发和真实 WSS 对话。官方 Node SDK 7.47.0 领取 15 秒凭据，指定温度 0.75、输出上限 32，原生会话返回 42，总用量 109 tokens，独立 Chat 返回 42。存储和生成计划用例验证温度实际传给模型；临时凭据再次签发、读取模型列表均为 401。6 项 CPU 用例、20 项协议及网关检查、2 项真实网关检查通过。一次启动 35.084 秒。该候选覆盖 134/231 个必做 HTTP 方法的成功状态声明；仍需验收旧版 WebSocket 事件及发行。[验收](evidence/serve-realtime-legacy-sessions-20261124/conversation.json)

主、轻两套配置已验证修复后的同一二进制。各启动一次模型，分别用时 75.2、147.2 秒。子 Agent 在主配置读出真实版本号 456，轻配置回读同一历史并答出 457。另一个客户读取均为 404，独立 Chat 均答 42。轻配置工具回填同时返回 442 和当时的 UTC 时间。保存的非零输出下标回放中，工具项在 0，答案在 1。30 项迁移检查通过。下一步验证两个封包的进程替换与接管。[配置与回放](evidence/serve-agent-workspaces-20261124/subagent-quota-profiles.json)

修复了单回合客户 token 配额超限后，Agents 将整个会话报为服务器故障的问题。从真实故障对象库的副本启动，原失败回合保留 invalid_request 和用量，SDK 读到会话 idle，同一客户使用 1793/4096 输入 token 取回子 Agent 已算出的 457。子回合仍为两个，没有再次派发；其他客户读取返回 404。真实转写与独立 Chat 同机验证通过，一次启动 41.592 秒。六项 CPU 测试覆盖投影、SSE、重开及取消。下一步重新验证此二进制的主轻配置和封包恢复。[真实失败与恢复](evidence/serve-agent-workspaces-20261124/subagent-quota.json)

官方 Node SDK 7.47.0 经原生 TLS 从旧版实时转写入口领取 15 秒临时密钥，再经 WSS 发送真实录音，识别出“请查询当前项目版本号。”。越权签发与模型列表均返回 401，错误期限和音频格式返回 400，随后 Chat 返回 42。一次模型启动，38.053 秒。4 项针对性 C++ 检查、19 项协议及网关检查和真实可选 nginx 转发通过。该候选声明 133/231 个方法，验收时默认 rev456 声明 126 个。待验证同族会话接口及封包交付。[转写验收](evidence/serve-realtime-legacy-sessions-20261124/transcription.json)

存储写入、提交校验和回收器现在共用可分块对象类型表。回收器按已登记的位置识别长字符串的快照引用，涵盖 Agent 指令和大模板密文。46 项 CPU 用例通过，含重开后恢复 384 KiB 指令及逐字节校验 5 MiB 文件。官方 SDK 与原生在线回收命令在同一已启动服务中验收，恰好删除 1 个孤立项，5 MiB 模板和已挂接工作区都能重新打开，后续推理回答 42。单次启动 45.147 秒。带此修复的包继续托管资格验证。[在线回收与 CPU 原件](evidence/serve-agent-workspaces-20261124/payload-retention.json)

托管环境回收修复已通过 33 项针对性 CPU 用例。真实对象库重开后，回收器准确选中并删除一个同租户孤立项，空闲会话仍能读到原文件，模板仍可读取。官方 SDK 经原生 TLS 完成一次 35.191 秒的模型短验，删除源文件后工作区可用，最终回答 42。此前候选已通过模型退出和网关接管；本次重新登记修复版的主、轻配置及回退包，默认仍为 rev450。[回收和真实业务回执](evidence/serve-agent-workspaces-20261124/retention.json)

主、轻配置已接续同一托管工作区和待回填的工具调用。两次启动分别耗时 46.4 秒和 118.7 秒；工具等待期间文件写入返回 409。轻配置完成回填后替换了原文件，删除会话后读到 disconnected。两份新资格均可逐字节还原 rev450 的记录，登记和复核未再启动模型。下一步是封包并验证模型退出和入口接管。[主轻资格](evidence/serve-agent-workspaces-20261124/profiles.json)

托管工作区候选已通过官方 SDK 的原生 TLS 短验。预热时复制 18,135 字节的真实发布记录，删除源 Files 对象和模板后仍可挂接会话。SDK 验证了文件替换、两页目录读取、跨租户 404、重复认领 409；会话首次推理回答 42，删除会话后环境进入 disconnected。1 次模型启动，34.454 秒。18 项相关 CPU 用例通过，覆盖存储重开后的字节内容及写入与首回合竞争。候选现声明 123/232 个方法，默认仍为 rev450。下一步验证主、轻配置接续同一工作区，并补齐托管执行和产物读回。[验收回执](evidence/serve-agent-workspaces-20261124/workspace.json)

主、轻配置已接续同一份保密环境模板和等待回填的工具回合。轻配置读到完全相同的模板和步骤，成功修改并删除模板；工具回填后生成 3 个 span，随后分页读到配额拒绝的错误 span。两配置各启动一次，耗时 46.610 和 119.106 秒。新资格可还原 rev448 的两份记录。继续验证模型退出与网关接管。[主轻资格](evidence/serve-agent-environments-20261124/profiles.json)

执行环境模板的五项操作已通过官方 SDK 及原生 TLS 短验。客户上传真实 Files 对象、引入 57 字节内联文件、更新模板并分页读取两条记录。其他客户引用该文件、读取或删除模板均为 404。公开响应隐藏环境值、设置命令和文件内容；存储重开后可更新，跨模板解密被拒绝。单次模型启动 33.952 秒，随后 Chat 回答 42。候选公开声明为 80/157 项，默认 rev448 为 77/157 项。继续实现环境实例和工作区文件。[模板验收](evidence/serve-agent-environments-20261124/templates.json)

官方 SDK 经原生 TLS 读取真实工具回合的跟踪。等待回填时读到 1 个已完成步骤，工具返回后读到 2 个步骤和 1 个根 span。跨回合分页及跨客户 404 通过。模型启动一次，用时 39.223 秒，查询历史发行记录得到 442。存储重开后跟踪逐字节一致，原生与可选 nginx 入口均验证了分页参数及身份。候选公开声明覆盖 78/157 个范围条目，默认 rev448 为 77/157。继续主轻配置验收及执行环境接入。[会话跟踪验收](evidence/serve-agent-sessions-20261123/traces.json)

默认已交付 **rev448**，服务意图保持 **STOPPED**。两次独立故障短验分别终止模型和主网关，各启动两代模型。接管后凭据可轮换，跨客户读取返回 404，重复回填只保存一份结果，随后 Chat 均回答 42。默认策略在连接前拒绝未配置的令牌签发端。独立回退包已注册，发布过程启动模型 0 次，13 份受保护文件逐字节一致。24 小时计划已预检，实跑交给用户。[发行、故障和交接回执](evidence/serve-agent-vaults-20261123/oauth-delivery.json)

官方 SDK 通过原生 TLS 和带凭据的 HTTPS MCP 读取了本项目文档第 1–3 行，回答准确引用 `[docs/MODEL.md:L1-L3]`。对端记录 1 次工具调用和 1 次资源读取；错租户、错目标及归档返回 404，自动选择遇到两份匹配凭据返回 409。后台目录误阻止推理和续答误用采样索引的两次原失败均已修复。29 项针对性 CPU 用例通过，最终单启动 46.750 秒，默认仍为 rev444。后续继续 OAuth 刷新、托管环境及主轻配置交付。[执行验收](evidence/serve-agent-vaults-20261123/mcp.json)

Vault 凭据的 5 项管理操作已通过官方 SDK 和原生 TLS。静态 Bearer、OAuth 与环境变量凭据可创建、轮换、按元数据分页并归档；公开响应隐藏令牌，父 Vault 归档时原子撤销三份凭据。换客户或 Vault 读取为 404，切换认证方式为 400。一次真实启动后 Chat 回答 42。候选公开声明覆盖 77/157 个范围条目，默认 rev444 保持 STOPPED。下一步验收实际 MCP 目的地上的授权使用。[凭据验收](evidence/serve-agent-vaults-20261123/credentials.json)

Vault 候选经官方 Node SDK 和原生 TLS 完成创建、筛选分页、更新和归档。真实模型在绑定 Vault 的会话回答 42；其他客户读取及绑定为 404，归档后新绑定为 404，旧会话仍可回读原引用。单启动 34.449 秒。候选 OpenAPI 新增 2 条路径、5 项操作，G00 的 157 项中已有 75 项具备公开操作声明。当前默认仍是 rev444；继续凭据子资源及与执行器的接入。[验收回执](evidence/serve-agent-vaults-20261123/acceptance.json)

默认已发布 **rev444**，服务意图为 **STOPPED**。模型进程退出、主网关致命退出两种实际托管故障各启动两代模型。新进程均接续原回合待回填的工具，同一结果提交两次只保存一份，其他客户读取为 404，随后 Chat 回答 42。回退包已注册，发布前后客户端与恢复状态的 13 份文件逐字节一致。24 小时计划已预检，由用户运行。[发行、故障与交接回执](evidence/serve-agent-sessions-20261123/delivery.json)

PR #66 的两项远端检查通过，合并提交 `5806ed388` 与受检提交文件树相同。G00 冻结的 157 个推理与应用路径或选择器中，发行 OpenAPI 已声明其中 73 个的至少一项操作，另 84 个尚无匹配声明。此计数不代表逐方法业务验收。88 个云平台管理条目继续按用户决定排除。[主线回执](evidence/serve-agent-sessions-20261123/main.json) · [逐条对照](evidence/serve-agent-sessions-20261123/scope-routes.json)

主配置生成的真实工具调用已由轻配置接续。官方 Node SDK 用同一结果回填两次，原回合只保存一份结果并回答 442。保留夹具的 3 RPM 上限后，第 4 笔推理准确返回 rate_limit_exceeded，原回合的失败可回读，会话仍可使用。窗口恢复后续问再答 442。主、轻各启动一次，146 次 NVML 采样；默认 rev442 仍为 STOPPED。[主轻验收](evidence/serve-agent-sessions-20261123/profiles.json)

Managed Agent 流式工具短验通过。首次官方 SDK 在函数参数尚未齐备时就按 item.added 调用本地工具，回填得到 409。修复后只在持久化交接成功后向 SDK 公布可调用项。创建流 26 个事件，工具只执行一次；从空闲会话订阅的下一回合 19 个事件，两次均返回 442，未重复调用旧工具。跨客户订阅 404。继续完善会话管理、取消和恢复。[流式验收](evidence/serve-agent-sessions-20261123/stream.json)

Managed Agent 初始非流式回合已通过官方 Node SDK 和真实模型短验。SDK 经原生 TLS 提交发行记录，模型答 442，回读 112 个输入和 4 个输出 token、分页消息及持久化回合；跨客户读取和删除后回读均为 404。保留两次夹具失败。rev442 默认仍为 STOPPED。继续事件、工具回填及后续回合。[会话短验](evidence/serve-agent-sessions-20261123/README.md)

G00 已按用户决定冻结 157 条推理与应用服务路径，另有 88 条平台管理路径排除。新增标准 Agents 配置的两条路径、五项操作已完成原生 TLS、官方 SDK 及真实重启验证。会话、回合、环境、自动化及其余应用接口继续列入 A08/A11/A12/Q01，主轻资格、真实自动接管和 rev442 默认交付均已通过。长稳实跑交给用户，其他范围继续推进。[配置验收](evidence/serve-agent-registration-20261123/README.md)

默认已发布 **rev440，STOPPED**。模型骤停后 SDK 保留原代理输出并收到一个中断终态；网关致命退出后注册回退包接管，续读到旧模型排空前提交的 wait_agent，随后 Chat 答 42。用户 24 小时计划已固定。NVML 冷启动通过原包预检，设备仍由相机与 jtop 持有。[交付回执](evidence/serve-responses-agent-interruption-20261123/delivery.json) 模型步骤排空、RPM、TPM 与非法预约现在各有对应说明。9 项针对性 CPU 检查通过。候选经原生 TLS 和真实模型验证。代理创建子任务后，合法父进程通过配额管理通道发起排空；SDK 收到准确的 service_draining 说明，已提交输出及唯一失败终态可回读，另一客户 404。 当前 rev440 的排空错误码正确、提示仍是旧文案。[排空提示检查](evidence/serve-responses-agent-interruption-20261123/draining-message.json)

主、轻配置各从同一份 rev438 故障原件恢复一次，两次均在首读提交失败终态并保留两项输出，84 次设备采样正常。两份新资格逐层重建旧资格，自动切回有该缺陷的 rev438 已拒绝。待托管主备接管和发行。[主轻资格](evidence/serve-responses-agent-interruption-20261123/profiles.json)

rev438 的后台托管代理在模型退出后卡在 `in_progress`。候选修复已用原故障对象验证：首读返回 `failed`，从断点只收到一个终态事件，已保存的调用和输出一致，另一客户收到 404。8 项 CPU 用例通过；主轻配置及发行继续验收。[故障现场与恢复记录](evidence/serve-responses-agent-interruption-20261123/README.md)

默认 **rev438，STOPPED**。原生维护修复已封包并通过实际入口，rev436 已注册为回退包。PR #62 两项检查通过并合入 main。首笔 WebRTC 在缺少可选组件时得到媒体专属 503，随后 Chat 答 42；历史通用 503 根因待证。[回执](evidence/serve-native-maintenance-delivery-20261123/README.md)

默认服务已发布至 **rev436，STOPPED**。主网关致命退出后，注册回退包再次完成父子推理，能按身份回读故障前的完整输出。归档已满的发布意图与版本注册时修复了新旧根交接的维护死角，修复后的工具已在实际部署使用。[发行回执](evidence/serve-responses-agents-delivery-20261123/README.md)

主轻两套正式配置都已完成父子代理推理、Chat 和 WebRTC。轻量配置按身份读回主配置的代理输出。已修复 rev434 旧资格标签导致的恢复来源拒绝，保留原始失败。继续托管恢复和可回退发行。[主轻证据](evidence/serve-responses-agents-profiles-20261123/README.md)

六项托管代理操作已通过同一真实多轮请求，含执行前中断、跟进及收信后的唯一一次子模型生成。候选的认证能力声明已可供部署核对。继续两套容量和恢复、回退及主线交付。[跨轮回执](evidence/serve-responses-hosted-agents-20261123/cross-round.json)

PR #61 的具名多代理历史已入主线。托管候选通过父子真实推理、工具回填、流式事件、存储与跨客户隔离。跨轮调度和中断、运行中恢复、主轻发行与接管继续。[托管候选及两次原始失败](evidence/serve-responses-hosted-agents-20261123/README.md)

rev434 已随 PR #60 合入主线。具名 Responses 多代理的调用和结果历史已在候选通过真实 SDK 验收。服务端调度、运行期间的有主输出与事件、共享预算及恢复仍是实现任务。[历史与计数验收](evidence/serve-responses-agent-history-20261123/README.md)

Live 与 SDK 默认 Beta 操作已分别合入 PR #58、#59。本机默认 rev434 已验证两套容量、客户隔离及注册版本接管；24 小时计划已固定。具名多代理等剩余应用能力、恢复组合和连续媒体场景继续推进。[交付与范围](evidence/serve-responses-beta-delivery-20261123/README.md)

Realtime 客户端临时凭据已通过原生 TLS、WebSocket、WebRTC 和入口／模型换代的针对性验收，标准可选 nginx 前置已验证双向升级转发。具名工具的字符串枚举已修复语法与解析的空白差异，完成相同电话业务复验。历史 502 的原始参数未保存，保留归因限制。托管组合、旧式 nginx 独立鉴权与可回退发行继续推进。[凭据恢复](evidence/serve-realtime-client-recovery-20261123/README.md) · [工具修复](evidence/serve-tool-enum-padding-20261123/README.md)

工作分支已完成 Realtime SIP 独立接听、按 call ID 接入、工具回填和播报，以及手动停播和真实来电插话后的会话历史截断。Realtime WebRTC 两种建连方式、HTTP 挂断和真实语音工具回填已通过[原生 TLS 实测](evidence/serve-realtime-webrtc-create-20261123/README.md)。默认发行 rev426。继续临时凭据、组合恢复与可回退交付。另有一次命名工具生成返回 502，已登记到 A10，保留实际失败终态与后续排查入口。[接听](evidence/serve-realtime-sip-accept-20261123/README.md)、[播放与历史](evidence/serve-realtime-call-playout-20261123/README.md)。

## 阶段回顾（2026-11-21）

[PR #55已进入main](evidence/serve-pr55-merged-20261120/README.md)，包含
真实同会话双向音频、工具/Prompt组合和凭据更正；默认rev396 STOPPED。
随后Realtime MCP已完成异步目录、调用审批、实际业务和恢复，
[rev406可回退交付](evidence/serve-realtime-mcp-delivery-20261120/README.md)
保持STOPPED；8启动/22工作实测、19条发布/回退管理命令通过，原模型
质量失败保留。随后修复CI发现的实际绑定容量遗漏，35项针对性CPU
及主轻真实MCP短验通过，已[rev416可回退交付](evidence/serve-realtime-mcp-binding-delivery-20261120/README.md)。
未变恢复行为复用原身份记录；[PR #56已合入main](evidence/serve-pr56-merged-20261120/README.md)，
提交`60f5ae908`，两条最终检查通过。原生追踪的主轻业务、辅助故障
恢复和资格已验，[rev426可回退交付](evidence/serve-realtime-tracing-delivery-20261121/README.md)
完成19条管理命令，状态/预算保持，STOPPED。[PR #57已合main](evidence/serve-pr57-merged-20261121/README.md)，
提交22669a162，最终两条检查通过。Live合同、配置与16k输出已有
27项针对性CPU；独立生命周期/正常传输又有31项去重CPU通过，
实际模型绑定与全部剩余任务继续。
以下原始审计及各阶段证据保留，不能替代当前逐项剩余状态。

## 初始审计发现（2026-11-08）

源码基线`cc6e9d5b`；工作树已有未验证R1改动，尚未构建、测试、打包
或部署。实际默认仍为已接受引擎`60b1c4c1`和原生服务包`41cb22ea`。
PR #22的既有接受证据继续有效，本轮不把未完成能力追认为已交付。

| 发现 | 实际依据 | 必须转成的工作 |
|---|---|---|
| Chat字段允许存在但拒绝真实功能值 | `chat_contract.cpp`只接受temperature=0、top_p=1、n=1及中性penalty；logprobs/logit_bias只接受空值 | A01/A03实现真实参数语义，包含缺省值及数值处理 |
| 模板/历史也存在协议限制 | `chat_template.cpp`首条唯一system/developer；name和部分历史形状拒绝 | A02按模型模板正确表示标准消息，不静默丢信息 |
| 工具/结构化支持不等于完整兼容 | 有限工具组合、有限schema、结构化payload缓冲；官方支持范围更广 | A04/A05补工具流、组合与标准schema能力 |
| 路由覆盖仍很窄 | 当前后端10路由、原生入口8路由，只有Chat生成；没有Responses/Completions等路由 | A06—A11逐接口实现，不能靠base_url宣传全兼容 |
| 拆掉nginx同时缺了原生接入能力 | `ingress_main.cpp`校验并监听127.0.0.1；`bundle.py`明确拒绝原生TLS | N01/N02原生TLS、LAN和证书生命周期 |
| 浏览器/通用HTTP能力不完整 | 无CORS/OPTIONS；HTTP reader拒绝Transfer-Encoding/Expect；仅精确路径 | N03/N05补所需浏览器、传输、上传和路由合同 |
| 治理已部分存在，但原生运营还不闭合 | 有Key/CIDR、RPM/TPM及公平准入；密钥/策略更新、完整配额连续性与多入口组合仍需实现/核对 | N04/N06/N07，不把已有部分交付当全部完成 |
| 难故障与自恢复存在实现缺口 | R1普通写入阻塞、grammar阻塞wait4、进度/自动profile/回退未完成 | R01—R10全部保留并实施 |
| 版本固定与场景通过被当成兼容终点 | Python/JS固定版本和旧发布消费者已验，但不能证明新合同或标准客户端通用接入 | A12/Q01/Q02持续更新实际调用链 |

原始核对见[本轮证据目录](evidence/serve-goal-reaudit-20261108/README.md)。
字段名出现在allowlist只是第一层证据，不能按“交集数量”计成功率。

## OpenAI接口范围与依据

本轮通过OpenAI Docs抓取Chat请求参考、Responses迁移、工具与结构化
输出、Batch及端点目录；Chat参考列出37个顶层字段，端点目录列出
245条路径。这些包含推理服务和组织/账单等不同产品职责，不能将
“OpenAI兼容”含糊等同于所有云平台功能已经实现。

**已确定必做的是LLM推理与应用服务的兼容能力**，包括完整Chat语义、
Completions、Responses、工具、结构化输出、存储会话、文件/Batch和
标准客户端接入。采样、多choice、logprobs、Responses不再放在
“按场景另立项”的排除清单。模型相关输入/输出也列为A10的实际任务，
不能用统一unsupported假装完成接入。

2026-11-20用户决定：**完整实现推理与应用服务，平台管理API不纳入**。
G00范围待决项完成；[245条冻结路径分类](evidence/serve-scope-decision-20261120/README.md)
保留157条推理/应用路径，按决定排除88条组织、云项目和微调训练路径。
Agents/ChatKit、评估、技能、回调等应用路径仍进入A/N/Q实现任务；
原生Key、TLS、配额、用量、权限与恢复继续，不能借排除云管理删除。
范围分类不是兼容验收；其他32项任务及总目标继续推进。

兼容以**已抓取的官方协议版本**为起点：缺省/null、请求/响应形状、
事件顺序、错误类型、工具历史和模型能力条件一同核对。新标准字段
纳入变更流程，不让计划变成跟随网页无限漂移，也不能假称“全版本”。
OpenAI自身结构化输出也有支持范围；本项目应实现该范围，而非把
全部JSON Schema方言或任意模型能力当作同一个目标。

## 实施任务及验收出口

所有编号都是总计划中的任务。详单及状态保存在
[目标清单](serve-master-goals-v2.json)，没有任何条目因这一轮计划修订
而被标记为已实现或已验收。

### A：OpenAI协议与真实客户端

| 编号 | 实现内容 | 针对性验收与完成条件 |
|---|---|---|
| A01 | 逐字段/路由标准合同、默认/null/别名/metadata与错误语义；每个缺口链接实现任务 | 官方参考→本地schema→解析→响应逐项可追踪；合法请求实际执行，拒绝不计功能通过 |
| A02 | system/developer/name、assistant/refusal、工具历史及多模态消息的模板语义 | 逐字节模板/历史回填与模型token映射；不丢角色、参数或结果；一个真实多轮工具场景 |
| A03 | temperature/top_p、seed、presence/frequency penalty、logit_bias、n、多choice JSON/SSE及logprobs/top_logprobs；prediction目标验证/消费与usage | 固定logits的数值与采样边界、choice独立状态、usage/取消；对应真实短验；MTP不允许错误套用greedy算法 |
| A04 | 工具选择/allowed_tools、legacy functions迁移、自定义工具形状、逐片参数/多调用流及完成语义 | 标准客户端重组调用与参数；截断不执行工具、最终结果关联一致；不将只发终态冒充增量工具流 |
| A05 | 官方支持的JSON Schema能力与组合；$defs/$ref、anyOf、数值约束/enum、pattern/format等；工具/媒体/缓存组合 | 编译、逐token约束和最终校验一致；针对新增关键字/组合验证；资源拒绝与“不支持语法”分开，不能只删校验 |
| A06 | Completions生成接口、Models详情/标识/别名与标准查询行为 | 标准SDK调用真实生成；不只转发而丢失prompt/echo/选择/usage语义；模型读写权限按操作合同 |
| A07 | Responses无状态请求、文本/图片/工具items、reasoning和完整SSE事件生命周期 | 原生请求执行；function_call_output回填、sequence/终态/错误一致；SDK可直接消费 |
| A08 | Chat/Responses持久对象、store/metadata、previous_response_id、Conversations及background/cancel | 客户端隔离、增删查/分页、重启恢复、过期治理；不重放已执行工具；后台状态与取消真实有效 |
| A09 | Files/Uploads及Batch原生任务入口 | 文件类型/限额/归属、分块完成/取消、批任务逐项结果、取消与重启后续跑；不能仅提供离线脚本冒充API |
| A10 | 标准多模态与模型能力接入；文本/图像现有后端补组合，embedding/audio/realtime与独立 `/v1/moderations` 等登记所需后端及实现 | 每个接口区分前端实现与实际模型支持，提供真实任务证据；缺后端继续记未解决，不能用空向量/假转录/固定拒绝结案 |
| A11 | Responses内建工具/MCP及资料检索等工具执行适配 | 自有资料查询优先，权限/超时/取消/输出上限/事件完整；外部服务可选，执行边界明确；禁止假造工具结果 |
| A12 | 官方Python/JS SDK、现有客户端与持久任务迁移 | 对新能力做真实调用及错误/流式短验；升级合同与回退路径明确，逐项解除需固定旧包的限制 |

### N：原生服务入口与外部实现可选

| 编号 | 实现内容 | 针对性验收与完成条件 |
|---|---|---|
| N01 | 原生IPv4/IPv6监听、受控LAN、HTTPS终止、独立API Key/CIDR | 不安装/不启动nginx也能从客户端用TLS完整调用；绑定、证书名及来源限制真实生效 |
| N02 | 证书/私钥/CA管理、可选mTLS、原生证书更新 | 合法换证保持服务；坏证书保留上一有效配置并报告；到期/撤销策略明确；不要求模型重启 |
| N03 | 原生CORS/OPTIONS与浏览器JSON/SSE | 允许/拒绝来源、凭据、预检和错误响应一致；浏览器可用，未配置默认关闭不等于未实现 |
| N04 | 原生密钥轮换/撤销、策略更新、客户端配额与隔离 | 新旧Key切换、取消/缓存/会话身份不串用，重启不绕过配额；不依赖外部网关私有头建立用户身份 |
| N05 | 完整所需HTTP接入：复用连接、合法分块/上传、SSE、可信代理/路径前缀、慢客户端边界 | 实际协议夹具及相应SDK；防请求走私与流中换代；前置有/无都通过，兼容新增标准路由 |
| N06 | 原生运维/指标/诊断与R04 exporter互通 | 不安装Prometheus/exporter仍能看必要状态；观察失效不拖核心；真实健康与陈旧/未知分开 |
| N07 | 原生配置/发行/CLI生命周期整合 | 一个自有服务入口可配置上述能力；prepare/check/run/status/reload/stop及回退可用；外部代理只是可选适配 |

TLS复用成熟密码库，优先已有系统能力；不自行发明密码学，也不通过
强制启动nginx或另一个Python Web服务来冒充原生能力。依赖、许可和
失效范围需登记。若参考/移植外部代码，按协议保留声明并更新README。

### R：原可靠性任务全部纳入

R07 冷启动准备已在精简检出复核。实际项目文档缺失时可以修复输入后重试原路径。封存包的预检使用与历史业务相同的严格工具请求，已核对 746 份输入及停服状态，模型启动数为 0。设备域冷启动实跑仍待维护窗口。 [Thor 预检与失败对照](evidence/serve-cold-plan-inputs-20261209/preflight.json)

| 新编号 / 原编号 | 工作及必须完成的出口 | 依赖 |
|---|---|---|
| R01 / R1 | 普通日志/观察阻塞隔离；有界队列/单worker、未回收不增殖、健康核心同PID继续；保留可诊断性 | 已有未验证实现，继续审查与针对性短验 |
| R02 / R2 | grammar有界清理、请求外生命周期、未回收占槽；结构化能力降级但普通文本继续 | 当前代码；支撑A05 |
| R03 / R3 | 实际完成进度、忙/等待/卡死分类及有证据的恢复 | R01/R02；不以日志、GPU利用率或单个超时代替证据 |
| R04 / R4 | 当前包exporter接入、unknown/stale投影及受保护留存清理 | R01；与N06统一，不重复造外部强依赖 |
| R05 / R5 | 已验证轻量profile及自动降级/恢复；能力与准入一致 | R02/R03；不悄悄截提示、丢图片或放松schema |
| R06 / R6 | 已验证旧版本有界自动回退、持久预算与防振荡 | R03/R05；回退后必须仍提供已声明服务能力 |
| R07 / R7 | NVML失能时的冷启动独占条件、独立证据及有界探测 | 不把监控未知当空闲；需实现部署控制和实证，只有条件清单不算完成 |
| R08 / R8 | 可选资源域、统一DRAM计量/压力保护与实际资源恢复闭环 | R05/R07；物理硬限额做平台实证，NO_GO保留为未解决，不能自动结案 |
| R09 / R9 | 自监护及可选外层启动：停止意图、整树/宿主故障后的启动与清理边界 | 不安装隐藏恢复脚本；无systemd也提供明确接入路径，原生TLS不再从此项剥离 |
| R10 / R10 | 已有视觉业务与恢复、降级、工具/结构化输出的组合 | R01—R06及A05/A10；不以文本恢复代替视觉验收 |

Guardian/整机已经死亡无法靠已退出代码复活，是必须落实宿主启动
接入的架构条件，不是宣称该问题消失。平台不具备的硬隔离也须保留
实际未解决项、调查与替代保护；需要用户决策时带具体证据，不重复
写“边界”后停止推进所有其他可做工作。

### Q：业务闭环、发布与总收口

Q03 的用户长稳入口已核对 751 份源码与输入、实际使用的状态查询及停止命令。新计划保留原有预算、请求及 25 组语音任务。缺失输入可以在原输出路径重试。准备与检查启动模型 0 次，长稳仍由用户执行。 [两个操作入口](evidence/serve-cold-plan-inputs-20261209/day-and-cold.json)

| 编号 | 完成条件 |
|---|---|
| Q01 | 项目资料与运行记录查询通过Chat和Responses、JSON/SSE、标准客户端及原生TLS；覆盖实际涉及的新协议/故障链，复用未改证据，不跑无关全矩阵 |
| Q02 | 已验实现进入可用发行，默认程序/服务包/协议声明/客户端一致；回退可核验、来源与证据可重建；阶段提交推送及PR真实状态明确，关PR不能代替代码合入 |
| Q03 | 全部任务逐项核对实现、针对性证据、发布与未解决项；长稳驱动/配置/检查点交给用户，用户实跑仍单列，不能把短验说成长稳通过 |

## 执行次序与连续推进

下列顺序为 11 月的实施记录。当前执行[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)，
已完成的步骤沿用对应证据，剩余工作以任务表为准。

2026-11-16当前清单再次对照代码和发行记录核对，见
[协议与总任务再审计](SERVE_SURFACE_REAUDIT_2026-11-16.md)。旧阶段描述
不能替代当前状态；Chat缺失字段/嵌套合同、媒体缓存和其余后端仍为
具体实现项。接着优先复用已有组件补Chat入口差异，其他任务保留，
不因本次审计或rev150阶段发行停止推进。

1. 先完成R01/R02，解除可能拖住健康核心和请求清理的缺陷。
2. 接着N01/N02/N03和A01/A02，补回原生接入能力并固定标准合同。
3. 实施A03/A04/A05/A06/A07，补真实生成能力与标准流式接口。
4. R03/R04、N04/N05/N06/N07与A08/A09，闭合状态、治理和持久服务。
5. R05—R10、A10/A11/A12，完成降级/恢复组合和剩余客户端/模型能力。
6. Q01—Q03逐项收口；有工作可做就继续，不等待“下一阶段再授权”。

实现可以按依赖调整顺序，但不可删项。后续若某项需要新模型资产、
真实部署参数或平台权限，提前完成可开发部分、提出具体缺失信息，
继续其他独立任务；该项仍是未完成，不从总完成判定中移除。

## 验证规则和预算

2026-12-12 起按[风险分级](EVALUATION.md#2026-12-12--风险分级)安排局部回归、
实机验证和综合发行。下列早期组别的预算仅用于对应任务。

- 保留用户最新约定：**非性能改动不做完整性能和完整正确性测试**。
  采样功能需直接数值/统计合同测试，但不因此启动整模型质量或五档
  性能评测；不宣称性能优化。真正优化另按原性能规范。
- 每组先冻结具体受影响用例、来源身份和真实HTTP请求，再成组修改/
  验证；CPU能验证的协议、网络、故障状态与包合同先CPU。纯证书/
  CORS/配置测试可用真实原生入口加CPU后端，真实业务另做对应短验。
- R01现有上限保持1次模型启动/4Chat（含自检）/600秒；其他R组
  复用原表上限。新增组在实施前冻结必要预算，普通协议组默认上限
  2启动/8Chat/900秒；涉及多个profile/后端先具体列项，不能无限扩样。
- 新增组预算不是要求跑满或所有组现在占GPU。真实GPU仍用单阶段
  严格租约；竞争/外层监控失败记ENV_ABORT，保留原件，只清理自有。
- 非性能改动的已过且身份未变证据复用；失败后只重验受影响项。
  已知失败不能以“没有完整测试要求”跳过，测试不足也不等于修好。
- 用户负责长时间稳定性实跑；我们完成开发、针对性短验与可执行
  交接，不擅自开展长稳，不让其阻塞其余已授权实现。

## 总目标完成判定与应用目标配置

总目标文本：**完成本计划A01—A12、N01—N07、R01—R10、Q01—Q03的
全部实现、针对性验证和可用交付，并落实G00范围决定；协议兼容和
原生接入不得以当前限制、可选外部组件或阶段完成来排除。逐阶段
连续推进，全部计划任务完成前不把总目标标为complete。**

每项关闭必须同时有：明确合同、实际实现来源、针对性通过记录、
适用的真实业务证据、发布身份与回退。当前版本无能力、平台条件
缺失、CPU-only、NO_GO、未验或“已在文档说明”均不是完成状态。
只有用户明确调整后的范围可以重新定义任务，不能由agent自行缩小。

任务表的 `goal_state` 表示项目承诺。当前会话的执行状态、额度与恢复条件须另行核对。
恢复时对账已有 PR、回执和在途操作。按风险分级、复用有效证据并在等待期间推进独立工作。
不得为更换执行配置而提前完成旧目标。

2026-11-08 迁移时应用目标创建成功，回执当时为 `active`，覆盖上述全部任务。
首次替换因旧R1未完成被工具拒绝；R01真实短验、默认交付和提交推送
完成后才结束旧目标，随即创建总目标并继续R02。
[实际迁移回执](evidence/serve-goal-reaudit-20261108/goal-migration.json)
保留此过程；不把阶段完成当作总目标完成。

## 官方参考

- [OpenAI Chat请求与响应](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
- [Responses迁移与items/流式/状态](https://developers.openai.com/api/docs/guides/migrate-to-responses)
- [函数与工具调用](https://developers.openai.com/api/docs/guides/function-calling)
- [结构化输出支持范围](https://developers.openai.com/api/docs/guides/structured-outputs)
- [Batch任务与文件](https://developers.openai.com/api/docs/guides/batch)
- [vLLM服务接口](https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/)
- [vLLM原生TLS/CORS/接入参数](https://docs.vllm.ai/en/stable/cli/serve/)

网页抓取日期为2026-11-08；本地vLLM源码仍固定
`67111973eeb104e83bc6707a2d0f139737b711a0`，不将本地旧快照当最新源码。
本轮是目标与源码审计，不宣称参考系统或本项目已做新一轮业务验收。
