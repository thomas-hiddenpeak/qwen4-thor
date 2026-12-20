# 工具发现之后的非成功终态

[#955](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/955) · L1 · [读取和恢复](../../SDK_METHOD_COMPATIBILITY.md#托管检索或执行已返回后发生中断)

独立客户端 `ce0b23fbcf3ace03538a44409c5b592eed7e5739dca56e0511e529a472132334`。回退到
[`abf5ea204622a2b14705394a49051d7e8b34c01997d2088c2478aff157c50bc9`](../serve-appended-actions-20261220/README.md) 时，
应用须自行比对中断前已见的搜索、结果及原始声明。两包各八个文件，
[回读](readback.json)仅 Python 和 Node 的 Responses 读取器有变化，无需切换 rev794。

## 为什么核对

原生 [RunToolSearches](../../../src/server/responses_tool_search_execution.cpp)
逐次发表完整的服务器调用和结果，按预算跳过的调用会标为 incomplete，客户端调用等待外部回填。
[开始和结束事件](../../../src/server/responses_tool_search_output.cpp)给出的执行方和调用身份不能改变。
出现失败、截断或取消时，旧读取器会接受结果缺失、工具被换掉或命名空间下的参数及严格性发生变化。

现按可见的原请求逐一检查已发表的搜索。取消可留下只有空参数的进行中调用，失败时可缺少未执行调用的
结束帧。旧日志若只有序号 0 的失败资源，仍核对资源内部配对。对只有上一轮 ID 的历史不推断不可见的工具声明。
未成功的响应不产出可执行的客户端调用。发生冲突时游标不越过尚未核验的输出。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/956#pullrequestreview-6427234089)
发现客户端非对象参数和预算跳过的多字节路径被误拒，另有缺失结束帧的非空参数被误收。
新增 340 组对照。按[原生声明](../../../src/server/responses_tool_search.cpp)区分客户端 JSON 根类型，
只对已执行的服务器路径追加字节上限。完整失败流缺少结束帧时只接受原始空参数。
成功终态和非基本多文种平面的字符另以两端单元检查。

## 对照和复核

[场景](cases.py)复用 [Thor 工具发现](../serve-tool-discovery-business-20261113/business.tar.gz)
的命名空间函数和自定义工具记录，以及[会话](../serve-conversation-public-shapes-20261218/native.json.gz)
中省略 strict 的开发者声明及其公开视图。中断点、非成功终态和故意改坏的字段由脚本构造。
未重跑模型，未连接服务或执行工具。无新增实机故障或模型质量结论。

Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口以及 Node 6.34.0、7.47.0
各跑 160 例。两包 1,600 组配对中新增拒绝 720 组冲突。720 组合法记录继续可读，160 组仍被拒绝。

| 路径 | 配对 | 纠正误收 |
|---|---:|---:|
| 按 ID 读取 | 870 | 450 |
| 流中断后按同一 ID 查回 | 510 | 180 |
| 从头读取 SSE | 120 | 50 |
| beta 从序号 5 之后续读 | 100 | 40 |

在仓库根目录运行 `python3 -IB docs/evidence/serve-discovery-interruptions-20261220/verify.py` 复核
[观测](observed.json.gz)中的请求、终态和游标。实跑内存回放时，将两个已核验独立包分别解压到
同一目录下的 `old` 和 `new`，保留相对路径。为同一命令追加 `--directory 该目录 --sdk 版本配置.json`。
配置键为 `python-版本`、`node-版本`，值分别为对应 Python 解释器路径、含 index.mjs 的 openai 包目录。
[校验清单](change-validation.json)固定输入文件和本轮证据。
