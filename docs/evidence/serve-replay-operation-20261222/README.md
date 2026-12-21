# 回放前核对应用保存的任务信息

[#1229](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1229) · [操作步骤](../../SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) · [两版独立包](readback.json)

## 哪份记录需要核对

应用把项目查询的首份终态单独存为 JSON。读取同一响应的全部事件前，如果这份 JSON 已经带着另一个任务的标签，
即使服务仍按原请求返回正确的结果，应用也应暂停工具交付。旧版只在读取服务回包时核对这三项。

现在提供 `observed` 时，[Python](../../../tools/serve_responses/stream_client.py) 与
[Node](../../../tools/serve_responses/stream_client.mjs) 都在 GET 前先与原请求核对 `metadata`、
`background` 和 `store`。请求中省略或传空值时，对应默认值分别为 `{}`、`false` 和 `true`。
原件应当保留实际返回的三个字段，不能补造缺项。键顺序可不同，数值 0 或 1 不能代替布尔值。
冲突时保留原检查点与两个来源，不重新创建任务。原有 GET 事件核对仍独立执行。

## L1 对照

[场景](fixtures.py)来自[注册提示项目查询](../serve-prompts-business-20261110/background-replay.wire)。
用普通及 beta、流尾和中断后读取、SDK 对象及 JSON，对照应用保存的记录和服务返回的事件。
四版 [Python](read.py) 各含同步和异步，另有两版 [Node](read.mjs)。运行于内存传输。
[旧源码](old-source.json.gz)和[旧包](old.json.gz)结果一致，
[当前源码](new-source.json.gz)和[当前包](new.json.gz)也逐条一致。下表按单个渠道计。

| 应用拿到首份终态后 | 组数 | cd229240b215 | a63a965ba27d |
|---|---:|---|---|
| 合法记录，含标签键顺序变化 | 160 | 通过 | 一次 GET 后通过 |
| 本地标签或标志变动、缺失、类型错误 | 680 | 误收 | 发出 GET 前拒绝 |
| 仅服务返回的终态冲突 | 120 | 一次 GET 后拒绝 | 一次 GET 后拒绝 |

每组核对 ID、选择器、方法、请求次数、原请求、终态标志和进度。另查[工具顺序的 160 组对照](indexed.json.gz)
与[原记录](../serve-stored-tool-order-20261221/indexed.json.gz)一致。
[读取器测试](tests.json.gz)包括 Python 409 项、Node 398 项。最初手工定位的简化终态缺少用量，
读取器正确拒绝，补齐后复现保存记录冲突。上述数字只含完整样本。未启动模型或执行工具，设备仍为 rev794。

## 复核与回退

在本提交执行 `python3 -IB docs/evidence/serve-replay-operation-20261222/verify.py`。
[采集脚本](run.py)接收源码或独立包解包目录、六版 SDK 路径表和输出文件。
[打包脚本](package.py)接收源码提交、新目录、旧包文件和同一张路径表。
[验包与交接](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)使用 `a63a965ba27d`。
回退到 [`cd229240b215`](../serve-replay-accounting-20261222/README.md) 或使用更早版本时，
由应用在重放前另核对保存的标签及两个标志。在途任务保留原签发包。
