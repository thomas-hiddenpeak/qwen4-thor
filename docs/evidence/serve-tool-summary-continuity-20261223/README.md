# 工具摘要候选的六向只读任务续答

[#1465](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1465) 将
[两套新引擎和四份容量记录](../serve-tool-delivery-20261223/README.md)签封到独立目录，
从 rev794 原主备各中断两条项目查询，在两个候选包分别续答。另两条在新角色间双向续答。
本轮不切换设备。实际登记继续使用 [rev794](../serve-combined-delivery-20261217/issued.json)。

## 使用范围

仅覆盖主模型名 `qwen3.8-flash-next` 和已审核的只读项目查询。先按[迁移手册](../../../tools/project_tasks/README.md)备份，为每条任务显式规划、执行。
使用[完整协议、程序和封包摘要](baseline.json)核对来源和目标。表中为协议前缀。

| 原任务 | 可以显式迁往 | 实机结果 |
|---|---|---|
| rev794 主包 `9a8a826e` | 新主包 `6d3997e3`、新回退包 `8b9766fe` | 各一次 |
| rev794 回退包 `86e0c8cb` | 新主包 `6d3997e3`、新回退包 `8b9766fe` | 各一次 |
| 新主包 `6d3997e3` | 新回退包 `8b9766fe` | 一次 |
| 新回退包 `8b9766fe` | 新主包 `6d3997e3` | 一次 |

保留[原候选的独立许可](../serve-registered-continuity-20261223/README.md)。
本次没有授予从原候选直接移到新候选或从新候选降回 rev794 的许可。
请求或工具结果未知时继续等待确认，禁止自动重试。
回退时保留各自可读的程序、原始账本和快照，不能用切换服务替代迁移。

## 验收依据

- [双包身份](packages.json)按 rev794 两条父链核对。两套随包管理器均来自 `919c59fe1`，客户端来自 `24ea9c873`。
  每包 208 个交付文件、11 份声明和 18 个客户端文件。签封前后逐件比对四份容量记录和迁移许可。
  [独立读回](seal-readback.json)两侧退出码为 0，文件未改写。正式命令行核对分发计划摘要。
- [原登记检查](preflight-before.json)拒绝六个方向。比对 130 项协议输入变动、保留的 3 项 Evals 差异和 2 项入口变动。
  在隔离工作区追加[六向许可](preflight.json)，保留[原任务运行文件](source-history.tar.gz)和[协议来源](records.tar.gz)。
  [54 项合同](contracts.json)覆盖反向许可、预算、未知结果和进程中断。[六组八次往返](roundtrip.json)不重置预算。
- [实机租约](lease.json)用时 267.37 秒，5 次模型启动、12 条 TLS Chat。
  6 条任务都在工具结果持久化后中断，续答读取该结果，各自只读一次项目文档。
  [事件](tasks.json)、[脱敏交换](wire.json.gz)和[退出记账](accounting.json)按请求 ID 核对。
  最终回答包含模型架构和原始行号引用，端口释放，13 项在机保护记录未变。
- 在本提交的仓库根运行 `python3 -IB docs/evidence/serve-tool-summary-continuity-20261223/verify.py` 可离线复核。
  运行库身份包含两份登记表，后续追加许可时请在对应提交复核。

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51354495505)覆盖 `a418e88a3`，
通过 4,617 项主机合同和 65 组 CTest。后加的两条管理器绑定和本次迁移登记须在发行前核对。
仍需复核签封后的 Responses 压缩、其余部署条件和托管回退。
