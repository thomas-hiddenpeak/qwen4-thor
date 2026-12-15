# Chat 工具调用 ID 和名称

应用应在执行工具前解析完整回答并核对全批调用。旧客户端可能接受下一轮无法回填的调用，影响有副作用的工具。现在 Python 和 Node 在 JSON、流式分片、执行准备和结果回填时都检查标识。Python 从磁盘重开调用日志时也复用这一规则。已有执行记录发生冲突时，先核对业务侧执行情况，避免重复调用。

## 独立客户端

当前包为 `build/serve-chat-tool-identity-20261216/q4t-chat-responses-handoff.tar.gz`，SHA-256 为 `b9beadb9c8c7a94e3a9036ba77c06f9d6a53ac82bcd3609c83e95d9269a0d641`。
可在本次提交上按[打包说明](../serve-tool-history-handoff-20261216/README.md#如何接入)重建。
[文件比对](readback.json)显示从[上次包](../serve-mcp-approval-correlation-20261216/README.md)只更新两个 Chat 客户端，Responses 的三组工具回填检查都保留。
两份 rev790 随包 Chat 客户端仍为原版。需要内置的部署依赖下一次综合发行。独立包可以立即采用。

| 字段 | 原生历史和两个客户端的规则 |
|---|---|
| 现代工具调用 ID | 1 至 256 个 UTF-8 字节。保持原文。同一批中不能重复 |
| 现代函数名 | 1 至 256 个 UTF-8 字节。排除 ASCII 控制符、DEL 和尖括号。保留中文与点号 |
| 自定义工具或旧式函数名 | 1 至 64 个 ASCII 字母、数字、下划线或连字符。旧式声明即便选择并行返回，也遵循该名称限制 |

## L1 验证

* [原生校验程序](history.cpp)在 Thor CPU 编译，直接调用 NormalizeLegacyTools 和 PlanToolResultOrder，覆盖名称、ID 和回填关联。仅验证这段历史能否通过相应检查，未执行推理。
* [对照驱动](matrix.py)和 [Node SDK 传输](probe.mjs)读取两份真实项目录音工具调用的原始 JSON，加 38 组人工构造的 JSON 与分片 SSE。每个入口 78 例，Python 使用项目原生读取器，Node 使用 6.34.0 和 7.47.0 的 SDK 与模拟 Fetch。只调用纯校验函数并构造回填，未实际执行工具。
* [原版](before.json)三个入口均接受 78 例。[新版](after.json)均保留 20 例并拒绝 58 例。原生拒绝定位到 ID 8 例、现代函数名 14 例、自定义名和旧式函数名各 18 例。失败时没有进入业务校验函数。合计 60 次保留，174 次拦截。
* 旧客户端在两个新增测试上各失败两次。新版通过 Python Chat 101 项、磁盘恢复 42 项、跨语言桥接 16 项、客户端回执 23 项、Node 7.47.0 合同 110 项。用例包含参数错误反馈、分片累计超限、混合批次、已改写的历史日志，以及本机回环的录制回包。没有设备服务请求。

从项目根目录执行 `python3 -IB docs/evidence/serve-chat-tool-identity-20261216/verify.py` 复核回执。
重新对照时将本目录的 history.cpp 复制到新的 build 子目录，把该目录赋给 w，按 readback.json 的 native_build_command 编译。
执行本目录的 matrix.py，依次传入解包目录、校验程序、SDK 路径清单和新输出路径。
清单的 node 为 Node 解释器，sdks 包含 node-6.34.0 和 node-7.47.0 两个本机 SDK 目录。
