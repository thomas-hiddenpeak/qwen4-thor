# 后台回答取消后，核对已收内容与原 ID 下的回答

2026-12-17，A07、A08、A12、Q02 的客户端 L1。按[核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从主线源码生成[独立包](readback.json)，SHA-256 为 `c8692a12ecbec94eebc35b318838b6ac38f3aa725c4134f43191bb0790415a09`。设备 rev792 保持原样。前一版[单次取消](../serve-cancel-recovery-matrix-20261217/README.md)可回退，但缺少本次断流检查。

## 如何使用

已知回答 ID 时，用原租户和原始后台流式请求读取。示例针对默认投影的持久回答。应用若指定了多代理或其他投影，也要给两次 GET 传入对应选项。`events` 也可以是尚未消费的创建流。

```python
from tools.serve_responses.stream_client import read_response_terminal

reader = client.with_options(max_retries=0).responses
events = reader.retrieve(rid, stream=True)
result = read_response_terminal(events, request=body, response_id=rid,
                                retrieve_stored=reader.retrieve)
```

异步 Python 用 `await reader.retrieve(rid, stream=True)` 和 `await read_response_terminal_async(...)`，查询回调仍为异步方法 `reader.retrieve`。

```js
import { readResponseTerminal } from './tools/serve_responses/stream_client.mjs';

const events = await client.responses.retrieve(rid, {stream: true}, {maxRetries: 0});
const result = await readResponseTerminal(events, {
  request: body, responseId: rid,
  retrieveStored: id => client.responses.retrieve(id, {}, {maxRetries: 0}),
});
```

迭代器正常结束且缺少终态事件时，读取器才调用一次查询。传输抛错、回包不一致、404 或 503 均向上层报告。需要等待任务时由应用按原 ID [查询](../serve-stored-response-read-20261217/README.md)。不能据此重建任务或重发取消。

- `background=true` 和 `stream=true` 时，按迭代前的元数据、保存模式和显式传入的输出上限、温度、top_p、指令核对查询结果。因业务修改过元数据时，调用方需单独复核该变更。
- 取消可能只有半条消息。已收到 `1` 时允许查回 `1\n2`，拒绝 `21`。按游标恢复时只校验本次看到的区间。消息、拒答、推理摘要、函数及自定义工具参数、已完成工具快照和托管函数分别检查。未结束的托管工具可能只有身份可核对。
- 返回的 `cancelled` 仅供诊断。半截 JSON 可以保留，调用选择器仍返回空列表。查询结果不会虚构终态事件或推进待核验内容的流式游标。没有原请求和事件时，单独一次 GET 无法证明先前收到了什么。

## 验收

[固定输入](cases.py)读取[Thor 实机回包](../serve-durable-response-cancel-20261217/wire.json.gz)，保留 6 个事件，单独改变查询结果。使用官方 [Python](sdk.py) 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口，以及 [Node](sdk.mjs) 6.34.0、7.47.0 的本地传输。每版独立包均有 210 组，每组先 GET 流再 GET 原 ID 的 JSON。无网络、无模型启动、无发行登记。

| 核对项 | 旧独立包 | 本次独立包 |
|---|---|---|
| 原文、合法追加、打开或已完成的消息 | 40 组保留 | 40 组保留 |
| ID 或模型冲突 | 20 组拒绝 | 20 组拒绝 |
| 消息身份、内容、状态或请求设置冲突 | 130 组错误接受 | 130 组拒绝 |
| 跨租户及读取受限 | 10 个 404 和 10 个 503 | 相同 |

另有 260 组单次取消和 210 组原 ID 查询与前一版记录逐条相同。工具参数、推理片段和读取期间调用方改写配置采用单元夹具，旧版两端最初四组新增用例均复现差异。新版 Python 200 项、Node 192 项通过。未改变的声明和 Chat 传输直接复用前版证据。[离线记录](results.json.gz)可在对应提交执行 `python3 -IB docs/evidence/serve-cancelled-stream-binding-20261217/verify.py` 复核。
