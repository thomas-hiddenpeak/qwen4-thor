# 核对注册提示的生成设置

[#1385](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1385) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的生成设置) · [交付回执](change-validation.json)

## 项目标题的读回

沿用[已审批的真实文档查询](../serve-verified-project-title-20261223/README.md)。在该请求上构造模板与回包对照。
标题和引文相同的情况下，读取器仍需核实任务使用的生成设置。网络为 SDK 进程内模拟，未启动模型。
[场景](cases.py)和 [Python](client.py)、[Node](client.mjs) 记录读取器是否交出资源、应用实际交付值、
方法、路径、查询参数、头和页数。每种场景经过四版 Python 同步和异步客户端、两版 Node 客户端，
各用普通或 beta 路由与多代理头开关的四种组合。

| 对照 | 场景 | 合法交付 | 冲突被放行 | 冲突被拦截 |
|---|---:|---:|---:|---:|
| [原始读回](before.json.gz) | 33 | 120 | 1,160 | 40 |
| [修订后读回](final.json.gz) | 91 | 1,440 | 0 | 2,200 |

原始版本取自 `5de925a8670a65ec24c67bf7e8aa5fa042883134`。最初只有续读时更换模型被已有进度核对拦下。
最终集合包含原有的全部场景。400 次在发送前拒绝，其余 1,800 次冲突只读取首个资源或续流，
均未继续取输入页。按键只查会发一次带原键的 POST，禁止创建新请求。
[复核程序](verify.py)逐项核对选择器、地址、检查点位置、请求次数和交付内容。

## 原生依据与回归

[模板展开](../../../src/server/prompt_registry.cpp)先[渲染指令](../../../src/server/prompt_template.cpp)，
再按原请求整体覆盖顶层字段。按[原生计划](../../../src/server/responses_plan.cpp)和
[默认值](../../../include/q4t/server/responses_plan.h)区分推理上下文、摘要别名、显式空值及部署决定的额度。
覆盖自定义采样、文本和类型化变量、重复变量、字面花括号、空指令与无效注册记录。
保留原始请求和注册内容供后续核对，检查点仅保留所需摘要。

首轮工具回归有 13 项 Python 和 11 项 Node 失败。旧夹具只保留了注册工具，
遗漏[原任务](../../../tools/serve_responses/prompt_acceptance.py)沿用的[生成设置](../../../tools/serve_responses/acceptance.py)。
按原值补入温度 0、推理强度 none 和上限 192，未改动原始回包。补上签名断点、传输期间修改原件、
取消与完成竞争后，相关 Python 46 项和 Node 40 项通过。
恢复时沿用签发断点的读取器。新旧约束不一致时按已知响应 ID 核对原件，禁止重跑工具。
