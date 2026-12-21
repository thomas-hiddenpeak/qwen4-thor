# 用会话 ID 和条目 ID 读取单项

#1154。L1 源码助手。适用于已知原会话和原条目 ID 的工具历史核对。
[用法与边界](../../SDK_METHOD_COMPATIBILITY.md#按-id-查回会话单项) · [源码摘要](helpers.json) · [验收清单](change-validation.json)

## 一次请求能证明什么

[六版 SDK 索引](sdk.csv)保留原业务状态。单项路径之前每版有一次成功和两次 404。
本次使用真实 SDK 和内存传输，复用[原生单项读取](../serve-history-function-contract-20261221/references.json)的两条结果。
[恢复记录](matrix.csv)保留前版 7,264 条，新增 324 条。1,882 条 beta 记录未变。
只有按 ID 读取这一种方法的六行 SDK 记录发生变化。额外反例单列，避免抬高恢复覆盖率。

* [请求和返回](observed.json.gz)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步及异步调用和 Node 6.34.0、7.47.0。普通密钥和模拟工作负载身份共 18 种组合，Python 2.8.1 仅密钥。
* 每种组合取两条原件，另由调用者显式重查一次。共返回 54 次，断线 18 次，保留 307、400、401、403、404、429、503 共 126 次，拒绝错 ID、重复键、截断、206、未选择的内容、空对象和未知类型共 126 次。每次只发一个 GET，保留路径前缀且重试计数为零。
* [补充对照](controls.json.gz)复用[29 类原生条目](../serve-conversation-public-shapes-20261218/README.md)和[八项选择](../serve-history-selectors-20261221/README.md)。逐类检查顶层必填项、字段集合、类型与枚举，包含可空值、选择投影、媒体冲突。每组合 301 例，共 864 次返回和 4,554 次拒绝。仅检查键是否存在会放过错误的空状态，现由合同生成两端规则。
* 原分页的 3,888 次选择和 5,184 次既有观察全部重放匹配。Python 84 项、Node 76 项，表生成 8 项，恢复和索引 36 项。两版 Node 使用 TypeScript 5.9.3 严格模式核对[正反例](types.mts)及已有分页声明。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1155#pullrequestreview-6435353129)复现了空 Shell 调用 ID 和冲突的 MCP 审批 ID 被误收。修复后保留空输出，拒绝这两种错误。
[原生查回](../../../src/server/conversation_state.cpp)投影已存条目。[旧版阶段](../serve-message-append-history-20261220/README.md)继续可读，未知阶段拒绝。新写入仍受[当前规则](../../../src/server/responses_item_shape.cpp)约束。

## 复核和回退

从本提交仓库根目录执行。前两条离线重建和核对存档，最后一条筛选单项读取。

```sh
python3 -IB docs/evidence/serve-conversation-item-read-20261221/verify.py
python3 -IB tools/serve_responses/receipt_shapes.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --method GET --path '/conversations/{conversation_id}/items/{item_id}' --summary
```

重新采集对照时使用 `python3 -IB docs/evidence/serve-conversation-item-read-20261221/observe.py --sdk SDK_JSON --source CLIENT_DIR --pages`。
SDK_JSON 按上述 `python-版本` 和 `node-版本` 分别映射本地 Python 解释器和 Node SDK 目录。CLIENT_DIR 放同版的三个 write_client 文件。
类型示例位于与 client 同级的子目录，使用对应 SDK 的 node_modules，按 NodeNext、ES2022 和 `--strict --skipLibCheck --noEmit` 检查。

只检查返回的目标、顶层字段和适用投影，嵌套参数、业务含义、原件内容仍需应用核对。
本轮无真实网络、设备更新或八文件包变化。回退至 `f4d2f10df` 的源码，使用 SDK 原方法并自行核对请求次数、目标和投影。
保留已确认游标、原调用和回执，读取失败或未确认写入不能成为重做工具操作的依据。
