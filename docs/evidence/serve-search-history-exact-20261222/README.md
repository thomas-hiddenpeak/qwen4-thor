# 按原值复核历史文件筛选和阈值

[#1269](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1269) · A07、A08、A11、A12、Q01 · L1。
基线 `ddd56a92f92b3e26a56df16efe47ab37f3160038`。原生搜索规划、索引、持久化和设备程序不变。

## 使用与回退

在同一提交取[八文件包](readback.json) `0cdbc97ad24b` 和[源码分页助手](pages.json)。
详见[交接说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。Python 继续使用原分页助手返回的 `Decimal`。
Node 在原会话或前序响应的分页上显式选择精确读取。以下示例假设已确认该租户在原请求前的完整历史只有一页。
有后续页时按顺序收齐并验证，再传入完整历史。

```js
const page = await readConversationItemPage(client, conversationId, {
  order: "asc", exactFileSearch: true
});
if (page.has_more) throw new Error("Finish reading history first");
const toolHistory = { inherited: { conversation: conversationId, items: page.data } };
const response = await retrieveStoredResponse(client, originalRequest, {
  responseId, beta, toolHistory, retrievalInclude: ["file_search_call.results"]
});
```

`readResponseInputPage` 和 `readConversationItem` 支持同一选项。仅本地使用，不发送给服务端。
需要运行时提供原始数值及 `JSON.rawJSON`，本次为 Node 24.18.0。若不支持，无法证明精度时仍然停止。
本来可以精确表示的数字继续使用 `Number`。对于会丢精度的属性筛选值和分数阈值，
页面保留冻结的原始 JSON 数字。普通字符串、布尔量、上限、函数参数与其他数据的检查不放宽。
不要用 `structuredClone` 或再次解析来复制精确历史。读取器会在传输前保存本地快照。

原始筛选条件 `rank < 0.70000000000000001` 可以匹配 `rank = 0.7`，但同一阈值不能由显示为 `0.7` 的分数满足。
保留原始分数校验。客户端按核实的分数和原条件复核可见结果，不重算排序，也不证明服务端曾经执行哪个声明。
回到[前版](../serve-search-history-decimals-20261222/README.md)时，精确模式的任务保留签发包、源码分页助手和原始记录。
旧包不接收新的原始数字对象。无法核实条件时暂停移交，不改写声明或重发查询。

## 结果

复用前版 192 份原生声明和 3,840 次 SDK 观察。保留相同的实机命中和 CPU 事件，按[补充场景](cases.py)
只改动分数或属性比较，另取[旧包 720 份回执](old.json.gz)。没有启动模型或发送实际请求。
[新包](exact.json.gz)在六版官方 SDK 的进程内传输核对 4,560 组。普通及 beta 各半，
包含流式读取、末帧续读、同 ID 查回及 JSON。两版 Node 的 228 次 JSON 回查还在读取开始后改坏外部上限，快照仍按原声明判断。

| 可见结果 | 次数 |
|---|---:|
| 可交付 | 2,580 |
| 命中与限制不符 | 1,500 |
| 原分数异常 | 480 |

前版受限的 336 组中，48 组现在可以交付，另 288 组按原值判明冲突。
新增 720 组含 240 组高于阈值的合法命中，240 组 `in` 和 240 组 `nin`。
两版 Node 的[默认模式](default.json.gz)共 912 组仍保留原有交付和拒绝行为。
[检查点对照](checkpoints.json)使用两端相同的测试输入，6 份既有检查点保持原样，
6 份新增精确检查点跨语言一致。改动最后一位数字后，两端均拒绝续读，确认序号仍为 0。

## 首审后的数字写法

[首审意见](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1270#pullrequestreview-6450224387)
指出两端对指数表示的处理不同。首版包 `4d5cb21970fc` 的
[28 组对照](spellings-first.json)有 22 组检查点不一致。
例如 `70000000000000001e-17` 在 Python 中写成 `0.70000000000000001`。
Node 现在只在绑定历史时按同一规则表示这些精确值，分页结果保留原文。
扩至 44 组，覆盖负号、指数、尾零和小数点两侧的表示边界，两个客户端签发及续读结果相同。
重取两种模式的回执与首版逐字节相同。48 项相关单测包含同值改写和相邻数值的检查点对照。

## 复核

在本提交根目录运行 `python3 -IB docs/evidence/serve-search-history-exact-20261222/verify.py`。
重新取样时按[工作目录要求](../serve-history-declarations-20261222/README.md#复核入口)准备涉及的两包和分页助手。
依次以 `old`、`default`、`exact` 为模式运行
`python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`，每次指定独立输出。
`d` 为本目录。Python 沿用[前版驱动](../serve-search-history-decimals-20261222/read.py)，
精确模式用[新版 Node 驱动](read.mjs)。检查点可用 `python3 -IB "$d/checkpoints.py" "$root"` 重建。
