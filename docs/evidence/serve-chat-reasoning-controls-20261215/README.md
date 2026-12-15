# Chat 生成控制与工具恢复

Python 与 Node 源码读取器 L1、Thor 本机日志恢复与旧任务迁移 L2 通过。录制报文和模拟传输只用于协议与恢复验证。本次没有模型启动、真实工具执行或设备发行。

## 问题

[初次对照](before.txt)中，思考预算和预测用量的内部数字成立，但修改对应请求控制后旧客户端仍然交出结果。服务端会按原请求输出思考上限和预测用量。输出审核拦截保留生成计数，输入审核提前拦截则没有生成用量。

新版[客户端](../../AGENT_TOOL_CLIENT_2026-11-02.md)逐个检查候选是否遵守推理字段和隐藏设置。若回包提供用量，核对预算上限及预测计数是否符合原始请求。未开启用量的流可省略用量。客户端无法由预测计数推断模型是否逐字采用预测文本。

## 结果

- [Python](candidate.json)、[Node 6.34.0](node-6.34.0.json) 和 [Node 7.47.0](node-7.47.0.json) 各通过 9 个原始案例，拒绝 30 个错误副本。使用[思考预算](../serve-thinking-budget-http-20261103/README.md)的 6 组原始 SDK 请求和报文，以及[预测](../serve-prediction-20261108/README.md)的 3 组真实请求和报文。重建 SDK 的 JSON 正文时展开 `extra_body`，不传输跟踪头。模拟传输逐条检查实际提交的正文。[旧源码](original.json)、[主包](primary.json)与[回退包](fallback.json)此前接受这 30 组错配。原始回答正确。
- [原日志投影](candidate-auto.json)中的服务端自动 ID 不可充当客户端取消凭据。保留 6 份拒绝记录。另在私有测试目录用调用方 ID、成对令牌和夹具历史重建 6 份日志，完整重读并核对除 ID 外的回包。旧版[全数交出待执行工具](original-journal.json)，新版[只交出正确的一次](candidate-journal.json)。未向工具发出调用。
- [任务迁移](upgrade.json)绑定前一版源码的 18 份文件。用临时 SQLite 和模拟模型传输检查已完成、待工具、请求结果未知与工具结果未知四种状态。无自动重试或重复读取。客户有历史任务时按[显式迁移流程](../../../tools/project_tasks/README.md)操作。
- Python 相关用例 207 项通过，含 4 项迁移。两个版本的 Node 首轮各通过 105 项并失败 2 项。回放的已登记答案有零预算，但原测试请求省略了预算。另一项测试为有预测用量的回答配了普通请求。保留[首轮 6.x](first-node6.log.gz)和[首轮 7.x](first-node7.log.gz)，仅修正对应请求，保留原回包和断言。随后两版各通过 107 项。[清单](inventory.json)通过 41 项变异检查。
- [设备核对](thor.json)确认 rev784 主备包及各 13 份客户端文件。[发行预检](plan.json)各比较 203 项，仍只涉及 Chat 和 Responses 的 Python、Node 四个读取器。继续使用原有综合发行条件。

在本提交运行 `python3 -IB docs/evidence/serve-chat-reasoning-controls-20261215/verify.py` 可复核 Python 报文、日志和迁移，并比对 Node 结果。Node 回放使用[已提交的 SDK 驱动](../serve-chat-structured-receipt-20261215/replay.mjs)及 `replay.py --fixtures` 的输出。
