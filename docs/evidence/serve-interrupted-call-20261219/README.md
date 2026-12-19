# 失败、截断和取消时核对已见调用

[#880](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/880) · 2026-12-19 · Thor L1 ·
[取包和核验](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

程序在同一条流中看到工具调用，然后收到失败或截断通知。若终态改写此前的调用，
旧版能接受冲突并提交终态游标，影响后续对账。两版都不允许从这些状态直接派发工具。
本次只修改 Python 与 Node 读取器对普通函数和自定义工具的判断。

## 在哪些情况下继续读取

- 服务报错时，参数可以是未闭合的 JSON，也可能没有任何结束事件。按已有片段核对，不把参数解析成执行计划。
- 达到输出上限时，原生 [CloseItem](../../../src/server/responses_output.cpp) 可以发送
  `response.output_item.done` 而不发送参数结束事件。若调用与终态都标为截断，条目结束仍约束参数的末尾。
- 保存的响应可能比断线时多出内容，查回时核对已见区间。数字游标无法补足未知前缀。
  [原生存储](../../../src/server/responses_state.cpp)在容量耗尽时可以只保留最小失败记录。
  单独读取该记录可用于诊断。若要用它核对先前看到的调用，缺少输出就无法确认一致。

## 证据与范围

[旧包](../serve-responses-progress-20261219/readback.json) `209f4f43c681` 和
[新包](readback.json) `8f15aaca9f96` 分别运行 62 个场景。六版 SDK 覆盖 Python 2.8.1、2.33.0、
3.42.1、3.55.1 同步与异步，以及 Node 6.34.0、7.47.0。每包通过内存传输读取 620 次 SSE，
其中 190 次在前缀结束后按同一 ID 读 JSON。核对请求顺序、诊断状态、可执行调用列表和游标。
[记录](observation.json.gz)中两版均未交出可执行调用。未发生模型请求或设备切换。

| 按场景配对 | 数量 | 旧版 | 新版 |
|---|---:|---|---|
| 合法诊断、未闭合参数、之前已完成的调用和数字续读 | 250 | 通过 | 通过 |
| 已有取消查回冲突 | 40 | 拒绝 | 拒绝 |
| 失败或截断中改写归属、名称、参数、状态或删除已见调用 | 330 | 误接受 | 拒绝，未提交错误终态 |

复用 [原生失败](../serve-responses-core-20261108/cpu-output-01/responses/failure.wire)与
[截断](../serve-responses-core-20261108/cpu-output-01/responses/partial.wire)的历史事件顺序和输出。
只在内存中将旧错误码 `explicit_cancel`、`worker_failed` 放到 `error.type`，公开 `error.code` 取 `server_error`。
普通函数、自定义工具及冲突对照用[上一轮工具夹具](../serve-responses-progress-20261219/verify.py)构造。
初次针对性单测在两个旧客户端都复现了冲突未拒绝。没有重新验证实际服务状态或真实中断。
托管工具、内建工具和消息有各自的回执规则，本组不据此扩展结论。

## 自定义工具的公开字段

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/881#pullrequestreview-6423419547)
发现公开自定义工具没有条目状态，原 54 个场景没有覆盖此投影。补入
[原生自定义工具记录](../serve-tool-identity-cpu-20261112/fixtures/custom-projection-incomplete.json)
及相邻的失败和取消记录。使用相同的 62 个场景
[重验首轮候选](first-candidate.json.gz) `59ee1c6d9181`，完整读和序号 3 后续读均误拒合法截断，
序号 4 后续读正常。首轮候选未交付。

最终包仅在响应截断、已见条目结束且结束与终态两处自定义状态都省略时，允许缺少输入结束事件。
仍核对可见输入的末尾，显式状态冲突和空值会被拒绝。相对首轮候选，只有上述 20 组合法读法恢复。
上表 330 组的对照基线是此前已交付的 `209f4f43c681`。

## 复核与回退

从本提交根目录执行第一条 Python 命令复核记录。重新采集时把已核验的两包解到
`$WORK/old` 与 `$WORK/new`，保留路径。`SDK_PATHS` 按上一轮 TAGS 记录 Python 解释器和 Node 包目录。

```sh
d=docs/evidence/serve-interrupted-call-20261219
python3 -IB "$d/verify.py"
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS" --directory "$WORK" --output "$WORK/replay.json"
```

回退用 `client_handoff.py --source-commit c057f7b9a6aa5a7b1be675510850dda6dc5cdfb5 --build`。
回退后先对照原始事件和实际执行台账，避免把失败响应里的工具状态直接记入业务结果。设备仍用 rev794。
