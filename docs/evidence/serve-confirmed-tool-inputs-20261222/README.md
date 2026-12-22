# 只读核对可变会话续答的完整输入

[A07、A08、A12、Q01 · #1326](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1326)。
按[操作手册](../../SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)
使用同一提交的 [Python](../../../tools/serve_responses/tool_input_recovery.py) 或
[Node](../../../tools/serve_responses/tool_input_recovery.mjs) 源码及对应的两个读取器。
原八文件独立包 `0d3163fc5e17` 和 rev794 均未更换。新入口需完整源码。
回退时保留原提交、操作、输入快照和响应 ID，使用[本地比对](../serve-implicit-tool-targets-20261222/README.md)
前独立核实实际条目所属轮次。缺少来源就保留未决状态。

## 本轮范围

[原生存储](../../../src/server/responses_state.cpp)按提交前会话历史和本轮输入形成 `history`。
[输入列表](../../../src/server/responses_api.cpp)读这份固定历史。
[原生翻页](../../../src/server/conversation_state.cpp)按选定方向从游标之后连续返回，
每次最多 100 条。按已保存的续答 ID 核对终态、原会话、提交前记录、父调用及原结果，
只在全部一致后交出回答。读取不写状态、不派发工具，不替应用保存进度。
仅凭当前会话页或最后几条相似结果不能证明本轮范围。

## 证据

[实机视频业务](../serve-tool-video-20261220/README.md)保留提交前四条、逆序回填两条和最终回答。
[样本生成器](cases.py)核对调用与原输入，去掉回答后，按上述原生范围构造分页回包。
续答来自[既有查回记录](../serve-tool-followup-recovery-20261221/README.md)。
隐式调用、换绑、断线和分页是派生对照。使用内存传输，未连接运行中服务。

[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 各含同步和异步，
[Node](client.mjs) 6.34.0 和 7.47.0 各一模式。每个模式分别核对普通与 beta 查询。

| [记录](observed.json.gz) | 次数 | 通过条件 |
|---|---:|---|
| 交出结构化回答 | 140 | 版本 794、起始红色、结束蓝色完全吻合。含单页、跨页、隐式目标、显式重读与调用中改动参数 |
| 拒绝 | 380 | 响应或会话不符、已改写的前序或工具结果、游标冲突、漏页、错序、并发插入与预算不足均不能交付 |
| 中途断线 | 20 | 第二页读取失败立即上报。即使客户端有重试配置也没有追加读取，显式重读从第一步开始 |

共 540 项、1,440 次 GET。记录逐项核对响应 ID、普通及 beta 选择、方向、页容量与上页末 ID。
20 项快照对照在首次请求时改动原客户端地址与测试密钥、清空调用方数组并调换目标顺序，
后续仍读取先前选择的对象。该测试只覆盖指定 SDK 和受控测试传输，应用仍负责可信连接与租户选择。
没有生成、写入或模型启动。

## 复核

仓库根目录执行 `python3 -IB docs/evidence/serve-confirmed-tool-inputs-20261222/verify.py`。
[校验器](verify.py)会复建输入、核对上述记录。绑定文件见[检查记录](change-validation.json)。
重新采集时在独立目录准备六个 SDK，在项目租约内给脚本追加路径表。
表中 Python 项指向解释器，Node 项指向包目录，键为脚本列出的版本名。
