# 断流后核对工具续答

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#从检查点续读工具续答) · [十文件包](../serve-followup-resume-package-20261223/README.md) · [工作单](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1366)

以前可以单独续读响应流或按 ID 查实际输入。只看流式终态，无法发现最后一页换了工具结果。
本次在客户端把两步连起来。首读和续读使用相同的历史与审批。恢复时用私有游标核实事件、终态和流结束，
再从头核对实际输入。未收齐时，调用方可以用原始检查点重读，不会重发工具结果或更新应用进度。

## 复用记录与对照

* [会话中的视频工具](../serve-tool-key-inputs-20261222/README.md)使用原 SSE，在第 2 号事件后断开，另测第 0 号后断开。
* [固定父响应的项目标题](../serve-followup-structured-20261222/README.md)使用已存 JSON、MCP 审批、函数结果和原文。
  为测断流显式构造事件，在第 0 号后续读。首次构造省略了中间输出，读取器拒绝。
  保留为 `doc/missing-items`，补全调用与消息事件后才得到标题和引用。
* [构造器](cases.py)另含错误租户作用域、父 ID、修改提交、页预算不足、跳号、无终态、失败、
  类型声明变化、审批反转、前序或最后结果冲突和两处断线。对照已知 ID 的 GET 与原键只查。
* 4 版 Python 各测同步和异步，2 版 Node 各测一次。每种入口有 37 个场景，
  分别取普通与 beta、开启与关闭多代理头的四种组合。逐条检查方法、路径、游标、分页、选择器与交付值。
  在内存传输上共 1,480 项，360 项交付，960 项拒绝，160 项断线未交付。
  成功数含末页中断后应用明确重读的 80 项，两次请求序列相同。3,440 次 GET，
  80 次 POST 均为对照的原键只查。没有新建或执行工具。
* 只证明上述 SDK 与回放的合同。多代理头仅核实传递。没有运行新模型、多代理业务或外部账户。
  应用仍需按独立原件确认业务值。服务端、登记和持久化未改。

## 复核

在仓库根目录运行 `python3 -IB docs/evidence/serve-followup-resume-20261223/verify.py`，
重建样本并逐项核对[回放记录](observed.json.gz)。
实际回放给该命令追加 SDK 路径表，键为 [VERSIONS](verify.py) 的完整名称，
值为 Python 解释器或 Node 的 openai 包目录的绝对路径。整个驱动按项目规则持独占租约。
Python 与 Node 定向单元分别通过 15 和 11 项。TypeScript 5.9.3 使用
`--strict --exactOptionalPropertyTypes --module NodeNext --target ES2022 --noEmit` 检查 [contract.mts](contract.mts)。
回退时按原 ID 核对全部输入，保留最初的请求、检查点、读取器及配置。
