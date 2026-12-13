# 当前交付队列与验收分级

适用部署为一台 Thor 上的原生 LLM 服务，覆盖内网客户端使用原生 TLS、
Chat 或 Responses、JSON 或 SSE、工具回填，以及在已验配置下的停止、恢复和回退。
原生服务可以独立运行。客户需要外部入口时可接自己的网关。

## 当前有限队列

普通部署可直接使用 rev774 的原生 TLS、Chat／Responses 工具闭环、Assistants 输出终态和随包读取器。 [设备登记](evidence/serve-assistants-terminal-release-20261213/issued.json) · [双包及模型质量边界](evidence/serve-assistants-terminal-release-20261213/README.md)

| 下一项交付 | 验收级别 | 真正的前置条件 | 预计收敛时间 |
|---|---|---|---|
| 下一次预构建部署合批交付交接写作与同线程续答、Responses 并行视觉工具回填、受管 CUDA 额度与私有 MPS 恢复、宿主撤权修复 | 各组源码 L2 已通过；阶段合用一次 L3 | 两个父包和源码输入已核对。按部署选择普通配置或私有 MPS，分别验证对应的实际包；新二进制与容量资格匹配、受管业务及精确提交的阶段 CI 通过后才登记。源码开发可并行 | 需要这些预构建能力的发行窗口预留 2～4 小时，按存储和实际构建时间更新 |
| 私有账号的项目资料查询 | L2，域名、授权、分页及只读回包 | 运营方提供域名、CA、租户凭据及一条可核验记录。公开供应商、拒绝路径和 SDK 重试已有证据 | 配置就绪后首例约半个工作日 |
| R07 冷启动与 R09 对应的宿主接管组合 | L2，独占证据、启动、宿主接管及原状态读回 | NVML 失能冷启动需要已暂缓的设备维护窗口及独立占用证据；真实宿主重启另需获准中断。原生及可选定时器的在途撤权已在普通运行中的 Thor 验证 | 冷启动窗口就绪后约半个工作日。宿主重启按获准的操作与窗口排期 |
| R08 整服务物理内存硬上限 | L2，受限域分配应被拒绝，同时核对域外服务、共享页及 UVM | 需要可在分配时约束服务器、客户端及相关物理分配的设备接口。当前已观察到客户端额度之外的服务器占用 47,984,640 字节 | 平台就绪后半个工作日可筛查一种配置，整项工期取决于强制与隔离结果 |
| 12 个图像、视频生成和内容来源方法 | L2，逐后端真实业务 | 能执行相应方法的后端、模型或账号 | 资源到位后按后端分别估时 |
| 语音听感 | 人工验收 | 已留存录音，等待试听反馈 | 随试听窗口 |
| 24 小时长稳 | 用户运行现有交接入口 | 连续设备窗口、磁盘预检和对应主包；已有第 1 小时检查点 | 实跑至少 24 小时，交接时累计 0 小时 |

本轮双包编译及四组容量已经通过，实际封包可并行推进业务短验与阶段 CI。 [当前资格](evidence/serve-integrated-recovery-release-20261213/README.md)

下一阶段功能范围已经冻结。两份 rev774 原包的 13 个客户端读取器均可复用，配置和 OpenAPI 两份 schema 需要重新封入。原生双包可以从各自父源码开始准备。管理器封包须绑定实际二进制与对应的容量资格，签封后才验证受管业务。阶段 CI 可以与受管验证并行，登记最后汇合 CI、业务回执和可回退包。当前源码的已有 L2 记录分别覆盖写作、逆序工具回填、私有 MPS 的客户端额度、启动计划、计算进程故障和宿主撤权。 [双包冻结输入](evidence/serve-host-trigger-admission-20261213/release-inputs.json) · [写作](evidence/serve-handover-writing-20261213/README.md) · [视觉回填](evidence/serve-responses-parallel-media-20261213/README.md) · [客户端额度](evidence/serve-owned-mps-20261213/README.md) · [多客户端](evidence/serve-mps-aggregate-20261213/README.md) · [启动预算](evidence/serve-mps-driver-budget-20261213/README.md) · [计算进程恢复](evidence/serve-mps-server-custody-20261213/README.md) · [可选宿主入口](evidence/serve-host-trigger-admission-20261213/README.md)

新发现的局部字段或 SDK 行为按 L1 验证，一般预留 1～2 小时；涉及真实执行、状态或调度的组合按 L2，一般预留半至一个工作日。35B-A3B 适配按用户决定暂缓。

随包项目读取器已在四版 Python SDK（同步与异步）和两版 Node SDK 上回放，170 次读回成功，20 次正确拒绝残缺旧流。两份签封程序中实际运行的 Node 读取器已分别按源码摘要核对。rev774 的六次写作取消均留下部分拒答，同一原题在该主包上等到结束后也被拒答。主线源码已在 Thor 上完成四段写作，并验证同一线程先真实拒答、随后成功转述发行记录。需要这两项行为的预构建部署按表首行安排。 [客户端回执](evidence/serve-assistant-client-readers-20261213/README.md) · [业务与输入读回](evidence/serve-handover-writing-20261213/README.md)

## 冻结版本与验收结论

### rev774 当前部署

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

## 部署阻塞与后续工作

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
| 24 小时长稳 | 用户执行，已核对预检与第 1 小时检查点 | 至少 24 小时。交接时实跑 0 小时。 [当前操作回执](evidence/serve-citations-provider-release-20261213/issued.json) |

本轮两个角色分别核对 1,148 项原生输入、9 个改动文件和 11 份 schema。四个容量样本与两份受管包已核验。 [范围及原始传输](evidence/serve-citations-provider-release-20261213/README.md)

上述时间为相应条件满足后的工程预算。新模型适配按用户决定暂缓。

## 当前设备的长稳入口

当前 rev774 的操作脚本、计划、交接文件和设备主包均已核对。请使用发行回执的 `day.operator` 和 `day.plan_sha256`。 [设备及长稳入口](evidence/serve-assistants-terminal-release-20261213/issued.json)

登记后只读预检记录可用 16.36 GiB，入口要求 12 GiB。运行前可在 Thor 复查。 [本次预检](evidence/serve-assistants-terminal-release-20261213/registration/operator-readback.json)

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-assistants-terminal-release-20261213/assistant-terminals-operator-01ad9d17c500/source/.q4t-work/day-01/audio-day.sh check
```

用户选定连续 GPU 窗口后执行以下命令。计划为 1,440 个周期、7,250 个业务请求，含 25 对音频请求；第一小时检查点为 304 个业务请求。本次交接时累计实跑 0 小时。

```sh
/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-assistants-terminal-release-20261213/assistant-terminals-operator-01ad9d17c500/source/.q4t-work/day-01/audio-day.sh run
```

## 执行规则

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

签封后、受管服务启动前，对两个包分别执行 `python3 -IB tools/ci/release_preflight.py verify-seal --package <包目录> --manifest-sha256 <冻结清单摘要> --docs <冻结源码的docs目录>`。任何独立 schema 与冻结源码不一致都会产生非零退出码并列出文件名。该检查只读取文件。 [两份实测包的拒绝及两份修正包的结果](evidence/serve-chat-uploads-release-20261212/registration/seal-preflight.json)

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
