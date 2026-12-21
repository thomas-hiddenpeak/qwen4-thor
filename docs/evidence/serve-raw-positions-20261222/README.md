# 恢复查回中的引用和事件位置

[#1272](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1272) · A01、A07、A08、A12、Q01 · L1。
基线 `ca9009539b969818606f9da69e794a290d2ee4ed`。仅改动 Python 和 Node Responses 读取器，设备及持久化格式保持原状。

## 使用与回退

从同一提交取[八文件独立包](readback.json) `28d395280d1a` 和[分页助手](pages.json)。
按[交接步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)构建及核验。
保留创建时的请求和读取时的投影。按 ID 读取 JSON 或 SSE 时使用
`retrieveStoredResponse`、`resumeStoredResponse` 或 Python 对应的同步及异步助手。
直接传已解析的流无法复核原始数值。

位置必须是数值等于整数的 JSON 数字。可见引用按所在段的 Unicode 码点定位。
已声明的文件、容器文件、文件路径及网址引用按各自的位置字段检查。
已知流式事件还检查输出项、段落、引用、摘要与 Shell 命令的索引。
数字的 `59.0` 和 `590e-1` 均代表 59，`59.00000000000000001` 会被拒绝。
类型、范围、标记文本和已知来源仍须通过原有检查。遇到问题保留原件和已确认位置，暂停交付。

回退到[原包](../serve-search-raw-answer-20261222/README.md) `b6a50ff6daa2` 时保留签发包及游标，按原文核对位置。
Python 2.8.1 和 2.33.0 把引用增量交给普通字典，精确整数值的小数也可能被旧包误拒。

## 验证与首次失败

[用例](cases.py)复用真实项目检索的查回记录与原生 SSE。普通及 beta 各 880 组，分会话和前序响应，
覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步及异步和 Node 6.34.0、7.47.0。
SDK 用进程内传输，既有查询没有重新执行。74 项定向单测覆盖无关扩展、越界数值和字典适配。

| 输入 | 次数 | 最终结果 |
|---|---:|---|
| 有效整数、小数或指数 | 1,040 | 交付，包含原先误拒的 32 组 |
| 舍入后才相等 | 440 | 全部拒绝，新增拦截 424 组 |
| 整数位置偏移一个码点 | 160 | 保留原拒绝 |
| 无效 JSON | 120 | 保留原拒绝 |

[旧包首次取样](old.json.gz)误将 12 个零值输入写成 `00e-1`，保留为无效 JSON 反例。
单独[补取](extra.json.gz)合法 `0e-1`，共 120 次。
[第一次修订](readback-first.json)已拒绝所有不精确位置，但[回执](first.json.gz)仍有 32 组
合法引用被旧 SDK 的浮点字段挡住。原先误拒的 32 组与旧版已经拒绝的 16 组不精确位置分开统计。
现在仅对同一已验证事件中相符的位置恢复整数类型，调用方对象保持不变。
[修订重取](new.json.gz)仅覆盖 Python。Node 源码和分页助手字节未变，复用首次修订的数据。
从头读取时坏事件保留在安全位置 1，末帧续读保留 13，合法流确认到 14。单次查回无额外写入。

[前一轮评审建议](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1273#pullrequestreview-6450363676)
涉及同 ID 自定义回调。按[示例](../../../tools/serve_responses/README.md)在静态密钥场景显式关闭重试并禁止重定向。
[两版 Node 共 8 次](callback.json)分别模拟 200、307、429、503，检查传输参数、单次 GET 及确认位置。
代理独立重试和真实网络故障不在本次模拟范围。原始词元概率另由 [#1274](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1274) 跟踪。

## 复核

在本提交根目录执行 `python3 -IB docs/evidence/serve-raw-positions-20261222/verify.py`。
重新取样时按[工作目录要求](../serve-history-declarations-20261222/README.md#复核入口)准备两包和同版分页助手。
设 `d` 为本目录，以 `old`、`extra` 和 `new` 分别调用
`python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`。
首次修订仅保留身份与记录，当前 Node 可对照同一组输入，Python 对照用最终版。
回调单独执行 `node "$d/callback.mjs" "$root/new" "$sdk"`。
