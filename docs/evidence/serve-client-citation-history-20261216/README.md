# 引用地址、工具回填与中断恢复

2026-12-16，A01、A02、A12 的 L1 客户端验收。主包和回退包仍为 rev790。可先更新独立客户端，不需要重启模型。

## 接入

使用 `build/serve-client-citation-history-20261216/q4t-chat-responses-handoff.tar.gz`，SHA-256 为 `df0053004b4987318e8033da3db3a12a6e3b8815a93ebfb2fb092507c1e0bf6f`。可在本次提交上按[八文件打包说明](../serve-tool-history-handoff-20261216/README.md#如何接入)重建。和[上一版](../serve-chat-tool-identity-20261216/README.md)比较，四个 Python、Node 读取器有变化。此前的工具标识、载荷、调用方和 MCP 审批检查继续保留。仓库的 [Python 恢复工具](../../../tools/examples/tool_recovery.py)随源码更新，未放入客户端包。

引用按[原生历史校验](../../../src/server/chat_template.cpp)使用[有界绝对 URI](../../../src/server/mcp_content.cpp)。方案名以 ASCII 字母开头，后续可用 ASCII 字母、数字、加号、减号和点号。总长最多 8,192 个 UTF-8 字节，排除 ASCII 空格、控制符与 DEL。中文路径和自定义方案原样保留。校验只处理数据，不获取地址内容，也不判断来源是否可信。

- Chat 回答及已保存的历史都检查引用。字符位置按原始内容的 Unicode 码点计数，文本和拒绝片段按原顺序累加。检查失败不产生待执行工具。遇到旧日志错误，先核对业务工具账本和原始回执，避免重复执行。
- Responses 对完整流按收到的字符区间核对引用。缺少原请求或时间戳时，也核对实际出现的消息 ID、输出位置、内容位置、引用序号和引用值。原始请求仍用于检查完整事件顺序、模型、会话和选项。中断后若存储结果缺失或改写已观察的引用，读取失败且不提交未验证的游标。

## 实测范围

| 路径 | 结果 |
|---|---|
| Chat 原生 CPU 对照 | 21 组地址 × 现代或旧式函数 × JSON 或 SSE。Python 和两版 Node SDK 各 84 例，旧包全部放行，新包各保留 24 例、拒绝 60 例，与原生逐例相同。未通过的调用未进入工具校验函数。 |
| Responses SDK 内存传输 | Python 2.8.1、2.33.0、3.42.1、3.55.1 分别同步和异步，Node 6.34.0、7.47.0。340 次读取，80 次合法，260 次按预期拒绝。覆盖整份 JSON、旧投影、完整流和中断读回。 |
| 直接合同 | Python Chat 103、恢复 44、桥接 16、回执 23、Responses 135，Node Chat 112、Responses 128，合计 561 项通过。 |

[原版](before.json)和[新版](after.json)使用同一个原生校验器。早期校验程序链接缺两个依赖，JS 测试误把解析外层传给工具。修正后原实现仍放过错误引用。首版修复漏掉旧格式投影和初始历史，保留[失败与最终测试日志](tests.json.gz)。SDK 首轮 JSON 与完整流夹具漏填模型，原请求核对拒绝了合法例。补齐模型后只重验这两组，另外两组复用原结果。[三份 SDK 记录](responses.json.gz)分别保留首轮、补验和合并结果。

执行 `python3 -IB docs/evidence/serve-client-citation-history-20261216/verify.py` 可离线复核。若需重做原生对照，将 [history.cpp](history.cpp) 放入独立构建目录，令 w 指向该目录，执行[构建记录](readback.json)中的命令。运行 [matrix.py](matrix.py) 时依次传入解包根目录、校验程序、SDK 路径清单、输出文件。运行 [responses_cases.py](responses_cases.py) 时传入解包后的 tools/serve_responses 目录、相同清单和输出文件。清单的 node 为解释器，sdks 按 python-版本和 node-版本分别指向 Python 解释器和 Node SDK 包目录。未调用真实工具、推理服务或 GPU。
