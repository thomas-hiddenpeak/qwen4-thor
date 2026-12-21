# Chat 首轮工具流报错后的查询

2026-12-21 · [#1185](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1185) · A01、A07、A12、Q01 · L2 · 完整源码

## 面向调用方

[项目资料示例](../../../tools/examples/response_project_receipt.py)收到原生 Chat 的流内服务错误后立即报告 `lookup_remote`。上游传来的同名错误码不能决定应用行为。保留原私有目录、身份和输出格式，需要核实时显式调用 `resume` 或 `resume_async`。示例只用原操作键查回工具轮，收到一致且完整的工具请求后才认领、读取资料和首次提交回答。若查回仍报错，可再次按同样方式核对。不得重建原工具请求。

读取时先验证完整记录链。仅把位于末尾、未越过 `[DONE]` 且符合原生错误字段的单独诊断排除在生成片段之外。旧版 v2、v3 和当前 v4 使用相同规则，原有完整性保证不变。只有诊断的记录也保留至有效回放片段成功替换。已收工具 ID、参数、结束原因和用量继续约束查回内容。混有选择或诊断字段无效时，接手返回 `lookup_invalid`，保留历史供核对。

渠道限同一提交下的 Python、异步 Python 和 Node 项目示例。通用客户端、独立读取器、登记服务和设备包保持原样。回退至 `d24fa3133` 时保留完整操作目录。旧示例可能在本地重复报告原错误，需按原键人工对账。

## 验收边界

在 [Thor](device.json) 用四版 Python 异步 SDK、同步 ChatClient 和两版 Node SDK 双向接手。每组使用新的本机私有目录。普通回答用 [rev792 完整回包](../serve-chat-creation-receipt-20261217/observation.json.gz)。结构化回答用 [rev794](../serve-chat-project-async-20261220/observation.json.gz) 保存的工具回放、请求和回答投影，恢复回答的对象类型。使用真实发行记录，传输在内存内模拟。按[服务端格式](../../../src/server/http_response.cpp)注入流错误，未联网、未启动模型、未切换版本。

| 每版的接手情形 | 组数 | [修复前](before.json.gz) | [修复后](after.json.gz) |
|---|---:|---|---|
| 没有生成片段、已收调用、已收到用量 | 48 | 本地重复报错 | 原键只查，打开资料一次，提交一次回答。再开凭据没有新请求 |
| 工具 ID 不同 | 16 | 未发查询 | 原键只查，检测冲突，未认领 |
| 查询时再次报错 | 16 | 未发查询 | 原键只查，保留首次记录 |
| 混合诊断与选择、结束后多一帧 | 32 | 本地停止 | 本地停止，接手均报无效 |

文件观察使用 inotify 的打开和只读关闭事件。它不能区分不同进程。修复后首轮有一组与仓库检索重叠，Node 转异步 Python 2.8.1 的结构化冲突组在开始时多一次打开和关闭。原结果保留，该区间无效。[单独复验](isolated.json)前后都没有打开资料，除这对事件外其余字段完全一致。另由单元覆盖多次中断、损坏、原子替换失败和旧目录。

在仓库根目录以 `python3 -IB docs/evidence/serve-chat-lookup-errors-20261221/verify.py` 离线核对。现场驱动 [matrix.py](matrix.py) 和 [peer.mjs](peer.mjs) 接受 SDK 路径表及输出文件，按 [isolated.py](isolated.py) 可单独核对重叠项。重新观察时避免其他进程同时读取同一份发行资料。

## 独立评审后的补验

[评审提交](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1186#pullrequestreview-6439716090)有两处遗漏。仅有诊断时，错误模型和无效生成 ID 的首帧可替换历史，使随后正确的查询仍失败。已收用量且回放未增长时，结束后的诊断可能抢先报告为服务错误。现在先核对模型和自动生成 ID，并在接手过程中优先检查结束标记。

[新反例](review.py)由两版 Node 启动，分别由异步 Python 2.8.1 和 3.55.1 接手。覆盖文本和严格 JSON，原键先收到一次错误回放，再查回合法内容。[修正前](review-before.json.gz)有 8 组持续失败、4 组错误分类不符。[修正后](review-after.json.gz)12 组首次查询均为 `lookup_invalid`，原记录不变，随后恢复且各读取一次。原 112 组中受影响的空片段和已收用量共 [32 组](recheck.json.gz)按[原组合重验](recheck.py)，结果一致。
