# 核对注册提示的审核与预热

[#1389](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1389) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的审核与预热) · [交付回执](change-validation.json)

## 交付项目标题前的核对

沿用[审批和项目文档查询](../serve-verified-project-title-20261223/README.md)。固定标题及引文，组合
[六份原机记录](../serve-moderation-business-20261110/)中的审核字段和计量，构造策略与回执对照。
组合数据仅用于客户端判定，没有让模型重新审核文档。[场景](cases.py)经 [Python](client.py) 和
[Node](client.mjs) 的进程内模拟传输，按 ID、原键只查或断点续流，每个场景覆盖四个 Python 版本的
同步和异步调用、两个 Node 版本，分别切换 beta 与多代理头。

| 对照 | 场景 | 合法交付 | 冲突被放行 | 冲突被拦截 |
|---|---:|---:|---:|---:|
| [主线原版](before.json.gz) | 41 | 840 | 600 | 200 |
| [修订后](final.json.gz) | 85 | 1,200 | 0 | 2,200 |

主线取 `2e227f14a67ec0c06a59e3f9dd49279ce7b028ea`，已能发现父轮缺回执和把预热当普通回答的错误。
修订后的集合保留全部原例。880 次拒绝发生在发送前，1,320 次只读首个资源或续流，均未继续读输入页。
包含无审核报告、缺计量、计量异常、对拦截结果仍给出标题、允许评分失败和显式替换等情况。
按键只查仅发一次原键 POST。[复核程序](verify.py)核对返回值、读取次数、查询位置与请求选择器。

## 服务端依据和真实记录

[注册提示](../../../src/server/prompt_registry.cpp)的请求字段由显式顶层字段整体替换。
按[审核](../../../src/server/moderation.cpp)与[缓存](../../../src/server/prompt_cache_policy.cpp)
分别核对策略、执行状态、计量及公开设置。预热标志不随缓存设置回显。
独立测试直接使用六份原请求与原回包，再把策略移至本地注册版本。另查修改断点绑定、取消途中变更、
报告和计量只保留一个、预热输出非零等反例。独立审查后补入[推理历史](../../../tests/server_responses_input_test.cpp)影响工具目录投影、完整注册版省略缓存设置、
未完整结束的预热三类反例。首轮均能复现。修订后按生效缓存配置独立判定预热，保留空对象替换，
并区分[旧快照](../serve-prompts-business-20261110/background-replay.wire)未携带两项公开设置及现代回包遗漏配置。
Python 54 项、Node 52 项通过，六版 SDK 复跑逐项一致。

```sh
python3 -IB docs/evidence/serve-registered-moderation-20261223/verify.py
```

复跑 SDK 时在项目独占租约内追加[环境路径表](../serve-prompt-references-20261223/README.md)。
[单轮包](../serve-policy-reader-20261223/README.md)和[工具续答包](../serve-policy-package-20261223/README.md)
分别核对。旧包涉及审核的任务需保留原策略并独立核实完整回执。本次未切换设备或重跑推理。
