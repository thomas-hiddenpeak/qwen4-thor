# 当前交付队列与验收分级

适用部署为一台 Thor 上的原生 LLM 服务，覆盖内网客户端使用原生 TLS、
Chat 或 Responses、JSON 或 SSE、工具回填，以及在已验配置下的停止、恢复和回退。
原生服务可以独立运行。客户需要外部入口时可接自己的网关。

## 冻结版本与验收结论

2026-12-12，Thor 已登记 rev762。主包清单 SHA-256 为 `9ca21825bb578ff5957dd1c140c797824e9f64f3509fbe9ec5bb08a8d9ef6ac3`，独立回退包为 `621840da494f8454266c77c0b8f0aee8af55b057cdf3ff4590ac93a17f94b31a`。登记期间服务意图为 `STOPPED`，模型启动 0 次，13 份受保护状态一致。 [设备回执](evidence/serve-video-software-codecs-20261211/issued.json)

两包的原生源码分别从对应 rev760 源码还原，分别核对 1,131 个源码输入。相对各自父包，三个运行时文件的改动涉及视频声明和解码。候选的四组原生 TLS 和两份正式服务共实测 6 次启动、12 次生成、40 个 HTTP 请求。两包均正常停服、回收进程并释放端口。恢复出的前版容量配置和两条独立回退来源已核对。 [原生 HTTP](evidence/serve-video-software-codecs-20261211/device.json) · [服务生命周期](evidence/serve-video-software-codecs-20261211/managed.json) · [包与回退来源](evidence/serve-video-software-codecs-20261211/packages.json)

普通 Chat 的两份服务各有 JSON 与 SSE 原始回包。本轮针对当前的两份 schema 和两个读取器复核 6 个实际回包、18 帧。工具回填复用各自父包的 2 次真实项目查询、4 轮生成和两份匹配答案。Responses JSON 和 SSE 的逐帧终态取自本次视频候选本身。四个 Python SDK 对同批 36 份原始回包完成 144 次本机 HTTP 交换。客户端补验和本次冻结均新增 0 次模型启动。 [Chat 原始回包校验](evidence/serve-chat-usage-contract-20261211/verify_actual_wire.py) · [工具闭环](evidence/serve-chatkit-feedback-visibility-20261211/managed.json) · [Python SDK](evidence/serve-video-software-codecs-20261211/python-sdk.json)

原管理器在 rev760 显式升级时拒绝了这次已验的视频声明。修复后，同一原生 `q4t service` 管理入口使用源码已合入的独立工具快照完成原事务，SHA-256 为 `6b7c04624b4540c366380200d6b376097a18ef56cbeb792140b207e9d3dd3101`。阶段 CI 与设备登记并行。首次运行通过构建和公开主机合同，随后查出源码清单仍引用旧迁移器。修正清单和 PR 检查后，综合 CI 已完整通过。修订只涉及 6 个审计、合并检查和文档文件，已逐项核对安装的 294 个管理器文件。 [首次失败](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48844996600) · [完成的阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48851955645) · [清单修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/443)

两份已签封包内的旧管理器仍会拒绝从 rev760 发起这次升级。需要重做该升级时使用保留的 `.q4t-work/serve-video-profile-upgrade-20261212/entry/q4t service publish`，按原命令传入状态目录、期望版本、发行及包身份。两份包各自的启动、业务就绪及正常停止已在登记前实测。登记后用默认包自身的入口检查了停止状态、服务配置以及主包和独立回退包的登记。本次登记新增模型启动和接管均为 0 次。下一次运行时综合发行将核对随新双包交付的管理器已包含此修复。已交接的独立管理程序与相邻的 `service-tools/current` 必须一起保留，`--package` 只选择操作目标。 [入口选择](../README.md#核对实际执行的服务管理代码) · [管理器修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/442) · [真实登记及原拒绝](evidence/serve-video-profile-upgrade-20261212/registration/transfer.json)

## 有限队列

| 交付物与本轮结果 | 验收级别 | 必要依赖 | 工作时间估算 |
|---|---|---|---|
| 0 · 在途发行已完成，rev762 成为冻结基线 | L3，沿用已测双包、停止态登记和独立回退 | 主、回退包的实际资格，设备登记独占 | 本轮已完成 |
| 1 · 局部合同可以独立合入，主线要求 PR 和 `host-contracts` | L1，合并结果的实际差异、受影响单元、依赖和证据失配反例 | 源码和直接合同。检查通过即可合入 | 已映射的局部改动预留 1–2 小时。本轮 PR 检查用时 23 秒或 41 秒 |
| 2 · 已修复 1 个实际部署阻塞，冻结范围内未留已知阻塞 | L1 核对回包、源码谱系及独立回退。L2 验证两组真实配置和停服升级 | 实机需冻结的受影响包或配置。源码、已有回包及测试准备可并行 | 证据核对预算 1–2 小时，已完成。若发现可复现核心错误，预计 0.5–1 个工作日定向修复与实测 |
| 3 · 复用 rev762。下一次运行时综合发行核对双包已含迁移器修复 | 有需部署的运行时差异时进入 L3，集中完整 CI、双包资格、相关业务与回退、设备登记各一次 | 冻结候选、适用的 L2 结果、可回退包和设备窗口 | 本轮阶段 CI 首次失败、修正后通过，成功登记 1 次，审计修正新增封包和登记 0 次。下一个有运行时改动的候选预留 0.5–1 个工作日 |

后续开发可直接基于已登记版本。独立的源码、合同和验证准备与 CI 或发行并行。共享 GPU 的实测和同一套设备状态的写入需要互斥。新问题按实际部署影响入队。若同时出现多个部署阻塞，先记录全部缺陷并重排优先级。模型适配依用户决定暂缓。

队列 1 已按 L1 修复 Node Chat 客户端的回包写入、取消与上限。两版官方 SDK 共 16 次回放复用原生服务的工具 JSON 和 SSE。当前可以从源码使用修复，下一次综合发行统一纳入双包。 [用法与复验](AGENT_TOOL_CLIENT_2026-11-02.md#node-客户端保存-chat-原始响应)

Responses 的 Node 命令事件声明也已按 L1 通过两版严格编译。补齐真实流证据使用一次就绪的 rev762 实例和 10 个只读 GET。六版客户端所需的后续交换均复用同批回包，源码声明可独立交付。 [工具流覆盖](evidence/serve-stored-tool-wire-20261212/summary.json)

接受交错助手正文与拒答涉及提示、音频历史及持久化读回，已按 L2 完成 12 项原生合同和一次候选实机业务。普通 Chat 的冻结部署仍可使用 rev762。依赖混合历史的应用可基于已验源码开发，设备交付依赖队列 3 的下一次综合发行，预计 0.5–1 个工作日的发行窗口。 [请求与读回合同](SDK_METHOD_COMPATIBILITY.md#chat-助手历史中的正文与拒答) · [原生 TLS 工具闭环](evidence/serve-chat-mixed-history-20261212/device.json)

Uploads 的媒体类型参数在源码中已修复。L1 对照原请求及公开 schema，L2 在 Thor 的真实文件存储上验证两个 SDK、重开存储后的完成重试和跨租户读取，GPU 使用次数为零。依赖带参数上传的设备部署与上述 Chat 修复共用队列 3 的综合发行窗口。 [适用版本与验收](SDK_METHOD_COMPATIBILITY.md#分块上传的媒体类型)

队列 3 已对照两份已登记包冻结源码范围。主包的 1,131 个原生协议构建输入中有 8 个变化，分别属于 Chat 历史（5）和 Uploads（3）。独立回退包与主线另有 3 个原有 Evals 评分源码差异，发行时应在各自来源应用相同的 8 项修复。每包另有 13 个 SDK 文件中的 2 个变化（Node Chat 客户端、Responses 流事件类型）和 170 个服务管理文件中的 1 个变化（显式配置迁移器）。引擎随附的 20 个工具文件均一致。打包前按此清单复核，综合 CI、双包资格、业务及回退后再登记。 [逐文件摘要](evidence/serve-upload-media-parameters-20261212/release-scope.json) · [从封包复核](evidence/serve-upload-media-parameters-20261212/scope.py)

上一个纯客户端交接在旧工作流中分别占用 49 分 30 秒和 38 分 45 秒的 runner。在新的普通 PR 上，生产 Chat 输出解析及分级规则的检查已在 41 秒内完成。两个读数来自不同提交，用于说明实际执行范围与排队成本。 [旧客户端检查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/440/checks) · [新定向检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/48834395820/job/150157087355)

队列 3 的源码冻结点为 `b68b54ad01c626ee84781cd6f04e54091603edc5`。后续 L1 已补齐 Node 的压缩进度类型，源码客户端可独立使用。两版 SDK 复用了同一份 111 帧的实机 SSE。 [冻结提交](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/448) · [L1 结果](evidence/serve-node-compaction-type-20261212/node.json)

## 部署阻塞与后续工作

| 场景 | 处置 |
|---|---|
| 单 Thor 常规 LLM 服务 | 已有原生 TLS、工具回填、SSE 和可回退发行证据。阻塞条件是这些真实入口发生可复现的错误、状态丢失、停止意图被破坏、错误重启或无法回退。优先修复确证的阻塞。 [业务与回退](evidence/serve-chatkit-feedback-visibility-20261211/issued.json) |
| 要求 NVML 从冷启动起就不可用，或要求系统级 GPU 物理硬配额 | R07/R08/R09 的实机冷启、物理记账、资源压力与宿主入口组合仍开放。这些承诺只在相关部署启用时构成阻塞；真实故障冷启动待用户安排维护窗口。 [资源验证](evidence/serve-managed-weight-charge-20261204/delivery.json) |
| 媒体生成、内容来源检测、云账号和客户端长尾 | 保留 12 个缺少真实后端的方法、第三方真实账号授权/分页、ChatKit 与 SDK 的剩余字段和故障组合。219/231 个方法已有预期成功状态的声明，实际业务证据逐项记录。保留语音质量失败、听感待验和用户执行的 24 小时长稳。 [逐项台账](serve-master-goals-v2.json) |

本次综合候选冻结在 b68b54ad 的 Chat 历史、分块上传、两个客户端文件和升级管理器。封包预检补出容量恢复记录这一实际依赖。双包各自完成两组容量实测后即可并行执行完整阶段 CI 和正式封包业务。设备登记依赖两项成功及上一版仍可回退。另行合入的 Node 压缩事件声明沿用源码交付，不进入本次封包。 [候选业务与保留的失败](evidence/serve-chat-uploads-release-20261212/README.md)

## 执行规则

* **L1 局部变更。** 运行受影响单元、合同、正反例。复用证据时核对依赖源码、测试、输入及相关协议版本。客户端回放标明传输方式。改文档只检查新增引用和机器可读文件。
* **L2 关键变更。** 推理、内存和调度、持久状态、进程恢复、安装与安全接入变更，验证相应实机业务及边界组合。纯主机持久化故障可以用真实 Thor 文件系统；GPU 工作走项目独占租约。只在容量或包身份确实改变时增加相应组合。性能优化继续遵循既有性能评估规范。
* **L3 阶段发行。** 候选只使用一个固定源码提交；手工运行 Phase host contracts，或推送显式 `q4t-rc-*` 标签。同一候选复用已经成功的完整运行。发行保留可回退包和设备身份；仅实际受影响的业务重做实机测试。完整主机 CI 与双包登记集中在这一步。切换时已逐字节比对旧版与阶段版的完整 job，自运行机配置到最后一步均一致。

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
当原生单元或实机组合已经在 Thor 运行，提交一份 `docs/evidence/<阶段>/change-validation.json`，
或者用 `Q4T-Evidence: docs/evidence/<阶段>/change-validation.json` 引用已有回执。
`inputs` 与 `artifacts` 均是仓库相对路径到 SHA-256 的映射，记录直接源码、
相关构建和传递依赖、测试、原始结果及核对脚本。已删除的输入使用字符串 `deleted`。
`verify` 指向可在 CPU 上复核原始结果的脚本。L2 另附 `device.kind` 和
`device.record`，普通 GPU 使用 `gpu-lease` 原始完成记录；纯主机及专门的
冷启动场景使用 `thor-host` 的 `arch`、`model` 身份和独立核对真实业务的脚本。
回执的 `level` 取 1 或 2。所列证据失配、原测试为空或校验器失败均阻止相关合并。
