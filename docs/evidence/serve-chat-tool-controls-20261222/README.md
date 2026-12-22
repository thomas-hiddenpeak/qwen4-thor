# Chat 工具控制与历史查回

[#1317](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1317) · A01、A07、A12 · L1 · 基线 `b459363be98a3a2c3e64a0d1f796385b25c93c8a`。
[使用与回退](../../SDK_METHOD_COMPATIBILITY.md#核对-chat-工具选择) · [八文件摘要](readback.json) · [上一包](../serve-chat-token-probabilities-20261222/README.md)

## 哪些请求会在本地停止

现代工具的空选择不能继承历史消息里的旧式函数语义。工具声明可以包含说明、参数或格式，选择中的引用只能给类型和名称。工具编译启用时，约束规划器先处理整组名称，再筛选工具。客户端现按同样的条件检查名称、声明形状、数量、选择和并行开关。参数模式与语法的完整编译仍归服务端。应用继续控制实际派发。

## 对照与边界

[51 组输入](cases.py)复用[真实项目查询回复和受控历史页](../serve-chat-stored-turn-wire-20261221/README.md)。分别对照 Chat 与 preflight 的本地 schema 和原生 CPU 请求路径。[原探针](contracts.json)默认禁用媒体，六组帧历史在媒体入口被拒。给合同探针增加显式 `allow_media` 后，[补验](enabled.json)这六组和三个对照。未开启时九组保持原判，开启时六组合法语法和普通对照通过，两个无效工具控制仍被拒绝。帧时间或来源可以语法合法，同时与原始输入不一致，后者在整轮查回时检查。没有解码媒体或放宽服务默认值。

[查回记录](readers.json.gz)使用独立 Python、四版 Python SDK 的同步与异步助手和两版 Node SDK，共 11 条路径。使用已核对的八文件包与另取的同源 Python SDK 助手，复用 [Python](../serve-chat-stored-turn-wire-20261221/read.py) 和 [Node](../serve-chat-stored-turn-wire-20261221/read.mjs) 内存传输，逐项检查详情、分页、历史标识和结果。每包分别有以下观测。

| 预期 | 旧包 `b64ef9ff578e` | 新包 `b4f04eb5d4a2` |
|---|---|---|
| 13 组合法输入 | 143 次正常交付 | 143 次正常交付 |
| 32 组无效控制 | 275 次仍交付结果，77 次先 GET 再拒绝 | 352 次均在 GET 之前拒绝 |
| 6 组历史不一致 | 66 次拒绝 | 66 次拒绝 |

所有计数都是夹具观察次数。旧包误收中包括文本终态，未实际执行工具。初版 Node 对精确数字的包装对象误判，导致 `parameters` 或 `properties` 能传入数字。修正后复核两版 Node 的全部 51 组，其他路径按参与文件摘要复用。创建、按键查回与离线检查另在双端单元测试中验证。没有发出真实业务请求、启动模型或替换 rev794。旧包或设备随包客户端需由应用补查原始请求。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1318#pullrequestreview-6457795601)指出直接离线复核普通文本时会跳过原样模式限制。两端均复现选择、并行、严格函数和自定义工具四类误收。修正后独立包改为 `b4f04eb5d4a2`，重新核对 11 条路径，保留无输入字段的历史摘要。另在两端用已录制的 Batch 成功行检查合法普通函数和不适用的工具控制。

在对应提交根目录运行 `python3 -IB docs/evidence/serve-chat-tool-controls-20261222/verify.py` 复核记录。重新采集时对每条请求分别送入 [CPU 探针](../../../tools/serve_protocol/contract_probe.cpp) 的 `chat` 和 `preflight` 入口，设置 `report_plan=true`，后者用 `request` 包裹。同一包的查回驱动接收 `cases.py` 的 `rows()` JSON。保留旧包与原请求供回退，不通过改写历史或重新创建任务绕过检查。
