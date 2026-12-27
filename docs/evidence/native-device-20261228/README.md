# rev798 · C/C++ 主备设备交接

2026-12-28，Jetson AGX Thor。**已完成参考设备停机登记**，服务意图为
`STOPPED`。本次登记没有启动模型，亦未启动 24 小时验证。
[登记回执](issued.json) · [在机观察](host.json) · [双包及核准摘要](binding.json)
· [阶段检查](phase.json) · [使用说明](../../SERVE_ACCESS.md#rev798-托管操作)

这是本机私有交付。GitHub 上的
[独立推理预发行版](https://github.com/thomas-hiddenpeak/qwen4-thor/releases/tag/q4t-serve-rev796-preview.1)
保持原样。模型、客户配置、凭据、核准原文、完整业务和设备包留在设备私有区。

## 对照安装

| 核对项 | 主包 | 自动回退包 |
|---|---|---|
| 引擎来源 | `f09a55ad7` | `b006a0f3a` |
| 服务清单 | `a6c06de16cf07c8f95be17a6237f53796f0dcbc95042aa8700e975dfa782280f` | `eb33e86b81abd4e207155189ce074e8dc0abb4dca692fb090a55f68d22b977ea` |
| 推理程序 | `996d220e07ec2e9ad1a8c51c5408be65f952437f37d20021a8a655dca0ff6fe4` | `5f22dfff17ab80ee1be73f19554ed0686e36da74f12466195cb1480423d5b4b7` |
| 发行文件 | `d9ac1119788cef15b7edde227d20d72b2f52ebbcac94e69427551ed1f1b4ae81` | `f7ce4ad9e0fc4ba57726716926aabf71b1a5cf96e4a06a5b5d3a468948504750` |
| 实测外部客户端 | OpenAI Python 2.8.1 | OpenAI Python 2.33.0 |

两包共用七个控制程序和三个 Live 程序。分发器 `bin/q4t` 的 SHA-256 是
`8f9e07ea8faaff0b4a4b3d549e9c3970e280599295433f3d10f8879ba8f9f040`。
[程序比对](../native-control-rebind-20261228/binding.json)列出各自的执行文件。
控制程序来源见 [#1661](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1661)。
[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/52162116990)
使用合并后的 `2f811642e`。后续 `9855c706c` 只增加证据与文档。
两份生产发行记录分别绑定各自引擎提交，避免混淆控制程序、引擎和审阅提交。

## 独立客户端与持久任务

两个 v29/v12 包各含 20 个文件。两份清单与实际目录已逐件核对。
本批不再从服务目录提供脚本客户端。[三个独立归档](clients.json)已分别通过
`tools/ci/client_handoff.py` 的 `--check` 和解包后的 `--check-files`，共 8、10、16 个文件。新应用按[独立包](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)
选用代码，旧任务继续使用配套版本。核对[本机协议](host.json)和
[六个迁移方向](../native-admission-20261228/README.md)中的网关、引擎和协议摘要。
只读项目任务可从原 rev796 显式迁往本批，或在本批之间迁移。
服务停机回退到 rev796 时，已迁移任务无法直接迁回。保留原快照和新任务账本。
现有发行查询客户端已离线核对两代回执的第 4 至 6 行及引用，摘要不符时拒绝读取。

## 阶段 CI 与首次失败

[首次执行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/52162116990/attempts/1)
65 个 CTest 项通过 64 个。失败组 4,655 个用例中有一个 MCP 资源容量用例
在 `ProposeResource` 报 `object_timeout`。对象命令尚未入队，日志无法确定
触发超时的原因，也无法确定循环轮次。[首次失败与本机复核](initial.json)保留首轮结果、
日志摘要和各进程耗时。本机 Thor 上仅运行原容量、并发准许、预留收尾空间和
数量限制四项 CPU 用例，全部通过，未能复现。保留原 8 秒操作时限和 2 秒 I/O 时限。
[第二次执行](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/52162116990/attempts/2)
在相同提交上重新构建并运行完整阶段检查，成功后才执行登记。未修改生产代码或用例。
本机可对标准 host 测试程序用 `--required-list` 传入
[四个用例名称](initial.json)中的 `local.tests[].name`，每行一个。

## 实际核验

- [常规与轻量容量](../native-admission-20261228/README.md)保持原门槛。
  [容量证据](../native-capacity-proof-20261228/README.md)和
  [两组实机业务](../native-live-proof-20261228/README.md)覆盖相同引擎及工作进程。
  控制程序变化后重建两份清单，使用上表最终身份完成以下托管验收。
- [项目工具查询](../native-control-rebind-20261228/README.md)使用保留的 rev796
  独立客户端读取器和两版 SDK。在隔离状态下，各包完成两次模型请求、工具回填、
  51 个流事件、查回和异客户 404。读取器及 SDK 留作外部客户端，无需随服务启动。
- [故障及媒体](../native-pair-recovery-20261228/README.md)验证观察进程替换、
  一次实际主到备切换和再次故障后的保护，以及两包 OpenAI Node 7.47.0 的
  Opus 会话创建、跨客户拒绝及关闭。双向资格与停机事务另行核验。
- 正式提案重新绑定本机服务、主备发行文件和原始业务，管理员核准有序对
  `1f6a549f61cd09600fca044e2d9b69cf18e4519fa502ef8a9a466c3cc3764c19`。
  两份独立的 UID 0、0444 文件由服务账户只读。两份原文 SHA-256 均为
  `e8f8babe1381937e438ac129cab48a3a677d12c5ccc8e837f97dfa184ec4fcc9`。
  任何输入或路径变化均须重算相应方向并重新核准。试验提案未用于生产。
- 登记前复核 472 个路径，备份并读回 178 份状态文件。在完整独占租约下重新比对
  `managed-deployment-plan`。按批准的
  `31cbe8a28bf7e264525292969a933850788c94021e4279d0fbae888b83570691`
  各移存一份旧意图、旧登记和旧程序代，逐项复核原件及文件身份。
  `managed-deploy` 按同一请求签发新周期并登记。发布 796 → 798，
  版本 327 → 328，容量 198 → 199。核对默认链接、两份清单、两份发行记录、
  实际核准、选择与状态、13 份客户和恢复状态、旧代内容与原周期检查点。
  旧版两代均留在原路径。监控为定期采样，无法排除短于采样间隔的干扰。

## 登记后核对的首次失败

`managed-deploy` 已一次返回 `registered`、`published`、`durable` 且没有重放。
随后外部核对脚本错误地要求新签发周期生成独立的跨根检查点文件。
[原首次命令状态](host.json)保留 `COMMAND_FAILED`。15 次 NVML 观察及退出均正常，
没有将该命令记为通过。此前的只读预览另有 7 次采样。

[新签发路径](../../../src/service/native_version_transfer.cpp)将旧策略完整保存在
新登记的 `previous` 字段中。切换到已有周期时才另存绑定检查点。
第二次只运行只读复核，没有重新安装、移存、签发或部署。旧候选、新登记中的
`previous`、登记前版本快照三者相同，新候选也与现行策略一致。此阶段独占租约
6 次采样完成，操作前后 485 个路径不变。两次核对之间已释放锁，分开保留记录。

## 运维和回退

本机私有核对单、发行文件和接续记录在
`.q4t-work/native-device-20261228/`。核准包在
`.q4t-work/native-control-rebind-20261228/candidate/`。这些目录与旧版安装均须长期保留。
运行前检查实际状态和授权。直接推理使用 `build/q4t serve`。
托管服务使用核准包的 `bin/q4t service`，按私有交接记录取绝对路径、服务标识、
周期和修订。当前策略为回环 HTTP，进程模式，常规容量。启用 TLS、外部网关和
资源组需按实际策略分别验证。不要在已登记包内替换单个文件。

自动切换限于本批原生双包。切回 rev796 须停机并检查数据格式可读、最新客户策略、
旧包完整性、目标代与旧检查点。先核对本次源周期和目标周期，按当前容量计划处理
必要的历史移存，再用[跨周期命令](../../SERVE_ACCESS.md#在已登记的控制根之间迁移)
执行 `managed-rollback`。回到本版使用保留周期和 `managed-publish`。
中断后只用原请求和参数续办。禁止覆盖现有账本、重发待决业务或把旧周期改成新周期。
保留 rev794、rev796 的原配置、原始数据、管理器和 Python 环境。
涉及新格式或新能力的业务，先核实兼容性，不可直接写回老包。

## 边界与复核

首版仍依赖已核对的[原生库及媒体插件](../native-runtime-audit-20261228/README.md)。
CPython 和 QuickJS 限于隔离的用户程序。托管管理与自恢复不依赖解释器、nginx 或 systemd。
方法表沿用前次声明，覆盖范围不等同全量实测。12 项外部后端、真实账户、试听、
R07 维护、R08 物理硬上限和 R09 宿主重启继续保留。旧长稳操作脚本只适用于旧版。
当前版本需要适配并验证等价测试驱动，用户负责实际长稳窗口。

从仓库根执行以下命令。首条只核对公开记录间的一致性。第二条仅用于本次登记后
保持相同状态的参考设备。两条均不启动模型，实际运行管理器无需这些研发工具。

```sh
python3 -IB docs/evidence/native-device-20261228/verify.py
python3 -IB tools/ci/serve_handoff.py --check --installed build
```
